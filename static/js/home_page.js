// "Show more" toggle for the popular-products grid -- called directly
// from an onclick= on the button itself, so this has to stay a real
// global function (not wrapped in an IIFE) for that markup to keep
// reaching it.
function toggleShowMore() {
    var grid = document.getElementById('productGrid');
    var btn = document.getElementById('showMoreBtn');
    var hidden = grid.querySelectorAll('.product-card.hidden-product');
    var isExpanded = btn.dataset.expanded === 'true';

    if (!isExpanded) {
        hidden.forEach(function (card) { card.classList.remove('hidden-product'); });
        btn.textContent = 'Show less';
        btn.dataset.expanded = 'true';
    } else {
        var cards = grid.querySelectorAll('.product-card');
        cards.forEach(function (card, i) {
            if (i >= 9) card.classList.add('hidden-product');
        });
        btn.textContent = 'Show more';
        btn.dataset.expanded = 'false';
        grid.scrollIntoView({ behavior: 'smooth', block: 'start' });
    }
}

// The home page's own location auto-detect: silent the first time a
// customer lands here with no saved address yet (config.autoDetectOnLoad),
// and again any time via the small map-pin button (#useCurrentLocationBtn)
// -- both go through the same detectLocationWithAddress +
// postDetectedLocation core (geolocation_address.js -- load that before
// this file).
//
// config:
//   updateUrl        -- {% url 'accounts:update_location' %}
//   autoDetectOnLoad -- true the first time (customer has no address yet).
//   messages          -- pre-translated strings for the 3 places this can
//                        fail loudly (only shown when the customer tapped
//                        the button themselves, not on the silent
//                        page-load attempt).
function initHomeLocationAutoDetect(config) {
    var btn = document.getElementById('useCurrentLocationBtn');

    function detectAndSetLocation(force) {
        if (btn) btn.classList.add('locating');

        detectLocationWithAddress({
            onUnsupported: function () {
                if (btn) btn.classList.remove('locating');
                if (force) alert(config.messages.noGeoSupport);
            },
            // Reverse-geocoding (for a human-readable address label) is
            // best-effort and must not block saving the coordinates -- a
            // slow, rate-limited, or failing Nominatim response falls
            // back to an empty address instead of the location fix we
            // already have (see geolocation_address.js's own onResult
            // contract).
            onResult: function (result) {
                if (result.imprecise) {
                    // A fix this coarse is very likely WiFi/cell-tower/IP
                    // based, not a real GPS lock, and can be many km off
                    // (e.g. an ISP's regional point instead of the
                    // customer's real address). Never save it -- silently
                    // on the automatic page-load attempt (same as if
                    // detection just hadn't happened yet), or with the
                    // same alert() this file already uses for other
                    // failures when the customer tapped the button
                    // themselves.
                    if (btn) btn.classList.remove('locating');
                    if (force) alert(config.messages.locationImprecise);
                    return;
                }
                postDetectedLocation(config.updateUrl, result, {
                    onSuccess: function () {
                        if (force) {
                            // Reload so the page (nearby shops, delivery
                            // estimates, etc.) reflects the newly
                            // detected location.
                            window.location.reload();
                        } else if (btn) {
                            btn.classList.remove('locating');
                        }
                    },
                    onError: function () {
                        if (btn) btn.classList.remove('locating');
                        if (force) alert(config.messages.updateFailed);
                    },
                });
            },
            onPositionError: function () {
                if (btn) btn.classList.remove('locating');
                if (force) alert(config.messages.accessDenied);
            },
        });
    }

    if (config.autoDetectOnLoad) {
        detectAndSetLocation(false);
    }

    if (btn) {
        btn.addEventListener('click', function (e) {
            e.preventDefault();
            e.stopPropagation();
            detectAndSetLocation(true);
        });
    }
}
