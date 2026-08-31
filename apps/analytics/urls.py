"""URL routes for the analytics app.

Empty for now -- OfflineSale (this app's model) is managed entirely
through shop-owner-facing views that live in apps.shops (see
apps/shops/urls.py's 'shop/sales/' routes), not through any view of this
app's own. Kept as a real, importable urls.py with its own namespace so
config/urls.py can include() it uniformly with the other apps, and so a
future analytics-owned view (a dedicated reporting API, say) has
somewhere to go without another config/urls.py change.
"""
app_name = 'analytics'

urlpatterns = [
]
