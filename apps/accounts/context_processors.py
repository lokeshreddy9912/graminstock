from .models import Notification


def notification_counts(request):
    """Makes unread notification badge counts available in every template
    without each view having to fetch them individually."""
    context = {}
    user = request.user

    if user.is_authenticated and hasattr(user, 'customer'):
        context['unread_notifications_count'] = Notification.objects.filter(
            recipient_type='customer', customer_id=user.pk, is_read=False
        ).count()

    if user.is_authenticated and hasattr(user, 'shopkeeper'):
        context['unread_shop_notifications_count'] = Notification.objects.filter(
            recipient_type='shopkeeper', shopkeeper_id=user.pk, is_read=False
        ).count()

    return context
