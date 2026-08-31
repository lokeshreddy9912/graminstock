// Reverse-geocodes a lat/lng via OpenStreetMap Nominatim and fills matching
// address input fields (house_number, street, pincode) by id. Shared by the
// shopkeeper signup and edit-profile pages, which both let a shopkeeper pin
// their shop on a map and want the address fields to follow.
//
// Only free-text fields are auto-filled directly. village/mandal/district/
// state used to be filled from Nominatim's address components too, but
// village is now picked from a fixed dropdown (apps.geography's seeded
// hierarchy) rather than typed -- geocoded place-name text doesn't reliably
// match a seeded Village name (OSM's own place granularity rarely lines up
// with exactly how a village is seeded here), and mandal/district/state are
// resolved from that village, not entered separately. shopkeeper_signup_map.js
// pre-selects a likely village instead by calling apps.geography's own
// nearest-village-by-coordinate lookup in parallel with this function,
// rather than through anything here.
function reverseGeocodeAndFillAddress(lat, lng, options) {
    options = options || {};
    var force = !!options.force;
    var onUpdate = options.onUpdate || function () {};
    var requestId = ++reverseGeocodeAndFillAddress._counter;

    function fillField(fieldId, value) {
        var field = document.getElementById(fieldId);
        if (!field || !value) return;
        if (force || !field.value) field.value = value;
    }

    onUpdate('start');
    return fetch('https://nominatim.openstreetmap.org/reverse?format=jsonv2&lat=' + lat + '&lon=' + lng + '&zoom=16&addressdetails=1')
        .then(function (res) { return res.json(); })
        .then(function (data) {
            if (requestId !== reverseGeocodeAndFillAddress._counter) return;
            var addr = (data && data.address) || {};
            fillField('house_number', addr.house_number || addr.building || '');
            fillField('street', addr.road || addr.pedestrian || addr.footway || addr.residential || addr.neighbourhood || addr.quarter || addr.hamlet || '');
            fillField('pincode', addr.postcode || '');
            onUpdate('success', addr);
        })
        .catch(function () {
            if (requestId === reverseGeocodeAndFillAddress._counter) onUpdate('error');
        });
}
reverseGeocodeAndFillAddress._counter = 0;
