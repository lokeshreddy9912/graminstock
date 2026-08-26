from django.conf import settings
from django.shortcuts import render, redirect
from django.contrib import messages
from django.views.decorators.cache import never_cache
from django.utils import translation

from apps.common.otp_utils import issue_otp, bump_otp_attempts, verify_and_consume_otp, clear_otp
from apps.common.validators import is_valid_mobile_number, is_valid_email, is_valid_password
from apps.accounts.models import Customer, Notification
from ._shared import _get_session_customer


def landing_view(request):
    """
    Entry point ('/'). Lets a visitor pick Customer or Shopkeeper.
    The chosen link (login) itself decides whether to show the login
    form or skip straight to home/dashboard for a returning, already
    logged-in user.
    """
    return render(request, 'landing/landing.html')

@never_cache
def splash(request):
    return render(request, "splash/splash.html")


LANGUAGE_CHOICES = {
    'en': 'English',
    'te': 'తెలుగు',
    'hi': 'हिन्दी',
    'ta': 'தமிழ்',
}


def select_language_view(request):
    if request.method == 'POST':
        language = request.POST.get('language')
        next_url = request.POST.get('next') or 'landing'
        response = redirect(next_url)
        if language in LANGUAGE_CHOICES:
            translation.activate(language)
            response.set_cookie(
                settings.LANGUAGE_COOKIE_NAME,
                language,
                max_age=settings.LANGUAGE_COOKIE_AGE,
                path=settings.LANGUAGE_COOKIE_PATH,
                domain=settings.LANGUAGE_COOKIE_DOMAIN,
                secure=settings.LANGUAGE_COOKIE_SECURE,
                httponly=settings.LANGUAGE_COOKIE_HTTPONLY,
                samesite=settings.LANGUAGE_COOKIE_SAMESITE,
            )
        return response

    # If the person came here on purpose (e.g. "Change Language" from their
    # profile), always show the picker regardless of login state.
    next_url = request.GET.get('next')
    if next_url:
        return render(request, 'accounts/select_language.html', {
            'languages': LANGUAGE_CHOICES,
            'next': next_url,
        })

    # Otherwise, this is the first-run splash flow -> don't ask for
    # language if already logged in, but if BOTH a customer and a
    # shopkeeper are logged in on this browser, ask which role to
    # continue as instead of silently picking one.
    is_customer = bool(request.session.get('customer_id'))
    is_shopkeeper = bool(request.session.get('shopkeeper_id'))

    if is_customer and is_shopkeeper:
        return redirect('landing')
    if is_customer:
        return redirect('home')
    if is_shopkeeper:
        return redirect('shopkeeper_dashboard')
    # Shown once per app open: right after the splash logo, before landing.
    return render(request, 'accounts/select_language.html', {
        'languages': LANGUAGE_CHOICES,
        'next': request.GET.get('next', ''),
    })

def signup_view(request):

    if request.method == 'POST':
        name = request.POST.get('name', '').strip()
        mobile_number = request.POST.get('mobile_number', '').strip()
        email = request.POST.get('email', '').strip()
        password = request.POST.get('password', '')
        confirm_password = request.POST.get('confirm_password', '')
        latitude = request.POST.get('latitude') or None
        longitude = request.POST.get('longitude') or None
        address = request.POST.get('address', '').strip()

        # Name check
        if len(name) < 3:
            messages.error(request, "Please enter a valid name")
            return redirect('signup')

        # Mobile number: exactly 10 digits (Indian format)
        if not is_valid_mobile_number(mobile_number):
            messages.error(request, "Enter a valid 10-digit mobile number")
            return redirect('signup')

        # Email format
        if not is_valid_email(email):
            messages.error(request, "Enter a valid email address")
            return redirect('signup')

        # Password strength: min 6 chars, at least 1 letter and 1 number
        if not is_valid_password(password):
            messages.error(request, "Password must be at least 6 characters and include a letter and a number")
            return redirect('signup')

        if password != confirm_password:
            messages.error(request, "Passwords do not match")
            return redirect('signup')

        if Customer.objects.filter(mobile_number=mobile_number).exists():
            messages.error(request, "Mobile number already registered")
            return redirect('signup')

        if Customer.objects.filter(email__iexact=email).exists():
            messages.error(request, "Email already registered")
            return redirect('signup')

        customer = Customer(name=name, mobile_number=mobile_number, email=email,latitude=latitude, longitude=longitude, address=address)
        customer.set_password(password)
        customer.save()

        Notification.notify_customer(
            customer, 'welcome',
            "Welcome to GraminStock!",
            "Browse shops near you and start ordering fresh groceries, tools, and more.",
            context={},
        )

        messages.success(request, "Account created successfully. Please log in.")
        return redirect('login')

    return render(request, 'accounts/signup.html')

def login_view(request):
    # Already logged in (returning visit) -> skip login, go straight home.
    if request.session.get('customer_id'):
        return redirect('home')


    if request.method == 'POST':
        mobile_number = request.POST.get('mobile_number')
        password = request.POST.get('password')

        try:
            customer = Customer.objects.get(mobile_number=mobile_number)
        except Customer.DoesNotExist:
            messages.error(request, "Invalid mobile number or password")
            return redirect('login')

        if customer.check_password(password):
            # Rotate the session key on login to prevent session fixation,
            # without flushing session data -- a shopkeeper may be logged
            # in in the same browser (different tab) and shouldn't get
            # logged out just because a customer logs in here.
            request.session.cycle_key()
            request.session['customer_id'] = customer.id
            return redirect('home')
        else:
            messages.error(request, "Invalid mobile number or password")
            return redirect('login')

    return render(request, 'accounts/login.html')
def _issue_password_reset_otp(customer):
    issue_otp(
        customer,
        subject="Your GraminStock password reset OTP",
        message="Your OTP to reset your GraminStock password is {otp}. It expires in 10 minutes.",
    )


def forgot_password_view(request):
    """Step 1: customer enters their registered email. An OTP is
    generated and emailed to them automatically.

    If this is reached while already logged in (e.g. from the
    profile / change-password page), only that logged-in customer's
    own email is accepted -- typing in a different (even if valid)
    registered email is rejected as invalid."""
    logged_in_customer_id = request.session.get('customer_id')

    if request.method == 'POST':
        email = request.POST.get('email', '').strip()

        # .first() rather than .get(): email uniqueness is enforced
        # case-insensitively at signup/edit now, but this stays tolerant of
        # any case-variant duplicates that predate that check.
        customer = Customer.objects.filter(email__iexact=email).first()
        if not customer:
            messages.error(request, "Invalid email address")
            return redirect('forgot_password')

        if logged_in_customer_id and customer.id != logged_in_customer_id:
            messages.error(request, "Invalid email address")
            return redirect('forgot_password')

        _issue_password_reset_otp(customer)

        request.session['reset_customer_id'] = customer.id
        request.session.pop('reset_otp_attempts', None)
        messages.success(request, "An OTP has been sent to your email address.")
        return redirect('verify_otp')

    return render(request, 'accounts/forgot_password.html')


MAX_OTP_ATTEMPTS = 5


def verify_otp_view(request):
    """Step 2: customer enters the OTP that was emailed to them."""
    customer_id = request.session.get('reset_customer_id')
    if not customer_id:
        messages.error(request, "Please enter your email address first")
        return redirect('forgot_password')

    try:
        customer = Customer.objects.get(id=customer_id)
    except Customer.DoesNotExist:
        request.session.pop('reset_customer_id', None)
        return redirect('forgot_password')

    if request.method == 'POST':
        entered_otp = request.POST.get('otp', '').strip()

        if bump_otp_attempts(request, 'reset_otp_attempts', MAX_OTP_ATTEMPTS):
            clear_otp(customer)
            request.session.pop('reset_otp_attempts', None)
            messages.error(request, "Too many incorrect attempts. Please request a new OTP.")
            return redirect('forgot_password')

        result = verify_and_consume_otp(customer, entered_otp)
        if result == 'invalid':
            messages.error(request, "Invalid OTP")
            return redirect('verify_otp')
        if result == 'expired':
            messages.error(request, "OTP has expired. Please request a new one.")
            return redirect('forgot_password')

        request.session.pop('reset_otp_attempts', None)
        request.session['reset_otp_verified'] = True
        return redirect('reset_password')

    return render(request, 'accounts/verify_otp.html', {'customer': customer})
def resend_otp_view(request):
    """Resend a fresh OTP to the customer without going back to the email step."""
    customer_id = request.session.get('reset_customer_id')
    if not customer_id:
        messages.error(request, "Please enter your email address first")
        return redirect('forgot_password')

    try:
        customer = Customer.objects.get(id=customer_id)
    except Customer.DoesNotExist:
        request.session.pop('reset_customer_id', None)
        return redirect('forgot_password')

    _issue_password_reset_otp(customer)
    request.session.pop('reset_otp_attempts', None)

    messages.success(request, "A new OTP has been sent to your email address.")
    return redirect('verify_otp')


def reset_password_view(request):
    """Step 3: customer sets a new password, only after OTP verification."""
    customer_id = request.session.get('reset_customer_id')
    otp_verified = request.session.get('reset_otp_verified')

    if not customer_id or not otp_verified:
        messages.error(request, "Please verify your OTP first")
        return redirect('forgot_password')

    try:
        customer = Customer.objects.get(id=customer_id)
    except Customer.DoesNotExist:
        request.session.pop('reset_customer_id', None)
        request.session.pop('reset_otp_verified', None)
        return redirect('forgot_password')

    if request.method == 'POST':
        new_password = request.POST.get('new_password', '')
        confirm_password = request.POST.get('confirm_password', '')

        if not is_valid_password(new_password):
            messages.error(request, "Password must be at least 6 characters and include a letter and a number")
            return redirect('reset_password')

        if new_password != confirm_password:
            messages.error(request, "Passwords do not match")
            return redirect('reset_password')

        customer.set_password(new_password)
        customer.save(update_fields=['password'])

        request.session.pop('reset_customer_id', None)
        request.session.pop('reset_otp_verified', None)

        messages.success(request, "Password reset successfully. Please log in.")
        return redirect('login')

    return render(request, 'accounts/reset_password.html', {'customer': customer})
def logout_view(request):
    # Only clear this role's own key -- don't flush the whole session,
    # or a shopkeeper logged in in the same browser (different tab)
    # would get logged out too.
    request.session.pop('customer_id', None)
    request.session.cycle_key()
    return redirect('landing')


def change_password_view(request):
    customer = _get_session_customer(request)
    if not customer:
        return redirect('login')

    if request.method == 'POST':
        current_password = request.POST.get('current_password', '')
        new_password = request.POST.get('new_password', '')
        confirm_password = request.POST.get('confirm_password', '')

        if not customer.check_password(current_password):
            messages.error(request, "Current password is incorrect")
            return redirect('change_password')

        if not is_valid_password(new_password):
            messages.error(request, "New password must be at least 6 characters and include a letter and a number")
            return redirect('change_password')

        if new_password != confirm_password:
            messages.error(request, "New passwords do not match")
            return redirect('change_password')

        customer.set_password(new_password)
        customer.save(update_fields=['password'])

        return render(request, 'accounts/password_changed.html', {'customer': customer})

    return render(request, 'accounts/change_password.html', {'customer': customer})
