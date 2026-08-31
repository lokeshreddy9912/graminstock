from django.contrib import admin
from .models import ProductCategory, Product, ShopProduct, Offer
from .views import _prepare_product_photo


@admin.register(ProductCategory)
class ProductCategoryAdmin(admin.ModelAdmin):
    list_display = ['name', 'key']
    search_fields = ['name', 'key']
    prepopulated_fields = {'key': ('name',)}


@admin.register(Product)
class ProductAdmin(admin.ModelAdmin):
    """The shared catalogue -- administrators only. Shopkeepers never see
    this; they manage their own ShopProduct rows instead (see
    ShopProductAdmin and apps.products.views)."""
    list_display = ['name', 'brand', 'category', 'created_at']
    list_filter = ['category']
    search_fields = ['name', 'brand']

    def save_model(self, request, obj, form, change):
        # Same auto-trim/square processing product photos always got when
        # shopkeepers uploaded them directly -- still worth applying now
        # that a catalogue photo comes from an administrator instead.
        uploaded = form.cleaned_data.get('photo')
        if uploaded:
            obj.photo = _prepare_product_photo(uploaded)
        super().save_model(request, obj, form, change)


@admin.register(ShopProduct)
class ShopProductAdmin(admin.ModelAdmin):
    list_display = [
        'product', 'shopkeeper', 'price', 'stock', 'low_stock_threshold',
        'is_active', 'is_available', 'availability_updated_at', 'created_at',
    ]
    list_filter = ['is_active', 'is_available', 'product__category', 'shopkeeper']
    search_fields = ['product__name', 'product__brand', 'shopkeeper__shop_name']
    autocomplete_fields = ['product']


class OfferAdmin(admin.ModelAdmin):
    list_display = ['title', 'shopkeeper', 'product', 'discount_percent', 'start_date', 'end_date', 'is_active']
    list_filter = ['is_active', 'shopkeeper']
    search_fields = ['title', 'shopkeeper__shop_name']


admin.site.register(Offer, OfferAdmin)
