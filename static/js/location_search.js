// Wires up a "Search location" text input (id="location-search-input") with
// live OpenStreetMap suggestions (dropped into id="location-suggestions").
// Picking a suggestion fills the given address textarea and hidden lat/lng
// fields. Shared by the address-list "add address" form and the edit-address
// page, which both offer the same search-and-pin flow.
function initLocationSearch(options) {
    const searchInput = document.getElementById('location-search-input');
    const suggestionsBox = document.getElementById('location-suggestions');
    const addressTextarea = document.getElementById(options.addressFieldId || 'full-address-textarea');
    const latField = document.getElementById(options.latFieldId);
    const lngField = document.getElementById(options.lngFieldId);
    let searchTimer = null;
    // Bumped on every request that actually fires (after the debounce), so
    // a slower-resolving older query can't overwrite what a newer one
    // already rendered -- same guard reverse_geocode.js uses for the
    // equivalent race.
    let searchToken = 0;

    function closeSuggestions() {
        suggestionsBox.classList.remove('open');
        suggestionsBox.innerHTML = '';
    }

    searchInput.addEventListener('input', function () {
        const query = searchInput.value.trim();
        clearTimeout(searchTimer);

        if (query.length < 3) {
            closeSuggestions();
            return;
        }

        searchTimer = setTimeout(function () {
            const myToken = ++searchToken;
            fetch(`https://nominatim.openstreetmap.org/search?format=json&addressdetails=1&limit=6&countrycodes=in&q=${encodeURIComponent(query)}`)
                .then(res => res.json())
                .then(results => {
                    if (myToken !== searchToken) return; // a newer search already won

                    suggestionsBox.innerHTML = '';

                    if (!results.length) {
                        suggestionsBox.innerHTML = '<div class="no-results">No matching places found</div>';
                        suggestionsBox.classList.add('open');
                        return;
                    }

                    results.forEach(function (place) {
                        const item = document.createElement('div');
                        item.className = 'suggestion';
                        item.textContent = place.display_name;
                        item.addEventListener('click', function () {
                            searchInput.value = place.display_name;
                            addressTextarea.value = place.display_name;
                            latField.value = place.lat;
                            lngField.value = place.lon;
                            closeSuggestions();
                        });
                        suggestionsBox.appendChild(item);
                    });
                    suggestionsBox.classList.add('open');
                })
                .catch(() => {
                    if (myToken === searchToken) closeSuggestions();
                });
        }, 400);
    });

    document.addEventListener('click', function (e) {
        if (!suggestionsBox.contains(e.target) && e.target !== searchInput) {
            closeSuggestions();
        }
    });
}
