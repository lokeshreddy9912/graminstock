"""
Automated tests for OfflineSale's model-level constraints -- the
database-level backstop behind the view-layer validation in
apps.shops.views.add_offline_sale_view (quantity > 0, unit_price >= 0).
"""
from datetime import timedelta
from decimal import Decimal

from django.db import IntegrityError, transaction
from django.db.models.deletion import ProtectedError
from django.test import TestCase
from django.utils import timezone

from apps.analytics.models import OfflineSale
from apps.shops.models import Shopkeeper
from apps.common.test_helpers import make_shopkeeper


class OfflineSaleConstraintTests(TestCase):
    def setUp(self):
        self.shopkeeper = make_shopkeeper()

    def _create(self, **overrides):
        defaults = dict(
            shopkeeper=self.shopkeeper, product_name='Manual Item',
            quantity=1, unit_price=Decimal('10.00'), sold_at=timezone.now(),
        )
        defaults.update(overrides)
        return OfflineSale.objects.create(**defaults)

    def test_zero_quantity_rejected_at_the_database_level(self):
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                self._create(quantity=0)

    def test_negative_unit_price_rejected_at_the_database_level(self):
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                self._create(unit_price=Decimal('-1.00'))

    def test_valid_sale_saves_successfully(self):
        # total_amount is computed by OfflineSale.save() itself
        # (unit_price * quantity), so a normal save never has to satisfy
        # its own not-negative constraint by accident -- confirms the
        # happy path still works after adding the constraints above.
        sale = self._create(quantity=3, unit_price=Decimal('10.00'))
        self.assertEqual(sale.total_amount, Decimal('30.00'))

    def test_sold_at_more_than_a_day_in_the_future_still_saves(self):
        # Not a constraint under test here -- just confirms adding the
        # quantity/price constraints didn't accidentally affect unrelated
        # fields like sold_at.
        sale = self._create(sold_at=timezone.now() + timedelta(days=2))
        self.assertIsNotNone(sale.pk)


# ---------------------------------------------------------------------------
# Deleting a Shopkeeper must never silently take its past offline sales
# down with it -- see OfflineSale.shopkeeper's own comment
# (on_delete=PROTECT, not CASCADE), mirroring Order.customer/
# Order.shopkeeper in apps.accounts.models.
# ---------------------------------------------------------------------------
class OfflineSaleDeletionProtectionTests(TestCase):
    def test_deleting_a_shopkeeper_with_offline_sales_is_blocked(self):
        shopkeeper = make_shopkeeper()
        sale = OfflineSale.objects.create(
            shopkeeper=shopkeeper, product_name='Manual Item',
            quantity=1, unit_price=Decimal('10.00'), sold_at=timezone.now(),
        )
        with self.assertRaises(ProtectedError):
            shopkeeper.delete()
        self.assertTrue(Shopkeeper.objects.filter(pk=shopkeeper.pk).exists())
        self.assertTrue(OfflineSale.objects.filter(pk=sale.pk).exists())
