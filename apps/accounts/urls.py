"""URL routes for the accounts app -- split out of config/urls.py.

Included with namespace="accounts" from config/urls.py, so every name here
is reversed as 'accounts:name' ({% url 'accounts:name' %}, redirect('accounts:name'),
reverse('accounts:name')) everywhere else in the project -- see
config/urls.py for the include() list.
"""
from django.urls import path

from . import views

app_name = 'accounts'

urlpatterns = [
    # Starting animation
    path("", views.splash, name="splash"),
    # Language selection (shown once, right after splash)
    path("select-language/", views.select_language_view, name="select_language"),
    # Choose role
    path("landing/", views.landing_view, name="landing"),
    # Customer auth
    path('signup/', views.signup_view, name='signup'),
    path('login/', views.login_view, name='login'),
    path('forgot-password/', views.forgot_password_view, name='forgot_password'),
    path('verify-otp/', views.verify_otp_view, name='verify_otp'),
    path('resend-otp/', views.resend_otp_view, name='resend_otp'),
    path('reset-password/', views.reset_password_view, name='reset_password'),
    path('logout/', views.logout_view, name='logout'),
    path('home/', views.home_view, name='home'),
    path('home/search-suggestions/', views.product_search_suggestions_view, name='home_search_suggestions'),
    path('category/<str:category>/shops/', views.category_shops_view, name='category_shops'),
    path('deals/', views.customer_offers_view, name='customer_offers'),
    path('location/', views.location_permission_view, name='location_permission'),
    path('save-location/', views.save_location_view, name='save_location'),
    path('update-location/', views.update_location_view, name='update_location'),
    # Nearby shop map
    path('nearby/', views.nearby_shops_view, name='nearby_shops'),
    path('api/shops/nearby/', views.nearby_shops_api_view, name='nearby_shops_api'),
    path('shop/<int:pk>/products/', views.shop_products_view, name='shop_products'),
    # Delivery addresses
    path('addresses/', views.manage_addresses_view, name='manage_addresses'),
    path('addresses/use-current/', views.use_current_location_view, name='use_current_location'),
    path('addresses/add/', views.add_address_view, name='add_address'),
    path('addresses/<int:pk>/edit/', views.edit_address_view, name='edit_address'),
    path('addresses/<int:pk>/select/', views.select_address_view, name='select_address'),
    path('addresses/<int:pk>/delete-confirm/', views.delete_address_confirm_view, name='delete_address_confirm'),
    path('addresses/<int:pk>/delete/', views.delete_address_view, name='delete_address'),
    path('product/<int:pk>/', views.product_detail_view, name='product_detail'),
    # Cart
    path('cart/', views.cart_view, name='cart'),
    path('cart/add/<int:pk>/', views.add_to_cart_view, name='add_to_cart'),
    path('cart/<int:pk>/update/', views.update_cart_item_view, name='update_cart_item'),
    path('cart/<int:pk>/remove/', views.remove_cart_item_view, name='remove_cart_item'),
    path('category/<str:category>/', views.category_view, name='category_products'),
    path('checkout/', views.checkout_view, name='checkout'),
    path('checkout/success/', views.order_success_view, name='order_success'),
    path('my-orders/', views.my_orders_view, name='my_orders'),
    path('my-orders/<int:pk>/', views.order_detail_view, name='order_detail'),
    path('my-orders/<int:pk>/cancel/', views.cancel_order_view, name='cancel_order'),
    # Customer profile
    path('profile/', views.profile_view, name='profile'),
    path('profile/edit/', views.edit_profile_view, name='edit_profile'),
    path('profile/change-password/', views.change_password_view, name='change_password'),
    path('notifications/', views.notifications_view, name='notifications'),
    path('notifications/<int:pk>/delete/', views.delete_notification_view, name='delete_notification'),
    path('notifications/clear-confirm/', views.clear_notifications_confirm_view, name='clear_notifications_confirm'),
    path('notifications/clear/', views.clear_notifications_view, name='clear_notifications'),
]
