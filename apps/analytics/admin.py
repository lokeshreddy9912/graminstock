from django.contrib import admin
from .models import OfflineSale


class OfflineSaleAdmin(admin.ModelAdmin):
    list_display = [
        'product_name', 'shopkeeper', 'quantity', 'unit_price',
        'total_amount', 'sold_at', 'created_at',
    ]
    list_filter = ['shopkeeper', 'sold_at']
    search_fields = ['product_name', 'shopkeeper__shop_name', 'notes']
    readonly_fields = ['total_amount', 'created_at']


admin.site.register(OfflineSale, OfflineSaleAdmin)