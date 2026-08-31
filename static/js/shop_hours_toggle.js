// The delivery-available / pickup-available yes-no toggles on the
// shopkeeper signup and edit-profile forms -- both pages use the exact
// same field/label ids, so this needed no per-page configuration, unlike
// most of the other extracted modules.
function initShopHoursToggle() {
    var yesRadio = document.querySelector('input[name="delivery_available"][value="yes"]');
    var noRadio = document.querySelector('input[name="delivery_available"][value="no"]');
    var yesLabel = document.getElementById('delivery_yes_label');
    var noLabel = document.getElementById('delivery_no_label');
    var radiusWrap = document.getElementById('delivery_radius_wrap');
    var radiusInput = document.getElementById('delivery_radius_km');

    function updateDeliveryUI() {
        yesLabel.classList.toggle('selected', yesRadio.checked);
        noLabel.classList.toggle('selected', noRadio.checked);

        if (yesRadio.checked) {
            radiusWrap.style.display = 'block';
            radiusInput.setAttribute('required', 'required');
        } else {
            radiusWrap.style.display = 'none';
            radiusInput.removeAttribute('required');
            radiusInput.value = '';
        }
    }

    yesRadio.addEventListener('change', updateDeliveryUI);
    noRadio.addEventListener('change', updateDeliveryUI);
    updateDeliveryUI();

    var pickupYesRadio = document.querySelector('input[name="pickup_available"][value="yes"]');
    var pickupNoRadio = document.querySelector('input[name="pickup_available"][value="no"]');
    var pickupYesLabel = document.getElementById('pickup_yes_label');
    var pickupNoLabel = document.getElementById('pickup_no_label');

    function updatePickupUI() {
        pickupYesLabel.classList.toggle('selected', pickupYesRadio.checked);
        pickupNoLabel.classList.toggle('selected', pickupNoRadio.checked);
    }

    pickupYesRadio.addEventListener('change', updatePickupUI);
    pickupNoRadio.addEventListener('change', updatePickupUI);
    updatePickupUI();
}
