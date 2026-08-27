"""
Automated tests for product management (add/edit/delete, including the
soft-delete fallback for products with past orders), stock-level
notifications, and the customer-facing "notify me when back in stock"
flow.
"""
from datetime import timedelta
from decimal import Decimal

from django.test import TestCase
from django.utils import timezone

from apps.accounts.models import Notification, StockAlert
from apps.products.models import Product, Offer
from apps.shops.views import _deduct_order_items, InsufficientStockError
from apps.common.test_helpers import (
    make_shopkeeper, make_customer, make_product, make_order,
    login_as_customer, LoggedInShopkeeperTestCase,
)


# ---------------------------------------------------------------------------
# Product CRUD
# ---------------------------------------------------------------------------
class ProductCrudTests(LoggedInShopkeeperTestCase):
    def test_add_product(self):
        resp = self.client.post('/products/add/', {
            'name': 'New Item', 'category': 'groceries', 'price': '99.50', 'stock': '20',
        })
        self.assertRedirects(resp, '/products/')
        product = Product.objects.get(name='New Item', shopkeeper=self.shopkeeper)
        self.assertEqual(product.price, Decimal('99.50'))
        self.assertEqual(product.stock, 20)

    def test_invalid_category_rejected(self):
        self.client.post('/products/add/', {
            'name': 'New Item', 'category': 'not-a-real-category', 'price': '99.50', 'stock': '20',
        })
        self.assertFalse(Product.objects.filter(name='New Item').exists())

    def test_edit_product_updates_fields(self):
        product = make_product(self.shopkeeper, stock=5)
        resp = self.client.post(f'/products/{product.pk}/edit/', {
            'name': 'Renamed', 'category': 'groceries', 'price': '199.00', 'stock': '50',
        })
        self.assertRedirects(resp, '/products/')
        product.refresh_from_db()
        self.assertEqual(product.name, 'Renamed')
        self.assertEqual(product.stock, 50)

    def test_delete_product_with_no_orders_is_hard_deleted(self):
        product = make_product(self.shopkeeper)
        self.client.post(f'/products/{product.pk}/delete/')
        self.assertFalse(Product.objects.filter(pk=product.pk).exists())

    def test_delete_product_with_past_orders_is_soft_deleted(self):
        # OrderItem.product uses on_delete=PROTECT, so a product that's
        # been ordered before can't be hard-deleted -- it should be
        # archived (is_active=False) instead of raising an error page.
        product = make_product(self.shopkeeper)
        customer = make_customer()
        make_order(self.shopkeeper, customer, items=[(product, 1, Decimal('10.00'))])

        resp = self.client.post(f'/products/{product.pk}/delete/')
        self.assertRedirects(resp, '/products/')
        product.refresh_from_db()
        self.assertFalse(product.is_active)
        self.assertTrue(Product.objects.filter(pk=product.pk).exists())

    def test_cannot_edit_another_shops_product(self):
        other_shop = make_shopkeeper(mobile_number='9000000001', email='other@example.com')
        other_product = make_product(other_shop)
        resp = self.client.get(f'/products/{other_product.pk}/edit/')
        self.assertEqual(resp.status_code, 404)

    def test_product_list_excludes_inactive_products(self):
        active = make_product(self.shopkeeper, name='Active Item')
        inactive = make_product(self.shopkeeper, name='Archived Item', is_active=False)
        resp = self.client.get('/products/')
        products = list(resp.context['products'])
        self.assertIn(active, products)
        self.assertNotIn(inactive, products)


# ---------------------------------------------------------------------------
# Stock management: low-stock / out-of-stock notifications on deduction
# ---------------------------------------------------------------------------
class StockDeductionTests(TestCase):
    def setUp(self):
        self.shopkeeper = make_shopkeeper()
        self.customer = make_customer()

    def _order_for(self, product, quantity):
        return make_order(self.shopkeeper, self.customer, items=[(product, quantity)])

    def test_low_stock_notification_fires_when_threshold_crossed(self):
        product = make_product(self.shopkeeper, stock=6, low_stock_threshold=5)
        order = self._order_for(product, quantity=2)  # 6 - 2 = 4, at/under threshold
        _deduct_order_items(order, self.shopkeeper)
        product.refresh_from_db()
        self.assertEqual(product.stock, 4)
        self.assertTrue(
            Notification.objects.filter(shopkeeper=self.shopkeeper, notif_type='low_stock', product=product).exists()
        )

    def test_out_of_stock_notification_fires_when_stock_hits_zero(self):
        product = make_product(self.shopkeeper, stock=2, low_stock_threshold=5)
        order = self._order_for(product, quantity=2)
        _deduct_order_items(order, self.shopkeeper)
        product.refresh_from_db()
        self.assertEqual(product.stock, 0)
        self.assertTrue(
            Notification.objects.filter(shopkeeper=self.shopkeeper, notif_type='out_of_stock', product=product).exists()
        )

    def test_shortfall_raises_instead_of_silently_clamping(self):
        # Regression test: this used to clamp stock to 0 and let the order
        # go through even when there wasn't enough stock to cover it. Now
        # it raises so the caller's transaction rolls back instead of
        # recording a sale for stock that was never actually deducted.
        product = make_product(self.shopkeeper, stock=1, low_stock_threshold=5)
        order = self._order_for(product, quantity=5)  # more than available
        with self.assertRaises(InsufficientStockError):
            _deduct_order_items(order, self.shopkeeper)
        product.refresh_from_db()
        self.assertEqual(product.stock, 1)  # untouched


# ---------------------------------------------------------------------------
# "Notify me when back in stock"
# ---------------------------------------------------------------------------
class NotifyMeTests(TestCase):
    def setUp(self):
        self.shopkeeper = make_shopkeeper()
        self.customer = make_customer()
        login_as_customer(self.client, self.customer)

    def test_subscribe_to_out_of_stock_product(self):
        product = make_product(self.shopkeeper, stock=0)
        resp = self.client.post(f'/product/{product.pk}/notify-me/')
        self.assertRedirects(resp, f'/product/{product.pk}/')
        self.assertTrue(StockAlert.objects.filter(customer=self.customer, product=product).exists())

    def test_cannot_subscribe_to_in_stock_product(self):
        product = make_product(self.shopkeeper, stock=5)
        self.client.post(f'/product/{product.pk}/notify-me/')
        self.assertFalse(StockAlert.objects.filter(customer=self.customer, product=product).exists())

    def test_cancel_subscription(self):
        product = make_product(self.shopkeeper, stock=0)
        StockAlert.objects.create(customer=self.customer, product=product)
        self.client.post(f'/product/{product.pk}/notify-me/cancel/')
        self.assertFalse(StockAlert.objects.filter(customer=self.customer, product=product).exists())

    def test_restocking_notifies_and_clears_subscribers(self):
        product = make_product(self.shopkeeper, stock=0)
        StockAlert.objects.create(customer=self.customer, product=product)

        from apps.products.views import notify_back_in_stock
        product.stock = 3
        product.save(update_fields=['stock'])
        notify_back_in_stock(product)

        self.assertTrue(
            Notification.objects.filter(customer=self.customer, notif_type='back_in_stock').exists()
        )
        self.assertFalse(StockAlert.objects.filter(customer=self.customer, product=product).exists())

    def test_notify_me_requires_login(self):
        self.client.session.flush()
        product = make_product(self.shopkeeper, stock=0)
        resp = self.client.post(f'/product/{product.pk}/notify-me/')
        self.assertRedirects(resp, '/login/')


# ---------------------------------------------------------------------------
# New-offer notifications
# ---------------------------------------------------------------------------
class OfferNotificationTests(LoggedInShopkeeperTestCase):
    shopkeeper_kwargs = {'latitude': Decimal("17.000000"), 'longitude': Decimal("78.000000")}

    def _post(self, **overrides):
        today = timezone.localdate()
        data = dict(
            title='10% off', discount_percent='10', product='',
            start_date=today.isoformat(), end_date=(today + timedelta(days=7)).isoformat(),
        )
        data.update(overrides)
        return self.client.post('/offers/add/', data)

    def test_only_notifies_customers_within_radius(self):
        # Regression test: creating an offer used to notify every customer
        # in the system regardless of distance from the shop.
        nearby = make_customer(
            mobile_number='9000000001', email='nearby@example.com',
            latitude=Decimal("17.010000"), longitude=Decimal("78.010000"),  # ~1.5km away
        )
        far_away = make_customer(
            mobile_number='9000000002', email='faraway@example.com',
            latitude=Decimal("28.700000"), longitude=Decimal("77.100000"),  # Delhi, >1000km away
        )
        no_location = make_customer(mobile_number='9000000003', email='nolocation@example.com')

        resp = self._post()
        self.assertRedirects(resp, '/offers/')

        self.assertTrue(
            Notification.objects.filter(customer=nearby, notif_type='new_offer').exists()
        )
        self.assertFalse(
            Notification.objects.filter(customer=far_away, notif_type='new_offer').exists()
        )
        self.assertFalse(
            Notification.objects.filter(customer=no_location, notif_type='new_offer').exists()
        )


# ---------------------------------------------------------------------------
# Offer.apply_to() -- shared discount-price calculation
# ---------------------------------------------------------------------------
class OfferApplyToTests(TestCase):
    # Regression tests: this used to be reimplemented at 4 separate call
    # sites (3 of them via float, 1 via Decimal), risking the same binary
    # floating-point rounding error fixed for product price itself.

    def test_applies_percentage_discount(self):
        offer = Offer(discount_percent=10)
        self.assertEqual(offer.apply_to(Decimal('250.00')), Decimal('225.00'))

    def test_result_is_always_decimal_with_two_places(self):
        offer = Offer(discount_percent=33)
        result = offer.apply_to(Decimal('19.99'))
        self.assertIsInstance(result, Decimal)
        self.assertEqual(result, Decimal('13.39'))  # 19.99 * 0.67 = 13.3933, rounds to 13.39

    def test_zero_discount_returns_original_price(self):
        offer = Offer(discount_percent=0)
        self.assertEqual(offer.apply_to(Decimal('100.00')), Decimal('100.00'))
