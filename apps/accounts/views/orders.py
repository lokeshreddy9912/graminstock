from django.shortcuts import render, redirect, get_object_or_404
from django.contrib import messages

from apps.shops.views import cancel_order_if_allowed, _cancellable_statuses
from apps.accounts.models import Order, Notification
from ._shared import _require_customer, _shop_color

ORDER_STATUS_STEPS_DELIVERY = ['placed', 'confirmed', 'out_for_delivery', 'delivered']
ORDER_STATUS_STEPS_PICKUP = ['placed', 'packed', 'delivered']


def _shop_directions_url(shopkeeper):
    if shopkeeper.latitude is None or shopkeeper.longitude is None:
        return None
    return f"https://www.google.com/maps/dir/?api=1&destination={shopkeeper.latitude},{shopkeeper.longitude}&travelmode=driving"


def _annotate_order_progress(order):
        """Attach display helpers used by the status line + order summary."""
        order.is_cancelled = order.status == 'cancelled'
        steps = ORDER_STATUS_STEPS_PICKUP if order.fulfillment_method == 'pickup' else ORDER_STATUS_STEPS_DELIVERY
        order.status_steps_total = len(steps)
        order.status_step = (
            steps.index(order.status) + 1
            if order.status in steps else 0
        )
        items = list(order.items.all())
        order.first_item = items[0] if items else None
        order.extra_items_count = max(len(items) - 1, 0)
        order.shop_color = _shop_color(order.shopkeeper_id)
        order.shop_directions_url = _shop_directions_url(order.shopkeeper)
        return order


def order_success_view(request):
    customer, bounce = _require_customer(request)
    if bounce:
        return bounce

    order_ids = request.session.get('last_order_ids') or []
    orders = list(
        Order.objects.filter(pk__in=order_ids, customer=customer)
        .select_related('shopkeeper')
        .prefetch_related('items', 'items__product')
    )

    if not orders:
        return redirect('home')

    for order in orders:
        _annotate_order_progress(order)

    context = {
        'orders': orders,
        'grand_total': round(sum(float(o.total_amount) for o in orders), 2),
    }
    return render(request, 'accounts/order_success.html', context)


def my_orders_view(request):
    customer, bounce = _require_customer(request)
    if bounce:
        return bounce

    orders = list(
        Order.objects.filter(customer=customer)
        .select_related('shopkeeper')
        .prefetch_related('items', 'items__product')
        .order_by('-created_at')
    )

    for order in orders:
        _annotate_order_progress(order)

    context = {
        'customer': customer,
        'orders': orders,
    }
    return render(request, 'accounts/my_orders.html', context)


def order_detail_view(request, pk):
    customer, bounce = _require_customer(request)
    if bounce:
        return bounce

    order = get_object_or_404(
        Order.objects.select_related('shopkeeper').prefetch_related('items', 'items__product'),
        pk=pk, customer=customer
    )
    _annotate_order_progress(order)

    context = {
        'order': order,
    }
    return render(request, 'accounts/order_detail.html', context)


def cancel_order_view(request, pk):
    customer, bounce = _require_customer(request)
    if bounce:
        return bounce

    order = get_object_or_404(
        Order.objects.select_related('shopkeeper').prefetch_related('items', 'items__product'),
        pk=pk, customer=customer
    )

    cancellable_statuses = _cancellable_statuses(order)

    if request.method == 'POST':
        cancelled = cancel_order_if_allowed(order, cancellable_statuses)

        if cancelled:
            messages.success(request, f"Order #{order.shop_order_number} was cancelled.")
            Notification.notify_shopkeeper(
                order.shopkeeper, 'order_cancelled_by_customer',
                "Order cancelled by customer",
                f"Order #{order.shop_order_number} was cancelled by {order.customer.name}.",
                order=order,
                context={'order_number': order.shop_order_number, 'customer_name': order.customer.name},
            )
        else:
            messages.error(request, "This order can no longer be cancelled — it's already on its way or delivered.")
        return redirect('order_detail', pk=order.pk)

    if order.status not in cancellable_statuses:
        messages.error(request, "This order can no longer be cancelled — it's already on its way or delivered.")
        return redirect('order_detail', pk=order.pk)

    _annotate_order_progress(order)
    context = {
        'order': order,
    }
    return render(request, 'accounts/cancel_order.html', context)
