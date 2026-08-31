"""Local development settings -- the default when DJANGO_SETTINGS_MODULE
isn't set (see manage.py, config/wsgi.py, config/asgi.py).

Deliberately just base.py, unchanged: base.py already reads DEBUG,
ALLOWED_HOSTS, etc. from .env with dev-safe defaults (DEBUG defaults to
False even here -- set DJANGO_DEBUG=True in .env for local work), so
there's nothing left to override to make `runserver`/`test` work. This
file exists so which settings are running is an explicit, named choice
(`config.settings.dev` vs `config.settings.production`) rather than one
shared module quietly trying to do both jobs -- see production.py for
the deployment hardening this intentionally does NOT apply.
"""
from .base import *  # noqa: F401,F403
