from django.shortcuts import render, redirect, get_object_or_404
from django.contrib import messages
from django.views.decorators.http import require_POST
from django.utils import timezone
from datetime import datetime
from apps.shops.models import Shopkeeper
from .models import Product, Offer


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
            photo=request.FILES.get('photo'),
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
            product.photo = new_photo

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