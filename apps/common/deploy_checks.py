"""Pure validation functions behind config/settings/production.py's
startup guard rails -- split out here, rather than left as inline
`if`/`raise` statements in the settings module, so each one can be
unit-tested directly with synthetic inputs (see apps.common.tests).

A Django settings module can't cleanly be unit-tested itself: importing
it depends on real environment variables and .env file contents (loaded
via python-dotenv with override=True, so a test can't reliably override
individual values without either editing that file or having none of
its own -- neither of which a test should be doing). These functions
take plain values instead, so the actual validation logic is testable
without any of that.

Each function returns an error message string describing what's wrong
for production, or None if the value given is fine.
"""


def check_secret_key(secret_key):
    if not secret_key or len(secret_key) < 50:
        return (
            'DJANGO_SECRET_KEY must be set to a real, unique, 50+ character secret '
            'for production (this one is missing or too short) -- see .env.example. '
            'Generate one with: python -c "from django.core.management.utils import '
            'get_random_secret_key; print(get_random_secret_key())"'
        )
    return None


def check_allowed_hosts(allowed_hosts):
    if not allowed_hosts or set(allowed_hosts) <= {'127.0.0.1', 'localhost'}:
        return (
            'DJANGO_ALLOWED_HOSTS must be set to the real production hostname(s) -- '
            'the default (127.0.0.1,localhost) is for local development only.'
        )
    return None


def check_csrf_trusted_origins(origins):
    if not origins:
        return (
            'DJANGO_CSRF_TRUSTED_ORIGINS must list the real production origin(s), '
            'e.g. "https://example.com" -- without it, every POST request (login, '
            'checkout, ...) will be rejected once served over HTTPS.'
        )
    return None


def check_database_credentials(db_user, db_password):
    if not (db_user and db_password):
        return 'DB_USER and DB_PASSWORD must be set for production.'
    return None


def check_email_credentials(email_user, email_password):
    if not (email_user and email_password):
        return (
            'EMAIL_HOST_USER and EMAIL_HOST_PASSWORD must be set for production -- '
            'OTP delivery (password reset, for both customers and shopkeepers) '
            'depends on real email actually being configured.'
        )
    return None
