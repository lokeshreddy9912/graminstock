// The offline-sale form's catalog-product picker: auto-fills the name +
// price fields (and locks the name field) when a shop's own catalog
// product is picked, and clears/unlocks them again when switching back
// to a manual entry -- otherwise a shopkeeper typing a new name could
// submit it at the old product's price without noticing.
function initOfflineSaleProductAutofill() {
    document.getElementById('product').addEventListener('change', function () {
        var opt = this.options[this.selectedIndex];
        var nameField = document.getElementById('product_name');
        var priceField = document.getElementById('unit_price');
        if (this.value) {
            nameField.value = opt.textContent.replace(/\s*\(\d+ in stock\)$/, '');
            nameField.readOnly = true;
            if (opt.dataset.price) { priceField.value = opt.dataset.price; }
        } else {
            nameField.value = '';
            nameField.readOnly = false;
            priceField.value = '';
        }
    });
}
