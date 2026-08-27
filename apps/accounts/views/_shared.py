"""Helpers used by more than one accounts view module."""
from django.db import models
from django.shortcuts import redirect

from apps.common.validators import is_valid_mobile_number, is_valid_email
from apps.accounts.models import Customer, CartItem
from apps.products.models import Offer


# A fixed palette so each shop gets a consistent, distinguishable color
# every time (based on shop id), without needing a DB field for it. Used
# to color the shop-header badge on every page that shows one (my_orders,
# order_detail, order_success, cart, checkout).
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


def _validate_customer_identity_fields(request, customer=None):
    """Shared validation for customer signup and edit-profile: name, and
    email/mobile-number format + uniqueness. Returns (data_dict, error_message).

    Pass the existing `customer` on edit so the uniqueness checks exclude
    its own current email/mobile number (and get "already in use" wording
    instead of signup's "already registered"); leave it None on signup.
    Doesn't cover password -- that's only ever handled by signup/reset,
    never here.
    """
    name = request.POST.get('name', '').strip()
    email = request.POST.get('email', '').strip()
    mobile_number = request.POST.get('mobile_number', '').strip()

    if len(name) < 3:
        return None, "Please enter a valid name"

    if not is_valid_mobile_number(mobile_number):
        return None, "Enter a valid 10-digit mobile number"

    mobile_taken = Customer.objects.filter(mobile_number=mobile_number)
    if customer:
        mobile_taken = mobile_taken.exclude(pk=customer.pk)
    if mobile_taken.exists():
        return None, "That mobile number is already in use" if customer else "Mobile number already registered"

    if not is_valid_email(email):
        return None, "Enter a valid email address"

    email_taken = Customer.objects.filter(email__iexact=email)
    if customer:
        email_taken = email_taken.exclude(pk=customer.pk)
    if email_taken.exists():
        return None, "That email is already in use" if customer else "Email already registered"

    return {'name': name, 'email': email, 'mobile_number': mobile_number}, None


def _get_session_customer(request):
    """Returns the customer logged in via this session, or None if not
    logged in. If the session references a customer that no longer
    exists, the session is cleared so a stale id doesn't linger."""
    customer_id = request.session.get('customer_id')
    if not customer_id:
        return None
    try:
        return Customer.objects.get(id=customer_id)
    except Customer.DoesNotExist:
        # Only this role's key -- a shopkeeper may be logged in in the same
        # browser (different tab) and shouldn't get logged out too.
        request.session.pop('customer_id', None)
        return None


def _require_customer(request):
    """Returns (customer, None) if a customer is logged in this session,
    or (None, redirect_response) if not -- the caller should `return`
    that response as-is. Not used by nearby_shops_api_view, which needs a
    JSON 401 instead of a redirect for its AJAX caller."""
    customer = _get_session_customer(request)
    if not customer:
        return None, redirect('login')
    return customer, None


def _cart_count(customer):
    """Total number of items (sum of quantities) in a customer's cart."""
    return CartItem.objects.filter(customer=customer).aggregate(
        total=models.Sum('quantity')
    )['total'] or 0


def _best_offer_for_product(product, today):
    """The live offer that applies to this product: an offer targeted at
    this exact product always wins over a shop-wide offer, and among ties
    the higher discount wins -- the same rule home_view applies when
    batch-computing offers for a list of products."""
    live_offers = Offer.objects.filter(
        shopkeeper=product.shopkeeper,
        is_active=True,
        start_date__lte=today,
        end_date__gte=today,
    ).filter(
        models.Q(product=product) | models.Q(product__isnull=True)
    ).order_by('-discount_percent')

    product_offer = None
    shop_offer = None
    for offer in live_offers:
        if offer.product_id:
            product_offer = product_offer or offer
        else:
            shop_offer = shop_offer or offer
        if product_offer and shop_offer:
            break
    return product_offer or shop_offer
