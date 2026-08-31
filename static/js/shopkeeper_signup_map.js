// The shopkeeper signup page's location map: auto-detects the shop's
// location on load, lets the owner drag the pin or tap the map to correct
// it, and reverse-geocodes each placement into the address fields below
// (via reverse_geocode.js's reverseGeocodeAndFillAddress -- load that
// script, and Leaflet, before this one). Distinct from
// shopkeeper_edit_profile_map.js: signup starts from nothing and asks
// confirmation before overwriting a manually-placed pin with a fresh
// auto-detect; edit-profile starts centered on the shop's existing
// location and has no such overlay.
//
// config:
//   nearestVillageUrl -- {% url 'geography:nearest_village' %}
//   messages           -- every user-facing string, pre-translated by the
//                          template (this file itself is plain static JS
//                          with no access to Django's {% trans %}).
function initShopkeeperSignupMap(config) {
    var messages = config.messages;
    var detectBtn = document.getElementById('detect-location-btn');
    var locStatus = document.getElementById('location-status');
    var latField = document.getElementById('latitude');
    var lngField = document.getElementById('longitude');
    var villageSelect = document.getElementById('village');

    // Village is a fixed dropdown (apps.geography's seeded hierarchy), not
    // a free-text field reverse_geocode.js can fill directly. Matching
    // Nominatim's returned place name against it as text doesn't work
    // reliably -- OSM tags places at whatever granularity it has (hamlet,
    // suburb, town...), which rarely lines up with exactly how a village
    // is seeded here (a real shopkeeper's exact spot is very often
    // labelled with some other nearby place name, not the seeded
    // village's own). Real distance to each seeded village's own known
    // coordinate (apps.geography.views.nearest_village_api_view) is far
    // more reliable. It's still only a pre-selection, never forced:
    // villageAutoSelected tracks whether the current value came from a
    // guess (so a later, corrected guess can still replace it) or from
    // the shopkeeper's own choice (which must never be silently
    // overwritten).
    var villageAutoSelected = false;
    if (villageSelect) {
        villageSelect.addEventListener('change', function () {
            villageAutoSelected = false;
        });
    }

    function tryAutoSelectVillage(lat, lng) {
        if (!villageSelect || !config.nearestVillageUrl) return Promise.resolve(false);
        if (villageSelect.value !== '' && !villageAutoSelected) return Promise.resolve(false); // shopkeeper already chose one

        var params = new URLSearchParams({ lat: lat, lng: lng });
        return fetch(config.nearestVillageUrl + '?' + params.toString())
            .then(function (res) { return res.json(); })
            .then(function (data) {
                if (!data.village_id) return false;
                var option = villageSelect.querySelector('option[value="' + data.village_id + '"]');
                if (!option) return false; // shouldn't happen, but never select a phantom value
                villageSelect.value = String(data.village_id);
                villageAutoSelected = true;
                return true;
            })
            .catch(function () { return false; });
    }

    function reverseGeocodeAndFill(lat, lng, force) {
        return Promise.all([
            reverseGeocodeAndFillAddress(lat, lng, { force: !!force }),
            tryAutoSelectVillage(lat, lng),
        ]).then(function (results) {
            return results[1]; // villageMatched
        });
    }

    // --- Map: lets the shopkeeper see and fine-tune the exact pin location ---
    var DEFAULT_MAP_CENTER = [20.5937, 78.9629]; // India, used until we know a real location
    var DEFAULT_MAP_ZOOM = 5;
    var PINNED_MAP_ZOOM = 17; // close enough to see the street/area without being too tight

    var map = L.map('location-map', { keyboard: false }).setView(DEFAULT_MAP_CENTER, DEFAULT_MAP_ZOOM);

    var streetLayer = L.tileLayer('https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png', {
        maxZoom: 19,
        attribution: '&copy; OpenStreetMap contributors',
    });

    // Satellite imagery shows real rooftops/houses, which plain street
    // tiles don't render until you're extremely zoomed in.
    var satelliteLayer = L.tileLayer('https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}', {
        maxZoom: 19,
        attribution: 'Tiles &copy; Esri',
    });

    streetLayer.addTo(map);
    var layerLabels = {};
    layerLabels[messages.streetMap] = streetLayer;
    layerLabels[messages.satellite] = satelliteLayer;
    L.control.layers(layerLabels).addTo(map);

    var marker = null;
    var pinnedManually = false;

    function setPin(lat, lng, options) {
        options = options || {};
        var recenter = options.recenter !== false;
        latField.value = lat;
        lngField.value = lng;

        if (marker) {
            marker.setLatLng([lat, lng]);
        } else {
            marker = L.marker([lat, lng], { draggable: true, keyboard: false }).addTo(map);
            marker.on('dragend', function () {
                var pos = marker.getLatLng();
                pinnedManually = true;
                setPin(pos.lat, pos.lng, { recenter: false });
                locStatus.textContent = messages.pinMovedUpdating;
                locStatus.className = 'ok';
                reverseGeocodeAndFill(pos.lat, pos.lng, true).then(function (villageMatched) {
                    locStatus.textContent = villageMatched
                        ? messages.locationUpdatedCheck + ' ' + messages.villageGuessed
                        : messages.locationUpdatedCheck;
                    locStatus.className = 'ok';
                });
            });
        }

        if (recenter) {
            map.setView([lat, lng], options.zoom || map.getZoom());
        }
    }

    // Tapping/clicking anywhere on the map drops (or moves) the pin there.
    map.on('click', function (e) {
        pinnedManually = true;
        setPin(e.latlng.lat, e.latlng.lng, { recenter: false });
        locStatus.textContent = messages.pinPlacedUpdating;
        locStatus.className = 'ok';
        reverseGeocodeAndFill(e.latlng.lat, e.latlng.lng, true).then(function (villageMatched) {
            locStatus.textContent = villageMatched
                ? messages.locationSetCheck + ' ' + messages.villageGuessed
                : messages.locationSetCheck;
            locStatus.className = 'ok';
        });
    });

    function detectLocation(isAutomatic) {
        if (!navigator.geolocation) {
            if (!isAutomatic) {
                locStatus.textContent = messages.noGeoSupport;
                locStatus.className = 'error';
            }
            return;
        }

        detectBtn.disabled = true;
        detectBtn.textContent = messages.detecting;
        locStatus.textContent = messages.findingLocation;
        locStatus.className = '';

        navigator.geolocation.getCurrentPosition(
            function (position) {
                if (isAutomatic && pinnedManually) {
                    // The shopkeeper already placed a pin manually while
                    // this silent, automatic lookup was still in flight --
                    // don't clobber their choice. (The button's own click
                    // handler already asks for confirmation before ever
                    // calling this with isAutomatic=false, so this only
                    // guards the quiet page-load call.)
                    detectBtn.disabled = false;
                    detectBtn.textContent = messages.locationCaptured;
                    return;
                }
                var lat = position.coords.latitude;
                var lng = position.coords.longitude;
                setPin(lat, lng, { recenter: true, zoom: PINNED_MAP_ZOOM });

                locStatus.textContent = messages.locationCapturedFilling;
                locStatus.className = 'ok';

                reverseGeocodeAndFill(lat, lng, !isAutomatic).then(function (villageMatched) {
                    detectBtn.disabled = false;
                    detectBtn.textContent = messages.locationCaptured;

                    var houseField = document.getElementById('house_number');
                    if (houseField && !houseField.value) {
                        locStatus.textContent = villageMatched
                            ? messages.addressFilledNoHouseNumber + ' ' + messages.villageGuessed
                            : messages.addressFilledNoHouseNumber;
                        locStatus.className = 'ok';
                        // Only pull focus (and scroll the page) to the
                        // house-number field when the shopkeeper clicked
                        // the button themselves -- not on the silent,
                        // automatic page-load detect.
                        if (!isAutomatic) {
                            houseField.focus();
                        }
                    } else {
                        locStatus.textContent = villageMatched
                            ? messages.locationCapturedDragPin + ' ' + messages.villageGuessed
                            : messages.locationCapturedDragPin;
                        locStatus.className = 'ok';
                    }
                });
            },
            function () {
                if (!isAutomatic) {
                    locStatus.textContent = messages.couldNotAccessTapMap;
                    locStatus.className = 'error';
                } else {
                    // The silent auto-detect on load doesn't show an
                    // alarming error for something the shopkeeper never
                    // asked for -- but it must still clear "Finding your
                    // location..." (set right before this call started),
                    // or that message is left stuck on screen forever
                    // once detection actually stops trying.
                    locStatus.textContent = '';
                }
                detectBtn.disabled = false;
                detectBtn.textContent = messages.detectMyLocation;
            },
            { enableHighAccuracy: true, timeout: 8000 }
        );
    }

    // Auto-run on page load, so the map opens on the shopkeeper's own
    // location instead of a zoomed-out India view. This runs quietly -- no
    // error message and no field focus -- so it never disrupts someone
    // already typing at the top of the form. They can still press the
    // button or drag the pin later.
    detectLocation(true);

    var confirmOverlay = document.getElementById('confirmOverlay');
    var confirmKeepBtn = document.getElementById('confirmKeepBtn');
    var confirmReplaceBtn = document.getElementById('confirmReplaceBtn');

    detectBtn.addEventListener('click', function () {
        if (pinnedManually) {
            confirmOverlay.classList.add('show');
            return;
        }
        detectLocation(false);
    });

    confirmKeepBtn.addEventListener('click', function () {
        confirmOverlay.classList.remove('show');
    });

    confirmReplaceBtn.addEventListener('click', function () {
        confirmOverlay.classList.remove('show');
        detectLocation(false);
    });
}
