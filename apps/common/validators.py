"""Shared field-format checks used by both the customer (accounts) and
shopkeeper (shops) signup/profile/password forms."""
import re

_MOBILE_NUMBER_RE = re.compile(r'[6-9]\d{9}')
_EMAIL_RE = re.compile(r'[^@\s]+@[^@\s]+\.[^@\s]+')
_PINCODE_RE = re.compile(r'\d{6}')


def is_valid_mobile_number(value):
    """10-digit Indian mobile number, starting 6-9."""
    return bool(_MOBILE_NUMBER_RE.fullmatch(value))


def is_valid_email(value):
    return bool(_EMAIL_RE.fullmatch(value))


def is_valid_pincode(value):
    """6-digit Indian PIN code."""
    return bool(_PINCODE_RE.fullmatch(value))


def is_valid_password(value):
    """At least 6 characters, with at least one letter and one digit."""
    return len(value) >= 6 and bool(re.search(r'[A-Za-z]', value)) and bool(re.search(r'\d', value))


def check_mobile_and_email_uniqueness(model, mobile_number, email, instance=None):
    """Validates mobile_number/email format, then checks each is unique
    for `model` (a Django model with mobile_number/email fields --
    Customer or Shopkeeper here). Returns an error message string, or
    None if both are valid and available.

    Pass the existing `instance` on edit so the uniqueness checks exclude
    its own current values (and get "already in use" wording instead of
    signup's "already registered"); leave it None on signup. Shared by
    apps.accounts and apps.shops signup/edit-profile validation, which
    both need identical rules for these two fields against their own
    model.
    """
    if not is_valid_mobile_number(mobile_number):
        return "Enter a valid 10-digit mobile number"

    mobile_taken = model.objects.filter(mobile_number=mobile_number)
    if instance:
        mobile_taken = mobile_taken.exclude(pk=instance.pk)
    if mobile_taken.exists():
        return "That mobile number is already in use" if instance else "Mobile number already registered"

    if not is_valid_email(email):
        return "Enter a valid email address"

    email_taken = model.objects.filter(email__iexact=email)
    if instance:
        email_taken = email_taken.exclude(pk=instance.pk)
    if email_taken.exists():
        return "That email is already in use" if instance else "Email already registered"

    return None


def parse_coord(raw, lo, hi):
    """Parse+validate a lat/lng value from a form or query param. Returns
    None if missing, non-numeric, or outside the valid range -- never trust
    this input."""
    if raw in (None, ''):
        return None
    try:
        value = float(raw)
    except (TypeError, ValueError):
        return None
    return value if lo <= value <= hi else None
