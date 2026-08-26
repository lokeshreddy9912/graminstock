from django.db import transaction
from django.shortcuts import render, redirect, get_object_or_404
from django.contrib import messages

from apps.shops.views import _restock_order_items
from apps.accounts.models import Order, Notification
from ._shared import _get_session_customer

ORDER_STATUS_STEPS_DELIVERY = ['placed', 'confirmed', 'out_for_delivery', 'delivered']
ORDER_STATUS_STEPS_PICKUP = ['placed', 'packed', 'delivered']

# A fixed palette so each shop gets a consistent, distinguishable color
# every time (based on shop id), without needing a DB field for it.
SHOP_COLOR_PALETTE = [
    {'bg': '#e8f5e9', 'text': '#1b5e20'},  # green
    {'bg': '#e3f2fd', 'text': '#0d47a1'},  # blue
    {'bg': '#fff3e0', 'text': '#e65100'},  # orange
    {'bg': '#fce4ec', 'text': '#ad1457'},  # pink
    {'bg': '#f3e5f5', 'text': '#6a1b9a'},  # purple
    {'bg': '#fff8e1', 'text': '#8a6d00'},  # amber
    {'bg': '#e0f2f1', 'text': '#00695c'},  # teal
    {'bg': '#fdecea', 'text': '#c62828'},  # red
]


def _shop_color(shopkeeper_id):
    return SHOP_COLOR_PALETTE[shopkeeper_id % len(SHOP_COLOR_PALETTE)]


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
    if not request.session.get('customer_id'):
        return redirect('login')

    order_ids = request.session.get('last_order_ids') or []
    orders = list(
        Order.objects.filter(pk__in=order_ids, customer_id=request.session['customer_id'])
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
    customer = _get_session_customer(request)
    if not customer:
        return redirect('login')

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
    if not request.session.get('customer_id'):
        return redirect('login')

    order = get_object_or_404(
        Order.objects.select_related('shopkeeper').prefetch_related('items', 'items__product'),
        pk=pk, customer_id=request.session['customer_id']
    )
    _annotate_order_progress(order)

    context = {
        'order': order,
    }
    return render(request, 'accounts/order_detail.html', context)


def cancel_order_view(request, pk):
    if not request.session.get('customer_id'):
        return redirect('login')

    order = get_object_or_404(
        Order.objects.select_related('shopkeeper').prefetch_related('items', 'items__product'),
        pk=pk, customer_id=request.session['customer_id']
    )

    cancellable_statuses = ('placed', 'packed') if order.fulfillment_method == 'pickup' else ('placed', 'confirmed')

    if request.method == 'POST':
        # Lock the order row and re-check its status under the lock, so a
        # near-simultaneous cancel from the shopkeeper's side can't race
        # this one into restocking the same order twice.
        with transaction.atomic():
            locked_order = Order.objects.select_for_update().get(pk=order.pk)
            cancelled = locked_order.status in cancellable_statuses
            if cancelled:
                # Stock was deducted the moment this order was placed, so
                # cancelling it needs to give that stock back.
                _restock_order_items(order)
                locked_order.status = 'cancelled'
                locked_order.save(update_fields=['status'])

        if cancelled:
            messages.success(request, f"Order #{order.pk} was cancelled.")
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
