from django.shortcuts import render, redirect, get_object_or_404
from django.contrib import messages
from django.views.decorators.http import require_POST
from django.views.decorators.cache import never_cache
from django.db.models import Q
from django.http import JsonResponse
from django.core.files.uploadedfile import InMemoryUploadedFile
from django.utils.translation import get_language
from datetime import datetime
from decimal import Decimal, InvalidOperation
from io import BytesIO
from PIL import Image, ImageChops
from apps.accounts.models import Notification, Customer, StockAlert
from apps.common.suggestions import build_product_suggestions
from apps.common.geo import DEFAULT_RADIUS_KM, haversine_km
from apps.common.http import is_ajax
from apps.common.validators import validate_image_upload
from apps.common.shop_auth import get_logged_in_approved_shopkeeper as _get_logged_in_shopkeeper
from .models import Product, ProductCategory, ShopProduct, Offer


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


def notify_back_in_stock(shop_product):
    """Notify and clear any customers waiting on this shop's listing, once
    it's back in stock. Safe to call any time stock is increased - if no
    one is waiting, this is a no-op."""
    if shop_product.stock <= 0:
        return

    alerts = StockAlert.objects.filter(shop_product=shop_product).select_related('customer')
    for alert in alerts:
        Notification.notify_customer(
            alert.customer, 'back_in_stock',
            "Back in stock",
            f"{shop_product.name} is back in stock!",
            product=shop_product.product,
            context={'product_name': shop_product.name, 'shop_product_id': shop_product.pk},
        )
    alerts.delete()


def _validate_shop_product_fields(request, shopkeeper, instance=None):
    """Shared validation for add/edit. A shopkeeper only ever manages their
    own ShopProduct (price/stock/threshold/active/available, and
    optionally a per-shop photo/description override).

    Adding a new listing (instance=None) no longer requires picking an
    existing catalogue entry: the shopkeeper types the product's name and
    picks a category, and this looks up an existing Product with that
    exact name (case-insensitive) *in that category* -- reusing it if one
    already exists (so two shops selling "Rice 5kg" in Groceries still
    share one catalogue row, not two near-duplicates), or creating a new
    one on the spot if not. Scoping the match to category too (not name
    alone) means "Palm" the tool brand and "Palm" the plant don't
    collide. `instance` is the ShopProduct being edited (its `product`
    can't change), and must not be one this shop already carries --
    that's what the unique constraint on (shopkeeper, product) means.
    Returns (data_dict, error_message)."""
    price = request.POST.get('price', '').strip()
    stock = request.POST.get('stock', '').strip()
    low_stock_threshold = request.POST.get('low_stock_threshold', '').strip()
    is_active = request.POST.get('is_active', 'yes') == 'yes'
    is_available = request.POST.get('is_available', 'yes') == 'yes'

    product = None
    if instance is None:
        product_name = request.POST.get('product_name', '').strip()
        category_key = request.POST.get('category', '').strip()

        if not product_name:
            return None, "Enter a product name"

        category = ProductCategory.objects.filter(key=category_key).first()
        if not category:
            return None, "Please select a category"

        product = Product.objects.filter(name__iexact=product_name, category=category).first()
        if product is None:
            # Translated names/brand only ever apply to a genuinely new
            # catalogue entry -- if an existing Product matched above,
            # its fields are shared with every other shop already
            # carrying it, so this shopkeeper's own spelling/brand entry
            # must never silently overwrite it.
            product = Product.objects.create(
                name=product_name, category=category,
                name_hi=request.POST.get('name_hi', '').strip(),
                name_ta=request.POST.get('name_ta', '').strip(),
                name_te=request.POST.get('name_te', '').strip(),
                brand=request.POST.get('brand', '').strip(),
            )
        else:
            # Joining an existing catalogue entry -- never overwrite a
            # translation/brand it already has (that's still shared with
            # every other shop carrying it, so one shopkeeper's spelling
            # must never clobber an already-correct one), but a field
            # that's still blank has nothing to protect: let this
            # shopkeeper fill in a genuinely missing translation instead
            # of silently discarding what they typed with no indication
            # it didn't apply.
            fillable_fields = {}
            for field in ('name_hi', 'name_ta', 'name_te', 'brand'):
                if not getattr(product, field):
                    value = request.POST.get(field, '').strip()
                    if value:
                        fillable_fields[field] = value
            if fillable_fields:
                for field, value in fillable_fields.items():
                    setattr(product, field, value)
                product.save(update_fields=list(fillable_fields.keys()))

        if ShopProduct.objects.filter(shopkeeper=shopkeeper, product=product).exists():
            return None, "You're already selling this product"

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

    data = {
        'price': price,
        'stock': stock,
        'low_stock_threshold': low_stock_threshold,
        'is_active': is_active,
        'is_available': is_available,
    }
    if product is not None:
        data['product'] = product

    # Optional per-shop photo override. custom_photo is only ever
    # included in `data` here if something actually changed -- edit's
    # caller does a sparse setattr-per-key update, so leaving the key out
    # entirely (the common case: no new upload, no removal requested)
    # means an existing override is left exactly as it was rather than
    # being reset to it.
    photo_upload = request.FILES.get('photo')
    if photo_upload:
        photo_error = validate_image_upload(photo_upload)
        if photo_error:
            return None, photo_error
        data['custom_photo'] = _prepare_product_photo(photo_upload)
    elif instance is not None and request.POST.get('remove_custom_photo') == 'yes':
        data['custom_photo'] = None

    # Optional per-shop description override. A plain textarea always
    # submits *some* value on every POST (there's no "nothing chosen"
    # state the way a file input has), so this only updates
    # custom_description when the field is actually present in the
    # request -- distinguishing "the form included it, deliberately
    # blank" (falls back to the catalogue description -- see the
    # `description` property, no separate "remove" control needed the
    # way there is for the photo) from "the caller doesn't know about
    # this field at all" (existing override, if any, left untouched --
    # the same sparse-update principle as custom_photo above). The real
    # add/edit templates always include it, pre-filled with the current
    # effective description on edit, so this only matters for callers
    # that bypass the form entirely.
    if 'description' in request.POST:
        data['custom_description'] = request.POST.get('description', '').strip()

    # Optional per-shop display-name override -- edit only (on add, the
    # shopkeeper is naming the catalogue Product itself via product_name
    # above; there's no separate "override" to also set in the same
    # breath). Same sparse-update/blank-falls-back-to-catalogue rules as
    # the description.
    if instance is not None and 'name' in request.POST:
        data['custom_name'] = request.POST.get('name', '').strip()

    return data, None


@never_cache
def add_product_view(request):
    shopkeeper = _get_logged_in_shopkeeper(request)
    if not shopkeeper:
        return redirect('shops:shopkeeper_login')

    if request.method == 'POST':
        data, error = _validate_shop_product_fields(request, shopkeeper)
        if error:
            messages.error(request, error)
            return redirect('products:add_product')

        shop_product = ShopProduct.objects.create(shopkeeper=shopkeeper, **data)

        messages.success(request, f"{shop_product.name} added to your shop.")
        return redirect('products:product_list')

    lang = get_language()
    category_choices = [(c.key, c.localized_name(lang)) for c in ProductCategory.objects.all()]

    return render(request, 'products/add_product.html', {
        'shopkeeper': shopkeeper, 'category_choices': category_choices,
    })


@never_cache
def product_list_view(request):
    shopkeeper = _get_logged_in_shopkeeper(request)
    if not shopkeeper:
        return redirect('shops:shopkeeper_login')

    query = request.GET.get('q', '').strip()
    products = shopkeeper.shop_products.filter(is_active=True).select_related(
        'product', 'product__category'
    ).order_by('-created_at')
    if query:
        products = products.filter(
            Q(product__name__icontains=query) | Q(product__brand__icontains=query)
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

    matches = shopkeeper.shop_products.filter(
        is_active=True
    ).filter(
        Q(product__name__icontains=query) | Q(product__brand__icontains=query)
    ).select_related('product').order_by('product__name')[:8]

    return JsonResponse({'suggestions': build_product_suggestions(matches)})


@never_cache
def edit_product_view(request, pk):
    shopkeeper = _get_logged_in_shopkeeper(request)
    if not shopkeeper:
        return redirect('shops:shopkeeper_login')

    shop_product = get_object_or_404(ShopProduct, pk=pk, shopkeeper=shopkeeper)

    if request.method == 'POST':
        data, error = _validate_shop_product_fields(request, shopkeeper, instance=shop_product)
        if error:
            messages.error(request, error)
            return redirect('products:edit_product', pk=shop_product.pk)

        new_availability = data.pop('is_available')
        for field, value in data.items():
            setattr(shop_product, field, value)
        if new_availability != shop_product.is_available:
            shop_product.set_available(new_availability)
        shop_product.save()
        notify_back_in_stock(shop_product)

        messages.success(request, f"{shop_product.name} updated.")
        return redirect('products:product_list')

    return render(request, 'products/edit_product.html', {'shopkeeper': shopkeeper, 'product': shop_product})


@require_POST
def notify_me_view(request, pk):
    """Customer-facing: request a notification for when an out-of-stock
    product becomes available again."""
    ajax = is_ajax(request)

    if not request.user.is_authenticated or not hasattr(request.user, 'customer'):
        if ajax:
            return JsonResponse({'status': 'error', 'message': 'Please log in first'}, status=401)
        return redirect('accounts:login')

    customer = request.user.customer
    shop_product = get_object_or_404(
        ShopProduct, pk=pk, shopkeeper__is_approved=True, is_active=True, is_available=True,
    )

    if shop_product.in_stock:
        message = f"{shop_product.name} is already in stock."
        if ajax:
            return JsonResponse({'status': 'already_in_stock', 'message': message})
        messages.info(request, message)
    else:
        _, created = StockAlert.objects.get_or_create(customer=customer, shop_product=shop_product)
        if created:
            message = f"We'll notify you when {shop_product.name} is back in stock."
        else:
            message = f"You're already on the list for {shop_product.name}."

        if ajax:
            return JsonResponse({'status': 'ok', 'message': message, 'already_subscribed': not created})

        if created:
            messages.success(request, message)
        else:
            messages.info(request, message)

    return redirect('accounts:product_detail', pk=pk)


@require_POST
def cancel_notify_me_view(request, pk):
    """Customer-facing: cancel a pending back-in-stock notification request."""
    ajax = is_ajax(request)

    if not request.user.is_authenticated or not hasattr(request.user, 'customer'):
        if ajax:
            return JsonResponse({'status': 'error', 'message': 'Please log in first'}, status=401)
        return redirect('accounts:login')

    customer = request.user.customer
    StockAlert.objects.filter(customer=customer, shop_product_id=pk).delete()

    message = "We won't notify you for this product anymore."
    if ajax:
        return JsonResponse({'status': 'ok', 'message': message})

    messages.info(request, message)
    return redirect('accounts:product_detail', pk=pk)


@require_POST
def delete_product_view(request, pk):
    shopkeeper = _get_logged_in_shopkeeper(request)
    if not shopkeeper:
        return redirect('shops:shopkeeper_login')

    shop_product = get_object_or_404(ShopProduct, pk=pk, shopkeeper=shopkeeper)
    name = shop_product.name
    # Safe to always hard-delete now: past orders reference the shared
    # catalogue Product directly (OrderItem.product), not this shop's
    # listing of it, so removing a ShopProduct never touches order
    # history -- unlike the old shop-owned Product, which OrderItem used
    # to PROTECT against deleting.
    shop_product.delete()
    messages.success(request, f"{name} deleted.")

    return redirect('products:product_list')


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
        # Offer.product still points at the shared catalogue Product, but
        # only offer a discount on something this shop actually carries.
        carries_it = shopkeeper.shop_products.filter(product_id=product_id, is_active=True).exists()
        if not carries_it:
            return None, "Selected product not found"
        product = Product.objects.get(pk=product_id)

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
        return redirect('shops:shopkeeper_login')

    offers = shopkeeper.offers.select_related('product').order_by('-created_at')
    return render(request, 'products/offer_list.html', {'shopkeeper': shopkeeper, 'offers': offers})


@never_cache
def add_offer_view(request):
    shopkeeper = _get_logged_in_shopkeeper(request)
    if not shopkeeper:
        return redirect('shops:shopkeeper_login')

    if request.method == 'POST':
        data, error = _validate_offer_fields(request, shopkeeper)
        if error:
            messages.error(request, error)
            return redirect('products:add_offer')

        offer = Offer.objects.create(shopkeeper=shopkeeper, **data)

        messages.success(request, f"{data['title']} offer created.")

        # Only notify customers actually within range of this shop -- same
        # DEFAULT_RADIUS_KM scoping used to decide who sees the shop at all
        # on the home/nearby/category pages.
        nearby_customer_ids = [
            customer.pk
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

        return redirect('products:offer_list')

    products = Product.objects.filter(
        shop_products__shopkeeper=shopkeeper, shop_products__is_active=True
    ).order_by('name')
    return render(request, 'products/add_offer.html', {'shopkeeper': shopkeeper, 'products': products})


@require_POST
def toggle_offer_view(request, pk):
    shopkeeper = _get_logged_in_shopkeeper(request)
    if not shopkeeper:
        return redirect('shops:shopkeeper_login')

    offer = get_object_or_404(Offer, pk=pk, shopkeeper=shopkeeper)
    offer.is_active = not offer.is_active
    offer.save()

    return redirect('products:offer_list')


@require_POST
def delete_offer_view(request, pk):
    shopkeeper = _get_logged_in_shopkeeper(request)
    if not shopkeeper:
        return redirect('shops:shopkeeper_login')

    offer = get_object_or_404(Offer, pk=pk, shopkeeper=shopkeeper)
    title = offer.title
    offer.delete()

    messages.success(request, f"{title} offer deleted.")
    return redirect('products:offer_list')