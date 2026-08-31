from django.db import models, transaction
from django.shortcuts import render, redirect, get_object_or_404
from django.contrib import messages
from django.http import JsonResponse
from django.utils import timezone
from django.views.decorators.http import require_POST

from apps.products.models import ShopProduct
from apps.shops.models import Shopkeeper
from apps.shops.views import _deduct_order_items, InsufficientStockError
from apps.accounts.models import CartItem, Customer, Order, OrderItem, Notification
from apps.common.http import is_ajax
from ._shared import _require_customer, _cart_count, _best_offer_for_product, _shop_color


@require_POST
def add_to_cart_view(request, pk):
    ajax = is_ajax(request)

    customer, bounce = _require_customer(request)
    if bounce:
        return bounce
    shop_product = get_object_or_404(
        ShopProduct, pk=pk, shopkeeper__is_approved=True, is_active=True, is_available=True,
    )

    if not shop_product.in_stock:
        if ajax:
            return JsonResponse({'status': 'error', 'message': 'This product is out of stock'}, status=400)
        messages.error(request, "This product is out of stock")
        return redirect('accounts:product_detail', pk=pk)

    cart_item, created = CartItem.objects.get_or_create(
        customer=customer, shop_product=shop_product, defaults={'quantity': 1}
    )
    if not created:
        if cart_item.quantity + 1 > shop_product.stock:
            message = f"Only {shop_product.stock} in stock for {shop_product.name}"
            if ajax:
                return JsonResponse({'status': 'error', 'message': message}, status=400)
            messages.error(request, message)
            return redirect('accounts:cart')

        with transaction.atomic():
            cart_item = CartItem.objects.select_for_update().get(pk=cart_item.pk)
            cart_item.quantity = models.F('quantity') + 1
            cart_item.save(update_fields=['quantity'])
        cart_item.refresh_from_db(fields=['quantity'])

    if ajax:
        return JsonResponse({
            'status': 'ok',
            'cart_count': _cart_count(customer),
            'product_name': shop_product.name,
            'cart_item_id': cart_item.pk,
            'quantity': cart_item.quantity,
        })

    messages.success(request, f"{shop_product.name} added to cart")
    return redirect('accounts:cart')


def cart_view(request):
    customer, bounce = _require_customer(request)
    if bounce:
        return bounce

    grouped, subtotal = _cart_groups_for_checkout(customer)

    context = {
        'customer': customer,
        'grouped': grouped,
        'items_count': sum(item.quantity for group in grouped for item in group['items']),
        'subtotal': subtotal,
    }
    return render(request, 'accounts/cart.html', context)


@require_POST
def update_cart_item_view(request, pk):
    ajax = is_ajax(request)

    customer, bounce = _require_customer(request)
    if bounce:
        return bounce

    action = request.POST.get('action')
    removed = False
    error_message = None
    with transaction.atomic():
        cart_item = get_object_or_404(
            CartItem.objects.select_for_update().select_related('shop_product'), pk=pk, customer=customer
        )
        if action == 'increase':
            if cart_item.quantity + 1 > cart_item.shop_product.stock:
                error_message = f"Only {cart_item.shop_product.stock} in stock for {cart_item.shop_product.name}"
            else:
                cart_item.quantity = models.F('quantity') + 1
                cart_item.save(update_fields=['quantity'])
                cart_item.refresh_from_db(fields=['quantity'])
        elif action == 'decrease':
            if cart_item.quantity <= 1:
                cart_item.delete()
                removed = True
            else:
                cart_item.quantity = models.F('quantity') - 1
                cart_item.save(update_fields=['quantity'])
                cart_item.refresh_from_db(fields=['quantity'])

    if error_message:
        if ajax:
            return JsonResponse({'status': 'error', 'message': error_message}, status=400)
        messages.error(request, error_message)
        return redirect('accounts:cart')

    if ajax:
        return JsonResponse({
            'status': 'ok',
            'removed': removed,
            'quantity': 0 if removed else cart_item.quantity,
            'cart_count': _cart_count(customer),
        })

    return redirect('accounts:cart')


@require_POST
def remove_cart_item_view(request, pk):
    customer, bounce = _require_customer(request)
    if bounce:
        return bounce
    cart_item = get_object_or_404(CartItem, pk=pk, customer=customer)
    cart_item.delete()
    messages.success(request, "Removed from cart")
    return redirect('accounts:cart')
def _cart_groups_for_checkout(customer):
    items = list(
        CartItem.objects.filter(customer=customer)
        .select_related('shop_product', 'shop_product__product', 'shop_product__shopkeeper')
    )

    today = timezone.localdate()
    for item in items:
        offer = _best_offer_for_product(item.shop_product, today)
        unit_price = offer.apply_to(item.shop_product.price) if offer else item.shop_product.price
        item.unit_price = unit_price
        item.line_total = unit_price * item.quantity
        item.active_offer = offer

    shops = {}
    for item in items:
        shop = item.shop_product.shopkeeper
        shops.setdefault(shop, []).append(item)

    grouped = [
        {
            'shop': shop, 'items': shop_items, 'shop_total': sum(i.line_total for i in shop_items),
            'shop_color': _shop_color(shop.pk),
        }
        for shop, shop_items in shops.items()
    ]
    subtotal = sum(g['shop_total'] for g in grouped)
    return grouped, subtotal


def checkout_view(request):
    customer, bounce = _require_customer(request)
    if bounce:
        return bounce

    grouped, subtotal = _cart_groups_for_checkout(customer)

    if not grouped:
        messages.error(request, "Your cart is empty")
        return redirect('accounts:cart')

    selected_address = customer.addresses.filter(is_selected=True).first()
    delivery_address = selected_address.full_address if selected_address else customer.address
    delivery_latitude = selected_address.latitude if selected_address else customer.latitude
    delivery_longitude = selected_address.longitude if selected_address else customer.longitude

    # Work out fulfillment options per shop: some shops only deliver, some
    # only offer pickup, and some let the customer pick either.
    for group in grouped:
        shop = group['shop']
        can_deliver = bool(shop.delivery_available)
        can_pickup = bool(shop.pickup_available)
        group['can_deliver'] = can_deliver
        group['can_pickup'] = can_pickup
        group['choice_required'] = can_deliver and can_pickup
        group['default_method'] = 'delivery' if can_deliver else 'pickup'

    unfulfillable_shops = [g['shop'].shop_name for g in grouped if not g['can_deliver'] and not g['can_pickup']]
    if unfulfillable_shops:
        messages.error(
            request,
            f"{', '.join(unfulfillable_shops)} isn't accepting delivery or pickup orders right now. "
            f"Please remove those items from your cart."
        )
        return redirect('accounts:cart')

    delivery_only_groups = any(g['can_deliver'] and not g['can_pickup'] for g in grouped)

    if not delivery_address and delivery_only_groups:
        messages.error(request, "Please add a delivery address before checking out, or choose pickup for every shop below")
        return redirect('accounts:manage_addresses')

    if request.method == 'POST':
        # Lock this customer for the whole checkout so a double-submitted
        # POST (double-tap, slow network + retry) can't place the same
        # order twice: a duplicate request blocks here until the first one
        # has fully finished -- including clearing the cart below -- then
        # finds nothing left checked-out-able and safely no-ops instead of
        # creating a second set of orders and deducting stock twice.
        with transaction.atomic():
            Customer.objects.select_for_update().get(pk=customer.pk)

            remaining_shop_product_ids = {item.shop_product.pk for group in grouped for item in group['items']}
            if not CartItem.objects.filter(customer=customer, shop_product_id__in=remaining_shop_product_ids).exists():
                return redirect('accounts:cart')

            out_of_stock = [
                item for group in grouped for item in group['items']
                if item.quantity > item.shop_product.stock
            ]
            if out_of_stock:
                names = ", ".join(item.shop_product.name for item in out_of_stock)
                messages.error(request, f"Not enough stock for: {names}. Please update your cart.")
                return redirect('accounts:cart')

            # Resolve the chosen fulfillment method per shop, falling back to
            # whatever that shop actually supports.
            for group in grouped:
                shop = group['shop']
                method = request.POST.get(f"fulfillment_{shop.pk}", group['default_method'])
                if method == 'delivery' and not group['can_deliver']:
                    method = 'pickup'
                elif method == 'pickup' and not group['can_pickup']:
                    method = 'delivery'
                group['chosen_method'] = method

            needs_address = any(g['chosen_method'] == 'delivery' for g in grouped)
            if needs_address and not delivery_address:
                messages.error(request, "Please add a delivery address, or switch every shop to pickup")
                return redirect('accounts:manage_addresses')

            created_orders = []
            for group in grouped:
                is_pickup = group['chosen_method'] == 'pickup'
                shop_product_ids = [item.shop_product.pk for item in group['items']]

                try:
                    with transaction.atomic():
                        # Lock this shop's row and hand out the next order number in
                        # its own sequence (1, 2, 3...), independent of every other
                        # shop.
                        shop = Shopkeeper.objects.select_for_update().get(pk=group['shop'].pk)

                        # Re-check stock under lock, right here at the moment of
                        # order creation -- closes the race where two customers
                        # checking out around the same time could otherwise both
                        # "win" the last unit past the unlocked pre-check above.
                        locked_stock = dict(
                            ShopProduct.objects.select_for_update()
                            .filter(pk__in=shop_product_ids)
                            .values_list('pk', 'stock')
                        )
                        shortfalls = [
                            item for item in group['items']
                            if item.quantity > locked_stock.get(item.shop_product.pk, 0)
                        ]
                        if shortfalls:
                            names = ", ".join(item.shop_product.name for item in shortfalls)
                            messages.error(
                                request,
                                f"Sorry, {names} sold out at {group['shop'].shop_name} just now -- "
                                f"that shop's order wasn't placed. Please review your cart."
                            )
                            continue

                        shop.last_order_number += 1
                        shop.save(update_fields=['last_order_number'])
                        next_number = shop.last_order_number

                        order = Order.objects.create(
                            customer=customer,
                            shopkeeper=group['shop'],
                            shop_order_number=next_number,
                            fulfillment_method='pickup' if is_pickup else 'delivery',
                            delivery_address='' if is_pickup else delivery_address,
                            delivery_latitude=None if is_pickup else delivery_latitude,
                            delivery_longitude=None if is_pickup else delivery_longitude,
                            payment_method='cod',
                            total_amount=group['shop_total'],
                        )
                        for item in group['items']:
                            # Stock is deducted here, the moment the customer places
                            # the order -- not when the shopkeeper later confirms it.
                            # OrderItem.product is the shared catalogue item, not
                            # this shop's listing of it.
                            OrderItem.objects.create(
                                order=order,
                                product=item.shop_product.product,
                                product_name=item.shop_product.name,
                                unit_price=item.unit_price,
                                quantity=item.quantity,
                            )
                        _deduct_order_items(order, group['shop'])
                except InsufficientStockError:
                    # Shouldn't happen -- the lock+recheck above already
                    # guarantees enough stock -- but if it ever does, roll back
                    # rather than record a sale for stock that was never
                    # actually deducted.
                    messages.error(
                        request,
                        f"Sorry, {group['shop'].shop_name}'s order couldn't be completed due to a stock "
                        f"issue. Please review your cart."
                    )
                    continue

                created_orders.append(order.pk)
                # Only clear this shop's items -- a skipped shop (shortfall
                # above) keeps its items in the cart for the customer to review.
                CartItem.objects.filter(customer=customer, shop_product_id__in=shop_product_ids).delete()

                Notification.notify_customer(
                    customer, 'order_placed',
                    "Order placed",
                    f"Your order #{order.shop_order_number} from {group['shop'].shop_name} has been placed.",
                    order=order,
                    context={'order_number': order.shop_order_number, 'shop_name': group['shop'].shop_name},
                )
                Notification.notify_shopkeeper(
                    group['shop'], 'new_order',
                    "New order received",
                    f"New order #{order.shop_order_number} from {customer.name} — ₹{group['shop_total']}.",
                    order=order,
                    context={
                        'order_number': order.shop_order_number,
                        'customer_name': customer.name,
                        # str(): context is a JSONField and Decimal isn't
                        # JSON-serializable.
                        'amount': str(group['shop_total']),
                    },
                )

            if not created_orders:
                return redirect('accounts:cart')

            request.session['last_order_ids'] = created_orders
            return redirect('accounts:order_success')

    context = {
        'customer': customer,
        'grouped': grouped,
        'subtotal': subtotal,
        'delivery_address': delivery_address,
    }
    return render(request, 'accounts/checkout.html', context)
