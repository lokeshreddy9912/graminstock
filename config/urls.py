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
# Starting animation
    path("",accounts_views.splash, name="splash"),

    # Language selection (shown once, right after splash)
    path("select-language/", accounts_views.select_language_view, name="select_language"),

    # Choose role
    path("landing/", accounts_views.landing_view, name="landing"),

    # Customer auth
    path('signup/', accounts_views.signup_view, name='signup'),
    path('login/', accounts_views.login_view, name='login'),
    path('forgot-password/', accounts_views.forgot_password_view, name='forgot_password'),
    path('verify-otp/', accounts_views.verify_otp_view, name='verify_otp'),
    path('resend-otp/', accounts_views.resend_otp_view, name='resend_otp'),
    path('reset-password/', accounts_views.reset_password_view, name='reset_password'),
    path('logout/', accounts_views.logout_view, name='logout'),
    path('home/', accounts_views.home_view, name='home'),
    path('home/search-suggestions/', accounts_views.product_search_suggestions_view, name='home_search_suggestions'),
    path('category/<str:category>/shops/', accounts_views.category_shops_view, name='category_shops'),
    path('deals/', accounts_views.customer_offers_view, name='customer_offers'),
    path('location/', accounts_views.location_permission_view, name='location_permission'),
    path('save-location/', accounts_views.save_location_view, name='save_location'),
    path('update-location/', accounts_views.update_location_view, name='update_location'),



    # Nearby shop map
    path('nearby/', accounts_views.nearby_shops_view, name='nearby_shops'),
    path('api/shops/nearby/', accounts_views.nearby_shops_api_view, name='nearby_shops_api'),
    path('shop/<int:pk>/products/', accounts_views.shop_products_view, name='shop_products'),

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
    path('shop/forgot-password/', shops_views.shopkeeper_forgot_password_view, name='shopkeeper_forgot_password'),
    path('shop/verify-otp/', shops_views.shopkeeper_verify_otp_view, name='shopkeeper_verify_otp'),
    path('shop/resend-otp/', shops_views.shopkeeper_resend_otp_view, name='shopkeeper_resend_otp'),
    path('shop/reset-password/', shops_views.shopkeeper_reset_password_view, name='shopkeeper_reset_password'),
    path('shop/logout/', shops_views.shopkeeper_logout_view, name='shopkeeper_logout'),
    path('shop/dashboard/', shops_views.shopkeeper_dashboard_view, name='shopkeeper_dashboard'),
    path('shop/pending/', shops_views.shopkeeper_pending_view, name='shopkeeper_pending'),
    path('shop/orders/', shops_views.shop_orders_view, name='shop_orders'),
    path('shop/orders/<int:pk>/update/', shops_views.update_order_status_view, name='update_order_status'),
    path('shop/sales/', shops_views.sales_report_view, name='sales_report'),
    path('shop/sales/add/', shops_views.add_offline_sale_view, name='add_offline_sale'),


    # Shopkeeper profile
    path('shop/profile/', shops_views.shopkeeper_profile_view, name='shopkeeper_profile'),
    path('shop/profile/edit/', shops_views.shopkeeper_edit_profile_view, name='shopkeeper_edit_profile'),
    path('shop/profile/change-password/', shops_views.shopkeeper_change_password_view, name='shopkeeper_change_password'),
    path('shop/notifications/', shops_views.shop_notifications_view, name='shop_notifications'),
    path('shop/notifications/<int:pk>/delete/', shops_views.delete_shop_notification_view, name='delete_shop_notification'),
    path('shop/notifications/clear-confirm/', shops_views.clear_shop_notifications_confirm_view, name='clear_shop_notifications_confirm'),
    path('shop/notifications/clear/', shops_views.clear_shop_notifications_view, name='clear_shop_notifications'),

    path('products/add/', products_views.add_product_view, name='add_product'),
    path('products/', products_views.product_list_view, name='product_list'),

    path('products/<int:pk>/edit/', products_views.edit_product_view, name='edit_product'),
    path('products/<int:pk>/delete/', products_views.delete_product_view, name='delete_product'),
    path('product/<int:pk>/', accounts_views.product_detail_view, name='product_detail'),
    path('product/<int:pk>/notify-me/', products_views.notify_me_view, name='notify_me'),
    path('product/<int:pk>/notify-me/cancel/', products_views.cancel_notify_me_view, name='cancel_notify_me'),
    path('products/search-suggestions/', products_views.product_search_suggestions_view, name='product_search_suggestions'),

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
    path('my-orders/<int:pk>/', accounts_views.order_detail_view, name='order_detail'),
    path('my-orders/<int:pk>/cancel/', accounts_views.cancel_order_view, name='cancel_order'),

    # Customer profile
    path('profile/', accounts_views.profile_view, name='profile'),
    path('profile/edit/', accounts_views.edit_profile_view, name='edit_profile'),
    path('profile/change-password/', accounts_views.change_password_view, name='change_password'),
    path('notifications/', accounts_views.notifications_view, name='notifications'),
    path('notifications/<int:pk>/delete/', accounts_views.delete_notification_view, name='delete_notification'),
    path('notifications/clear-confirm/', accounts_views.clear_notifications_confirm_view, name='clear_notifications_confirm'),
    path('notifications/clear/', accounts_views.clear_notifications_view, name='clear_notifications'),

]

if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)