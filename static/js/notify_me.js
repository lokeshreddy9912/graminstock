// "Notify me when back in stock" -- one delegated click handler on
// document.body catches every `.notify-btn` on the page (there can be many,
// one per out-of-stock product card), so this works the same whether the
// page has one button or fifty, with nothing to wire up per-card.
//
// Each button carries the state this needs as data attributes:
//   data-product-id  -- which product.
//   data-mode         -- 'notify' (subscribe) or 'cancel' (unsubscribe);
//                        flipped after each successful request.
// Optional data-subscribed-label / data-notify-label override the button
// text used for the two states (defaults match the original wording).
//
// Was duplicated near-identically across the home, category, category-shops
// and shop-products pages (and, in a differently-shaped single-button form,
// the product-detail page).
//
// initNotifyMe(notifyUrlTemplate, cancelUrlTemplate) -- each template is a
// URL with a placeholder product pk of 0 (e.g. "/product/0/notify-me/"),
// exactly what {% url 'products:notify_me' 0 %} renders -- swapped for the
// real pk via string replace, same as every page already did inline.
function initNotifyMe(notifyUrlTemplate, cancelUrlTemplate) {
    var csrfElement = document.querySelector('#csrfForm [name=csrfmiddlewaretoken]');
    if (!csrfElement) return;
    var csrfToken = csrfElement.value;

    document.body.addEventListener('click', function (e) {
        var btn = e.target.closest('.notify-btn');
        if (!btn) return;

        var mode = btn.dataset.mode;
        var pk = btn.dataset.productId;
        var url = (mode === 'cancel' ? cancelUrlTemplate : notifyUrlTemplate).replace('/0/', '/' + pk + '/');
        var notifyLabel = btn.dataset.notifyLabel || 'Notify Me';
        var subscribedLabel = btn.dataset.subscribedLabel || 'Notifying ✓';

        btn.disabled = true;
        var originalText = btn.textContent;
        btn.textContent = mode === 'cancel' ? 'Cancelling...' : 'Submitting...';

        var formData = new FormData();
        formData.append('csrfmiddlewaretoken', csrfToken);

        fetch(url, {
            method: 'POST',
            headers: { 'X-Requested-With': 'XMLHttpRequest' },
            body: formData,
        })
            .then(function (res) { return res.json(); })
            .then(function (data) {
                btn.disabled = false;
                if (data.status === 'ok') {
                    if (mode === 'cancel') {
                        btn.dataset.mode = 'notify';
                        btn.classList.remove('subscribed');
                        btn.textContent = notifyLabel;
                    } else {
                        btn.dataset.mode = 'cancel';
                        btn.classList.add('subscribed');
                        btn.textContent = subscribedLabel;
                    }
                } else if (data.status === 'already_in_stock') {
                    btn.textContent = 'Back in stock!';
                } else {
                    btn.textContent = originalText;
                    alert(data.message || 'Something went wrong');
                }
            })
            .catch(function () {
                btn.disabled = false;
                btn.textContent = originalText;
                alert('Network error - please try again');
            });
    });
}
