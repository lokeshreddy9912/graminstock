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
    # district/state are properties resolved through `village` now (see
    # apps.shops.models.Shopkeeper), not real fields -- list_filter needs an
    # actual DB-queryable path, so filter through the FK chain instead.
    list_filter = [
        'is_approved', 'delivery_available', 'pickup_available',
        'village__panchayat__mandal__district', 'village__panchayat__mandal__district__state',
    ]
    autocomplete_fields = ['village']
    # mobile_number/email are properties resolved through `user` now, not
    # real fields -- search_fields needs an actual DB-queryable path.
    search_fields = ['shop_name', 'owner_name', 'user__mobile_number', 'user__email']


admin.site.register(Shopkeeper, ShopkeeperAdmin)