"""Shared implementation of the OTP-based password-reset flow: request an
OTP by email, verify it, resend it, and set a new password. Used
identically by the customer (apps.accounts) and shopkeeper (apps.shops)
"forgot password" screens -- they differ only in which model, session
keys, URL names, and templates apply (plus the OTP email's subject/body
text, supplied via `issue_otp_fn`). The URL-routed view functions still
live one per app/role (Django needs real, stable names to route to, and
each renders its own account's template), but each is just a thin
wrapper around one of these.
"""
from django.contrib import messages
from django.shortcuts import render, redirect

from apps.common.otp_utils import bump_otp_attempts, verify_and_consume_otp, clear_otp, MAX_OTP_ATTEMPTS
from apps.common.auth_flows import resolve_reset_target, validate_new_password


def forgot_password_view(
    request, *, model, own_session_key, id_session_key, attempts_session_key,
    forgot_password_url, verify_otp_url, template, issue_otp_fn,
):
    """Step 1: enter a registered email, get an OTP sent to it.

    If someone of this same role is already logged in (e.g. reached this
    from "Change Password" in their own profile), only their own
    registered email is accepted -- typing an unregistered email and
    typing someone else's registered email get the identical error, so
    this can't be used to test which emails are registered.
    """
    if request.method == 'POST':
        email = request.POST.get('email', '').strip()
        logged_in_id = request.session.get(own_session_key)

        # .filter().first() rather than .get(): email uniqueness is
        # enforced case-insensitively at signup/edit now, but this stays
        # tolerant of any case-variant duplicates that predate that check.
        instance = model.objects.filter(email__iexact=email).first()
        if not instance or (logged_in_id and instance.pk != logged_in_id):
            messages.error(request, "Invalid email address")
            return redirect(forgot_password_url)

        issue_otp_fn(instance)

        request.session[id_session_key] = instance.id
        request.session.pop(attempts_session_key, None)
        messages.success(request, "An OTP has been sent to your email address.")
        return redirect(verify_otp_url)

    return render(request, template)


def verify_otp_view(
    request, *, model, id_session_key, attempts_session_key, verified_session_key,
    forgot_password_url, verify_otp_url, reset_password_url, template, context_key,
):
    """Step 2: enter the OTP that was emailed."""
    instance, bounce = resolve_reset_target(
        request, model, id_session_key, forgot_password_url,
        "Please enter your email address first",
    )
    if bounce:
        return bounce

    if request.method == 'POST':
        entered_otp = request.POST.get('otp', '').strip()

        if bump_otp_attempts(request, attempts_session_key, MAX_OTP_ATTEMPTS):
            clear_otp(instance)
            request.session.pop(attempts_session_key, None)
            messages.error(request, "Too many incorrect attempts. Please request a new OTP.")
            return redirect(forgot_password_url)

        result = verify_and_consume_otp(instance, entered_otp)
        if result == 'invalid':
            messages.error(request, "Invalid OTP")
            return redirect(verify_otp_url)
        if result == 'expired':
            messages.error(request, "OTP has expired. Please request a new one.")
            return redirect(forgot_password_url)

        request.session.pop(attempts_session_key, None)
        request.session[verified_session_key] = True
        return redirect(reset_password_url)

    return render(request, template, {context_key: instance})


def resend_otp_view(
    request, *, model, id_session_key, attempts_session_key,
    forgot_password_url, verify_otp_url, issue_otp_fn,
):
    """Resend a fresh OTP without going back to the email step.

    Shares the same attempts budget as verify_otp_view (and does NOT
    reset it) -- otherwise an attacker could dodge the wrong-guess
    lockout indefinitely by just requesting a fresh OTP between guesses.
    """
    instance, bounce = resolve_reset_target(
        request, model, id_session_key, forgot_password_url,
        "Please enter your email address first",
    )
    if bounce:
        return bounce

    if bump_otp_attempts(request, attempts_session_key, MAX_OTP_ATTEMPTS):
        clear_otp(instance)
        request.session.pop(attempts_session_key, None)
        messages.error(request, "Too many attempts. Please start over.")
        return redirect(forgot_password_url)

    issue_otp_fn(instance)

    messages.success(request, "A new OTP has been sent to your email address.")
    return redirect(verify_otp_url)


def reset_password_view(
    request, *, model, id_session_key, verified_session_key,
    forgot_password_url, reset_password_url, login_url, template, context_key,
):
    """Step 3: set a new password, only after OTP verification."""
    instance, bounce = resolve_reset_target(
        request, model, id_session_key, forgot_password_url,
        "Please verify your OTP first", extra_session_keys=[verified_session_key],
    )
    if bounce:
        return bounce

    if request.method == 'POST':
        new_password = request.POST.get('new_password', '')
        confirm_password = request.POST.get('confirm_password', '')

        if not validate_new_password(
            request, new_password, confirm_password,
            "Password must be at least 6 characters and include a letter and a number",
        ):
            return redirect(reset_password_url)

        instance.set_password(new_password)
        instance.save(update_fields=['password'])

        request.session.pop(id_session_key, None)
        request.session.pop(verified_session_key, None)

        messages.success(request, "Password reset successfully. Please log in.")
        return redirect(login_url)

    return render(request, template, {context_key: instance})
