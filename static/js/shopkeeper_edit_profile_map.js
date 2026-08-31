// The shopkeeper edit-profile page's location map: starts centered on the
// shop's existing pin (or a general India view if it doesn't have one
// yet), and lets the owner drag the pin, tap the map, or use a "locate me"
// button to move it -- each reverse-geocodes into the address fields below
// (via reverse_geocode.js's reverseGeocodeAndFillAddress -- load that
// script, and Leaflet, before this one). Distinct from
// shopkeeper_signup_map.js: this doesn't auto-detect on load or ask
// confirmation before moving the pin, since there's already a real saved
// location to show immediately.
//
// startLat, startLng: the shop's current latitude/longitude (as numbers),
//   or null/NaN if it doesn't have one yet.
// nearestVillageUrl: {% url 'geography:nearest_village' %}
// messages: every user-facing string, pre-translated by the template
//   (this file itself is plain static JS with no access to Django's
//   {% trans %}).
function initShopkeeperEditProfileMap(startLat, startLng, nearestVillageUrl, messages) {
    var latInput = document.getElementById('latitude');
    var lngInput = document.getElementById('longitude');
    var coordsReadout = document.getElementById('coords-readout');
    var geocodeStatus = document.getElementById('geocode-status');
    var villageSelect = document.getElementById('village');

    // Every other address field on this page (house number, street,
    // pincode) already unconditionally follows the pin wherever it's
    // moved (force: true above) -- the pin's current spot is always
    // treated as the source of truth here, unlike the signup page's
    // silent auto-detect-on-load, which has to guard against overwriting
    // something the shopkeeper hasn't actually confirmed yet. Village
    // follows the same rule for consistency: it updates to the nearest
    // seeded village (apps.geography.views.nearest_village_api_view) on
    // every pin move, same as the free-text fields, rather than needing
    // its own separate "was this touched by hand" tracking.
    function tryAutoSelectVillage(lat, lng) {
        if (!villageSelect || !nearestVillageUrl) return;
        var params = new URLSearchParams({ lat: lat, lng: lng });
        fetch(nearestVillageUrl + '?' + params.toString())
            .then(function (res) { return res.json(); })
            .then(function (data) {
                if (!data.village_id) return; // outside the seeded pilot area -- leave the dropdown as-is
                var option = villageSelect.querySelector('option[value="' + data.village_id + '"]');
                if (!option) return; // shouldn't happen, but never select a phantom value
                villageSelect.value = String(data.village_id);
            })
            .catch(function () {});
    }

    function reverseGeocodeAndFill(lat, lng) {
        tryAutoSelectVillage(lat, lng);
        return reverseGeocodeAndFillAddress(lat, lng, {
            force: true,
            onUpdate: function (state) {
                if (state === 'start') {
                    geocodeStatus.textContent = messages.updatingAddress;
                } else if (state === 'success') {
                    geocodeStatus.textContent = messages.addressUpdated;
                } else if (state === 'error') {
                    geocodeStatus.textContent = messages.addressUpdateFailed;
                }
            },
        });
    }

    // Default center: existing shop location if set, else a general India view
    var hasExisting = !isNaN(startLat) && !isNaN(startLng);
    var initLat = hasExisting ? startLat : 22.9734;
    var initLng = hasExisting ? startLng : 78.6569;
    var initZoom = hasExisting ? 16 : 5;

    var map = L.map('shop-map').setView([initLat, initLng], initZoom);

    L.tileLayer('https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png', {
        attribution: '&copy; OpenStreetMap contributors',
        maxZoom: 19,
    }).addTo(map);

    var marker = null;

    function updateCoordsReadout(lat, lng) {
        coordsReadout.textContent = messages.pinnedLocation + ' ' + lat.toFixed(6) + ', ' + lng.toFixed(6);
    }

    function placeMarker(lat, lng) {
        if (marker) {
            marker.setLatLng([lat, lng]);
        } else {
            marker = L.marker([lat, lng], { draggable: true }).addTo(map);
            marker.on('dragend', function () {
                var pos = marker.getLatLng();
                latInput.value = pos.lat.toFixed(6);
                lngInput.value = pos.lng.toFixed(6);
                updateCoordsReadout(pos.lat, pos.lng);
                reverseGeocodeAndFill(pos.lat, pos.lng);
            });
        }
        latInput.value = lat.toFixed(6);
        lngInput.value = lng.toFixed(6);
        updateCoordsReadout(lat, lng);
    }

    if (hasExisting) {
        placeMarker(initLat, initLng);
    }

    map.on('click', function (e) {
        placeMarker(e.latlng.lat, e.latlng.lng);
        reverseGeocodeAndFill(e.latlng.lat, e.latlng.lng);
    });

    document.getElementById('locate-btn').addEventListener('click', function () {
        if (!navigator.geolocation) {
            alert(messages.noGeoSupport);
            return;
        }
        navigator.geolocation.getCurrentPosition(
            function (position) {
                var lat = position.coords.latitude;
                var lng = position.coords.longitude;
                map.setView([lat, lng], 16);
                placeMarker(lat, lng);
                reverseGeocodeAndFill(lat, lng);
            },
            function () {
                alert(messages.couldNotAccess);
            }
        );
    });
}
