from django.conf import settings


class NoCacheStaticFilesMiddleware:
    """In DEBUG, tells the browser to always revalidate static files
    (CSS/JS/images) with the server instead of trusting its own cache.

    Django's dev-server static serving (django.views.static.serve, used
    under the hood when DEBUG=True) sends Last-Modified/ETag but no
    Cache-Control header. With nothing telling it otherwise, a browser is
    free to apply its own heuristic freshness lifetime -- which can hold
    onto a stale CSS/JS file for a surprisingly long time after it's been
    edited, making a real fix look like it isn't taking effect. This
    forces a conditional GET (If-Modified-Since) on every request instead,
    so an edited file is picked up on the very next load.

    No-ops outside DEBUG, where static files are expected to be served by
    a real web server/CDN with its own (correct) caching strategy.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        if settings.DEBUG and request.path.startswith(settings.STATIC_URL):
            response['Cache-Control'] = 'no-cache'
        return response
