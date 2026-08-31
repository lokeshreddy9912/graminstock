from django.conf import settings
from django.db import models


class Shopkeeper(models.Model):
    """A shop's profile -- login identity (mobile number), password, and
    OTP-reset state all live on the linked User now (see
    apps.users.models.User); this only holds what's actually about
    running the shop. primary_key=True on `user` means Shopkeeper.pk IS
    the linked User's pk (a person can also hold a Customer profile under
    that same pk, if they also shop here as a customer)."""
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, primary_key=True, related_name='shopkeeper')
    owner_name = models.CharField(max_length=100)
    # A secondary contact number -- distinct from the User's own
    # mobile_number (the login identifier).
    alternate_mobile_number = models.CharField(max_length=15, blank=True, default='')

    # --- Shop address ---
    shop_name = models.CharField(max_length=150)
    house_number = models.CharField(max_length=50, blank=True, default='')
    street = models.CharField(max_length=150)
    # panchayat/mandal/district/state/country are all resolved through this
    # -- see the properties below -- rather than stored as their own
    # separately-typed text fields, which used to let the same real place
    # get spelled a different way on every signup.
    village = models.ForeignKey('geography.Village', related_name='shopkeepers', on_delete=models.PROTECT)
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

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=models.Q(latitude__isnull=True) | models.Q(latitude__gte=-90, latitude__lte=90),
                name='shopkeeper_latitude_in_range',
            ),
            models.CheckConstraint(
                condition=models.Q(longitude__isnull=True) | models.Q(longitude__gte=-180, longitude__lte=180),
                name='shopkeeper_longitude_in_range',
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(latitude__isnull=True, longitude__isnull=True) |
                    models.Q(latitude__isnull=False, longitude__isnull=False)
                ),
                name='shopkeeper_lat_lng_together',
            ),
            models.CheckConstraint(
                condition=~models.Q(opening_time=models.F('closing_time')),
                name='shopkeeper_opening_closing_time_differ',
            ),
        ]

    def __str__(self):
        return f"{self.shop_name} ({self.owner_name})"

    # Read-only convenience access to the linked User's contact info --
    # every template that used to show {{ shopkeeper.mobile_number }} /
    # {{ shopkeeper.email }} back when Shopkeeper held those fields
    # directly keeps working unchanged. Editing them goes through `user`,
    # not these (see apps.shops.views._validate_shopkeeper_fields).
    @property
    def mobile_number(self):
        return self.user.mobile_number

    @property
    def email(self):
        return self.user.email

    # --- Rest of the address hierarchy, resolved through `village` (see
    # apps.geography.models.Village). Return plain name strings, not the
    # related model instances -- every existing template already does
    # e.g. "{{ shopkeeper.mandal }}" expecting a bare string, same as when
    # these were their own CharFields. ---
    @property
    def panchayat(self):
        return self.village.panchayat.name

    @property
    def mandal(self):
        return self.village.mandal.name

    @property
    def district(self):
        return self.village.district.name

    @property
    def state(self):
        return self.village.state.name

    @property
    def country(self):
        return self.village.country.name