"""URL routes for the products app -- split out of config/urls.py.

Included with namespace="products" from config/urls.py, so every name here
is reversed as 'products:name' ({% url 'products:name' %}, redirect('products:name'),
reverse('products:name')) everywhere else in the project -- see
config/urls.py for the include() list.
"""
from django.urls import path

from . import views

app_name = 'products'

urlpatterns = [
    path('products/add/', views.add_product_view, name='add_product'),
    path('products/', views.product_list_view, name='product_list'),
    path('products/<int:pk>/edit/', views.edit_product_view, name='edit_product'),
    path('products/<int:pk>/delete/', views.delete_product_view, name='delete_product'),
    path('product/<int:pk>/notify-me/', views.notify_me_view, name='notify_me'),
    path('product/<int:pk>/notify-me/cancel/', views.cancel_notify_me_view, name='cancel_notify_me'),
    path('products/search-suggestions/', views.product_search_suggestions_view, name='product_search_suggestions'),
    # Offers
    path('offers/', views.offer_list_view, name='offer_list'),
    path('offers/add/', views.add_offer_view, name='add_offer'),
    path('offers/<int:pk>/toggle/', views.toggle_offer_view, name='toggle_offer'),
    path('offers/<int:pk>/delete/', views.delete_offer_view, name='delete_offer'),
]
