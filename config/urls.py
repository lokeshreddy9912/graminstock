"""
URL configuration for config project.

Routes are split one urls.py per app (apps/accounts/urls.py,
apps/shops/urls.py, apps/products/urls.py, apps/analytics/urls.py,
apps/geography/urls.py) and included here, each under its own
app_name-derived namespace -- so every reference elsewhere in the
project is 'appname:url_name' ({% url 'accounts:login' %},
redirect('shops:shopkeeper_login'), reverse('products:product_list')),
never a bare name. This file only wires the include()s together; it
doesn't define any app route itself.

For more information please see:
    https://docs.djangoproject.com/en/dev/topics/http/urls/
"""
from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.urls import include, path

urlpatterns = [
    path('admin/', admin.site.urls),

    path('', include('apps.accounts.urls', namespace='accounts')),
    path('', include('apps.shops.urls', namespace='shops')),
    path('', include('apps.products.urls', namespace='products')),
    path('', include('apps.analytics.urls', namespace='analytics')),
    path('', include('apps.geography.urls', namespace='geography')),
]

if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
