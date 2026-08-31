"""
WSGI config for config project.

It exposes the WSGI callable as a module-level variable named ``application``.

For more information on this file, see
https://docs.djangoproject.com/en/dev/howto/deployment/wsgi/
"""

import os

from django.core.wsgi import get_wsgi_application

# config.settings.dev unless DJANGO_SETTINGS_MODULE is already set in
# the environment (e.g. to config.settings.production) -- see
# config/settings/dev.py and config/settings/production.py.
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings.dev')

application = get_wsgi_application()
