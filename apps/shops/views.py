from decimal import Decimal, InvalidOperation
from datetime import datetime
from django.shortcuts import render, redirect, get_object_or_404
from django.contrib import messages
from django.utils import timezone
from django.urls import reverse
from django.db import transaction
from django.db.models import Sum, F, Prefetch
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST
from .models import Shopkeeper
from apps.accounts.models import Order, OrderItem, Notification, Customer
from apps.products.models import Product
from apps.products.views import notify_back_in_stock
from apps.analytics.models import OfflineSale
from apps.common.otp_utils import issue_otp, bump_otp_attempts, verify_and_consume_otp, clear_otp
from apps.common.validators import is_valid_mobile_number, is_valid_email, is_valid_pincode, is_valid_password, parse_coord


def _get_session_shopkeeper(request):
    """Returns the shopkeeper logged in via this session, or None if not
    logged in or the account no longer exists."""
    shopkeeper_id = request.session.get('shopkeeper_id')
    if not shopkeeper_id:
        return None
    return Shopkeeper.objects.filter(id=shopkeeper_id).first()


def _issue_shopkeeper_reset_otp(shopkeeper):
    issue_otp(
        shopkeeper,
        subject="Your GraminStock shop password reset OTP",
        message="Your OTP to reset your GraminStock shop password is {otp}. It expires in 10 minutes.",
    )



def shopkeeper_signup_view(request):
    if request.method == 'POST':
        owner_name = request.POST.get('owner_name', '').strip()
        mobile_number = request.POST.get('mobile_number', '').strip()
        alternate_mobile_number = request.POST.get('alternate_mobile_number', '').strip()
        email = request.POST.get('email', '').strip()
        password = request.POST.get('password', '')
        confirm_password = request.POST.get('confirm_password', '')

        shop_name = request.POST.get('shop_name', '').strip()
        house_number = request.POST.get('house_number', '').strip()
        street = request.POST.get('street', '').strip()
        village = request.POST.get('village', '').strip()
        mandal = request.POST.get('mandal', '').strip()
        district = request.POST.get('district', '').strip()
        state = request.POST.get('state', '').strip()
        pincode = request.POST.get('pincode', '').strip()
        latitude = request.POST.get('latitude', '').strip()
        longitude = request.POST.get('longitude', '').strip()

        opening_time = request.POST.get('opening_time', '')
        closing_time = request.POST.get('closing_time', '')
        delivery_available = request.POST.get('delivery_available') == 'yes'
        delivery_radius_km = request.POST.get('delivery_radius_km', '').strip()
        pickup_available = request.POST.get('pickup_available') == 'yes'

        shop_photo = request.FILES.get('shop_photo')
        shop_logo = request.FILES.get('shop_logo')

        # --- Login identity checks ---
        if len(owner_name) < 3:
            messages.error(request, "Please enter a valid owner name")
            return redirect('shopkeeper_signup')

        if not is_valid_mobile_number(mobile_number):
            messages.error(request, "Enter a valid 10-digit mobile number")
            return redirect('shopkeeper_signup')

        # Alternate mobile number is optional -- only validate if the shopkeeper entered one
        if alternate_mobile_number and not is_valid_mobile_number(alternate_mobile_number):
            messages.error(request, "Enter a valid 10-digit alternate mobile number")
            return redirect('shopkeeper_signup')

        if not is_valid_email(email):
            messages.error(request, "Enter a valid email address")
            return redirect('shopkeeper_signup')

        if not is_valid_password(password):
            messages.error(request, "Password must be at least 6 characters and include a letter and a number")
            return redirect('shopkeeper_signup')

        if password != confirm_password:
            messages.error(request, "Passwords do not match")
            return redirect('shopkeeper_signup')

        if Shopkeeper.objects.filter(mobile_number=mobile_number).exists():
            messages.error(request, "Mobile number already registered")
            return redirect('shopkeeper_signup')

        if Shopkeeper.objects.filter(email__iexact=email).exists():
            messages.error(request, "Email already registered")
            return redirect('shopkeeper_signup')

        # --- Address checks ---
        if len(shop_name) < 2:
            messages.error(request, "Please enter your shop name")
            return redirect('shopkeeper_signup')

        if not street:
            messages.error(request, "Please enter your street")
            return redirect('shopkeeper_signup')

        if not village:
            messages.error(request, "Please enter your village")
            return redirect('shopkeeper_signup')

        if not mandal:
            messages.error(request, "Please enter your mandal")
            return redirect('shopkeeper_signup')

        if not district:
            messages.error(request, "Please enter your district")
            return redirect('shopkeeper_signup')

        if not state:
            messages.error(request, "Please enter your state")
            return redirect('shopkeeper_signup')

        if not is_valid_pincode(pincode):
            messages.error(request, "Enter a valid 6-digit pincode")
            return redirect('shopkeeper_signup')

        # --- Location (optional but recommended -- powers the nearby-shop map) ---
        shop_latitude = parse_coord(latitude, -90, 90)
        shop_longitude = parse_coord(longitude, -180, 180)
        # Both or neither -- a lone coordinate is useless and likely a bad submission.
        if (shop_latitude is None) != (shop_longitude is None):
            shop_latitude = None
            shop_longitude = None

        # --- Shop details checks ---
        if not opening_time or not closing_time:
            messages.error(request, "Please select your opening and closing time")
            return redirect('shopkeeper_signup')

        if delivery_available:
            if not delivery_radius_km:
                messages.error(request, "Please enter a delivery radius")
                return redirect('shopkeeper_signup')
            try:
                delivery_radius_km = float(delivery_radius_km)
                if delivery_radius_km <= 0:
                    raise ValueError
            except ValueError:
                messages.error(request, "Enter a valid delivery radius")
                return redirect('shopkeeper_signup')
        else:
            delivery_radius_km = None  # not needed when delivery is off

        shopkeeper = Shopkeeper(
            owner_name=owner_name,
            mobile_number=mobile_number,
            alternate_mobile_number=alternate_mobile_number,
            email=email,
            shop_name=shop_name,
            house_number=house_number,
            street=street,
            village=village,
            mandal=mandal,
            district=district,
            state=state,
            pincode=pincode,
            latitude=shop_latitude,
            longitude=shop_longitude,
            opening_time=opening_time,
            closing_time=closing_time,
            delivery_available=delivery_available,
            delivery_radius_km=delivery_radius_km,
            pickup_available=pickup_available,
            shop_photo=shop_photo,
            shop_logo=shop_logo,
        )
        shopkeeper.set_password(password)
        shopkeeper.save()

        request.session['shopkeeper_id'] = shopkeeper.id
        return redirect('shopkeeper_pending')

    return render(request, 'shops/shopkeeper_signup.html')


def shopkeeper_login_view(request):
    # Already logged in (returning visit) -> skip login, go straight to
    # the dashboard (or the pending screen if not yet approved).
    if request.session.get('shopkeeper_id'):
        shopkeeper = Shopkeeper.objects.filter(id=request.session['shopkeeper_id']).first()
        if shopkeeper:
            if not shopkeeper.is_approved:
                return redirect('shopkeeper_pending')
            return redirect('shopkeeper_dashboard')
        request.session.pop('shopkeeper_id', None)

    if request.method == 'POST':
        mobile_number = request.POST.get('mobile_number')
        password = request.POST.get('password')

        try:
            shopkeeper = Shopkeeper.objects.get(mobile_number=mobile_number)
        except Shopkeeper.DoesNotExist:
            messages.error(request, "Invalid mobile number or password")
            return redirect('shopkeeper_login')

        if not shopkeeper.check_password(password):
            messages.error(request, "Invalid mobile number or password")
            return redirect('shopkeeper_login')

        # Rotate the session key on login to prevent session fixation,
        # without flushing session data -- a customer may be logged in in
        # the same browser (different tab) and shouldn't get logged out
        # just because a shopkeeper logs in here.
        request.session.cycle_key()
        request.session['shopkeeper_id'] = shopkeeper.id

        if not shopkeeper.is_approved:
            return redirect('shopkeeper_pending')

        return redirect('shopkeeper_dashboard')

    return render(request, 'shops/shopkeeper_login.html')
def shopkeeper_forgot_password_view(request):
    """Step 1: shopkeeper enters their registered email. An OTP is
    generated and emailed to them automatically.

    If the shopkeeper is already logged in (e.g. came here from
    "Change Password" in their profile), only their own registered
    email is accepted — any other email is rejected as invalid.
    """
    logged_in_shopkeeper = _get_session_shopkeeper(request)

    if request.method == 'POST':
        email = request.POST.get('email', '').strip()

        if logged_in_shopkeeper and email.lower() != logged_in_shopkeeper.email.lower():
            messages.error(request, "Invalid email address. Please use your registered login email.")
            return redirect('shopkeeper_forgot_password')

        # .first() rather than .get(): email uniqueness is enforced
        # case-insensitively at signup/edit now, but this stays tolerant of
        # any case-variant duplicates that predate that check.
        shopkeeper = Shopkeeper.objects.filter(email__iexact=email).first()
        if not shopkeeper:
            messages.error(request, "No shop account found with that email address")
            return redirect('shopkeeper_forgot_password')

        _issue_shopkeeper_reset_otp(shopkeeper)

        request.session['shop_reset_id'] = shopkeeper.id
        request.session.pop('shop_reset_otp_attempts', None)
        messages.success(request, "An OTP has been sent to your email address.")
        return redirect('shopkeeper_verify_otp')

    return render(request, 'shops/forgot_password.html', {
        'logged_in_email': logged_in_shopkeeper.email if logged_in_shopkeeper else '',
    })


MAX_OTP_ATTEMPTS = 5


def shopkeeper_verify_otp_view(request):
    """Step 2: shopkeeper enters the OTP that was emailed to them."""
    shop_id = request.session.get('shop_reset_id')
    if not shop_id:
        messages.error(request, "Please enter your email address first")
        return redirect('shopkeeper_forgot_password')

    try:
        shopkeeper = Shopkeeper.objects.get(id=shop_id)
    except Shopkeeper.DoesNotExist:
        request.session.pop('shop_reset_id', None)
        return redirect('shopkeeper_forgot_password')

    if request.method == 'POST':
        entered_otp = request.POST.get('otp', '').strip()

        if bump_otp_attempts(request, 'shop_reset_otp_attempts', MAX_OTP_ATTEMPTS):
            clear_otp(shopkeeper)
            request.session.pop('shop_reset_otp_attempts', None)
            messages.error(request, "Too many incorrect attempts. Please request a new OTP.")
            return redirect('shopkeeper_forgot_password')

        result = verify_and_consume_otp(shopkeeper, entered_otp)
        if result == 'invalid':
            messages.error(request, "Invalid OTP")
            return redirect('shopkeeper_verify_otp')
        if result == 'expired':
            messages.error(request, "OTP has expired. Please request a new one.")
            return redirect('shopkeeper_forgot_password')

        request.session.pop('shop_reset_otp_attempts', None)
        request.session['shop_reset_otp_verified'] = True
        return redirect('shopkeeper_reset_password')

    return render(request, 'shops/verify_otp.html', {'shopkeeper': shopkeeper})
def shopkeeper_resend_otp_view(request):
    """Resend a fresh OTP to the shopkeeper without going back to the email step."""
    shop_id = request.session.get('shop_reset_id')
    if not shop_id:
        messages.error(request, "Please enter your email address first")
        return redirect('shopkeeper_forgot_password')

    try:
        shopkeeper = Shopkeeper.objects.get(id=shop_id)
    except Shopkeeper.DoesNotExist:
        request.session.pop('shop_reset_id', None)
        return redirect('shopkeeper_forgot_password')

    _issue_shopkeeper_reset_otp(shopkeeper)
    request.session.pop('shop_reset_otp_attempts', None)

    messages.success(request, "A new OTP has been sent to your email address.")
    return redirect('shopkeeper_verify_otp')


def shopkeeper_reset_password_view(request):
    """Step 3: shopkeeper sets a new password, only after OTP verification."""
    shop_id = request.session.get('shop_reset_id')
    otp_verified = request.session.get('shop_reset_otp_verified')

    if not shop_id or not otp_verified:
        messages.error(request, "Please verify your OTP first")
        return redirect('shopkeeper_forgot_password')

    try:
        shopkeeper = Shopkeeper.objects.get(id=shop_id)
    except Shopkeeper.DoesNotExist:
        request.session.pop('shop_reset_id', None)
        request.session.pop('shop_reset_otp_verified', None)
        return redirect('shopkeeper_forgot_password')

    if request.method == 'POST':
        new_password = request.POST.get('new_password', '')
        confirm_password = request.POST.get('confirm_password', '')

        if not is_valid_password(new_password):
            messages.error(request, "Password must be at least 6 characters and include a letter and a number")
            return redirect('shopkeeper_reset_password')

        if new_password != confirm_password:
            messages.error(request, "Passwords do not match")
            return redirect('shopkeeper_reset_password')

        shopkeeper.set_password(new_password)
        shopkeeper.save(update_fields=['password'])

        request.session.pop('shop_reset_id', None)
        request.session.pop('shop_reset_otp_verified', None)

        messages.success(request, "Password reset successfully. Please log in.")
        return redirect('shopkeeper_login')

    return render(request, 'shops/reset_password.html', {'shopkeeper': shopkeeper})


def shopkeeper_logout_view(request):
    # Only clear this role's own key -- don't flush the whole session,
    # or a customer logged in in the same browser (different tab)
    # would get logged out too.
    request.session.pop('shopkeeper_id', None)
    request.session.cycle_key()
    return redirect('landing')


@never_cache
def shopkeeper_pending_view(request):
    shopkeeper = _get_session_shopkeeper(request)
    if not shopkeeper:
        return redirect('shopkeeper_login')
    if shopkeeper.is_approved:
        return redirect('shopkeeper_dashboard')
    return render(request, 'shops/shopkeeper_pending.html', {'shopkeeper': shopkeeper})


@never_cache
def shopkeeper_dashboard_view(request):
    shopkeeper = _get_session_shopkeeper(request)
    if not shopkeeper:
        return redirect('shopkeeper_login')
    if not shopkeeper.is_approved:
        return redirect('shopkeeper_pending')

    products = shopkeeper.products.filter(is_active=True)
    total_products = products.count()
    out_of_stock = products.filter(stock=0).count()
    # low_stock: stock > 0 but at/under threshold (out-of-stock items aren't "low", they're out)
    low_stock = sum(1 for p in products if p.stock > 0 and p.is_low_stock)

    new_orders = Order.objects.filter(shopkeeper=shopkeeper, status='placed').count()

    # Shop open/closed status based on opening_time / closing_time
    now_time = timezone.localtime().time()
    if shopkeeper.opening_time <= shopkeeper.closing_time:
        is_open = shopkeeper.opening_time <= now_time <= shopkeeper.closing_time
    else:
        # overnight hours, e.g. 8 PM - 6 AM
        is_open = now_time >= shopkeeper.opening_time or now_time <= shopkeeper.closing_time

    context = {
        'shopkeeper': shopkeeper,
        'total_products': total_products,
        'out_of_stock': out_of_stock,
        'low_stock': low_stock,
        'new_orders': new_orders,
        'is_open': is_open,
        'recent_products': products.order_by('-created_at')[:3],
    }
    return render(request, 'shops/shopkeeper_dashboard.html', context)


@never_cache
def shop_orders_view(request):
    shopkeeper = _get_session_shopkeeper(request)
    if not shopkeeper:
        return redirect('shopkeeper_login')
    if not shopkeeper.is_approved:
        return redirect('shopkeeper_pending')

    all_orders_qs = Order.objects.filter(shopkeeper=shopkeeper)

    status_counts = {
        'all': all_orders_qs.count(),
        'placed': all_orders_qs.filter(status='placed').count(),
        'confirmed': all_orders_qs.filter(status='confirmed').count(),
        'packed': all_orders_qs.filter(status='packed').count(),
        'out_for_delivery': all_orders_qs.filter(status='out_for_delivery').count(),
        'delivered': all_orders_qs.filter(status='delivered').count(),
        'cancelled': all_orders_qs.filter(status='cancelled').count(),
    }

    selected_status = request.GET.get('status', 'all')
    if selected_status not in status_counts:
        selected_status = 'all'

    orders_qs = all_orders_qs
    if selected_status != 'all':
        orders_qs = orders_qs.filter(status=selected_status)

    orders = list(
        orders_qs
        .select_related('customer')
        .prefetch_related(
            Prefetch('items', queryset=OrderItem.objects.select_related('product'))
        )
        .order_by('-created_at')
    )
    for order in orders:
        order.next_status = _next_status_map(order).get(order.status)

    context = {
        'shopkeeper': shopkeeper,
        'orders': orders,
        'status_counts': status_counts,
        'selected_status': selected_status,
    }
    return render(request, 'shops/shop_orders.html', context)


@never_cache
def update_order_status_view(request, pk):
    shopkeeper = _get_session_shopkeeper(request)
    if not shopkeeper:
        return redirect('shopkeeper_login')
    if not shopkeeper.is_approved:
        return redirect('shopkeeper_pending')
    order = get_object_or_404(Order, pk=pk, shopkeeper=shopkeeper)

    if request.method == 'POST':
        action = request.POST.get('action')

        if action == 'cancel':
            # Lock the order row and re-check its status under the lock, so
            # a near-simultaneous cancel from the customer's side can't race
            # this one into restocking the same order twice.
            with transaction.atomic():
                locked_order = Order.objects.select_for_update().get(pk=order.pk)
                cancelled = locked_order.status in _cancellable_statuses(order)
                if cancelled:
                    # Stock is deducted the moment the order is placed (see
                    # apps.accounts.views.checkout_view), so any cancellation
                    # -- at any status -- needs to give that stock back.
                    _restock_order_items(order)
                    locked_order.status = 'cancelled'
                    locked_order.save(update_fields=['status'])

            if cancelled:
                messages.success(request, f"Order #{order.shop_order_number} was cancelled.")
                Notification.notify_customer(
                    order.customer, 'order_cancelled',
                    "Order cancelled",
                    f"Your order #{order.shop_order_number} from {shopkeeper.shop_name} was cancelled by the shop.",
                    order=order,
                    context={'order_number': order.shop_order_number, 'shop_name': shopkeeper.shop_name},
                )
            else:
                messages.error(request, "This order can no longer be cancelled.")
        else:
            next_status = _next_status_map(order).get(order.status)
            if next_status:
                order.status = next_status
                order.save(update_fields=['status'])
                messages.success(request, f"Order #{order.shop_order_number} {_action_labels(order)[next_status]}.")

                status_notif_titles = {
                    'confirmed': ("Order confirmed", "has been confirmed by the shop."),
                    'packed': ("Order packed", "has been packed and will be ready soon."),
                    'out_for_delivery': ("Out for delivery", "is out for delivery."),
                    'delivered': ("Order delivered", "has been delivered. Enjoy!"),
                }
                if next_status in status_notif_titles:
                    title, phrase = status_notif_titles[next_status]
                    Notification.notify_customer(
                        order.customer, f'order_{next_status}',
                        title,
                        f"Your order #{order.shop_order_number} from {shopkeeper.shop_name} {phrase}",
                        order=order,
                        context={'order_number': order.shop_order_number, 'shop_name': shopkeeper.shop_name},
                    )
            else:
                messages.error(request, "This order's status can't be advanced further.")

    filter_param = request.POST.get('current_filter', 'all')
    query = '' if filter_param == 'all' else f"?status={filter_param}"
    return redirect(f"{reverse('shop_orders')}{query}#order-{order.pk}")

@never_cache
def sales_report_view(request):
    shopkeeper = _get_session_shopkeeper(request)
    if not shopkeeper:
        return redirect('shopkeeper_login')
    if not shopkeeper.is_approved:
        return redirect('shopkeeper_pending')

    online_orders = Order.objects.filter(shopkeeper=shopkeeper, status='delivered')
    online_total = online_orders.aggregate(total=Sum('total_amount'))['total'] or 0
    online_count = online_orders.count()

    offline_sales = list(
        OfflineSale.objects.filter(shopkeeper=shopkeeper).select_related('product')[:50]
    )
    offline_total = OfflineSale.objects.filter(shopkeeper=shopkeeper).aggregate(
        total=Sum('total_amount')
    )['total'] or 0
    offline_count = OfflineSale.objects.filter(shopkeeper=shopkeeper).count()

    context = {
        'shopkeeper': shopkeeper,
        'online_total': online_total,
        'online_count': online_count,
        'offline_sales': offline_sales,
        'offline_total': offline_total,
        'offline_count': offline_count,
        'grand_total': (online_total or 0) + (offline_total or 0),
    }
    return render(request, 'shops/sales_report.html', context)


@never_cache
def add_offline_sale_view(request):
    shopkeeper = _get_session_shopkeeper(request)
    if not shopkeeper:
        return redirect('shopkeeper_login')
    if not shopkeeper.is_approved:
        return redirect('shopkeeper_pending')

    products = shopkeeper.products.filter(is_active=True, stock__gt=0).order_by('name')

    if request.method == 'POST':
        product_id = request.POST.get('product')
        manual_name = request.POST.get('product_name', '').strip()
        quantity_raw = request.POST.get('quantity', '').strip()
        price_raw = request.POST.get('unit_price', '').strip()
        sale_date_raw = request.POST.get('sale_date', '').strip()
        sale_hour_raw = request.POST.get('sale_hour', '').strip()
        sale_minute_raw = request.POST.get('sale_minute', '').strip()
        notes = request.POST.get('notes', '').strip()

        product = None
        if product_id:
            product = Product.objects.filter(pk=product_id, shopkeeper=shopkeeper).first()

        product_name = product.name if product else manual_name

        error = None
        if not product_name:
            error = "Enter a product name or pick one from your catalog."

        quantity = None
        if not error:
            try:
                quantity = int(quantity_raw)
                if quantity <= 0:
                    raise ValueError
            except (TypeError, ValueError):
                error = "Enter a valid quantity."

        unit_price = None
        if not error:
            try:
                unit_price = Decimal(price_raw)
                if unit_price < 0:
                    raise InvalidOperation
            except (TypeError, InvalidOperation):
                error = "Enter a valid price."

        if not error:
            sold_at = timezone.now()
            if sale_date_raw:
                try:
                    hour24 = int(sale_hour_raw) if sale_hour_raw else 0
                    minute = int(sale_minute_raw) if sale_minute_raw else 0
                    naive = datetime.strptime(sale_date_raw, '%Y-%m-%d').replace(
                        hour=hour24, minute=minute
                    )
                    sold_at = timezone.make_aware(naive) if timezone.is_naive(naive) else naive
                except (ValueError, TypeError):
                    sold_at = timezone.now()

            # Lock the product row (if any) so a concurrent offline sale or
            # online order against the same product can't race this check.
            with transaction.atomic():
                if product:
                    product = Product.objects.select_for_update().get(pk=product.pk)
                    if product.stock < quantity:
                        error = f"Only {product.stock} in stock for {product.name}."

                if not error:
                    OfflineSale.objects.create(
                        shopkeeper=shopkeeper,
                        product=product,
                        product_name=product_name,
                        quantity=quantity,
                        unit_price=unit_price,
                        sold_at=sold_at,
                        notes=notes,
                    )

                    if product:
                        product.stock = F('stock') - quantity
                        product.save(update_fields=['stock'])

            if not error:
                messages.success(request, f"Recorded offline sale of {product_name}.")
                return redirect('sales_report')

        messages.error(request, error)

    context = {
        'shopkeeper': shopkeeper,
        'products': products,
        'today': timezone.localdate(),
    }
    return render(request, 'shops/add_offline_sale.html', context)
ORDER_NEXT_STATUS_DELIVERY = {
    'placed': 'confirmed',
    'confirmed': 'out_for_delivery',
    'out_for_delivery': 'delivered',
}
ORDER_NEXT_STATUS_PICKUP = {
    'placed': 'packed',
    'packed': 'delivered',
}
ORDER_ACTION_LABELS_DELIVERY = {
    'confirmed': 'confirmed',
    'out_for_delivery': 'marked out for delivery',
    'delivered': 'marked delivered',
    'cancelled': 'cancelled',
}
ORDER_ACTION_LABELS_PICKUP = {
    'packed': 'packed',
    'delivered': 'marked picked up',
    'cancelled': 'cancelled',
}
CANCELLABLE_STATUSES_DELIVERY = ('placed', 'confirmed')
CANCELLABLE_STATUSES_PICKUP = ('placed', 'packed')


def _deduct_order_items(order, shopkeeper, request=None):
    """Reduce product stock for each item in the order. Called once, at the
    moment the customer places the order (see apps.accounts.views.checkout_view)
    -- not when the shopkeeper later confirms it. Locks each product row so
    two concurrent checkouts can't push stock negative, and clamps at 0
    (rather than crashing) if a product somehow doesn't have enough left."""
    with transaction.atomic():
        for item in order.items.select_related('product'):
            product = Product.objects.select_for_update().get(pk=item.product_id)
            original_stock = product.stock
            shortfall = max(item.quantity - original_stock, 0)
            new_stock = max(original_stock - item.quantity, 0)
            product.stock = new_stock
            product.save(update_fields=['stock'])

            if shortfall > 0 and request is not None:
                messages.warning(
                    request,
                    f"Heads up: {product.name} only had {original_stock} left in stock, "
                    f"short by {shortfall} for this order."
                )

            if new_stock <= 0:
                Notification.notify_shopkeeper(
                    shopkeeper, 'out_of_stock',
                    "Out of stock",
                    f"{product.name} is now out of stock.",
                    product=product,
                    context={'product_name': product.name},
                )
            elif new_stock <= product.low_stock_threshold:
                Notification.notify_shopkeeper(
                    shopkeeper, 'low_stock',
                    "Low stock alert",
                    f"{product.name} is running low — only {new_stock} left.",
                    product=product,
                    context={'product_name': product.name, 'stock': new_stock},
                )


def _restock_order_items(order):
    """Give stock back for each item in the order. Called when a
    confirmed/packed order is cancelled after stock was already deducted."""
    with transaction.atomic():
        for item in order.items.select_related('product'):
            product = item.product
            product.stock = F('stock') + item.quantity
            product.save(update_fields=['stock'])
            product.refresh_from_db(fields=['stock'])
            notify_back_in_stock(product)


def _next_status_map(order):
    return ORDER_NEXT_STATUS_PICKUP if order.fulfillment_method == 'pickup' else ORDER_NEXT_STATUS_DELIVERY


def _action_labels(order):
    return ORDER_ACTION_LABELS_PICKUP if order.fulfillment_method == 'pickup' else ORDER_ACTION_LABELS_DELIVERY


def _cancellable_statuses(order):
    return CANCELLABLE_STATUSES_PICKUP if order.fulfillment_method == 'pickup' else CANCELLABLE_STATUSES_DELIVERY


@never_cache
def shopkeeper_profile_view(request):
    shopkeeper = _get_session_shopkeeper(request)
    if not shopkeeper:
        return redirect('shopkeeper_login')
    if not shopkeeper.is_approved:
        return redirect('shopkeeper_pending')

    # Only offer "switch to customer" when a customer account is
    # registered against this same phone number -- otherwise the link
    # just dead-ends at a login screen for an account that isn't theirs.
    matching_customer = Customer.objects.filter(
        mobile_number=shopkeeper.mobile_number
    ).first()

    context = {
        'shopkeeper': shopkeeper,
        'total_products': shopkeeper.products.filter(is_active=True).count(),
        'total_orders': Order.objects.filter(shopkeeper=shopkeeper).count(),
        'matching_customer': matching_customer,
    }
    return render(request, 'shops/shopkeeper_profile.html', context)


@never_cache
def shopkeeper_edit_profile_view(request):
    shopkeeper = _get_session_shopkeeper(request)
    if not shopkeeper:
        return redirect('shopkeeper_login')
    if not shopkeeper.is_approved:
        return redirect('shopkeeper_pending')

    if request.method == 'POST':
        owner_name = request.POST.get('owner_name', '').strip()
        email = request.POST.get('email', '').strip()
        mobile_number = request.POST.get('mobile_number', '').strip()
        shop_name = request.POST.get('shop_name', '').strip()
        house_number = request.POST.get('house_number', '').strip()
        street = request.POST.get('street', '').strip()
        village = request.POST.get('village', '').strip()
        mandal = request.POST.get('mandal', '').strip()
        district = request.POST.get('district', '').strip()
        state = request.POST.get('state', '').strip()
        pincode = request.POST.get('pincode', '').strip()
        latitude = request.POST.get('latitude', '').strip()
        longitude = request.POST.get('longitude', '').strip()
        opening_time = request.POST.get('opening_time', '')
        closing_time = request.POST.get('closing_time', '')
        delivery_available = request.POST.get('delivery_available') == 'yes'
        delivery_radius_km = request.POST.get('delivery_radius_km', '').strip()
        pickup_available = request.POST.get('pickup_available') == 'yes'
        shop_photo = request.FILES.get('shop_photo')
        shop_logo = request.FILES.get('shop_logo')

        shop_latitude = parse_coord(latitude, -90, 90)
        shop_longitude = parse_coord(longitude, -180, 180)
        # Both or neither -- a lone coordinate is useless and likely a bad submission.
        if (shop_latitude is None) != (shop_longitude is None):
            shop_latitude = None
            shop_longitude = None

        if len(owner_name) < 3:
            messages.error(request, "Please enter a valid owner name")
            return redirect('shopkeeper_edit_profile')

        if not is_valid_email(email):
            messages.error(request, "Enter a valid email address")
            return redirect('shopkeeper_edit_profile')

        if Shopkeeper.objects.filter(email__iexact=email).exclude(pk=shopkeeper.pk).exists():
            messages.error(request, "That email is already in use")
            return redirect('shopkeeper_edit_profile')

        if not is_valid_mobile_number(mobile_number):
            messages.error(request, "Enter a valid 10-digit mobile number")
            return redirect('shopkeeper_edit_profile')

        if Shopkeeper.objects.filter(mobile_number=mobile_number).exclude(pk=shopkeeper.pk).exists():
            messages.error(request, "That mobile number is already in use")
            return redirect('shopkeeper_edit_profile')

        if len(shop_name) < 2:
            messages.error(request, "Please enter your shop name")
            return redirect('shopkeeper_edit_profile')

        if not street or not village or not mandal or not district or not state:
            messages.error(request, "Please fill in all address fields")
            return redirect('shopkeeper_edit_profile')

        if not is_valid_pincode(pincode):
            messages.error(request, "Enter a valid 6-digit pincode")
            return redirect('shopkeeper_edit_profile')

        if not opening_time or not closing_time:
            messages.error(request, "Please select your opening and closing time")
            return redirect('shopkeeper_edit_profile')

        if delivery_available:
            if not delivery_radius_km:
                messages.error(request, "Please enter a delivery radius")
                return redirect('shopkeeper_edit_profile')
            try:
                delivery_radius_km = float(delivery_radius_km)
                if delivery_radius_km <= 0:
                    raise ValueError
            except ValueError:
                messages.error(request, "Enter a valid delivery radius")
                return redirect('shopkeeper_edit_profile')
        else:
            delivery_radius_km = None

        shopkeeper.owner_name = owner_name
        shopkeeper.email = email
        shopkeeper.mobile_number = mobile_number
        shopkeeper.shop_name = shop_name
        shopkeeper.house_number = house_number
        shopkeeper.street = street
        shopkeeper.village = village
        shopkeeper.mandal = mandal
        shopkeeper.district = district
        shopkeeper.state = state
        shopkeeper.pincode = pincode
        shopkeeper.latitude = shop_latitude
        shopkeeper.longitude = shop_longitude
        shopkeeper.opening_time = opening_time
        shopkeeper.closing_time = closing_time
        shopkeeper.delivery_available = delivery_available
        shopkeeper.delivery_radius_km = delivery_radius_km
        shopkeeper.pickup_available = pickup_available
        if shop_photo:
            shopkeeper.shop_photo = shop_photo
        if shop_logo:
            shopkeeper.shop_logo = shop_logo
        shopkeeper.save()

        messages.success(request, "Shop profile updated")
        return redirect('shopkeeper_profile')

    return render(request, 'shops/shopkeeper_edit_profile.html', {'shopkeeper': shopkeeper})


@never_cache
def shopkeeper_change_password_view(request):
    shopkeeper = _get_session_shopkeeper(request)
    if not shopkeeper:
        return redirect('shopkeeper_login')
    if not shopkeeper.is_approved:
        return redirect('shopkeeper_pending')

    if request.method == 'POST':
        current_password = request.POST.get('current_password', '')
        new_password = request.POST.get('new_password', '')
        confirm_password = request.POST.get('confirm_password', '')

        if not shopkeeper.check_password(current_password):
            messages.error(request, "Current password is incorrect")
            return redirect('shopkeeper_change_password')

        if not is_valid_password(new_password):
            messages.error(request, "New password must be at least 6 characters and include a letter and a number")
            return redirect('shopkeeper_change_password')

        if new_password != confirm_password:
            messages.error(request, "New passwords do not match")
            return redirect('shopkeeper_change_password')

        shopkeeper.set_password(new_password)
        shopkeeper.save(update_fields=['password'])

        return render(request, 'shops/shopkeeper_password_changed.html', {'shopkeeper': shopkeeper})

    return render(request, 'shops/shopkeeper_change_password.html', {'shopkeeper': shopkeeper})

@never_cache
def shop_notifications_view(request):
    if not request.session.get('shopkeeper_id'):
        return redirect('shopkeeper_login')

    shopkeeper_id = request.session['shopkeeper_id']
    notifications = list(
        Notification.objects.filter(recipient_type='shopkeeper', shopkeeper_id=shopkeeper_id)
        .select_related('order', 'offer', 'product')[:100]
    )

    Notification.objects.filter(
        recipient_type='shopkeeper', shopkeeper_id=shopkeeper_id, is_read=False
    ).update(is_read=True)

    return render(request, 'shops/shop_notifications.html', {'notifications': notifications})


@require_POST
def delete_shop_notification_view(request, pk):
    if not request.session.get('shopkeeper_id'):
        return redirect('shopkeeper_login')

    shopkeeper_id = request.session['shopkeeper_id']
    Notification.objects.filter(
        pk=pk, recipient_type='shopkeeper', shopkeeper_id=shopkeeper_id
    ).delete()

    return redirect('shop_notifications')


@never_cache
def clear_shop_notifications_confirm_view(request):
    if not request.session.get('shopkeeper_id'):
        return redirect('shopkeeper_login')

    shopkeeper_id = request.session['shopkeeper_id']
    count = Notification.objects.filter(
        recipient_type='shopkeeper', shopkeeper_id=shopkeeper_id
    ).count()

    return render(request, 'shops/clear_shop_notifications_confirm.html', {'count': count})


@require_POST
def clear_shop_notifications_view(request):
    if not request.session.get('shopkeeper_id'):
        return redirect('shopkeeper_login')

    shopkeeper_id = request.session['shopkeeper_id']
    Notification.objects.filter(
        recipient_type='shopkeeper', shopkeeper_id=shopkeeper_id
    ).delete()

    return redirect('shop_notifications')