from django.shortcuts import render, redirect
from django.views.decorators.http import require_POST
from django.views.decorators.cache import never_cache

from apps.accounts.models import Notification


@never_cache
def notifications_view(request):
    if not request.session.get('customer_id'):
        return redirect('login')

    customer_id = request.session['customer_id']
    notifications = list(
        Notification.objects.filter(recipient_type='customer', customer_id=customer_id)
        .select_related('order', 'offer', 'product')[:100]
    )

    Notification.objects.filter(
        recipient_type='customer', customer_id=customer_id, is_read=False
    ).update(is_read=True)

    return render(request, 'accounts/notifications.html', {'notifications': notifications})


@require_POST
def delete_notification_view(request, pk):
    if not request.session.get('customer_id'):
        return redirect('login')

    customer_id = request.session['customer_id']
    Notification.objects.filter(
        pk=pk, recipient_type='customer', customer_id=customer_id
    ).delete()

    return redirect('notifications')


@never_cache
def clear_notifications_confirm_view(request):
    if not request.session.get('customer_id'):
        return redirect('login')

    customer_id = request.session['customer_id']
    count = Notification.objects.filter(
        recipient_type='customer', customer_id=customer_id
    ).count()

    return render(request, 'accounts/clear_notifications_confirm.html', {'count': count})


@require_POST
def clear_notifications_view(request):
    if not request.session.get('customer_id'):
        return redirect('login')

    customer_id = request.session['customer_id']
    Notification.objects.filter(
        recipient_type='customer', customer_id=customer_id
    ).delete()

    return redirect('notifications')
