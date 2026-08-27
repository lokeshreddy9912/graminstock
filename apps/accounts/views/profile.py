from django.shortcuts import render, redirect
from django.contrib import messages

from apps.shops.models import Shopkeeper
from apps.accounts.models import Order
from ._shared import _require_customer, _validate_customer_identity_fields


def profile_view(request):
    customer, bounce = _require_customer(request)
    if bounce:
        return bounce

    # Only offer "switch to shop owner" when a shopkeeper account is
    # registered against this same phone number -- otherwise the link
    # just dead-ends at a login screen for an account that isn't theirs.
    matching_shopkeeper = Shopkeeper.objects.filter(
        mobile_number=customer.mobile_number
    ).first()

    context = {
        'customer': customer,
        'orders_count': Order.objects.filter(customer=customer).count(),
        'addresses_count': customer.addresses.count(),
        'matching_shopkeeper': matching_shopkeeper,
    }
    return render(request, 'accounts/profile.html', context)


def edit_profile_view(request):
    customer, bounce = _require_customer(request)
    if bounce:
        return bounce

    if request.method == 'POST':
        data, error = _validate_customer_identity_fields(request, customer=customer)
        if error:
            messages.error(request, error)
            return redirect('edit_profile')

        for field, value in data.items():
            setattr(customer, field, value)
        customer.save(update_fields=list(data.keys()))

        messages.success(request, "Profile updated")
        return redirect('profile')

    return render(request, 'accounts/edit_profile.html', {'customer': customer})
