from django.contrib import admin
from django.contrib.auth.admin import UserAdmin as DjangoUserAdmin

from .models import User


@admin.register(User)
class UserAdmin(DjangoUserAdmin):
    """Adapts Django's stock UserAdmin (built around username+first_name+
    last_name) to this project's mobile-number-only User.

    is_active is list_editable rather than buried in the change form --
    deactivating (not deleting) is how an account with order/sale history
    should be retired: Order.customer, Order.shopkeeper, and
    OfflineSale.shopkeeper are all on_delete=PROTECT (see their own
    models), so actually deleting such a User raises ProtectedError.
    Deactivating instead already fully blocks login on its own, with no
    code beyond this needed -- Django's own ModelBackend refuses to
    authenticate an inactive user.
    """
    ordering = ['mobile_number']
    list_display = ['mobile_number', 'email', 'is_customer', 'is_shop_owner', 'is_staff', 'is_active', 'date_joined']
    list_editable = ['is_active']
    list_filter = ['is_staff', 'is_superuser', 'is_active', 'groups']
    search_fields = ['mobile_number', 'email']

    fieldsets = (
        (None, {'fields': ('mobile_number', 'password')}),
        ('Personal info', {'fields': ('email',)}),
        ('Permissions', {'fields': ('is_active', 'is_staff', 'is_superuser', 'groups', 'user_permissions')}),
        ('Important dates', {'fields': ('last_login', 'date_joined')}),
    )
    add_fieldsets = (
        (None, {
            'classes': ('wide',),
            'fields': ('mobile_number', 'email', 'password1', 'password2'),
        }),
    )

    @admin.display(boolean=True)
    def is_customer(self, obj):
        return obj.is_customer

    @admin.display(boolean=True)
    def is_shop_owner(self, obj):
        return obj.is_shop_owner
