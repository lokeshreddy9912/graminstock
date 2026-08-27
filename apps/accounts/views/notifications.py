from django.views.decorators.http import require_POST
from django.views.decorators.cache import never_cache

from apps.common.notification_inbox import (
    notification_inbox, delete_notification, clear_notifications_confirm, clear_notifications,
)

_INBOX_KWARGS = dict(recipient_type='customer', session_key='customer_id', login_url='login')


@never_cache
def notifications_view(request):
    return notification_inbox(request, template='accounts/notifications.html', **_INBOX_KWARGS)


@require_POST
def delete_notification_view(request, pk):
    return delete_notification(request, pk, redirect_url='notifications', **_INBOX_KWARGS)


@never_cache
def clear_notifications_confirm_view(request):
    return clear_notifications_confirm(
        request, template='accounts/clear_notifications_confirm.html', **_INBOX_KWARGS
    )


@require_POST
def clear_notifications_view(request):
    return clear_notifications(request, redirect_url='notifications', **_INBOX_KWARGS)
