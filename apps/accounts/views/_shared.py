"""Helpers used by more than one accounts view module."""
from django.db import models

from apps.accounts.models import Customer, CartItem
from apps.products.models import Offer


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
