from .models import Notification


def notification_counts(request):
    """Makes unread notification badge counts available in every template
    without each view having to fetch them individually."""
    context = {}

    customer_id = request.session.get('customer_id')
    if customer_id:
        context['unread_notifications_count'] = Notification.objects.filter(
            recipient_type='customer', customer_id=customer_id, is_read=False
        ).count()

    shopkeeper_id = request.session.get('shopkeeper_id')
    if shopkeeper_id:
        context['unread_shop_notifications_count'] = Notification.objects.filter(
            recipient_type='shopkeeper', shopkeeper_id=shopkeeper_id, is_read=False
        ).count()

    return context