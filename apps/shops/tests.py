"""
Automated tests for the shopkeeper-facing flows: signup, login, password
reset OTP, approval-gated permissions, order management, and offline
sales (manual stock deduction).
"""
from datetime import time
from decimal import Decimal

from django.core import mail
from django.test import TestCase

from apps.accounts.models import Customer, Notification, Order, OrderItem
from apps.analytics.models import OfflineSale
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


SIGNUP_FORM_DEFAULTS = dict(
    owner_name="New Owner", mobile_number="9876500001", alternate_mobile_number="",
    email="newshop@example.com", password="shoppass1", confirm_password="shoppass1",
    shop_name="New Shop", house_number="1", street="Main St", village="Testville",
    mandal="Test Mandal", district="Test District", state="Test State", pincode="500001",
    latitude="17.0", longitude="78.0",
    opening_time="09:00", closing_time="21:00",
    delivery_available="yes", delivery_radius_km="5", pickup_available="yes",
)


# ---------------------------------------------------------------------------
# Signup
# ---------------------------------------------------------------------------
class ShopkeeperSignupTests(TestCase):
    def test_valid_signup_creates_shopkeeper_pending_approval(self):
        resp = self.client.post('/shop/signup/', SIGNUP_FORM_DEFAULTS)
        self.assertRedirects(resp, '/shop/pending/')
        shopkeeper = Shopkeeper.objects.get(mobile_number='9876500001')
        self.assertFalse(shopkeeper.is_approved)
        self.assertTrue(shopkeeper.check_password('shoppass1'))

    def test_duplicate_mobile_number_rejected(self):
        make_shopkeeper(mobile_number='9876500001', email='first@example.com')
        self.client.post('/shop/signup/', SIGNUP_FORM_DEFAULTS)
        self.assertEqual(Shopkeeper.objects.filter(mobile_number='9876500001').count(), 1)

    def test_duplicate_email_rejected_case_insensitively(self):
        make_shopkeeper(mobile_number='9111111111', email='NewShop@Example.com')
        self.client.post('/shop/signup/', SIGNUP_FORM_DEFAULTS)
        self.assertFalse(Shopkeeper.objects.filter(mobile_number='9876500001').exists())

    def test_missing_required_address_field_rejected(self):
        form = dict(SIGNUP_FORM_DEFAULTS, street='')
        self.client.post('/shop/signup/', form)
        self.assertFalse(Shopkeeper.objects.filter(mobile_number='9876500001').exists())


# ---------------------------------------------------------------------------
# Login
# ---------------------------------------------------------------------------
class ShopkeeperLoginTests(TestCase):
    def test_approved_shopkeeper_redirected_to_dashboard(self):
        shopkeeper = make_shopkeeper(is_approved=True)
        resp = self.client.post('/shop/login/', {
            'mobile_number': shopkeeper.mobile_number, 'password': 'shoppass1',
        })
        self.assertRedirects(resp, '/shop/dashboard/')

    def test_unapproved_shopkeeper_redirected_to_pending(self):
        shopkeeper = make_shopkeeper(is_approved=False)
        resp = self.client.post('/shop/login/', {
            'mobile_number': shopkeeper.mobile_number, 'password': 'shoppass1',
        })
        self.assertRedirects(resp, '/shop/pending/')

    def test_invalid_password_does_not_log_in(self):
        shopkeeper = make_shopkeeper()
        self.client.post('/shop/login/', {
            'mobile_number': shopkeeper.mobile_number, 'password': 'wrongpass',
        })
        self.assertNotIn('shopkeeper_id', self.client.session)

    def test_login_rotates_session_key(self):
        shopkeeper = make_shopkeeper()
        self.client.get('/shop/login/')
        pre_key = self.client.session.session_key
        self.client.post('/shop/login/', {
            'mobile_number': shopkeeper.mobile_number, 'password': 'shoppass1',
        })
        post_key = self.client.session.session_key
        self.assertIsNotNone(pre_key)
        self.assertNotEqual(pre_key, post_key)

    def test_login_preserves_a_coexisting_customer_session(self):
        shopkeeper = make_shopkeeper()
        customer = make_customer()
        session = self.client.session
        session['customer_id'] = customer.id
        session.save()

        self.client.post('/shop/login/', {
            'mobile_number': shopkeeper.mobile_number, 'password': 'shoppass1',
        })

        self.assertEqual(self.client.session.get('customer_id'), customer.id)
        self.assertEqual(self.client.session.get('shopkeeper_id'), shopkeeper.id)


# ---------------------------------------------------------------------------
# Password reset OTP
# ---------------------------------------------------------------------------
class ShopkeeperOtpTests(TestCase):
    def setUp(self):
        self.shopkeeper = make_shopkeeper()

    def test_forgot_password_issues_otp_by_email(self):
        resp = self.client.post('/shop/forgot-password/', {'email': self.shopkeeper.email})
        self.assertRedirects(resp, '/shop/verify-otp/')
        self.shopkeeper.refresh_from_db()
        self.assertEqual(len(self.shopkeeper.reset_otp), 6)
        self.assertEqual(len(mail.outbox), 1)

    def test_correct_otp_allows_password_reset(self):
        self.client.post('/shop/forgot-password/', {'email': self.shopkeeper.email})
        self.shopkeeper.refresh_from_db()

        self.client.post('/shop/verify-otp/', {'otp': self.shopkeeper.reset_otp})
        resp = self.client.post('/shop/reset-password/', {
            'new_password': 'newpass1', 'confirm_password': 'newpass1',
        })
        self.assertRedirects(resp, '/shop/login/')
        self.shopkeeper.refresh_from_db()
        self.assertTrue(self.shopkeeper.check_password('newpass1'))

    def test_otp_locks_out_after_too_many_wrong_attempts(self):
        self.client.post('/shop/forgot-password/', {'email': self.shopkeeper.email})
        for _ in range(6):
            self.client.post('/shop/verify-otp/', {'otp': '000000'})
        self.shopkeeper.refresh_from_db()
        self.assertEqual(self.shopkeeper.reset_otp, '')

    def test_logged_in_shopkeeper_can_only_reset_their_own_email(self):
        other = make_shopkeeper(mobile_number='9111111111', email='other@example.com')
        session = self.client.session
        session['shopkeeper_id'] = self.shopkeeper.id
        session.save()

        self.client.post('/shop/forgot-password/', {'email': other.email})
        other.refresh_from_db()
        self.assertEqual(other.reset_otp, '')  # never issued for the other account


# ---------------------------------------------------------------------------
# Edit profile
# ---------------------------------------------------------------------------
class ShopkeeperEditProfileTests(TestCase):
    def setUp(self):
        self.shopkeeper = make_shopkeeper()
        session = self.client.session
        session['shopkeeper_id'] = self.shopkeeper.id
        session.save()

    def _post(self, **overrides):
        data = dict(
            owner_name=self.shopkeeper.owner_name, email=self.shopkeeper.email,
            mobile_number=self.shopkeeper.mobile_number, shop_name=self.shopkeeper.shop_name,
            house_number=self.shopkeeper.house_number, street=self.shopkeeper.street,
            village=self.shopkeeper.village, mandal=self.shopkeeper.mandal,
            district=self.shopkeeper.district, state=self.shopkeeper.state,
            pincode=self.shopkeeper.pincode,
            latitude=str(self.shopkeeper.latitude), longitude=str(self.shopkeeper.longitude),
            opening_time='09:00', closing_time='21:00',
            delivery_available='yes', delivery_radius_km='5', pickup_available='yes',
        )
        data.update(overrides)
        return self.client.post('/shop/profile/edit/', data)

    def test_editing_address_text_fields_saves(self):
        resp = self._post(street='New Street', village='New Village')
        self.assertRedirects(resp, '/shop/profile/')
        self.shopkeeper.refresh_from_db()
        self.assertEqual(self.shopkeeper.street, 'New Street')
        self.assertEqual(self.shopkeeper.village, 'New Village')

    def test_moving_the_map_pin_saves_new_coordinates(self):
        # Regression test: the hidden latitude/longitude fields the map
        # updates were never read by this view, so moving the pin had no
        # effect no matter what the shopkeeper did.
        resp = self._post(latitude='12.345678', longitude='77.654321')
        self.assertRedirects(resp, '/shop/profile/')
        self.shopkeeper.refresh_from_db()
        self.assertAlmostEqual(float(self.shopkeeper.latitude), 12.345678, places=5)
        self.assertAlmostEqual(float(self.shopkeeper.longitude), 77.654321, places=5)

    def test_out_of_range_coordinates_are_ignored_not_saved(self):
        resp = self._post(latitude='999', longitude='999')
        self.assertRedirects(resp, '/shop/profile/')
        self.shopkeeper.refresh_from_db()
        self.assertIsNone(self.shopkeeper.latitude)
        self.assertIsNone(self.shopkeeper.longitude)


# ---------------------------------------------------------------------------
# Approval-gated permissions
# ---------------------------------------------------------------------------
class ShopkeeperPermissionTests(TestCase):
    """A not-yet-approved shopkeeper must be blocked from every
    shop-management page, not just the ones that happen to check it."""

    def setUp(self):
        self.shopkeeper = make_shopkeeper(is_approved=False)
        session = self.client.session
        session['shopkeeper_id'] = self.shopkeeper.id
        session.save()

    def test_dashboard_blocked_when_unapproved(self):
        resp = self.client.get('/shop/dashboard/')
        self.assertRedirects(resp, '/shop/pending/')

    def test_orders_list_blocked_when_unapproved(self):
        resp = self.client.get('/shop/orders/')
        self.assertRedirects(resp, '/shop/pending/')

    def test_sales_report_blocked_when_unapproved(self):
        resp = self.client.get('/shop/sales/')
        self.assertRedirects(resp, '/shop/pending/')

    def test_add_offline_sale_blocked_when_unapproved(self):
        resp = self.client.get('/shop/sales/add/')
        self.assertRedirects(resp, '/shop/pending/')

    def test_order_status_update_blocked_when_unapproved(self):
        # Regression test: this endpoint used to be the one exception that
        # never checked is_approved, letting an unapproved (or later
        # de-approved) shopkeeper keep managing their existing orders.
        customer = make_customer()
        order = Order.objects.create(
            customer=customer, shopkeeper=self.shopkeeper, shop_order_number=1,
            fulfillment_method='pickup', total_amount=Decimal('10.00'), status='placed',
        )
        resp = self.client.post(f'/shop/orders/{order.pk}/update/', {'action': 'advance'})
        self.assertRedirects(resp, '/shop/pending/')
        order.refresh_from_db()
        self.assertEqual(order.status, 'placed')  # untouched

    def test_products_add_blocked_when_unapproved(self):
        resp = self.client.get('/products/add/')
        # products/views.py's own permission helper redirects an
        # unapproved shopkeeper to 'shopkeeper_login' -- but since this
        # session still has a shopkeeper_id, shopkeeper_login_view's own
        # "already logged in" check immediately bounces it again to the
        # pending page, so this ends up as a 2-hop redirect rather than a
        # plain 200 on the login page.
        self.assertEqual(resp.status_code, 302)
        self.assertEqual(resp.url, '/shop/login/')

    def test_no_shopkeeper_session_redirects_to_login(self):
        self.client.session.flush()
        resp = self.client.get('/shop/dashboard/')
        self.assertRedirects(resp, '/shop/login/')

    def test_approved_shopkeeper_can_access_dashboard(self):
        self.shopkeeper.is_approved = True
        self.shopkeeper.save(update_fields=['is_approved'])
        resp = self.client.get('/shop/dashboard/')
        self.assertEqual(resp.status_code, 200)


# ---------------------------------------------------------------------------
# Order management (shopkeeper side)
# ---------------------------------------------------------------------------
class ShopOrderManagementTests(TestCase):
    def setUp(self):
        self.shopkeeper = make_shopkeeper()
        self.customer = make_customer()
        self.product = make_product(self.shopkeeper, stock=3)
        session = self.client.session
        session['shopkeeper_id'] = self.shopkeeper.id
        session.save()

        self.order = Order.objects.create(
            customer=self.customer, shopkeeper=self.shopkeeper, shop_order_number=1,
            fulfillment_method='pickup', total_amount=Decimal('250.00'), status='placed',
        )
        OrderItem.objects.create(
            order=self.order, product=self.product, product_name=self.product.name,
            unit_price=Decimal('250.00'), quantity=2,
        )

    def test_advance_order_status_notifies_customer(self):
        resp = self.client.post(f'/shop/orders/{self.order.pk}/update/', {'action': 'advance'})
        self.assertEqual(resp.status_code, 302)
        self.order.refresh_from_db()
        self.assertEqual(self.order.status, 'packed')  # pickup flow: placed -> packed
        self.assertTrue(
            Notification.objects.filter(customer=self.customer, notif_type='order_packed').exists()
        )

    def test_cancel_order_restocks_and_notifies_customer(self):
        self.client.post(f'/shop/orders/{self.order.pk}/update/', {'action': 'cancel'})
        self.order.refresh_from_db()
        self.product.refresh_from_db()
        self.assertEqual(self.order.status, 'cancelled')
        self.assertEqual(self.product.stock, 5)  # 3 + 2 restocked
        self.assertTrue(
            Notification.objects.filter(customer=self.customer, notif_type='order_cancelled').exists()
        )

    def test_cancelling_twice_does_not_double_restock(self):
        self.client.post(f'/shop/orders/{self.order.pk}/update/', {'action': 'cancel'})
        self.client.post(f'/shop/orders/{self.order.pk}/update/', {'action': 'cancel'})
        self.product.refresh_from_db()
        self.assertEqual(self.product.stock, 5)  # not 7

    def test_cannot_manage_another_shops_order(self):
        other_shop = make_shopkeeper(mobile_number='9000000001', email='other@example.com')
        other_order = Order.objects.create(
            customer=self.customer, shopkeeper=other_shop, shop_order_number=1,
            fulfillment_method='pickup', total_amount=Decimal('10.00'),
        )
        resp = self.client.post(f'/shop/orders/{other_order.pk}/update/', {'action': 'advance'})
        self.assertEqual(resp.status_code, 404)

    def test_status_filter_includes_packed(self):
        # Regression test: the 'packed' filter chip used to be missing
        # from status_counts, silently resetting to "all" instead of
        # actually filtering.
        self.order.status = 'packed'
        self.order.save(update_fields=['status'])
        resp = self.client.get('/shop/orders/?status=packed')
        self.assertEqual(resp.context['selected_status'], 'packed')
        self.assertEqual(resp.context['status_counts']['packed'], 1)
        self.assertEqual(list(resp.context['orders']), [self.order])


# ---------------------------------------------------------------------------
# Offline sales (manual stock deduction)
# ---------------------------------------------------------------------------
class OfflineSaleTests(TestCase):
    def setUp(self):
        self.shopkeeper = make_shopkeeper()
        self.product = make_product(self.shopkeeper, stock=10, price=Decimal("50.00"))
        session = self.client.session
        session['shopkeeper_id'] = self.shopkeeper.id
        session.save()

    def _post(self, **overrides):
        data = dict(
            product=self.product.pk, quantity='2', unit_price='50.00',
            sale_date='', sale_hour='', sale_minute='', notes='',
        )
        data.update(overrides)
        return self.client.post('/shop/sales/add/', data)

    def test_recording_a_catalog_sale_deducts_stock(self):
        resp = self._post()
        self.assertRedirects(resp, '/shop/sales/')
        self.product.refresh_from_db()
        self.assertEqual(self.product.stock, 8)
        sale = OfflineSale.objects.get(shopkeeper=self.shopkeeper)
        self.assertEqual(sale.total_amount, Decimal('100.00'))

    def test_manual_entry_without_a_catalog_product_does_not_touch_stock(self):
        self._post(product='', product_name='Loose item')
        self.product.refresh_from_db()
        self.assertEqual(self.product.stock, 10)
        self.assertTrue(OfflineSale.objects.filter(product_name='Loose item').exists())

    def test_insufficient_stock_rejected(self):
        resp = self._post(quantity='999')
        self.assertEqual(resp.status_code, 200)  # re-renders the form with an error
        self.assertFalse(OfflineSale.objects.exists())
        self.product.refresh_from_db()
        self.assertEqual(self.product.stock, 10)

    def test_deactivated_product_excluded_from_picker(self):
        # Regression test: a soft-deleted (is_active=False) product with
        # remaining stock used to still appear in the dropdown.
        self.product.is_active = False
        self.product.save(update_fields=['is_active'])
        resp = self.client.get('/shop/sales/add/')
        self.assertNotIn(self.product, list(resp.context['products']))

    def test_cannot_sell_another_shops_product(self):
        other_shop = make_shopkeeper(mobile_number='9000000001', email='other@example.com')
        other_product = make_product(other_shop, stock=10)
        self._post(product=other_product.pk, product_name='')
        # falls through to manual entry since the product lookup is scoped
        # to this shopkeeper and finds nothing
        other_product.refresh_from_db()
        self.assertEqual(other_product.stock, 10)
