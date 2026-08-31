"""Settings shared by every environment (local development and
production alike). Never imported directly -- `DJANGO_SETTINGS_MODULE`
always points at one of the two environment-specific modules that build
on this: `config.settings.dev` (the default -- see manage.py/wsgi.py/
asgi.py) or `config.settings.production` (opt-in only, never the
default, since a production deploy must always be a deliberate choice).
See production.py for the deployment-hardening this deliberately leaves
out (HTTPS enforcement, secure cookies, HSTS, ...) -- none of that
belongs here since it would break plain-HTTP local development.
"""
from pathlib import Path
import os

from dotenv import load_dotenv

# Build paths inside the project like this: BASE_DIR / 'subdir'.
# Three parents up from this file (config/settings/base.py -> config/settings/
# -> config/ -> project root), not two -- settings.py used to live directly
# under config/ before it became this package.
BASE_DIR = Path(__file__).resolve().parent.parent.parent

# Load environment variables from .env in the project root.
load_dotenv(BASE_DIR / '.env', override=True)

SECRET_KEY = os.getenv('DJANGO_SECRET_KEY')
if not SECRET_KEY:
    raise RuntimeError('DJANGO_SECRET_KEY is not set. Create a .env file in the project root.')

DEBUG = os.getenv('DJANGO_DEBUG', 'False').lower() == 'true'

ALLOWED_HOSTS = [
    host.strip()
    for host in os.getenv('DJANGO_ALLOWED_HOSTS', '127.0.0.1,localhost').split(',')
    if host.strip()
]

# Full origins (scheme + host, e.g. "https://example.com"), required for
# cross-origin POSTs to be accepted -- matters once the app is served
# over HTTPS behind a real domain. Empty is fine for local HTTP dev;
# production.py requires this to actually be set.
CSRF_TRUSTED_ORIGINS = [
    origin.strip()
    for origin in os.getenv('DJANGO_CSRF_TRUSTED_ORIGINS', '').split(',')
    if origin.strip()
]

INSTALLED_APPS = [
    'django.contrib.admin',
    'django.contrib.auth',
    'django.contrib.contenttypes',
    'django.contrib.sessions',
    'django.contrib.messages',
    'django.contrib.staticfiles',

    'apps.users',
    'apps.geography',
    'apps.accounts',
    'apps.shops',
    'apps.products',
    'apps.analytics',
]

# Our own User model (mobile-number login), not django.contrib.auth's
# default -- see apps/users/models.py. Must be set before the first
# migrate; changing it later requires a full migration/database reset,
# which is why this was done now rather than after real users existed.
AUTH_USER_MODEL = 'users.User'

MIDDLEWARE = [
    'django.middleware.security.SecurityMiddleware',
    'apps.common.middleware.NoCacheStaticFilesMiddleware',
    'django.contrib.sessions.middleware.SessionMiddleware',
    'django.middleware.locale.LocaleMiddleware',
    'django.middleware.common.CommonMiddleware',
    'django.middleware.csrf.CsrfViewMiddleware',
    'django.contrib.auth.middleware.AuthenticationMiddleware',
    'django.contrib.messages.middleware.MessageMiddleware',
    'django.middleware.clickjacking.XFrameOptionsMiddleware',
]

ROOT_URLCONF = 'config.urls'

TEMPLATES = [
    {
        'BACKEND': 'django.template.backends.django.DjangoTemplates',
        'DIRS': [BASE_DIR / 'templates'],
        'APP_DIRS': True,
        'OPTIONS': {
            'context_processors': [
                'django.template.context_processors.request',
                'django.contrib.auth.context_processors.auth',
                'django.contrib.messages.context_processors.messages',
                'django.template.context_processors.i18n',
                'apps.accounts.context_processors.notification_counts',
            ],
        },
    },
]

WSGI_APPLICATION = 'config.wsgi.application'
ASGI_APPLICATION = 'config.asgi.application'

DATABASES = {
    'default': {
        'ENGINE': 'django.db.backends.postgresql',
        'NAME': os.getenv('DB_NAME', 'graminstock'),
        'USER': os.getenv('DB_USER'),
        'PASSWORD': os.getenv('DB_PASSWORD'),
        'HOST': os.getenv('DB_HOST', 'localhost'),
        'PORT': os.getenv('DB_PORT', '5432'),
    }
}

AUTH_PASSWORD_VALIDATORS = [
    {'NAME': 'django.contrib.auth.password_validation.UserAttributeSimilarityValidator'},
    {'NAME': 'django.contrib.auth.password_validation.MinimumLengthValidator'},
    {'NAME': 'django.contrib.auth.password_validation.CommonPasswordValidator'},
    {'NAME': 'django.contrib.auth.password_validation.NumericPasswordValidator'},
]

LANGUAGE_CODE = 'en-us'
TIME_ZONE = 'Asia/Kolkata'
USE_I18N = True
USE_TZ = True

LANGUAGES = [
    ('en', 'English'),
    ('hi', 'हिन्दी'),
    ('ta', 'தமிழ்'),
    ('te', 'తెలుగు'),
]

LOCALE_PATHS = [BASE_DIR / 'apps' / 'locale']

STATIC_URL = 'static/'
# App icons (logo, category images) live in their own folder so where they're
# stored on disk can be moved via .env without touching any template -- they
# still resolve to the same {% static 'images/...' %} URLs either way.
ICONS_DIR = os.getenv('ICONS_DIR', str(BASE_DIR / 'icons'))
STATICFILES_DIRS = [
    BASE_DIR / 'static',
    ('images', ICONS_DIR),
]
STATIC_ROOT = BASE_DIR / 'staticfiles'

MEDIA_URL = 'media/'
MEDIA_ROOT = BASE_DIR / 'media'

DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'

EMAIL_BACKEND = os.getenv('EMAIL_BACKEND', 'django.core.mail.backends.smtp.EmailBackend')
EMAIL_HOST = os.getenv('EMAIL_HOST', 'smtp.gmail.com')
EMAIL_PORT = int(os.getenv('EMAIL_PORT', '587'))
EMAIL_USE_TLS = os.getenv('EMAIL_USE_TLS', 'True').lower() == 'true'
EMAIL_HOST_USER = os.getenv('EMAIL_HOST_USER')
EMAIL_HOST_PASSWORD = os.getenv('EMAIL_HOST_PASSWORD')
DEFAULT_FROM_EMAIL = os.getenv('DEFAULT_FROM_EMAIL', EMAIL_HOST_USER)
