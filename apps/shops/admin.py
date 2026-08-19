from django.contrib import admin
from apps.shops.models import Shopkeeper


class ShopkeeperAdmin(admin.ModelAdmin):
    list_display = [
        'shop_name', 'owner_name', 'mobile_number', 'email',
        'village', 'mandal', 'district', 'state', 'pincode',
        'opening_time', 'closing_time', 'delivery_available', 'delivery_radius_km', 'pickup_available',
        'is_approved', 'created_at',
    ]
    list_editable = ['is_approved']
    list_filter = ['is_approved', 'delivery_available', 'pickup_available', 'district', 'state']


admin.site.register(Shopkeeper, ShopkeeperAdmin)