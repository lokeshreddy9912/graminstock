// Shared handler for every "Go to Map" / "go to shop" control (category
// shops, shop products, and the pickup "go to shop" button on my orders).
//
// These links used to be built server-side with an origin baked in from
// the customer's last-SAVED address -- correct at the moment it was saved,
// but not necessarily where the customer is physically standing right now
// (they may have moved since, or that fix itself drifted a bit). Getting a
// fresh, high-accuracy GPS fix at the moment they actually click "Go to
// Map" points the route at where they really are *now* instead.
//
// `fallbackUrl` is the already-correct link built server-side from the
// customer's saved location -- used if a live fix isn't available
// (denied, unsupported, or too slow), so this never regresses to the
// blank "Choose starting point" bug from before that server-side fix.
function openDirectionsFromLiveLocation(destLat, destLng, fallbackUrl) {
    if (!navigator.geolocation) {
        window.open(fallbackUrl, '_blank', 'noopener');
        return;
    }

    navigator.geolocation.getCurrentPosition(
        function (position) {
            var url = 'https://www.google.com/maps/dir/?api=1'
                + '&origin=' + position.coords.latitude + ',' + position.coords.longitude
                + '&destination=' + destLat + ',' + destLng
                + '&travelmode=driving';
            window.open(url, '_blank', 'noopener');
        },
        function () {
            window.open(fallbackUrl, '_blank', 'noopener');
        },
        { enableHighAccuracy: true, timeout: 6000, maximumAge: 60000 }
    );
}
