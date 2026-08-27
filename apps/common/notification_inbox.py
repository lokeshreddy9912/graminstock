"""Shared implementation for the customer and shopkeeper notification
inbox screens: list (+ mark-all-read), delete one, clear-all confirm, and
clear-all.

apps.accounts.views.notifications and the bottom of apps.shops.views each
had four near-identical view functions, differing only by recipient_type
and which session key holds the logged-in id. The URL-routed view
functions still live one per app (Django needs real, stable names to
route to), but each just forwards to one of these.
"""
from django.shortcuts import render, redirect

from apps.accounts.models import Notification


def _recipient_filter(recipient_type, recipient_id, **extra):
    return dict(recipient_type=recipient_type, **{f'{recipient_type}_id': recipient_id}, **extra)


def notification_inbox(request, *, recipient_type, session_key, login_url, template):
    """Lists (and marks as read) the notifications for whoever is logged
    in under `session_key`."""
    if not request.session.get(session_key):
        return redirect(login_url)

    recipient_id = request.session[session_key]
    notifications = list(
        Notification.objects.filter(**_recipient_filter(recipient_type, recipient_id))
        .select_related('order', 'offer', 'product')[:100]
    )
    Notification.objects.filter(
        **_recipient_filter(recipient_type, recipient_id, is_read=False)
    ).update(is_read=True)

    return render(request, template, {'notifications': notifications})


def delete_notification(request, pk, *, recipient_type, session_key, login_url, redirect_url):
    if not request.session.get(session_key):
        return redirect(login_url)

    recipient_id = request.session[session_key]
    Notification.objects.filter(pk=pk, **_recipient_filter(recipient_type, recipient_id)).delete()
    return redirect(redirect_url)


def clear_notifications_confirm(request, *, recipient_type, session_key, login_url, template):
    if not request.session.get(session_key):
        return redirect(login_url)

    recipient_id = request.session[session_key]
    count = Notification.objects.filter(**_recipient_filter(recipient_type, recipient_id)).count()
    return render(request, template, {'count': count})


def clear_notifications(request, *, recipient_type, session_key, login_url, redirect_url):
    if not request.session.get(session_key):
        return redirect(login_url)

    recipient_id = request.session[session_key]
    Notification.objects.filter(**_recipient_filter(recipient_type, recipient_id)).delete()
    return redirect(redirect_url)
