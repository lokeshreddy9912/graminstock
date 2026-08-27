"""View-layer helpers shared by the customer (accounts) and shopkeeper
(shops) password-reset and change-password flows. Kept separate from
otp_utils.py (pure model-layer OTP logic) and validators.py (pure field
checks) since these touch request/session/messages directly.
"""
from django.contrib import messages
from django.shortcuts import redirect

from apps.common.validators import is_valid_password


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
