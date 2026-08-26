"""
Automated tests for product management (add/edit/delete, including the
soft-delete fallback for products with past orders), stock-level
notifications, and the customer-facing "notify me when back in stock"
flow.
"""
from datetime import time
from decimal import Decimal

from django.test import TestCase

from apps.accounts.models import Customer, Notification, Order, OrderItem, StockAlert
from apps.products.models import Product
from apps.shops.models import Shopkeeper
from apps.shops.views import _deduct_order_items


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


# ---------------------------------------------------------------------------
# Product CRUD
# ---------------------------------------------------------------------------
class ProductCrudTests(TestCase):
    def setUp(self):
        self.shopkeeper = make_shopkeeper()
        session = self.client.session
        session['shopkeeper_id'] = self.shopkeeper.id
        session.save()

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
        order = Order.objects.create(
            customer=customer, shopkeeper=self.shopkeeper, shop_order_number=1,
            fulfillment_method='pickup', total_amount=Decimal('10.00'),
        )
        OrderItem.objects.create(
            order=order, product=product, product_name=product.name,
            unit_price=Decimal('10.00'), quantity=1,
        )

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
        order = Order.objects.create(
            customer=self.customer, shopkeeper=self.shopkeeper, shop_order_number=1,
            fulfillment_method='pickup', total_amount=product.price * quantity,
        )
        OrderItem.objects.create(
            order=order, product=product, product_name=product.name,
            unit_price=product.price, quantity=quantity,
        )
        return order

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

    def test_stock_never_goes_negative_on_shortfall(self):
        product = make_product(self.shopkeeper, stock=1, low_stock_threshold=5)
        order = self._order_for(product, quantity=5)  # more than available
        _deduct_order_items(order, self.shopkeeper)
        product.refresh_from_db()
        self.assertEqual(product.stock, 0)


# ---------------------------------------------------------------------------
# "Notify me when back in stock"
# ---------------------------------------------------------------------------
class NotifyMeTests(TestCase):
    def setUp(self):
        self.shopkeeper = make_shopkeeper()
        self.customer = make_customer()
        session = self.client.session
        session['customer_id'] = self.customer.id
        session.save()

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
