from django.contrib import admin
from .models import Product, Offer


class ProductAdmin(admin.ModelAdmin):
    list_display = ['name', 'brand', 'shopkeeper', 'category', 'price', 'stock', 'low_stock_threshold', 'created_at']
    list_filter = ['category', 'shopkeeper']
    search_fields = ['name', 'brand', 'shopkeeper__shop_name']


class OfferAdmin(admin.ModelAdmin):
    list_display = ['title', 'shopkeeper', 'product', 'discount_percent', 'start_date', 'end_date', 'is_active']
    list_filter = ['is_active', 'shopkeeper']
    search_fields = ['title', 'shopkeeper__shop_name']


admin.site.register(Product, ProductAdmin)
admin.site.register(Offer, OfferAdmin)