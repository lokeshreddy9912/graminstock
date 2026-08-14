import re
from django.shortcuts import render, redirect
from django.contrib import messages
from django.utils import timezone
from .models import Shopkeeper


def shopkeeper_signup_view(request):
    if request.method == 'POST':
        owner_name = request.POST.get('owner_name', '').strip()
        mobile_number = request.POST.get('mobile_number', '').strip()
        email = request.POST.get('email', '').strip()
        password = request.POST.get('password', '')
        confirm_password = request.POST.get('confirm_password', '')

        shop_name = request.POST.get('shop_name', '').strip()
        house_number = request.POST.get('house_number', '').strip()
        street = request.POST.get('street', '').strip()
        village = request.POST.get('village', '').strip()
        mandal = request.POST.get('mandal', '').strip()
        district = request.POST.get('district', '').strip()
        state = request.POST.get('state', '').strip()
        pincode = request.POST.get('pincode', '').strip()

        opening_time = request.POST.get('opening_time', '')
        closing_time = request.POST.get('closing_time', '')
        delivery_available = request.POST.get('delivery_available') == 'yes'
        delivery_radius_km = request.POST.get('delivery_radius_km', '').strip()

        shop_photo = request.FILES.get('shop_photo')
        shop_logo = request.FILES.get('shop_logo')

        # --- Login identity checks ---
        if len(owner_name) < 3:
            messages.error(request, "Please enter a valid owner name")
            return redirect('shopkeeper_signup')

        if not re.fullmatch(r'[6-9]\d{9}', mobile_number):
            messages.error(request, "Enter a valid 10-digit mobile number")
            return redirect('shopkeeper_signup')

        if not re.fullmatch(r'[^@\s]+@[^@\s]+\.[^@\s]+', email):
            messages.error(request, "Enter a valid email address")
            return redirect('shopkeeper_signup')

        if len(password) < 6 or not re.search(r'[A-Za-z]', password) or not re.search(r'\d', password):
            messages.error(request, "Password must be at least 6 characters and include a letter and a number")
            return redirect('shopkeeper_signup')

        if password != confirm_password:
            messages.error(request, "Passwords do not match")
            return redirect('shopkeeper_signup')

        if Shopkeeper.objects.filter(mobile_number=mobile_number).exists():
            messages.error(request, "Mobile number already registered")
            return redirect('shopkeeper_signup')

        if Shopkeeper.objects.filter(email=email).exists():
            messages.error(request, "Email already registered")
            return redirect('shopkeeper_signup')

        # --- Address checks ---
        if len(shop_name) < 2:
            messages.error(request, "Please enter your shop name")
            return redirect('shopkeeper_signup')

        if not house_number:
            messages.error(request, "Please enter your house/shop number")
            return redirect('shopkeeper_signup')

        if not street:
            messages.error(request, "Please enter your street")
            return redirect('shopkeeper_signup')

        if not village:
            messages.error(request, "Please enter your village")
            return redirect('shopkeeper_signup')

        if not mandal:
            messages.error(request, "Please enter your mandal")
            return redirect('shopkeeper_signup')

        if not district:
            messages.error(request, "Please enter your district")
            return redirect('shopkeeper_signup')

        if not state:
            messages.error(request, "Please enter your state")
            return redirect('shopkeeper_signup')

        if not re.fullmatch(r'\d{6}', pincode):
            messages.error(request, "Enter a valid 6-digit pincode")
            return redirect('shopkeeper_signup')

        # --- Shop details checks ---
        if not opening_time or not closing_time:
            messages.error(request, "Please select your opening and closing time")
            return redirect('shopkeeper_signup')

        if delivery_available:
            if not delivery_radius_km:
                messages.error(request, "Please enter a delivery radius")
                return redirect('shopkeeper_signup')
            try:
                delivery_radius_km = float(delivery_radius_km)
                if delivery_radius_km <= 0:
                    raise ValueError
            except ValueError:
                messages.error(request, "Enter a valid delivery radius")
                return redirect('shopkeeper_signup')
        else:
            delivery_radius_km = None  # not needed when delivery is off

        shopkeeper = Shopkeeper(
            owner_name=owner_name,
            mobile_number=mobile_number,
            email=email,
            shop_name=shop_name,
            house_number=house_number,
            street=street,
            village=village,
            mandal=mandal,
            district=district,
            state=state,
            pincode=pincode,
            opening_time=opening_time,
            closing_time=closing_time,
            delivery_available=delivery_available,
            delivery_radius_km=delivery_radius_km,
            shop_photo=shop_photo,
            shop_logo=shop_logo,
        )
        shopkeeper.set_password(password)
        shopkeeper.save()

        request.session['shopkeeper_id'] = shopkeeper.id
        return redirect('shopkeeper_pending')

    return render(request, 'shops/shopkeeper_signup.html')


def shopkeeper_login_view(request):
    if request.method == 'POST':
        mobile_number = request.POST.get('mobile_number')
        password = request.POST.get('password')

        try:
            shopkeeper = Shopkeeper.objects.get(mobile_number=mobile_number)
        except Shopkeeper.DoesNotExist:
            messages.error(request, "Invalid mobile number or password")
            return redirect('shopkeeper_login')

        if not shopkeeper.check_password(password):
            messages.error(request, "Invalid mobile number or password")
            return redirect('shopkeeper_login')

        request.session['shopkeeper_id'] = shopkeeper.id

        if not shopkeeper.is_approved:
            return redirect('shopkeeper_pending')

        return redirect('shopkeeper_dashboard')

    return render(request, 'shops/shopkeeper_login.html')


def shopkeeper_logout_view(request):
    request.session.flush()
    return redirect('shopkeeper_login')


def shopkeeper_pending_view(request):
    if not request.session.get('shopkeeper_id'):
        return redirect('shopkeeper_login')
    shopkeeper = Shopkeeper.objects.get(id=request.session['shopkeeper_id'])
    if shopkeeper.is_approved:
        return redirect('shopkeeper_dashboard')
    return render(request, 'shops/shopkeeper_pending.html', {'shopkeeper': shopkeeper})


def shopkeeper_dashboard_view(request):
    if not request.session.get('shopkeeper_id'):
        return redirect('shopkeeper_login')

    shopkeeper = Shopkeeper.objects.get(id=request.session['shopkeeper_id'])
    if not shopkeeper.is_approved:
        return redirect('shopkeeper_pending')

    products = shopkeeper.products.all()
    total_products = products.count()
    out_of_stock = products.filter(stock=0).count()
    # low_stock: stock > 0 but at/under threshold (out-of-stock items aren't "low", they're out)
    low_stock = sum(1 for p in products if p.stock > 0 and p.is_low_stock)

    # Shop open/closed status based on opening_time / closing_time
    now_time = timezone.localtime().time()
    if shopkeeper.opening_time <= shopkeeper.closing_time:
        is_open = shopkeeper.opening_time <= now_time <= shopkeeper.closing_time
    else:
        # overnight hours, e.g. 8 PM - 6 AM
        is_open = now_time >= shopkeeper.opening_time or now_time <= shopkeeper.closing_time

    context = {
        'shopkeeper': shopkeeper,
        'total_products': total_products,
        'out_of_stock': out_of_stock,
        'low_stock': low_stock,
        'is_open': is_open,
        'recent_products': products.order_by('-created_at')[:3],
    }
    return render(request, 'shops/shopkeeper_dashboard.html', context)