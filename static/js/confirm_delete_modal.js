// A "Delete X?" confirmation overlay shared by the product list and offer
// list pages -- each has its own row-per-item delete forms
// (id="delete-form-<pk>"), and opens this same modal instead of deleting
// immediately on click. Each delete trigger calls window.openDeleteModal(pk,
// title) (e.g. via onclick="openDeleteModal({{ item.pk }}, '{{ item.name }}')"
// -- the pk and title still have to come from Django, so that part stays in
// the template); openDeleteModal/closeDeleteModal are attached to `window`
// so those inline onclick= handlers can still reach them.
//
// options:
//   modalId       -- the modal container's id, default 'deleteModal'.
//   titleId       -- the "Delete X?" text element's id inside it, default
//                     'deleteModalTitle'.
//   confirmId     -- the confirm button's id, default 'deleteModalConfirm'.
//   openClass     -- the CSS class that shows the modal, default 'open'.
//   titleTemplate -- the modal's title text, already translated server-side
//                     (this file is plain static JS with no access to
//                     Django's {% trans %}) -- '__NAME__' in it (if
//                     present) is replaced with the item's own name/title
//                     passed to openDeleteModal(pk, name); a template with
//                     no '__NAME__' at all (e.g. a generic "Delete this
//                     offer?") is shown as-is. Falls back to the original
//                     hardcoded English if not given.
// (The product list and offer list pages don't quite agree on any of
// these, having each grown their own copy of this before it was shared.)
function initConfirmDeleteModal(options) {
    options = options || {};
    var openClass = options.openClass || 'open';
    var titleTemplate = options.titleTemplate || 'Delete __NAME__?';
    var pendingDeletePk = null;
    var modal = document.getElementById(options.modalId || 'deleteModal');
    var title = document.getElementById(options.titleId || 'deleteModalTitle');
    var confirmBtn = document.getElementById(options.confirmId || 'deleteModalConfirm');

    window.openDeleteModal = function (pk, name) {
        pendingDeletePk = pk;
        title.textContent = titleTemplate.replace('__NAME__', name);
        modal.classList.add(openClass);
    };

    window.closeDeleteModal = function () {
        pendingDeletePk = null;
        modal.classList.remove(openClass);
    };

    confirmBtn.addEventListener('click', function () {
        if (!pendingDeletePk) return;
        var form = document.getElementById('delete-form-' + pendingDeletePk);
        if (form) form.submit();
    });

    modal.addEventListener('click', function (e) {
        if (e.target === modal) window.closeDeleteModal();
    });
}
