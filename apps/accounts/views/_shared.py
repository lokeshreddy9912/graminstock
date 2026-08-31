"""Helpers used by more than one accounts view module."""
from django.db import models
from django.shortcuts import redirect

from apps.common.validators import check_mobile_and_email_uniqueness
from apps.accounts.models import CartItem
from apps.products.models import Offer
from apps.users.models import User, clean_email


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


def _validate_customer_identity_fields(request, customer=None, joining_user=None):
    """Shared validation for customer signup and edit-profile: name, and
    email/mobile-number format + uniqueness (checked against User --
    mobile_number/email are login identity, not Customer fields).
    Returns (data_dict, error_message).

    Pass the existing `customer` profile on edit so the uniqueness checks
    exclude its own current email/mobile number (and get "already in
    use" wording instead of signup's "already registered"); leave it
    None on signup. Doesn't cover password -- that's only ever handled by
    signup/reset, never here.

    Pass `joining_user` on signup instead, when this customer profile is
    being added to an *existing* shop-owner account under the same
    mobile number (see apps.common.auth_flows.find_other_role_account) --
    skips the mobile/email availability check entirely (the account
    already owns them) and keeps its current mobile_number/email rather
    than whatever was redundantly retyped into those fields.

    The returned dict's 'name' goes on the Customer profile;
    'email'/'mobile_number' go on the linked User -- see this function's
    callers for how they're split up and saved. 'email' is already
    normalized (see apps.users.models.clean_email) -- None if not
    entered, never ''.
    """
    name = request.POST.get('name', '').strip()
    email = clean_email(request.POST.get('email', ''))
    mobile_number = request.POST.get('mobile_number', '').strip()

    if len(name) < 3:
        return None, "Please enter a valid name"

    if joining_user:
        email = joining_user.email
        mobile_number = joining_user.mobile_number
    else:
        error = check_mobile_and_email_uniqueness(
            User, mobile_number, email, instance=customer.user if customer else None,
        )
        if error:
            return None, error

    return {'name': name, 'email': email, 'mobile_number': mobile_number}, None


def _get_session_customer(request):
    """Returns the customer profile for whoever's logged in via Django
    auth (request.user), or None if not logged in or they don't have a
    customer profile."""
    if not request.user.is_authenticated:
        return None
    return getattr(request.user, 'customer', None)


def _require_customer(request):
    """Returns (customer, None) if a customer is logged in this session,
    or (None, redirect_response) if not -- the caller should `return`
    that response as-is. Not used by nearby_shops_api_view, which needs a
    JSON 401 instead of a redirect for its AJAX caller."""
    customer = _get_session_customer(request)
    if not customer:
        return None, redirect('accounts:login')
    return customer, None


def _cart_count(customer):
    """Total number of items (sum of quantities) in a customer's cart."""
    return CartItem.objects.filter(customer=customer).aggregate(
        total=models.Sum('quantity')
    )['total'] or 0


def _best_offer_for_product(shop_product, today):
    """The live offer that applies to this shop's listing: an offer
    targeted at this exact catalogue product always wins over a shop-wide
    offer, and among ties the higher discount wins -- the same rule
    home_view applies when batch-computing offers for a list of products.

    Takes a ShopProduct (Offer.product still points at the shared
    catalogue Product, but which shop's offer applies depends on which
    shop's listing this is)."""
    live_offers = Offer.objects.filter(
        shopkeeper=shop_product.shopkeeper,
        is_active=True,
        start_date__lte=today,
        end_date__gte=today,
    ).filter(
        models.Q(product_id=shop_product.product_id) | models.Q(product__isnull=True)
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
