from django.db import transaction
from django.shortcuts import render, redirect, get_object_or_404
from django.contrib import messages
from django.http import JsonResponse
from django.utils import timezone
from django.views.decorators.http import require_POST

from apps.accounts.models import Customer, Address
from ._shared import _require_customer


def location_permission_view(request):
    return render(request, 'accounts/location_permission.html')

def save_location_view(request):
    if request.method == 'POST':
        request.session['latitude'] = request.POST.get('latitude')
        request.session['longitude'] = request.POST.get('longitude')
        request.session['address'] = request.POST.get('address')
    return redirect('signup')
def update_location_view(request):
    if request.method == 'POST' and request.session.get('customer_id'):
        try:
            customer = Customer.objects.get(id=request.session['customer_id'])
            customer.latitude = request.POST.get('latitude') or None
            customer.longitude = request.POST.get('longitude') or None
            customer.address = request.POST.get('address', '').strip()
            customer.location_updated_at = timezone.now()
            customer.save()
            return JsonResponse({'status': 'ok'})
        except Customer.DoesNotExist:
            pass
    return JsonResponse({'status': 'error'}, status=400)
def _set_selected_address(customer, address):
    """Mark one address as selected for a customer and sync it onto the Customer record."""
    # Atomic so concurrent calls for the same customer serialize instead of
    # interleaving -- the .update() below takes row locks on this
    # customer's addresses that a concurrent call blocks on until this
    # transaction commits, guaranteeing exactly one ends up selected.
    with transaction.atomic():
        Address.objects.filter(customer=customer).update(is_selected=False)
        address.is_selected = True
        address.save(update_fields=['is_selected'])

    customer.address = address.full_address
    customer.latitude = address.latitude
    customer.longitude = address.longitude
    customer.location_updated_at = timezone.now()
    customer.save(update_fields=['address', 'latitude', 'longitude', 'location_updated_at'])


def manage_addresses_view(request):
    customer, bounce = _require_customer(request)
    if bounce:
        return bounce

    addresses = customer.addresses.all()

    context = {
        'customer': customer,
        'addresses': addresses,
    }
    return render(request, 'accounts/addresses.html', context)


def use_current_location_view(request):
    """Called via AJAX after the browser's geolocation + reverse-geocode succeeds."""
    if request.method != 'POST' or not request.session.get('customer_id'):
        return JsonResponse({'status': 'error'}, status=400)

    try:
        customer = Customer.objects.get(id=request.session['customer_id'])
    except Customer.DoesNotExist:
        return JsonResponse({'status': 'error'}, status=400)

    latitude = request.POST.get('latitude') or None
    longitude = request.POST.get('longitude') or None
    full_address = request.POST.get('address', '').strip()

    if not full_address:
        return JsonResponse({'status': 'error', 'message': 'Could not detect address'}, status=400)

    address = Address.objects.create(
        customer=customer,
        label='other',
        full_address=full_address,
        latitude=latitude,
        longitude=longitude,
    )
    _set_selected_address(customer, address)

    return JsonResponse({'status': 'ok', 'address': full_address})


@require_POST
def add_address_view(request):
    customer, bounce = _require_customer(request)
    if bounce:
        return bounce

    full_address = request.POST.get('full_address', '').strip()
    label = request.POST.get('label', 'other')
    latitude = request.POST.get('latitude') or None
    longitude = request.POST.get('longitude') or None

    if label not in dict(Address.LABEL_CHOICES):
        label = 'other'

    if not full_address:
        messages.error(request, "Please enter an address")
        return redirect('manage_addresses')

    address = Address.objects.create(
        customer=customer,
        label=label,
        full_address=full_address,
        latitude=latitude,
        longitude=longitude,
    )
    _set_selected_address(customer, address)
    messages.success(request, "Address added")
    return redirect('manage_addresses')
def edit_address_view(request, pk):
    customer, bounce = _require_customer(request)
    if bounce:
        return bounce

    address = get_object_or_404(Address, pk=pk, customer=customer)

    if request.method == 'POST':
        full_address = request.POST.get('full_address', '').strip()
        label = request.POST.get('label', 'other')
        latitude = request.POST.get('latitude') or None
        longitude = request.POST.get('longitude') or None

        if label not in dict(Address.LABEL_CHOICES):
            label = 'other'

        if not full_address:
            messages.error(request, "Please enter an address")
            return redirect('edit_address', pk=address.pk)

        address.full_address = full_address
        address.label = label
        address.latitude = latitude
        address.longitude = longitude
        address.save()

        if address.is_selected:
            _set_selected_address(customer, address)

        messages.success(request, "Address updated")
        return redirect('manage_addresses')

    return render(request, 'accounts/edit_address.html', {'customer': customer, 'address': address})


def delete_address_confirm_view(request, pk):
    customer, bounce = _require_customer(request)
    if bounce:
        return bounce

    address = get_object_or_404(Address, pk=pk, customer=customer)

    return render(request, 'accounts/delete_address_confirm.html', {'customer': customer, 'address': address})


@require_POST
def select_address_view(request, pk):
    customer, bounce = _require_customer(request)
    if bounce:
        return bounce

    address = get_object_or_404(Address, pk=pk, customer=customer)

    _set_selected_address(customer, address)
    return redirect('manage_addresses')


@require_POST
def delete_address_view(request, pk):
    customer, bounce = _require_customer(request)
    if bounce:
        return bounce

    address = get_object_or_404(Address, pk=pk, customer=customer)
    was_selected = address.is_selected
    address.delete()

    if was_selected:
        # Fall back to another saved address (most recently added, per
        # Address's default ordering) instead of leaving the customer with
        # no address at all when they still have others on file.
        fallback = customer.addresses.first()
        if fallback:
            _set_selected_address(customer, fallback)
        else:
            customer.address = ''
            customer.latitude = None
            customer.longitude = None
            customer.save(update_fields=['address', 'latitude', 'longitude'])

    return redirect('manage_addresses')
