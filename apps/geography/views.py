from django.http import JsonResponse
from django.views.decorators.cache import never_cache

from apps.common.geo import haversine_km
from apps.common.validators import parse_coord
from apps.geography.models import Village

# Beyond this, no seeded village is close enough to guess reliably -- the
# signup map's own "detect location" already places a real, precise-enough
# GPS point far outside this pilot's small seeded area for plenty of real
# shopkeepers, and a "nearest" match at, say, 80km away would just be
# wrong, not merely approximate. Better to leave the dropdown for manual
# selection (its original, always-correct behavior) than force a guess
# this far off.
MAX_NEAREST_VILLAGE_KM = 15


@never_cache
def nearest_village_api_view(request):
    """GET /geography/nearest-village/?lat=..&lng=..

    Returns the seeded village closest to (lat, lng), among villages with a
    known coordinate (see Village.latitude/longitude -- not every seeded
    village has one yet, see the 0003 migration), and only if it's within
    MAX_NEAREST_VILLAGE_KM. Used by the shopkeeper signup map to
    pre-select a likely village after a location fix, since matching
    Nominatim's returned place name as text against village names doesn't
    work reliably -- OSM's own place granularity (hamlet/suburb/town)
    rarely lines up with exactly how a village is seeded here.

    {'village_id': <id> | None}
    """
    lat = parse_coord(request.GET.get('lat'), -90, 90)
    lng = parse_coord(request.GET.get('lng'), -180, 180)
    if lat is None or lng is None:
        return JsonResponse({'village_id': None})

    nearest_id = None
    nearest_km = None
    for village_id, v_lat, v_lng in Village.objects.filter(
        latitude__isnull=False, longitude__isnull=False
    ).values_list('id', 'latitude', 'longitude'):
        distance_km = haversine_km(lat, lng, v_lat, v_lng)
        if distance_km is not None and distance_km <= MAX_NEAREST_VILLAGE_KM:
            if nearest_km is None or distance_km < nearest_km:
                nearest_id = village_id
                nearest_km = distance_km

    return JsonResponse({'village_id': nearest_id})
