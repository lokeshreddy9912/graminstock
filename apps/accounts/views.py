import re
import math
from django.db import models
from django.shortcuts import render, redirect, get_object_or_404
from django.contrib import messages
from .models import Customer, Address
from django.http import JsonResponse
from django.utils import timezone
from django.db.models import Prefetch
from apps.products.models import Product, Offer
from apps.shops.models import Shopkeeper


def _haversine_km(lat1, lon1, lat2, lon2):
    """Great-circle distance between two lat/lng points, in km. None if any value is missing."""
    if lat1 is None or lon1 is None or lat2 is None or lon2 is None:
        return None
    lat1, lon1, lat2, lon2 = float(lat1), float(lon1), float(lat2), float(lon2)
    r = 6371  # Earth radius in km
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlambda = math.radians(lon2 - lon1)
    a = math.sin(dphi / 2) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(dlambda / 2) ** 2
    return r * 2 * math.asin(math.sqrt(a))

def signup_view(request):
    if request.method == 'POST':
        name = request.POST.get('name', '').strip()
        mobile_number = request.POST.get('mobile_number', '').strip()
        email = request.POST.get('email', '').strip()
        password = request.POST.get('password', '')
        confirm_password = request.POST.get('confirm_password', '')
        latitude = request.POST.get('latitude') or None
        longitude = request.POST.get('longitude') or None
        address = request.POST.get('address', '').strip()

        # Name check
        if len(name) < 3:
            messages.error(request, "Please enter a valid name")
            return redirect('signup')

        # Mobile number: exactly 10 digits (Indian format)
        if not re.fullmatch(r'[6-9]\d{9}', mobile_number):
            messages.error(request, "Enter a valid 10-digit mobile number")
            return redirect('signup')

        # Email format
        if not re.fullmatch(r'[^@\s]+@[^@\s]+\.[^@\s]+', email):
            messages.error(request, "Enter a valid email address")
            return redirect('signup')

        # Password strength: min 6 chars, at least 1 letter and 1 number
        if len(password) < 6 or not re.search(r'[A-Za-z]', password) or not re.search(r'\d', password):
            messages.error(request, "Password must be at least 6 characters and include a letter and a number")
            return redirect('signup')

        if password != confirm_password:
            messages.error(request, "Passwords do not match")
            return redirect('signup')

        if Customer.objects.filter(mobile_number=mobile_number).exists():
            messages.error(request, "Mobile number already registered")
            return redirect('signup')

        if Customer.objects.filter(email=email).exists():
            messages.error(request, "Email already registered")
            return redirect('signup')

        customer = Customer(name=name, mobile_number=mobile_number, email=email,latitude=latitude, longitude=longitude, address=address)
        customer.set_password(password)
        customer.save()

        messages.success(request, "Account created successfully. Please log in.")
        return redirect('login')

    return render(request, 'accounts/signup.html')

def login_view(request):
    if request.method == 'POST':
        mobile_number = request.POST.get('mobile_number')
        password = request.POST.get('password')

        try:
            customer = Customer.objects.get(mobile_number=mobile_number)
        except Customer.DoesNotExist:
            messages.error(request, "Invalid mobile number or password")
            return redirect('login')

        if customer.check_password(password):
            request.session['customer_id'] = customer.id
            return redirect('home')
        else:
            messages.error(request, "Invalid mobile number or password")
            return redirect('login')

    return render(request, 'accounts/login.html')


def logout_view(request):
    request.session.flush()
    return redirect('login')
def location_permission_view(request):
    return render(request, 'accounts/location_permission.html')

def save_location_view(request):
    if request.method == 'POST':
        request.session['latitude'] = request.POST.get('latitude')
        request.session['longitude'] = request.POST.get('longitude')
        request.session['address'] = request.POST.get('address')
    return redirect('signup')
def update_location_view(request):
    if request.method == 'POST' and request.session.get('customer_id'):
        try:
            customer = Customer.objects.get(id=request.session['customer_id'])
            customer.latitude = request.POST.get('latitude') or None
            customer.longitude = request.POST.get('longitude') or None
            customer.address = request.POST.get('address', '').strip()
            customer.location_updated_at = timezone.now()
            customer.save()
            return JsonResponse({'status': 'ok'})
        except Customer.DoesNotExist:
            pass
    return JsonResponse({'status': 'error'}, status=400)
def _set_selected_address(customer, address):
    """Mark one address as selected for a customer and sync it onto the Customer record."""
    Address.objects.filter(customer=customer).update(is_selected=False)
    address.is_selected = True
    address.save(update_fields=['is_selected'])

    customer.address = address.full_address
    customer.latitude = address.latitude
    customer.longitude = address.longitude
    customer.location_updated_at = timezone.now()
    customer.save(update_fields=['address', 'latitude', 'longitude', 'location_updated_at'])


def manage_addresses_view(request):
    if not request.session.get('customer_id'):
        return redirect('login')

    try:
        customer = Customer.objects.get(id=request.session['customer_id'])
    except Customer.DoesNotExist:
        request.session.flush()
        return redirect('login')

    addresses = customer.addresses.all()

    context = {
        'customer': customer,
        'addresses': addresses,
    }
    return render(request, 'accounts/addresses.html', context)


def use_current_location_view(request):
    """Called via AJAX after the browser's geolocation + reverse-geocode succeeds."""
    if request.method != 'POST' or not request.session.get('customer_id'):
        return JsonResponse({'status': 'error'}, status=400)

    try:
        customer = Customer.objects.get(id=request.session['customer_id'])
    except Customer.DoesNotExist:
        return JsonResponse({'status': 'error'}, status=400)

    latitude = request.POST.get('latitude') or None
    longitude = request.POST.get('longitude') or None
    full_address = request.POST.get('address', '').strip()

    if not full_address:
        return JsonResponse({'status': 'error', 'message': 'Could not detect address'}, status=400)

    address = Address.objects.create(
        customer=customer,
        label='other',
        full_address=full_address,
        latitude=latitude,
        longitude=longitude,
    )
    _set_selected_address(customer, address)

    return JsonResponse({'status': 'ok', 'address': full_address})


def add_address_view(request):
    if request.method != 'POST' or not request.session.get('customer_id'):
        return redirect('login')

    try:
        customer = Customer.objects.get(id=request.session['customer_id'])
    except Customer.DoesNotExist:
        request.session.flush()
        return redirect('login')

    full_address = request.POST.get('full_address', '').strip()
    label = request.POST.get('label', 'other')
    latitude = request.POST.get('latitude') or None
    longitude = request.POST.get('longitude') or None

    if label not in dict(Address.LABEL_CHOICES):
        label = 'other'

    if not full_address:
        messages.error(request, "Please enter an address")
        return redirect('manage_addresses')

    address = Address.objects.create(
        customer=customer,
        label=label,
        full_address=full_address,
        latitude=latitude,
        longitude=longitude,
    )
    _set_selected_address(customer, address)
    messages.success(request, "Address added")
    return redirect('manage_addresses')
def edit_address_view(request, pk):
    if not request.session.get('customer_id'):
        return redirect('login')

    customer = get_object_or_404(Customer, id=request.session['customer_id'])
    address = get_object_or_404(Address, pk=pk, customer=customer)

    if request.method == 'POST':
        full_address = request.POST.get('full_address', '').strip()
        label = request.POST.get('label', 'other')
        latitude = request.POST.get('latitude') or None
        longitude = request.POST.get('longitude') or None

        if label not in dict(Address.LABEL_CHOICES):
            label = 'other'

        if not full_address:
            messages.error(request, "Please enter an address")
            return redirect('edit_address', pk=address.pk)

        address.full_address = full_address
        address.label = label
        address.latitude = latitude
        address.longitude = longitude
        address.save()

        if address.is_selected:
            _set_selected_address(customer, address)

        messages.success(request, "Address updated")
        return redirect('manage_addresses')

    return render(request, 'accounts/edit_address.html', {'customer': customer, 'address': address})


def delete_address_confirm_view(request, pk):
    if not request.session.get('customer_id'):
        return redirect('login')

    customer = get_object_or_404(Customer, id=request.session['customer_id'])
    address = get_object_or_404(Address, pk=pk, customer=customer)

    return render(request, 'accounts/delete_address_confirm.html', {'customer': customer, 'address': address})


def select_address_view(request, pk):
    if request.method != 'POST' or not request.session.get('customer_id'):
        return redirect('login')

    customer = get_object_or_404(Customer, id=request.session['customer_id'])
    address = get_object_or_404(Address, pk=pk, customer=customer)

    _set_selected_address(customer, address)
    return redirect('manage_addresses')


def delete_address_view(request, pk):
    if request.method != 'POST' or not request.session.get('customer_id'):
        return redirect('login')

    customer = get_object_or_404(Customer, id=request.session['customer_id'])
    address = get_object_or_404(Address, pk=pk, customer=customer)
    was_selected = address.is_selected
    address.delete()

    if was_selected:
        customer.address = ''
        customer.latitude = None
        customer.longitude = None
        customer.save(update_fields=['address', 'latitude', 'longitude'])

    return redirect('manage_addresses')


def home_view(request):
    if not request.session.get('customer_id'):
        return redirect('login')

    try:
        customer = Customer.objects.get(id=request.session['customer_id'])
    except Customer.DoesNotExist:
        request.session.flush()
        return redirect('login')

    available = Product.objects.filter(shopkeeper__is_approved=True)

    search_query = request.GET.get('q', '').strip()
    selected_category = request.GET.get('category', '')
    if selected_category not in dict(Product.CATEGORY_CHOICES):
        selected_category = ''

    products = available.select_related('shopkeeper').order_by('-created_at')
    if selected_category:
        products = products.filter(category=selected_category)
    if search_query:
        products = products.filter(name__icontains=search_query)

    category_cards = [
        {
            'value': value,
            'label': label,
            'count': available.filter(category=value).count(),
            'active': value == selected_category,
        }
        for value, label in Product.CATEGORY_CHOICES
    ]

    selected_category_label = dict(Product.CATEGORY_CHOICES).get(selected_category, '')

    context = {
        'customer': customer,
        'popular_products': products[:20],
        'category_cards': category_cards,
        'selected_category': selected_category,
        'selected_category_label': selected_category_label,
        'search_query': search_query,
    }
    return render(request, 'accounts/home.html', context)
def product_detail_view(request, pk):
    if not request.session.get('customer_id'):
        return redirect('login')

    try:
        customer = Customer.objects.get(id=request.session['customer_id'])
    except Customer.DoesNotExist:
        request.session.flush()
        return redirect('login')

    product = get_object_or_404(
        Product.objects.select_related('shopkeeper'),
        pk=pk,
        shopkeeper__is_approved=True,
    )

    today = timezone.localdate()
    offer = Offer.objects.filter(
        shopkeeper=product.shopkeeper,
        is_active=True,
        start_date__lte=today,
        end_date__gte=today,
    ).filter(
        models.Q(product=product) | models.Q(product__isnull=True)
    ).order_by('-discount_percent').first()

    discounted_price = None
    if offer:
        discounted_price = round(float(product.price) * (100 - offer.discount_percent) / 100, 2)

    distance_km = _haversine_km(
        customer.latitude, customer.longitude,
        product.shopkeeper.latitude, product.shopkeeper.longitude,
    )

    context = {
        'customer': customer,
        'product': product,
        'offer': offer,
        'discounted_price': discounted_price,
        'delivery_available': product.shopkeeper.delivery_available,
        'distance_km': distance_km,
    }
    return render(request, 'accounts/product_detail.html', context)
def category_view(request, category):
    if not request.session.get('customer_id'):
        return redirect('login')

    try:
        customer = Customer.objects.get(id=request.session['customer_id'])
    except Customer.DoesNotExist:
        request.session.flush()
        return redirect('login')

    category_label = dict(Product.CATEGORY_CHOICES).get(category)
    if not category_label:
        return redirect('home')

    products = Product.objects.filter(
        shopkeeper__is_approved=True, category=category
    ).select_related('shopkeeper').order_by('-created_at')

    search_query = request.GET.get('q', '').strip()
    if search_query:
        products = products.filter(name__icontains=search_query)

    context = {
        'customer': customer,
        'category': category,
        'category_label': category_label,
        'products': products,
        'search_query': search_query,
    }
    return render(request, 'accounts/category.html', context)


def category_shops_view(request, category):
    if not request.session.get('customer_id'):
        return redirect('login')

    try:
        customer = Customer.objects.get(id=request.session['customer_id'])
    except Customer.DoesNotExist:
        request.session.flush()
        return redirect('login')

    if category not in dict(Product.CATEGORY_CHOICES):
        return redirect('home')

    category_label = dict(Product.CATEGORY_CHOICES).get(category)

    shops = Shopkeeper.objects.filter(
        is_approved=True,
        products__category=category,
    ).distinct().prefetch_related(
        Prefetch(
            'products',
            queryset=Product.objects.filter(category=category).order_by('-created_at'),
            to_attr='category_products',
        )
    )

    shops = list(shops)
    for shop in shops:
        shop.distance_km = _haversine_km(customer.latitude, customer.longitude, shop.latitude, shop.longitude)
    shops.sort(key=lambda s: (s.distance_km is None, s.distance_km))

    context = {
        'customer': customer,
        'category': category,
        'category_label': category_label,
        'shops': shops,
    }
    return render(request, 'accounts/category_shops.html', context)


def customer_offers_view(request):
    if not request.session.get('customer_id'):
        return redirect('login')

    try:
        customer = Customer.objects.get(id=request.session['customer_id'])
    except Customer.DoesNotExist:
        request.session.flush()
        return redirect('login')

    today = timezone.localdate()
    offers = Offer.objects.filter(
        shopkeeper__is_approved=True,
        is_active=True,
        start_date__lte=today,
        end_date__gte=today,
    ).select_related('shopkeeper', 'product').order_by('-created_at')

    offers = list(offers)
    for offer in offers:
        if offer.product:
            offer.discounted_price = round(
                float(offer.product.price) * (100 - offer.discount_percent) / 100, 2
            )
        else:
            offer.discounted_price = None

    context = {
        'customer': customer,
        'offers': offers,
    }
    return render(request, 'accounts/offers.html', context)