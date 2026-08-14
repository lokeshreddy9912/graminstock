from django.db import models
from django.contrib.auth.hashers import make_password, check_password


class Shopkeeper(models.Model):
    # --- Login identity ---
    owner_name = models.CharField(max_length=100)
    mobile_number = models.CharField(max_length=15, unique=True)
    email = models.EmailField(unique=True)
    password = models.CharField(max_length=128)

    # --- Shop address ---
    shop_name = models.CharField(max_length=150)
    house_number = models.CharField(max_length=50)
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

    is_approved = models.BooleanField(default=False)  # admin can verify shopkeepers before they go live
    created_at = models.DateTimeField(auto_now_add=True)

    def set_password(self, raw_password):
        self.password = make_password(raw_password)

    def check_password(self, raw_password):
        return check_password(raw_password, self.password)

    def __str__(self):
        return f"{self.shop_name} ({self.owner_name})"