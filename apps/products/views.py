from django.shortcuts import render, redirect, get_object_or_404
from django.contrib import messages
from django.views.decorators.http import require_POST
from django.views.decorators.cache import never_cache
from django.db.models import Q, ProtectedError
from django.http import JsonResponse
from django.core.files.uploadedfile import InMemoryUploadedFile
from datetime import datetime
from decimal import Decimal, InvalidOperation
from io import BytesIO
from PIL import Image, ImageChops
from apps.shops.models import Shopkeeper
from apps.accounts.models import Notification, Customer, StockAlert
from apps.common.suggestions import build_product_suggestions
from apps.common.geo import DEFAULT_RADIUS_KM, haversine_km
from apps.common.http import is_ajax
from .models import Product, Offer


def _prepare_product_photo(uploaded_file):
    """
    Trims uniform-colour padding/background from an uploaded product photo
    and pads the result to a square canvas, so every photo displays
    consistently regardless of what the shopkeeper uploads.
    Falls back to the original file untouched if anything looks off.
    """
    if not uploaded_file:
        return uploaded_file

    try:
        image = Image.open(uploaded_file)
        image.load()
    except Exception:
        uploaded_file.seek(0)
        return uploaded_file

    has_alpha = image.mode in ('RGBA', 'LA') or (image.mode == 'P' and 'transparency' in image.info)
    rgba = image.convert('RGBA')

    on_white = Image.new('RGB', rgba.size, (255, 255, 255))
    on_white.paste(rgba, mask=rgba.split()[3])

    w, h = on_white.size
    corners = [on_white.getpixel((0, 0)), on_white.getpixel((w - 1, 0)),
               on_white.getpixel((0, h - 1)), on_white.getpixel((w - 1, h - 1))]
    bg_color = tuple(sum(c[i] for c in corners) // 4 for i in range(3))
    background = Image.new('RGB', on_white.size, bg_color)

    diff = ImageChops.difference(on_white, background).convert('L')
    threshold = 24
    px = diff.load()

    def row_is_background(y):
        return all(px[x, y] <= threshold for x in range(w))

    def col_is_background(x):
        return all(px[x, y] <= threshold for y in range(h))

    top = 0
    while top < h and row_is_background(top):
        top += 1
    bottom = h - 1
    while bottom >= top and row_is_background(bottom):
        bottom -= 1
    left = 0
    while left < w and col_is_background(left):
        left += 1
    right = w - 1
    while right >= left and col_is_background(right):
        right -= 1

    if top > bottom or left > right:
        uploaded_file.seek(0)
        return uploaded_file

    bbox = (left, top, right + 1, bottom + 1)

    margin = int(max(bbox[2] - bbox[0], bbox[3] - bbox[1]) * 0.06)
    left = max(bbox[0] - margin, 0)
    top = max(bbox[1] - margin, 0)
    right = min(bbox[2] + margin, on_white.width)
    bottom = min(bbox[3] + margin, on_white.height)

    trimmed = (rgba if has_alpha else on_white).crop((left, top, right, bottom))

    side = max(trimmed.width, trimmed.height)
    canvas_mode = 'RGBA' if has_alpha else 'RGB'
    fill = (255, 255, 255, 0) if has_alpha else (255, 255, 255)
    square = Image.new(canvas_mode, (side, side), fill)
    square.paste(trimmed, ((side - trimmed.width) // 2, (side - trimmed.height) // 2), trimmed if has_alpha else None)

    buffer = BytesIO()
    save_format = 'PNG' if has_alpha else 'JPEG'
    if save_format == 'JPEG':
        square = square.convert('RGB')
        square.save(buffer, format='JPEG', quality=90)
    else:
        square.save(buffer, format='PNG')
    buffer.seek(0)

    original_name = getattr(uploaded_file, 'name', 'photo')
    base_name = original_name.rsplit('.', 1)[0] if '.' in original_name else original_name
    ext = 'png' if save_format == 'PNG' else 'jpg'
    content_type = 'image/png' if save_format == 'PNG' else 'image/jpeg'

    return InMemoryUploadedFile(
        buffer, None, f"{base_name}.{ext}", content_type, buffer.getbuffer().nbytes, None
    )


def _get_logged_in_shopkeeper(request):
    """Returns the approved, logged-in shopkeeper, or None."""
    shopkeeper_id = request.session.get('shopkeeper_id')
    if not shopkeeper_id:
        return None
    try:
        shopkeeper = Shopkeeper.objects.get(id=shopkeeper_id)
    except Shopkeeper.DoesNotExist:
        return None
    if not shopkeeper.is_approved:
        return None
    return shopkeeper


def notify_back_in_stock(product):
    """Notify and clear any customers waiting on this product, once it's
    back in stock. Safe to call any time stock is increased - if no one is
    waiting, this is a no-op."""
    if product.stock <= 0:
        return

    alerts = StockAlert.objects.filter(product=product).select_related('customer')
    for alert in alerts:
        Notification.notify_customer(
            alert.customer, 'back_in_stock',
            "Back in stock",
            f"{product.name} is back in stock!",
            product=product,
            context={'product_name': product.name},
        )
    alerts.delete()


def _validate_product_fields(request):
    """Shared validation for add/edit. Returns (data_dict, error_message)."""
    name = request.POST.get('name', '').strip()
    name_hi = request.POST.get('name_hi', '').strip()
    name_ta = request.POST.get('name_ta', '').strip()
    name_te = request.POST.get('name_te', '').strip()
    brand = request.POST.get('brand', '').strip()
    category = request.POST.get('category', '')
    description = request.POST.get('description', '').strip()
    price = request.POST.get('price', '').strip()
    stock = request.POST.get('stock', '').strip()
    low_stock_threshold = request.POST.get('low_stock_threshold', '').strip()

    if len(name) < 2:
        return None, "Please enter a valid product name"

    if category not in dict(Product.CATEGORY_CHOICES):
        return None, "Please select a category"

    try:
        # Decimal, not float -- this ends up straight in a DecimalField, and
        # float would introduce binary floating-point rounding error into a
        # money value (e.g. float('19.99') isn't exactly 19.99).
        price = Decimal(price)
        if price <= 0:
            raise ValueError
    except (InvalidOperation, ValueError):
        return None, "Enter a valid price"

    try:
        stock = int(stock)
        if stock < 0:
            raise ValueError
    except ValueError:
        return None, "Enter a valid stock quantity"

    if low_stock_threshold:
        try:
            low_stock_threshold = int(low_stock_threshold)
            if low_stock_threshold < 0:
                raise ValueError
        except ValueError:
            return None, "Enter a valid low stock alert number"
    else:
        low_stock_threshold = 5

    return {
        'name': name,
        'name_hi': name_hi,
        'name_ta': name_ta,
        'name_te': name_te,
        'brand': brand,
        'category': category,
        'description': description,
        'price': price,
        'stock': stock,
        'low_stock_threshold': low_stock_threshold,
    }, None


@never_cache
def add_product_view(request):
    shopkeeper = _get_logged_in_shopkeeper(request)
    if not shopkeeper:
        return redirect('shopkeeper_login')

    if request.method == 'POST':
        data, error = _validate_product_fields(request)
        if error:
            messages.error(request, error)
            return redirect('add_product')

        Product.objects.create(
            shopkeeper=shopkeeper,
            photo=_prepare_product_photo(request.FILES.get('photo')),
            **data,
        )

        messages.success(request, f"{data['name']} added to your shop.")
        return redirect('product_list')

    return render(request, 'products/add_product.html', {'shopkeeper': shopkeeper})


@never_cache
def product_list_view(request):
    shopkeeper = _get_logged_in_shopkeeper(request)
    if not shopkeeper:
        return redirect('shopkeeper_login')

    query = request.GET.get('q', '').strip()
    products = shopkeeper.products.filter(is_active=True).order_by('-created_at')
    if query:
        products = products.filter(
            Q(name__icontains=query) | Q(brand__icontains=query)
        )

    stock_filter = request.GET.get('stock', '')
    if stock_filter == 'low':
        products = [p for p in products if p.is_low_stock]
    elif stock_filter == 'out':
        products = products.filter(stock=0)

    return render(request, 'products/product_list.html', {
        'shopkeeper': shopkeeper,
        'products': products,
        'query': query,
        'stock_filter': stock_filter,
    })


@never_cache
def product_search_suggestions_view(request):
    """Returns up to 8 matching product name/brand suggestions as JSON,
    scoped to the logged-in shopkeeper's own products, for the live
    search-bar dropdown on the product list page."""
    shopkeeper = _get_logged_in_shopkeeper(request)
    if not shopkeeper:
        return JsonResponse({'suggestions': []}, status=401)

    query = request.GET.get('q', '').strip()
    if not query or len(query) < 2:
        return JsonResponse({'suggestions': []})

    matches = shopkeeper.products.filter(
        is_active=True
    ).filter(
        Q(name__icontains=query) | Q(brand__icontains=query)
    ).order_by('name')[:8]

    return JsonResponse({'suggestions': build_product_suggestions(matches)})


@never_cache
def edit_product_view(request, pk):
    shopkeeper = _get_logged_in_shopkeeper(request)
    if not shopkeeper:
        return redirect('shopkeeper_login')

    product = get_object_or_404(Product, pk=pk, shopkeeper=shopkeeper)

    if request.method == 'POST':
        data, error = _validate_product_fields(request)
        if error:
            messages.error(request, error)
            return redirect('edit_product', pk=product.pk)

        for field, value in data.items():
            setattr(product, field, value)

        new_photo = request.FILES.get('photo')
        if new_photo:
            product.photo = _prepare_product_photo(new_photo)

        product.save()
        notify_back_in_stock(product)

        messages.success(request, f"{product.name} updated.")
        return redirect('product_list')

    return render(request, 'products/edit_product.html', {'shopkeeper': shopkeeper, 'product': product})


@require_POST
def notify_me_view(request, pk):
    """Customer-facing: request a notification for when an out-of-stock
    product becomes available again."""
    ajax = is_ajax(request)

    if not request.session.get('customer_id'):
        if ajax:
            return JsonResponse({'status': 'error', 'message': 'Please log in first'}, status=401)
        return redirect('login')

    customer = get_object_or_404(Customer, id=request.session['customer_id'])
    product = get_object_or_404(Product, pk=pk, shopkeeper__is_approved=True, is_active=True)

    if product.in_stock:
        message = f"{product.name} is already in stock."
        if ajax:
            return JsonResponse({'status': 'already_in_stock', 'message': message})
        messages.info(request, message)
    else:
        _, created = StockAlert.objects.get_or_create(customer=customer, product=product)
        if created:
            message = f"We'll notify you when {product.name} is back in stock."
        else:
            message = f"You're already on the list for {product.name}."

        if ajax:
            return JsonResponse({'status': 'ok', 'message': message, 'already_subscribed': not created})

        if created:
            messages.success(request, message)
        else:
            messages.info(request, message)

    return redirect('product_detail', pk=pk)


@require_POST
def cancel_notify_me_view(request, pk):
    """Customer-facing: cancel a pending back-in-stock notification request."""
    ajax = is_ajax(request)

    if not request.session.get('customer_id'):
        if ajax:
            return JsonResponse({'status': 'error', 'message': 'Please log in first'}, status=401)
        return redirect('login')

    customer = get_object_or_404(Customer, id=request.session['customer_id'])
    StockAlert.objects.filter(customer=customer, product_id=pk).delete()

    message = "We won't notify you for this product anymore."
    if ajax:
        return JsonResponse({'status': 'ok', 'message': message})

    messages.info(request, message)
    return redirect('product_detail', pk=pk)


@require_POST
def delete_product_view(request, pk):
    shopkeeper = _get_logged_in_shopkeeper(request)
    if not shopkeeper:
        return redirect('shopkeeper_login')

    product = get_object_or_404(Product, pk=pk, shopkeeper=shopkeeper)
    name = product.name

    try:
        product.delete()
        messages.success(request, f"{name} deleted.")
    except ProtectedError:
        product.is_active = False
        product.save(update_fields=['is_active'])
        messages.warning(
            request,
            f"{name} has past orders linked to it, so it can't be permanently deleted. "
            f"It has been archived and removed from your active listings instead."
        )

    return redirect('product_list')


# ---------------- Offers ----------------

def _validate_offer_fields(request, shopkeeper):
    """Shared validation for add offer. Returns (data_dict, error_message)."""
    title = request.POST.get('title', '').strip()
    product_id = request.POST.get('product', '').strip()
    discount_percent = request.POST.get('discount_percent', '').strip()
    start_date = request.POST.get('start_date', '').strip()
    end_date = request.POST.get('end_date', '').strip()

    if len(title) < 2:
        return None, "Please enter a valid offer title"

    try:
        discount_percent = int(discount_percent)
        if not (1 <= discount_percent <= 90):
            raise ValueError
    except ValueError:
        return None, "Enter a discount between 1% and 90%"

    try:
        start_date = datetime.strptime(start_date, '%Y-%m-%d').date()
        end_date = datetime.strptime(end_date, '%Y-%m-%d').date()
    except ValueError:
        return None, "Enter valid start and end dates"

    if end_date < start_date:
        return None, "End date cannot be before start date"

    product = None
    if product_id:
        try:
            product = shopkeeper.products.get(pk=product_id)
        except Product.DoesNotExist:
            return None, "Selected product not found"

    return {
        'title': title,
        'product': product,
        'discount_percent': discount_percent,
        'start_date': start_date,
        'end_date': end_date,
    }, None


@never_cache
def offer_list_view(request):
    shopkeeper = _get_logged_in_shopkeeper(request)
    if not shopkeeper:
        return redirect('shopkeeper_login')

    offers = shopkeeper.offers.select_related('product').order_by('-created_at')
    return render(request, 'products/offer_list.html', {'shopkeeper': shopkeeper, 'offers': offers})


@never_cache
def add_offer_view(request):
    shopkeeper = _get_logged_in_shopkeeper(request)
    if not shopkeeper:
        return redirect('shopkeeper_login')

    if request.method == 'POST':
        data, error = _validate_offer_fields(request, shopkeeper)
        if error:
            messages.error(request, error)
            return redirect('add_offer')

        offer = Offer.objects.create(shopkeeper=shopkeeper, **data)

        messages.success(request, f"{data['title']} offer created.")

        # Only notify customers actually within range of this shop -- same
        # DEFAULT_RADIUS_KM scoping used to decide who sees the shop at all
        # on the home/nearby/category pages.
        nearby_customer_ids = [
            customer.id
            for customer in Customer.objects.exclude(latitude__isnull=True).exclude(longitude__isnull=True)
            if (d := haversine_km(shopkeeper.latitude, shopkeeper.longitude, customer.latitude, customer.longitude)) is not None
            and d <= DEFAULT_RADIUS_KM
        ]
        Notification.objects.bulk_create([
            Notification(
                recipient_type='customer', customer_id=customer_id,
                notif_type='new_offer', title="New offer for you",
                message=f"{shopkeeper.shop_name} just added a new offer: {data['title']} ({data['discount_percent']}% off)!",
                offer=offer,
                context={
                    'shop_name': shopkeeper.shop_name,
                    'offer_title': data['title'],
                    'discount_percent': data['discount_percent'],
                },
            )
            for customer_id in nearby_customer_ids
        ])

        return redirect('offer_list')

    products = shopkeeper.products.filter(is_active=True).order_by('name')
    return render(request, 'products/add_offer.html', {'shopkeeper': shopkeeper, 'products': products})


@require_POST
def toggle_offer_view(request, pk):
    shopkeeper = _get_logged_in_shopkeeper(request)
    if not shopkeeper:
        return redirect('shopkeeper_login')

    offer = get_object_or_404(Offer, pk=pk, shopkeeper=shopkeeper)
    offer.is_active = not offer.is_active
    offer.save()

    return redirect('offer_list')


@require_POST
def delete_offer_view(request, pk):
    shopkeeper = _get_logged_in_shopkeeper(request)
    if not shopkeeper:
        return redirect('shopkeeper_login')

    offer = get_object_or_404(Offer, pk=pk, shopkeeper=shopkeeper)
    title = offer.title
    offer.delete()

    messages.success(request, f"{title} offer deleted.")
    return redirect('offer_list')