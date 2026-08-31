from django.db import models


class OfflineSale(models.Model):
    """A sale a shopkeeper records manually (walk-in / in-shop customer),
    as opposed to an order placed by a customer through the app."""

    # PROTECT, not CASCADE -- same reasoning as apps.accounts.models.
    # Order.shopkeeper: an OfflineSale is a historical sales record, and
    # deleting a Shopkeeper account must never silently take its past
    # sales down with it.
    shopkeeper = models.ForeignKey(
        'shops.Shopkeeper', related_name='offline_sales', on_delete=models.PROTECT
    )
    product = models.ForeignKey(
        'products.Product', related_name='offline_sales',
        on_delete=models.SET_NULL, null=True, blank=True,
        help_text="Optional — link to a catalog product to auto-fill name/price and adjust stock."
    )

    product_name = models.CharField(max_length=150)
    quantity = models.PositiveIntegerField(default=1)
    unit_price = models.DecimalField(max_digits=10, decimal_places=2)
    total_amount = models.DecimalField(max_digits=10, decimal_places=2)

    sold_at = models.DateTimeField()
    notes = models.CharField(max_length=200, blank=True)

    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-sold_at']
        constraints = [
            models.CheckConstraint(condition=models.Q(quantity__gt=0), name='offline_sale_quantity_positive'),
            models.CheckConstraint(condition=models.Q(unit_price__gte=0), name='offline_sale_unit_price_not_negative'),
            models.CheckConstraint(condition=models.Q(total_amount__gte=0), name='offline_sale_total_amount_not_negative'),
        ]

    def save(self, *args, **kwargs):
        self.total_amount = self.unit_price * self.quantity
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.product_name} x{self.quantity} - {self.shopkeeper.shop_name}"