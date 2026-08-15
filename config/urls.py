"""
URL configuration for config project.

The `urlpatterns` list routes URLs to views. For more information please see:
    https://docs.djangoproject.com/en/dev/topics/http/urls/
Examples:
Function views
    1. Add an import:  from my_app import views
    2. Add a URL to urlpatterns:  path('', views.home, name='home')
Class-based views
    1. Add an import:  from other_app.views import Home
    2. Add a URL to urlpatterns:  path('', Home.as_view(), name='home')
Including another URLconf
    1. Import the include() function: from django.urls import include, path
    2. Add a URL to urlpatterns:  path('blog/', include('blog.urls'))
"""
from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.urls import path
from apps.accounts import views as accounts_views
from apps.shops import views as shops_views
from apps.products import views as products_views

urlpatterns = [
    path('admin/', admin.site.urls),

    # Customer auth
    path('signup/', accounts_views.signup_view, name='signup'),
    path('login/', accounts_views.login_view, name='login'),
    path('logout/', accounts_views.logout_view, name='logout'),
    path('home/', accounts_views.home_view, name='home'),
    path('category/<str:category>/', accounts_views.category_shops_view, name='category_shops'),
    path('deals/', accounts_views.customer_offers_view, name='customer_offers'),
    path('location/', accounts_views.location_permission_view, name='location_permission'),
    path('save-location/', accounts_views.save_location_view, name='save_location'),
    path('update-location/', accounts_views.update_location_view, name='update_location'),

    # Delivery addresses
    path('addresses/', accounts_views.manage_addresses_view, name='manage_addresses'),
    path('addresses/use-current/', accounts_views.use_current_location_view, name='use_current_location'),
    path('addresses/add/', accounts_views.add_address_view, name='add_address'),
    path('addresses/<int:pk>/edit/', accounts_views.edit_address_view, name='edit_address'),
    path('addresses/<int:pk>/select/', accounts_views.select_address_view, name='select_address'),
    path('addresses/<int:pk>/delete-confirm/', accounts_views.delete_address_confirm_view, name='delete_address_confirm'),
    path('addresses/<int:pk>/delete/', accounts_views.delete_address_view, name='delete_address'),

    # Shopkeeper auth
    path('shop/signup/', shops_views.shopkeeper_signup_view, name='shopkeeper_signup'),
    path('shop/login/', shops_views.shopkeeper_login_view, name='shopkeeper_login'),
    path('shop/logout/', shops_views.shopkeeper_logout_view, name='shopkeeper_logout'),
    path('shop/dashboard/', shops_views.shopkeeper_dashboard_view, name='shopkeeper_dashboard'),
    path('shop/pending/', shops_views.shopkeeper_pending_view, name='shopkeeper_pending'),
    path('products/add/', products_views.add_product_view, name='add_product'),
    path('products/', products_views.product_list_view, name='product_list'),
    path('products/<int:pk>/edit/', products_views.edit_product_view, name='edit_product'),
    path('products/<int:pk>/delete/', products_views.delete_product_view, name='delete_product'),
    path('product/<int:pk>/', accounts_views.product_detail_view, name='product_detail'),

    # Cart
    path('cart/', accounts_views.cart_view, name='cart'),
    path('cart/add/<int:pk>/', accounts_views.add_to_cart_view, name='add_to_cart'),
    path('cart/<int:pk>/update/', accounts_views.update_cart_item_view, name='update_cart_item'),
    path('cart/<int:pk>/remove/', accounts_views.remove_cart_item_view, name='remove_cart_item'),

    # Offers
    path('offers/', products_views.offer_list_view, name='offer_list'),
    path('offers/add/', products_views.add_offer_view, name='add_offer'),
    path('offers/<int:pk>/toggle/', products_views.toggle_offer_view, name='toggle_offer'),
    path('offers/<int:pk>/delete/', products_views.delete_offer_view, name='delete_offer'),

    path('category/<str:category>/', accounts_views.category_view, name='category_products'),
    path('checkout/', accounts_views.checkout_view, name='checkout'),
    path('checkout/success/', accounts_views.order_success_view, name='order_success'),
    path('my-orders/', accounts_views.my_orders_view, name='my_orders'),

]

if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)