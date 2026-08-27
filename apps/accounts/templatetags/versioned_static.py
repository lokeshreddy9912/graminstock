"""A cache-busting variant of Django's {% static %} tag.

Appends `?v=<mtime>` (the file's actual last-modified time on disk) to
the URL, so a browser can never keep serving a stale cached copy of a
CSS/JS file after it changes on the server -- the query string makes it
a genuinely different URL each time the file's content changes, without
needing the visitor to hard-refresh or clear site data.
"""
import os

from django import template
from django.contrib.staticfiles import finders
from django.templatetags.static import static

register = template.Library()


@register.simple_tag
def static_v(path):
    """Usage: {% static_v 'css/my_orders.css' %}

    Falls back to the plain {% static %} URL (no query string) if the
    file can't be located on disk -- e.g. DEBUG=False serving purely from
    a pre-collected STATIC_ROOT with no matching source file nearby.
    """
    url = static(path)
    found = finders.find(path)
    if not found:
        return url
    return f"{url}?v={int(os.path.getmtime(found))}"
