from django.views.decorators.http import require_POST
from django.views.decorators.cache import never_cache

from apps.common.notification_inbox import (
    notification_inbox, delete_notification, clear_notifications_confirm, clear_notifications,
)

_INBOX_KWARGS = dict(recipient_type='customer', profile_attr='customer', login_url='accounts:login')


@never_cache
def notifications_view(request):
    return notification_inbox(request, template='accounts/notifications.html', **_INBOX_KWARGS)


@require_POST
def delete_notification_view(request, pk):
    return delete_notification(request, pk, redirect_url='accounts:notifications', **_INBOX_KWARGS)


@never_cache
def clear_notifications_confirm_view(request):
    return clear_notifications_confirm(
        request, template='shared/clear_notifications_confirm.html',
        notifications_url='accounts:notifications', clear_url='accounts:clear_notifications',
        **_INBOX_KWARGS
    )


@require_POST
def clear_notifications_view(request):
    return clear_notifications(request, redirect_url='accounts:notifications', **_INBOX_KWARGS)
