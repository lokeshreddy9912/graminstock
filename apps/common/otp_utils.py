"""Shared OTP helpers for the customer and shopkeeper password-reset flows.

Both apps.accounts and apps.shops have their own model (Customer, Shopkeeper)
but otherwise implement identical OTP issue/verify/rate-limit logic against
matching reset_otp / reset_otp_expires_at fields.
"""
import random
import hmac
from datetime import timedelta

from django.conf import settings
from django.core.mail import send_mail
from django.utils import timezone

# Shared by both password-reset flows (apps.accounts and apps.shops) so
# there's one place to change the lockout threshold instead of two.
MAX_OTP_ATTEMPTS = 5


def issue_otp(instance, subject, message):
    """Generate a fresh 6-digit OTP, store it on `instance` with a 10-minute
    expiry, and email it. `message` should contain a single '{otp}' placeholder."""
    otp = f"{random.randint(0, 999999):06d}"
    instance.reset_otp = otp
    instance.reset_otp_expires_at = timezone.now() + timedelta(minutes=10)
    instance.save(update_fields=['reset_otp', 'reset_otp_expires_at'])

    send_mail(
        subject=subject,
        message=message.format(otp=otp),
        from_email=settings.DEFAULT_FROM_EMAIL,
        recipient_list=[instance.email],
        fail_silently=False,
    )


def bump_otp_attempts(request, session_key, max_attempts=MAX_OTP_ATTEMPTS):
    """Increments the attempt counter for this session and returns True once
    it reaches max_attempts -- without this an attacker could brute-force
    all 1,000,000 six-digit OTPs within the 10-minute expiry window. With
    max_attempts=5, the 5th call is the one that locks (not a 6th call
    after 5 have already gone through unchecked)."""
    attempts = request.session.get(session_key, 0) + 1
    request.session[session_key] = attempts
    return attempts >= max_attempts


def verify_and_consume_otp(instance, entered_otp):
    """Checks `entered_otp` against `instance`'s stored OTP. On success, clears
    it so it can't be reused. Returns 'ok', 'invalid', or 'expired'."""
    if not instance.reset_otp or not hmac.compare_digest(instance.reset_otp, entered_otp):
        return 'invalid'

    if not instance.reset_otp_expires_at or timezone.now() > instance.reset_otp_expires_at:
        return 'expired'

    instance.reset_otp = ''
    instance.reset_otp_expires_at = None
    instance.save(update_fields=['reset_otp', 'reset_otp_expires_at'])
    return 'ok'


def clear_otp(instance):
    """Wipes `instance`'s OTP without checking it -- used on lockout."""
    instance.reset_otp = ''
    instance.reset_otp_expires_at = None
    instance.save(update_fields=['reset_otp', 'reset_otp_expires_at'])
