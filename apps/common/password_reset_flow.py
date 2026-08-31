"""Shared implementation of the OTP-based password-reset flow: request an
OTP by email, verify it, resend it, and set a new password. Used
identically by the customer (apps.accounts) and shopkeeper (apps.shops)
"forgot password" screens -- they differ only in which model, session
keys, and URL names apply (plus the OTP email's subject/body text,
supplied via `issue_otp_fn`, and a little per-role copy like
`intro_text`). The URL-routed view functions still live one per app/role
(Django needs real, stable names to route to), but each is just a thin
wrapper around one of these -- and, since the two roles' screens render
identically once URL names and copy are template variables instead of
hardcoded, both roles now point `template=` at the same file under
templates/shared/ rather than keeping a byte-for-byte duplicate per role.
"""
from django.contrib import messages
from django.shortcuts import render, redirect

from apps.common import otp_utils
from apps.common.auth_flows import resolve_reset_target, validate_new_password


def forgot_password_view(
    request, *, model, id_session_key,
    forgot_password_url, verify_otp_url, login_url, template, issue_otp_fn, intro_text,
):
    """Step 1: enter a registered email, get an OTP sent to it.

    If someone is already logged in (e.g. reached this from "Change
    Password" in their own profile), only their own registered email is
    accepted -- typing an unregistered email and typing someone else's
    registered email get the identical error, so this can't be used to
    test which emails are registered.
    """
    if request.method == 'POST':
        email = request.POST.get('email', '').strip()

        # .filter().first() rather than .get(): email uniqueness is
        # enforced case-insensitively at signup/edit now, but this stays
        # tolerant of any case-variant duplicates that predate that check.
        instance = model.objects.filter(email__iexact=email).first()
        if not instance or (request.user.is_authenticated and instance.pk != request.user.pk):
            messages.error(request, "Invalid email address")
            return redirect(forgot_password_url)

        blocked = otp_utils.issue_blocked(instance, otp_utils.client_ip(request))
        if blocked:
            messages.error(request, blocked)
            return redirect(forgot_password_url)

        issue_otp_fn(instance, request)

        request.session[id_session_key] = instance.id
        messages.success(request, "An OTP has been sent to your email address.")
        return redirect(verify_otp_url)

    return render(request, template, {
        'forgot_password_url': forgot_password_url, 'login_url': login_url, 'intro_text': intro_text,
    })


def verify_otp_view(
    request, *, model, id_session_key, verified_session_key,
    forgot_password_url, verify_otp_url, resend_otp_url, reset_password_url, template, context_key,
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
        ip_address = otp_utils.client_ip(request)

        if otp_utils.verify_blocked(instance, ip_address):
            otp_utils.clear_otp(instance)
            messages.error(request, "Too many attempts. Please request a new OTP.")
            return redirect(forgot_password_url)

        result = otp_utils.verify_and_consume_otp(instance, ip_address, entered_otp)
        if result == 'locked':
            messages.error(request, "Too many incorrect attempts. Please request a new OTP.")
            return redirect(forgot_password_url)
        if result == 'invalid':
            messages.error(request, "Invalid OTP")
            return redirect(verify_otp_url)
        if result == 'expired':
            messages.error(request, "OTP has expired. Please request a new one.")
            return redirect(forgot_password_url)

        request.session[verified_session_key] = True
        return redirect(reset_password_url)

    return render(request, template, {
        context_key: instance, 'email': instance.email,
        'verify_otp_url': verify_otp_url, 'resend_otp_url': resend_otp_url,
        'forgot_password_url': forgot_password_url,
    })


def resend_otp_view(
    request, *, model, id_session_key,
    forgot_password_url, verify_otp_url, issue_otp_fn,
):
    """Resend a fresh OTP without going back to the email step. Subject
    to the same resend cooldown and issue rate limit as the initial
    request (see otp_utils.issue_blocked) -- otherwise this would be an
    easy way to keep emailing someone (or spamming outbound mail) far
    faster than the normal flow allows.
    """
    instance, bounce = resolve_reset_target(
        request, model, id_session_key, forgot_password_url,
        "Please enter your email address first",
    )
    if bounce:
        return bounce

    blocked = otp_utils.issue_blocked(instance, otp_utils.client_ip(request))
    if blocked:
        messages.error(request, blocked)
        return redirect(verify_otp_url)

    issue_otp_fn(instance, request)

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

    return render(request, template, {
        context_key: instance, 'email': instance.email,
        'reset_password_url': reset_password_url, 'login_url': login_url,
    })
