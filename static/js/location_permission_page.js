// The pre-signup "Allow Location Access" page: one button, through
// detectLocationWithAddress (geolocation_address.js -- load that before
// this file), filling the signup flow's session-backed hidden fields
// and submitting the form on success (see save_location_view) -- no
// fetch/AJAX involved here, unlike the post-account-creation location
// flows (home_page.js, addresses_use_current_location.js), since
// there's no Customer row to save straight to yet.
//
// messages: pre-translated strings for the two ways this can end
// without succeeding (no geolocation support at all, or denied).
function initLocationPermissionPage(messages) {
    var statusEl = document.getElementById('status');
    var btn = document.getElementById('allow-btn');

    if (!navigator.geolocation) {
        statusEl.textContent = messages.noGeoSupport;
        statusEl.style.color = '#b71c1c';
        btn.disabled = true;
    }

    btn.addEventListener('click', function () {
        btn.disabled = true;
        btn.textContent = messages.detecting;
        statusEl.textContent = '';

        detectLocationWithAddress({
            onResult: function (result) {
                if (result.imprecise) {
                    // A fix this coarse is very likely WiFi/cell-tower/IP
                    // based, not a real GPS lock -- it can be many km off
                    // (e.g. an ISP's regional point). There's no address
                    // review step on this page before it submits, so
                    // don't silently save a guess this rough as the
                    // customer's starting location -- let them retry (a
                    // second fix is often better), or tap "Not Now" to
                    // skip and set it accurately later.
                    statusEl.textContent = messages.locationImprecise;
                    statusEl.style.color = '#b71c1c';
                    btn.disabled = false;
                    btn.textContent = messages.allowLocationAccess;
                    return;
                }
                document.getElementById('latitude').value = result.lat;
                document.getElementById('longitude').value = result.lng;
                document.getElementById('address').value = result.address;
                document.getElementById('location-form').submit();
            },
            onPositionError: function () {
                statusEl.textContent = messages.accessDenied;
                statusEl.style.color = '#b71c1c';
                btn.disabled = false;
                btn.textContent = messages.allowLocationAccess;
            },
        });
    });
}
