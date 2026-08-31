from django.db import transaction
from django.shortcuts import render, redirect, get_object_or_404
from django.contrib import messages
from django.http import JsonResponse
from django.utils import timezone
from django.utils.translation import gettext as _
from django.views.decorators.http import require_POST

from apps.accounts.models import Address
from apps.accounts.forms import AddressForm
from apps.common.validators import parse_lat_lng
from ._shared import _require_customer

# --- LOCATION FIELD DUPLICATION ---------------------------------------
# Customer.address/latitude/longitude duplicate data that also lives on
# whichever Address row has is_selected=True. This was flagged as
# redundant, and staying that way is a deliberate call, not an oversight
# -- see _set_selected_address, the single place that keeps the two in
# sync, and this trade-off:
#
#   Address is the real source (a customer picks/edits it explicitly).
#   Customer's copy exists because several read-heavy paths -- nearby-
#   shops search and distance sorting (apps.accounts.views.browse),
#   checkout's delivery-address fallback (apps.accounts.views.cart),
#   product distance (apps.products.views) -- read it directly off a
#   Customer object already in memory, with no extra query, on every
#   request. Reading through customer.addresses.get(is_selected=True)
#   instead would add a lookup (or require auditing every call site for
#   select_related/prefetch) to what are currently zero-extra-query
#   reads. The review's own suggested fix explicitly allows this:
#   "Keep the duplicated customer columns only if there is a documented
#   performance ... reason" -- this is that documentation.
#
#   Full elimination also isn't just a rename: not every Customer has an
#   Address row. Signup (apps.accounts.views.auth) and this module's own
#   update_location_view (when reverse-geocoding comes back empty) both
#   write bare Customer coordinates with no Address to match, and
#   Address.full_address isn't nullable -- there's currently no way to
#   represent "coordinates but no address text" as an Address row at
#   all. Removing the Customer columns would need that modeled first
#   (or a backfill decision for existing address-less customers), which
#   is real migration/data work, not a mechanical refactor.
#
# What *is* fixed: the actual risk the duplication creates -- the two
# copies drifting apart if one write succeeds and the other doesn't --
# is closed by _set_selected_address doing both writes in one
# transaction (see its own docstring).


def location_permission_view(request):
    return render(request, 'accounts/location_permission.html')

def save_location_view(request):
    if request.method == 'POST':
        request.session['latitude'] = request.POST.get('latitude')
        request.session['longitude'] = request.POST.get('longitude')
        request.session['address'] = request.POST.get('address')
    return redirect('accounts:signup')
def update_location_view(request):
    """Called via AJAX by home.html's own silent background auto-detect
    (detectAndSetLocation) -- the first time a customer lands on home
    without a location on file, and again whenever they tap "use my
    current location" there."""
    if request.method != 'POST' or not request.user.is_authenticated or not hasattr(request.user, 'customer'):
        return JsonResponse({'status': 'error'}, status=400)

    customer = request.user.customer
    latitude, longitude = parse_lat_lng(request.POST.get('latitude'), request.POST.get('longitude'))
    full_address = request.POST.get('address', '').strip()

    if full_address:
        # A real, reverse-geocoded address -- save it as a proper saved
        # address too, not just bare Customer fields, the same way the
        # "Use current location" button on the addresses page
        # (use_current_location_view) already does, so it actually shows
        # up in the customer's own address list afterward instead of
        # only silently backing the map/nearby-shops distance
        # calculation.
        address = _get_or_create_address(customer, full_address, latitude, longitude)
        _set_selected_address(customer, address)
    else:
        # Reverse-geocoding came back empty (best-effort -- see this
        # view's caller) -- still save the coordinates we do have,
        # rather than a saved-address entry with nothing to show as its
        # address text.
        customer.latitude, customer.longitude = latitude, longitude
        customer.location_updated_at = timezone.now()
        customer.save(update_fields=['latitude', 'longitude', 'location_updated_at'])

    return JsonResponse({'status': 'ok'})
def _set_selected_address(customer, address):
    """Mark one address as selected for a customer and sync it onto the
    Customer record -- the two are a source (Address) and a denormalized
    cache of it (Customer.address/latitude/longitude), kept for the
    read-heavy paths (nearby-shops search, distance sorting) that would
    otherwise need a join/lookup on every request; see the module-level
    note above LOCATION FIELD DUPLICATION for why they aren't unified.
    """
    # Atomic so concurrent calls for the same customer serialize instead
    # of interleaving -- the .update() below takes row locks on this
    # customer's addresses that a concurrent call blocks on until this
    # transaction commits, guaranteeing exactly one ends up selected --
    # and so the Customer sync below can never commit out of step with
    # the Address change that triggered it (a crash between two separate
    # transactions here would leave the exact duplicate-source drift
    # this cache exists despite: Address says one thing, Customer still
    # says another).
    with transaction.atomic():
        Address.objects.filter(customer=customer).update(is_selected=False)
        address.is_selected = True
        address.save(update_fields=['is_selected'])

        customer.address = address.full_address
        customer.latitude = address.latitude
        customer.longitude = address.longitude
        customer.location_updated_at = timezone.now()
        customer.save(update_fields=['address', 'latitude', 'longitude', 'location_updated_at'])


def _get_or_create_address(customer, full_address, latitude, longitude):
    """Reuse this customer's own existing address if its text matches
    exactly (case-insensitive -- reverse-geocoding the same real spot can
    come back with different capitalization/whitespace between calls),
    instead of creating a fresh duplicate every time "use current
    location" resolves to somewhere already saved -- both
    update_location_view and use_current_location_view hit this on every
    tap, not just the first."""
    existing = customer.addresses.filter(full_address__iexact=full_address).first()
    if existing:
        if existing.latitude != latitude or existing.longitude != longitude:
            existing.latitude = latitude
            existing.longitude = longitude
            existing.save(update_fields=['latitude', 'longitude'])
        return existing
    return Address.objects.create(
        customer=customer, label='other', full_address=full_address,
        latitude=latitude, longitude=longitude,
    )


def manage_addresses_view(request):
    customer, bounce = _require_customer(request)
    if bounce:
        return bounce

    addresses = customer.addresses.all()

    js_messages = {
        'detecting': _('Detecting location...'),
        'noGeoSupport': _('Location not supported on this browser'),
        'detectFailed': _('Could not detect address. Try again.'),
        'accessDenied': _('Location access denied.'),
        'useCurrentLocation': _('Use current location'),
        'locationImprecise': _('Your location was not precise enough to save. Try again, or enter your address by hand.'),
    }
    context = {
        'customer': customer,
        'addresses': addresses,
        'js_messages': js_messages,
    }
    return render(request, 'accounts/addresses.html', context)


def use_current_location_view(request):
    """Called via AJAX after the browser's geolocation + reverse-geocode succeeds."""
    if request.method != 'POST' or not request.user.is_authenticated or not hasattr(request.user, 'customer'):
        return JsonResponse({'status': 'error'}, status=400)

    customer = request.user.customer

    latitude, longitude = parse_lat_lng(request.POST.get('latitude'), request.POST.get('longitude'))
    full_address = request.POST.get('address', '').strip()

    if not full_address:
        return JsonResponse({'status': 'error', 'message': 'Could not detect address'}, status=400)

    address = _get_or_create_address(customer, full_address, latitude, longitude)
    _set_selected_address(customer, address)

    return JsonResponse({'status': 'ok', 'address': full_address})


@require_POST
def add_address_view(request):
    customer, bounce = _require_customer(request)
    if bounce:
        return bounce

    form = AddressForm(request.POST)
    if not form.is_valid():
        messages.error(request, next(iter(form.errors.values()))[0])
        return redirect('accounts:manage_addresses')

    address = form.save(commit=False)
    address.customer = customer
    address.save()
    _set_selected_address(customer, address)
    messages.success(request, "Address added")
    return redirect('accounts:manage_addresses')
def edit_address_view(request, pk):
    customer, bounce = _require_customer(request)
    if bounce:
        return bounce

    address = get_object_or_404(Address, pk=pk, customer=customer)

    if request.method == 'POST':
        form = AddressForm(request.POST, instance=address)
        if not form.is_valid():
            messages.error(request, next(iter(form.errors.values()))[0])
            return redirect('accounts:edit_address', pk=address.pk)

        form.save()

        if address.is_selected:
            _set_selected_address(customer, address)

        messages.success(request, "Address updated")
        return redirect('accounts:manage_addresses')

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
    return redirect('accounts:manage_addresses')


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

    return redirect('accounts:manage_addresses')
