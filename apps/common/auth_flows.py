"""View-layer helpers shared by the customer (accounts) and shopkeeper
(shops) password-reset, change-password, and signup flows. Kept separate
from otp_utils.py (pure model-layer OTP logic) and validators.py (pure
field checks) since these touch request/session/messages directly.
"""
from django.contrib import messages
from django.contrib.auth import authenticate
from django.shortcuts import redirect

from apps.common.validators import is_valid_password
from apps.users.models import User


def resolve_reset_target(request, model, id_session_key, redirect_target, missing_message, extra_session_keys=()):
    """Looks up the model instance (Customer or Shopkeeper) whose pk is
    stored at `id_session_key` by the forgot-password step, also requiring
    every key in `extra_session_keys` to be truthy (e.g. an OTP-verified
    flag). Returns (instance, None) on success, or (None, redirect_response)
    if the flow needs to bounce back to `redirect_target` -- clearing the
    session keys it looked at along the way.
    """
    target_id = request.session.get(id_session_key)
    if not target_id or any(not request.session.get(key) for key in extra_session_keys):
        messages.error(request, missing_message)
        return None, redirect(redirect_target)

    try:
        instance = model.objects.get(id=target_id)
    except model.DoesNotExist:
        request.session.pop(id_session_key, None)
        for key in extra_session_keys:
            request.session.pop(key, None)
        return None, redirect(redirect_target)

    return instance, None


def validate_new_password(request, new_password, confirm_password, weak_message, mismatch_message="Passwords do not match"):
    """Checks a new-password + confirm-password pair for the reset and
    change-password forms, setting the appropriate messages.error() and
    returning False on failure."""
    if not is_valid_password(new_password):
        messages.error(request, weak_message)
        return False
    if new_password != confirm_password:
        messages.error(request, mismatch_message)
        return False
    return True


def find_other_role_account(request, mobile_number, password, has_role_attr, wrong_password_message):
    """Signup support for one person holding both a customer and a
    shop-owner profile under a single account (apps.users.models.User's
    own docstring) -- if `mobile_number` already belongs to an account
    that does NOT yet have the role tested by `has_role_attr` ('is_customer'
    or 'is_shop_owner'), and `password` is that account's own correct
    password, returns it so the signup view can attach the new profile to
    it instead of rejecting the whole signup as "already registered".

    Returns (user, error):
    - (User, None): the number belongs to an account of the *other* role
      and the password matched -- safe to attach the new profile to it.
    - (None, error_message): the number belongs to an account of the
      other role, but the password didn't match -- the caller should show
      this and stop, not fall through to creating a brand new account
      (that would let anyone claim a number they don't actually own).
    - (None, None): the number isn't registered to anyone yet, or already
      has this exact role -- the caller should run its normal
      new-account / "already registered" logic instead.
    """
    existing_user = User.objects.filter(mobile_number=mobile_number).first()
    if not existing_user or getattr(existing_user, has_role_attr):
        return None, None

    if authenticate(request, username=mobile_number, password=password) is None:
        return None, wrong_password_message

    return existing_user, None
