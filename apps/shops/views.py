from decimal import Decimal, InvalidOperation
from datetime import datetime
from django.contrib.auth import authenticate, login, logout
from django.shortcuts import render, redirect, get_object_or_404
from django.contrib import messages
from django.utils import timezone
from django.utils.translation import gettext as _
from django.urls import reverse
from django.db import transaction
from django.db.models import Sum, Count, F, Prefetch
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST
from .models import Shopkeeper
from apps.geography.models import Village
from apps.accounts.models import Order, OrderItem, Notification
from apps.products.models import ShopProduct
from apps.products.views import notify_back_in_stock
from apps.analytics.models import OfflineSale
from apps.users.models import User, clean_email
from apps.common.validators import (
    is_valid_mobile_number, is_valid_pincode, parse_lat_lng, check_mobile_and_email_uniqueness,
    validate_image_upload,
)
from apps.common.auth_flows import validate_new_password, find_other_role_account
from apps.common import otp_utils, password_reset_flow, password_change_flow, shop_auth
from apps.common.notification_inbox import (
    notification_inbox, delete_notification, clear_notifications_confirm, clear_notifications,
)


_get_session_shopkeeper = shop_auth.get_session_shopkeeper
_require_approved_shopkeeper = shop_auth.require_approved_shopkeeper


def _issue_shopkeeper_reset_otp(shopkeeper, request):
    otp_utils.issue_otp(
        shopkeeper, otp_utils.client_ip(request),
        subject="Your GraminStock shop password reset OTP",
        message="Your OTP to reset your GraminStock shop password is {otp}. It expires in 10 minutes.",
    )



def _validate_shopkeeper_fields(request, shopkeeper=None, joining_user=None):
    """Shared validation for shopkeeper signup and edit-profile: owner
    name, email/mobile format + uniqueness, shop name, required address
    fields, pincode, lat/lng, hours, and delivery radius. Returns
    (data_dict, error_message).

    Pass the existing `shopkeeper` on edit so the email/mobile-number
    uniqueness checks (against User -- they're login identity, not
    Shopkeeper fields) exclude its own current values (and get "already
    in use" wording instead of signup's "already registered"); leave it
    None on signup. Doesn't cover alternate_mobile_number or password --
    edit-profile has no alternate-number field, and password is only
    ever handled by the signup/reset flows, never here.

    Pass `joining_user` on signup instead, when this shop profile is
    being added to an *existing* customer account under the same mobile
    number (see apps.common.auth_flows.find_other_role_account) -- skips
    the mobile/email availability check entirely (the account already
    owns them) and keeps its current mobile_number/email rather than
    whatever was redundantly retyped into those fields.

    The returned dict's 'email'/'mobile_number' go on the linked User,
    not on Shopkeeper itself -- see this function's callers for how
    they're split up and saved. 'email' is already normalized (see
    apps.users.models.clean_email) -- None if not entered, never ''.
    """
    owner_name = request.POST.get('owner_name', '').strip()
    email = clean_email(request.POST.get('email', ''))
    mobile_number = request.POST.get('mobile_number', '').strip()
    shop_name = request.POST.get('shop_name', '').strip()
    house_number = request.POST.get('house_number', '').strip()
    street = request.POST.get('street', '').strip()
    village_id = request.POST.get('village', '').strip()
    pincode = request.POST.get('pincode', '').strip()
    latitude = request.POST.get('latitude', '').strip()
    longitude = request.POST.get('longitude', '').strip()
    opening_time = request.POST.get('opening_time', '')
    closing_time = request.POST.get('closing_time', '')
    delivery_available = request.POST.get('delivery_available') == 'yes'
    delivery_radius_km = request.POST.get('delivery_radius_km', '').strip()
    pickup_available = request.POST.get('pickup_available') == 'yes'

    if len(owner_name) < 3:
        return None, "Please enter a valid owner name"

    if joining_user:
        email = joining_user.email
        mobile_number = joining_user.mobile_number
    else:
        error = check_mobile_and_email_uniqueness(
            User, mobile_number, email, instance=shopkeeper.user if shopkeeper else None,
        )
        if error:
            return None, error

    if len(shop_name) < 2:
        return None, "Please enter your shop name"

    if not street:
        return None, "Please enter your street"

    try:
        village = Village.objects.select_related('panchayat__mandal__district__state').get(pk=village_id)
    except (Village.DoesNotExist, ValueError, TypeError):
        return None, "Please select your village"

    if not is_valid_pincode(pincode):
        return None, "Enter a valid 6-digit pincode"

    # Location is optional but recommended -- powers the nearby-shop map.
    shop_latitude, shop_longitude = parse_lat_lng(latitude, longitude)

    if not opening_time or not closing_time:
        return None, "Please select your opening and closing time"
    if opening_time == closing_time:
        return None, "Opening and closing time cannot be the same"

    if delivery_available:
        if not delivery_radius_km:
            return None, "Please enter a delivery radius"
        try:
            # Decimal, not float -- delivery_radius_km ends up straight in a
            # DecimalField (see _validate_product_fields for the same fix
            # applied to product price).
            delivery_radius_km = Decimal(delivery_radius_km)
            if delivery_radius_km <= 0:
                raise InvalidOperation
        except InvalidOperation:
            return None, "Enter a valid delivery radius"
    else:
        delivery_radius_km = None  # not needed when delivery is off

    return {
        'owner_name': owner_name,
        'email': email,
        'mobile_number': mobile_number,
        'shop_name': shop_name,
        'house_number': house_number,
        'street': street,
        'village': village,
        'pincode': pincode,
        'latitude': shop_latitude,
        'longitude': shop_longitude,
        'opening_time': opening_time,
        'closing_time': closing_time,
        'delivery_available': delivery_available,
        'delivery_radius_km': delivery_radius_km,
        'pickup_available': pickup_available,
    }, None


def shopkeeper_signup_view(request):
    if request.method == 'POST':
        mobile_number_input = request.POST.get('mobile_number', '').strip()
        alternate_mobile_number = request.POST.get('alternate_mobile_number', '').strip()
        password = request.POST.get('password', '')
        confirm_password = request.POST.get('confirm_password', '')
        shop_photo = request.FILES.get('shop_photo')
        shop_logo = request.FILES.get('shop_logo')

        photo_error = validate_image_upload(shop_photo) or validate_image_upload(shop_logo)
        if photo_error:
            messages.error(request, photo_error)
            return redirect('shops:shopkeeper_signup')

        # Alternate mobile number is optional -- only validate if the shopkeeper entered one
        if alternate_mobile_number and not is_valid_mobile_number(alternate_mobile_number):
            messages.error(request, "Enter a valid 10-digit alternate mobile number")
            return redirect('shops:shopkeeper_signup')

        # A customer account already registered under this number, who
        # also wants to run a shop here, joins that same account instead
        # of being blocked as "already registered" -- see
        # find_other_role_account. Its own existing password (not a
        # fresh one) proves it's really them, so the strength check below
        # only ever runs for a genuinely new account.
        existing_user, join_error = find_other_role_account(
            request, mobile_number_input, password, has_role_attr='is_shop_owner',
            wrong_password_message=(
                "That mobile number already has a Customer account registered. "
                "Enter its password to add a Shop Owner profile to the same account."
            ),
        )
        if join_error:
            messages.error(request, join_error)
            return redirect('shops:shopkeeper_signup')

        if not existing_user and not validate_new_password(
            request, password, confirm_password,
            "Password must be at least 6 characters and include a letter and a number",
        ):
            return redirect('shops:shopkeeper_signup')

        data, error = _validate_shopkeeper_fields(request, joining_user=existing_user)
        if error:
            messages.error(request, error)
            return redirect('shops:shopkeeper_signup')

        email = data.pop('email')
        mobile_number = data.pop('mobile_number')
        if existing_user:
            user = existing_user
            messages.success(request, "Shop Owner profile added to your account.")
        else:
            user = User.objects.create_user(mobile_number=mobile_number, email=email, password=password)
        Shopkeeper.objects.create(
            user=user,
            alternate_mobile_number=alternate_mobile_number,
            shop_photo=shop_photo,
            shop_logo=shop_logo,
            **data,
        )

        login(request, user)
        return redirect('shops:shopkeeper_pending')

    js_messages = {
        'streetMap': _('Street map'),
        'satellite': _('Satellite'),
        'pinMovedUpdating': _('Pin moved. Updating address...'),
        'locationUpdatedCheck': _('Location updated. Please check the address fields below.'),
        'pinPlacedUpdating': _('Pin placed. Updating address...'),
        'locationSetCheck': _('Location set. Please check the address fields below.'),
        'noGeoSupport': _('Location is not supported on this browser.'),
        'detecting': _('Detecting...'),
        'findingLocation': _('Finding your location...'),
        'locationCaptured': '\U0001F4CD ' + _('Location captured'),
        'locationCapturedFilling': _('Location captured. Filling address...'),
        'addressFilledNoHouseNumber': _('Address filled. Map data has no house/shop number for this spot -- please type it in manually.'),
        'locationCapturedDragPin': _('Location captured. Drag the pin if it is not exact.'),
        'couldNotAccessTapMap': _('Could not access your location. Tap the map to set it manually.'),
        'detectMyLocation': '\U0001F4CD ' + _('Detect my current location'),
        'villageGuessed': _('Village auto-selected from your location -- please confirm it is correct.'),
    }
    return render(request, 'shops/shopkeeper_signup.html', {
        'villages': Village.for_dropdown(), 'js_messages': js_messages,
    })


def shopkeeper_login_view(request):
    # Already logged in (returning visit) -> skip login, go straight to
    # the dashboard (or the pending screen if not yet approved).
    if request.user.is_authenticated and request.user.is_shop_owner:
        shopkeeper = request.user.shopkeeper
        if not shopkeeper.is_approved:
            return redirect('shops:shopkeeper_pending')
        return redirect('shops:shopkeeper_dashboard')

    if request.method == 'POST':
        mobile_number = request.POST.get('mobile_number')
        password = request.POST.get('password')

        user = authenticate(request, username=mobile_number, password=password)
        # A customer-only account (no shop-owner profile) can't log in
        # here even with a correct password -- same "wrong door" wording
        # as an unrecognized number, so this can't be used to test which
        # numbers are registered as shops.
        if user is None or not user.is_shop_owner:
            messages.error(request, "Invalid mobile number or password")
            return redirect('shops:shopkeeper_login')

        # login() rotates the session key itself (session fixation
        # protection) without flushing session data -- a customer profile
        # on this same account, or a customer logged in in another tab,
        # stays logged in.
        login(request, user)
        shopkeeper = user.shopkeeper

        if not shopkeeper.is_approved:
            return redirect('shops:shopkeeper_pending')

        return redirect('shops:shopkeeper_dashboard')

    return render(request, 'shops/shopkeeper_login.html')
def shopkeeper_forgot_password_view(request):
    """Step 1: shopkeeper enters their registered email. An OTP is
    generated and emailed to them automatically."""
    return password_reset_flow.forgot_password_view(
        request, model=User,
        id_session_key='shop_reset_id',
        forgot_password_url='shops:shopkeeper_forgot_password', verify_otp_url='shops:shopkeeper_verify_otp',
        login_url='shops:shopkeeper_login', template='shared/forgot_password.html',
        issue_otp_fn=_issue_shopkeeper_reset_otp,
        intro_text=_("Enter the email address linked to your shop account. We'll send you an OTP."),
    )


def shopkeeper_verify_otp_view(request):
    """Step 2: shopkeeper enters the OTP that was emailed to them."""
    return password_reset_flow.verify_otp_view(
        request, model=User, id_session_key='shop_reset_id',
        verified_session_key='shop_reset_otp_verified',
        forgot_password_url='shops:shopkeeper_forgot_password', verify_otp_url='shops:shopkeeper_verify_otp',
        resend_otp_url='shops:shopkeeper_resend_otp',
        reset_password_url='shops:shopkeeper_reset_password', template='shared/verify_otp.html',
        context_key='shopkeeper',
    )


@require_POST
def shopkeeper_resend_otp_view(request):
    """Resend a fresh OTP to the shopkeeper without going back to the
    email step. Subject to the same resend cooldown and rate limit as the
    initial request (see apps.common.otp_utils.issue_blocked)."""
    return password_reset_flow.resend_otp_view(
        request, model=User, id_session_key='shop_reset_id',
        forgot_password_url='shops:shopkeeper_forgot_password', verify_otp_url='shops:shopkeeper_verify_otp',
        issue_otp_fn=_issue_shopkeeper_reset_otp,
    )


def shopkeeper_reset_password_view(request):
    """Step 3: shopkeeper sets a new password, only after OTP verification."""
    return password_reset_flow.reset_password_view(
        request, model=User, id_session_key='shop_reset_id',
        verified_session_key='shop_reset_otp_verified',
        forgot_password_url='shops:shopkeeper_forgot_password', reset_password_url='shops:shopkeeper_reset_password',
        login_url='shops:shopkeeper_login', template='shared/reset_password.html', context_key='shopkeeper',
    )


def shopkeeper_logout_view(request):
    # Signs the whole account out, including a customer profile on the
    # same account -- there's only one login/session now, not two
    # independent ones to juggle.
    logout(request)
    return redirect('accounts:landing')


@never_cache
def shopkeeper_pending_view(request):
    shopkeeper = _get_session_shopkeeper(request)
    if not shopkeeper:
        return redirect('shops:shopkeeper_login')
    if shopkeeper.is_approved:
        return redirect('shops:shopkeeper_dashboard')
    return render(request, 'shops/shopkeeper_pending.html', {'shopkeeper': shopkeeper})


@never_cache
def shopkeeper_dashboard_view(request):
    shopkeeper, bounce = _require_approved_shopkeeper(request)
    if bounce:
        return bounce

    # One query for the whole (small, per-shop) product list, reused for
    # every count below plus recent_products -- was 4 separate queries
    # over the same table (count(), filter().count(), a Python loop that
    # implicitly re-ran the queryset, and a final order_by()[:3] slice).
    products = list(
        shopkeeper.shop_products.filter(is_active=True)
        .select_related('product', 'product__category')
        .order_by('-created_at')
    )
    total_products = len(products)
    out_of_stock = sum(1 for p in products if p.stock == 0)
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
        'recent_products': products[:3],
    }
    return render(request, 'shops/shopkeeper_dashboard.html', context)


@never_cache
def shop_orders_view(request):
    shopkeeper, bounce = _require_approved_shopkeeper(request)
    if bounce:
        return bounce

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
    # OrderItem.product is the shared catalogue item, which is usually
    # blank for photo (shopkeepers upload their photo onto their own
    # ShopProduct listing, not the shared catalogue entry) -- every order
    # here is this same shopkeeper's, so one query covers every item's
    # photo across every order on the page.
    item_product_ids = {item.product_id for order in orders for item in order.items.all()}
    shop_products_by_product = {
        sp.product_id: sp
        for sp in ShopProduct.objects.filter(
            shopkeeper=shopkeeper, product_id__in=item_product_ids
        ).select_related('product')
    }
    for order in orders:
        order.next_status = _next_status_map(order).get(order.status)
        for item in order.items.all():
            shop_product = shop_products_by_product.get(item.product_id)
            item.photo = shop_product.photo if shop_product else None

    context = {
        'shopkeeper': shopkeeper,
        'orders': orders,
        'status_counts': status_counts,
        'selected_status': selected_status,
    }
    return render(request, 'shops/shop_orders.html', context)


@never_cache
def update_order_status_view(request, pk):
    shopkeeper, bounce = _require_approved_shopkeeper(request)
    if bounce:
        return bounce
    order = get_object_or_404(Order, pk=pk, shopkeeper=shopkeeper)

    if request.method == 'POST':
        action = request.POST.get('action')

        if action == 'cancel':
            cancelled = cancel_order_if_allowed(order, _cancellable_statuses(order))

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
    return redirect(f"{reverse('shops:shop_orders')}{query}#order-{order.pk}")

@never_cache
def sales_report_view(request):
    shopkeeper, bounce = _require_approved_shopkeeper(request)
    if bounce:
        return bounce

    online_orders = Order.objects.filter(shopkeeper=shopkeeper, status='delivered')
    online_total = online_orders.aggregate(total=Sum('total_amount'))['total'] or 0
    online_count = online_orders.count()

    offline_sales = list(
        OfflineSale.objects.filter(shopkeeper=shopkeeper).select_related('product')[:50]
    )
    offline_stats = OfflineSale.objects.filter(shopkeeper=shopkeeper).aggregate(
        total=Sum('total_amount'), count=Count('id')
    )
    offline_total = offline_stats['total'] or 0
    offline_count = offline_stats['count']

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
    shopkeeper, bounce = _require_approved_shopkeeper(request)
    if bounce:
        return bounce

    products = shopkeeper.shop_products.filter(is_active=True, stock__gt=0).select_related('product').order_by('product__name')

    if request.method == 'POST':
        product_id = request.POST.get('product')
        manual_name = request.POST.get('product_name', '').strip()
        quantity_raw = request.POST.get('quantity', '').strip()
        price_raw = request.POST.get('unit_price', '').strip()
        sale_date_raw = request.POST.get('sale_date', '').strip()
        sale_hour_raw = request.POST.get('sale_hour', '').strip()
        sale_minute_raw = request.POST.get('sale_minute', '').strip()
        notes = request.POST.get('notes', '').strip()

        # `product_id` here is a ShopProduct pk (this shop's own listing),
        # since that's what carries stock -- OfflineSale.product itself
        # still points at the shared catalogue Product.
        shop_product = None
        if product_id:
            shop_product = ShopProduct.objects.filter(pk=product_id, shopkeeper=shopkeeper).select_related('product').first()

        product_name = shop_product.name if shop_product else manual_name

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

            # Lock the shop-product row (if any) so a concurrent offline sale
            # or online order against the same listing can't race this check.
            with transaction.atomic():
                if shop_product:
                    shop_product = ShopProduct.objects.select_related('product').select_for_update().get(pk=shop_product.pk)
                    if shop_product.stock < quantity:
                        error = f"Only {shop_product.stock} in stock for {shop_product.name}."

                if not error:
                    OfflineSale.objects.create(
                        shopkeeper=shopkeeper,
                        product=shop_product.product if shop_product else None,
                        product_name=product_name,
                        quantity=quantity,
                        unit_price=unit_price,
                        sold_at=sold_at,
                        notes=notes,
                    )

                    if shop_product:
                        shop_product.stock = F('stock') - quantity
                        shop_product.save(update_fields=['stock'])

            if not error:
                messages.success(request, f"Recorded offline sale of {product_name}.")
                return redirect('shops:sales_report')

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


class InsufficientStockError(Exception):
    """Raised by _deduct_order_items when a product's locked stock is less
    than the order item's quantity -- should never happen given callers
    are expected to have already re-checked stock under the same lock."""


def _deduct_order_items(order, shopkeeper):
    """Reduce product stock for each item in the order. Called once, at the
    moment the customer places the order (see apps.accounts.views.checkout_view),
    immediately after checkout_view has already re-verified sufficient stock
    for every item under this same row lock. Raises InsufficientStockError
    instead of silently clamping to 0 if a shortfall is found anyway --
    that would mean the caller's own stock check was bypassed or raced, and
    the whole order should roll back rather than record a sale for stock
    that was never actually deducted."""
    with transaction.atomic():
        for item in order.items.all():
            # item.product_id is the shared catalogue item -- stock lives
            # on this shop's own listing of it.
            shop_product = ShopProduct.objects.select_related('product').select_for_update().get(
                shopkeeper=shopkeeper, product_id=item.product_id
            )
            if item.quantity > shop_product.stock:
                raise InsufficientStockError(
                    f"Cannot deduct {item.quantity} of {shop_product.name}: only {shop_product.stock} in stock."
                )
            new_stock = shop_product.stock - item.quantity
            shop_product.stock = new_stock
            shop_product.save(update_fields=['stock'])

            if new_stock <= 0:
                Notification.notify_shopkeeper(
                    shopkeeper, 'out_of_stock',
                    "Out of stock",
                    f"{shop_product.name} is now out of stock.",
                    product=shop_product.product,
                    context={'product_name': shop_product.name},
                )
            elif new_stock <= shop_product.low_stock_threshold:
                Notification.notify_shopkeeper(
                    shopkeeper, 'low_stock',
                    "Low stock alert",
                    f"{shop_product.name} is running low — only {new_stock} left.",
                    product=shop_product.product,
                    context={'product_name': shop_product.name, 'stock': new_stock},
                )


def _restock_order_items(order):
    """Give stock back for each item in the order. Called when a
    confirmed/packed order is cancelled after stock was already deducted."""
    with transaction.atomic():
        for item in order.items.all():
            # The shop may no longer carry this catalogue item at all by
            # the time an old order gets cancelled (they can remove a
            # ShopProduct outright now, unlike the old shop-owned Product,
            # which past orders used to PROTECT against deleting) -- if so,
            # there's no listing left to restock.
            shop_product = ShopProduct.objects.filter(
                shopkeeper=order.shopkeeper, product_id=item.product_id
            ).first()
            if not shop_product:
                continue
            shop_product.stock = F('stock') + item.quantity
            shop_product.save(update_fields=['stock'])
            shop_product.refresh_from_db(fields=['stock'])
            notify_back_in_stock(shop_product)


def cancel_order_if_allowed(order, cancellable_statuses):
    """Locks `order`, re-checks its status is still cancellable under that
    lock (so a near-simultaneous cancel from the other side -- customer or
    shopkeeper -- can't double-restock the same order), and if so restocks
    its items and marks it cancelled. Returns True if it was cancelled,
    False if it had already moved past a cancellable status."""
    with transaction.atomic():
        locked_order = Order.objects.select_for_update().get(pk=order.pk)
        cancelled = locked_order.status in cancellable_statuses
        if cancelled:
            _restock_order_items(order)
            locked_order.status = 'cancelled'
            locked_order.save(update_fields=['status'])
    return cancelled


def _next_status_map(order):
    return ORDER_NEXT_STATUS_PICKUP if order.fulfillment_method == 'pickup' else ORDER_NEXT_STATUS_DELIVERY


def _action_labels(order):
    return ORDER_ACTION_LABELS_PICKUP if order.fulfillment_method == 'pickup' else ORDER_ACTION_LABELS_DELIVERY


def _cancellable_statuses(order):
    return CANCELLABLE_STATUSES_PICKUP if order.fulfillment_method == 'pickup' else CANCELLABLE_STATUSES_DELIVERY


@never_cache
def shopkeeper_profile_view(request):
    shopkeeper, bounce = _require_approved_shopkeeper(request)
    if bounce:
        return bounce

    # Only offer "switch to customer" when this same account also holds a
    # customer profile.
    matching_customer = getattr(shopkeeper.user, 'customer', None)

    context = {
        'shopkeeper': shopkeeper,
        'total_products': shopkeeper.shop_products.filter(is_active=True).count(),
        'total_orders': Order.objects.filter(shopkeeper=shopkeeper).count(),
        'matching_customer': matching_customer,
    }
    return render(request, 'shops/shopkeeper_profile.html', context)


@never_cache
def shopkeeper_edit_profile_view(request):
    shopkeeper, bounce = _require_approved_shopkeeper(request)
    if bounce:
        return bounce

    if request.method == 'POST':
        shop_photo = request.FILES.get('shop_photo')
        shop_logo = request.FILES.get('shop_logo')

        photo_error = validate_image_upload(shop_photo) or validate_image_upload(shop_logo)
        if photo_error:
            messages.error(request, photo_error)
            return redirect('shops:shopkeeper_edit_profile')

        data, error = _validate_shopkeeper_fields(request, shopkeeper=shopkeeper)
        if error:
            messages.error(request, error)
            return redirect('shops:shopkeeper_edit_profile')

        # email/mobile_number are login identity -- they live on the
        # linked User, not on Shopkeeper itself.
        shopkeeper.user.email = data.pop('email')
        shopkeeper.user.mobile_number = data.pop('mobile_number')
        shopkeeper.user.save(update_fields=['email', 'mobile_number'])

        for field, value in data.items():
            setattr(shopkeeper, field, value)
        if shop_photo:
            shopkeeper.shop_photo = shop_photo
        if shop_logo:
            shopkeeper.shop_logo = shop_logo
        shopkeeper.save()

        messages.success(request, "Shop profile updated")
        return redirect('shops:shopkeeper_profile')

    js_messages = {
        'updatingAddress': _('Updating address from pin location...'),
        'addressUpdated': _('Address fields updated — please double-check them below.'),
        'addressUpdateFailed': _('Could not auto-fill the address for this pin. Please edit the fields above manually.'),
        'pinnedLocation': _('Pinned location:'),
        'noGeoSupport': _('Location access is not supported on this device.'),
        'couldNotAccess': _('Could not access your location. Please tap the map to pin it manually.'),
    }
    return render(request, 'shops/shopkeeper_edit_profile.html', {
        'shopkeeper': shopkeeper, 'villages': Village.for_dropdown(), 'js_messages': js_messages,
    })


@never_cache
def shopkeeper_change_password_view(request):
    shopkeeper, bounce = _require_approved_shopkeeper(request)
    if bounce:
        return bounce

    return password_change_flow.change_password_view(
        request, instance=shopkeeper.user, redirect_url='shops:shopkeeper_change_password',
        back_url='shops:shopkeeper_profile', forgot_password_url='shops:shopkeeper_forgot_password',
        success_text=_("Your shop account password has been updated successfully."),
        template='shared/change_password.html', success_template='shared/password_changed.html',
        context_key='shopkeeper',
    )


_NOTIF_INBOX_KWARGS = dict(recipient_type='shopkeeper', profile_attr='shopkeeper', login_url='shops:shopkeeper_login')


@never_cache
def shop_notifications_view(request):
    return notification_inbox(request, template='shops/shop_notifications.html', **_NOTIF_INBOX_KWARGS)


@require_POST
def delete_shop_notification_view(request, pk):
    return delete_notification(request, pk, redirect_url='shops:shop_notifications', **_NOTIF_INBOX_KWARGS)


@never_cache
def clear_shop_notifications_confirm_view(request):
    return clear_notifications_confirm(
        request, template='shared/clear_notifications_confirm.html',
        notifications_url='shops:shop_notifications', clear_url='shops:clear_shop_notifications',
        **_NOTIF_INBOX_KWARGS
    )


@require_POST
def clear_shop_notifications_view(request):
    return clear_notifications(request, redirect_url='shops:shop_notifications', **_NOTIF_INBOX_KWARGS)