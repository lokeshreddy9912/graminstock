import re
import math
from django.db import models, transaction
from django.shortcuts import render, redirect, get_object_or_404
from django.contrib import messages
from .models import Customer, Address, CartItem
from django.http import JsonResponse
from django.utils import timezone
from django.db.models import Prefetch
from django.views.decorators.http import require_POST
from django.views.decorators.cache import never_cache
from apps.products.models import Product, Offer
from apps.shops.models import Shopkeeper
from .models import Customer, Address, CartItem, Order, OrderItem, Notification, StockAlert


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


def _cart_count(customer):
    """Total number of items (sum of quantities) in a customer's cart."""
    return CartItem.objects.filter(customer=customer).aggregate(
        total=models.Sum('quantity')
    )['total'] or 0

def landing_view(request):
    """
    Entry point ('/'). Lets a visitor pick Customer or Shopkeeper.
    The chosen link (login) itself decides whether to show the login
    form or skip straight to home/dashboard for a returning, already
    logged-in user.
    """
    return render(request, 'landing/landing.html')

def splash(request):
    return render(request, "splash/splash.html")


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

        Notification.notify_customer(
            customer, 'welcome',
            "Welcome to GraminStock!",
            "Browse shops near you and start ordering fresh groceries, tools, and more.",
        )

        messages.success(request, "Account created successfully. Please log in.")
        return redirect('login')

    return render(request, 'accounts/signup.html')

def login_view(request):
    # Already logged in (returning visit) -> skip login, go straight home.
    if request.session.get('customer_id'):
        return redirect('home')

    if request.method == 'POST':
        mobile_number = request.POST.get('mobile_number')
        password = request.POST.get('password')

        try:
            customer = Customer.objects.get(mobile_number=mobile_number)
        except Customer.DoesNotExist:
            messages.error(request, "Invalid mobile number or password")
            return redirect('login')

        if customer.check_password(password):
            # Only touch this role's own key. Don't flush the whole
            # session -- a shopkeeper may be logged in in the same
            # browser (different tab) and shouldn't get logged out
            # just because a customer logs in here.
            request.session['customer_id'] = customer.id
            return redirect('home')
        else:
            messages.error(request, "Invalid mobile number or password")
            return redirect('login')

    return render(request, 'accounts/login.html')


def logout_view(request):
    # Only clear this role's own key -- don't flush the whole session,
    # or a shopkeeper logged in in the same browser (different tab)
    # would get logged out too.
    request.session.pop('customer_id', None)
    request.session.cycle_key()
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


@never_cache
def home_view(request):
    if not request.session.get('customer_id'):
        return redirect('login')

    try:
        customer = Customer.objects.get(id=request.session['customer_id'])
    except Customer.DoesNotExist:
        request.session.flush()
        return redirect('login')

    available = Product.objects.filter(shopkeeper__is_approved=True, is_active=True)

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

    popular_products = list(products[:20])

    # Attach the best live offer (if any) to each product, same rule as the
    # product detail page: an offer targeted at this exact product wins over
    # a shop-wide offer, and among ties the higher discount wins.
    today = timezone.localdate()
    if popular_products:
        shopkeeper_ids = {p.shopkeeper_id for p in popular_products}
        product_ids = {p.pk for p in popular_products}

        live_offers = Offer.objects.filter(
            shopkeeper_id__in=shopkeeper_ids,
            is_active=True,
            start_date__lte=today,
            end_date__gte=today,
        ).filter(
            models.Q(product_id__in=product_ids) | models.Q(product__isnull=True)
        ).order_by('-discount_percent')

        offer_by_product = {}
        offer_by_shop = {}
        for offer in live_offers:
            if offer.product_id:
                offer_by_product.setdefault(offer.product_id, offer)
            else:
                offer_by_shop.setdefault(offer.shopkeeper_id, offer)

        for product in popular_products:
            best_offer = offer_by_product.get(product.pk) or offer_by_shop.get(product.shopkeeper_id)
            product.active_offer = best_offer
            product.discounted_price = (
                round(float(product.price) * (100 - best_offer.discount_percent) / 100, 2)
                if best_offer else None
            )

        out_of_stock_ids = {p.pk for p in popular_products if not p.in_stock}
        subscribed_ids = set(
            StockAlert.objects.filter(customer=customer, product_id__in=out_of_stock_ids)
            .values_list('product_id', flat=True)
        ) if out_of_stock_ids else set()
        for product in popular_products:
            product.is_notify_subscribed = product.pk in subscribed_ids

    context = {
        'customer': customer,
        'popular_products': popular_products,
        'category_cards': category_cards,
        'selected_category': selected_category,
        'selected_category_label': selected_category_label,
        'search_query': search_query,
        'cart_count': _cart_count(customer),
    }
    return render(request, 'accounts/home.html', context)
def product_search_suggestions_view(request):
    """Returns up to 8 matching product suggestions as JSON for the
    customer home page's live search dropdown. Scoped to products from
    approved, active shopkeepers."""
    if not request.session.get('customer_id'):
        return JsonResponse({'suggestions': []}, status=401)

    query = request.GET.get('q', '').strip()
    if not query or len(query) < 2:
        return JsonResponse({'suggestions': []})

    matches = Product.objects.filter(
        shopkeeper__is_approved=True,
        is_active=True,
    ).filter(
        models.Q(name__icontains=query) | models.Q(brand__icontains=query)
    ).select_related('shopkeeper').order_by('name')[:8]

    suggestions = []
    seen = set()
    for product in matches:
        label = f"{product.name} · {product.brand}" if product.brand else product.name
        if label in seen:
            continue
        seen.add(label)
        suggestions.append({
            'label': label,
            'value': product.name,
            'pk': product.pk,
            'photo': product.photo.url if product.photo else '',
        })

    return JsonResponse({'suggestions': suggestions})


@never_cache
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
        is_active=True,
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
        'pickup_available': product.shopkeeper.pickup_available,
        'distance_km': distance_km,
        'cart_count': _cart_count(customer),
        'is_notify_subscribed': (
            not product.in_stock
            and StockAlert.objects.filter(customer=customer, product=product).exists()
        ),

    }
    return render(request, 'accounts/product_detail.html', context)


@never_cache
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
        shopkeeper__is_approved=True, category=category, is_active=True
    ).select_related('shopkeeper').order_by('-created_at')

    search_query = request.GET.get('q', '').strip()
    if search_query:
        products = products.filter(name__icontains=search_query)

    products = list(products)
    out_of_stock_ids = {p.pk for p in products if not p.in_stock}
    subscribed_ids = set(
        StockAlert.objects.filter(customer=customer, product_id__in=out_of_stock_ids)
        .values_list('product_id', flat=True)
    ) if out_of_stock_ids else set()
    for product in products:
        product.is_notify_subscribed = product.pk in subscribed_ids

    context = {
        'customer': customer,
        'category': category,
        'category_label': category_label,
        'products': products,
        'search_query': search_query,
    }
    return render(request, 'accounts/category.html', context)


@never_cache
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
        products__is_active=True,
    ).distinct().prefetch_related(
        Prefetch(
            'products',
            queryset=Product.objects.filter(category=category, is_active=True).order_by('-created_at'),
            to_attr='category_products',
        )
    )

    shops = list(shops)
    for shop in shops:
        shop.distance_km = _haversine_km(customer.latitude, customer.longitude, shop.latitude, shop.longitude)
    shops.sort(key=lambda s: (s.distance_km is None, s.distance_km))

    out_of_stock_ids = {
        product.pk
        for shop in shops
        for product in shop.category_products
        if not product.in_stock
    }
    subscribed_ids = set(
        StockAlert.objects.filter(customer=customer, product_id__in=out_of_stock_ids)
        .values_list('product_id', flat=True)
    ) if out_of_stock_ids else set()
    for shop in shops:
        for product in shop.category_products:
            product.is_notify_subscribed = product.pk in subscribed_ids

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


def _best_offer_for_product(product, today):
    return Offer.objects.filter(
        shopkeeper=product.shopkeeper,
        is_active=True,
        start_date__lte=today,
        end_date__gte=today,
    ).filter(
        models.Q(product=product) | models.Q(product__isnull=True)
    ).order_by('-discount_percent').first()


def add_to_cart_view(request, pk):
    if request.method != 'POST' or not request.session.get('customer_id'):
        return redirect('login')

    is_ajax = request.headers.get('X-Requested-With') == 'XMLHttpRequest'

    customer = get_object_or_404(Customer, id=request.session['customer_id'])
    product = get_object_or_404(Product, pk=pk, shopkeeper__is_approved=True)

    if not product.in_stock:
        if is_ajax:
            return JsonResponse({'status': 'error', 'message': 'This product is out of stock'}, status=400)
        messages.error(request, "This product is out of stock")
        return redirect('product_detail', pk=pk)

    cart_item, created = CartItem.objects.get_or_create(
        customer=customer, product=product, defaults={'quantity': 1}
    )
    if not created:
        cart_item.quantity += 1
        cart_item.save(update_fields=['quantity'])

    if is_ajax:
        return JsonResponse({
            'status': 'ok',
            'cart_count': _cart_count(customer),
            'product_name': product.name,
        })

    messages.success(request, f"{product.name} added to cart")
    return redirect('cart')


def cart_view(request):
    if not request.session.get('customer_id'):
        return redirect('login')

    try:
        customer = Customer.objects.get(id=request.session['customer_id'])
    except Customer.DoesNotExist:
        request.session.flush()
        return redirect('login')

    items = list(
        CartItem.objects.filter(customer=customer)
        .select_related('product', 'product__shopkeeper')
    )

    today = timezone.localdate()
    subtotal = 0
    for item in items:
        offer = _best_offer_for_product(item.product, today)
        unit_price = (
            round(float(item.product.price) * (100 - offer.discount_percent) / 100, 2)
            if offer else float(item.product.price)
        )
        item.unit_price = unit_price
        item.line_total = round(unit_price * item.quantity, 2)
        item.active_offer = offer
        subtotal += item.line_total

    # Group items by shop for a clearer cart view
    shops = {}
    for item in items:
        shop = item.product.shopkeeper
        shops.setdefault(shop, []).append(item)

    grouped = [
        {'shop': shop, 'items': shop_items, 'shop_total': round(sum(i.line_total for i in shop_items), 2)}
        for shop, shop_items in shops.items()
    ]

    context = {
        'customer': customer,
        'grouped': grouped,
        'items_count': sum(i.quantity for i in items),
        'subtotal': round(subtotal, 2),
    }
    return render(request, 'accounts/cart.html', context)


def update_cart_item_view(request, pk):
    if request.method != 'POST' or not request.session.get('customer_id'):
        return redirect('login')

    customer = get_object_or_404(Customer, id=request.session['customer_id'])
    cart_item = get_object_or_404(CartItem, pk=pk, customer=customer)

    action = request.POST.get('action')
    if action == 'increase':
        cart_item.quantity += 1
        cart_item.save(update_fields=['quantity'])
    elif action == 'decrease':
        if cart_item.quantity <= 1:
            cart_item.delete()
        else:
            cart_item.quantity -= 1
            cart_item.save(update_fields=['quantity'])

    return redirect('cart')


def remove_cart_item_view(request, pk):
    if request.method != 'POST' or not request.session.get('customer_id'):
        return redirect('login')

    customer = get_object_or_404(Customer, id=request.session['customer_id'])
    cart_item = get_object_or_404(CartItem, pk=pk, customer=customer)
    cart_item.delete()
    messages.success(request, "Removed from cart")
    return redirect('cart')
def _cart_groups_for_checkout(customer):
    items = list(
        CartItem.objects.filter(customer=customer)
        .select_related('product', 'product__shopkeeper')
    )

    today = timezone.localdate()
    for item in items:
        offer = _best_offer_for_product(item.product, today)
        unit_price = (
            round(float(item.product.price) * (100 - offer.discount_percent) / 100, 2)
            if offer else float(item.product.price)
        )
        item.unit_price = unit_price
        item.line_total = round(unit_price * item.quantity, 2)
        item.active_offer = offer

    shops = {}
    for item in items:
        shop = item.product.shopkeeper
        shops.setdefault(shop, []).append(item)

    grouped = [
        {'shop': shop, 'items': shop_items, 'shop_total': round(sum(i.line_total for i in shop_items), 2)}
        for shop, shop_items in shops.items()
    ]
    subtotal = round(sum(g['shop_total'] for g in grouped), 2)
    return grouped, subtotal


def checkout_view(request):
    if not request.session.get('customer_id'):
        return redirect('login')

    try:
        customer = Customer.objects.get(id=request.session['customer_id'])
    except Customer.DoesNotExist:
        request.session.flush()
        return redirect('login')

    grouped, subtotal = _cart_groups_for_checkout(customer)

    if not grouped:
        messages.error(request, "Your cart is empty")
        return redirect('cart')

    selected_address = customer.addresses.filter(is_selected=True).first()
    delivery_address = selected_address.full_address if selected_address else customer.address
    delivery_latitude = selected_address.latitude if selected_address else customer.latitude
    delivery_longitude = selected_address.longitude if selected_address else customer.longitude

    # Work out fulfillment options per shop: some shops only deliver, some
    # only offer pickup, and some let the customer pick either.
    for group in grouped:
        shop = group['shop']
        can_deliver = bool(shop.delivery_available)
        can_pickup = bool(shop.pickup_available)
        group['can_deliver'] = can_deliver
        group['can_pickup'] = can_pickup
        group['choice_required'] = can_deliver and can_pickup
        group['default_method'] = 'delivery' if can_deliver else 'pickup'

    delivery_only_groups = any(g['can_deliver'] and not g['can_pickup'] for g in grouped)

    if not delivery_address and delivery_only_groups:
        messages.error(request, "Please add a delivery address before checking out, or choose pickup for every shop below")
        return redirect('manage_addresses')

    if request.method == 'POST':
        out_of_stock = [
            item for group in grouped for item in group['items']
            if item.quantity > item.product.stock
        ]
        if out_of_stock:
            names = ", ".join(item.product.name for item in out_of_stock)
            messages.error(request, f"Not enough stock for: {names}. Please update your cart.")
            return redirect('cart')

        # Resolve the chosen fulfillment method per shop, falling back to
        # whatever that shop actually supports.
        for group in grouped:
            shop = group['shop']
            method = request.POST.get(f"fulfillment_{shop.id}", group['default_method'])
            if method == 'delivery' and not group['can_deliver']:
                method = 'pickup'
            elif method == 'pickup' and not group['can_pickup']:
                method = 'delivery'
            group['chosen_method'] = method

        needs_address = any(g['chosen_method'] == 'delivery' for g in grouped)
        if needs_address and not delivery_address:
            messages.error(request, "Please add a delivery address, or switch every shop to pickup")
            return redirect('manage_addresses')

        created_orders = []
        for group in grouped:
            is_pickup = group['chosen_method'] == 'pickup'

            # Lock this shop's row and hand out the next order number in its
            # own sequence (1, 2, 3...), independent of every other shop.
            with transaction.atomic():
                shop = Shopkeeper.objects.select_for_update().get(pk=group['shop'].pk)
                shop.last_order_number += 1
                shop.save(update_fields=['last_order_number'])
                next_number = shop.last_order_number

            order = Order.objects.create(
                customer=customer,
                shopkeeper=group['shop'],
                shop_order_number=next_number,
                fulfillment_method='pickup' if is_pickup else 'delivery',
                delivery_address='' if is_pickup else delivery_address,
                delivery_latitude=None if is_pickup else delivery_latitude,
                delivery_longitude=None if is_pickup else delivery_longitude,
                payment_method='cod',
                total_amount=group['shop_total'],
            )
            for item in group['items']:
                # Stock is intentionally NOT reduced here. It's reduced only
                # once the shopkeeper confirms the order (see
                # apps.shops.views.update_order_status_view), so a placed-but-
                # not-yet-confirmed order doesn't tie up inventory.
                OrderItem.objects.create(
                    order=order,
                    product=item.product,
                    product_name=item.product.name,
                    unit_price=item.unit_price,
                    quantity=item.quantity,
                )
            created_orders.append(order.pk)

            Notification.notify_customer(
                customer, 'order_placed',
                "Order placed",
                f"Your order #{order.shop_order_number} from {group['shop'].shop_name} has been placed.",
                order=order,
            )
            Notification.notify_shopkeeper(
                group['shop'], 'new_order',
                "New order received",
                f"New order #{order.shop_order_number} from {customer.name} — ₹{group['shop_total']}.",
                order=order,
            )

        CartItem.objects.filter(customer=customer).delete()

        request.session['last_order_ids'] = created_orders
        return redirect('order_success')

    context = {
        'customer': customer,
        'grouped': grouped,
        'subtotal': subtotal,
        'delivery_address': delivery_address,
    }
    return render(request, 'accounts/checkout.html', context)
ORDER_STATUS_STEPS_DELIVERY = ['placed', 'confirmed', 'out_for_delivery', 'delivered']
ORDER_STATUS_STEPS_PICKUP = ['placed', 'packed', 'delivered']

def _annotate_order_progress(order):
        """Attach display helpers used by the status line + order summary."""
        order.is_cancelled = order.status == 'cancelled'
        steps = ORDER_STATUS_STEPS_PICKUP if order.fulfillment_method == 'pickup' else ORDER_STATUS_STEPS_DELIVERY
        order.status_steps_total = len(steps)
        order.status_step = (
            steps.index(order.status) + 1
            if order.status in steps else 0
        )
        items = list(order.items.all())
        order.first_item = items[0] if items else None
        order.extra_items_count = max(len(items) - 1, 0)
        return order


def order_success_view(request):
    if not request.session.get('customer_id'):
        return redirect('login')

    order_ids = request.session.get('last_order_ids') or []
    orders = list(
        Order.objects.filter(pk__in=order_ids, customer_id=request.session['customer_id'])
        .select_related('shopkeeper')
        .prefetch_related('items', 'items__product')
    )

    if not orders:
        return redirect('home')

    for order in orders:
        _annotate_order_progress(order)

    context = {
        'orders': orders,
        'grand_total': round(sum(float(o.total_amount) for o in orders), 2),
    }
    return render(request, 'accounts/order_success.html', context)


def my_orders_view(request):
    if not request.session.get('customer_id'):
        return redirect('login')

    try:
        customer = Customer.objects.get(id=request.session['customer_id'])
    except Customer.DoesNotExist:
        request.session.flush()
        return redirect('login')

    orders = list(
        Order.objects.filter(customer=customer)
        .select_related('shopkeeper')
        .prefetch_related('items', 'items__product')
        .order_by('-created_at')
    )

    for order in orders:
        _annotate_order_progress(order)

    context = {
        'customer': customer,
        'orders': orders,
    }
    return render(request, 'accounts/my_orders.html', context)


def order_detail_view(request, pk):
    if not request.session.get('customer_id'):
        return redirect('login')

    order = get_object_or_404(
        Order.objects.select_related('shopkeeper').prefetch_related('items', 'items__product'),
        pk=pk, customer_id=request.session['customer_id']
    )
    _annotate_order_progress(order)

    context = {
        'order': order,
    }
    return render(request, 'accounts/order_detail.html', context)


def cancel_order_view(request, pk):
    if not request.session.get('customer_id'):
        return redirect('login')

    order = get_object_or_404(
        Order.objects.select_related('shopkeeper').prefetch_related('items', 'items__product'),
        pk=pk, customer_id=request.session['customer_id']
    )

    cancellable_statuses = ('placed', 'packed') if order.fulfillment_method == 'pickup' else ('placed', 'confirmed')

    if request.method == 'POST':
        if order.status in cancellable_statuses:
            order.status = 'cancelled'
            order.save(update_fields=['status'])
            messages.success(request, f"Order #{order.pk} was cancelled.")
            Notification.notify_shopkeeper(
                order.shopkeeper, 'order_cancelled_by_customer',
                "Order cancelled by customer",
                f"Order #{order.shop_order_number} was cancelled by {order.customer.name}.",
                order=order,
            )
        else:
            messages.error(request, "This order can no longer be cancelled — it's already on its way or delivered.")
        return redirect('order_detail', pk=order.pk)

    if order.status not in cancellable_statuses:
        messages.error(request, "This order can no longer be cancelled — it's already on its way or delivered.")
        return redirect('order_detail', pk=order.pk)

    _annotate_order_progress(order)
    context = {
        'order': order,
    }
    return render(request, 'accounts/cancel_order.html', context)


def profile_view(request):
    if not request.session.get('customer_id'):
        return redirect('login')

    try:
        customer = Customer.objects.get(id=request.session['customer_id'])
    except Customer.DoesNotExist:
        request.session.flush()
        return redirect('login')

    context = {
        'customer': customer,
        'orders_count': Order.objects.filter(customer=customer).count(),
        'addresses_count': customer.addresses.count(),
    }
    return render(request, 'accounts/profile.html', context)


def edit_profile_view(request):
    if not request.session.get('customer_id'):
        return redirect('login')

    try:
        customer = Customer.objects.get(id=request.session['customer_id'])
    except Customer.DoesNotExist:
        request.session.flush()
        return redirect('login')

    if request.method == 'POST':
        name = request.POST.get('name', '').strip()
        email = request.POST.get('email', '').strip()
        mobile_number = request.POST.get('mobile_number', '').strip()

        if len(name) < 3:
            messages.error(request, "Please enter a valid name")
            return redirect('edit_profile')

        if not re.fullmatch(r'[^@\s]+@[^@\s]+\.[^@\s]+', email):
            messages.error(request, "Enter a valid email address")
            return redirect('edit_profile')

        if Customer.objects.filter(email=email).exclude(pk=customer.pk).exists():
            messages.error(request, "That email is already in use")
            return redirect('edit_profile')

        if not re.fullmatch(r'[6-9]\d{9}', mobile_number):
            messages.error(request, "Enter a valid 10-digit mobile number")
            return redirect('edit_profile')

        if Customer.objects.filter(mobile_number=mobile_number).exclude(pk=customer.pk).exists():
            messages.error(request, "That mobile number is already in use")
            return redirect('edit_profile')

        customer.name = name
        customer.email = email
        customer.mobile_number = mobile_number
        customer.save(update_fields=['name', 'email', 'mobile_number'])

        messages.success(request, "Profile updated")
        return redirect('profile')

    return render(request, 'accounts/edit_profile.html', {'customer': customer})


def change_password_view(request):
    if not request.session.get('customer_id'):
        return redirect('login')

    try:
        customer = Customer.objects.get(id=request.session['customer_id'])
    except Customer.DoesNotExist:
        request.session.flush()
        return redirect('login')

    if request.method == 'POST':
        current_password = request.POST.get('current_password', '')
        new_password = request.POST.get('new_password', '')
        confirm_password = request.POST.get('confirm_password', '')

        if not customer.check_password(current_password):
            messages.error(request, "Current password is incorrect")
            return redirect('change_password')

        if len(new_password) < 6 or not re.search(r'[A-Za-z]', new_password) or not re.search(r'\d', new_password):
            messages.error(request, "New password must be at least 6 characters and include a letter and a number")
            return redirect('change_password')

        if new_password != confirm_password:
            messages.error(request, "New passwords do not match")
            return redirect('change_password')

        customer.set_password(new_password)
        customer.save(update_fields=['password'])

        return render(request, 'accounts/password_changed.html', {'customer': customer})

    return render(request, 'accounts/change_password.html', {'customer': customer})


@never_cache
def notifications_view(request):
    if not request.session.get('customer_id'):
        return redirect('login')

    customer_id = request.session['customer_id']
    notifications = list(
        Notification.objects.filter(recipient_type='customer', customer_id=customer_id)
        .select_related('order', 'offer', 'product')[:100]
    )

    Notification.objects.filter(
        recipient_type='customer', customer_id=customer_id, is_read=False
    ).update(is_read=True)

    return render(request, 'accounts/notifications.html', {'notifications': notifications})


@require_POST
def delete_notification_view(request, pk):
    if not request.session.get('customer_id'):
        return redirect('login')

    customer_id = request.session['customer_id']
    Notification.objects.filter(
        pk=pk, recipient_type='customer', customer_id=customer_id
    ).delete()

    return redirect('notifications')


@never_cache
def clear_notifications_confirm_view(request):
    if not request.session.get('customer_id'):
        return redirect('login')

    customer_id = request.session['customer_id']
    count = Notification.objects.filter(
        recipient_type='customer', customer_id=customer_id
    ).count()

    return render(request, 'accounts/clear_notifications_confirm.html', {'count': count})


@require_POST
def clear_notifications_view(request):
    if not request.session.get('customer_id'):
        return redirect('login')

    customer_id = request.session['customer_id']
    Notification.objects.filter(
        recipient_type='customer', customer_id=customer_id
    ).delete()

    return redirect('notifications')