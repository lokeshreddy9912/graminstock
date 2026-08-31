"""Shared implementation for the customer and shopkeeper notification
inbox screens: list (+ mark-all-read), delete one, clear-all confirm, and
clear-all.

apps.accounts.views.notifications and the bottom of apps.shops.views each
had four near-identical view functions, differing only by recipient_type
and which profile (customer/shopkeeper) the logged-in User needs to hold.
The URL-routed view functions still live one per app (Django needs real,
stable names to route to), but each just forwards to one of these.
"""
from django.shortcuts import render, redirect

from apps.accounts.models import Notification


def _recipient_filter(recipient_type, recipient_id, **extra):
    return dict(recipient_type=recipient_type, **{f'{recipient_type}_id': recipient_id}, **extra)


def _get_recipient_id(request, profile_attr):
    """The logged-in User's own pk if they hold a `profile_attr` profile
    (Customer.pk/Shopkeeper.pk equal their linked User's pk -- see
    apps.accounts.models.Customer / apps.shops.models.Shopkeeper), else
    None."""
    if not request.user.is_authenticated or not hasattr(request.user, profile_attr):
        return None
    return request.user.pk


def notification_inbox(request, *, recipient_type, profile_attr, login_url, template):
    """Lists (and marks as read) the notifications for whoever is logged
    in and holds a `profile_attr` profile."""
    recipient_id = _get_recipient_id(request, profile_attr)
    if not recipient_id:
        return redirect(login_url)

    notifications = list(
        Notification.objects.filter(**_recipient_filter(recipient_type, recipient_id))
        .select_related('order', 'offer', 'product')[:100]
    )
    Notification.objects.filter(
        **_recipient_filter(recipient_type, recipient_id, is_read=False)
    ).update(is_read=True)

    return render(request, template, {'notifications': notifications})


def delete_notification(request, pk, *, recipient_type, profile_attr, login_url, redirect_url):
    recipient_id = _get_recipient_id(request, profile_attr)
    if not recipient_id:
        return redirect(login_url)

    Notification.objects.filter(pk=pk, **_recipient_filter(recipient_type, recipient_id)).delete()
    return redirect(redirect_url)


def clear_notifications_confirm(request, *, recipient_type, profile_attr, login_url, template, notifications_url, clear_url):
    recipient_id = _get_recipient_id(request, profile_attr)
    if not recipient_id:
        return redirect(login_url)

    count = Notification.objects.filter(**_recipient_filter(recipient_type, recipient_id)).count()
    return render(request, template, {
        'count': count, 'notifications_url': notifications_url, 'clear_url': clear_url,
    })


def clear_notifications(request, *, recipient_type, profile_attr, login_url, redirect_url):
    recipient_id = _get_recipient_id(request, profile_attr)
    if not recipient_id:
        return redirect(login_url)

    Notification.objects.filter(**_recipient_filter(recipient_type, recipient_id)).delete()
    return redirect(redirect_url)
