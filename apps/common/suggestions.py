"""Shared "live search" suggestion builder. The customer home page
(searching across all shops) and a shopkeeper's own product list (searching
their own catalog) both de-duplicate matched products by display label the
same way -- only the source queryset and the output fields differ.
"""


def build_product_suggestions(matches, include_extra=False):
    """De-duplicates `matches` (a Product queryset/iterable, already
    filtered and capped by the caller) by display label -- "name · brand"
    when there's a brand, else just the name -- and returns JSON-ready
    suggestion dicts. Pass include_extra=True to also include each
    product's pk and photo URL."""
    suggestions = []
    seen = set()
    for product in matches:
        label = f"{product.name} · {product.brand}" if product.brand else product.name
        if label in seen:
            continue
        seen.add(label)
        suggestion = {'label': label, 'value': product.name}
        if include_extra:
            suggestion['pk'] = product.pk
            suggestion['photo'] = product.photo.url if product.photo else ''
        suggestions.append(suggestion)
    return suggestions
