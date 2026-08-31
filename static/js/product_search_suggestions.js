// A plain debounced suggestions dropdown for a text input: type 2+
// characters, get a list of matches back, click one to fill the input and
// submit its form. Used by the shopkeeper's own product list search
// (simple text matches -- contrast with home_search_overlay.js's full
// customer-facing overlay, which shows photos and navigates on pick
// instead of submitting a form).
//
// suggestionsUrl: {% url 'products:product_search_suggestions' %}
function initProductSearchSuggestions(suggestionsUrl) {
    var searchInput = document.getElementById('searchInput');
    var suggestions = document.getElementById('suggestions');
    if (!searchInput) return;

    var searchTimer;
    // Bumped on every request so a slower, superseded response (from an
    // earlier, broader query) can tell it arrived late and skip
    // overwriting the suggestion list with results for the wrong query.
    var suggestionsRequestId = 0;

    searchInput.addEventListener('input', function () {
        clearTimeout(searchTimer);
        var value = this.value.trim();

        if (value.length < 2) {
            suggestions.innerHTML = '';
            suggestions.classList.remove('open');
            return;
        }

        searchTimer = setTimeout(function () {
            var requestId = ++suggestionsRequestId;

            fetch(suggestionsUrl + '?q=' + encodeURIComponent(value))
                .then(function (response) { return response.json(); })
                .then(function (data) {
                    if (requestId !== suggestionsRequestId) return;
                    suggestions.innerHTML = '';

                    var list = data.suggestions || [];
                    if (!list.length) {
                        suggestions.classList.remove('open');
                        return;
                    }

                    list.forEach(function (item) {
                        var div = document.createElement('div');
                        div.className = 'suggestion';
                        div.textContent = item.label || item.value;
                        div.addEventListener('click', function () {
                            searchInput.value = item.value || item.label;
                            searchInput.form.submit();
                        });
                        suggestions.appendChild(div);
                    });

                    suggestions.classList.add('open');
                })
                .catch(function () {
                    suggestions.classList.remove('open');
                });
        }, 250);
    });

    document.addEventListener('click', function (event) {
        if (!event.target.closest('.search-container')) {
            suggestions.classList.remove('open');
        }
    });
}
