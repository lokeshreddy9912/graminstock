from django.conf import settings
from django.contrib.auth import authenticate, login, logout
from django.shortcuts import render, redirect
from django.contrib import messages
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST
from django.utils import translation
from django.utils.translation import gettext as _
from django.utils.http import url_has_allowed_host_and_scheme

from apps.common import otp_utils
from apps.common.auth_flows import validate_new_password, find_other_role_account
from apps.common import password_reset_flow, password_change_flow
from apps.common.validators import parse_lat_lng
from apps.accounts.models import Customer, Notification
from apps.users.models import User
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
        next_url = request.POST.get('next') or 'accounts:landing'
        if not url_has_allowed_host_and_scheme(next_url, allowed_hosts={request.get_host()}, require_https=request.is_secure()):
            next_url = 'accounts:landing'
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
    # language if already logged in, but if this account holds BOTH a
    # customer and a shop-owner profile, ask which to continue as instead
    # of silently picking one.
    is_customer = request.user.is_authenticated and request.user.is_customer
    is_shopkeeper = request.user.is_authenticated and request.user.is_shop_owner

    if is_customer and is_shopkeeper:
        return redirect('accounts:landing')
    if is_customer:
        return redirect('accounts:home')
    if is_shopkeeper:
        return redirect('shops:shopkeeper_dashboard')
    # Shown once per app open: right after the splash logo, before landing.
    return render(request, 'accounts/select_language.html', {
        'languages': LANGUAGE_CHOICES,
        'next': request.GET.get('next', ''),
    })

def signup_view(request):

    if request.method == 'POST':
        mobile_number = request.POST.get('mobile_number', '').strip()
        password = request.POST.get('password', '')
        confirm_password = request.POST.get('confirm_password', '')
        # Location is optional but recommended -- came from the browser's
        # own geolocation a step earlier (see save_location_view), but
        # validate it here anyway rather than trusting it unconditionally.
        latitude, longitude = parse_lat_lng(request.POST.get('latitude'), request.POST.get('longitude'))
        address = request.POST.get('address', '').strip()

        # A shop-owner account already registered under this number, who
        # also wants to shop here, joins that same account instead of
        # being blocked as "already registered" -- see
        # find_other_role_account. Its own existing password (not a
        # fresh one) proves it's really them, so the strength check below
        # only ever runs for a genuinely new account.
        existing_user, join_error = find_other_role_account(
            request, mobile_number, password, has_role_attr='is_customer',
            wrong_password_message=(
                "That mobile number already has a Shop Owner account registered. "
                "Enter its password to add a Customer profile to the same account."
            ),
        )
        if join_error:
            messages.error(request, join_error)
            return redirect('accounts:signup')

        # Password strength: min 6 chars, at least 1 letter and 1 number
        if not existing_user and not validate_new_password(
            request, password, confirm_password,
            "Password must be at least 6 characters and include a letter and a number",
        ):
            return redirect('accounts:signup')

        data, error = _validate_customer_identity_fields(request, joining_user=existing_user)
        if error:
            messages.error(request, error)
            return redirect('accounts:signup')

        if existing_user:
            user = existing_user
        else:
            user = User.objects.create_user(
                mobile_number=data['mobile_number'], email=data['email'], password=password,
            )
        customer = Customer.objects.create(
            user=user, name=data['name'], latitude=latitude, longitude=longitude, address=address,
        )

        if existing_user:
            # Not their first time here -- a plain "welcome" notification
            # would be misleading. Same redirect as a brand new signup --
            # if they're already logged in as this account (the common
            # case: adding a customer profile from their shop session),
            # login_view's own already-logged-in shortcut bounces them
            # straight to 'home' from here anyway.
            messages.success(request, "Customer profile added to your account. Please log in.")
            return redirect('accounts:login')

        Notification.notify_customer(
            customer, 'welcome',
            "Welcome to GraminStock!",
            "Browse shops near you and start ordering fresh groceries, tools, and more.",
            context={},
        )

        messages.success(request, "Account created successfully. Please log in.")
        return redirect('accounts:login')

    return render(request, 'accounts/signup.html')

def login_view(request):
    # Already logged in (returning visit) -> skip login, go straight home.
    if request.user.is_authenticated and request.user.is_customer:
        return redirect('accounts:home')

    if request.method == 'POST':
        mobile_number = request.POST.get('mobile_number')
        password = request.POST.get('password')

        user = authenticate(request, username=mobile_number, password=password)
        # A shop-owner-only account (no customer profile) can't log in
        # here even with a correct password -- same "wrong door" wording
        # as an unrecognized number, so this can't be used to test which
        # numbers are registered as customers.
        if user is None or not user.is_customer:
            messages.error(request, "Invalid mobile number or password")
            return redirect('accounts:login')

        # login() rotates the session key itself (session fixation
        # protection) without flushing session data -- a shopkeeper
        # profile on this same account, or a shop-owner logged in in
        # another tab, stays logged in.
        login(request, user)
        # Home itself silently detects and saves the customer's location
        # in the background the first time they land there without one
        # on file (see templates/accounts/home.html's detectAndSetLocation)
        # -- no separate page/step needed here.
        return redirect('accounts:home')

    return render(request, 'accounts/login.html')
def _issue_password_reset_otp(user, request):
    otp_utils.issue_otp(
        user, otp_utils.client_ip(request),
        subject="Your GraminStock password reset OTP",
        message="Your OTP to reset your GraminStock password is {otp}. It expires in 10 minutes.",
    )


def forgot_password_view(request):
    """Step 1: customer enters their registered email. An OTP is
    generated and emailed to them automatically."""
    return password_reset_flow.forgot_password_view(
        request, model=User,
        id_session_key='reset_customer_id',
        forgot_password_url='accounts:forgot_password', verify_otp_url='accounts:verify_otp',
        login_url='accounts:login', template='shared/forgot_password.html',
        issue_otp_fn=_issue_password_reset_otp,
        intro_text=_("Enter the email address linked to your account. We'll let you set a new password."),
    )


def verify_otp_view(request):
    """Step 2: customer enters the OTP that was emailed to them."""
    return password_reset_flow.verify_otp_view(
        request, model=User, id_session_key='reset_customer_id',
        verified_session_key='reset_otp_verified',
        forgot_password_url='accounts:forgot_password', verify_otp_url='accounts:verify_otp',
        resend_otp_url='accounts:resend_otp',
        reset_password_url='accounts:reset_password', template='shared/verify_otp.html',
        context_key='customer',
    )


@require_POST
def resend_otp_view(request):
    """Resend a fresh OTP to the customer without going back to the email
    step. Subject to the same resend cooldown and rate limit as the
    initial request (see apps.common.otp_utils.issue_blocked)."""
    return password_reset_flow.resend_otp_view(
        request, model=User, id_session_key='reset_customer_id',
        forgot_password_url='accounts:forgot_password', verify_otp_url='accounts:verify_otp',
        issue_otp_fn=_issue_password_reset_otp,
    )


def reset_password_view(request):
    """Step 3: customer sets a new password, only after OTP verification."""
    return password_reset_flow.reset_password_view(
        request, model=User, id_session_key='reset_customer_id',
        verified_session_key='reset_otp_verified',
        forgot_password_url='accounts:forgot_password', reset_password_url='accounts:reset_password',
        login_url='accounts:login', template='shared/reset_password.html', context_key='customer',
    )
def logout_view(request):
    # Signs the whole account out, including a shop-owner profile on the
    # same account -- there's only one login/session now, not two
    # independent ones to juggle.
    logout(request)
    return redirect('accounts:landing')


def change_password_view(request):
    customer, bounce = _require_customer(request)
    if bounce:
        return bounce

    return password_change_flow.change_password_view(
        request, instance=customer.user, redirect_url='accounts:change_password',
        back_url='accounts:profile', forgot_password_url='accounts:forgot_password',
        success_text=_("Your GraminStock account password has been updated successfully."),
        template='shared/change_password.html', success_template='shared/password_changed.html',
        context_key='customer',
    )
