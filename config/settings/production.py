"""Production settings -- opt in explicitly with
DJANGO_SETTINGS_MODULE=config.settings.production (manage.py,
config/wsgi.py, and config/asgi.py all default to config.settings.dev
instead, and only use this if that environment variable is actually
set -- a production deploy must always be a deliberate choice, never
what happens to run if someone forgets to configure it).

This layers the hardening `manage.py check --deploy` asks for on top of
base.py: forces DEBUG off, enforces HTTPS, locks cookies to HTTPS-only,
and (once explicitly opted into below) HSTS -- then fails startup
loudly if ALLOWED_HOSTS/CSRF_TRUSTED_ORIGINS/SECRET_KEY/database/email
credentials were left unset or at obviously-insecure defaults, rather
than silently booting a broken or insecure production deployment.

Verify with:  DJANGO_SETTINGS_MODULE=config.settings.production python manage.py check --deploy
"""
import os

from .base import *  # noqa: F401,F403
from .base import ALLOWED_HOSTS, CSRF_TRUSTED_ORIGINS, DATABASES, EMAIL_HOST_USER, EMAIL_HOST_PASSWORD, SECRET_KEY

from apps.common.deploy_checks import (
    check_secret_key, check_allowed_hosts, check_csrf_trusted_origins,
    check_database_credentials, check_email_credentials,
)

DEBUG = False

# --- HTTPS enforcement ---
# Redirects every plain-HTTP request to HTTPS. Safe to leave on by
# default for a real deployment; disable only if TLS termination
# already happens somewhere upstream (a load balancer that redirects
# on its own), to avoid a double redirect.
SECURE_SSL_REDIRECT = os.getenv('DJANGO_SECURE_SSL_REDIRECT', 'True').lower() == 'true'

# If a reverse proxy (nginx, a load balancer, ...) terminates TLS and
# forwards plain HTTP internally, Django has no other way to tell the
# original request was actually HTTPS -- it would see every request as
# HTTP and redirect-loop forever against SECURE_SSL_REDIRECT above. Only
# trust the X-Forwarded-Proto header when DJANGO_BEHIND_PROXY is
# explicitly set: trusting it unconditionally would let a client set
# that header directly and talk Django into thinking a plain HTTP
# request was HTTPS, bypassing the redirect and the secure-cookie
# enforcement below entirely.
if os.getenv('DJANGO_BEHIND_PROXY', 'False').lower() == 'true':
    SECURE_PROXY_SSL_HEADER = ('HTTP_X_FORWARDED_PROTO', 'https')

# --- Secure cookies ---
# Session/CSRF cookies are only ever sent back to the browser over
# HTTPS. Only meaningful -- and not actively self-defeating -- once
# SECURE_SSL_REDIRECT above is confirmed actually working; a broken
# HTTPS setup combined with these would make the site un-loginable
# rather than insecure.
SESSION_COOKIE_SECURE = True
CSRF_COOKIE_SECURE = True

# --- HSTS: left OFF until deliberately turned on ---
# HSTS tells the *browser* to refuse plain HTTP to this host for the
# next SECURE_HSTS_SECONDS -- even if the visitor types http:// or
# follows an old http:// link -- which is a much stronger guarantee
# than the server-side redirect above. That strength is exactly why
# turning it on before HTTPS is fully, reliably working is dangerous: a
# browser that has already cached a broken HSTS policy will refuse to
# connect at all until it expires, with no way for that visitor to
# override it and no way for you to reach them to explain. Do not set
# DJANGO_SECURE_HSTS_SECONDS to a nonzero value as part of a first
# deploy -- only raise it after confirming HTTPS (and
# SECURE_SSL_REDIRECT above) genuinely works end-to-end in this
# environment. A common ramp-up is a short value first (e.g. 300 =
# 5 minutes), confirming nothing broke, then raising it toward the
# commonly-recommended 31536000 (1 year) and only then adding
# includeSubDomains/preload.
SECURE_HSTS_SECONDS = int(os.getenv('DJANGO_SECURE_HSTS_SECONDS', '0'))
SECURE_HSTS_INCLUDE_SUBDOMAINS = os.getenv('DJANGO_SECURE_HSTS_INCLUDE_SUBDOMAINS', 'False').lower() == 'true'
SECURE_HSTS_PRELOAD = os.getenv('DJANGO_SECURE_HSTS_PRELOAD', 'False').lower() == 'true'

# --- Don't let browsers guess a file's type from its content ---
# Matters most for user-uploaded media (shop/product photos, validated
# on upload -- see apps.common.validators.validate_image_upload): without
# this, a browser could decide an uploaded file "looks like" HTML/JS and
# run it instead of treating it as an image, regardless of what
# Content-Type Django actually sent. The rest of "secure media storage"
# is an infrastructure concern, not a Django setting -- see the
# Deployment notes in README.md (serve MEDIA_ROOT from the web server,
# not Django, with execute permission denied on that directory).
SECURE_CONTENT_TYPE_NOSNIFF = True

# --- Require TLS to PostgreSQL too, not just to the browser ---
# Set DB_SSL_REQUIRE=False only for an unusual setup where the database
# is reachable exclusively over a connection that's already private
# end-to-end (e.g. a Unix socket, or a VPC link Django never leaves).
if os.getenv('DB_SSL_REQUIRE', 'True').lower() == 'true':
    DATABASES['default'].setdefault('OPTIONS', {})['sslmode'] = 'require'

# --- Fail loudly on insecure/missing production configuration, rather
# than silently booting with it --------------------------------------
# The actual validation logic lives in apps.common.deploy_checks (as
# plain functions, unit-tested there) rather than inline here, since a
# settings module itself can't be cleanly unit-tested -- see that
# module's own docstring.
for _error in (
    check_secret_key(SECRET_KEY),
    check_allowed_hosts(ALLOWED_HOSTS),
    check_csrf_trusted_origins(CSRF_TRUSTED_ORIGINS),
    check_database_credentials(DATABASES['default']['USER'], DATABASES['default']['PASSWORD']),
    check_email_credentials(EMAIL_HOST_USER, EMAIL_HOST_PASSWORD),
):
    if _error:
        raise RuntimeError(_error)
del _error
