"""
Automated tests for the shopkeeper-facing flows: signup, login, password
reset OTP, approval-gated permissions, order management, and offline
sales (manual stock deduction).
"""
from datetime import time, timedelta
from decimal import Decimal
from io import BytesIO

from django.core import mail
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import IntegrityError, transaction
from django.test import TestCase
from django.utils import timezone
from PIL import Image

from apps.common import otp_utils
from apps.accounts.models import Notification
from apps.analytics.models import OfflineSale
from apps.geography.models import Village
from apps.shops.models import Shopkeeper
from apps.common.test_helpers import (
    make_shopkeeper, make_customer, make_product, make_order, any_village,
    login_as_shopkeeper, LoggedInShopkeeperTestCase, extract_otp_from_email,
)


def _fake_photo(name='photo.jpg'):
    """A real, tiny, valid JPEG -- for tests that need an upload to pass
    validate_image_upload (see apps.common.tests for that function's own
    tests)."""
    buffer = BytesIO()
    Image.new('RGB', (10, 10), (255, 0, 0)).save(buffer, format='JPEG')
    buffer.seek(0)
    return SimpleUploadedFile(name, buffer.read(), content_type='image/jpeg')


def _fake_bad_upload(name='photo.jpg'):
    """Not a real image, despite the filename/content-type -- for tests
    that need validate_image_upload to reject an upload."""
    return SimpleUploadedFile(name, b'not actually an image', content_type='image/jpeg')


def _oversized_upload(name='photo.jpg'):
    """Genuinely large content (not just an overridden .size attribute --
    that doesn't survive the test client's multipart encode/decode round
    trip, since the server reconstructs the uploaded file from the real
    bytes it received). The content itself doesn't need to be a real
    image: validate_image_upload's size check runs, and rejects, before
    it ever tries to decode the file as one."""
    return SimpleUploadedFile(name, b'x' * (6 * 1024 * 1024), content_type='image/jpeg')


def signup_form(**overrides):
    """A valid shopkeeper-signup POST body. village is resolved via
    any_village() (rather than baked into a module-level constant) since
    the pilot geography seed data doesn't exist yet at module-import
    time -- the test database isn't built until after test modules are
    discovered -- and, separately, isn't guaranteed to still exist by
    the time any one test runs either (see any_village's own docstring)."""
    data = dict(
        owner_name="New Owner", mobile_number="9876500001", alternate_mobile_number="",
        email="newshop@example.com", password="shoppass1", confirm_password="shoppass1",
        shop_name="New Shop", house_number="1", street="Main St",
        village=str(any_village().pk),
        pincode="500001",
        latitude="17.0", longitude="78.0",
        opening_time="09:00", closing_time="21:00",
        delivery_available="yes", delivery_radius_km="5", pickup_available="yes",
    )
    data.update(overrides)
    return data


# ---------------------------------------------------------------------------
# Signup
# ---------------------------------------------------------------------------
class ShopkeeperSignupTests(TestCase):
    def test_valid_signup_creates_shopkeeper_pending_approval(self):
        resp = self.client.post('/shop/signup/', signup_form())
        self.assertRedirects(resp, '/shop/pending/')
        shopkeeper = Shopkeeper.objects.get(user__mobile_number='9876500001')
        self.assertFalse(shopkeeper.is_approved)
        self.assertTrue(shopkeeper.user.check_password('shoppass1'))

    def test_duplicate_mobile_number_rejected(self):
        make_shopkeeper(mobile_number='9876500001', email='first@example.com')
        self.client.post('/shop/signup/', signup_form())
        self.assertEqual(Shopkeeper.objects.filter(user__mobile_number='9876500001').count(), 1)

    def test_duplicate_email_rejected_case_insensitively(self):
        make_shopkeeper(mobile_number='9111111111', email='NewShop@Example.com')
        self.client.post('/shop/signup/', signup_form())
        self.assertFalse(Shopkeeper.objects.filter(user__mobile_number='9876500001').exists())

    def test_missing_required_address_field_rejected(self):
        self.client.post('/shop/signup/', signup_form(street=''))
        self.assertFalse(Shopkeeper.objects.filter(user__mobile_number='9876500001').exists())

    def test_invalid_village_rejected(self):
        self.client.post('/shop/signup/', signup_form(village='999999'))
        self.assertFalse(Shopkeeper.objects.filter(user__mobile_number='9876500001').exists())

    def test_signup_without_email_succeeds(self):
        # Email is optional (the original MVP requirement).
        form = signup_form()
        del form['email']
        resp = self.client.post('/shop/signup/', form)
        self.assertRedirects(resp, '/shop/pending/')
        shopkeeper = Shopkeeper.objects.get(user__mobile_number='9876500001')
        self.assertIsNone(shopkeeper.user.email)

    def test_two_shops_can_both_have_no_email(self):
        make_shopkeeper(mobile_number='9000000001', email=None)
        resp = self.client.post('/shop/signup/', signup_form(email=''))
        self.assertRedirects(resp, '/shop/pending/')
        self.assertTrue(Shopkeeper.objects.filter(user__mobile_number='9876500001').exists())

    def test_identical_opening_and_closing_time_rejected(self):
        resp = self.client.post('/shop/signup/', signup_form(opening_time='09:00', closing_time='09:00'))
        self.assertRedirects(resp, '/shop/signup/')
        self.assertFalse(Shopkeeper.objects.filter(user__mobile_number='9876500001').exists())

    def test_lone_latitude_without_longitude_is_dropped_not_rejected(self):
        # A single coordinate is useless -- rather than fail the whole
        # signup over it, both are silently dropped to NULL (matching the
        # database's own lat/lng-together CheckConstraint).
        resp = self.client.post('/shop/signup/', signup_form(latitude='17.0', longitude=''))
        self.assertRedirects(resp, '/shop/pending/')
        shopkeeper = Shopkeeper.objects.get(user__mobile_number='9876500001')
        self.assertIsNone(shopkeeper.latitude)
        self.assertIsNone(shopkeeper.longitude)

    def test_out_of_range_latitude_is_dropped_not_rejected(self):
        resp = self.client.post('/shop/signup/', signup_form(latitude='200', longitude='78.0'))
        self.assertRedirects(resp, '/shop/pending/')
        shopkeeper = Shopkeeper.objects.get(user__mobile_number='9876500001')
        self.assertIsNone(shopkeeper.latitude)
        self.assertIsNone(shopkeeper.longitude)

    def test_valid_shop_photo_and_logo_are_saved(self):
        resp = self.client.post('/shop/signup/', signup_form(
            shop_photo=_fake_photo('shop.jpg'), shop_logo=_fake_photo('logo.jpg'),
        ))
        self.assertRedirects(resp, '/shop/pending/')
        shopkeeper = Shopkeeper.objects.get(user__mobile_number='9876500001')
        self.assertTrue(shopkeeper.shop_photo)
        self.assertTrue(shopkeeper.shop_logo)

    def test_invalid_shop_photo_rejected(self):
        resp = self.client.post('/shop/signup/', signup_form(shop_photo=_fake_bad_upload()))
        self.assertRedirects(resp, '/shop/signup/')
        self.assertFalse(Shopkeeper.objects.filter(user__mobile_number='9876500001').exists())

    def test_invalid_shop_logo_rejected(self):
        resp = self.client.post('/shop/signup/', signup_form(shop_logo=_fake_bad_upload()))
        self.assertRedirects(resp, '/shop/signup/')
        self.assertFalse(Shopkeeper.objects.filter(user__mobile_number='9876500001').exists())

    def test_oversized_shop_photo_rejected(self):
        resp = self.client.post('/shop/signup/', signup_form(shop_photo=_oversized_upload()))
        self.assertRedirects(resp, '/shop/signup/')
        self.assertFalse(Shopkeeper.objects.filter(user__mobile_number='9876500001').exists())


# ---------------------------------------------------------------------------
# Dual-role signup -- a customer account adding a shop-owner profile under
# the same mobile number, instead of being blocked as "already
# registered". See apps.accounts.tests.DualRoleCustomerSignupTests for the
# mirror image (shop owner adding a customer profile), and
# apps.common.auth_flows.find_other_role_account for the shared logic.
# ---------------------------------------------------------------------------
class DualRoleShopSignupTests(TestCase):
    def test_customer_can_add_a_shop_owner_profile_with_the_same_number(self):
        customer = make_customer(mobile_number='9876500001', email='cust@example.com')
        resp = self.client.post('/shop/signup/', signup_form(
            mobile_number='9876500001', password='custpass1', confirm_password='custpass1',
        ))
        self.assertRedirects(resp, '/shop/pending/')
        shopkeeper = Shopkeeper.objects.get(user_id=customer.user_id)
        self.assertTrue(shopkeeper.user.is_customer)
        self.assertTrue(shopkeeper.user.is_shop_owner)

    def test_adding_a_shop_owner_profile_with_the_wrong_password_is_rejected(self):
        make_customer(mobile_number='9876500001', email='cust@example.com')
        resp = self.client.post('/shop/signup/', signup_form(
            mobile_number='9876500001', password='wrongpass1', confirm_password='wrongpass1',
        ))
        self.assertRedirects(resp, '/shop/signup/')
        self.assertFalse(Shopkeeper.objects.filter(user__mobile_number='9876500001').exists())

    def test_joining_keeps_the_existing_account_email_not_the_resubmitted_one(self):
        customer = make_customer(mobile_number='9876500001', email='original@example.com')
        self.client.post('/shop/signup/', signup_form(
            mobile_number='9876500001', email='different@example.com',
            password='custpass1', confirm_password='custpass1',
        ))
        customer.user.refresh_from_db()
        self.assertEqual(customer.user.email, 'original@example.com')

    def test_signing_up_twice_as_shopkeeper_is_still_rejected_as_already_registered(self):
        make_shopkeeper(mobile_number='9876500001', email='shop@example.com')
        resp = self.client.post('/shop/signup/', signup_form(mobile_number='9876500001'))
        self.assertRedirects(resp, '/shop/signup/')
        self.assertEqual(Shopkeeper.objects.filter(user__mobile_number='9876500001').count(), 1)

    def test_new_shop_still_starts_unapproved_even_when_joining(self):
        # Already having a customer profile doesn't fast-track shop
        # approval -- the shop itself is still brand new and pending.
        make_customer(mobile_number='9876500001', email='cust@example.com')
        resp = self.client.post('/shop/signup/', signup_form(
            mobile_number='9876500001', password='custpass1', confirm_password='custpass1',
        ))
        self.assertRedirects(resp, '/shop/pending/')
        shopkeeper = Shopkeeper.objects.get(user__mobile_number='9876500001')
        self.assertFalse(shopkeeper.is_approved)


# ---------------------------------------------------------------------------
# Model-level constraints (Shopkeeper lat/lng, opening/closing time) --
# the database-level backstop behind the view-layer checks above.
# ---------------------------------------------------------------------------
class ShopkeeperConstraintTests(TestCase):
    def test_latitude_out_of_range_rejected_at_the_database_level(self):
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                make_shopkeeper(latitude=Decimal('200.0'), longitude=Decimal('78.0'))

    def test_longitude_out_of_range_rejected_at_the_database_level(self):
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                make_shopkeeper(latitude=Decimal('17.0'), longitude=Decimal('200.0'))

    def test_lone_latitude_without_longitude_rejected_at_the_database_level(self):
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                make_shopkeeper(latitude=Decimal('17.0'), longitude=None)

    def test_identical_opening_and_closing_time_rejected_at_the_database_level(self):
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                make_shopkeeper(opening_time=time(9, 0), closing_time=time(9, 0))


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
        self.assertNotIn('_auth_user_id', self.client.session)

    def test_customer_only_account_cannot_log_in_as_shop_owner(self):
        # Regression case for the unified-auth login gate: a correct
        # mobile number + password isn't enough on its own -- this door
        # only opens for accounts that actually hold a shop-owner profile.
        customer = make_customer()
        self.client.post('/shop/login/', {
            'mobile_number': customer.mobile_number, 'password': 'custpass1',
        })
        self.assertNotIn('_auth_user_id', self.client.session)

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

    def test_dual_role_account_gets_both_customer_and_shop_owner_access(self):
        # Mirrors accounts.tests's equivalent, from the shop-login side --
        # one login now covers every role on the account.
        customer = make_customer()
        make_shopkeeper(user=customer.user, is_approved=True)

        self.client.post('/shop/login/', {
            'mobile_number': customer.mobile_number, 'password': 'custpass1',
        })

        self.assertEqual(self.client.get('/shop/dashboard/').status_code, 200)
        self.assertEqual(self.client.get('/home/').status_code, 200)


# ---------------------------------------------------------------------------
# Password reset OTP
# ---------------------------------------------------------------------------
class ShopkeeperOtpTests(TestCase):
    def setUp(self):
        self.shopkeeper = make_shopkeeper()

    def _forgot_password(self):
        return self.client.post('/shop/forgot-password/', {'email': self.shopkeeper.email})

    def _real_otp(self):
        """The actual OTP for the most recently sent email -- only its
        hash is stored (apps.common.otp_utils), so this is the only way
        to get the real code, same as a real user reading their email."""
        return extract_otp_from_email(mail.outbox[-1])

    def test_forgot_password_issues_otp_by_email(self):
        resp = self._forgot_password()
        self.assertRedirects(resp, '/shop/verify-otp/')
        self.shopkeeper.user.refresh_from_db()
        self.assertEqual(len(mail.outbox), 1)
        real_otp = self._real_otp()
        self.assertIsNotNone(real_otp)
        # Only a hash is stored -- never the OTP that was actually emailed.
        self.assertNotEqual(self.shopkeeper.user.reset_otp_hash, real_otp)

    def test_correct_otp_allows_password_reset(self):
        self._forgot_password()
        otp = self._real_otp()

        self.client.post('/shop/verify-otp/', {'otp': otp})
        resp = self.client.post('/shop/reset-password/', {
            'new_password': 'newpass1', 'confirm_password': 'newpass1',
        })
        self.assertRedirects(resp, '/shop/login/')
        self.shopkeeper.user.refresh_from_db()
        self.assertTrue(self.shopkeeper.user.check_password('newpass1'))

    def test_otp_locks_out_after_too_many_wrong_attempts(self):
        self._forgot_password()
        for _ in range(5):
            self.client.post('/shop/verify-otp/', {'otp': '000000'})
        self.shopkeeper.user.refresh_from_db()
        self.assertEqual(self.shopkeeper.user.reset_otp_hash, '')

    def test_resend_is_blocked_by_cooldown(self):
        # New: resending immediately (within otp_utils.RESEND_COOLDOWN)
        # is refused rather than emailing another code right away.
        self._forgot_password()
        self.client.post('/shop/resend-otp/')
        self.assertEqual(len(mail.outbox), 1)  # second send was blocked, not sent

    def test_issuing_too_many_otps_is_rate_limited(self):
        # New: replaces the old "resend shares the verify attempt budget"
        # design -- the account/IP issue-rate-limit (server-side, in the
        # database; see apps.users.models.OtpAttempt) is what actually
        # stops indefinite reissue+guess cycling now.
        for _ in range(otp_utils.MAX_ISSUES_PER_ACCOUNT):
            self.shopkeeper.user.refresh_from_db()
            self.shopkeeper.user.reset_otp_sent_at = timezone.now() - timedelta(minutes=1)
            self.shopkeeper.user.save(update_fields=['reset_otp_sent_at'])
            self._forgot_password()

        sent_before = len(mail.outbox)
        self.shopkeeper.user.refresh_from_db()
        self.shopkeeper.user.reset_otp_sent_at = timezone.now() - timedelta(minutes=1)
        self.shopkeeper.user.save(update_fields=['reset_otp_sent_at'])
        self._forgot_password()

        self.assertEqual(len(mail.outbox), sent_before)  # blocked, nothing new sent

    def test_logged_in_shopkeeper_can_only_reset_their_own_email(self):
        other = make_shopkeeper(mobile_number='9111111111', email='other@example.com')
        login_as_shopkeeper(self.client, self.shopkeeper)

        self.client.post('/shop/forgot-password/', {'email': other.email})
        other.user.refresh_from_db()
        self.assertEqual(other.user.reset_otp_hash, '')  # never issued for the other account


# ---------------------------------------------------------------------------
# Edit profile
# ---------------------------------------------------------------------------
class ShopkeeperEditProfileTests(LoggedInShopkeeperTestCase):
    def _post(self, **overrides):
        data = dict(
            owner_name=self.shopkeeper.owner_name, email=self.shopkeeper.email,
            mobile_number=self.shopkeeper.mobile_number, shop_name=self.shopkeeper.shop_name,
            house_number=self.shopkeeper.house_number, street=self.shopkeeper.street,
            village=str(self.shopkeeper.village_id),
            pincode=self.shopkeeper.pincode,
            latitude=str(self.shopkeeper.latitude), longitude=str(self.shopkeeper.longitude),
            opening_time='09:00', closing_time='21:00',
            delivery_available='yes', delivery_radius_km='5', pickup_available='yes',
        )
        data.update(overrides)
        return self.client.post('/shop/profile/edit/', data)

    def test_editing_street_saves(self):
        resp = self._post(street='New Street')
        self.assertRedirects(resp, '/shop/profile/')
        self.shopkeeper.refresh_from_db()
        self.assertEqual(self.shopkeeper.street, 'New Street')

    def test_editing_village_updates_the_whole_address_chain(self):
        # Picking a different village should cascade -- mandal/district/
        # state/country all get resolved through the new village, not
        # left over from whatever they were before.
        new_village = Village.objects.exclude(pk=self.shopkeeper.village_id).first()
        if new_village is None:
            # Only one village exists (e.g. any_village()'s own
            # throwaway fallback, right after a flush -- see that
            # function's docstring) -- this test specifically needs a
            # second, distinct one, so make one.
            new_village = Village.objects.create(panchayat=self.shopkeeper.village.panchayat, name='Second Test Village')
        resp = self._post(village=str(new_village.pk))
        self.assertRedirects(resp, '/shop/profile/')
        self.shopkeeper.refresh_from_db()
        self.assertEqual(self.shopkeeper.village_id, new_village.pk)
        self.assertEqual(self.shopkeeper.mandal, new_village.mandal.name)
        self.assertEqual(self.shopkeeper.district, new_village.district.name)
        self.assertEqual(self.shopkeeper.state, new_village.state.name)

    def test_invalid_village_rejected(self):
        resp = self._post(village='999999')
        self.assertRedirects(resp, '/shop/profile/edit/')
        self.shopkeeper.refresh_from_db()
        self.assertNotEqual(self.shopkeeper.village_id, 999999)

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

    def test_cannot_change_email_to_one_used_by_another_shopkeeper(self):
        # Regression test for the shared _validate_shopkeeper_fields
        # helper: the uniqueness check must exclude *this* shopkeeper's
        # own row but still catch a collision with someone else's.
        other = make_shopkeeper(mobile_number='9000000001', email='taken@example.com')
        resp = self._post(email=other.email)
        self.assertRedirects(resp, '/shop/profile/edit/')
        self.shopkeeper.refresh_from_db()
        self.assertNotEqual(self.shopkeeper.email, other.email)

    def test_cannot_change_mobile_number_to_one_used_by_another_shopkeeper(self):
        other = make_shopkeeper(mobile_number='9000000001', email='other2@example.com')
        resp = self._post(mobile_number=other.mobile_number)
        self.assertRedirects(resp, '/shop/profile/edit/')
        self.shopkeeper.refresh_from_db()
        self.assertNotEqual(self.shopkeeper.mobile_number, other.mobile_number)

    def test_clearing_email_saves_as_null(self):
        resp = self._post(email='')
        self.assertRedirects(resp, '/shop/profile/')
        self.shopkeeper.user.refresh_from_db()
        self.assertIsNone(self.shopkeeper.user.email)

    def test_valid_shop_photo_is_saved(self):
        resp = self._post(shop_photo=_fake_photo())
        self.assertRedirects(resp, '/shop/profile/')
        self.shopkeeper.refresh_from_db()
        self.assertTrue(self.shopkeeper.shop_photo)

    def test_invalid_shop_photo_rejected_and_nothing_else_saved_either(self):
        # A bad photo should block the whole update, not save the other
        # fields and silently drop just the photo.
        resp = self._post(street='Should Not Save', shop_photo=_fake_bad_upload())
        self.assertRedirects(resp, '/shop/profile/edit/')
        self.shopkeeper.refresh_from_db()
        self.assertNotEqual(self.shopkeeper.street, 'Should Not Save')
        self.assertFalse(self.shopkeeper.shop_photo)

    def test_oversized_shop_logo_rejected(self):
        resp = self._post(shop_logo=_oversized_upload())
        self.assertRedirects(resp, '/shop/profile/edit/')
        self.shopkeeper.refresh_from_db()
        self.assertFalse(self.shopkeeper.shop_logo)


# ---------------------------------------------------------------------------
# Approval-gated permissions
# ---------------------------------------------------------------------------
class ShopkeeperPermissionTests(LoggedInShopkeeperTestCase):
    """A not-yet-approved shopkeeper must be blocked from every
    shop-management page, not just the ones that happen to check it."""

    shopkeeper_kwargs = {'is_approved': False}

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
        order = make_order(self.shopkeeper, customer, total_amount=Decimal('10.00'), status='placed')
        resp = self.client.post(f'/shop/orders/{order.pk}/update/', {'action': 'advance'})
        self.assertRedirects(resp, '/shop/pending/')
        order.refresh_from_db()
        self.assertEqual(order.status, 'placed')  # untouched

    def test_products_add_blocked_when_unapproved(self):
        resp = self.client.get('/products/add/')
        # products/views.py's own permission helper redirects an
        # unapproved shopkeeper to 'shopkeeper_login' -- but since this
        # session is still authenticated (as a shop owner), shopkeeper_
        # login_view's own "already logged in" check immediately bounces
        # it again to the pending page, so this ends up as a 2-hop
        # redirect rather than a plain 200 on the login page.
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
class ShopOrderManagementTests(LoggedInShopkeeperTestCase):
    def setUp(self):
        super().setUp()
        self.customer = make_customer()
        self.product = make_product(self.shopkeeper, stock=3)
        self.order = make_order(
            self.shopkeeper, self.customer, items=[(self.product, 2, Decimal('250.00'))],
            total_amount=Decimal('250.00'), status='placed',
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
        other_order = make_order(other_shop, self.customer, total_amount=Decimal('10.00'))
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
class OfflineSaleTests(LoggedInShopkeeperTestCase):
    def setUp(self):
        super().setUp()
        self.product = make_product(self.shopkeeper, stock=10, price=Decimal("50.00"))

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


# ---------------------------------------------------------------------------
# Notifications (shopkeeper side -- shares apps.common.notification_inbox
# with the customer-side apps.accounts.tests.NotificationTests)
# ---------------------------------------------------------------------------
class ShopNotificationTests(LoggedInShopkeeperTestCase):
    def test_viewing_notifications_marks_them_read(self):
        Notification.notify_shopkeeper(self.shopkeeper, 'new_order', 'Hi', 'New order!', context={})
        self.client.get('/shop/notifications/')
        self.assertFalse(
            Notification.objects.filter(shopkeeper=self.shopkeeper, is_read=False).exists()
        )

    def test_delete_single_notification(self):
        n = Notification.notify_shopkeeper(self.shopkeeper, 'new_order', 'Hi', 'New order!', context={})
        self.client.post(f'/shop/notifications/{n.pk}/delete/')
        self.assertFalse(Notification.objects.filter(pk=n.pk).exists())

    def test_clear_all_notifications(self):
        Notification.notify_shopkeeper(self.shopkeeper, 'new_order', 'Hi', 'New order!', context={})
        Notification.notify_shopkeeper(self.shopkeeper, 'low_stock', 'Low stock', 'Running low!', context={})
        self.client.post('/shop/notifications/clear/')
        self.assertFalse(Notification.objects.filter(shopkeeper=self.shopkeeper).exists())

    def test_cannot_delete_another_shops_notification(self):
        other_shop = make_shopkeeper(mobile_number='9000000001', email='other@example.com')
        other_notification = Notification.notify_shopkeeper(other_shop, 'new_order', 'Hi', 'New order!', context={})
        self.client.post(f'/shop/notifications/{other_notification.pk}/delete/')
        self.assertTrue(Notification.objects.filter(pk=other_notification.pk).exists())


# ---------------------------------------------------------------------------
# Sales report (online + offline totals)
# ---------------------------------------------------------------------------
class SalesReportTests(LoggedInShopkeeperTestCase):
    def setUp(self):
        super().setUp()
        self.customer = make_customer()
        self.product = make_product(self.shopkeeper, stock=20, price=Decimal("50.00"))

    def test_offline_totals_match_the_individual_sales(self):
        # Regression test for collapsing three separate OfflineSale
        # queries (list, sum, count) into a list + one .aggregate() call
        # -- the reported totals must still match the individual rows.
        self._post_offline_sale(quantity='2', unit_price='50.00')
        self._post_offline_sale(quantity='3', unit_price='50.00')

        resp = self.client.get('/shop/sales/')
        self.assertEqual(resp.context['offline_count'], 2)
        self.assertEqual(resp.context['offline_total'], Decimal('250.00'))  # 100 + 150
        self.assertEqual(resp.context['grand_total'], Decimal('250.00'))  # no delivered online orders yet

    def test_grand_total_combines_online_and_offline(self):
        make_order(
            self.shopkeeper, self.customer, items=[(self.product, 1, Decimal('50.00'))],
            total_amount=Decimal('50.00'), status='delivered',
        )
        self._post_offline_sale(quantity='1', unit_price='50.00')

        resp = self.client.get('/shop/sales/')
        self.assertEqual(resp.context['online_total'], Decimal('50.00'))
        self.assertEqual(resp.context['offline_total'], Decimal('50.00'))
        self.assertEqual(resp.context['grand_total'], Decimal('100.00'))

    def _post_offline_sale(self, **overrides):
        data = dict(
            product=self.product.pk, quantity='1', unit_price='50.00',
            sale_date='', sale_hour='', sale_minute='', notes='',
        )
        data.update(overrides)
        return self.client.post('/shop/sales/add/', data)
