"""URL routes for the shops app -- split out of config/urls.py.

Included with namespace="shops" from config/urls.py, so every name here
is reversed as 'shops:name' ({% url 'shops:name' %}, redirect('shops:name'),
reverse('shops:name')) everywhere else in the project -- see
config/urls.py for the include() list.
"""
from django.urls import path

from . import views

app_name = 'shops'

urlpatterns = [
    # Shopkeeper auth
    path('shop/signup/', views.shopkeeper_signup_view, name='shopkeeper_signup'),
    path('shop/login/', views.shopkeeper_login_view, name='shopkeeper_login'),
    path('shop/forgot-password/', views.shopkeeper_forgot_password_view, name='shopkeeper_forgot_password'),
    path('shop/verify-otp/', views.shopkeeper_verify_otp_view, name='shopkeeper_verify_otp'),
    path('shop/resend-otp/', views.shopkeeper_resend_otp_view, name='shopkeeper_resend_otp'),
    path('shop/reset-password/', views.shopkeeper_reset_password_view, name='shopkeeper_reset_password'),
    path('shop/logout/', views.shopkeeper_logout_view, name='shopkeeper_logout'),
    path('shop/dashboard/', views.shopkeeper_dashboard_view, name='shopkeeper_dashboard'),
    path('shop/pending/', views.shopkeeper_pending_view, name='shopkeeper_pending'),
    path('shop/orders/', views.shop_orders_view, name='shop_orders'),
    path('shop/orders/<int:pk>/update/', views.update_order_status_view, name='update_order_status'),
    path('shop/sales/', views.sales_report_view, name='sales_report'),
    path('shop/sales/add/', views.add_offline_sale_view, name='add_offline_sale'),
    # Shopkeeper profile
    path('shop/profile/', views.shopkeeper_profile_view, name='shopkeeper_profile'),
    path('shop/profile/edit/', views.shopkeeper_edit_profile_view, name='shopkeeper_edit_profile'),
    path('shop/profile/change-password/', views.shopkeeper_change_password_view, name='shopkeeper_change_password'),
    path('shop/notifications/', views.shop_notifications_view, name='shop_notifications'),
    path('shop/notifications/<int:pk>/delete/', views.delete_shop_notification_view, name='delete_shop_notification'),
    path('shop/notifications/clear-confirm/', views.clear_shop_notifications_confirm_view, name='clear_shop_notifications_confirm'),
    path('shop/notifications/clear/', views.clear_shop_notifications_view, name='clear_shop_notifications'),
]
