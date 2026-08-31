from django.shortcuts import render, redirect
from django.contrib import messages

from apps.accounts.models import Order
from ._shared import _require_customer, _validate_customer_identity_fields


def profile_view(request):
    customer, bounce = _require_customer(request)
    if bounce:
        return bounce

    # Only offer "switch to shop owner" when this same account also holds
    # a shop-owner profile.
    matching_shopkeeper = getattr(customer.user, 'shopkeeper', None)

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
            return redirect('accounts:edit_profile')

        # email/mobile_number are login identity -- they live on the
        # linked User, not on Customer itself.
        customer.user.email = data.pop('email')
        customer.user.mobile_number = data.pop('mobile_number')
        customer.user.save(update_fields=['email', 'mobile_number'])

        for field, value in data.items():
            setattr(customer, field, value)
        customer.save(update_fields=list(data.keys()))

        messages.success(request, "Profile updated")
        return redirect('accounts:profile')

    return render(request, 'accounts/edit_profile.html', {'customer': customer})
