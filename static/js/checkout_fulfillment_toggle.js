// Checkout's per-shop delivery/pickup radio toggle: highlights whichever
// label ("Delivery" / "Self Pickup") is currently selected for each shop
// in the order. Only shops with group.choice_required render a toggle at
// all (see checkout.html) -- shops that only offer one fulfillment method
// get a hidden input instead, with nothing here to wire up for them.
function initCheckoutFulfillmentToggle() {
    document.querySelectorAll('.fulfillment-toggle').forEach(function (toggle) {
        var shopId = toggle.getAttribute('data-shop');
        var deliveryRadio = toggle.querySelector('input[value="delivery"]');
        var pickupRadio = toggle.querySelector('input[value="pickup"]');
        var deliveryLabel = document.getElementById('delivery_label_' + shopId);
        var pickupLabel = document.getElementById('pickup_label_' + shopId);

        function update() {
            deliveryLabel.classList.toggle('selected', deliveryRadio.checked);
            pickupLabel.classList.toggle('selected', pickupRadio.checked);
        }
        deliveryRadio.addEventListener('change', update);
        pickupRadio.addEventListener('change', update);
    });
}
