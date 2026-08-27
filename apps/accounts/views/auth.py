from django.conf import settings
from django.shortcuts import render, redirect
from django.contrib import messages
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST
from django.utils import translation
from django.utils.http import url_has_allowed_host_and_scheme

from apps.common.otp_utils import issue_otp
from apps.common.auth_flows import validate_new_password
from apps.common import password_reset_flow
from apps.accounts.models import Customer, Notification
from ._shared import _require_customer, _validate_customer_identity_fields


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
        if not url_has_allowed_host_and_scheme(next_url, allowed_hosts={request.get_host()}, require_https=request.is_secure()):
            next_url = 'landing'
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
        password = request.POST.get('password', '')
        confirm_password = request.POST.get('confirm_password', '')
        latitude = request.POST.get('latitude') or None
        longitude = request.POST.get('longitude') or None
        address = request.POST.get('address', '').strip()

        # Password strength: min 6 chars, at least 1 letter and 1 number
        if not validate_new_password(
            request, password, confirm_password,
            "Password must be at least 6 characters and include a letter and a number",
        ):
            return redirect('signup')

        data, error = _validate_customer_identity_fields(request)
        if error:
            messages.error(request, error)
            return redirect('signup')

        customer = Customer(latitude=latitude, longitude=longitude, address=address, **data)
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
    generated and emailed to them automatically."""
    return password_reset_flow.forgot_password_view(
        request, model=Customer, own_session_key='customer_id',
        id_session_key='reset_customer_id', attempts_session_key='reset_otp_attempts',
        forgot_password_url='forgot_password', verify_otp_url='verify_otp',
        template='accounts/forgot_password.html', issue_otp_fn=_issue_password_reset_otp,
    )


def verify_otp_view(request):
    """Step 2: customer enters the OTP that was emailed to them."""
    return password_reset_flow.verify_otp_view(
        request, model=Customer, id_session_key='reset_customer_id',
        attempts_session_key='reset_otp_attempts', verified_session_key='reset_otp_verified',
        forgot_password_url='forgot_password', verify_otp_url='verify_otp',
        reset_password_url='reset_password', template='accounts/verify_otp.html',
        context_key='customer',
    )


@require_POST
def resend_otp_view(request):
    """Resend a fresh OTP to the customer without going back to the email step.

    Shares the same reset_otp_attempts budget as verify_otp_view (and does
    NOT reset it) -- otherwise an attacker could dodge the wrong-guess
    lockout indefinitely by just requesting a fresh OTP between guesses.
    """
    return password_reset_flow.resend_otp_view(
        request, model=Customer, id_session_key='reset_customer_id',
        attempts_session_key='reset_otp_attempts',
        forgot_password_url='forgot_password', verify_otp_url='verify_otp',
        issue_otp_fn=_issue_password_reset_otp,
    )


def reset_password_view(request):
    """Step 3: customer sets a new password, only after OTP verification."""
    return password_reset_flow.reset_password_view(
        request, model=Customer, id_session_key='reset_customer_id',
        verified_session_key='reset_otp_verified',
        forgot_password_url='forgot_password', reset_password_url='reset_password',
        login_url='login', template='accounts/reset_password.html', context_key='customer',
    )
def logout_view(request):
    # Only clear this role's own key -- don't flush the whole session,
    # or a shopkeeper logged in in the same browser (different tab)
    # would get logged out too.
    request.session.pop('customer_id', None)
    request.session.cycle_key()
    return redirect('landing')


def change_password_view(request):
    customer, bounce = _require_customer(request)
    if bounce:
        return bounce

    if request.method == 'POST':
        current_password = request.POST.get('current_password', '')
        new_password = request.POST.get('new_password', '')
        confirm_password = request.POST.get('confirm_password', '')

        if not customer.check_password(current_password):
            messages.error(request, "Current password is incorrect")
            return redirect('change_password')

        if not validate_new_password(
            request, new_password, confirm_password,
            "New password must be at least 6 characters and include a letter and a number",
            mismatch_message="New passwords do not match",
        ):
            return redirect('change_password')

        customer.set_password(new_password)
        customer.save(update_fields=['password'])

        return render(request, 'accounts/password_changed.html', {'customer': customer})

    return render(request, 'accounts/change_password.html', {'customer': customer})
