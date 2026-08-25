from django.db import models
from django.contrib.auth.hashers import make_password, check_password


class Shopkeeper(models.Model):
    # --- Login identity ---
    owner_name = models.CharField(max_length=100)
    mobile_number = models.CharField(max_length=15, unique=True)
    alternate_mobile_number = models.CharField(max_length=15, blank=True, default='')
    email = models.EmailField(unique=True)
    password = models.CharField(max_length=128)
    reset_otp = models.CharField(max_length=6, blank=True, default='')
    reset_otp_expires_at = models.DateTimeField(null=True, blank=True)

    # --- Shop address ---
    shop_name = models.CharField(max_length=150)
    house_number = models.CharField(max_length=50, blank=True, default='')
    street = models.CharField(max_length=150)
    village = models.CharField(max_length=100)
    mandal = models.CharField(max_length=100)
    district = models.CharField(max_length=100)
    state = models.CharField(max_length=100)
    pincode = models.CharField(max_length=6)
    latitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    longitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)

    # --- Shop details ---
    shop_photo = models.ImageField(upload_to='shop_photos/', blank=True, null=True)
    shop_logo = models.ImageField(upload_to='shop_logos/', blank=True, null=True)
    opening_time = models.TimeField()
    closing_time = models.TimeField()
    delivery_available = models.BooleanField(default=False)
    delivery_radius_km = models.DecimalField(max_digits=5, decimal_places=1, null=True, blank=True)
    pickup_available = models.BooleanField(default=True)

    is_approved = models.BooleanField(default=False)  # admin can verify shopkeepers before they go live
    created_at = models.DateTimeField(auto_now_add=True)

    # Tracks the last per-shop order number handed out (see Order.shop_order_number).
    # Incremented atomically at checkout so each shop's orders are numbered 1, 2, 3...
    # independently of every other shop.
    last_order_number = models.PositiveIntegerField(default=0)

    def set_password(self, raw_password):
        self.password = make_password(raw_password)

    def check_password(self, raw_password):
        return check_password(raw_password, self.password)

    def __str__(self):
        return f"{self.shop_name} ({self.owner_name})"