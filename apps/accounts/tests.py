"""
Automated tests for the customer-facing flows: signup, login, password
reset OTP, cart, checkout, orders, addresses, and notifications.

Each TestCase is self-contained (creates whatever Shopkeeper/Product/
Customer rows it needs), so these can run in any order and don't depend
on fixtures or a particular database state.
"""
import json
import threading
from datetime import timedelta
from decimal import Decimal

from django.core import mail
from django.db import IntegrityError, transaction, connection
from django.db.models.deletion import ProtectedError
from django.test import TestCase, TransactionTestCase, Client
from django.utils import timezone

from apps.accounts.models import (
    Address, CartItem, Customer, Notification, Order, OrderItem, StockAlert,
)
from apps.products.models import Offer
from apps.shops.models import Shopkeeper
from apps.users.models import User
from apps.common import otp_utils
from apps.common.test_helpers import (
    make_shopkeeper, make_customer, make_product, make_order,
    login_as_customer, login_as_shopkeeper, extract_otp_from_email,
)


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
        customer = Customer.objects.get(user__mobile_number='9876501234')
        self.assertTrue(customer.user.check_password('pass1234'))
        self.assertTrue(
            Notification.objects.filter(customer=customer, notif_type='welcome').exists()
        )

    def test_duplicate_mobile_number_rejected(self):
        make_customer(mobile_number='9876501234', email='first@example.com')
        self.client.post('/signup/', {
            'name': 'Jane', 'mobile_number': '9876501234', 'email': 'second@example.com',
            'password': 'pass1234', 'confirm_password': 'pass1234',
        })
        self.assertEqual(Customer.objects.filter(user__mobile_number='9876501234').count(), 1)

    def test_duplicate_email_rejected_case_insensitively(self):
        # Regression test: signup used to check email uniqueness
        # case-sensitively while password reset looked it up
        # case-insensitively, letting two accounts collide.
        make_customer(mobile_number='9876501234', email='Jane@Example.com')
        self.client.post('/signup/', {
            'name': 'Jane2', 'mobile_number': '9111111111', 'email': 'jane@example.com',
            'password': 'pass1234', 'confirm_password': 'pass1234',
        })
        self.assertFalse(Customer.objects.filter(user__mobile_number='9111111111').exists())

    def test_invalid_mobile_number_format_rejected(self):
        self.client.post('/signup/', {
            'name': 'Jane', 'mobile_number': '12345', 'email': 'jane@example.com',
            'password': 'pass1234', 'confirm_password': 'pass1234',
        })
        self.assertFalse(Customer.objects.filter(user__email='jane@example.com').exists())

    def test_signup_without_email_succeeds(self):
        # Email is optional (the original MVP requirement) -- omitting it
        # entirely shouldn't be treated as an error.
        resp = self.client.post('/signup/', {
            'name': 'No Email Jane', 'mobile_number': '9876501234',
            'password': 'pass1234', 'confirm_password': 'pass1234',
        })
        self.assertRedirects(resp, '/login/')
        customer = Customer.objects.get(user__mobile_number='9876501234')
        self.assertIsNone(customer.user.email)

    def test_blank_email_is_stored_as_null_not_empty_string(self):
        self.client.post('/signup/', {
            'name': 'Blank Email Jane', 'mobile_number': '9876501234', 'email': '   ',
            'password': 'pass1234', 'confirm_password': 'pass1234',
        })
        customer = Customer.objects.get(user__mobile_number='9876501234')
        self.assertIsNone(customer.user.email)
        self.assertNotEqual(customer.user.email, '')

    def test_two_accounts_can_both_have_no_email(self):
        # NULL is never a "duplicate" of another NULL -- unlike two blank
        # strings would be, which is exactly why an omitted email is
        # normalized to NULL rather than ''.
        make_customer(mobile_number='9000000001', email=None)
        resp = self.client.post('/signup/', {
            'name': 'Second No Email', 'mobile_number': '9876501234',
            'password': 'pass1234', 'confirm_password': 'pass1234',
        })
        self.assertRedirects(resp, '/login/')
        self.assertTrue(Customer.objects.filter(user__mobile_number='9876501234').exists())

    def test_weak_password_rejected(self):
        self.client.post('/signup/', {
            'name': 'Jane', 'mobile_number': '9876501234', 'email': 'jane@example.com',
            'password': 'abcdef', 'confirm_password': 'abcdef',  # letters only, no digit
        })
        self.assertFalse(Customer.objects.filter(user__mobile_number='9876501234').exists())

    def test_mismatched_passwords_rejected(self):
        self.client.post('/signup/', {
            'name': 'Jane', 'mobile_number': '9876501234', 'email': 'jane@example.com',
            'password': 'pass1234', 'confirm_password': 'pass9999',
        })
        self.assertFalse(Customer.objects.filter(user__mobile_number='9876501234').exists())

    def test_lone_latitude_without_longitude_is_dropped_not_rejected(self):
        # A single coordinate is useless -- rather than fail the whole
        # signup over it, both are silently dropped to NULL (matching the
        # database's own lat/lng-together CheckConstraint).
        resp = self.client.post('/signup/', {
            'name': 'Jane', 'mobile_number': '9876501234', 'email': 'jane@example.com',
            'password': 'pass1234', 'confirm_password': 'pass1234',
            'latitude': '17.0', 'longitude': '',
        })
        self.assertRedirects(resp, '/login/')
        customer = Customer.objects.get(user__mobile_number='9876501234')
        self.assertIsNone(customer.latitude)
        self.assertIsNone(customer.longitude)

    def test_out_of_range_longitude_is_dropped_not_rejected(self):
        resp = self.client.post('/signup/', {
            'name': 'Jane', 'mobile_number': '9876501234', 'email': 'jane@example.com',
            'password': 'pass1234', 'confirm_password': 'pass1234',
            'latitude': '17.0', 'longitude': '400',
        })
        self.assertRedirects(resp, '/login/')
        customer = Customer.objects.get(user__mobile_number='9876501234')
        self.assertIsNone(customer.latitude)
        self.assertIsNone(customer.longitude)


# ---------------------------------------------------------------------------
# Dual-role signup -- a shop-owner account adding a customer profile under
# the same mobile number (or vice versa, see apps.shops.tests's mirror of
# this), instead of being blocked as "already registered". Both profiles
# end up on the one User -- see apps.common.auth_flows.find_other_role_account.
# ---------------------------------------------------------------------------
class DualRoleCustomerSignupTests(TestCase):
    def test_shop_owner_can_add_a_customer_profile_with_the_same_number(self):
        shopkeeper = make_shopkeeper(mobile_number='9876501234', email='shop@example.com')
        resp = self.client.post('/signup/', {
            'name': 'Same Person', 'mobile_number': '9876501234',
            'password': 'shoppass1', 'confirm_password': 'shoppass1',
        })
        self.assertRedirects(resp, '/login/')
        customer = Customer.objects.get(user_id=shopkeeper.user_id)
        self.assertEqual(customer.name, 'Same Person')
        # One User row, not a second account -- the shopkeeper profile is
        # still there, now alongside the new customer one.
        self.assertTrue(shopkeeper.user.is_shop_owner)
        self.assertTrue(shopkeeper.user.is_customer)

    def test_adding_a_customer_profile_with_the_wrong_password_is_rejected(self):
        make_shopkeeper(mobile_number='9876501234', email='shop@example.com')
        resp = self.client.post('/signup/', {
            'name': 'Impersonator', 'mobile_number': '9876501234',
            'password': 'wrongpass1', 'confirm_password': 'wrongpass1',
        })
        self.assertRedirects(resp, '/signup/')
        self.assertFalse(Customer.objects.filter(user__mobile_number='9876501234').exists())

    def test_joining_keeps_the_existing_account_email_not_the_resubmitted_one(self):
        shopkeeper = make_shopkeeper(mobile_number='9876501234', email='original@example.com')
        self.client.post('/signup/', {
            'name': 'Same Person', 'mobile_number': '9876501234', 'email': 'different@example.com',
            'password': 'shoppass1', 'confirm_password': 'shoppass1',
        })
        shopkeeper.user.refresh_from_db()
        self.assertEqual(shopkeeper.user.email, 'original@example.com')

    def test_password_strength_rules_do_not_apply_when_joining(self):
        # The submitted "password" here is proving ownership of an
        # *existing* account, not setting a new one -- so it isn't held
        # to the new-account strength rule (letters+digits, 6+ chars).
        # make_shopkeeper's own default password happens to satisfy that
        # rule anyway, so use a weak one to prove that's not what's
        # actually gating this.
        shopkeeper = make_shopkeeper(mobile_number='9876501234', email='shop@example.com', password='weak')
        resp = self.client.post('/signup/', {
            'name': 'Same Person', 'mobile_number': '9876501234',
            'password': 'weak', 'confirm_password': 'weak',
        })
        self.assertRedirects(resp, '/login/')
        self.assertTrue(Customer.objects.filter(user_id=shopkeeper.user_id).exists())

    def test_signing_up_twice_as_customer_is_still_rejected_as_already_registered(self):
        # Already has *this* role -- not a join candidate, falls through
        # to the normal duplicate check.
        make_customer(mobile_number='9876501234', email='cust@example.com')
        resp = self.client.post('/signup/', {
            'name': 'Second Try', 'mobile_number': '9876501234',
            'password': 'pass1234', 'confirm_password': 'pass1234',
        })
        self.assertRedirects(resp, '/signup/')
        self.assertEqual(Customer.objects.filter(user__mobile_number='9876501234').count(), 1)


# ---------------------------------------------------------------------------
# Switching between a dual-role account's customer and shop-owner sides --
# both profiles share one login/session, so this is just following the
# already-authenticated shortcut on the *other* role's login view, not a
# second sign-in. See templates/accounts/profile.html and
# templates/shops/shopkeeper_profile.html for the "Switch to ..." links.
# ---------------------------------------------------------------------------
class SwitchAccountTests(TestCase):
    def setUp(self):
        self.shopkeeper = make_shopkeeper(is_approved=True)
        self.customer = make_customer(user=self.shopkeeper.user)

    def test_customer_profile_page_offers_the_switch_link(self):
        login_as_customer(self.client, self.customer)
        resp = self.client.get('/profile/')
        self.assertEqual(resp.context['matching_shopkeeper'], self.shopkeeper)
        self.assertContains(resp, 'Switch to Shop Owner account')

    def test_single_role_customer_profile_page_does_not_offer_the_switch_link(self):
        solo_customer = make_customer(mobile_number='9000000001', email='solo@example.com')
        login_as_customer(self.client, solo_customer)
        resp = self.client.get('/profile/')
        self.assertIsNone(resp.context['matching_shopkeeper'])
        self.assertNotContains(resp, 'Switch to Shop Owner account')

    def test_switching_to_shop_owner_skips_re_entering_credentials(self):
        login_as_customer(self.client, self.customer)
        resp = self.client.get('/shop/login/')
        self.assertRedirects(resp, '/shop/dashboard/')

    def test_switching_to_customer_skips_re_entering_credentials(self):
        login_as_shopkeeper(self.client, self.shopkeeper)
        resp = self.client.get('/login/')
        self.assertRedirects(resp, '/home/')

    def test_unapproved_shop_owner_switches_to_the_pending_screen(self):
        self.shopkeeper.is_approved = False
        self.shopkeeper.save(update_fields=['is_approved'])
        login_as_customer(self.client, self.customer)
        resp = self.client.get('/shop/login/')
        self.assertRedirects(resp, '/shop/pending/')

    def test_logout_signs_out_both_roles(self):
        login_as_customer(self.client, self.customer)
        self.client.get('/logout/')
        resp = self.client.get('/shop/login/')
        self.assertEqual(resp.status_code, 200)  # shows the login form again, not auto-redirected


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
        self.assertEqual(int(self.client.session['_auth_user_id']), self.customer.user_id)

    def test_invalid_password_does_not_log_in(self):
        self.client.post('/login/', {
            'mobile_number': self.customer.mobile_number, 'password': 'wrongpass',
        })
        self.assertNotIn('_auth_user_id', self.client.session)

    def test_unknown_mobile_number_does_not_log_in(self):
        self.client.post('/login/', {'mobile_number': '9000000000', 'password': 'whatever1'})
        self.assertNotIn('_auth_user_id', self.client.session)

    def test_shop_owner_only_account_cannot_log_in_as_customer(self):
        # Regression case for the unified-auth login gate: a correct
        # mobile number + password isn't enough on its own -- this door
        # only opens for accounts that actually hold a customer profile.
        shopkeeper = make_shopkeeper(mobile_number='9111111111', email='shop2@example.com')
        self.client.post('/login/', {
            'mobile_number': shopkeeper.mobile_number, 'password': 'shoppass1',
        })
        self.assertNotIn('_auth_user_id', self.client.session)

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

    def test_dual_role_account_gets_both_customer_and_shop_owner_access(self):
        # One login now covers every role on the account -- unlike the old
        # design (separate Customer/Shopkeeper rows, independent session
        # keys), a single sign-in grants both dashboards immediately when
        # the same account holds both profiles.
        shopkeeper = make_shopkeeper(user=self.customer.user, is_approved=True)
        self.client.post('/login/', {
            'mobile_number': self.customer.mobile_number, 'password': 'custpass1',
        })

        self.assertEqual(self.client.get('/home/').status_code, 200)
        self.assertEqual(self.client.get('/shop/dashboard/').status_code, 200)
        self.assertEqual(shopkeeper.user_id, self.customer.user_id)


# ---------------------------------------------------------------------------
# Password reset OTP
# ---------------------------------------------------------------------------
class OtpPasswordResetTests(TestCase):
    def setUp(self):
        self.customer = make_customer()

    def _forgot_password(self):
        return self.client.post('/forgot-password/', {'email': self.customer.email})

    def _real_otp(self):
        """The actual OTP for the most recently sent email -- only its
        hash is stored (apps.common.otp_utils), so this is the only way
        to get the real code, same as a real user reading their email."""
        return extract_otp_from_email(mail.outbox[-1])

    def test_forgot_password_issues_otp_by_email(self):
        resp = self._forgot_password()
        self.assertRedirects(resp, '/verify-otp/')
        self.customer.user.refresh_from_db()
        self.assertIsNotNone(self.customer.user.reset_otp_expires_at)
        self.assertEqual(len(mail.outbox), 1)
        real_otp = self._real_otp()
        self.assertIsNotNone(real_otp)
        # Only a hash is stored -- never the OTP that was actually emailed.
        self.assertNotEqual(self.customer.user.reset_otp_hash, real_otp)
        self.assertEqual(len(self.customer.user.reset_otp_hash), 64)  # hex-encoded SHA-256

    def test_unknown_email_does_not_issue_otp(self):
        self.client.post('/forgot-password/', {'email': 'nobody@example.com'})
        self.assertEqual(len(mail.outbox), 0)

    def test_logged_in_customer_can_only_reset_their_own_email(self):
        # Mirrors ShopkeeperOtpTests' equivalent -- both flows now share
        # apps.common.password_reset_flow.forgot_password_view.
        other = make_customer(mobile_number='9000000001', email='other@example.com')
        login_as_customer(self.client, self.customer)

        self.client.post('/forgot-password/', {'email': other.email})
        other.user.refresh_from_db()
        self.assertEqual(other.user.reset_otp_hash, '')  # never issued for the other account

    def test_correct_otp_allows_password_reset(self):
        self._forgot_password()
        otp = self._real_otp()

        resp = self.client.post('/verify-otp/', {'otp': otp})
        self.assertRedirects(resp, '/reset-password/')

        resp = self.client.post('/reset-password/', {
            'new_password': 'newpass1', 'confirm_password': 'newpass1',
        })
        self.assertRedirects(resp, '/login/')
        self.customer.user.refresh_from_db()
        self.assertTrue(self.customer.user.check_password('newpass1'))
        # OTP must be consumed so it can't be replayed.
        self.assertEqual(self.customer.user.reset_otp_hash, '')

    def test_wrong_otp_rejected(self):
        self._forgot_password()
        self.client.post('/verify-otp/', {'otp': '000000'})
        self.assertNotIn('reset_otp_verified', self.client.session)

    def test_expired_otp_rejected(self):
        self._forgot_password()
        real_otp = self._real_otp()
        self.customer.user.refresh_from_db()
        self.customer.user.reset_otp_expires_at = timezone.now() - timedelta(minutes=1)
        self.customer.user.save(update_fields=['reset_otp_expires_at'])

        self.client.post('/verify-otp/', {'otp': real_otp})
        self.assertNotIn('reset_otp_verified', self.client.session)

    def test_otp_locks_out_after_too_many_wrong_attempts(self):
        # Regression test: the OTP endpoint used to have no rate limiting,
        # allowing an unlimited number of guesses against a 6-digit code.
        self._forgot_password()
        real_otp = self._real_otp()

        for _ in range(5):
            self.client.post('/verify-otp/', {'otp': '000000'})

        self.customer.user.refresh_from_db()
        self.assertEqual(self.customer.user.reset_otp_hash, '')  # invalidated after too many attempts

        # Even the real OTP is now rejected, since it's been cleared.
        self.client.post('/verify-otp/', {'otp': real_otp}, follow=True)
        self.assertNotIn('reset_otp_verified', self.client.session)

    def test_otp_locks_out_on_the_fifth_attempt_not_the_sixth(self):
        # Regression test: the lockout check used to be `attempts >
        # max_attempts`, so with MAX_OTP_ATTEMPTS = 5 a 6th attempt was
        # needed to trigger it. It should lock on the 5th.
        self._forgot_password()

        for _ in range(4):
            self.client.post('/verify-otp/', {'otp': '000000'})
        self.customer.user.refresh_from_db()
        self.assertNotEqual(self.customer.user.reset_otp_hash, '')  # not locked out yet

        self.client.post('/verify-otp/', {'otp': '000000'})  # 5th attempt
        self.customer.user.refresh_from_db()
        self.assertEqual(self.customer.user.reset_otp_hash, '')  # locked out now

    def test_resend_otp_issues_a_new_code(self):
        self._forgot_password()
        first_otp = self._real_otp()

        # Back-date reset_otp_sent_at past the resend cooldown -- tested
        # on its own in test_resend_is_blocked_by_cooldown -- so this test
        # is purely about "resend issues a genuinely new code".
        self.customer.user.refresh_from_db()
        self.customer.user.reset_otp_sent_at = timezone.now() - timedelta(minutes=1)
        self.customer.user.save(update_fields=['reset_otp_sent_at'])

        self.client.post('/resend-otp/')
        self.assertEqual(len(mail.outbox), 2)
        second_otp = self._real_otp()
        self.assertIsNotNone(second_otp)
        # Astronomically unlikely to collide, but not guaranteed -- the
        # real assertion is just that a second, different email went out.
        self.assertNotEqual(first_otp, second_otp)

    def test_resend_is_blocked_by_cooldown(self):
        # New: resending immediately (within otp_utils.RESEND_COOLDOWN)
        # is refused rather than emailing another code right away.
        self._forgot_password()
        self.client.post('/resend-otp/')
        self.assertEqual(len(mail.outbox), 1)  # second send was blocked, not sent

    def test_resend_after_lockout_issues_a_fresh_working_otp(self):
        # A resend/reissue works even right after the previous code got
        # locked out, with its own fresh attempt budget -- the defense
        # against "dodge the lockout by requesting a fresh code between
        # guesses" is the account/IP issue-rate-limit (see
        # test_issuing_too_many_otps_is_rate_limited), not refusing to
        # reissue after a lockout.
        self._forgot_password()
        for _ in range(5):
            self.client.post('/verify-otp/', {'otp': '000000'})
        self.customer.user.refresh_from_db()
        self.assertEqual(self.customer.user.reset_otp_hash, '')  # locked out

        self.customer.user.reset_otp_sent_at = timezone.now() - timedelta(minutes=1)
        self.customer.user.save(update_fields=['reset_otp_sent_at'])
        self.client.post('/resend-otp/')

        new_otp = self._real_otp()
        resp = self.client.post('/verify-otp/', {'otp': new_otp})
        self.assertRedirects(resp, '/reset-password/')  # the fresh code actually works

    def test_issuing_too_many_otps_is_rate_limited(self):
        # New: the per-account issue rate limit (server-side, in the
        # database -- see apps.users.models.OtpAttempt) is what actually
        # stops indefinite reissue+guess cycling now, replacing the old
        # "share one session-based attempt counter across resends" design.

        for _ in range(otp_utils.MAX_ISSUES_PER_ACCOUNT):
            self.customer.user.refresh_from_db()
            self.customer.user.reset_otp_sent_at = timezone.now() - timedelta(minutes=1)
            self.customer.user.save(update_fields=['reset_otp_sent_at'])
            self._forgot_password()

        sent_before = len(mail.outbox)
        self.customer.user.refresh_from_db()
        self.customer.user.reset_otp_sent_at = timezone.now() - timedelta(minutes=1)
        self.customer.user.save(update_fields=['reset_otp_sent_at'])
        self._forgot_password()

        self.assertEqual(len(mail.outbox), sent_before)  # blocked, nothing new sent

    def test_a_new_session_does_not_reset_the_rate_limit(self):
        # The whole point of tracking this in the database (OtpAttempt)
        # instead of the session: clearing cookies/starting a fresh
        # session must not grant a new attempt budget.

        for _ in range(otp_utils.MAX_ISSUES_PER_ACCOUNT):
            self.customer.user.refresh_from_db()
            self.customer.user.reset_otp_sent_at = timezone.now() - timedelta(minutes=1)
            self.customer.user.save(update_fields=['reset_otp_sent_at'])
            self._forgot_password()

        self.client = self.client_class()  # brand new session, no cookies carried over
        sent_before = len(mail.outbox)
        self.customer.user.refresh_from_db()
        self.customer.user.reset_otp_sent_at = timezone.now() - timedelta(minutes=1)
        self.customer.user.save(update_fields=['reset_otp_sent_at'])
        self._forgot_password()

        self.assertEqual(len(mail.outbox), sent_before)  # still blocked


# ---------------------------------------------------------------------------
# Language selection redirect
# ---------------------------------------------------------------------------
class SelectLanguageRedirectTests(TestCase):
    def test_external_next_url_is_rejected(self):
        # Regression test: `next` was passed straight to redirect() with no
        # validation, making this an open redirect.
        resp = self.client.post('/select-language/', {
            'language': 'en', 'next': 'http://evil.com/phish',
        })
        self.assertRedirects(resp, '/landing/')

    def test_protocol_relative_next_url_is_rejected(self):
        resp = self.client.post('/select-language/', {
            'language': 'en', 'next': '//evil.com/phish',
        })
        self.assertRedirects(resp, '/landing/')

    def test_internal_next_url_is_honored(self):
        resp = self.client.post('/select-language/', {
            'language': 'en', 'next': '/signup/',
        })
        self.assertRedirects(resp, '/signup/')


# ---------------------------------------------------------------------------
# Edit profile
# ---------------------------------------------------------------------------
class CustomerEditProfileTests(TestCase):
    def setUp(self):
        self.customer = make_customer()
        login_as_customer(self.client, self.customer)

    def _post(self, **overrides):
        data = dict(
            name=self.customer.name, email=self.customer.email,
            mobile_number=self.customer.mobile_number,
        )
        data.update(overrides)
        return self.client.post('/profile/edit/', data)

    def test_editing_name_saves(self):
        resp = self._post(name='New Name')
        self.assertRedirects(resp, '/profile/')
        self.customer.refresh_from_db()
        self.assertEqual(self.customer.name, 'New Name')

    def test_cannot_change_email_to_one_used_by_another_customer(self):
        # Regression test for the shared _validate_customer_identity_fields
        # helper: the uniqueness check must exclude *this* customer's own
        # row but still catch a collision with someone else's.
        other = make_customer(mobile_number='9000000001', email='taken@example.com')
        resp = self._post(email=other.email)
        self.assertRedirects(resp, '/profile/edit/')
        self.customer.refresh_from_db()
        self.assertNotEqual(self.customer.email, other.email)

    def test_cannot_change_mobile_number_to_one_used_by_another_customer(self):
        other = make_customer(mobile_number='9000000001', email='other2@example.com')
        resp = self._post(mobile_number=other.mobile_number)
        self.assertRedirects(resp, '/profile/edit/')
        self.customer.refresh_from_db()
        self.assertNotEqual(self.customer.mobile_number, other.mobile_number)

    def test_clearing_email_saves_as_null(self):
        resp = self._post(email='')
        self.assertRedirects(resp, '/profile/')
        self.customer.user.refresh_from_db()
        self.assertIsNone(self.customer.user.email)

    def test_two_customers_can_both_clear_their_email(self):
        other = make_customer(mobile_number='9000000001', email='other3@example.com')
        self._post(email='')
        self.client.logout()
        login_as_customer(self.client, other)
        resp = self.client.post('/profile/edit/', dict(
            name=other.name, email='', mobile_number=other.mobile_number,
        ))
        self.assertRedirects(resp, '/profile/')
        other.user.refresh_from_db()
        self.assertIsNone(other.user.email)


# ---------------------------------------------------------------------------
# Cart
# ---------------------------------------------------------------------------
class CartTests(TestCase):
    def setUp(self):
        self.shopkeeper = make_shopkeeper()
        self.customer = make_customer()
        self.product = make_product(self.shopkeeper, stock=10)
        login_as_customer(self.client, self.customer)

    def test_add_to_cart_creates_item_with_quantity_one(self):
        resp = self.client.post(f'/cart/add/{self.product.pk}/', HTTP_X_REQUESTED_WITH='XMLHttpRequest')
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json()['status'], 'ok')
        item = CartItem.objects.get(customer=self.customer, shop_product=self.product)
        self.assertEqual(item.quantity, 1)

    def test_add_to_cart_rejects_get(self):
        # Regression test: this used to redirect GET to /login/ instead of
        # simply rejecting the wrong HTTP method, now handled by @require_POST.
        resp = self.client.get(f'/cart/add/{self.product.pk}/')
        self.assertEqual(resp.status_code, 405)

    def test_adding_again_increments_quantity(self):
        self.client.post(f'/cart/add/{self.product.pk}/')
        self.client.post(f'/cart/add/{self.product.pk}/')
        item = CartItem.objects.get(customer=self.customer, shop_product=self.product)
        self.assertEqual(item.quantity, 2)

    def test_out_of_stock_product_cannot_be_added(self):
        self.product.stock = 0
        self.product.save(update_fields=['stock'])
        resp = self.client.post(f'/cart/add/{self.product.pk}/', HTTP_X_REQUESTED_WITH='XMLHttpRequest')
        self.assertEqual(resp.status_code, 400)
        self.assertFalse(CartItem.objects.filter(customer=self.customer, shop_product=self.product).exists())

    def test_cannot_add_more_than_available_stock(self):
        # Regression test: adding to an already-in-cart item used to have
        # no stock ceiling at all.
        self.product.stock = 1
        self.product.save(update_fields=['stock'])
        self.client.post(f'/cart/add/{self.product.pk}/')  # quantity -> 1, matches stock

        resp = self.client.post(f'/cart/add/{self.product.pk}/', HTTP_X_REQUESTED_WITH='XMLHttpRequest')
        self.assertEqual(resp.status_code, 400)
        self.assertIn('Only 1', resp.json()['message'])
        item = CartItem.objects.get(customer=self.customer, shop_product=self.product)
        self.assertEqual(item.quantity, 1)

    def test_stepper_increase_respects_stock_limit(self):
        self.product.stock = 1
        self.product.save(update_fields=['stock'])
        item = CartItem.objects.create(customer=self.customer, shop_product=self.product, quantity=1)

        resp = self.client.post(
            f'/cart/{item.pk}/update/', {'action': 'increase'}, HTTP_X_REQUESTED_WITH='XMLHttpRequest'
        )
        self.assertEqual(resp.status_code, 400)
        item.refresh_from_db()
        self.assertEqual(item.quantity, 1)

    def test_stepper_decrease_to_zero_removes_item(self):
        item = CartItem.objects.create(customer=self.customer, shop_product=self.product, quantity=1)
        resp = self.client.post(
            f'/cart/{item.pk}/update/', {'action': 'decrease'}, HTTP_X_REQUESTED_WITH='XMLHttpRequest'
        )
        self.assertEqual(resp.json()['removed'], True)
        self.assertFalse(CartItem.objects.filter(pk=item.pk).exists())

    def test_remove_cart_item(self):
        item = CartItem.objects.create(customer=self.customer, shop_product=self.product, quantity=2)
        self.client.post(f'/cart/{item.pk}/remove/')
        self.assertFalse(CartItem.objects.filter(pk=item.pk).exists())

    def test_cart_total_applies_live_offer(self):
        Offer.objects.create(
            shopkeeper=self.shopkeeper, product=self.product.product, title="10% off",
            discount_percent=10, start_date=timezone.localdate() - timedelta(days=1),
            end_date=timezone.localdate() + timedelta(days=1),
        )
        CartItem.objects.create(customer=self.customer, shop_product=self.product, quantity=2)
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
        login_as_customer(self.client, self.customer)
        self.client.post(f'/cart/add/{self.product.pk}/')
        CartItem.objects.filter(customer=self.customer, shop_product=self.product).update(quantity=2)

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

    def test_resubmitting_checkout_after_success_does_not_double_order(self):
        # Regression test: a double-tap or slow-network retry used to be
        # able to re-run the whole POST body a second time -- since the
        # first checkout had already cleared the cart, the fix here is
        # that a second submission just finds nothing left to check out
        # instead of creating a second order and deducting stock again.
        data = {f'fulfillment_{self.shopkeeper.pk}': 'delivery'}
        first = self.client.post('/checkout/', data)
        self.assertRedirects(first, '/checkout/success/')

        second = self.client.post('/checkout/', data)
        self.assertRedirects(second, '/cart/')

        self.assertEqual(Order.objects.filter(customer=self.customer).count(), 1)
        self.product.refresh_from_db()
        self.assertEqual(self.product.stock, 3)  # 5 - 2, not deducted twice

    def test_order_success_page_shows_shop_order_number_not_pk(self):
        # Regression test: this page used to render {{ order.pk }} instead
        # of the friendly per-shop {{ order.shop_order_number }}, so a
        # customer saw a different (much larger, non-sequential) order
        # number than the shopkeeper does for the same order.
        self.client.post('/checkout/', {f'fulfillment_{self.shopkeeper.pk}': 'delivery'})
        order = Order.objects.get(customer=self.customer, shopkeeper=self.shopkeeper)
        order.shop_order_number = order.pk + 5000  # force them to differ
        order.save(update_fields=['shop_order_number'])

        resp = self.client.get('/checkout/success/')
        self.assertContains(resp, f"Order #{order.shop_order_number}")
        # Not a bare assertNotContains(f"Order #{order.pk}") -- pk + 5000
        # can coincidentally make pk's digits a *prefix* of
        # shop_order_number's (e.g. pk=50 -> 5050, which does contain
        # "50"), so that would sometimes fail for the wrong reason
        # depending on what pk happens to be. The trailing "<" only
        # matches if pk is rendered as a complete number immediately
        # followed by markup, which real shop_order_number rendering
        # never is.
        self.assertNotContains(resp, f"Order #{order.pk}<")


# ---------------------------------------------------------------------------
# PostgreSQL-specific: checkout's select_for_update() row lock on
# ShopProduct (see apps.accounts.views.cart.checkout_view) must actually
# prevent two concurrent checkouts from both "winning" the same last
# unit of stock. TestCase wraps each test in one transaction rolled back
# at the end -- real concurrent connections can never observe a lock
# that way, so this needs TransactionTestCase (real commits) and two
# genuine threads, each with its own DB connection, racing on purpose.
# SQLite's locking model wouldn't reliably catch this even if the code
# were broken -- this is exactly the "prove it on Postgres" case.
# ---------------------------------------------------------------------------
class CheckoutConcurrencyTests(TransactionTestCase):
    def test_two_customers_racing_for_the_last_unit_only_one_wins(self):
        shopkeeper = make_shopkeeper()
        shop_product = make_product(shopkeeper, stock=1, price=Decimal('10.00'))

        customer_a = make_customer(mobile_number='9000000020', email='race-a@example.com')
        customer_b = make_customer(mobile_number='9000000021', email='race-b@example.com')
        CartItem.objects.create(customer=customer_a, shop_product=shop_product, quantity=1)
        CartItem.objects.create(customer=customer_b, shop_product=shop_product, quantity=1)

        client_a, client_b = Client(), Client()
        login_as_customer(client_a, customer_a)
        login_as_customer(client_b, customer_b)

        # Lines both requests up to hit checkout_view's locked section at
        # as close to the same instant as possible -- the whole point is
        # to actually contend for the row lock, not just happen to run
        # one after the other.
        barrier = threading.Barrier(2)

        def checkout(client):
            barrier.wait(timeout=5)
            client.post('/checkout/', {f'fulfillment_{shopkeeper.pk}': 'pickup'})
            connection.close()  # each thread owns its own DB connection

        threads = [threading.Thread(target=checkout, args=(c,)) for c in (client_a, client_b)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=10)

        shop_product.refresh_from_db()
        self.assertEqual(shop_product.stock, 0)
        # Exactly one order for that one unit -- not zero (the lock
        # blocking both), not two (the lock not actually preventing the
        # race it's there for).
        self.assertEqual(Order.objects.filter(shopkeeper=shopkeeper).count(), 1)
        self.assertEqual(OrderItem.objects.filter(order__shopkeeper=shopkeeper).count(), 1)
        # The loser's checkout bailed out on the "sold out" path (see
        # checkout_view) rather than silently succeeding too -- its cart
        # item is still there for them to review, unlike the winner's.
        self.assertEqual(CartItem.objects.filter(shop_product=shop_product).count(), 1)


# ---------------------------------------------------------------------------
# Orders (cancellation, restocking)
# ---------------------------------------------------------------------------
class OrderTests(TestCase):
    def setUp(self):
        self.shopkeeper = make_shopkeeper()
        self.customer = make_customer()
        self.product = make_product(self.shopkeeper, stock=5, price=Decimal("100.00"))
        login_as_customer(self.client, self.customer)

        self.order = make_order(
            self.shopkeeper, self.customer, items=[(self.product, 2, Decimal('100.00'))],
            fulfillment_method='delivery', total_amount=Decimal('200.00'), status='placed',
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

    def test_cancel_success_message_shows_shop_order_number_not_pk(self):
        # Regression test: this message used to show order.pk instead of
        # the friendly per-shop order.shop_order_number, so a customer saw
        # a different (much larger, non-sequential) order number than the
        # shopkeeper does for the same order.
        self.order.shop_order_number = self.order.pk + 5000  # force them to differ
        self.order.save(update_fields=['shop_order_number'])

        resp = self.client.post(f'/my-orders/{self.order.pk}/cancel/', follow=True)
        message_texts = [str(m) for m in resp.context['messages']]
        self.assertTrue(any(f"Order #{self.order.shop_order_number}" in m for m in message_texts))
        # Trailing space, not a bare pk -- pk + 5000 can coincidentally
        # make pk's digits a *prefix* of shop_order_number's (e.g.
        # pk=50 -> 5050, which does contain "50"), so a bare substring
        # check would sometimes fail for the wrong reason depending on
        # what pk happens to be. The real message always has "Order #N "
        # (a space before "was cancelled"), which pk being a strict
        # prefix of a longer shop_order_number never produces.
        self.assertFalse(any(f"Order #{self.order.pk} " in m for m in message_texts))

    def test_cancelling_notifies_shopkeeper(self):
        self.client.post(f'/my-orders/{self.order.pk}/cancel/')
        self.assertTrue(
            Notification.objects.filter(
                recipient_type='shopkeeper', shopkeeper=self.shopkeeper, notif_type='order_cancelled_by_customer'
            ).exists()
        )

    def test_my_orders_list_only_shows_own_orders(self):
        other_customer = make_customer(mobile_number='9000000001', email='other@example.com')
        make_order(self.shopkeeper, other_customer, shop_order_number=2, total_amount=Decimal('50.00'))
        resp = self.client.get('/my-orders/')
        orders = list(resp.context['orders'])
        self.assertEqual(orders, [self.order])

    def test_cannot_view_another_customers_order_detail(self):
        other_customer = make_customer(mobile_number='9000000001', email='other@example.com')
        other_order = make_order(self.shopkeeper, other_customer, shop_order_number=2, total_amount=Decimal('50.00'))
        resp = self.client.get(f'/my-orders/{other_order.pk}/')
        self.assertEqual(resp.status_code, 404)


# ---------------------------------------------------------------------------
# Account deletion must never silently take historical orders down with it
# -- see Order.customer/Order.shopkeeper's own comment (on_delete=PROTECT,
# not CASCADE). Deactivating (User.is_active) is the safe way to retire an
# account that has order history instead.
# ---------------------------------------------------------------------------
class AccountDeletionProtectionTests(TestCase):
    def setUp(self):
        self.shopkeeper = make_shopkeeper()
        self.customer = make_customer()
        self.order = make_order(self.shopkeeper, self.customer, total_amount=Decimal('10.00'))

    def test_deleting_a_customer_with_orders_is_blocked(self):
        with self.assertRaises(ProtectedError):
            self.customer.delete()
        self.assertTrue(Customer.objects.filter(pk=self.customer.pk).exists())
        self.assertTrue(Order.objects.filter(pk=self.order.pk).exists())

    def test_deleting_a_shopkeeper_with_orders_is_blocked(self):
        with self.assertRaises(ProtectedError):
            self.shopkeeper.delete()
        self.assertTrue(Shopkeeper.objects.filter(pk=self.shopkeeper.pk).exists())
        self.assertTrue(Order.objects.filter(pk=self.order.pk).exists())

    def test_deleting_the_underlying_user_is_also_blocked(self):
        # Customer.user is OneToOneField(primary_key=True) -- deleting the
        # User would cascade to Customer, which would in turn need to
        # cascade to Order, and that last hop is what's actually
        # protected, so the whole delete is refused before anything (not
        # even the User row) is touched.
        with self.assertRaises(ProtectedError):
            self.customer.user.delete()
        self.assertTrue(User.objects.filter(pk=self.customer.user_id).exists())

    def test_customer_with_no_orders_can_still_be_deleted(self):
        solo = make_customer(mobile_number='9000000001', email='solo@example.com')
        solo.delete()
        self.assertFalse(Customer.objects.filter(pk=solo.pk).exists())

    def test_shopkeeper_with_no_orders_or_offline_sales_can_still_be_deleted(self):
        solo = make_shopkeeper(mobile_number='9000000002', email='soloshop@example.com')
        solo.delete()
        self.assertFalse(Shopkeeper.objects.filter(pk=solo.pk).exists())

    def test_deactivating_blocks_login_without_deleting_anything(self):
        # The non-destructive alternative -- Django's own auth backend
        # already refuses to authenticate an inactive user, no other code
        # needed (see apps.users.admin.UserAdmin's own docstring).
        self.customer.user.is_active = False
        self.customer.user.save(update_fields=['is_active'])

        self.client.post('/login/', {
            'mobile_number': self.customer.mobile_number, 'password': 'custpass1',
        })
        self.assertNotIn('_auth_user_id', self.client.session)

        self.assertTrue(Customer.objects.filter(pk=self.customer.pk).exists())
        self.assertTrue(Order.objects.filter(pk=self.order.pk).exists())


# ---------------------------------------------------------------------------
# Address management
# ---------------------------------------------------------------------------
class AddressTests(TestCase):
    def setUp(self):
        self.customer = make_customer()
        login_as_customer(self.client, self.customer)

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

    def test_add_address_rejects_get(self):
        # Regression test: this used to redirect GET to /login/ instead of
        # simply rejecting the wrong HTTP method, now handled by @require_POST.
        resp = self.client.get('/addresses/add/')
        self.assertEqual(resp.status_code, 405)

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

    def test_deleting_the_selected_address_falls_back_to_another_saved_one(self):
        # Regression test: deleting the selected address used to always
        # clear the customer down to "no address", even when other saved
        # addresses were still on file.
        remaining = Address.objects.create(
            customer=self.customer, full_address='Keep me', is_selected=False,
            latitude=Decimal("17.0"), longitude=Decimal("78.0"),
        )
        to_delete = Address.objects.create(
            customer=self.customer, full_address='Delete me', is_selected=True,
            latitude=Decimal("18.0"), longitude=Decimal("79.0"),
        )

        self.client.post(f'/addresses/{to_delete.pk}/delete/')

        self.assertFalse(Address.objects.filter(pk=to_delete.pk).exists())
        remaining.refresh_from_db()
        self.assertTrue(remaining.is_selected)
        self.customer.refresh_from_db()
        self.assertEqual(self.customer.address, 'Keep me')

    def test_cannot_edit_another_customers_address(self):
        other_customer = make_customer(mobile_number='9000000001', email='other@example.com')
        other_address = Address.objects.create(customer=other_customer, full_address='Not yours')
        resp = self.client.get(f'/addresses/{other_address.pk}/edit/')
        self.assertEqual(resp.status_code, 404)

    def test_lone_longitude_without_latitude_is_dropped_not_rejected(self):
        # A single coordinate is useless -- rather than fail the whole
        # request over it, both are silently dropped to NULL (matching the
        # database's own lat/lng-together CheckConstraint on Address).
        resp = self.client.post('/addresses/add/', {
            'full_address': '42 New Street', 'label': 'home',
            'latitude': '', 'longitude': '78.5',
        })
        self.assertRedirects(resp, '/addresses/')
        address = Address.objects.get(customer=self.customer)
        self.assertIsNone(address.latitude)
        self.assertIsNone(address.longitude)

    def test_out_of_range_latitude_is_dropped_not_rejected(self):
        resp = self.client.post('/addresses/add/', {
            'full_address': '42 New Street', 'label': 'home',
            'latitude': '-200', 'longitude': '78.5',
        })
        self.assertRedirects(resp, '/addresses/')
        address = Address.objects.get(customer=self.customer)
        self.assertIsNone(address.latitude)
        self.assertIsNone(address.longitude)


# ---------------------------------------------------------------------------
# home.html's own silent background "detect my location" call
# (detectAndSetLocation -> update_location_view), separate from the
# addresses page's explicit "Use current location" button
# (use_current_location_view) -- both now save a real Address, not just
# bare Customer fields, so either way it shows up in "My Addresses".
# ---------------------------------------------------------------------------
class UpdateLocationTests(TestCase):
    def setUp(self):
        self.customer = make_customer()
        login_as_customer(self.client, self.customer)

    def test_saves_a_real_address_when_reverse_geocoding_succeeded(self):
        resp = self.client.post('/update-location/', {
            'latitude': '17.5', 'longitude': '78.5', 'address': '42 Detected Street',
        })
        self.assertEqual(resp.json(), {'status': 'ok'})

        address = Address.objects.get(customer=self.customer)
        self.assertEqual(address.full_address, '42 Detected Street')
        self.assertTrue(address.is_selected)
        self.assertAlmostEqual(float(address.latitude), 17.5)
        self.assertAlmostEqual(float(address.longitude), 78.5)

        self.customer.refresh_from_db()
        self.assertEqual(self.customer.address, '42 Detected Street')

    def test_saves_coordinates_without_an_address_entry_when_reverse_geocoding_failed(self):
        # Best-effort reverse-geocoding (see detectAndSetLocation's own
        # comment) can legitimately come back empty -- the coordinates
        # still get saved, just not as an Address with nothing to show
        # for its address text.
        resp = self.client.post('/update-location/', {
            'latitude': '17.5', 'longitude': '78.5', 'address': '',
        })
        self.assertEqual(resp.json(), {'status': 'ok'})

        self.assertFalse(Address.objects.filter(customer=self.customer).exists())
        self.customer.refresh_from_db()
        self.assertAlmostEqual(float(self.customer.latitude), 17.5)
        self.assertAlmostEqual(float(self.customer.longitude), 78.5)

    def test_repeated_detection_selects_the_newest_address(self):
        # Matches use_current_location_view's own established behaviour --
        # each detection creates its own Address entry rather than
        # overwriting the previous one.
        self.client.post('/update-location/', {
            'latitude': '17.0', 'longitude': '78.0', 'address': 'First Detected Address',
        })
        self.client.post('/update-location/', {
            'latitude': '18.0', 'longitude': '79.0', 'address': 'Second Detected Address',
        })

        self.assertEqual(Address.objects.filter(customer=self.customer).count(), 2)
        selected = Address.objects.get(customer=self.customer, is_selected=True)
        self.assertEqual(selected.full_address, 'Second Detected Address')
        self.customer.refresh_from_db()
        self.assertEqual(self.customer.address, 'Second Detected Address')

    def test_anonymous_request_is_rejected(self):
        self.client.logout()
        resp = self.client.post('/update-location/', {
            'latitude': '17.5', 'longitude': '78.5', 'address': '42 Detected Street',
        })
        self.assertEqual(resp.status_code, 400)


# ---------------------------------------------------------------------------
# Notifications
# ---------------------------------------------------------------------------
class NotificationTests(TestCase):
    def setUp(self):
        self.customer = make_customer()
        login_as_customer(self.client, self.customer)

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
        shop_product = make_product(shopkeeper, stock=0)
        StockAlert.objects.create(customer=self.customer, shop_product=shop_product)

        from apps.products.views import notify_back_in_stock
        shop_product.stock = 5
        shop_product.save(update_fields=['stock'])
        notify_back_in_stock(shop_product)

        self.assertTrue(
            Notification.objects.filter(
                customer=self.customer, notif_type='back_in_stock', product=shop_product.product,
            ).exists()
        )
        self.assertFalse(StockAlert.objects.filter(customer=self.customer, shop_product=shop_product).exists())


# ---------------------------------------------------------------------------
# Model-level constraints (lat/lng, quantities, totals, order numbers,
# notification recipient) -- the database-level backstop behind whatever
# view-layer validation exists for each (see e.g.
# apps.common.validators.parse_lat_lng, and the tests above that exercise
# it through the signup/address views).
# ---------------------------------------------------------------------------
class ModelConstraintTests(TestCase):
    def setUp(self):
        self.shopkeeper = make_shopkeeper()
        self.customer = make_customer()

    def test_customer_latitude_out_of_range_rejected_at_the_database_level(self):
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                make_customer(
                    mobile_number='9000000001', email='other@example.com',
                    latitude=Decimal('200.0'), longitude=Decimal('78.0'),
                )

    def test_customer_lone_longitude_rejected_at_the_database_level(self):
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                make_customer(
                    mobile_number='9000000001', email='other@example.com',
                    latitude=None, longitude=Decimal('78.0'),
                )

    def test_address_longitude_out_of_range_rejected_at_the_database_level(self):
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                Address.objects.create(
                    customer=self.customer, full_address='Somewhere',
                    latitude=Decimal('17.0'), longitude=Decimal('200.0'),
                )

    def test_cart_item_zero_quantity_rejected_at_the_database_level(self):
        shop_product = make_product(self.shopkeeper)
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                CartItem.objects.create(customer=self.customer, shop_product=shop_product, quantity=0)

    def test_order_negative_total_amount_rejected_at_the_database_level(self):
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                make_order(self.shopkeeper, self.customer, total_amount=Decimal('-10.00'))

    def test_duplicate_shop_order_number_rejected_at_the_database_level(self):
        make_order(self.shopkeeper, self.customer, shop_order_number=1, total_amount=Decimal('10.00'))
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                other_customer = make_customer(mobile_number='9000000002', email='other2@example.com')
                make_order(self.shopkeeper, other_customer, shop_order_number=1, total_amount=Decimal('10.00'))

    def test_same_order_number_allowed_across_different_shops(self):
        # Uniqueness is per-shop, not global -- see Order.shop_order_number's own comment.
        other_shop = make_shopkeeper(mobile_number='9000000003', email='othershop@example.com')
        make_order(self.shopkeeper, self.customer, shop_order_number=1, total_amount=Decimal('10.00'))
        make_order(other_shop, self.customer, shop_order_number=1, total_amount=Decimal('10.00'))
        self.assertEqual(Order.objects.filter(shop_order_number=1).count(), 2)

    def test_order_item_negative_unit_price_rejected_at_the_database_level(self):
        order = make_order(self.shopkeeper, self.customer, total_amount=Decimal('0.00'))
        shop_product = make_product(self.shopkeeper)
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                OrderItem.objects.create(
                    order=order, product=shop_product.product, product_name=shop_product.name,
                    unit_price=Decimal('-1.00'), quantity=1,
                )

    def test_order_item_zero_quantity_rejected_at_the_database_level(self):
        order = make_order(self.shopkeeper, self.customer, total_amount=Decimal('0.00'))
        shop_product = make_product(self.shopkeeper)
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                OrderItem.objects.create(
                    order=order, product=shop_product.product, product_name=shop_product.name,
                    unit_price=Decimal('10.00'), quantity=0,
                )

    def test_notification_with_no_recipient_rejected_at_the_database_level(self):
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                Notification.objects.create(
                    recipient_type='customer', notif_type='welcome', title='Hi', message='Welcome!',
                )

    def test_notification_with_mismatched_recipient_type_rejected_at_the_database_level(self):
        # recipient_type says 'customer' but only shopkeeper is set.
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                Notification.objects.create(
                    recipient_type='customer', shopkeeper=self.shopkeeper,
                    notif_type='welcome', title='Hi', message='Welcome!',
                )


# ---------------------------------------------------------------------------
# Search: anonymous access, and product-availability filtering. Every
# search/suggestion endpoint currently requires a logged-in customer --
# none of them are open to anonymous visitors (see
# apps.accounts.views.browse) -- these pin down that deliberate, current
# behaviour rather than a "search analytics" feature that doesn't exist.
# ---------------------------------------------------------------------------
class AnonymousSearchAccessTests(TestCase):
    def test_home_search_suggestions_rejects_anonymous_requests(self):
        resp = self.client.get('/home/search-suggestions/', {'q': 'rice'})
        self.assertEqual(resp.status_code, 401)

    def test_nearby_shops_api_rejects_anonymous_requests(self):
        resp = self.client.get('/api/shops/nearby/', {'lat': '17.0', 'lng': '78.0'})
        self.assertEqual(resp.status_code, 401)


class NearbyShopsAvailabilityTests(TestCase):
    """nearby_shops_api_view only ever returns shops/products that are
    genuinely orderable right now: an approved shop, an active +
    available + in-stock listing, a real shop location, and within the
    search radius. Each test isolates exactly one of those conditions."""

    def setUp(self):
        self.customer = make_customer(latitude=Decimal('17.000000'), longitude=Decimal('78.000000'))
        login_as_customer(self.client, self.customer)

    def _search(self, **params):
        params.setdefault('lat', '17.0')
        params.setdefault('lng', '78.0')
        params.setdefault('radius', '10')
        resp = self.client.get('/api/shops/nearby/', params)
        return json.loads(resp.content)

    def test_available_product_from_a_nearby_approved_shop_is_found(self):
        shop = make_shopkeeper(is_approved=True, latitude=Decimal('17.001000'), longitude=Decimal('78.001000'))
        make_product(shop, stock=5, is_active=True, is_available=True)
        data = self._search()
        self.assertEqual(len(data['shops']), 1)

    def test_unapproved_shop_is_excluded(self):
        shop = make_shopkeeper(is_approved=False, latitude=Decimal('17.001000'), longitude=Decimal('78.001000'))
        make_product(shop, stock=5)
        self.assertEqual(self._search()['shops'], [])

    def test_out_of_stock_product_is_excluded(self):
        shop = make_shopkeeper(is_approved=True, latitude=Decimal('17.001000'), longitude=Decimal('78.001000'))
        make_product(shop, stock=0)
        self.assertEqual(self._search()['shops'], [])

    def test_inactive_listing_is_excluded(self):
        shop = make_shopkeeper(is_approved=True, latitude=Decimal('17.001000'), longitude=Decimal('78.001000'))
        make_product(shop, stock=5, is_active=False)
        self.assertEqual(self._search()['shops'], [])

    def test_unavailable_listing_is_excluded(self):
        shop = make_shopkeeper(is_approved=True, latitude=Decimal('17.001000'), longitude=Decimal('78.001000'))
        make_product(shop, stock=5, is_available=False)
        self.assertEqual(self._search()['shops'], [])

    def test_shop_with_no_location_is_excluded(self):
        shop = make_shopkeeper(is_approved=True, latitude=None, longitude=None)
        make_product(shop, stock=5)
        self.assertEqual(self._search()['shops'], [])

    def test_shop_outside_the_radius_is_excluded(self):
        # ~1200 km away -- comfortably outside any allowed radius (max 25km).
        far_shop = make_shopkeeper(is_approved=True, latitude=Decimal('28.700000'), longitude=Decimal('77.100000'))
        make_product(far_shop, stock=5)
        self.assertEqual(self._search(radius='25')['shops'], [])

    def test_shop_inside_the_radius_is_included(self):
        shop = make_shopkeeper(is_approved=True, latitude=Decimal('17.010000'), longitude=Decimal('78.010000'))
        make_product(shop, stock=5)
        data = self._search(radius='5')
        self.assertEqual(len(data['shops']), 1)
