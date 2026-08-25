import re
import math
from collections import Counter
from django.conf import settings
from django.db import models, transaction
from django.shortcuts import render, redirect, get_object_or_404
from django.urls import reverse
from django.contrib import messages
from .models import Customer, Address, CartItem
from django.http import JsonResponse
import random
from datetime import timedelta
from django.core.mail import send_mail
from django.utils import timezone
from django.db.models import Prefetch
from django.views.decorators.http import require_POST
from django.views.decorators.cache import never_cache
from django.utils import translation
from apps.products.models import Product, Offer
from apps.shops.models import Shopkeeper
from apps.shops.views import _deduct_order_items, _restock_order_items
from .models import Customer, Address, CartItem, Order, OrderItem, Notification, StockAlert

DEFAULT_RADIUS_KM = 5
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

@never_cache
def splash(request):
    return render(request, "splash/splash.html")


LANGUAGE_CHOICES = {
    'en': 'English',
    'te': 'తెలుగు',
    'hi': 'हिन्दी',
    'ta': 'தமிழ்',
}


def select_language_view(request):
    if request.method == 'POST':
        language = request.POST.get('language')
        next_url = request.POST.get('next') or 'landing'
        response = redirect(next_url)
        if language in LANGUAGE_CHOICES:
            translation.activate(language)
            response.set_cookie(
                settings.LANGUAGE_COOKIE_NAME,
                language,
                max_age=settings.LANGUAGE_COOKIE_AGE,
                path=settings.LANGUAGE_COOKIE_PATH,
                domain=settings.LANGUAGE_COOKIE_DOMAIN,
                secure=settings.LANGUAGE_COOKIE_SECURE,
                httponly=settings.LANGUAGE_COOKIE_HTTPONLY,
                samesite=settings.LANGUAGE_COOKIE_SAMESITE,
            )
        return response

    # If the person came here on purpose (e.g. "Change Language" from their
    # profile), always show the picker regardless of login state.
    next_url = request.GET.get('next')
    if next_url:
        return render(request, 'accounts/select_language.html', {
            'languages': LANGUAGE_CHOICES,
            'next': next_url,
        })

    # Otherwise, this is the first-run splash flow -> don't ask for
    # language if already logged in, but if BOTH a customer and a
    # shopkeeper are logged in on this browser, ask which role to
    # continue as instead of silently picking one.
    is_customer = bool(request.session.get('customer_id'))
    is_shopkeeper = bool(request.session.get('shopkeeper_id'))

    if is_customer and is_shopkeeper:
        return redirect('landing')
    if is_customer:
        return redirect('home')
    if is_shopkeeper:
        return redirect('shopkeeper_dashboard')
    # Shown once per app open: right after the splash logo, before landing.
    return render(request, 'accounts/select_language.html', {
        'languages': LANGUAGE_CHOICES,
        'next': request.GET.get('next', ''),
    })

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
            context={},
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
def forgot_password_view(request):
    """Step 1: customer enters their registered email. An OTP is
    generated and emailed to them automatically.

    If this is reached while already logged in (e.g. from the
    profile / change-password page), only that logged-in customer's
    own email is accepted -- typing in a different (even if valid)
    registered email is rejected as invalid."""
    logged_in_customer_id = request.session.get('customer_id')

    if request.method == 'POST':
        email = request.POST.get('email', '').strip()

        try:
            customer = Customer.objects.get(email__iexact=email)
        except Customer.DoesNotExist:
            messages.error(request, "Invalid email address")
            return redirect('forgot_password')

        if logged_in_customer_id and customer.id != logged_in_customer_id:
            messages.error(request, "Invalid email address")
            return redirect('forgot_password')

        otp = f"{random.randint(0, 999999):06d}"
        customer.reset_otp = otp
        customer.reset_otp_expires_at = timezone.now() + timedelta(minutes=10)
        customer.save(update_fields=['reset_otp', 'reset_otp_expires_at'])

        send_mail(
            subject="Your GraminStock password reset OTP",
            message=f"Your OTP to reset your GraminStock password is {otp}. It expires in 10 minutes.",
            from_email=settings.DEFAULT_FROM_EMAIL,
            recipient_list=[customer.email],
            fail_silently=False,
        )

        request.session['reset_customer_id'] = customer.id
        messages.success(request, "An OTP has been sent to your email address.")
        return redirect('verify_otp')

    return render(request, 'accounts/forgot_password.html')


def verify_otp_view(request):
    """Step 2: customer enters the OTP that was emailed to them."""
    customer_id = request.session.get('reset_customer_id')
    if not customer_id:
        messages.error(request, "Please enter your email address first")
        return redirect('forgot_password')

    try:
        customer = Customer.objects.get(id=customer_id)
    except Customer.DoesNotExist:
        request.session.pop('reset_customer_id', None)
        return redirect('forgot_password')

    if request.method == 'POST':
        entered_otp = request.POST.get('otp', '').strip()

        if not customer.reset_otp or customer.reset_otp != entered_otp:
            messages.error(request, "Invalid OTP")
            return redirect('verify_otp')

        if not customer.reset_otp_expires_at or timezone.now() > customer.reset_otp_expires_at:
            messages.error(request, "OTP has expired. Please request a new one.")
            return redirect('forgot_password')

        # OTP correct -- consume it so it can't be reused.
        customer.reset_otp = ''
        customer.reset_otp_expires_at = None
        customer.save(update_fields=['reset_otp', 'reset_otp_expires_at'])

        request.session['reset_otp_verified'] = True
        return redirect('reset_password')

    return render(request, 'accounts/verify_otp.html', {'customer': customer})
def resend_otp_view(request):
    """Resend a fresh OTP to the customer without going back to the email step."""
    customer_id = request.session.get('reset_customer_id')
    if not customer_id:
        messages.error(request, "Please enter your email address first")
        return redirect('forgot_password')

    try:
        customer = Customer.objects.get(id=customer_id)
    except Customer.DoesNotExist:
        request.session.pop('reset_customer_id', None)
        return redirect('forgot_password')

    otp = f"{random.randint(0, 999999):06d}"
    customer.reset_otp = otp
    customer.reset_otp_expires_at = timezone.now() + timedelta(minutes=10)
    customer.save(update_fields=['reset_otp', 'reset_otp_expires_at'])

    send_mail(
        subject="Your GraminStock password reset OTP",
        message=f"Your OTP to reset your GraminStock password is {otp}. It expires in 10 minutes.",
        from_email=settings.DEFAULT_FROM_EMAIL,
        recipient_list=[customer.email],
        fail_silently=False,
    )

    messages.success(request, "A new OTP has been sent to your email address.")
    return redirect('verify_otp')


def reset_password_view(request):
    """Step 3: customer sets a new password, only after OTP verification."""
    customer_id = request.session.get('reset_customer_id')
    otp_verified = request.session.get('reset_otp_verified')

    if not customer_id or not otp_verified:
        messages.error(request, "Please verify your OTP first")
        return redirect('forgot_password')

    try:
        customer = Customer.objects.get(id=customer_id)
    except Customer.DoesNotExist:
        request.session.pop('reset_customer_id', None)
        request.session.pop('reset_otp_verified', None)
        return redirect('forgot_password')

    if request.method == 'POST':
        new_password = request.POST.get('new_password', '')
        confirm_password = request.POST.get('confirm_password', '')

        if len(new_password) < 6 or not re.search(r'[A-Za-z]', new_password) or not re.search(r'\d', new_password):
            messages.error(request, "Password must be at least 6 characters and include a letter and a number")
            return redirect('reset_password')

        if new_password != confirm_password:
            messages.error(request, "Passwords do not match")
            return redirect('reset_password')

        customer.set_password(new_password)
        customer.save(update_fields=['password'])

        request.session.pop('reset_customer_id', None)
        request.session.pop('reset_otp_verified', None)

        messages.success(request, "Password reset successfully. Please log in.")
        return redirect('login')

    return render(request, 'accounts/reset_password.html', {'customer': customer})
def logout_view(request):
    # Only clear this role's own key -- don't flush the whole session,
    # or a shopkeeper logged in in the same browser (different tab)
    # would get logged out too.
    request.session.pop('customer_id', None)
    request.session.cycle_key()
    return redirect('landing')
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

    available = Product.objects.filter(shopkeeper__is_approved=True, is_active=True).select_related('shopkeeper')

    # Only show products from shops within the customer's region -- same
    # default radius used on the nearby-shops page -- instead of every
    # approved shop regardless of distance.
    if customer.latitude is not None and customer.longitude is not None:
        in_range_ids = [
            product.pk for product in available
            if (d := _haversine_km(customer.latitude, customer.longitude,
                                    product.shopkeeper.latitude, product.shopkeeper.longitude)) is not None
            and d <= DEFAULT_RADIUS_KM
        ]
        available = available.filter(pk__in=in_range_ids)
    search_query = request.GET.get('q', '').strip()
    selected_category = request.GET.get('category', '')
    if selected_category not in dict(Product.CATEGORY_CHOICES):
        selected_category = ''

    # "Popular" means most bought by customers in this region: rank by total
    # quantity sold (across completed/in-progress orders, excluding
    # cancelled ones) for the products already scoped to the customer's
    # region above. Products with no sales yet still show up, ordered by
    # recency, so new listings aren't hidden behind best-sellers.
    products = available.select_related('shopkeeper').annotate(
        region_sales=models.Sum(
            'order_items__quantity',
            filter=~models.Q(order_items__order__status='cancelled'),
        )
    ).order_by(models.F('region_sales').desc(nulls_last=True), '-created_at')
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


def _parse_coord(raw, lo, hi):
    """Parse+validate a lat/lng query param. Returns None if missing,
    non-numeric, or outside the valid range -- never trust this input."""
    if raw in (None, ''):
        return None
    try:
        value = float(raw)
    except (TypeError, ValueError):
        return None
    if not (lo <= value <= hi):
        return None
    return value


@never_cache
def nearby_shops_view(request):
    """Renders the search + map page. Shop data itself is fetched by the
    page's JS from nearby_shops_api_view, once it has a lat/lng to search
    with (either fresh from the browser, or the customer's saved location)."""
    if not request.session.get('customer_id'):
        return redirect('login')

    try:
        customer = Customer.objects.get(id=request.session['customer_id'])
    except Customer.DoesNotExist:
        request.session.flush()
        return redirect('login')

    search_query = request.GET.get('q', '').strip()
    selected_category = request.GET.get('category', '').strip()
    if selected_category not in dict(Product.CATEGORY_CHOICES):
        selected_category = ''

    context = {
        'customer': customer,
        'search_query': search_query,
        'selected_category': selected_category,
        'category_choices': Product.CATEGORY_CHOICES,
        'default_radius_km': DEFAULT_RADIUS_KM,
        'cart_count': _cart_count(customer),
    }
    return render(request, 'accounts/nearby_shops.html', context)

@never_cache
def nearby_shops_api_view(request):
    """GET /api/shops/nearby/?q=<product>&lat=..&lng=..&radius=..

    Returns shops (from approved shopkeepers) with matching, in-stock,
    active products, within `radius` km of (lat, lng), nearest first.
    """
    if not request.session.get('customer_id'):
        return JsonResponse({'error': 'login_required', 'message': 'Please log in.'}, status=401)

    try:
        customer = Customer.objects.get(id=request.session['customer_id'])
    except Customer.DoesNotExist:
        request.session.flush()
        return JsonResponse({'error': 'login_required', 'message': 'Please log in.'}, status=401)

    # A product query narrows results to shops carrying that product.
    # An empty query is allowed -- it just means "show me the nearest
    # shops", same as opening the page for the first time.
    query = request.GET.get('q', '').strip()
    if query and len(query) < 2:
        return JsonResponse({
            'error': 'invalid_query',
            'message': 'Enter at least 2 characters to search for a product.',
        }, status=400)

    # An optional category filter (e.g. "tools", "groceries"). Silently
    # ignored if it isn't one of the known categories, same as elsewhere
    # in this file, rather than erroring out on a stray/stale value.
    category = request.GET.get('category', '').strip()
    if category not in dict(Product.CATEGORY_CHOICES):
        category = ''

    # Prefer coordinates sent for this request (fresh browser geolocation),
    # fall back to the customer's saved location. Both are validated --
    # never trust raw lat/lng from the client for anything beyond a
    # read-only distance calculation.
    lat = _parse_coord(request.GET.get('lat'), -90, 90)
    lng = _parse_coord(request.GET.get('lng'), -180, 180)
    if lat is None or lng is None:
        lat = float(customer.latitude) if customer.latitude is not None else None
        lng = float(customer.longitude) if customer.longitude is not None else None

    if lat is None or lng is None:
        return JsonResponse({
            'error': 'location_required',
            'message': 'We need your location to find nearby shops.',
        }, status=400)

    try:
        radius_km = float(request.GET.get('radius', 5))
    except (TypeError, ValueError):
        radius_km = 5
    radius_km = max(1, min(radius_km, 25))  # keep the radius within an allowed range

    matches = Product.objects.filter(
        shopkeeper__is_approved=True,
        is_active=True,
        stock__gt=0,
        shopkeeper__latitude__isnull=False,
        shopkeeper__longitude__isnull=False,
    ).select_related('shopkeeper').order_by('price')

    if query:
        matches = matches.filter(models.Q(name__icontains=query) | models.Q(brand__icontains=query))

    if category:
        matches = matches.filter(category=category)

    # With no product query, cap how many sample products we attach per
    # shop (there's no specific product to narrow on, so just show a
    # preview rather than every item they stock).
    max_products_per_shop = None if query else 5

    lang = getattr(request, 'LANGUAGE_CODE', 'en')
    shops_by_id = {}
    # Tallies how many matched products fall into each category, per shop,
    # so the shop's marker can use an icon for its dominant category
    # instead of one generic icon for every shop.
    category_counts_by_shop = {}
    # Groups same-named products together (case-insensitive) so a search
    # shows one card per product with all the shops carrying it, rather
    # than one card per shop-product pairing.
    groups_by_name = {}
    for product in matches:
        shop = product.shopkeeper
        distance_km = _haversine_km(lat, lng, shop.latitude, shop.longitude)
        if distance_km is None or distance_km > radius_km:
            continue

        entry = shops_by_id.get(shop.id)
        if entry is None:
            address_parts = [shop.street, shop.village, shop.mandal, shop.district]
            entry = {
                'shop_id': shop.id,
                'shop_name': shop.shop_name,
                'shop_photo': shop.shop_photo.url if shop.shop_photo else '',
                'latitude': float(shop.latitude),
                'longitude': float(shop.longitude),
                'address': ', '.join(part for part in address_parts if part),
                'distance_km': round(distance_km, 2),
                'delivery_available': shop.delivery_available,
                'pickup_available': shop.pickup_available,
                'shop_url': reverse('shop_products', args=[shop.id]),
                'products': [],
            }
            shops_by_id[shop.id] = entry

        category_counts_by_shop.setdefault(shop.id, Counter())[product.category] += 1

        localized_name = product.localized_name(lang)

        product_entry = {
            'id': product.pk,
            'name': localized_name,
            'category': product.category,
            'photo': product.photo.url if product.photo else '',
            'price': float(product.price),
            'stock': product.stock,
            'detail_url': reverse('product_detail', args=[product.pk]),
            # Shop context, so an offer row can be shown inside a grouped
            # product card without a further lookup.
            'shop_id': shop.id,
            'shop_name': shop.shop_name,
            'distance_km': round(distance_km, 2),
            'shop_url': reverse('shop_products', args=[shop.id]),
        }

        if max_products_per_shop is None or len(entry['products']) < max_products_per_shop:
            entry['products'].append(product_entry)

        if query:
            # Group key is the localized name, lowercased -- "Rice" and
            # "rice" from two different shopkeepers should collapse into
            # one card, but distinct products (e.g. "Rice 5kg" vs "Rice
            # Bran Oil") should not.
            group_key = localized_name.strip().lower()
            group = groups_by_name.get(group_key)
            if group is None:
                group = {
                    'name': localized_name,
                    'photo': product_entry['photo'],
                    'offers': [],
                }
                groups_by_name[group_key] = group
            group['offers'].append(product_entry)
            if not group['photo'] and product_entry['photo']:
                group['photo'] = product_entry['photo']

    # A shop can carry products across several categories, so there's no
    # single stored "category" on the shop itself -- use whichever
    # category shows up most among this shop's matched products so the
    # map marker can reflect what the shop is mainly known for here.
    for shop_id, entry in shops_by_id.items():
        counts = category_counts_by_shop.get(shop_id)
        entry['category'] = counts.most_common(1)[0][0] if counts else ''

    shops = sorted(shops_by_id.values(), key=lambda s: s['distance_km'])

    products_flat = []
    for group in groups_by_name.values():
        offers = group['offers']

        # Rank each shop's offer by distance only -- nearest shop first,
        # price as a tiebreaker when two shops are equally far.
        offers.sort(key=lambda o: (o['distance_km'], o['price']))

        prices = [o['price'] for o in offers]
        distances = [o['distance_km'] for o in offers]

        group['shop_count'] = len(offers)
        group['min_price'] = min(prices)
        group['min_distance_km'] = min(distances)
        products_flat.append(group)

    # Groups themselves are ordered by their nearest offer, so the
    # product with a shop closest to the customer shows first.
    products_flat.sort(key=lambda g: g['offers'][0]['distance_km'])

    return JsonResponse({
        'query': query,
        'category': category,
        'radius_km': radius_km,
        'user_lat': lat,
        'user_lng': lng,
        'shop_count': len(shops),
        'product_count': len(products_flat),
        'shops': shops,
        'products': products_flat,
    })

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

    # So the page can show "already in your cart: N" with a quantity
    # stepper instead of a plain "Add to Cart" button when this
    # product is already sitting in the customer's cart.
    cart_item = CartItem.objects.filter(customer=customer, product=product).first()

    context = {
        'customer': customer,
        'product': product,
        'offer': offer,
        'discounted_price': discounted_price,
        'delivery_available': product.shopkeeper.delivery_available,
        'pickup_available': product.shopkeeper.pickup_available,
        'distance_km': distance_km,
        'cart_count': _cart_count(customer),
        'cart_item': cart_item,
        'cart_quantity': cart_item.quantity if cart_item else 0,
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

    # Drop shops outside the customer's region -- previously every approved
    # shop with a matching product was shown regardless of distance.
    if customer.latitude is not None and customer.longitude is not None:
        shops = [s for s in shops if s.distance_km is not None and s.distance_km <= DEFAULT_RADIUS_KM]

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
def shop_products_view(request, pk):
    """All active products for a single shop -- reached by tapping a shop
    card in the nearby-shops list."""
    if not request.session.get('customer_id'):
        return redirect('login')

    try:
        customer = Customer.objects.get(id=request.session['customer_id'])
    except Customer.DoesNotExist:
        request.session.flush()
        return redirect('login')

    shop = get_object_or_404(Shopkeeper, pk=pk, is_approved=True)

    products = Product.objects.filter(
        shopkeeper=shop, is_active=True
    ).order_by('-created_at')

    out_of_stock_ids = {product.pk for product in products if not product.in_stock}
    subscribed_ids = set(
        StockAlert.objects.filter(customer=customer, product_id__in=out_of_stock_ids)
        .values_list('product_id', flat=True)
    ) if out_of_stock_ids else set()
    for product in products:
        product.is_notify_subscribed = product.pk in subscribed_ids

    context = {
        'customer': customer,
        'shop': shop,
        'distance_km': _haversine_km(customer.latitude, customer.longitude, shop.latitude, shop.longitude),
        'products': products,
    }
    return render(request, 'accounts/shop_products.html', context)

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
            'cart_item_id': cart_item.pk,
            'quantity': cart_item.quantity,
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

    is_ajax = request.headers.get('X-Requested-With') == 'XMLHttpRequest'

    customer = get_object_or_404(Customer, id=request.session['customer_id'])
    cart_item = get_object_or_404(CartItem, pk=pk, customer=customer)

    action = request.POST.get('action')
    removed = False
    if action == 'increase':
        cart_item.quantity += 1
        cart_item.save(update_fields=['quantity'])
    elif action == 'decrease':
        if cart_item.quantity <= 1:
            cart_item.delete()
            removed = True
        else:
            cart_item.quantity -= 1
            cart_item.save(update_fields=['quantity'])

    if is_ajax:
        return JsonResponse({
            'status': 'ok',
            'removed': removed,
            'quantity': 0 if removed else cart_item.quantity,
            'cart_count': _cart_count(customer),
        })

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
                # Stock is deducted here, the moment the customer places
                # the order -- not when the shopkeeper later confirms it.
                OrderItem.objects.create(
                    order=order,
                    product=item.product,
                    product_name=item.product.name,
                    unit_price=item.unit_price,
                    quantity=item.quantity,
                )
            _deduct_order_items(order, group['shop'], request)
            created_orders.append(order.pk)

            Notification.notify_customer(
                customer, 'order_placed',
                "Order placed",
                f"Your order #{order.shop_order_number} from {group['shop'].shop_name} has been placed.",
                order=order,
                context={'order_number': order.shop_order_number, 'shop_name': group['shop'].shop_name},
            )
            Notification.notify_shopkeeper(
                group['shop'], 'new_order',
                "New order received",
                f"New order #{order.shop_order_number} from {customer.name} — ₹{group['shop_total']}.",
                order=order,
                context={
                    'order_number': order.shop_order_number,
                    'customer_name': customer.name,
                    'amount': group['shop_total'],
                },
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

# A fixed palette so each shop gets a consistent, distinguishable color
# every time (based on shop id), without needing a DB field for it.
SHOP_COLOR_PALETTE = [
    {'bg': '#e8f5e9', 'text': '#1b5e20'},  # green
    {'bg': '#e3f2fd', 'text': '#0d47a1'},  # blue
    {'bg': '#fff3e0', 'text': '#e65100'},  # orange
    {'bg': '#fce4ec', 'text': '#ad1457'},  # pink
    {'bg': '#f3e5f5', 'text': '#6a1b9a'},  # purple
    {'bg': '#fff8e1', 'text': '#8a6d00'},  # amber
    {'bg': '#e0f2f1', 'text': '#00695c'},  # teal
    {'bg': '#fdecea', 'text': '#c62828'},  # red
]


def _shop_color(shopkeeper_id):
    return SHOP_COLOR_PALETTE[shopkeeper_id % len(SHOP_COLOR_PALETTE)]


def _shop_directions_url(shopkeeper):
    if shopkeeper.latitude is None or shopkeeper.longitude is None:
        return None
    return f"https://www.google.com/maps/dir/?api=1&destination={shopkeeper.latitude},{shopkeeper.longitude}&travelmode=driving"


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
        order.shop_color = _shop_color(order.shopkeeper_id)
        order.shop_directions_url = _shop_directions_url(order.shopkeeper)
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
            # Stock was deducted the moment this order was placed, so
            # cancelling it needs to give that stock back.
            _restock_order_items(order)

            order.status = 'cancelled'
            order.save(update_fields=['status'])
            messages.success(request, f"Order #{order.pk} was cancelled.")
            Notification.notify_shopkeeper(
                order.shopkeeper, 'order_cancelled_by_customer',
                "Order cancelled by customer",
                f"Order #{order.shop_order_number} was cancelled by {order.customer.name}.",
                order=order,
                context={'order_number': order.shop_order_number, 'customer_name': order.customer.name},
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

    # Only offer "switch to shop owner" when a shopkeeper account is
    # registered against this same phone number -- otherwise the link
    # just dead-ends at a login screen for an account that isn't theirs.
    matching_shopkeeper = Shopkeeper.objects.filter(
        mobile_number=customer.mobile_number
    ).first()

    context = {
        'customer': customer,
        'orders_count': Order.objects.filter(customer=customer).count(),
        'addresses_count': customer.addresses.count(),
        'matching_shopkeeper': matching_shopkeeper,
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