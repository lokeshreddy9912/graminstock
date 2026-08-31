// The home page's full-screen product/category search: tapping the search
// box opens an overlay showing quick picks until 2+ characters are typed,
// then live suggestions (with photos) fetched from the search-suggestions
// endpoint; picking one navigates straight to that product.
//
// suggestionsUrl: {% url 'accounts:home_search_suggestions' %}
// productDetailUrlTemplate: a URL with a placeholder pk of 0 (what
//   {% url 'accounts:product_detail' 0 %} renders), swapped for the real
//   pk via string replace when a suggestion is picked.
function initHomeSearchOverlay(suggestionsUrl, productDetailUrlTemplate) {
    var searchInput = document.getElementById('searchInput');
    var searchForm = document.getElementById('searchForm');
    var searchWrap = document.querySelector('.search-wrap');
    var overlay = document.getElementById('searchOverlay');
    var overlaySearchSlot = document.getElementById('overlaySearchSlot');
    var overlayBack = document.getElementById('overlayBack');
    var overlayResults = document.getElementById('overlayResults');
    var overlayEmptyState = document.getElementById('overlayEmptyState');

    var debounceTimer = null;
    // Bumped on every renderForCurrentQuery() call so a slower, superseded
    // response (from an earlier, broader query) can tell it arrived late
    // and skip overwriting the suggestion list with results for the wrong
    // query.
    var suggestionsRequestId = 0;

    function openOverlay() {
        overlaySearchSlot.appendChild(searchForm);
        overlay.classList.add('open');
        document.body.style.overflow = 'hidden';
        searchInput.focus();
        renderForCurrentQuery();
    }

    function closeOverlay() {
        searchWrap.appendChild(searchForm);
        overlay.classList.remove('open');
        document.body.style.overflow = '';
        searchInput.blur();
    }

    function renderForCurrentQuery() {
        var query = searchInput.value.trim();
        if (query.length < 2) {
            overlayResults.classList.remove('open');
            overlayEmptyState.style.display = '';
            return;
        }
        overlayEmptyState.style.display = 'none';
        overlayResults.classList.add('open');

        var requestId = ++suggestionsRequestId;

        fetch(suggestionsUrl + '?q=' + encodeURIComponent(query))
            .then(function (res) { return res.ok ? res.json() : { suggestions: [] }; })
            .then(function (data) {
                if (requestId !== suggestionsRequestId) return;
                renderOverlaySuggestions(data.suggestions || []);
            })
            .catch(function () {
                if (requestId !== suggestionsRequestId) return;
                renderOverlaySuggestions([]);
            });
    }

    function renderOverlaySuggestions(suggestions) {
        if (!suggestions.length) {
            overlayResults.innerHTML = '<div class="overlay-suggestion-empty">No matches yet — try a different word, or press Enter to search anyway.</div>';
            return;
        }
        overlayResults.innerHTML = suggestions.map(function (s) {
            return '<div class="overlay-suggestion-item" data-value="' + s.value.replace(/"/g, '&quot;') + '" data-pk="' + s.pk + '">' +
                (s.photo
                    ? '<img class="overlay-suggestion-thumb" src="' + s.photo + '" alt="' + s.label.replace(/"/g, '&quot;') + '">'
                    : '<div class="overlay-suggestion-noimg"><svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><circle cx="11" cy="11" r="8"/><path d="m21 21-4.3-4.3"/></svg></div>') +
                '<span>' + s.label + '</span></div>';
        }).join('');

        overlayResults.querySelectorAll('.overlay-suggestion-item').forEach(function (el) {
            el.addEventListener('click', function () {
                window.location.href = productDetailUrlTemplate.replace('/0/', '/' + this.dataset.pk + '/');
            });
        });
    }

    searchInput.addEventListener('focus', openOverlay);
    overlayBack.addEventListener('click', closeOverlay);

    searchInput.addEventListener('input', function () {
        clearTimeout(debounceTimer);
        debounceTimer = setTimeout(renderForCurrentQuery, 250);
    });

    searchInput.addEventListener('keydown', function (e) {
        if (e.key === 'Escape') {
            closeOverlay();
        }
    });
}
