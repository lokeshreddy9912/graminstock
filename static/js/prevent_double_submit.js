// Disables a form's submit button right after its first submission, so a
// double-tap or a slow-network re-click can't fire the same POST twice.
// Opt in per-form with data-prevent-double-submit on the <form> itself.
//
// The AJAX-driven buttons elsewhere in the app (notify_me, add-to-cart,
// etc.) already disable themselves on click and re-enable on response --
// this is the equivalent guard for a plain <form method="POST"> submit,
// which has no response to re-enable on (the page navigates away).
(function () {
    document.addEventListener('submit', function (e) {
        var form = e.target;
        if (!form.hasAttribute('data-prevent-double-submit')) return;

        var btn = form.querySelector('button[type="submit"], input[type="submit"]');
        if (!btn || btn.disabled) return;

        btn.disabled = true;
        if (btn.tagName === 'BUTTON') {
            btn.dataset.originalText = btn.textContent;
            btn.textContent = btn.dataset.submittingText || btn.textContent;
        }
    });

    // If the browser restores this page from back/forward cache (the user
    // hit Back after submitting) instead of a fresh load, the button would
    // otherwise stay disabled forever with no submission ever having
    // reached this restored page.
    window.addEventListener('pageshow', function (e) {
        if (!e.persisted) return;
        document.querySelectorAll('form[data-prevent-double-submit] button[type="submit"]').forEach(function (btn) {
            btn.disabled = false;
            if (btn.dataset.originalText) btn.textContent = btn.dataset.originalText;
        });
    });
})();
