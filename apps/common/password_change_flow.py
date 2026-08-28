"""Shared implementation of the "change my password while already logged
in" flow, used identically by the customer (apps.accounts) and shopkeeper
(apps.shops) profile screens.

Unlike password_reset_flow.py (which has to look the account up from a
session-stored id, since the visitor isn't authenticated yet), the caller
here has already resolved who's logged in -- and, for shopkeepers, that
they're approved -- before calling this. This only handles the actual
password-change logic once given that instance.
"""
from django.contrib import messages
from django.shortcuts import render, redirect

from apps.common.auth_flows import validate_new_password


def change_password_view(request, *, instance, redirect_url, template, success_template, context_key):
    if request.method == 'POST':
        current_password = request.POST.get('current_password', '')
        new_password = request.POST.get('new_password', '')
        confirm_password = request.POST.get('confirm_password', '')

        if not instance.check_password(current_password):
            messages.error(request, "Current password is incorrect")
            return redirect(redirect_url)

        if not validate_new_password(
            request, new_password, confirm_password,
            "New password must be at least 6 characters and include a letter and a number",
            mismatch_message="New passwords do not match",
        ):
            return redirect(redirect_url)

        instance.set_password(new_password)
        instance.save(update_fields=['password'])

        return render(request, success_template, {context_key: instance})

    return render(request, template, {context_key: instance})
