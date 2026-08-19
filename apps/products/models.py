from django.db import models
from django.utils import timezone
from apps.shops.models import Shopkeeper


class Product(models.Model):
    CATEGORY_CHOICES = [
        ('groceries', 'Groceries'),
        ('tools', 'Tools'),
        ('pumps_pipes', 'Pumps & Pipes'),
        ('plants_seeds', 'Plants & Seeds'),
        ('medicine', 'Medicine'),
    ]

    shopkeeper = models.ForeignKey(Shopkeeper, on_delete=models.CASCADE, related_name='products')

    name = models.CharField(max_length=150)
    brand = models.CharField(max_length=100, blank=True)
    category = models.CharField(max_length=20, choices=CATEGORY_CHOICES)
    description = models.TextField(blank=True)
    price = models.DecimalField(max_digits=10, decimal_places=2)
    stock = models.PositiveIntegerField(default=0)
    low_stock_threshold = models.PositiveIntegerField(default=5)

    photo = models.ImageField(upload_to='product_photos/', blank=True, null=True)
    is_active = models.BooleanField(default=True)

    created_at = models.DateTimeField(auto_now_add=True)

    @property
    def in_stock(self):
        return self.stock > 0

    @property
    def is_low_stock(self):
        return self.stock > 0 and self.stock <= self.low_stock_threshold

    def __str__(self):
        return f"{self.name} ({self.shopkeeper.shop_name})"


class Offer(models.Model):
    shopkeeper = models.ForeignKey(Shopkeeper, on_delete=models.CASCADE, related_name='offers')
    product = models.ForeignKey(
        Product, on_delete=models.CASCADE, related_name='offers',
        null=True, blank=True,
        help_text="Leave blank to apply this offer to the whole shop"
    )

    title = models.CharField(max_length=120)
    discount_percent = models.PositiveIntegerField()
    start_date = models.DateField()
    end_date = models.DateField()
    is_active = models.BooleanField(default=True)

    created_at = models.DateTimeField(auto_now_add=True)

    @property
    def is_live(self):
        today = timezone.localdate()
        return self.is_active and self.start_date <= today <= self.end_date

    @property
    def is_expired(self):
        return timezone.localdate() > self.end_date

    def __str__(self):
        return f"{self.title} ({self.discount_percent}% off)"