"""Shared "who is the logged-in shopkeeper" lookups, used by both
apps.shops.views and apps.products.views -- each used to have its own
separately-written copy of this.

Deliberately lives here rather than in apps.shops.views itself:
apps.shops.views already imports from apps.products.views (for
notify_back_in_stock), so having apps.products.views import a shopkeeper
helper back from apps.shops.views would create a circular import.
"""
from django.shortcuts import redirect

from apps.shops.models import Shopkeeper


def get_session_shopkeeper(request):
    """Returns the shopkeeper logged in via this session (regardless of
    approval status), or None if not logged in or the account no longer
    exists."""
    shopkeeper_id = request.session.get('shopkeeper_id')
    if not shopkeeper_id:
        return None
    return Shopkeeper.objects.filter(id=shopkeeper_id).first()


def require_approved_shopkeeper(request):
    """Returns (shopkeeper, None) if the session holds a logged-in,
    approved shopkeeper. Otherwise returns (None, redirect_response) --
    the caller should `return` that response as-is. Not used by
    shopkeeper_pending_view itself, which needs the opposite redirect
    (dashboard, not pending) once approved."""
    shopkeeper = get_session_shopkeeper(request)
    if not shopkeeper:
        return None, redirect('shopkeeper_login')
    if not shopkeeper.is_approved:
        return None, redirect('shopkeeper_pending')
    return shopkeeper, None


def get_logged_in_approved_shopkeeper(request):
    """Returns the approved, logged-in shopkeeper, or None -- covering
    both "not logged in" and "not approved" the same way, for call sites
    that just want a single redirect either way rather than routing each
    case separately (see require_approved_shopkeeper for that)."""
    shopkeeper, bounce = require_approved_shopkeeper(request)
    return None if bounce else shopkeeper
