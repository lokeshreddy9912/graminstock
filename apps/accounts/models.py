from django.conf import settings
from django.db import models
from django.utils.translation import gettext_lazy as _


class Customer(models.Model):
    """A customer's profile -- login identity (mobile number), password,
    and OTP-reset state all live on the linked User now (see
    apps.users.models.User); this only holds what's actually about being
    a customer. primary_key=True on `user` means Customer.pk IS the
    linked User's pk (a person can also hold a Shopkeeper profile under
    that same pk, if they're also a shop owner)."""
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, primary_key=True, related_name='customer')
    name = models.CharField(max_length=100)
    latitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    longitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    address = models.TextField(blank=True, default='')
    location_updated_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=models.Q(latitude__isnull=True) | models.Q(latitude__gte=-90, latitude__lte=90),
                name='customer_latitude_in_range',
            ),
            models.CheckConstraint(
                condition=models.Q(longitude__isnull=True) | models.Q(longitude__gte=-180, longitude__lte=180),
                name='customer_longitude_in_range',
            ),
            models.CheckConstraint(
                # A lone coordinate is meaningless -- either both are set or neither is.
                condition=(
                    models.Q(latitude__isnull=True, longitude__isnull=True) |
                    models.Q(latitude__isnull=False, longitude__isnull=False)
                ),
                name='customer_lat_lng_together',
            ),
        ]

    # Read-only convenience access to the linked User's contact info --
    # every template that used to show {{ customer.mobile_number }} /
    # {{ customer.email }} back when Customer held those fields directly
    # keeps working unchanged. Editing them goes through `user`, not these
    # (see apps.accounts.views._shared._validate_customer_identity_fields).
    @property
    def mobile_number(self):
        return self.user.mobile_number

    @property
    def email(self):
        return self.user.email

    def __str__(self):
        return f"{self.name} ({self.mobile_number})"


class Address(models.Model):
    LABEL_CHOICES = [
        ('home', 'Home'),
        ('work', 'Work'),
        ('other', 'Other'),
    ]

    customer = models.ForeignKey(Customer, related_name='addresses', on_delete=models.CASCADE)
    label = models.CharField(max_length=10, choices=LABEL_CHOICES, default='other')
    full_address = models.TextField()
    latitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    longitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    is_selected = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']
        constraints = [
            models.CheckConstraint(
                condition=models.Q(latitude__isnull=True) | models.Q(latitude__gte=-90, latitude__lte=90),
                name='address_latitude_in_range',
            ),
            models.CheckConstraint(
                condition=models.Q(longitude__isnull=True) | models.Q(longitude__gte=-180, longitude__lte=180),
                name='address_longitude_in_range',
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(latitude__isnull=True, longitude__isnull=True) |
                    models.Q(latitude__isnull=False, longitude__isnull=False)
                ),
                name='address_lat_lng_together',
            ),
        ]

    def __str__(self):
        return f"{self.get_label_display()} - {self.full_address[:30]}"


class CartItem(models.Model):
    customer = models.ForeignKey(Customer, related_name='cart_items', on_delete=models.CASCADE)
    # A specific shop's listing, not the catalogue item directly -- price/
    # stock/availability are shop-specific (see apps.products.models.
    # ShopProduct), and the same catalogue product could otherwise be
    # sitting in the cart from two different shops at once.
    shop_product = models.ForeignKey('products.ShopProduct', related_name='cart_items', on_delete=models.CASCADE)
    quantity = models.PositiveIntegerField(default=1)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = ('customer', 'shop_product')
        ordering = ['-created_at']
        constraints = [
            models.CheckConstraint(condition=models.Q(quantity__gt=0), name='cart_item_quantity_positive'),
        ]

    def __str__(self):
        return f"{self.quantity} x {self.shop_product.name} ({self.customer.name})"


class Order(models.Model):
    PAYMENT_METHOD_CHOICES = [
        ('cod', _('Cash on Delivery')),
    ]
    FULFILLMENT_METHOD_CHOICES = [
        ('delivery', _('Home Delivery')),
        ('pickup', _('Self Pickup')),
    ]

    STATUS_CHOICES = [
        ('placed', _('Placed')),
        ('confirmed', _('Confirmed')),
        ('packed', _('Packed')),
        ('out_for_delivery', _('Out for Delivery')),
        ('delivered', _('Delivered')),
        ('cancelled', _('Cancelled')),
    ]
    # PROTECT, not CASCADE -- an Order is a historical sales record, for
    # both sides of the sale. Deleting a Customer or Shopkeeper account
    # must never silently take its past orders down with it; Django
    # raises ProtectedError instead (the admin already turns that into a
    # readable "can't delete, these are still referenced" page). There is
    # currently no account-deletion flow at all in the app -- see
    # apps.users.models.User.is_active for how an account is retired
    # instead (deactivation, not deletion; already blocks login via
    # Django's own auth backend, no cascade risk).
    customer = models.ForeignKey(Customer, related_name='orders', on_delete=models.PROTECT)
    shopkeeper = models.ForeignKey('shops.Shopkeeper', related_name='orders', on_delete=models.PROTECT)

    # Per-shop order number: 1, 2, 3... independently for each shopkeeper.
    # (The database id/pk stays globally unique and is still what's used in
    # URLs like /shop/orders/<pk>/update/ -- this field is only for display.)
    shop_order_number = models.PositiveIntegerField(default=0)

    fulfillment_method = models.CharField(max_length=10, choices=FULFILLMENT_METHOD_CHOICES, default='delivery')

    delivery_address = models.TextField(blank=True, default='')
    delivery_latitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    delivery_longitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)

    payment_method = models.CharField(max_length=10, choices=PAYMENT_METHOD_CHOICES, default='cod')
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='placed')

    total_amount = models.DecimalField(max_digits=10, decimal_places=2)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']
        constraints = [
            models.CheckConstraint(
                condition=models.Q(delivery_latitude__isnull=True) | models.Q(delivery_latitude__gte=-90, delivery_latitude__lte=90),
                name='order_delivery_latitude_in_range',
            ),
            models.CheckConstraint(
                condition=models.Q(delivery_longitude__isnull=True) | models.Q(delivery_longitude__gte=-180, delivery_longitude__lte=180),
                name='order_delivery_longitude_in_range',
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(delivery_latitude__isnull=True, delivery_longitude__isnull=True) |
                    models.Q(delivery_latitude__isnull=False, delivery_longitude__isnull=False)
                ),
                name='order_delivery_lat_lng_together',
            ),
            models.CheckConstraint(condition=models.Q(total_amount__gte=0), name='order_total_amount_not_negative'),
            # shop_order_number (1, 2, 3...) is only ever unique *within*
            # one shop -- see the field's own comment above.
            models.UniqueConstraint(fields=['shopkeeper', 'shop_order_number'], name='unique_shop_order_number'),
        ]

    def __str__(self):
        return f"Order #{self.shop_order_number} - {self.customer.name} ({self.get_status_display()})"


class OrderItem(models.Model):
    order = models.ForeignKey(Order, related_name='items', on_delete=models.CASCADE)
    product = models.ForeignKey('products.Product', related_name='order_items', on_delete=models.PROTECT)

    product_name = models.CharField(max_length=150)
    unit_price = models.DecimalField(max_digits=10, decimal_places=2)
    quantity = models.PositiveIntegerField()

    class Meta:
        constraints = [
            models.CheckConstraint(condition=models.Q(unit_price__gte=0), name='order_item_unit_price_not_negative'),
            models.CheckConstraint(condition=models.Q(quantity__gt=0), name='order_item_quantity_positive'),
        ]

    @property
    def line_total(self):
        return self.unit_price * self.quantity

    def __str__(self):
        return f"{self.quantity} x {self.product_name}"


class Notification(models.Model):
    RECIPIENT_TYPE_CHOICES = [
        ('customer', 'Customer'),
        ('shopkeeper', 'Shopkeeper'),
    ]

    TYPE_CHOICES = [
        # Customer-facing
        ('order_placed', 'Order Placed'),
        ('order_confirmed', 'Order Confirmed'),
        ('order_packed', 'Order Packed'),
        ('order_out_for_delivery', 'Out for Delivery'),
        ('order_delivered', 'Order Delivered'),
        ('order_cancelled', 'Order Cancelled'),
        ('new_offer', 'New Offer'),
        ('welcome', 'Welcome'),
        ('back_in_stock', 'Back In Stock'),
        # Shopkeeper-facing
        ('new_order', 'New Order'),
        ('order_cancelled_by_customer', 'Order Cancelled by Customer'),
        ('low_stock', 'Low Stock'),
        ('out_of_stock', 'Out of Stock'),
        ('account_approved', 'Account Approved'),
    ]

    recipient_type = models.CharField(max_length=10, choices=RECIPIENT_TYPE_CHOICES)
    customer = models.ForeignKey(Customer, null=True, blank=True, related_name='notifications', on_delete=models.CASCADE)
    shopkeeper = models.ForeignKey('shops.Shopkeeper', null=True, blank=True, related_name='notifications', on_delete=models.CASCADE)

    notif_type = models.CharField(max_length=30, choices=TYPE_CHOICES)
    title = models.CharField(max_length=150)
    message = models.CharField(max_length=255)
    # Structured data (order number, product name, amount, etc.) used to
    # re-render title/message in any supported language — see
    # apps.accounts.notif_i18n. title/message above stay as the English
    # text (kept for admin/search and as a fallback if a language or key
    # is missing from context).
    context = models.JSONField(default=dict, blank=True)

    order = models.ForeignKey(Order, null=True, blank=True, related_name='notifications', on_delete=models.CASCADE)
    offer = models.ForeignKey('products.Offer', null=True, blank=True, related_name='notifications', on_delete=models.CASCADE)
    product = models.ForeignKey('products.Product', null=True, blank=True, related_name='notifications', on_delete=models.CASCADE)

    is_read = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']
        constraints = [
            models.CheckConstraint(
                # Exactly one of customer/shopkeeper is set, and it matches
                # recipient_type -- notify_customer()/notify_shopkeeper()
                # below are the only two ways a Notification gets created,
                # and both already keep these in sync; this is the
                # database-level backstop for that invariant.
                condition=(
                    models.Q(recipient_type='customer', customer__isnull=False, shopkeeper__isnull=True) |
                    models.Q(recipient_type='shopkeeper', shopkeeper__isnull=False, customer__isnull=True)
                ),
                name='notification_exactly_one_valid_recipient',
            ),
        ]

    def __str__(self):
        return f"[{self.get_recipient_type_display()}] {self.title}"

    def localized(self, language):
        """Return (title, message) rendered in `language` ('en', 'hi',
        'ta', 'te'). Falls back to the stored English title/message if
        this notif_type/context combo isn't covered.

        product_name in context is always overridden with the linked
        product's translated name (if any) for the requested language,
        so stock alerts show the product name in whichever language the
        viewer currently has selected, not the language it was in when
        the notification was created."""
        from .notif_i18n import render_notification
        context = dict(self.context or {})
        if self.product_id and 'product_name' in context:
            context['product_name'] = self.product.localized_name(language)
        return render_notification(self.notif_type, language, context, self.title, self.message)

    def localized_title(self, language):
        return self.localized(language)[0]

    def localized_message(self, language):
        return self.localized(language)[1]

    @property
    def back_in_stock_target_pk(self):
        """ShopProduct pk to link a 'back_in_stock' notification to, or
        None if there's nowhere sensible to send the customer.

        Notifications created after this was added carry the exact
        listing that came back in stock in context['shop_product_id'].
        Older ones (created before that context key existed) only know
        the catalogue product -- fall back to whichever active,
        in-stock listing for it exists *now*, so a stale notification
        still goes somewhere useful instead of staying a dead end."""
        if self.notif_type != 'back_in_stock':
            return None
        shop_product_id = (self.context or {}).get('shop_product_id')
        if shop_product_id:
            return shop_product_id
        if not self.product_id:
            return None
        from apps.products.models import ShopProduct
        fallback = ShopProduct.objects.filter(
            product_id=self.product_id, is_active=True, is_available=True, stock__gt=0,
            shopkeeper__is_approved=True,
        ).values_list('pk', flat=True).first()
        return fallback

    @classmethod
    def notify_customer(cls, customer, notif_type, title, message, order=None, offer=None, product=None, context=None):
        return cls.objects.create(
            recipient_type='customer', customer=customer,
            notif_type=notif_type, title=title, message=message,
            order=order, offer=offer, product=product,
            context=context or {},
        )

    @classmethod
    def notify_shopkeeper(cls, shopkeeper, notif_type, title, message, order=None, offer=None, product=None, context=None):
        return cls.objects.create(
            recipient_type='shopkeeper', shopkeeper=shopkeeper,
            notif_type=notif_type, title=title, message=message,
            order=order, offer=offer, product=product,
            context=context or {},
        )


class StockAlert(models.Model):
    """A customer's request to be notified when an out-of-stock product
    becomes available again. Cleared automatically once the notification
    is sent. Points at a specific shop's listing (ShopProduct) -- stock is
    shop-specific, so the same catalogue item could be out of stock at one
    shop and fine at another at the same time."""
    customer = models.ForeignKey(Customer, related_name='stock_alerts', on_delete=models.CASCADE)
    shop_product = models.ForeignKey('products.ShopProduct', related_name='stock_alerts', on_delete=models.CASCADE)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = ('customer', 'shop_product')

    def __str__(self):
        return f"{self.customer.name} wants {self.shop_product.name}"