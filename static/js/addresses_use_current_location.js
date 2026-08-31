// The saved-addresses page's "Use current location" button -- through
// the same detectLocationWithAddress + postDetectedLocation core
// (geolocation_address.js -- load that before this file) the home
// page's own auto-detect uses (see home_page.js), just with its own
// button/status text instead of a "locating" spinner class, and always
// reloading on success rather than only when explicitly forced.
//
// config:
//   postUrl   -- {% url 'accounts:use_current_location' %}
//   messages  -- pre-translated strings for each state this button can be in.
function initUseCurrentLocationButton(config) {
    var useBtn = document.getElementById('use-current-btn');
    var useText = document.getElementById('use-current-text');
    var statusEl = document.getElementById('use-current-status');

    useBtn.addEventListener('click', function () {
        useBtn.disabled = true;
        useText.textContent = config.messages.detecting;
        statusEl.textContent = '';

        detectLocationWithAddress({
            onUnsupported: function () {
                statusEl.textContent = config.messages.noGeoSupport;
                useBtn.disabled = false;
                useText.textContent = config.messages.useCurrentLocation;
            },
            onResult: function (result) {
                if (result.imprecise) {
                    // A fix this coarse is very likely WiFi/cell-tower/IP
                    // based, not a real GPS lock, and can be many km off.
                    // Nothing is saved from it -- whatever address was
                    // already here (if any) stays untouched -- and the
                    // customer can try again or fill the address in by
                    // hand instead.
                    statusEl.textContent = config.messages.locationImprecise;
                    useBtn.disabled = false;
                    useText.textContent = config.messages.useCurrentLocation;
                    return;
                }
                postDetectedLocation(config.postUrl, result, {
                    onSuccess: function () {
                        window.location.reload();
                    },
                    onError: function () {
                        statusEl.textContent = config.messages.detectFailed;
                        useBtn.disabled = false;
                        useText.textContent = config.messages.useCurrentLocation;
                    },
                });
            },
            onPositionError: function () {
                statusEl.textContent = config.messages.accessDenied;
                useBtn.disabled = false;
                useText.textContent = config.messages.useCurrentLocation;
            },
        });
    });
}
