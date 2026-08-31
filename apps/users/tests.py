"""Unit tests for the OTP hashing/rate-limiting utilities themselves
(apps.common.otp_utils). apps.accounts.tests.OtpPasswordResetTests and
apps.shops.tests.ShopkeeperOtpTests already exercise these end-to-end
through the real forgot-password/verify/resend views; these test the
utilities more directly -- in particular the per-*IP* rate limit, which
needs many distinct accounts hitting the same IP to demonstrate
independently of any one account's own limit, impractical to drive
through a full account signup + HTTP round trip per data point.
"""
from datetime import timedelta

from django.core import mail
from django.db import IntegrityError, transaction
from django.test import TestCase
from django.utils import timezone

from apps.common import otp_utils
from apps.common.test_helpers import make_customer, extract_otp_from_email
from apps.users.models import OtpAttempt, User, clean_email


def _make_user(i):
    return make_customer(mobile_number=f'9{i:09d}', email=f'otptest{i}@example.com').user


class UserEmailTests(TestCase):
    """Email is optional (the original MVP requirement) -- see
    apps.users.models.User.email and clean_email()."""

    def test_clean_email_normalizes_blank_to_none(self):
        self.assertIsNone(clean_email(''))
        self.assertIsNone(clean_email('   '))
        self.assertIsNone(clean_email(None))

    def test_clean_email_leaves_a_real_address_alone(self):
        self.assertEqual(clean_email('  Person@Example.com  '), 'Person@Example.com')

    def test_create_user_without_email_stores_null(self):
        user = User.objects.create_user(mobile_number='9111111101', password='pass1234')
        self.assertIsNone(user.email)

    def test_create_user_normalizes_blank_email_to_null(self):
        user = User.objects.create_user(mobile_number='9111111102', password='pass1234', email='   ')
        self.assertIsNone(user.email)

    def test_two_users_can_both_have_no_email(self):
        # NULL is never a "duplicate" of another NULL, unlike two blank
        # strings would be -- exactly why clean_email() normalizes to
        # None rather than leaving '' stored.
        User.objects.create_user(mobile_number='9111111103', password='pass1234')
        User.objects.create_user(mobile_number='9111111104', password='pass1234')
        self.assertEqual(User.objects.filter(email__isnull=True).count(), 2)

    def test_duplicate_email_rejected_at_the_database_level(self):
        # Belt-and-braces alongside the application-level check in
        # apps.common.validators.check_mobile_and_email_uniqueness --
        # this is the actual DB constraint (unique_user_email_ci).
        User.objects.create_user(mobile_number='9111111105', password='pass1234', email='dup@example.com')
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                User.objects.create_user(mobile_number='9111111106', password='pass1234', email='dup@example.com')

    def test_duplicate_email_rejected_case_insensitively_at_the_database_level(self):
        User.objects.create_user(mobile_number='9111111107', password='pass1234', email='Dup@Example.com')
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                User.objects.create_user(mobile_number='9111111108', password='pass1234', email='dup@example.com')


class OtpHashingTests(TestCase):
    def test_otp_is_never_stored_in_plaintext(self):
        user = make_customer().user
        otp_utils.issue_otp(user, '10.0.0.1', subject='s', message='code: {otp}')
        # A stored hash can't itself look like a 6-digit OTP -- confirms
        # this is genuinely hashed, not just the same value under a
        # renamed field.
        self.assertEqual(len(user.reset_otp_hash), 64)  # hex-encoded SHA-256
        self.assertNotRegex(user.reset_otp_hash, r'^\d{6}$')

    def test_same_otp_hashes_consistently(self):
        self.assertEqual(otp_utils._hash_otp('123456'), otp_utils._hash_otp('123456'))

    def test_different_otps_hash_differently(self):
        self.assertNotEqual(otp_utils._hash_otp('123456'), otp_utils._hash_otp('654321'))

    def test_repeated_issues_produce_six_digit_codes_that_vary(self):
        user = make_customer().user
        codes = set()
        for _ in range(10):
            otp_utils.issue_otp(user, '10.0.0.1', subject='s', message='code: {otp}')
            otp = extract_otp_from_email(mail.outbox[-1])
            self.assertRegex(otp, r'^\d{6}$')
            codes.add(otp)
        # secrets.randbelow draws from the full 6-digit space -- 10 draws
        # colliding down to 1 distinct value is astronomically unlikely
        # and would suggest something is wrong with the generator, not
        # just bad luck.
        self.assertGreater(len(codes), 1)


class OtpRateLimitTests(TestCase):
    def test_per_account_issue_limit(self):
        user = make_customer().user
        for _ in range(otp_utils.MAX_ISSUES_PER_ACCOUNT):
            OtpAttempt.objects.create(user=user, ip_address='10.0.0.1', action=OtpAttempt.ISSUE)
        self.assertIsNotNone(otp_utils.issue_blocked(user, '10.0.0.1'))

    def test_per_account_limit_applies_regardless_of_ip(self):
        # Same account, a different IP for each attempt -- rotating IP
        # doesn't help an attacker focused on one account.
        user = make_customer().user
        for i in range(otp_utils.MAX_ISSUES_PER_ACCOUNT):
            OtpAttempt.objects.create(user=user, ip_address=f'10.0.0.{i}', action=OtpAttempt.ISSUE)
        self.assertIsNotNone(otp_utils.issue_blocked(user, '10.0.0.99'))

    def test_per_ip_issue_limit_applies_across_different_accounts(self):
        # One IP hitting many different accounts' forgot-password forms
        # gets capped, even though no single account comes anywhere near
        # its own per-account limit.
        ip = '10.0.0.1'
        for i in range(otp_utils.MAX_ISSUES_PER_IP):
            OtpAttempt.objects.create(user=_make_user(i), ip_address=ip, action=OtpAttempt.ISSUE)

        self.assertIsNotNone(otp_utils.issue_blocked(_make_user(999), ip))

    def test_per_ip_limit_does_not_affect_other_ips(self):
        ip = '10.0.0.1'
        for i in range(otp_utils.MAX_ISSUES_PER_IP):
            OtpAttempt.objects.create(user=_make_user(i), ip_address=ip, action=OtpAttempt.ISSUE)

        self.assertIsNone(otp_utils.issue_blocked(_make_user(999), '10.0.0.2'))

    def test_verify_rate_limited_per_account(self):
        user = make_customer().user
        for _ in range(otp_utils.MAX_VERIFIES_PER_ACCOUNT):
            OtpAttempt.objects.create(user=user, ip_address='10.0.0.1', action=OtpAttempt.VERIFY)
        self.assertTrue(otp_utils.verify_blocked(user, '10.0.0.1'))

    def test_verify_rate_limited_per_ip_across_accounts(self):
        ip = '10.0.0.1'
        for i in range(otp_utils.MAX_VERIFIES_PER_IP):
            OtpAttempt.objects.create(user=_make_user(i), ip_address=ip, action=OtpAttempt.VERIFY)
        self.assertTrue(otp_utils.verify_blocked(_make_user(999), ip))

    def test_attempts_outside_the_window_do_not_count(self):
        user = make_customer().user
        for _ in range(otp_utils.MAX_ISSUES_PER_ACCOUNT + 5):
            OtpAttempt.objects.create(user=user, ip_address='10.0.0.1', action=OtpAttempt.ISSUE)
        # auto_now_add only applies at Model.save() time -- a queryset
        # .update() bypasses it, so this can backdate them to simulate
        # the rate-limit window having already passed.
        stale = timezone.now() - otp_utils.ISSUE_WINDOW - timedelta(minutes=1)
        OtpAttempt.objects.filter(user=user).update(created_at=stale)

        self.assertIsNone(otp_utils.issue_blocked(user, '10.0.0.1'))

    def test_resend_cooldown_blocks_immediate_reissue(self):
        user = make_customer().user
        user.reset_otp_sent_at = timezone.now()
        user.save(update_fields=['reset_otp_sent_at'])
        self.assertIsNotNone(otp_utils.issue_blocked(user, '10.0.0.1'))

    def test_resend_cooldown_expires(self):
        user = make_customer().user
        user.reset_otp_sent_at = timezone.now() - otp_utils.RESEND_COOLDOWN - timedelta(seconds=1)
        user.save(update_fields=['reset_otp_sent_at'])
        self.assertIsNone(otp_utils.issue_blocked(user, '10.0.0.1'))
