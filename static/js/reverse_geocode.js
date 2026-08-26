// Reverse-geocodes a lat/lng via OpenStreetMap Nominatim and fills matching
// address input fields (house_number, street, village, mandal, district,
// state, pincode) by id. Shared by the shopkeeper signup and edit-profile
// pages, which both let a shopkeeper pin their shop on a map and want the
// address fields to follow.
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
            fillField('village', addr.village || addr.town || addr.suburb || addr.hamlet || '');
            fillField('mandal', addr.county || addr.state_district || addr.taluk || '');
            fillField('district', addr.state_district || addr.county || '');
            fillField('state', addr.state || '');
            fillField('pincode', addr.postcode || '');
            onUpdate('success', addr);
        })
        .catch(function () {
            if (requestId === reverseGeocodeAndFillAddress._counter) onUpdate('error');
        });
}
reverseGeocodeAndFillAddress._counter = 0;
