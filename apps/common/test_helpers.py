"""Shared test factories, login helpers, and base TestCases.

apps.accounts, apps.shops, and apps.products each had their own
byte-identical copies of make_shopkeeper/make_customer/make_product, plus
the same three-line "put a user id in the session" snippet repeated in
nearly every TestCase.setUp(). They all live here instead.
"""
import re
from datetime import time
from decimal import Decimal

from django.test import TestCase

from apps.accounts.models import Customer, Order, OrderItem
from apps.geography.models import Country, District, Mandal, Panchayat, State, Village
from apps.products.models import Product, ProductCategory, ShopProduct
from apps.shops.models import Shopkeeper
from apps.users.models import User

# Fields that belong to the User (login identity), not the Customer/
# Shopkeeper profile -- split out of make_shopkeeper/make_customer's
# kwargs the same way apps.products.test_helpers.make_product splits
# Product from ShopProduct fields.
_USER_FIELDS = {'mobile_number', 'email', 'password'}


def any_village():
    """The first seeded pilot Village (apps.geography.migrations), or a
    minimal throwaway one created on the fly if none exist -- e.g. right
    after a TransactionTestCase's between-test flush wipes that
    migration-seeded data (a plain TestCase's rolled-back-per-test
    transaction never exposes this, since the seed data was committed
    before any test ever runs; only a real flush -- TRUNCATE, not
    rollback -- does). See apps.accounts.tests.CheckoutConcurrencyTests,
    the one TransactionTestCase in this suite. Tests that care which
    real village (or need a second, distinct one) still pass village=
    explicitly, same as before. Public (not make_shopkeeper-only) since
    apps.shops.tests.signup_form needs the same fallback."""
    village = Village.objects.order_by('id').first()
    if village:
        return village
    country, _ = Country.objects.get_or_create(name='Test Country')
    state, _ = State.objects.get_or_create(country=country, name='Test State')
    district, _ = District.objects.get_or_create(state=state, name='Test District')
    mandal, _ = Mandal.objects.get_or_create(district=district, name='Test Mandal')
    panchayat, _ = Panchayat.objects.get_or_create(mandal=mandal, name='Test Panchayat')
    village, _ = Village.objects.get_or_create(panchayat=panchayat, name='Test Village')
    return village


def make_shopkeeper(**kwargs):
    """Pass an existing `user=` (e.g. another profile's .user) to give
    that same account a shop-owner profile too, instead of creating a new
    User -- for dual-role tests. Otherwise a fresh User is created from
    mobile_number/email/password (or their defaults)."""
    user = kwargs.pop('user', None)
    user_kwargs = {k: v for k, v in kwargs.items() if k in _USER_FIELDS}
    profile_kwargs = {k: v for k, v in kwargs.items() if k not in _USER_FIELDS}

    if user is None:
        user_defaults = dict(mobile_number="9876543210", email="shop@example.com", password="shoppass1")
        user_defaults.update(user_kwargs)
        user = User.objects.create_user(**user_defaults)

    profile_defaults = dict(
        owner_name="Test Owner",
        shop_name="Test Shop", house_number="1", street="Main St",
        # Any seeded Village works here -- tests that care which one (or
        # need a second, distinct one) pass village= explicitly.
        village=any_village(),
        pincode="500001",
        latitude=Decimal("17.000000"), longitude=Decimal("78.000000"),
        opening_time=time(9, 0), closing_time=time(21, 0),
        delivery_available=True, pickup_available=True, delivery_radius_km=Decimal("5.0"),
        is_approved=True,
    )
    profile_defaults.update(profile_kwargs)
    return Shopkeeper.objects.create(user=user, **profile_defaults)


def make_customer(**kwargs):
    """Pass an existing `user=` to give that same account a customer
    profile too (dual-role tests) -- see make_shopkeeper's docstring."""
    user = kwargs.pop('user', None)
    user_kwargs = {k: v for k, v in kwargs.items() if k in _USER_FIELDS}
    profile_kwargs = {k: v for k, v in kwargs.items() if k not in _USER_FIELDS}

    if user is None:
        user_defaults = dict(mobile_number="9123456780", email="customer@example.com", password="custpass1")
        user_defaults.update(user_kwargs)
        user = User.objects.create_user(**user_defaults)

    profile_defaults = dict(name="Test Customer")
    profile_defaults.update(profile_kwargs)
    return Customer.objects.create(user=user, **profile_defaults)


_SHOP_PRODUCT_FIELDS = {'price', 'stock', 'low_stock_threshold', 'is_active', 'is_available'}


def make_product(shopkeeper, **kwargs):
    """Creates a fresh catalogue Product and a ShopProduct linking it to
    `shopkeeper`, returning the ShopProduct -- the one that carries
    shop-specific price/stock, matching how "product" flows through the
    app post-catalogue-split (cart, browse, orders all deal in
    ShopProduct, not Product, directly).

    Not deduplicated against existing catalogue Products -- two calls
    with the same name create two separate catalogue rows, which is fine
    for test purposes (no test asserts catalogue-level dedup) and keeps
    each call independent of what other tests/fixtures happen to exist.

    kwargs are split automatically between Product fields (name, brand,
    category, ...) and ShopProduct fields (price, stock,
    low_stock_threshold, is_active, is_available) by name, so existing
    call sites like make_product(shopkeeper, name="X", price=Decimal(...))
    don't need to change."""
    shop_product_kwargs = {k: v for k, v in kwargs.items() if k in _SHOP_PRODUCT_FIELDS}
    product_kwargs = {k: v for k, v in kwargs.items() if k not in _SHOP_PRODUCT_FIELDS}

    category = product_kwargs.pop('category', 'groceries')
    if isinstance(category, str):
        category, _ = ProductCategory.objects.get_or_create(
            key=category, defaults={'name': category.replace('_', ' ').title()}
        )

    product_defaults = dict(name="Rice 5kg")
    product_defaults.update(product_kwargs)
    product = Product.objects.create(category=category, **product_defaults)

    shop_product_defaults = dict(price=Decimal("250.00"), stock=10)
    shop_product_defaults.update(shop_product_kwargs)
    return ShopProduct.objects.create(shopkeeper=shopkeeper, product=product, **shop_product_defaults)


def make_order(shopkeeper, customer, items=None, **kwargs):
    """Creates an Order for `shopkeeper`/`customer`, plus one OrderItem per
    `(shop_product, quantity)` or `(shop_product, quantity, unit_price)`
    tuple in `items` (unit_price defaults to the shop_product's own
    price). `shop_product` is what make_product() returns.

    `shop_order_number`/`fulfillment_method` default to 1/'pickup', and
    `total_amount` defaults to the sum of the created items' line totals
    (or 0 with no items) -- pass any of these as kwargs to override, along
    with anything else Order accepts (e.g. status='placed').
    """
    items = items or []
    default_total = sum(
        (item[2] if len(item) > 2 else item[0].price) * item[1]
        for item in items
    ) if items else Decimal("0.00")

    defaults = dict(shop_order_number=1, fulfillment_method='pickup', total_amount=default_total)
    defaults.update(kwargs)
    order = Order.objects.create(customer=customer, shopkeeper=shopkeeper, **defaults)

    for item in items:
        shop_product, quantity = item[0], item[1]
        unit_price = item[2] if len(item) > 2 else shop_product.price
        OrderItem.objects.create(
            order=order, product=shop_product.product, product_name=shop_product.name,
            unit_price=unit_price, quantity=quantity,
        )

    return order


def extract_otp_from_email(email_message):
    """Pulls the 6-digit OTP out of a sent OTP email's body. Only a hash
    of the OTP is ever stored now (see apps.common.otp_utils), so this is
    the only way a test can learn the real code -- same as a real user
    reading their email."""
    match = re.search(r'\b(\d{6})\b', email_message.body)
    return match.group(1) if match else None


def login_as_customer(client, customer):
    """Logs `customer`'s User in via Django's test-client shortcut (skips
    password/backend entirely) -- for tests that need a logged-in
    customer without exercising the login view/form itself."""
    client.force_login(customer.user)


def login_as_shopkeeper(client, shopkeeper):
    """Logs `shopkeeper`'s User in via Django's test-client shortcut --
    for tests that need a logged-in shopkeeper without exercising the
    login view/form itself."""
    client.force_login(shopkeeper.user)


class LoggedInShopkeeperTestCase(TestCase):
    """Base for shopkeeper-facing TestCases that just need a logged-in
    shopkeeper in self.shopkeeper before every test. Override
    `shopkeeper_kwargs` (a class attribute) to customize it -- e.g.
    `shopkeeper_kwargs = {'is_approved': False}` -- or subclass and call
    `super().setUp()` before adding more fixtures. Skip this base entirely
    when a test needs full control over setUp (e.g. no login at all)."""
    shopkeeper_kwargs = {}

    def setUp(self):
        self.shopkeeper = make_shopkeeper(**self.shopkeeper_kwargs)
        login_as_shopkeeper(self.client, self.shopkeeper)
