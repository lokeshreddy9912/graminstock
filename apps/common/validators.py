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
