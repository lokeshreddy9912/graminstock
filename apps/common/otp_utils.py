"""Shared OTP helpers for the customer and shopkeeper password-reset flows.

Both roles now go through the same apps.users.User (see apps.users.models),
so there's only one implementation of "generate a code, store only its
hash, verify a guess against that hash, rate-limit the whole thing" --
previously apps.accounts.Customer and apps.shops.Shopkeeper each carried
their own copy of the plaintext-OTP fields this replaces.

Security properties, each mapped to what actually enforces it:
- OTPs are generated with `secrets`, not `random` -- cryptographically
  unpredictable, unlike the Mersenne Twister random() uses.
- Only a keyed hash of the OTP is ever stored (User.reset_otp_hash) --
  see _hash_otp. A submitted guess is hashed and compared against that,
  never against a stored plaintext code.
- A per-code wrong-guess ceiling (MAX_OTP_ATTEMPTS, User.reset_otp_attempts)
  invalidates the *current* OTP once exceeded.
- A resend cooldown (RESEND_COOLDOWN, User.reset_otp_sent_at) stops a
  fresh code from being requested faster than that.
- A broader per-account *and* per-IP rate limit (OtpAttempt, in the
  database) throttles sustained abuse across many OTP cycles -- checked
  independently of, and in addition to, the per-code ceiling above, and
  enforced from the database rather than the session so a new session
  (clearing cookies, incognito, etc.) can't reset it.
"""
import hashlib
import hmac
import secrets
from datetime import timedelta

from django.conf import settings
from django.core.mail import send_mail
from django.utils import timezone

from apps.users.models import OtpAttempt

OTP_VALIDITY = timedelta(minutes=10)
RESEND_COOLDOWN = timedelta(seconds=30)

# Wrong guesses allowed against one issued OTP before it's invalidated.
MAX_OTP_ATTEMPTS = 5

# Sustained-abuse throttle -- independent of any single OTP's own
# lifecycle, so it still catches e.g. requesting+guessing many separate
# codes over time even if no single code's own attempt ceiling is hit.
ISSUE_WINDOW = timedelta(hours=1)
MAX_ISSUES_PER_ACCOUNT = 5
MAX_ISSUES_PER_IP = 15

VERIFY_WINDOW = timedelta(minutes=15)
MAX_VERIFIES_PER_ACCOUNT = 15
MAX_VERIFIES_PER_IP = 40


def _hash_otp(otp):
    """Keyed hash (HMAC-SHA256, keyed with SECRET_KEY) of an OTP -- the
    raw code is never stored or compared directly. Deliberately a *fast*
    hash, unlike a password hash: a 6-digit OTP is short-lived
    (OTP_VALIDITY) and already rate-limited below, so slowing down each
    comparison buys little; the point of hashing here is that a database
    leak alone doesn't hand over a usable code, not to slow down guessing
    (that's check_rate_limited's job)."""
    return hmac.new(settings.SECRET_KEY.encode(), otp.encode(), hashlib.sha256).hexdigest()


def client_ip(request):
    """The connecting client's IP. Reads REMOTE_ADDR directly rather than
    an X-Forwarded-For-style header -- by default this deployment has no
    reverse proxy in front of it (see config/settings/production.py's
    DJANGO_BEHIND_PROXY handling), and trusting such a header without one
    would let a client simply claim a different IP to dodge the per-IP
    limit below."""
    return request.META.get('REMOTE_ADDR') or '0.0.0.0'


def _rate_limited(user, ip_address, action, window, max_per_account, max_per_ip):
    """True if `user` or `ip_address` has already made >= the allowed
    number of `action` requests (OtpAttempt.ISSUE or .VERIFY) in the last
    `window`, per the database -- not the session, so a new session can't
    reset it. Checked per-account and per-IP independently: an attacker
    can't dodge one limit just by rotating the other."""
    since = timezone.now() - window
    if OtpAttempt.objects.filter(user=user, action=action, created_at__gte=since).count() >= max_per_account:
        return True
    return OtpAttempt.objects.filter(
        ip_address=ip_address, action=action, created_at__gte=since
    ).count() >= max_per_ip


def issue_blocked(user, ip_address):
    """Returns an error message if a fresh OTP shouldn't be issued right
    now (resend cooldown, or the sustained-abuse rate limit), else None.
    Doesn't itself record anything -- call this before issue_otp, which
    records the actual issue once it goes ahead."""
    if user.reset_otp_sent_at:
        remaining = RESEND_COOLDOWN - (timezone.now() - user.reset_otp_sent_at)
        if remaining > timedelta(0):
            return f"Please wait {max(1, int(remaining.total_seconds()))} seconds before requesting another OTP."

    if _rate_limited(user, ip_address, OtpAttempt.ISSUE, ISSUE_WINDOW, MAX_ISSUES_PER_ACCOUNT, MAX_ISSUES_PER_IP):
        return "Too many OTP requests. Please try again later."

    return None


def issue_otp(user, ip_address, subject, message):
    """Generates a fresh OTP with `secrets` (not `random`), stores only
    its hash, resets the per-code attempt counter, emails the real code,
    and records this issue for rate-limiting. Caller must check
    issue_blocked() first -- this doesn't check it itself.

    `user.email` is safe to mail to unconditionally here: email is
    optional (apps.users.models.User.email), but every caller of this
    function only ever reaches it after already finding `user` via an
    email lookup (model.objects.filter(email__iexact=...)) -- a user with
    no email (NULL) could never match that and get this far."""
    otp = f"{secrets.randbelow(1_000_000):06d}"
    user.reset_otp_hash = _hash_otp(otp)
    user.reset_otp_expires_at = timezone.now() + OTP_VALIDITY
    user.reset_otp_attempts = 0
    user.reset_otp_sent_at = timezone.now()
    user.save(update_fields=[
        'reset_otp_hash', 'reset_otp_expires_at', 'reset_otp_attempts', 'reset_otp_sent_at',
    ])
    OtpAttempt.objects.create(user=user, ip_address=ip_address, action=OtpAttempt.ISSUE)

    send_mail(
        subject=subject,
        message=message.format(otp=otp),
        from_email=settings.DEFAULT_FROM_EMAIL,
        recipient_list=[user.email],
        fail_silently=False,
    )


def verify_blocked(user, ip_address):
    """True if the sustained-abuse verify rate limit has already been
    hit. Checked (and, if true, the OTP invalidated) before this specific
    guess is recorded -- see verify_and_consume_otp."""
    return _rate_limited(user, ip_address, OtpAttempt.VERIFY, VERIFY_WINDOW, MAX_VERIFIES_PER_ACCOUNT, MAX_VERIFIES_PER_IP)


def verify_and_consume_otp(user, ip_address, entered_otp):
    """Checks `entered_otp` against `user`'s stored hash (constant-time
    comparison of the *hashes*, not the raw codes -- the raw code is
    never stored to compare against). Records this attempt for
    rate-limiting either way, and invalidates the OTP on success,
    expiry, or hitting MAX_OTP_ATTEMPTS. Returns 'ok', 'invalid',
    'expired', or 'locked'."""
    OtpAttempt.objects.create(user=user, ip_address=ip_address, action=OtpAttempt.VERIFY)

    if not user.reset_otp_hash or not hmac.compare_digest(user.reset_otp_hash, _hash_otp(entered_otp)):
        user.reset_otp_attempts += 1
        if user.reset_otp_attempts >= MAX_OTP_ATTEMPTS:
            clear_otp(user)
            return 'locked'
        user.save(update_fields=['reset_otp_attempts'])
        return 'invalid'

    if not user.reset_otp_expires_at or timezone.now() > user.reset_otp_expires_at:
        clear_otp(user)
        return 'expired'

    clear_otp(user)
    return 'ok'


def clear_otp(user):
    """Wipes the OTP hash/expiry/attempt-count -- used on success,
    expiry, or lockout, so a consumed/expired/locked-out code can never
    be replayed and a fresh one always starts its own attempt count at 0."""
    user.reset_otp_hash = ''
    user.reset_otp_expires_at = None
    user.reset_otp_attempts = 0
    user.save(update_fields=['reset_otp_hash', 'reset_otp_expires_at', 'reset_otp_attempts'])
