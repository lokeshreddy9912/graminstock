"""Shared geo helpers. The "how far is this from that" radius scoping used
across the customer browsing views (home, nearby-shops, category-shops) and
by shop-wide broadcasts like new-offer notifications, which need the same
"only people actually near this shop" scoping.
"""
import math

DEFAULT_RADIUS_KM = 5


def haversine_km(lat1, lon1, lat2, lon2):
    """Great-circle distance between two lat/lng points, in km. None if any value is missing."""
    if lat1 is None or lon1 is None or lat2 is None or lon2 is None:
        return None
    lat1, lon1, lat2, lon2 = float(lat1), float(lon1), float(lat2), float(lon2)
    r = 6371  # Earth radius in km
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlambda = math.radians(lon2 - lon1)
    a = math.sin(dphi / 2) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(dlambda / 2) ** 2
    return r * 2 * math.asin(math.sqrt(a))
