// Add-to-cart and the quantity stepper on the product detail page: submits
// the "Add to Cart" form over AJAX instead of a full page reload, then
// swaps it for a +/- stepper once the item is in the cart. Product-detail
// only -- the cart page itself uses plain form POSTs (no AJAX), since
// there's no single "current product" state to update in place there.
//
// updateUrlTemplate: a URL with a placeholder cart-item pk of 999999 (what
// {% url 'accounts:update_cart_item' 999999 %} renders), swapped for the
// real id via string replace once an item is actually in the cart.
function initProductCartActions(updateUrlTemplate) {
    var addToCartWrap = document.getElementById('addToCartWrap');
    var form = document.getElementById('addToCartForm');
    var btn = document.getElementById('addToCartBtn');
    var cartBadge = document.getElementById('cartBadge');
    var viewCartBar = document.getElementById('viewCartBar');
    var viewCartCount = document.getElementById('viewCartCount');

    var qtyStepperOuter = document.getElementById('qtyStepperOuter');
    var qtyStepperWrap = document.getElementById('qtyStepperWrap');
    var qtyValue = document.getElementById('qtyValue');
    var qtyDecreaseBtn = document.getElementById('qtyDecreaseBtn');
    var qtyIncreaseBtn = document.getElementById('qtyIncreaseBtn');

    function updateCartUi(cartCount) {
        cartBadge.textContent = cartCount;
        cartBadge.classList.toggle('show', cartCount > 0);
        viewCartCount.textContent = cartCount + (cartCount === 1 ? ' item in cart' : ' items in cart');
        viewCartBar.classList.toggle('show', cartCount > 0);
    }

    function handleAddSubmit(e) {
        e.preventDefault();
        btn.disabled = true;
        btn.textContent = 'Adding...';

        fetch(form.action, {
            method: 'POST',
            headers: { 'X-Requested-With': 'XMLHttpRequest' },
            body: new FormData(form),
        })
            .then(function (res) { return res.json(); })
            .then(function (data) {
                btn.disabled = false;
                btn.textContent = 'Add to Cart';
                if (data.status === 'ok') {
                    updateCartUi(data.cart_count);
                    // Swap the "Add to Cart" button for the quantity
                    // stepper now that this product is in the cart.
                    qtyStepperWrap.dataset.itemId = data.cart_item_id;
                    qtyValue.textContent = data.quantity;
                    addToCartWrap.style.display = 'none';
                    qtyStepperOuter.style.display = 'flex';
                } else {
                    alert(data.message || 'Could not add to cart');
                }
            })
            .catch(function () {
                // Network/JS failure: fall back to a normal form submit
                form.removeEventListener('submit', handleAddSubmit);
                form.submit();
            });
    }

    var qtyUpdateInFlight = false;

    function updateQty(action) {
        var itemId = qtyStepperWrap.dataset.itemId;
        // Also blocks a second tap while one update is still in flight --
        // without this, rapid +/- taps race and whichever response lands
        // last "wins", leaving the displayed quantity out of sync with
        // what the server actually holds.
        if (!itemId || qtyUpdateInFlight) return;

        qtyUpdateInFlight = true;
        qtyIncreaseBtn.disabled = true;
        qtyDecreaseBtn.disabled = true;

        fetch(updateUrlTemplate.replace('999999', itemId), {
            method: 'POST',
            headers: {
                'X-Requested-With': 'XMLHttpRequest',
                'X-CSRFToken': form.querySelector('[name=csrfmiddlewaretoken]').value,
            },
            body: new URLSearchParams({ action: action }),
        })
            .then(function (res) { return res.json(); })
            .then(function (data) {
                qtyUpdateInFlight = false;
                qtyIncreaseBtn.disabled = false;
                qtyDecreaseBtn.disabled = false;
                if (data.status !== 'ok') {
                    alert(data.message || 'Could not update quantity');
                    return;
                }
                updateCartUi(data.cart_count);
                if (data.removed) {
                    // Quantity hit zero -- go back to showing the plain
                    // "Add to Cart" button.
                    qtyStepperOuter.style.display = 'none';
                    addToCartWrap.style.display = 'block';
                } else {
                    qtyValue.textContent = data.quantity;
                }
            })
            .catch(function () {
                qtyUpdateInFlight = false;
                qtyIncreaseBtn.disabled = false;
                qtyDecreaseBtn.disabled = false;
                alert('Could not update quantity. Please try again.');
            });
    }

    form.addEventListener('submit', handleAddSubmit);
    qtyIncreaseBtn.addEventListener('click', function () { updateQty('increase'); });
    qtyDecreaseBtn.addEventListener('click', function () { updateQty('decrease'); });
}
