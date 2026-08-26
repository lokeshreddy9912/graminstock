from django.shortcuts import render, redirect
from django.contrib import messages

from apps.shops.models import Shopkeeper
from apps.common.validators import is_valid_mobile_number, is_valid_email
from apps.accounts.models import Customer, Order
from ._shared import _get_session_customer


def profile_view(request):
    customer = _get_session_customer(request)
    if not customer:
        return redirect('login')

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
    customer = _get_session_customer(request)
    if not customer:
        return redirect('login')

    if request.method == 'POST':
        name = request.POST.get('name', '').strip()
        email = request.POST.get('email', '').strip()
        mobile_number = request.POST.get('mobile_number', '').strip()

        if len(name) < 3:
            messages.error(request, "Please enter a valid name")
            return redirect('edit_profile')

        if not is_valid_email(email):
            messages.error(request, "Enter a valid email address")
            return redirect('edit_profile')

        if Customer.objects.filter(email__iexact=email).exclude(pk=customer.pk).exists():
            messages.error(request, "That email is already in use")
            return redirect('edit_profile')

        if not is_valid_mobile_number(mobile_number):
            messages.error(request, "Enter a valid 10-digit mobile number")
            return redirect('edit_profile')

        if Customer.objects.filter(mobile_number=mobile_number).exclude(pk=customer.pk).exists():
            messages.error(request, "That mobile number is already in use")
            return redirect('edit_profile')

        customer.name = name
        customer.email = email
        customer.mobile_number = mobile_number
        customer.save(update_fields=['name', 'email', 'mobile_number'])

        messages.success(request, "Profile updated")
        return redirect('profile')

    return render(request, 'accounts/edit_profile.html', {'customer': customer})
