"""Shared test factories, login helpers, and base TestCases.

apps.accounts, apps.shops, and apps.products each had their own
byte-identical copies of make_shopkeeper/make_customer/make_product, plus
the same three-line "put a user id in the session" snippet repeated in
nearly every TestCase.setUp(). They all live here instead.
"""
from datetime import time
from decimal import Decimal

from django.test import TestCase

from apps.accounts.models import Customer, Order, OrderItem
from apps.products.models import Product
from apps.shops.models import Shopkeeper


def make_shopkeeper(**kwargs):
    defaults = dict(
        owner_name="Test Owner", mobile_number="9876543210", email="shop@example.com",
        shop_name="Test Shop", house_number="1", street="Main St", village="Testville",
        mandal="Test Mandal", district="Test District", state="Test State", pincode="500001",
        latitude=Decimal("17.000000"), longitude=Decimal("78.000000"),
        opening_time=time(9, 0), closing_time=time(21, 0),
        delivery_available=True, pickup_available=True, delivery_radius_km=Decimal("5.0"),
        is_approved=True,
    )
    defaults.update(kwargs)
    shopkeeper = Shopkeeper(**defaults)
    shopkeeper.set_password("shoppass1")
    shopkeeper.save()
    return shopkeeper


def make_customer(**kwargs):
    defaults = dict(name="Test Customer", mobile_number="9123456780", email="customer@example.com")
    defaults.update(kwargs)
    customer = Customer(**defaults)
    customer.set_password("custpass1")
    customer.save()
    return customer


def make_product(shopkeeper, **kwargs):
    defaults = dict(name="Rice 5kg", category="groceries", price=Decimal("250.00"), stock=10)
    defaults.update(kwargs)
    return Product.objects.create(shopkeeper=shopkeeper, **defaults)


def make_order(shopkeeper, customer, items=None, **kwargs):
    """Creates an Order for `shopkeeper`/`customer`, plus one OrderItem per
    `(product, quantity)` or `(product, quantity, unit_price)` tuple in
    `items` (unit_price defaults to the product's own price).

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
        product, quantity = item[0], item[1]
        unit_price = item[2] if len(item) > 2 else product.price
        OrderItem.objects.create(
            order=order, product=product, product_name=product.name,
            unit_price=unit_price, quantity=quantity,
        )

    return order


def login_as_customer(client, customer):
    """Puts `customer` into the test client's session, the same way
    login_view does -- for tests that need a logged-in customer without
    exercising the login view/form itself."""
    session = client.session
    session['customer_id'] = customer.id
    session.save()


def login_as_shopkeeper(client, shopkeeper):
    """Puts `shopkeeper` into the test client's session, the same way
    shopkeeper_login_view does -- for tests that need a logged-in
    shopkeeper without exercising the login view/form itself."""
    session = client.session
    session['shopkeeper_id'] = shopkeeper.id
    session.save()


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
