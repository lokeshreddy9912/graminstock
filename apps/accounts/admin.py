from django.contrib import admin
from django.utils.html import format_html
from apps.accounts.models import Customer, Address, Order, OrderItem




class CustomerAdmin(admin.ModelAdmin):
    list_display = ['name', 'mobile_number', 'email', 'address', 'view_on_map', 'location_updated_at', 'created_at']
    # mobile_number/email are properties resolved through `user` now, not
    # real fields -- search_fields needs an actual DB-queryable path.
    search_fields = ['name', 'user__mobile_number', 'user__email']

    def view_on_map(self, obj):
        if obj.latitude and obj.longitude:
            url = f"https://www.google.com/maps?q={obj.latitude},{obj.longitude}"
            return format_html('<a href="{}" target="_blank">📍 View</a>', url)
        return "Not captured"
    view_on_map.short_description = "Location"

admin.site.register(Customer, CustomerAdmin)


class AddressAdmin(admin.ModelAdmin):
    list_display = ['customer', 'label', 'full_address', 'is_selected', 'created_at']
    list_filter = ['label', 'is_selected']

admin.site.register(Address, AddressAdmin)


class OrderItemInline(admin.TabularInline):
    model = OrderItem
    extra = 0
    readonly_fields = ['product', 'product_name', 'unit_price', 'quantity']


class OrderAdmin(admin.ModelAdmin):
    list_display = ['id', 'customer', 'shopkeeper', 'payment_method', 'status', 'total_amount', 'created_at']
    list_filter = ['status', 'payment_method']
    readonly_fields = ['payment_method']
    inlines = [OrderItemInline]

admin.site.register(Order, OrderAdmin)