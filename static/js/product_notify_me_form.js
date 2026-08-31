// The product detail page's own "Notify Me" -- a single dedicated form for
// *this* product, toggling between its two possible actions (subscribe /
// cancel) by swapping the form's action URL, with a graceful fallback to a
// real form submit if the AJAX request itself fails outright (there's no
// other page for the customer to end up on if this silently does nothing).
//
// Contrast with notify_me.js, used everywhere else out-of-stock buttons
// appear (home, category, category-shops, shop-products): those are
// plain buttons (no underlying form to submit as a fallback), and there
// can be many on one page, so a single delegated click handler covers
// all of them by data-product-id. This page only ever has the one.
function initProductNotifyMeForm(notifyUrl, cancelUrl) {
    var form = document.getElementById('notifyMeForm');
    var btn = document.getElementById('notifyMeBtn');

    function setMode(mode) {
        if (mode === 'cancel') {
            form.action = cancelUrl;
            form.dataset.mode = 'cancel';
            btn.textContent = "🔔 We'll notify you — Cancel";
            btn.classList.add('subscribed');
        } else {
            form.action = notifyUrl;
            form.dataset.mode = 'notify';
            btn.textContent = '🔔 Notify Me When Available';
            btn.classList.remove('subscribed');
        }
    }

    function handleSubmit(e) {
        e.preventDefault();
        var mode = form.dataset.mode;
        btn.disabled = true;
        btn.textContent = mode === 'cancel' ? 'Cancelling...' : 'Submitting...';

        fetch(form.action, {
            method: 'POST',
            headers: { 'X-Requested-With': 'XMLHttpRequest' },
            body: new FormData(form),
        })
            .then(function (res) { return res.json(); })
            .then(function (data) {
                btn.disabled = false;
                if (data.status === 'ok') {
                    setMode(mode === 'cancel' ? 'notify' : 'cancel');
                } else if (data.status === 'already_in_stock') {
                    btn.textContent = 'Back in stock!';
                } else {
                    setMode(mode);
                    alert(data.message || 'Something went wrong');
                }
            })
            .catch(function () {
                // Network/JS failure: fall back to a normal form submit
                form.removeEventListener('submit', handleSubmit);
                form.submit();
            });
    }

    form.addEventListener('submit', handleSubmit);
}
