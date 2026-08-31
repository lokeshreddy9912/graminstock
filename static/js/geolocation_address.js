// Shared "get the browser's current position, then reverse-geocode it into
// a human-readable address" core -- signup, location_permission, the home
// page's own auto-detect, and the saved-addresses page's "use current
// location" button each used to carry their own near-copy of this. Also
// exports postDetectedLocation() below, the "send that result to the
// server" half the latter two both repeated as well. What's left in each
// page's own small inline script is just wiring: which URL to POST to,
// and how to reflect start/success/failure in that page's own UI.
//
// callbacks:
//   onUnsupported()        -- navigator.geolocation isn't available.
//   onStart()               -- position request is about to start.
//   onPositionError(error)  -- browser denied/failed to get a position.
//   onResult({lat, lng, accuracy, imprecise, address})
//                            -- got a position. `address` is Nominatim's
//                               display_name, or '' if the reverse-geocode
//                               itself failed or timed out -- getting the
//                               coordinates is the part that must not be
//                               blocked by a slow/unreliable geocoding call.
//                               `accuracy` is the browser's own confidence
//                               radius in meters; `imprecise` is true when
//                               it's coarser than DETECT_ACCURACY_WARNING_M
//                               (see below) -- a fix that coarse is very
//                               likely resolved from WiFi/cell-tower/IP
//                               data rather than a real GPS lock, and can
//                               be many km off (e.g. an ISP's regional
//                               point instead of the customer's real
//                               address). Callers with somewhere to show
//                               it should warn the customer rather than
//                               silently trusting it; nearby_shops_map.js
//                               additionally has an existing saved address
//                               to prefer over a fix this coarse.
//
// options.enableHighAccuracy / options.timeout are passed straight through
// to getCurrentPosition (defaults match what every page here already used).
var DETECT_ACCURACY_WARNING_M = 2000;

function detectLocationWithAddress(callbacks, options) {
    callbacks = callbacks || {};
    options = options || {};
    var noop = function () {};
    var onUnsupported = callbacks.onUnsupported || noop;
    var onStart = callbacks.onStart || noop;
    var onPositionError = callbacks.onPositionError || noop;
    var onResult = callbacks.onResult || noop;

    if (!navigator.geolocation) {
        onUnsupported();
        return;
    }

    onStart();

    navigator.geolocation.getCurrentPosition(
        function (position) {
            var lat = position.coords.latitude;
            var lng = position.coords.longitude;
            var accuracy = position.coords.accuracy;
            var imprecise = accuracy > DETECT_ACCURACY_WARNING_M;

            fetch('https://nominatim.openstreetmap.org/reverse?format=json&lat=' + lat + '&lon=' + lng)
                .then(function (res) { return res.ok ? res.json() : {}; })
                .catch(function () { return {}; })
                .then(function (data) {
                    onResult({
                        lat: lat, lng: lng, accuracy: accuracy, imprecise: imprecise,
                        address: (data && data.display_name) || '',
                    });
                });
        },
        onPositionError,
        {
            enableHighAccuracy: options.enableHighAccuracy !== false,
            timeout: options.timeout || 8000,
        }
    );
}

// The other half every detectLocationWithAddress caller that actually
// *saves* the result repeated too: POST a {lat, lng, address} result
// (as returned by detectLocationWithAddress's own onResult) to a URL as
// form fields, with the page's CSRF token attached. Used by both the
// home page's silent auto-detect and the addresses page's "Use current
// location" button -- the only real difference between them is what
// happens after (reload unconditionally vs. only when forced), which
// stays each page's own concern via onSuccess/onError.
function postDetectedLocation(url, result, callbacks) {
    callbacks = callbacks || {};
    var noop = function () {};
    var onSuccess = callbacks.onSuccess || noop;
    var onError = callbacks.onError || noop;

    var csrfToken = document.querySelector('[name=csrfmiddlewaretoken]').value;
    var formData = new FormData();
    formData.append('latitude', result.lat);
    formData.append('longitude', result.lng);
    formData.append('address', result.address);

    return fetch(url, {
        method: 'POST',
        headers: { 'X-CSRFToken': csrfToken },
        body: formData,
    })
        .then(onSuccess)
        .catch(onError);
}
