from decimal import Decimal, ROUND_HALF_UP

from django.db import models
from django.utils import timezone
from django.utils.translation import gettext_lazy as _
from apps.shops.models import Shopkeeper


class Product(models.Model):
    # Wrapped with gettext_lazy so get_category_display() actually respects
    # the shopkeeper/customer's selected language (it didn't before — these
    # were plain strings, so the category always showed in English no
    # matter what language was selected). Translations for these labels
    # already exist in the hi/ta/te catalogs.
    CATEGORY_CHOICES = [
        ('groceries', _('Groceries')),
        ('tools', _('Tools')),
        ('pumps_pipes', _('Pumps & Pipes')),
        ('plants_seeds', _('Plants & Seeds')),
        ('medicine', _('Medicine')),
    ]

    shopkeeper = models.ForeignKey(Shopkeeper, on_delete=models.CASCADE, related_name='products')

    name = models.CharField(max_length=150)
    # Optional translated names. If a shopkeeper doesn't fill these in,
    # localized_name() falls back to `name` for that language.
    name_hi = models.CharField(max_length=150, blank=True, verbose_name="Name (Hindi)")
    name_ta = models.CharField(max_length=150, blank=True, verbose_name="Name (Tamil)")
    name_te = models.CharField(max_length=150, blank=True, verbose_name="Name (Telugu)")
    brand = models.CharField(max_length=100, blank=True)
    brand_hi = models.CharField(max_length=100, blank=True, verbose_name="Brand (Hindi)")
    brand_ta = models.CharField(max_length=100, blank=True, verbose_name="Brand (Tamil)")
    brand_te = models.CharField(max_length=100, blank=True, verbose_name="Brand (Telugu)")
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

    def localized_name(self, language):
        """Return this product's name in `language` ('en', 'hi', 'ta', 'te'),
        falling back to the default `name` if no translation was entered."""
        lang = (language or 'en').split('-')[0]
        if lang == 'en':
            return self.name
        translated = getattr(self, f'name_{lang}', '')
        return translated or self.name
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

    def apply_to(self, price):
        """Returns `price` with this offer's discount applied, rounded to
        2 decimal places. Always computed in Decimal -- every call site
        used to roll its own `price * (100 - discount) / 100`, and 3 of
        the 4 did it in float first, risking the same binary
        floating-point rounding error fixed for product price itself
        (see _validate_product_fields)."""
        discounted = Decimal(price) * (100 - self.discount_percent) / 100
        return discounted.quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)