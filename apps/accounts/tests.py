"""
Automated tests for the customer-facing flows: signup, login, password
reset OTP, cart, checkout, orders, addresses, and notifications.

Each TestCase is self-contained (creates whatever Shopkeeper/Product/
Customer rows it needs), so these can run in any order and don't depend
on fixtures or a particular database state.
"""
from datetime import time, timedelta
from decimal import Decimal

from django.core import mail
from django.test import TestCase
from django.utils import timezone

from apps.accounts.models import (
    Address, CartItem, Customer, Notification, Order, OrderItem, StockAlert,
)
from apps.products.models import Offer, Product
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


# ---------------------------------------------------------------------------
# Signup
# ---------------------------------------------------------------------------
class SignupTests(TestCase):
    def test_valid_signup_creates_customer_and_welcome_notification(self):
        resp = self.client.post('/signup/', {
            'name': 'Jane Doe', 'mobile_number': '9876501234', 'email': 'jane@example.com',
            'password': 'pass1234', 'confirm_password': 'pass1234',
        })
        self.assertRedirects(resp, '/login/')
        customer = Customer.objects.get(mobile_number='9876501234')
        self.assertTrue(customer.check_password('pass1234'))
        self.assertTrue(
            Notification.objects.filter(customer=customer, notif_type='welcome').exists()
        )

    def test_duplicate_mobile_number_rejected(self):
        make_customer(mobile_number='9876501234', email='first@example.com')
        self.client.post('/signup/', {
            'name': 'Jane', 'mobile_number': '9876501234', 'email': 'second@example.com',
            'password': 'pass1234', 'confirm_password': 'pass1234',
        })
        self.assertEqual(Customer.objects.filter(mobile_number='9876501234').count(), 1)

    def test_duplicate_email_rejected_case_insensitively(self):
        # Regression test: signup used to check email uniqueness
        # case-sensitively while password reset looked it up
        # case-insensitively, letting two accounts collide.
        make_customer(mobile_number='9876501234', email='Jane@Example.com')
        self.client.post('/signup/', {
            'name': 'Jane2', 'mobile_number': '9111111111', 'email': 'jane@example.com',
            'password': 'pass1234', 'confirm_password': 'pass1234',
        })
        self.assertFalse(Customer.objects.filter(mobile_number='9111111111').exists())

    def test_invalid_mobile_number_format_rejected(self):
        self.client.post('/signup/', {
            'name': 'Jane', 'mobile_number': '12345', 'email': 'jane@example.com',
            'password': 'pass1234', 'confirm_password': 'pass1234',
        })
        self.assertFalse(Customer.objects.filter(email='jane@example.com').exists())

    def test_weak_password_rejected(self):
        self.client.post('/signup/', {
            'name': 'Jane', 'mobile_number': '9876501234', 'email': 'jane@example.com',
            'password': 'abcdef', 'confirm_password': 'abcdef',  # letters only, no digit
        })
        self.assertFalse(Customer.objects.filter(mobile_number='9876501234').exists())

    def test_mismatched_passwords_rejected(self):
        self.client.post('/signup/', {
            'name': 'Jane', 'mobile_number': '9876501234', 'email': 'jane@example.com',
            'password': 'pass1234', 'confirm_password': 'pass9999',
        })
        self.assertFalse(Customer.objects.filter(mobile_number='9876501234').exists())


# ---------------------------------------------------------------------------
# Login
# ---------------------------------------------------------------------------
class LoginTests(TestCase):
    def setUp(self):
        self.customer = make_customer()

    def test_valid_login_redirects_home_and_sets_session(self):
        resp = self.client.post('/login/', {
            'mobile_number': self.customer.mobile_number, 'password': 'custpass1',
        })
        self.assertRedirects(resp, '/home/')
        self.assertEqual(self.client.session['customer_id'], self.customer.id)

    def test_invalid_password_does_not_log_in(self):
        self.client.post('/login/', {
            'mobile_number': self.customer.mobile_number, 'password': 'wrongpass',
        })
        self.assertNotIn('customer_id', self.client.session)

    def test_unknown_mobile_number_does_not_log_in(self):
        self.client.post('/login/', {'mobile_number': '9000000000', 'password': 'whatever1'})
        self.assertNotIn('customer_id', self.client.session)

    def test_login_rotates_session_key(self):
        # Regression test: login used to set customer_id without rotating
        # the session key, leaving the app open to session fixation.
        self.client.get('/login/')
        pre_key = self.client.session.session_key
        self.client.post('/login/', {
            'mobile_number': self.customer.mobile_number, 'password': 'custpass1',
        })
        post_key = self.client.session.session_key
        self.assertIsNotNone(pre_key)
        self.assertNotEqual(pre_key, post_key)

    def test_login_preserves_a_coexisting_shopkeeper_session(self):
        shopkeeper = make_shopkeeper(mobile_number='9111111111', email='shop2@example.com')
        session = self.client.session
        session['shopkeeper_id'] = shopkeeper.id
        session.save()

        self.client.post('/login/', {
            'mobile_number': self.customer.mobile_number, 'password': 'custpass1',
        })

        self.assertEqual(self.client.session.get('shopkeeper_id'), shopkeeper.id)
        self.assertEqual(self.client.session.get('customer_id'), self.customer.id)


# ---------------------------------------------------------------------------
# Password reset OTP
# ---------------------------------------------------------------------------
class OtpPasswordResetTests(TestCase):
    def setUp(self):
        self.customer = make_customer()

    def test_forgot_password_issues_otp_by_email(self):
        resp = self.client.post('/forgot-password/', {'email': self.customer.email})
        self.assertRedirects(resp, '/verify-otp/')
        self.customer.refresh_from_db()
        self.assertEqual(len(self.customer.reset_otp), 6)
        self.assertIsNotNone(self.customer.reset_otp_expires_at)
        self.assertEqual(len(mail.outbox), 1)
        self.assertIn(self.customer.reset_otp, mail.outbox[0].body)

    def test_unknown_email_does_not_issue_otp(self):
        self.client.post('/forgot-password/', {'email': 'nobody@example.com'})
        self.assertEqual(len(mail.outbox), 0)

    def test_correct_otp_allows_password_reset(self):
        self.client.post('/forgot-password/', {'email': self.customer.email})
        self.customer.refresh_from_db()
        otp = self.customer.reset_otp

        resp = self.client.post('/verify-otp/', {'otp': otp})
        self.assertRedirects(resp, '/reset-password/')

        resp = self.client.post('/reset-password/', {
            'new_password': 'newpass1', 'confirm_password': 'newpass1',
        })
        self.assertRedirects(resp, '/login/')
        self.customer.refresh_from_db()
        self.assertTrue(self.customer.check_password('newpass1'))
        # OTP must be consumed so it can't be replayed.
        self.assertEqual(self.customer.reset_otp, '')

    def test_wrong_otp_rejected(self):
        self.client.post('/forgot-password/', {'email': self.customer.email})
        self.client.post('/verify-otp/', {'otp': '000000'})
        self.assertNotIn('reset_otp_verified', self.client.session)

    def test_expired_otp_rejected(self):
        self.client.post('/forgot-password/', {'email': self.customer.email})
        self.customer.refresh_from_db()
        self.customer.reset_otp_expires_at = timezone.now() - timedelta(minutes=1)
        self.customer.save(update_fields=['reset_otp_expires_at'])

        self.client.post('/verify-otp/', {'otp': self.customer.reset_otp})
        self.assertNotIn('reset_otp_verified', self.client.session)

    def test_otp_locks_out_after_too_many_wrong_attempts(self):
        # Regression test: the OTP endpoint used to have no rate limiting,
        # allowing an unlimited number of guesses against a 6-digit code.
        self.client.post('/forgot-password/', {'email': self.customer.email})
        self.customer.refresh_from_db()
        real_otp = self.customer.reset_otp

        for _ in range(6):
            self.client.post('/verify-otp/', {'otp': '000000'})

        self.customer.refresh_from_db()
        self.assertEqual(self.customer.reset_otp, '')  # invalidated after too many attempts

        # Even the real OTP is now rejected, since it's been cleared.
        self.client.post('/verify-otp/', {'otp': real_otp}, follow=True)
        self.assertNotIn('reset_otp_verified', self.client.session)

    def test_resend_otp_issues_a_new_code(self):
        self.client.post('/forgot-password/', {'email': self.customer.email})
        self.customer.refresh_from_db()
        first_otp = self.customer.reset_otp

        self.client.post('/resend-otp/')
        self.customer.refresh_from_db()
        self.assertEqual(len(mail.outbox), 2)
        # Astronomically unlikely to collide, but not guaranteed -- the
        # real assertion is just that a second email went out.
        self.assertNotEqual(first_otp, '')
        self.assertNotEqual(self.customer.reset_otp, '')


# ---------------------------------------------------------------------------
# Cart
# ---------------------------------------------------------------------------
class CartTests(TestCase):
    def setUp(self):
        self.shopkeeper = make_shopkeeper()
        self.customer = make_customer()
        self.product = make_product(self.shopkeeper, stock=10)
        session = self.client.session
        session['customer_id'] = self.customer.id
        session.save()

    def test_add_to_cart_creates_item_with_quantity_one(self):
        resp = self.client.post(f'/cart/add/{self.product.pk}/', HTTP_X_REQUESTED_WITH='XMLHttpRequest')
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json()['status'], 'ok')
        item = CartItem.objects.get(customer=self.customer, product=self.product)
        self.assertEqual(item.quantity, 1)

    def test_adding_again_increments_quantity(self):
        self.client.post(f'/cart/add/{self.product.pk}/')
        self.client.post(f'/cart/add/{self.product.pk}/')
        item = CartItem.objects.get(customer=self.customer, product=self.product)
        self.assertEqual(item.quantity, 2)

    def test_out_of_stock_product_cannot_be_added(self):
        self.product.stock = 0
        self.product.save(update_fields=['stock'])
        resp = self.client.post(f'/cart/add/{self.product.pk}/', HTTP_X_REQUESTED_WITH='XMLHttpRequest')
        self.assertEqual(resp.status_code, 400)
        self.assertFalse(CartItem.objects.filter(customer=self.customer, product=self.product).exists())

    def test_cannot_add_more_than_available_stock(self):
        # Regression test: adding to an already-in-cart item used to have
        # no stock ceiling at all.
        self.product.stock = 1
        self.product.save(update_fields=['stock'])
        self.client.post(f'/cart/add/{self.product.pk}/')  # quantity -> 1, matches stock

        resp = self.client.post(f'/cart/add/{self.product.pk}/', HTTP_X_REQUESTED_WITH='XMLHttpRequest')
        self.assertEqual(resp.status_code, 400)
        self.assertIn('Only 1', resp.json()['message'])
        item = CartItem.objects.get(customer=self.customer, product=self.product)
        self.assertEqual(item.quantity, 1)

    def test_stepper_increase_respects_stock_limit(self):
        self.product.stock = 1
        self.product.save(update_fields=['stock'])
        item = CartItem.objects.create(customer=self.customer, product=self.product, quantity=1)

        resp = self.client.post(
            f'/cart/{item.pk}/update/', {'action': 'increase'}, HTTP_X_REQUESTED_WITH='XMLHttpRequest'
        )
        self.assertEqual(resp.status_code, 400)
        item.refresh_from_db()
        self.assertEqual(item.quantity, 1)

    def test_stepper_decrease_to_zero_removes_item(self):
        item = CartItem.objects.create(customer=self.customer, product=self.product, quantity=1)
        resp = self.client.post(
            f'/cart/{item.pk}/update/', {'action': 'decrease'}, HTTP_X_REQUESTED_WITH='XMLHttpRequest'
        )
        self.assertEqual(resp.json()['removed'], True)
        self.assertFalse(CartItem.objects.filter(pk=item.pk).exists())

    def test_remove_cart_item(self):
        item = CartItem.objects.create(customer=self.customer, product=self.product, quantity=2)
        self.client.post(f'/cart/{item.pk}/remove/')
        self.assertFalse(CartItem.objects.filter(pk=item.pk).exists())

    def test_cart_total_applies_live_offer(self):
        Offer.objects.create(
            shopkeeper=self.shopkeeper, product=self.product, title="10% off",
            discount_percent=10, start_date=timezone.localdate() - timedelta(days=1),
            end_date=timezone.localdate() + timedelta(days=1),
        )
        CartItem.objects.create(customer=self.customer, product=self.product, quantity=2)
        resp = self.client.get('/cart/')
        self.assertEqual(resp.status_code, 200)
        # price 250.00 * 0.9 * 2 = 450.00
        self.assertEqual(resp.context['subtotal'], Decimal('450.00'))


# ---------------------------------------------------------------------------
# Checkout
# ---------------------------------------------------------------------------
class CheckoutTests(TestCase):
    def setUp(self):
        self.shopkeeper = make_shopkeeper()
        self.customer = make_customer()
        self.product = make_product(self.shopkeeper, stock=5, price=Decimal("100.00"))
        Address.objects.create(
            customer=self.customer, label='home', full_address='123 Test St',
            latitude=Decimal("17.0"), longitude=Decimal("78.0"), is_selected=True,
        )
        session = self.client.session
        session['customer_id'] = self.customer.id
        session.save()
        self.client.post(f'/cart/add/{self.product.pk}/')
        CartItem.objects.filter(customer=self.customer, product=self.product).update(quantity=2)

    def test_successful_checkout_creates_order_and_deducts_stock(self):
        resp = self.client.post('/checkout/', {f'fulfillment_{self.shopkeeper.pk}': 'delivery'})
        self.assertRedirects(resp, '/checkout/success/')

        order = Order.objects.get(customer=self.customer, shopkeeper=self.shopkeeper)
        self.assertEqual(order.status, 'placed')
        self.assertEqual(order.total_amount, Decimal('200.00'))
        self.assertEqual(OrderItem.objects.get(order=order).quantity, 2)

        self.product.refresh_from_db()
        self.assertEqual(self.product.stock, 3)  # 5 - 2
        self.assertFalse(CartItem.objects.filter(customer=self.customer).exists())

    def test_checkout_rejected_when_cart_exceeds_current_stock(self):
        self.product.stock = 1  # less than the 2 already in cart
        self.product.save(update_fields=['stock'])

        resp = self.client.post(
            '/checkout/', {f'fulfillment_{self.shopkeeper.pk}': 'delivery'}, follow=True
        )
        self.assertRedirects(resp, '/cart/')
        self.assertFalse(Order.objects.filter(customer=self.customer).exists())
        self.product.refresh_from_db()
        self.assertEqual(self.product.stock, 1)  # untouched

    def test_pickup_order_does_not_require_an_address(self):
        Address.objects.all().delete()
        self.customer.address = ''
        self.customer.save(update_fields=['address'])

        resp = self.client.post('/checkout/', {f'fulfillment_{self.shopkeeper.pk}': 'pickup'})
        self.assertRedirects(resp, '/checkout/success/')
        order = Order.objects.get(customer=self.customer)
        self.assertEqual(order.fulfillment_method, 'pickup')
        self.assertEqual(order.delivery_address, '')

    def test_delivery_only_shop_requires_an_address(self):
        Address.objects.all().delete()
        self.customer.address = ''
        self.customer.latitude = None
        self.customer.longitude = None
        self.customer.save()
        self.shopkeeper.pickup_available = False
        self.shopkeeper.save(update_fields=['pickup_available'])

        resp = self.client.post('/checkout/', follow=True)
        self.assertRedirects(resp, '/addresses/')
        self.assertFalse(Order.objects.filter(customer=self.customer).exists())

    def test_per_shop_order_numbers_increment_independently(self):
        self.client.post('/checkout/', {f'fulfillment_{self.shopkeeper.pk}': 'delivery'})
        first_order = Order.objects.get(customer=self.customer)
        self.assertEqual(first_order.shop_order_number, 1)

        self.client.post(f'/cart/add/{self.product.pk}/')
        self.client.post('/checkout/', {f'fulfillment_{self.shopkeeper.pk}': 'pickup'})
        second_order = Order.objects.exclude(pk=first_order.pk).get(customer=self.customer)
        self.assertEqual(second_order.shop_order_number, 2)

    def test_checkout_notifies_customer_and_shopkeeper(self):
        self.client.post('/checkout/', {f'fulfillment_{self.shopkeeper.pk}': 'delivery'})
        self.assertTrue(
            Notification.objects.filter(recipient_type='customer', customer=self.customer, notif_type='order_placed').exists()
        )
        self.assertTrue(
            Notification.objects.filter(recipient_type='shopkeeper', shopkeeper=self.shopkeeper, notif_type='new_order').exists()
        )


# ---------------------------------------------------------------------------
# Orders (cancellation, restocking)
# ---------------------------------------------------------------------------
class OrderTests(TestCase):
    def setUp(self):
        self.shopkeeper = make_shopkeeper()
        self.customer = make_customer()
        self.product = make_product(self.shopkeeper, stock=5, price=Decimal("100.00"))
        session = self.client.session
        session['customer_id'] = self.customer.id
        session.save()

        self.order = Order.objects.create(
            customer=self.customer, shopkeeper=self.shopkeeper, shop_order_number=1,
            fulfillment_method='delivery', total_amount=Decimal('200.00'), status='placed',
        )
        OrderItem.objects.create(
            order=self.order, product=self.product, product_name=self.product.name,
            unit_price=Decimal('100.00'), quantity=2,
        )
        self.product.stock = 3  # simulate the 2 units already deducted at checkout
        self.product.save(update_fields=['stock'])

    def test_cancel_placed_order_restocks_product(self):
        resp = self.client.post(f'/my-orders/{self.order.pk}/cancel/')
        self.assertRedirects(resp, f'/my-orders/{self.order.pk}/')
        self.order.refresh_from_db()
        self.product.refresh_from_db()
        self.assertEqual(self.order.status, 'cancelled')
        self.assertEqual(self.product.stock, 5)  # 3 + 2 restocked

    def test_cancelling_twice_does_not_double_restock(self):
        # Regression test: concurrent/duplicate cancel requests used to be
        # able to restock the same order more than once.
        self.client.post(f'/my-orders/{self.order.pk}/cancel/')
        self.client.post(f'/my-orders/{self.order.pk}/cancel/')
        self.product.refresh_from_db()
        self.assertEqual(self.product.stock, 5)  # not 7

    def test_delivered_order_cannot_be_cancelled(self):
        self.order.status = 'delivered'
        self.order.save(update_fields=['status'])
        self.client.post(f'/my-orders/{self.order.pk}/cancel/')
        self.order.refresh_from_db()
        self.product.refresh_from_db()
        self.assertEqual(self.order.status, 'delivered')
        self.assertEqual(self.product.stock, 3)  # untouched

    def test_cancelling_notifies_shopkeeper(self):
        self.client.post(f'/my-orders/{self.order.pk}/cancel/')
        self.assertTrue(
            Notification.objects.filter(
                recipient_type='shopkeeper', shopkeeper=self.shopkeeper, notif_type='order_cancelled_by_customer'
            ).exists()
        )

    def test_my_orders_list_only_shows_own_orders(self):
        other_customer = make_customer(mobile_number='9000000001', email='other@example.com')
        Order.objects.create(
            customer=other_customer, shopkeeper=self.shopkeeper, shop_order_number=2,
            fulfillment_method='pickup', total_amount=Decimal('50.00'),
        )
        resp = self.client.get('/my-orders/')
        orders = list(resp.context['orders'])
        self.assertEqual(orders, [self.order])

    def test_cannot_view_another_customers_order_detail(self):
        other_customer = make_customer(mobile_number='9000000001', email='other@example.com')
        other_order = Order.objects.create(
            customer=other_customer, shopkeeper=self.shopkeeper, shop_order_number=2,
            fulfillment_method='pickup', total_amount=Decimal('50.00'),
        )
        resp = self.client.get(f'/my-orders/{other_order.pk}/')
        self.assertEqual(resp.status_code, 404)


# ---------------------------------------------------------------------------
# Address management
# ---------------------------------------------------------------------------
class AddressTests(TestCase):
    def setUp(self):
        self.customer = make_customer()
        session = self.client.session
        session['customer_id'] = self.customer.id
        session.save()

    def test_add_address_selects_it_and_syncs_customer(self):
        resp = self.client.post('/addresses/add/', {
            'full_address': '42 New Street', 'label': 'home',
            'latitude': '17.5', 'longitude': '78.5',
        })
        self.assertRedirects(resp, '/addresses/')
        address = Address.objects.get(customer=self.customer)
        self.assertTrue(address.is_selected)
        self.customer.refresh_from_db()
        self.assertEqual(self.customer.address, '42 New Street')

    def test_selecting_a_different_address_deselects_the_previous_one(self):
        first = Address.objects.create(customer=self.customer, full_address='A', is_selected=True)
        second = Address.objects.create(customer=self.customer, full_address='B', is_selected=False)

        self.client.post(f'/addresses/{second.pk}/select/')

        first.refresh_from_db()
        second.refresh_from_db()
        self.assertFalse(first.is_selected)
        self.assertTrue(second.is_selected)
        self.customer.refresh_from_db()
        self.assertEqual(self.customer.address, 'B')

    def test_deleting_the_selected_address_clears_customer_fields(self):
        address = Address.objects.create(
            customer=self.customer, full_address='Only address', is_selected=True,
            latitude=Decimal("17.0"), longitude=Decimal("78.0"),
        )
        self.customer.address = 'Only address'
        self.customer.save(update_fields=['address'])

        self.client.post(f'/addresses/{address.pk}/delete/')

        self.assertFalse(Address.objects.filter(pk=address.pk).exists())
        self.customer.refresh_from_db()
        self.assertEqual(self.customer.address, '')

    def test_cannot_edit_another_customers_address(self):
        other_customer = make_customer(mobile_number='9000000001', email='other@example.com')
        other_address = Address.objects.create(customer=other_customer, full_address='Not yours')
        resp = self.client.get(f'/addresses/{other_address.pk}/edit/')
        self.assertEqual(resp.status_code, 404)


# ---------------------------------------------------------------------------
# Notifications
# ---------------------------------------------------------------------------
class NotificationTests(TestCase):
    def setUp(self):
        self.customer = make_customer()
        session = self.client.session
        session['customer_id'] = self.customer.id
        session.save()

    def test_unread_count_shown_via_context_processor(self):
        Notification.notify_customer(self.customer, 'welcome', 'Hi', 'Welcome!', context={})
        resp = self.client.get('/home/')
        self.assertEqual(resp.context['unread_notifications_count'], 1)

    def test_viewing_notifications_marks_them_read(self):
        Notification.notify_customer(self.customer, 'welcome', 'Hi', 'Welcome!', context={})
        self.client.get('/notifications/')
        self.assertFalse(
            Notification.objects.filter(customer=self.customer, is_read=False).exists()
        )

    def test_delete_single_notification(self):
        n = Notification.notify_customer(self.customer, 'welcome', 'Hi', 'Welcome!', context={})
        self.client.post(f'/notifications/{n.pk}/delete/')
        self.assertFalse(Notification.objects.filter(pk=n.pk).exists())

    def test_clear_all_notifications(self):
        Notification.notify_customer(self.customer, 'welcome', 'Hi', 'Welcome!', context={})
        Notification.notify_customer(self.customer, 'new_offer', 'Offer', 'New offer!', context={})
        self.client.post('/notifications/clear/')
        self.assertFalse(Notification.objects.filter(customer=self.customer).exists())

    def test_cannot_delete_another_customers_notification(self):
        other_customer = make_customer(mobile_number='9000000001', email='other@example.com')
        other_notification = Notification.notify_customer(
            other_customer, 'welcome', 'Hi', 'Welcome!', context={}
        )
        self.client.post(f'/notifications/{other_notification.pk}/delete/')
        self.assertTrue(Notification.objects.filter(pk=other_notification.pk).exists())

    def test_stock_alert_fires_back_in_stock_notification(self):
        shopkeeper = make_shopkeeper()
        product = make_product(shopkeeper, stock=0)
        StockAlert.objects.create(customer=self.customer, product=product)

        from apps.products.views import notify_back_in_stock
        product.stock = 5
        product.save(update_fields=['stock'])
        notify_back_in_stock(product)

        self.assertTrue(
            Notification.objects.filter(customer=self.customer, notif_type='back_in_stock', product=product).exists()
        )
        self.assertFalse(StockAlert.objects.filter(customer=self.customer, product=product).exists())
