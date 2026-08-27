"""Small shared HTTP-request helpers."""


def is_ajax(request):
    """True if this request was made via fetch()/XMLHttpRequest with the
    conventional X-Requested-With header (jQuery and this app's own JS
    both set it), rather than a plain form submission/navigation."""
    return request.headers.get('X-Requested-With') == 'XMLHttpRequest'
