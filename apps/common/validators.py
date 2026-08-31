"""Shared field-format checks used by both the customer (accounts) and
shopkeeper (shops) signup/profile/password forms."""
import re

from PIL import Image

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
    """Validates mobile_number format + uniqueness (always required), and
    -- only if one was actually entered -- email format + uniqueness too:
    email is optional (the original MVP requirement), so a blank value
    here just means "no email", not an error. Returns an error message
    string, or None if everything given is valid and available.

    Pass the existing `instance` (a User) on edit so the uniqueness
    checks exclude its own current values (and get "already in use"
    wording instead of signup's "already registered"); leave it None on
    signup.
    """
    if not is_valid_mobile_number(mobile_number):
        return "Enter a valid 10-digit mobile number"

    mobile_taken = model.objects.filter(mobile_number=mobile_number)
    if instance:
        mobile_taken = mobile_taken.exclude(pk=instance.pk)
    if mobile_taken.exists():
        return "That mobile number is already in use" if instance else "Mobile number already registered"

    if email:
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


def parse_lat_lng(raw_lat, raw_lng):
    """Parse+validate a latitude/longitude pair from a form. Returns
    (latitude, longitude) as floats, or (None, None) if either is
    missing, non-numeric, or out of range -- a lone coordinate is
    useless and likely a bad submission, so an invalid value drops both,
    not just itself.

    This is the form-layer twin of the database's own
    latitude/longitude CheckConstraints (see apps.accounts.models.
    Customer/Address/Order and apps.shops.models.Shopkeeper) -- a bad
    submission is rejected here, at the form, rather than only surfacing
    as a database IntegrityError."""
    latitude = parse_coord(raw_lat, -90, 90)
    longitude = parse_coord(raw_lng, -180, 180)
    if (latitude is None) != (longitude is None):
        return None, None
    return latitude, longitude


MAX_UPLOAD_IMAGE_MB = 5
# HEIF covers both .heic and .heif -- Pillow (via pillow-heif, registered
# above) reports both under this one format name.
_ALLOWED_IMAGE_FORMATS = {'JPEG', 'PNG', 'WEBP', 'GIF', 'HEIF'}


def validate_image_upload(uploaded_file, max_mb=MAX_UPLOAD_IMAGE_MB):
    """Validates an uploaded image (shop photo/logo, product photo):
    under `max_mb`, and genuinely decodable image data in an allowed
    format -- checked by actually opening it with Pillow, not by
    trusting the filename extension or the browser-supplied
    Content-Type, either of which a client can freely lie about.
    Returns an error message string, or None if the file is fine (or
    there simply isn't one -- these uploads are all optional).

    Every image upload in this app goes through this, since none of
    them are submitted via a Django ModelForm -- the one case that
    would be (ProductAdmin, admin-only) already gets ImageField's own
    equivalent Pillow-based check for free from Django's form
    validation, but not a size limit, which is why even that path
    could use this too.
    """
    if not uploaded_file:
        return None

    if uploaded_file.size > max_mb * 1024 * 1024:
        return f"Image is too large (max {max_mb}MB)."

    try:
        image = Image.open(uploaded_file)
        image.verify()
    except Exception:
        return "That file doesn't look like a valid image."
    finally:
        uploaded_file.seek(0)

    if image.format not in _ALLOWED_IMAGE_FORMATS:
        return "Please upload a JPEG, PNG, WEBP, or GIF image."

    return None
