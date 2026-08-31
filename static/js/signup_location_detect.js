// The signup form's own "Detect my location" button: through the same
// detectLocationWithAddress core (geolocation_address.js -- load that
// before this file) as the other location-capture pages, but fills the
// form's own address textarea/hidden fields for the customer to review
// and submit themselves, rather than auto-submitting (location_permission_page.js)
// or POSTing straight to the server (home_page.js,
// addresses_use_current_location.js) -- there's no account yet to save to.
//
// messages: pre-translated strings for the states this can end up in.
function initSignupLocationDetect(messages) {
    var btn = document.getElementById('detect-btn');
    var statusEl = document.getElementById('location-status');
    var addressField = document.getElementById('address');
    var latField = document.querySelector('input[name="latitude"]');
    var lngField = document.querySelector('input[name="longitude"]');
    var card = document.getElementById('location-card');
    var label = document.getElementById('location-card-label');

    function autoGrow() {
        addressField.style.height = 'auto';
        addressField.style.height = addressField.scrollHeight + 'px';
    }
    addressField.addEventListener('input', autoGrow);
    autoGrow();

    btn.addEventListener('click', function () {
        var originalText = btn.textContent;
        btn.disabled = true;
        btn.textContent = messages.detecting;
        statusEl.textContent = '';
        statusEl.style.color = '#6b7280';

        detectLocationWithAddress({
            onUnsupported: function () {
                statusEl.textContent = messages.noGeoSupport;
                statusEl.style.color = '#b71c1c';
                btn.disabled = false;
                btn.textContent = originalText;
            },
            onResult: function (result) {
                latField.value = result.lat;
                lngField.value = result.lng;

                if (result.address) {
                    addressField.value = result.address;
                    autoGrow();
                    card.classList.remove('location-card-empty');
                    label.textContent = messages.deliveryLocation;
                    btn.textContent = messages.detectAgain;
                    btn.disabled = false;
                    // The customer reviews/edits this address before
                    // submitting the form either way, but a fix this
                    // coarse (likely WiFi/cell-tower/IP, not a real GPS
                    // lock -- can be many km off) deserves a nudge to
                    // actually check it rather than assume it's right.
                    if (result.imprecise) {
                        statusEl.textContent = messages.locationImprecise;
                        statusEl.style.color = '#b76e00';
                    }
                } else {
                    statusEl.textContent = messages.gotLocationNoAddress;
                    statusEl.style.color = '#b71c1c';
                    btn.textContent = originalText;
                    btn.disabled = false;
                }
            },
            onPositionError: function () {
                statusEl.textContent = messages.accessDenied;
                statusEl.style.color = '#b71c1c';
                btn.textContent = originalText;
                btn.disabled = false;
            },
        });
    });
}
