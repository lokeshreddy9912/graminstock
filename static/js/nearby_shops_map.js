// The "Nearby Shops" page: list/map toggle, category + radius filtering,
// live geolocation with a saved-address fallback, and the Leaflet map
// (custom category-colored shop pins, a distinct "you are here" marker,
// popups linking to each shop). Needs Leaflet (leaflet.js) already loaded
// before this runs.
//
// config:
//   apiUrl    -- {% url 'accounts:nearby_shops_api' %}
//   savedLat, savedLng -- the customer's saved address coordinates (or
//                          null), used until a fresh GPS fix arrives.
//   messages  -- every user-facing string, pre-translated by the template
//                (see initNearbyShopsMap's callers) since this file itself
//                is plain static JS with no access to Django's {% trans %}.
function initNearbyShopsMap(config) {
    var NEARBY_API_URL = config.apiUrl;
    var savedLat = config.savedLat;
    var savedLng = config.savedLng;
    var messages = config.messages;

    var productInput = document.getElementById('productInput');
    var radiusSelect = document.getElementById('radiusSelect');
    var categoryFilterRow = document.getElementById('categoryFilterRow');
    var statusMsg = document.getElementById('statusMsg');
    var shopCountLabel = document.getElementById('shopCountLabel');
    var listView = document.getElementById('listView');
    var mapView = document.getElementById('mapView');
    var listBtn = document.getElementById('listBtn');
    var mapBtn = document.getElementById('mapBtn');
    var locationBanner = document.getElementById('locationBanner');
    var locationBannerText = document.getElementById('locationBannerText');
    var retryLocationBtn = document.getElementById('retryLocationBtn');
    var locateMeBtn = document.getElementById('locateMeBtn');

    var map = null;
    var markers = [];
    var userLat = savedLat;
    var userLng = savedLng;
    var usingSavedLocation = true;
    var activeChip = categoryFilterRow.querySelector('.filter-chip.active');
    var selectedCategory = activeChip ? (activeChip.dataset.category || '') : '';
    // The view Leaflet should show once the map is actually visible. Needed
    // because fitBounds()/setView() give wrong results when run against a
    // hidden (display:none) container -- see showMap().
    var pendingMapView = null;
    // A position report coarser than this is very likely resolved from
    // WiFi/cell-tower/IP data rather than a real GPS fix -- common on a
    // desktop browser, or a phone that only granted "approximate location"
    // permission. Trusting it outright can plant "You are here" many km
    // from the customer's actual spot (e.g. an ISP's regional point
    // instead of their real address), so a fix this coarse never silently
    // overrides an already-known, more trustworthy saved address.
    var ACCURACY_WARNING_THRESHOLD_M = 2000;
    // List view is the default on load, before either toggle button has
    // been clicked -- tracked explicitly rather than read from
    // mapView.style.display, which stays '' (not 'none') until showList()
    // sets it, even though the CSS class already hides it.
    var mapViewVisible = false;

    categoryFilterRow.addEventListener('click', function (e) {
        var chip = e.target.closest('.filter-chip');
        if (!chip) return;
        categoryFilterRow.querySelectorAll('.filter-chip').forEach(function (c) { c.classList.remove('active'); });
        chip.classList.add('active');
        selectedCategory = chip.dataset.category || '';
        search();
    });

    function updateLocationBanner() {
        if (usingSavedLocation) {
            locationBannerText.textContent = messages.usingSavedLocation;
            locationBanner.style.display = 'flex';
        } else {
            locationBanner.style.display = 'none';
        }
    }

    // Applies a getCurrentPosition() success result, unless it's too
    // coarse to trust over an already-known saved address -- in which
    // case the saved address is kept and the customer is told why.
    // Returns true if userLat/userLng actually changed (caller should
    // re-run search()), false if the fix was rejected as too imprecise.
    function applyPosition(position) {
        var accuracy = position.coords.accuracy;
        if (accuracy > ACCURACY_WARNING_THRESHOLD_M && savedLat !== null && savedLng !== null) {
            setStatus(messages.locationImprecise, true);
            usingSavedLocation = true;
            updateLocationBanner();
            return false;
        }
        userLat = position.coords.latitude;
        userLng = position.coords.longitude;
        usingSavedLocation = false;
        updateLocationBanner();
        if (accuracy > ACCURACY_WARNING_THRESHOLD_M) {
            // No saved address to fall back on -- use it anyway (better
            // than nothing) but flag that it may be off.
            setStatus(messages.locationImpreciseNoFallback, true);
        }
        return true;
    }

    retryLocationBtn.addEventListener('click', function () {
        if (!navigator.geolocation) {
            setStatus(messages.noGeoSupport, true);
            return;
        }
        locationBannerText.textContent = messages.gettingLocation;
        navigator.geolocation.getCurrentPosition(
            function (position) {
                if (applyPosition(position)) {
                    search({ silent: true });
                }
            },
            function () {
                setStatus(messages.locationError, true);
                usingSavedLocation = true;
                updateLocationBanner();
            },
            { enableHighAccuracy: true, timeout: 8000 }
        );
    });

    locateMeBtn.addEventListener('click', function () {
        if (!navigator.geolocation) {
            setStatus(messages.noGeoSupport, true);
            return;
        }
        locateMeBtn.classList.add('locating');
        navigator.geolocation.getCurrentPosition(
            function (position) {
                locateMeBtn.classList.remove('locating');
                if (applyPosition(position)) {
                    // A fresh fix, not just a re-center -- shops within
                    // range can change, so re-run the full search.
                    search();
                }
            },
            function () {
                locateMeBtn.classList.remove('locating');
                setStatus(messages.locationError, true);
            },
            { enableHighAccuracy: true, timeout: 8000 }
        );
    });

    function setStatus(text, isError) {
        statusMsg.textContent = text || '';
        statusMsg.classList.toggle('error', !!isError);
    }

    function showList() {
        listBtn.classList.add('active');
        mapBtn.classList.remove('active');
        // Clear the inline override instead of forcing 'block' -- #listView's
        // actual display (block on mobile, flex-wrap row on desktop, or flex
        // for search results) is decided by CSS, and a hardcoded inline value
        // here would win over all of that every time the list is reselected.
        listView.style.display = '';
        mapView.style.display = 'none';
        mapViewVisible = false;
    }

    function showMap() {
        mapBtn.classList.add('active');
        listBtn.classList.remove('active');
        listView.style.display = 'none';
        mapView.style.display = 'block';
        mapViewVisible = true;
        if (map) {
            // Leaflet needs a resize kick after being unhidden, and the
            // view (center/zoom) needs to be reapplied afterward -- any
            // fitBounds/setView that ran while the map was hidden was
            // computed against a zero-size container and is wrong.
            setTimeout(function () {
                map.invalidateSize();
                applyPendingMapView();
            }, 50);
        }
    }
    listBtn.addEventListener('click', showList);
    mapBtn.addEventListener('click', showMap);

    function ensureMap() {
        if (map) return map;
        map = L.map('map');
        L.tileLayer('https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png', {
            attribution: '&copy; OpenStreetMap contributors',
            maxZoom: 19,
        }).addTo(map);
        return map;
    }

    function clearMarkers() {
        markers.forEach(function (m) { m.remove(); });
        markers = [];
    }

    function popupHtml(shop) {
        var viewUrl = shop.shop_url;
        var photoHtml = shop.shop_photo
            ? '<img class="popup-shop-photo" src="' + shop.shop_photo + '" alt="' + shop.shop_name + '">'
            : '';
        return '' +
            photoHtml +
            '<div class="popup-shop-name">' + shop.shop_name + '</div>' +
            '<div>' + shop.distance_km + ' km away</div>' +
            '<div class="popup-actions"><a href="' + viewUrl + '">' + messages.viewShop + '</a></div>';
    }

    function renderShops(data) {
        var shops = data.shops || [];
        var products = data.products || [];
        var isSearch = !!data.query;

        if (isSearch) {
            shopCountLabel.textContent = products.length
                ? products.length + ' product(s) found within ' + data.radius_km + ' km'
                : messages.noProductsFound;
        } else {
            shopCountLabel.textContent = shops.length
                ? shops.length + ' shop(s) found within ' + data.radius_km + ' km'
                : messages.noShopsFound;
        }

        // --- List view ---
        listView.innerHTML = '';
        // Search results scroll as one horizontal row of product cards; the
        // plain nearby-shops browse list stays a normal vertical list.
        listView.classList.toggle('search-row', isSearch);

        if (isSearch) {
            // Each item in data.products is already a group from the
            // backend: { name, photo, offers: [...sorted by distance,
            // price], shop_count, min_price, min_distance_km }. offers[0]
            // is the nearest/cheapest match -- shown as the main row -- and
            // any remaining offers go in the expandable list.
            if (!products.length) {
                listView.innerHTML = '<p class="empty">' + messages.emptyResults + '</p>';
            }

            products.forEach(function (group) {
                var offers = group.offers || [];
                if (!offers.length) return;
                var nearest = offers[0];
                var others = offers.slice(1);

                var card = document.createElement('div');
                card.className = 'product-card';

                var photoHtml = group.photo
                    ? '<img src="' + group.photo + '" alt="' + group.name + '">'
                    : '<div class="no-photo">' + messages.noPhoto + '</div>';

                // All other shops carrying this product are listed directly
                // beneath the nearest match -- no toggle needed, the
                // customer can see every option and price at a glance.
                var otherShopsHtml = others.length
                    ? '<div class="other-shops-list">' +
                        others.map(function (o) {
                            var otherPhotoHtml = o.photo
                                ? '<img src="' + o.photo + '" alt="' + group.name + '">'
                                : '<div class="no-photo">' + messages.noPhoto + '</div>';
                            return '' +
                                '<a class="other-shop-row" href="' + o.detail_url + '">' +
                                    '<div class="photo">' + otherPhotoHtml + '</div>' +
                                    '<div class="info">' +
                                        '<div class="name">' + group.name + '</div>' +
                                        '<div class="shop">' + o.shop_name + '</div>' +
                                        '<div class="meta">' +
                                            '<span class="price">₹' + o.price + '</span>' +
                                            '<span class="dist">📍 ' + o.distance_km + ' km away</span>' +
                                        '</div>' +
                                    '</div>' +
                                    '<svg class="chevron" width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="m9 18 6-6-6-6"/></svg>' +
                                '</a>';
                        }).join('') +
                       '</div>'
                    : '';

                card.innerHTML = '' +
                    '<a class="main-row" href="' + nearest.detail_url + '">' +
                        '<div class="photo">' + photoHtml + '</div>' +
                        '<div class="info">' +
                            '<div class="name">' + group.name + '</div>' +
                            '<div class="shop">' + nearest.shop_name + '</div>' +
                            '<div class="meta">' +
                                '<span class="price">₹' + nearest.price + '</span>' +
                                '<span class="dist">📍 ' + nearest.distance_km + ' km away</span>' +
                            '</div>' +
                        '</div>' +
                        '<svg class="chevron" width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="m9 18 6-6-6-6"/></svg>' +
                    '</a>' +
                    otherShopsHtml;

                listView.appendChild(card);
            });
        } else {
            if (!shops.length) {
                listView.innerHTML = '<p class="empty">' + messages.emptyResults + '</p>';
            }
            shops.forEach(function (shop) {
                var card = document.createElement('a');
                card.className = 'shop-card';
                card.href = shop.shop_url;
                var photoHtml = shop.shop_photo
                    ? '<img src="' + shop.shop_photo + '" alt="' + shop.shop_name + '">'
                    : '<div class="no-photo">' + messages.noPhoto + '</div>';
                card.innerHTML = '' +
                    '<div class="photo">' + photoHtml + '</div>' +
                    '<div class="info">' +
                        '<div class="name">' + shop.shop_name + '</div>' +
                        '<div class="addr">' + shop.address + '</div>' +
                        '<div class="dist">📍 ' + shop.distance_km + ' km away</div>' +
                    '</div>' +
                    '<svg class="chevron" width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="m9 18 6-6-6-6"/></svg>';
                listView.appendChild(card);
            });
        }

        // --- Map view ---
        ensureMap();
        clearMarkers();
        var bounds = [];

        // A distinct icon (not the default pin) so the customer's marker is
        // never mistaken for -- or hidden under -- a shop's marker when a
        // shop happens to sit at the exact same coordinates (e.g. "0 km
        // away"). zIndexOffset keeps it drawn on top even then, since
        // Leaflet otherwise stacks later-added markers above earlier ones.
        var userIcon = L.divIcon({
            className: 'user-location-marker',
            html: '<div class="user-dot"></div><div class="user-dot-ring"></div>',
            iconSize: [26, 26],
            iconAnchor: [13, 13],
        });

        var userMarker = L.marker([data.user_lat, data.user_lng], {
            title: 'You',
            icon: userIcon,
            zIndexOffset: 1000,
        }).addTo(map).bindPopup(messages.youAreHere);
        markers.push(userMarker);
        bounds.push([data.user_lat, data.user_lng]);

        // A shop-shaped pin (not the default teardrop) so shops read as "a
        // place to buy something" at a glance, distinct from the
        // customer's own dot. Each product category gets its own emoji and
        // pin color so shops are visually distinguishable on the map by
        // what they mainly sell, instead of every shop looking the same.
        // Keys match ProductCategory.key values (apps/products/models.py,
        // seeded in apps/products/migrations) -- keep the two in sync.
        var CATEGORY_ICON = {
            groceries:    { emoji: '🛒', color: '#2e7d32' },
            tools:        { emoji: '🔧', color: '#6d4c41' },
            pumps_pipes:  { emoji: '🚰', color: '#0277bd' },
            plants_seeds: { emoji: '🌱', color: '#558b2f' },
            medicine:     { emoji: '💊', color: '#c62828' },
        };
        var DEFAULT_CATEGORY_ICON = { emoji: '🏪', color: '#2e7d32' };

        var shopIconCache = {};
        function shopIconFor(category) {
            var key = category || '';
            if (shopIconCache[key]) {
                return shopIconCache[key];
            }
            var iconSpec = CATEGORY_ICON[key] || DEFAULT_CATEGORY_ICON;
            var icon = L.divIcon({
                className: 'shop-marker',
                html: '<div class="shop-pin" style="background:' + iconSpec.color + '"><span>' + iconSpec.emoji + '</span></div><div class="shop-pin-point"></div>',
                iconSize: [36, 44],
                iconAnchor: [18, 44],
                popupAnchor: [0, -40],
            });
            shopIconCache[key] = icon;
            return icon;
        }

        shops.forEach(function (shop) {
            var marker = L.marker([shop.latitude, shop.longitude], { icon: shopIconFor(shop.category) }).addTo(map);
            marker.bindPopup(popupHtml(shop));
            markers.push(marker);
            bounds.push([shop.latitude, shop.longitude]);
        });

        if (bounds.length) {
            pendingMapView = { bounds: bounds };
        } else {
            pendingMapView = { center: [data.user_lat, data.user_lng], zoom: 13 };
        }
        // Only apply it immediately if the map is already visible --
        // otherwise Leaflet computes it against a hidden container and
        // gets it wrong (see showMap()), which is why the map used to open
        // on the wrong location.
        if (mapViewVisible) {
            applyPendingMapView();
        }
    }

    function applyPendingMapView() {
        if (!map || !pendingMapView) return;
        // Extra bottom padding (vs. top) so the fitted content -- and the
        // user's own location marker within it -- settles higher up in the
        // map instead of hugging the bottom edge.
        if (pendingMapView.bounds) {
            map.fitBounds(pendingMapView.bounds, {
                paddingTopLeft: [30, 30],
                paddingBottomRight: [30, 90],
                maxZoom: 15,
            });
        } else {
            map.setView(pendingMapView.center, pendingMapView.zoom);
            // No bounds to pad around here (just the user's point), so
            // nudge the view up by panning a fixed pixel amount instead.
            map.panBy([0, 100], { animate: false });
        }
    }

    function syncUrl(q) {
        // Keep the address bar in sync with the current search so that
        // pressing "back" from a product page returns here with the same
        // query and category filter still remembered.
        var url = new URL(window.location.href);
        if (q) {
            url.searchParams.set('q', q);
        } else {
            url.searchParams.delete('q');
        }
        if (selectedCategory) {
            url.searchParams.set('category', selectedCategory);
        } else {
            url.searchParams.delete('category');
        }
        history.replaceState(null, '', url);
    }

    // Bumped on every search() call so a slower, superseded request (e.g.
    // the saved-location search racing the GPS refinement right after it,
    // or a quick radius change) can tell it arrived late and skip
    // overwriting the list with results for a request that's no longer
    // current.
    var searchRequestId = 0;

    function search(options) {
        var silent = !!(options && options.silent);
        var q = productInput.value.trim();
        if (q.length === 1) {
            // Only block on 1 character -- 0 chars means "show nearest
            // shops", not an incomplete search.
            setStatus(messages.typeMore, false);
            return;
        }
        if (userLat === null || userLng === null) {
            setStatus(messages.needLocation, true);
            return;
        }

        syncUrl(q);

        // "silent" is used for the automatic background searches (saved
        // location on load, then the GPS refinement right after) so the
        // customer doesn't see a "Searching..." flash for something that
        // resolves almost instantly -- only an explicit search or radius
        // change shows the status text.
        if (!silent) {
            setStatus(q ? messages.searching : messages.finding, false);
        }

        var params = new URLSearchParams({
            lat: userLat,
            lng: userLng,
            radius: radiusSelect.value,
        });
        if (q) {
            params.set('q', q);
        }
        if (selectedCategory) {
            params.set('category', selectedCategory);
        }

        var requestId = ++searchRequestId;

        fetch(NEARBY_API_URL + '?' + params.toString())
            .then(function (res) { return res.json().then(function (data) { return { ok: res.ok, data: data }; }); })
            .then(function (result) {
                if (requestId !== searchRequestId) return;
                if (!result.ok) {
                    setStatus(result.data.message || messages.somethingWrong, true);
                    return;
                }
                setStatus('', false);
                renderShops(result.data);
            })
            .catch(function () {
                if (requestId !== searchRequestId) return;
                setStatus(messages.serverError, true);
            });
    }

    document.getElementById('nearbySearchForm').addEventListener('submit', function (e) {
        e.preventDefault();
        search();
    });
    radiusSelect.addEventListener('change', search);

    function requestBrowserLocation() {
        // Show results right away using the saved location (if we have
        // one) instead of making the customer wait on a fresh GPS fix --
        // this is what made "back" from a product page feel slow. The
        // fresh fix still runs in the background and quietly refines the
        // list (more accurate distances) once it resolves. Both calls are
        // silent -- no "Searching..." flash for something automatic.
        if (userLat !== null && userLng !== null) {
            search({ silent: true });
            // Flag that what's currently shown is the saved address, not a
            // live GPS fix -- cleared the moment a fresh fix arrives.
            // Silent geolocation failures (e.g. no HTTPS) would otherwise
            // leave the customer looking at a stale pin with no indication
            // it isn't their current location.
            usingSavedLocation = true;
            updateLocationBanner();
        }

        if (!navigator.geolocation) {
            return;
        }
        navigator.geolocation.getCurrentPosition(
            function (position) {
                if (applyPosition(position)) {
                    search({ silent: true });
                }
            },
            function () {
                // Permission denied / unavailable / blocked (e.g. the page
                // isn't served over HTTPS, which browsers require for
                // geolocation) -- always surface this, not just when
                // there's no saved fallback, so the customer knows the map
                // may not reflect where they actually are.
                if (userLat === null || userLng === null) {
                    setStatus(messages.enableLocation, true);
                } else {
                    usingSavedLocation = true;
                    updateLocationBanner();
                }
            },
            { enableHighAccuracy: true, timeout: 8000 }
        );
    }

    requestBrowserLocation();
}
