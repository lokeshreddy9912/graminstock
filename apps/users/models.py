"""GraminStock's single account model, replacing what used to be two fully
separate, manually-password-hashed models (apps.accounts.Customer and
apps.shops.Shopkeeper each had their own mobile_number/email/password/
reset_otp fields and their own custom session key). Login identity, the
password, and OTP-based password reset all live here now, on one Django
auth User keyed by mobile number.

Customer and Shopkeeper (still those names -- see their own modules) are
now role-specific *profile* models: each holds a required
OneToOneField(User, primary_key=True) and only the fields that are
actually about that role (a customer's saved address; a shop's address,
hours, catalogue). A person can hold either profile, or both, on the one
User/one password -- there's no more "separate accounts that happen to
share a phone number".

Role is expressed by which profile row(s) exist -- a User with a Customer
row is a customer, one with a Shopkeeper row is a shop owner, a User can
have both -- rather than a redundant field here, so the two can't drift
out of sync. There's no separate role/group scheme layered on top of
that: is_staff/is_superuser (Django's own PermissionsMixin fields) are
what gate the admin site, and that's unrelated to the customer/shop-owner
distinction above.
"""
from django.contrib.auth.hashers import make_password
from django.contrib.auth.models import AbstractBaseUser, PermissionsMixin, BaseUserManager
from django.db import models
from django.db.models.functions import Lower
from django.utils import timezone


def clean_email(email):
    """Blank/whitespace-only input becomes None, never '' -- the original
    MVP made email optional, and an empty string vs. NULL matters for the
    uniqueness constraint below: Postgres never treats two NULLs as
    duplicates, so any number of accounts can have no email, but two
    accounts *could* both have email='' and collide as "duplicates" if it
    were stored that way instead."""
    email = (email or '').strip()
    return email or None


class UserManager(BaseUserManager):
    use_in_migrations = True

    def _create_user(self, mobile_number, password, **extra_fields):
        if not mobile_number:
            raise ValueError('Users must have a mobile number')
        extra_fields['email'] = clean_email(extra_fields.get('email'))
        user = self.model(mobile_number=mobile_number, **extra_fields)
        user.password = make_password(password)
        user.save(using=self._db)
        return user

    def create_user(self, mobile_number, password=None, **extra_fields):
        extra_fields.setdefault('is_staff', False)
        extra_fields.setdefault('is_superuser', False)
        return self._create_user(mobile_number, password, **extra_fields)

    def create_superuser(self, mobile_number, password=None, **extra_fields):
        extra_fields.setdefault('is_staff', True)
        extra_fields.setdefault('is_superuser', True)
        if extra_fields.get('is_staff') is not True:
            raise ValueError('Superuser must have is_staff=True.')
        if extra_fields.get('is_superuser') is not True:
            raise ValueError('Superuser must have is_superuser=True.')
        return self._create_user(mobile_number, password, **extra_fields)


class User(AbstractBaseUser, PermissionsMixin):
    mobile_number = models.CharField(max_length=15, unique=True)
    # Optional, per the original MVP requirements -- null=True (not just
    # blank=True) so "no email" is stored as NULL, not '', which is what
    # lets the constraint below allow any number of emailless accounts
    # while still rejecting two accounts sharing one real address. Always
    # goes through clean_email() before being saved (see UserManager and
    # the view-layer edit-profile save paths) so it's never stored as ''.
    email = models.EmailField(null=True, blank=True)

    is_active = models.BooleanField(default=True)
    is_staff = models.BooleanField(default=False)
    date_joined = models.DateTimeField(default=timezone.now)

    # OTP-based password reset -- shared by the customer and shop-owner
    # "forgot password" flows (apps.common.password_reset_flow), which used
    # to each keep their own copy of these fields.
    #
    # reset_otp_hash stores a keyed hash of the OTP (see
    # apps.common.otp_utils._hash_otp), never the OTP itself -- a stolen
    # database dump shouldn't hand over usable reset codes.
    reset_otp_hash = models.CharField(max_length=64, blank=True, default='')
    reset_otp_expires_at = models.DateTimeField(null=True, blank=True)
    # Wrong guesses against the *current* reset_otp_hash specifically --
    # resets to 0 whenever a fresh OTP is issued. Once this reaches
    # MAX_OTP_ATTEMPTS the OTP is invalidated (see otp_utils.clear_otp),
    # even if the correct code is guessed afterwards. This lives on the
    # account (not the session) so a new session can't reset it.
    reset_otp_attempts = models.PositiveSmallIntegerField(default=0)
    # When the current OTP was sent -- enforces a minimum interval between
    # issue/resend requests (otp_utils.RESEND_COOLDOWN), independent of
    # the broader per-account/per-IP rate limit (see OtpAttempt).
    reset_otp_sent_at = models.DateTimeField(null=True, blank=True)

    objects = UserManager()

    USERNAME_FIELD = 'mobile_number'
    REQUIRED_FIELDS = []

    class Meta:
        constraints = [
            # Case-insensitive, and -- because email is nullable -- only
            # among rows that actually have one: Postgres already excludes
            # NULL from a plain unique index by default (two NULLs are
            # never "duplicates"), so this reads as "no two *real* emails
            # may match case-insensitively" without an explicit exclusion
            # needed for the NULL case, but the condition is spelled out
            # anyway so that's true by design here, not by accident.
            models.UniqueConstraint(
                Lower('email'), condition=models.Q(email__isnull=False),
                name='unique_user_email_ci',
            ),
        ]

    def __str__(self):
        return self.mobile_number

    @property
    def is_customer(self):
        return hasattr(self, 'customer')

    @property
    def is_shop_owner(self):
        return hasattr(self, 'shopkeeper')


class OtpAttempt(models.Model):
    """One row per OTP issue/resend or verify request, kept purely for
    server-side rate limiting (see apps.common.otp_utils) -- scoped to
    both the account *and* the client IP, and stored in the database
    rather than the session, so neither clearing cookies/starting a new
    session nor switching IP alone gets around a lockout. Rows are never
    read back for their own sake, only counted within a recent time
    window, so there's no cleanup job -- old rows simply age out of every
    query that matters and are harmless left in place.
    """
    ISSUE = 'issue'
    VERIFY = 'verify'
    ACTION_CHOICES = [
        (ISSUE, 'Issue/Resend'),
        (VERIFY, 'Verify'),
    ]

    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name='otp_attempts')
    action = models.CharField(max_length=10, choices=ACTION_CHOICES)
    ip_address = models.GenericIPAddressField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        indexes = [
            models.Index(fields=['user', 'action', 'created_at']),
            models.Index(fields=['ip_address', 'action', 'created_at']),
        ]

    def __str__(self):
        return f"{self.get_action_display()} for {self.user} from {self.ip_address} at {self.created_at}"
