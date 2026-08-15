from django.shortcuts import render, redirect, get_object_or_404
from django.contrib import messages
from django.views.decorators.http import require_POST
from django.utils import timezone
from django.core.files.uploadedfile import InMemoryUploadedFile
from datetime import datetime
from io import BytesIO
from PIL import Image, ImageChops
from apps.shops.models import Shopkeeper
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

    # Composite onto white so we can trim by colour difference either way
    on_white = Image.new('RGB', rgba.size, (255, 255, 255))
    on_white.paste(rgba, mask=rgba.split()[3])

    # Average the four corners rather than a single pixel — a lone corner
    # pixel can itself be a JPEG-noise outlier.
    w, h = on_white.size
    corners = [on_white.getpixel((0, 0)), on_white.getpixel((w - 1, 0)),
               on_white.getpixel((0, h - 1)), on_white.getpixel((w - 1, h - 1))]
    bg_color = tuple(sum(c[i] for c in corners) // 4 for i in range(3))
    background = Image.new('RGB', on_white.size, bg_color)

    # Threshold the difference — plain JPEG compression noise on an otherwise
    # uniform background is rarely zero, so a bare getbbox() on the raw diff
    # treats the whole image as "content" and trims nothing. Ignoring small
    # differences (<24) filters that noise out while still catching real edges.
    #
    # IMPORTANT: we do NOT use a plain pixel-mask bbox here. Doing so drops any
    # individual pixel that happens to be close to the background colour, even
    # if it sits in the middle of the product (e.g. a white bottle cap or a
    # light-coloured label on a white backdrop). That silently sliced real
    # product content off the top/side of many photos. Instead we scan inward
    # from each edge, row by row / column by column, and stop as soon as we
    # hit a row/column that isn't uniformly background. Everything from that
    # point inward is kept as-is, so content is never lost just because part
    # of it happens to match the background colour.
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
        # Nothing detected as content (e.g. a blank/uniform photo) — leave untouched.
        uploaded_file.seek(0)
        return uploaded_file

    bbox = (left, top, right + 1, bottom + 1)

    # Small breathing-room margin around the detected content
    margin = int(max(bbox[2] - bbox[0], bbox[3] - bbox[1]) * 0.06)
    left = max(bbox[0] - margin, 0)
    top = max(bbox[1] - margin, 0)
    right = min(bbox[2] + margin, on_white.width)
    bottom = min(bbox[3] + margin, on_white.height)

    trimmed = (rgba if has_alpha else on_white).crop((left, top, right, bottom))

    # Pad to a square canvas so the thumbnail crop never re-introduces gaps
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


def _validate_product_fields(request):
    """Shared validation for add/edit. Returns (data_dict, error_message)."""
    name = request.POST.get('name', '').strip()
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
        price = float(price)
        if price <= 0:
            raise ValueError
    except ValueError:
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
        'brand': brand,
        'category': category,
        'description': description,
        'price': price,
        'stock': stock,
        'low_stock_threshold': low_stock_threshold,
    }, None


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


def product_list_view(request):
    shopkeeper = _get_logged_in_shopkeeper(request)
    if not shopkeeper:
        return redirect('shopkeeper_login')

    products = shopkeeper.products.order_by('-created_at')
    return render(request, 'products/product_list.html', {'shopkeeper': shopkeeper, 'products': products})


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

        messages.success(request, f"{product.name} updated.")
        return redirect('product_list')

    return render(request, 'products/edit_product.html', {'shopkeeper': shopkeeper, 'product': product})


@require_POST
def delete_product_view(request, pk):
    shopkeeper = _get_logged_in_shopkeeper(request)
    if not shopkeeper:
        return redirect('shopkeeper_login')

    product = get_object_or_404(Product, pk=pk, shopkeeper=shopkeeper)
    name = product.name
    product.delete()

    messages.success(request, f"{name} deleted.")
    return redirect('product_list')


# ---------------- Offers ----------------

def _validate_offer_fields(request):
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
            product = Product.objects.get(pk=product_id)
        except Product.DoesNotExist:
            return None, "Selected product not found"

    return {
        'title': title,
        'product': product,
        'discount_percent': discount_percent,
        'start_date': start_date,
        'end_date': end_date,
    }, None


def offer_list_view(request):
    shopkeeper = _get_logged_in_shopkeeper(request)
    if not shopkeeper:
        return redirect('shopkeeper_login')

    offers = shopkeeper.offers.select_related('product').order_by('-created_at')
    return render(request, 'products/offer_list.html', {'shopkeeper': shopkeeper, 'offers': offers})


def add_offer_view(request):
    shopkeeper = _get_logged_in_shopkeeper(request)
    if not shopkeeper:
        return redirect('shopkeeper_login')

    if request.method == 'POST':
        data, error = _validate_offer_fields(request)
        if error:
            messages.error(request, error)
            return redirect('add_offer')

        Offer.objects.create(shopkeeper=shopkeeper, **data)

        messages.success(request, f"{data['title']} offer created.")
        return redirect('offer_list')

    products = shopkeeper.products.order_by('name')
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