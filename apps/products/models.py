from decimal import Decimal, ROUND_HALF_UP

from django.db import models
from django.utils import timezone
from apps.shops.models import Shopkeeper


class ProductCategory(models.Model):
    """A catalogue category (Groceries, Tools, ...), as a DB row rather
    than a fixed Product.CATEGORY_CHOICES list -- so administrators can
    add/rename categories without a code change. `key` is the stable
    machine identifier (used in URLs like /category/<key>/, unchanged
    from the old CATEGORY_CHOICES values so existing links keep working);
    name/name_hi/name_ta/name_te mirror Product's own per-language name
    fields, since these are now dynamic DB content -- gettext can't
    translate a string that isn't in the source code."""
    key = models.SlugField(max_length=30, unique=True)
    name = models.CharField(max_length=50)
    name_hi = models.CharField(max_length=50, blank=True, verbose_name="Name (Hindi)")
    name_ta = models.CharField(max_length=50, blank=True, verbose_name="Name (Tamil)")
    name_te = models.CharField(max_length=50, blank=True, verbose_name="Name (Telugu)")

    class Meta:
        ordering = ['name']
        verbose_name_plural = 'Product categories'

    def __str__(self):
        return self.name

    def localized_name(self, language):
        lang = (language or 'en').split('-')[0]
        if lang == 'en':
            return self.name
        return getattr(self, f'name_{lang}', '') or self.name


class Product(models.Model):
    """A shared catalogue item, e.g. "Rice 5kg" -- independent of any one
    shop. Curated by administrators (see ShopProduct.Meta docstring for
    what shopkeepers manage instead). What used to live directly here --
    price, stock, is_active -- is shop-specific and now lives on
    ShopProduct, since the same catalogue item can be carried by several
    shops at different prices/stock levels."""
    name = models.CharField(max_length=150)
    # Optional translated names. If left blank, localized_name() falls
    # back to `name` for that language.
    name_hi = models.CharField(max_length=150, blank=True, verbose_name="Name (Hindi)")
    name_ta = models.CharField(max_length=150, blank=True, verbose_name="Name (Tamil)")
    name_te = models.CharField(max_length=150, blank=True, verbose_name="Name (Telugu)")
    brand = models.CharField(max_length=100, blank=True)
    brand_hi = models.CharField(max_length=100, blank=True, verbose_name="Brand (Hindi)")
    brand_ta = models.CharField(max_length=100, blank=True, verbose_name="Brand (Tamil)")
    brand_te = models.CharField(max_length=100, blank=True, verbose_name="Brand (Telugu)")
    category = models.ForeignKey(ProductCategory, on_delete=models.PROTECT, related_name='products')
    description = models.TextField(blank=True)

    photo = models.ImageField(upload_to='product_photos/', blank=True, null=True)

    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['name']

    def __str__(self):
        return self.name

    def localized_name(self, language):
        """Return this product's name in `language` ('en', 'hi', 'ta', 'te'),
        falling back to the default `name` if no translation was entered."""
        lang = (language or 'en').split('-')[0]
        if lang == 'en':
            return self.name
        translated = getattr(self, f'name_{lang}', '')
        return translated or self.name


class ShopProduct(models.Model):
    """Connects a shop to a catalogue Product ("Shop <- ShopProduct ->
    Product") and carries everything about that shop's own listing of it:
    price, stock, a low-stock alert threshold, whether it's active (the
    shopkeeper's own show/hide toggle) and available (can flip
    independently of stock -- e.g. temporarily out for a reason that isn't
    "zero stock"), and when availability last changed.

    Administrators manage the shared Product/ProductCategory catalogue
    (via Django admin); shopkeepers only ever create/edit/delete their own
    ShopProduct rows, each pointing at an existing catalogue item -- see
    apps.products.views.add_shop_product_view / edit_shop_product_view,
    both scoped to `shopkeeper=<the logged-in shop>`.
    """
    shopkeeper = models.ForeignKey(Shopkeeper, on_delete=models.CASCADE, related_name='shop_products')
    product = models.ForeignKey(Product, on_delete=models.PROTECT, related_name='shop_products')

    price = models.DecimalField(max_digits=10, decimal_places=2)
    stock = models.PositiveIntegerField(default=0)
    low_stock_threshold = models.PositiveIntegerField(default=5)
    is_active = models.BooleanField(default=True)
    is_available = models.BooleanField(default=True)
    availability_updated_at = models.DateTimeField(default=timezone.now)

    # Optional per-shop override of the catalogue Product's own photo --
    # e.g. a shopkeeper's actual shelf/stock looks different from the
    # catalogue's stock photo, or they carry a different pack size. Falls
    # back to the catalogue photo (see the `photo` property below) when
    # not set, which is the common case -- most shops are fine with the
    # shared catalogue photo.
    custom_photo = models.ImageField(upload_to='shop_product_photos/', blank=True, null=True)
    # Same idea as custom_photo, for the description -- e.g. a shop wants
    # to note their own pack size, or add shop-specific notes the shared
    # catalogue copy doesn't cover. Falls back to the catalogue
    # description (see the `description` property below) when blank.
    custom_description = models.TextField(blank=True)
    # Same idea again, for the display name -- e.g. a shop sells it
    # under a locally-known name. Falls back to the catalogue name (see
    # the `name` property below) when blank. Unlike Product.name/
    # name_hi/name_ta/name_te, this is a single field regardless of
    # language: it's the shopkeeper's own text, typed in whichever
    # language they chose, not something to auto-translate.
    custom_name = models.CharField(max_length=150, blank=True)

    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']
        constraints = [
            models.UniqueConstraint(fields=['shopkeeper', 'product'], name='unique_shop_product'),
            models.CheckConstraint(condition=models.Q(price__gte=0), name='shop_product_price_not_negative'),
        ]

    def __str__(self):
        return f"{self.product.name} @ {self.shopkeeper.shop_name}"

    def set_available(self, available):
        """Flip is_available and stamp availability_updated_at together --
        the two are meant to always change as a pair, so nothing sets one
        without the other."""
        self.is_available = available
        self.availability_updated_at = timezone.now()

    @property
    def in_stock(self):
        return self.stock > 0

    @property
    def is_low_stock(self):
        return self.stock > 0 and self.stock <= self.low_stock_threshold

    # --- Catalogue metadata, delegated to `product` so call sites that
    # used to read these straight off Product (back when it was
    # shop-owned) keep working unchanged now that "the product" flowing
    # through views/templates is really a ShopProduct. name/photo/
    # description each accept a per-shop override (custom_name/
    # custom_photo/custom_description) that takes priority when set --
    # e.g. a shop selling under a locally-known name, or with their own
    # pack-size note -- without ever touching the shared catalogue
    # Product other shops carrying the same item also read from. ---
    @property
    def name(self):
        return self.custom_name if self.custom_name else self.product.name

    @property
    def name_hi(self):
        return self.product.name_hi

    @property
    def name_ta(self):
        return self.product.name_ta

    @property
    def name_te(self):
        return self.product.name_te

    @property
    def brand(self):
        return self.product.brand

    @property
    def brand_hi(self):
        return self.product.brand_hi

    @property
    def brand_ta(self):
        return self.product.brand_ta

    @property
    def brand_te(self):
        return self.product.brand_te

    @property
    def category(self):
        return self.product.category

    @property
    def description(self):
        return self.custom_description if self.custom_description else self.product.description

    @property
    def photo(self):
        return self.custom_photo if self.custom_photo else self.product.photo

    def localized_name(self, language):
        # A custom name is already in whatever language the shopkeeper
        # typed it in -- there's no per-language variant of it to select
        # between, so it wins regardless of `language`, same as the
        # plain `name` property above.
        if self.custom_name:
            return self.custom_name
        return self.product.localized_name(language)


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

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=models.Q(discount_percent__gte=1, discount_percent__lte=100),
                name='offer_discount_percent_in_range',
            ),
            models.CheckConstraint(
                condition=models.Q(end_date__gte=models.F('start_date')),
                name='offer_end_date_not_before_start_date',
            ),
        ]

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
