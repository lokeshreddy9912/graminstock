from django.db import models
from django.contrib.auth.hashers import make_password, check_password
# Create your models here.
class Customer(models.Model):
    name = models.CharField(max_length=100)
    mobile_number = models.CharField(max_length=15, unique=True)
    email = models.EmailField(unique=True)
    latitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    longitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    address = models.TextField(blank=True,default='')
    location_updated_at = models.DateTimeField(null=True, blank=True)
    password = models.CharField(max_length=128)
    created_at = models.DateTimeField(auto_now_add=True)

    reset_otp = models.CharField(max_length=6, blank=True, default='')
    reset_otp_expires_at = models.DateTimeField(null=True, blank=True)

    def set_password(self, raw_password):
        self.password = make_password(raw_password)

    def check_password(self, raw_password):
        return check_password(raw_password, self.password)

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

    def __str__(self):
        return f"{self.get_label_display()} - {self.full_address[:30]}"


class CartItem(models.Model):
    customer = models.ForeignKey(Customer, related_name='cart_items', on_delete=models.CASCADE)
    product = models.ForeignKey('products.Product', related_name='cart_items', on_delete=models.CASCADE)
    quantity = models.PositiveIntegerField(default=1)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = ('customer', 'product')
        ordering = ['-created_at']

    def __str__(self):
        return f"{self.quantity} x {self.product.name} ({self.customer.name})"


class Order(models.Model):
    PAYMENT_METHOD_CHOICES = [
        ('cod', 'Cash on Delivery'),
    ]
    FULFILLMENT_METHOD_CHOICES = [
        ('delivery', 'Home Delivery'),
        ('pickup', 'Self Pickup'),
    ]

    STATUS_CHOICES = [
        ('placed', 'Placed'),
        ('confirmed', 'Confirmed'),
        ('packed', 'Packed'),
        ('out_for_delivery', 'Out for Delivery'),
        ('delivered', 'Delivered'),
        ('cancelled', 'Cancelled'),
    ]
    customer = models.ForeignKey(Customer, related_name='orders', on_delete=models.CASCADE)
    shopkeeper = models.ForeignKey('shops.Shopkeeper', related_name='orders', on_delete=models.CASCADE)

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

    def __str__(self):
        return f"Order #{self.shop_order_number} - {self.customer.name} ({self.get_status_display()})"


class OrderItem(models.Model):
    order = models.ForeignKey(Order, related_name='items', on_delete=models.CASCADE)
    product = models.ForeignKey('products.Product', related_name='order_items', on_delete=models.PROTECT)

    product_name = models.CharField(max_length=150)
    unit_price = models.DecimalField(max_digits=10, decimal_places=2)
    quantity = models.PositiveIntegerField()

    @property
    def line_total(self):
        return round(float(self.unit_price) * self.quantity, 2)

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
    is sent."""
    customer = models.ForeignKey(Customer, related_name='stock_alerts', on_delete=models.CASCADE)
    product = models.ForeignKey('products.Product', related_name='stock_alerts', on_delete=models.CASCADE)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = ('customer', 'product')

    def __str__(self):
        return f"{self.customer.name} wants {self.product.name}"