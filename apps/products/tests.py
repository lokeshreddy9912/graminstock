"""
Automated tests for shop-product management (add/edit/delete a shop's own
listing of a catalogue item), stock-level notifications, and the
customer-facing "notify me when back in stock" flow.
"""
from datetime import timedelta
from decimal import Decimal
from io import BytesIO

from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import IntegrityError, transaction
from django.test import TestCase
from django.utils import timezone
from PIL import Image, ImageDraw

from apps.accounts.models import Notification, StockAlert
from apps.products.models import Product, ProductCategory, ShopProduct, Offer
from apps.shops.views import _deduct_order_items, InsufficientStockError
from apps.common.test_helpers import (
    make_shopkeeper, make_customer, make_product, make_order,
    login_as_customer, LoggedInShopkeeperTestCase,
)


def _fake_photo(color=(30, 120, 60)):
    # A plain flat-color square would trip _prepare_product_photo's
    # own "nothing to trim" fallback, so this uses an off-center
    # rectangle on a white background -- gives it a real subject.
    img = Image.new('RGB', (120, 80), (255, 255, 255))
    ImageDraw.Draw(img).rectangle([30, 15, 90, 65], fill=color)
    buffer = BytesIO()
    img.save(buffer, format='JPEG')
    buffer.seek(0)
    return SimpleUploadedFile('photo.jpg', buffer.read(), content_type='image/jpeg')


# ---------------------------------------------------------------------------
# Shop-product CRUD (adding/editing/removing *this shop's* listing of a
# catalogue item -- the catalogue item itself is administrator-managed,
# see apps.products.admin)
# ---------------------------------------------------------------------------
class ProductCrudTests(LoggedInShopkeeperTestCase):
    def setUp(self):
        super().setUp()
        # Self-healing, not an assumption that migration-seeded category
        # data survived -- a TransactionTestCase elsewhere in the suite
        # (CheckoutConcurrencyTests) hard-flushes the whole --keepdb
        # database, including this, so it can't be relied on to still be
        # there by the time this test runs (see any_village() for the
        # same fix applied to geography's seed data).
        ProductCategory.objects.get_or_create(key='groceries', defaults={'name': 'Groceries'})

    def _catalogue_product(self, **kwargs):
        category = kwargs.pop('category', None) or ProductCategory.objects.get_or_create(
            key='groceries', defaults={'name': 'Groceries'},
        )[0]
        defaults = dict(name='New Item', category=category)
        defaults.update(kwargs)
        return Product.objects.create(**defaults)

    def test_add_shop_product(self):
        resp = self.client.post('/products/add/', {
            'product_name': 'Brand New Rice', 'category': 'groceries', 'price': '99.50', 'stock': '20',
        })
        self.assertRedirects(resp, '/products/')
        shop_product = ShopProduct.objects.get(shopkeeper=self.shopkeeper)
        self.assertEqual(shop_product.product.name, 'Brand New Rice')
        self.assertEqual(shop_product.price, Decimal('99.50'))
        self.assertEqual(shop_product.stock, 20)

    def test_add_shop_product_with_translated_names_and_brand_saves_them_on_the_new_product(self):
        self.client.post('/products/add/', {
            'product_name': 'Translated Rice', 'category': 'groceries', 'price': '50', 'stock': '5',
            'name_hi': 'hindi-name', 'name_ta': 'tamil-name', 'name_te': 'telugu-name', 'brand': 'RiceBrand',
        })
        product = Product.objects.get(name='Translated Rice')
        self.assertEqual(product.name_hi, 'hindi-name')
        self.assertEqual(product.name_ta, 'tamil-name')
        self.assertEqual(product.name_te, 'telugu-name')
        self.assertEqual(product.brand, 'RiceBrand')

    def test_joining_an_existing_catalogue_product_never_overwrites_its_translated_fields(self):
        existing = self._catalogue_product(name='Established Rice', name_hi='original-hindi', brand='OriginalBrand')
        self.client.post('/products/add/', {
            'product_name': 'established rice', 'category': 'groceries', 'price': '50', 'stock': '5',
            'name_hi': 'different-hindi', 'brand': 'DifferentBrand',
        })
        existing.refresh_from_db()
        self.assertEqual(existing.name_hi, 'original-hindi')
        self.assertEqual(existing.brand, 'OriginalBrand')
        self.assertEqual(Product.objects.filter(name__iexact='established rice').count(), 1)

    def test_adding_a_name_that_already_exists_in_that_category_reuses_the_catalogue_product(self):
        # Case-insensitive, and scoped to category -- two shops selling
        # "Rice 5kg" in Groceries should end up sharing one catalogue
        # Product, not creating a near-duplicate each time (the whole
        # point of the shared catalogue).
        existing = self._catalogue_product(name='Rice 5kg')
        self.client.post('/products/add/', {
            'product_name': 'rice 5kg', 'category': 'groceries', 'price': '50.00', 'stock': '10',
        })
        shop_product = ShopProduct.objects.get(shopkeeper=self.shopkeeper)
        self.assertEqual(shop_product.product_id, existing.pk)
        self.assertEqual(Product.objects.filter(name__iexact='rice 5kg', category__key='groceries').count(), 1)

    def test_same_name_in_a_different_category_creates_a_separate_catalogue_product(self):
        # "Palm" the tool brand and "Palm" the plant shouldn't collide
        # just because they share a name.
        tools, _ = ProductCategory.objects.get_or_create(key='tools', defaults={'name': 'Tools'})
        existing = self._catalogue_product(name='Palm', category=tools)
        self.client.post('/products/add/', {
            'product_name': 'Palm', 'category': 'groceries', 'price': '20.00', 'stock': '5',
        })
        shop_product = ShopProduct.objects.get(shopkeeper=self.shopkeeper)
        self.assertNotEqual(shop_product.product_id, existing.pk)
        self.assertEqual(shop_product.product.category.key, 'groceries')

    def test_add_shop_product_with_a_photo_sets_a_custom_photo(self):
        self.client.post('/products/add/', {
            'product_name': 'Photo Add Test', 'category': 'groceries', 'price': '99.50', 'stock': '20',
            'photo': _fake_photo(),
        })
        shop_product = ShopProduct.objects.get(shopkeeper=self.shopkeeper)
        self.assertTrue(shop_product.custom_photo)

    def test_add_shop_product_without_a_photo_leaves_custom_photo_unset(self):
        self.client.post('/products/add/', {
            'product_name': 'No Photo Add Test', 'category': 'groceries', 'price': '99.50', 'stock': '20',
        })
        shop_product = ShopProduct.objects.get(shopkeeper=self.shopkeeper)
        self.assertFalse(shop_product.custom_photo)

    def test_blank_product_name_rejected(self):
        self.client.post('/products/add/', {
            'product_name': '   ', 'category': 'groceries', 'price': '99.50', 'stock': '20',
        })
        self.assertFalse(ShopProduct.objects.filter(shopkeeper=self.shopkeeper).exists())

    def test_missing_category_rejected(self):
        self.client.post('/products/add/', {
            'product_name': 'Some Item', 'category': 'not_a_real_category', 'price': '99.50', 'stock': '20',
        })
        self.assertFalse(ShopProduct.objects.filter(shopkeeper=self.shopkeeper).exists())
        self.assertFalse(Product.objects.filter(name='Some Item').exists())

    def test_cannot_add_a_product_already_carried(self):
        # Regression case for the (shopkeeper, product) unique constraint --
        # should surface as a friendly validation error, not a raw
        # IntegrityError.
        shop_product = make_product(self.shopkeeper)
        resp = self.client.post('/products/add/', {
            'product_name': shop_product.product.name, 'category': shop_product.product.category.key,
            'price': '10.00', 'stock': '5',
        })
        self.assertRedirects(resp, '/products/add/')
        self.assertEqual(ShopProduct.objects.filter(shopkeeper=self.shopkeeper).count(), 1)

    def test_edit_shop_product_updates_price_and_stock(self):
        shop_product = make_product(self.shopkeeper, stock=5)
        resp = self.client.post(f'/products/{shop_product.pk}/edit/', {
            'price': '199.00', 'stock': '50', 'is_active': 'yes', 'is_available': 'yes',
        })
        self.assertRedirects(resp, '/products/')
        shop_product.refresh_from_db()
        self.assertEqual(shop_product.price, Decimal('199.00'))
        self.assertEqual(shop_product.stock, 50)

    def test_edit_shop_product_toggles_availability_and_stamps_timestamp(self):
        shop_product = make_product(self.shopkeeper, is_available=True)
        before = shop_product.availability_updated_at
        self.client.post(f'/products/{shop_product.pk}/edit/', {
            'price': str(shop_product.price), 'stock': str(shop_product.stock),
            'is_active': 'yes', 'is_available': 'no',
        })
        shop_product.refresh_from_db()
        self.assertFalse(shop_product.is_available)
        self.assertGreater(shop_product.availability_updated_at, before)

    def test_editing_with_a_photo_upload_sets_a_custom_photo(self):
        shop_product = make_product(self.shopkeeper)
        self.client.post(f'/products/{shop_product.pk}/edit/', {
            'price': str(shop_product.price), 'stock': str(shop_product.stock),
            'is_active': 'yes', 'is_available': 'yes', 'photo': _fake_photo(),
        })
        shop_product.refresh_from_db()
        self.assertTrue(shop_product.custom_photo)

    def test_editing_without_a_photo_upload_leaves_an_existing_custom_photo_untouched(self):
        shop_product = make_product(self.shopkeeper)
        self.client.post(f'/products/{shop_product.pk}/edit/', {
            'price': str(shop_product.price), 'stock': str(shop_product.stock),
            'is_active': 'yes', 'is_available': 'yes', 'photo': _fake_photo(),
        })
        shop_product.refresh_from_db()
        original_name = shop_product.custom_photo.name

        self.client.post(f'/products/{shop_product.pk}/edit/', {
            'price': '55.00', 'stock': str(shop_product.stock),
            'is_active': 'yes', 'is_available': 'yes',
        })
        shop_product.refresh_from_db()
        self.assertEqual(shop_product.custom_photo.name, original_name)
        self.assertEqual(shop_product.price, Decimal('55.00'))

    def test_removing_the_custom_photo_falls_back_to_the_catalogue_photo(self):
        shop_product = make_product(self.shopkeeper)
        self.client.post(f'/products/{shop_product.pk}/edit/', {
            'price': str(shop_product.price), 'stock': str(shop_product.stock),
            'is_active': 'yes', 'is_available': 'yes', 'photo': _fake_photo(),
        })
        shop_product.refresh_from_db()
        self.assertTrue(shop_product.custom_photo)

        self.client.post(f'/products/{shop_product.pk}/edit/', {
            'price': str(shop_product.price), 'stock': str(shop_product.stock),
            'is_active': 'yes', 'is_available': 'yes', 'remove_custom_photo': 'yes',
        })
        shop_product.refresh_from_db()
        self.assertFalse(shop_product.custom_photo)

    def test_photo_property_falls_back_to_the_catalogue_photo_when_no_override_is_set(self):
        catalogue_product = self._catalogue_product(photo=_fake_photo())
        shop_product = ShopProduct.objects.create(
            shopkeeper=self.shopkeeper, product=catalogue_product, price=Decimal('10.00'), stock=5,
        )
        self.assertFalse(shop_product.custom_photo)
        self.assertEqual(shop_product.photo, catalogue_product.photo)

    def test_editing_with_a_description_sets_a_custom_description(self):
        shop_product = make_product(self.shopkeeper)
        self.client.post(f'/products/{shop_product.pk}/edit/', {
            'price': str(shop_product.price), 'stock': str(shop_product.stock),
            'is_active': 'yes', 'is_available': 'yes', 'description': 'Only sold in 2kg packs here',
        })
        shop_product.refresh_from_db()
        self.assertEqual(shop_product.custom_description, 'Only sold in 2kg packs here')
        self.assertEqual(shop_product.description, 'Only sold in 2kg packs here')

    def test_editing_without_the_description_key_leaves_an_existing_override_untouched(self):
        # A caller that doesn't know about this field at all (e.g. an
        # older integration, or a test written before it existed) should
        # never silently wipe an override a shopkeeper already set --
        # only an explicit, present-but-blank submission should do that.
        shop_product = make_product(self.shopkeeper)
        self.client.post(f'/products/{shop_product.pk}/edit/', {
            'price': str(shop_product.price), 'stock': str(shop_product.stock),
            'is_active': 'yes', 'is_available': 'yes', 'description': 'Custom notes',
        })
        self.client.post(f'/products/{shop_product.pk}/edit/', {
            'price': '77.00', 'stock': str(shop_product.stock),
            'is_active': 'yes', 'is_available': 'yes',
        })
        shop_product.refresh_from_db()
        self.assertEqual(shop_product.custom_description, 'Custom notes')
        self.assertEqual(shop_product.price, Decimal('77.00'))

    def test_clearing_the_description_falls_back_to_the_catalogue_description(self):
        catalogue_product = self._catalogue_product(description='Catalogue standard description')
        shop_product = ShopProduct.objects.create(
            shopkeeper=self.shopkeeper, product=catalogue_product, price=Decimal('10.00'), stock=5,
            custom_description='Shop-specific note',
        )
        self.client.post(f'/products/{shop_product.pk}/edit/', {
            'price': '10.00', 'stock': '5', 'is_active': 'yes', 'is_available': 'yes', 'description': '',
        })
        shop_product.refresh_from_db()
        self.assertEqual(shop_product.custom_description, '')
        self.assertEqual(shop_product.description, 'Catalogue standard description')

    def test_editing_the_name_sets_a_custom_name_without_touching_the_catalogue(self):
        catalogue_product = self._catalogue_product(name='Catalogue Name')
        shop_product = ShopProduct.objects.create(
            shopkeeper=self.shopkeeper, product=catalogue_product, price=Decimal('10.00'), stock=5,
        )
        self.client.post(f'/products/{shop_product.pk}/edit/', {
            'name': 'My Shop Name', 'price': '10.00', 'stock': '5',
            'is_active': 'yes', 'is_available': 'yes', 'description': '',
        })
        shop_product.refresh_from_db()
        catalogue_product.refresh_from_db()
        self.assertEqual(shop_product.custom_name, 'My Shop Name')
        self.assertEqual(shop_product.name, 'My Shop Name')
        self.assertEqual(catalogue_product.name, 'Catalogue Name')

    def test_a_custom_name_never_leaks_to_another_shop_sharing_the_catalogue_product(self):
        catalogue_product = self._catalogue_product(name='Shared Product Name')
        my_listing = ShopProduct.objects.create(
            shopkeeper=self.shopkeeper, product=catalogue_product, price=Decimal('10.00'), stock=5,
        )
        other_shop = make_shopkeeper(mobile_number='9000000002', email='othershop@example.com')
        other_listing = ShopProduct.objects.create(
            shopkeeper=other_shop, product=catalogue_product, price=Decimal('12.00'), stock=3,
        )
        self.client.post(f'/products/{my_listing.pk}/edit/', {
            'name': 'Only My Name', 'price': '10.00', 'stock': '5',
            'is_active': 'yes', 'is_available': 'yes', 'description': '',
        })
        other_listing.refresh_from_db()
        self.assertEqual(other_listing.name, 'Shared Product Name')

    def test_clearing_the_name_falls_back_to_the_catalogue_name(self):
        catalogue_product = self._catalogue_product(name='Catalogue Name')
        shop_product = ShopProduct.objects.create(
            shopkeeper=self.shopkeeper, product=catalogue_product, price=Decimal('10.00'), stock=5,
            custom_name='Old Custom Name',
        )
        self.client.post(f'/products/{shop_product.pk}/edit/', {
            'name': '', 'price': '10.00', 'stock': '5', 'is_active': 'yes', 'is_available': 'yes', 'description': '',
        })
        shop_product.refresh_from_db()
        self.assertEqual(shop_product.custom_name, '')
        self.assertEqual(shop_product.name, 'Catalogue Name')

    def test_delete_shop_product(self):
        shop_product = make_product(self.shopkeeper)
        self.client.post(f'/products/{shop_product.pk}/delete/')
        self.assertFalse(ShopProduct.objects.filter(pk=shop_product.pk).exists())

    def test_delete_shop_product_with_past_orders_still_hard_deletes(self):
        # Past orders reference the shared catalogue Product directly
        # (OrderItem.product), not this shop's ShopProduct listing of it --
        # so unlike the old shop-owned Product (which used to PROTECT
        # against this), removing a ShopProduct never touches order
        # history, and there's no soft-delete fallback needed any more.
        shop_product = make_product(self.shopkeeper)
        customer = make_customer()
        make_order(self.shopkeeper, customer, items=[(shop_product, 1, Decimal('10.00'))])

        resp = self.client.post(f'/products/{shop_product.pk}/delete/')
        self.assertRedirects(resp, '/products/')
        self.assertFalse(ShopProduct.objects.filter(pk=shop_product.pk).exists())
        self.assertTrue(Product.objects.filter(pk=shop_product.product_id).exists())

    def test_cannot_edit_another_shops_product(self):
        other_shop = make_shopkeeper(mobile_number='9000000001', email='other@example.com')
        other_shop_product = make_product(other_shop)
        resp = self.client.get(f'/products/{other_shop_product.pk}/edit/')
        self.assertEqual(resp.status_code, 404)

    def test_product_list_excludes_inactive_products(self):
        active = make_product(self.shopkeeper, name='Active Item')
        inactive = make_product(self.shopkeeper, name='Archived Item', is_active=False)
        resp = self.client.get('/products/')
        products = list(resp.context['products'])
        self.assertIn(active, products)
        self.assertNotIn(inactive, products)


# ---------------------------------------------------------------------------
# Shared catalogue behaviour: "Shop <- ShopProduct -> Product" -- the same
# catalogue Product carried by two shops is two independent ShopProduct
# rows (own price/stock/availability each), but shares the underlying
# catalogue data (name, brand, category, description, photo) live, not a
# copy -- see apps.products.models.ShopProduct's own passthrough
# properties.
# ---------------------------------------------------------------------------
class SharedCatalogueTests(TestCase):
    def setUp(self):
        self.category, _ = ProductCategory.objects.get_or_create(key='groceries', defaults={'name': 'Groceries'})
        self.product = Product.objects.create(
            name='Rice 5kg', brand='Acme', category=self.category, description='Fine rice',
        )

    def test_two_shops_can_carry_the_same_catalogue_product_independently(self):
        shop_a = make_shopkeeper(mobile_number='9000000001', email='shopa@example.com')
        shop_b = make_shopkeeper(mobile_number='9000000002', email='shopb@example.com')

        listing_a = ShopProduct.objects.create(shopkeeper=shop_a, product=self.product, price=Decimal('100.00'), stock=5)
        listing_b = ShopProduct.objects.create(shopkeeper=shop_b, product=self.product, price=Decimal('150.00'), stock=20)

        self.assertEqual(Product.objects.filter(pk=self.product.pk).count(), 1)
        self.assertEqual(ShopProduct.objects.filter(product=self.product).count(), 2)
        self.assertNotEqual(listing_a.price, listing_b.price)
        self.assertNotEqual(listing_a.stock, listing_b.stock)

        # Changing one shop's listing must not touch the other's.
        listing_a.price = Decimal('120.00')
        listing_a.save(update_fields=['price'])
        listing_b.refresh_from_db()
        self.assertEqual(listing_b.price, Decimal('150.00'))

    def test_shop_product_passthrough_properties_read_the_live_catalogue_data(self):
        shopkeeper = make_shopkeeper()
        listing = ShopProduct.objects.create(shopkeeper=shopkeeper, product=self.product, price=Decimal('10.00'), stock=1)

        self.assertEqual(listing.name, 'Rice 5kg')
        self.assertEqual(listing.brand, 'Acme')
        self.assertEqual(listing.category, self.category)
        self.assertEqual(listing.description, 'Fine rice')

        # Renaming the shared catalogue item (an administrator's action --
        # see apps.products.admin) shows up immediately through every
        # shop's listing, since these are live passthroughs, not a copy
        # taken when the ShopProduct was created.
        self.product.name = 'Rice 10kg'
        self.product.save(update_fields=['name'])
        listing.refresh_from_db()
        self.assertEqual(listing.name, 'Rice 10kg')

    def test_deleting_a_shop_product_leaves_the_catalogue_product_intact(self):
        shopkeeper = make_shopkeeper()
        listing = ShopProduct.objects.create(shopkeeper=shopkeeper, product=self.product, price=Decimal('10.00'), stock=1)
        listing.delete()
        self.assertTrue(Product.objects.filter(pk=self.product.pk).exists())

    def test_unique_shop_product_constraint_blocks_a_shop_listing_the_same_product_twice(self):
        shopkeeper = make_shopkeeper()
        ShopProduct.objects.create(shopkeeper=shopkeeper, product=self.product, price=Decimal('10.00'), stock=1)
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                ShopProduct.objects.create(shopkeeper=shopkeeper, product=self.product, price=Decimal('20.00'), stock=2)


# ---------------------------------------------------------------------------
# Shopkeeper's own product search (distinct from the customer-facing
# search in apps.accounts.tests.NearbyShopsAvailabilityTests/
# AnonymousSearchAccessTests -- this one is scoped to *this shop's own*
# listings, not every shop's).
# ---------------------------------------------------------------------------
class ProductSearchSuggestionsTests(LoggedInShopkeeperTestCase):
    def test_anonymous_request_is_rejected(self):
        self.client.logout()
        resp = self.client.get('/products/search-suggestions/', {'q': 'rice'})
        self.assertEqual(resp.status_code, 401)

    def test_only_matches_this_shops_own_products(self):
        make_product(self.shopkeeper, name='Rice 5kg')
        other_shop = make_shopkeeper(mobile_number='9000000001', email='other@example.com')
        make_product(other_shop, name='Rice 10kg')

        resp = self.client.get('/products/search-suggestions/', {'q': 'rice'})
        data = resp.json()
        self.assertEqual(len(data['suggestions']), 1)


# ---------------------------------------------------------------------------
# Stock management: low-stock / out-of-stock notifications on deduction
# ---------------------------------------------------------------------------
class StockDeductionTests(TestCase):
    def setUp(self):
        self.shopkeeper = make_shopkeeper()
        self.customer = make_customer()

    def _order_for(self, shop_product, quantity):
        return make_order(self.shopkeeper, self.customer, items=[(shop_product, quantity)])

    def test_low_stock_notification_fires_when_threshold_crossed(self):
        shop_product = make_product(self.shopkeeper, stock=6, low_stock_threshold=5)
        order = self._order_for(shop_product, quantity=2)  # 6 - 2 = 4, at/under threshold
        _deduct_order_items(order, self.shopkeeper)
        shop_product.refresh_from_db()
        self.assertEqual(shop_product.stock, 4)
        self.assertTrue(
            Notification.objects.filter(
                shopkeeper=self.shopkeeper, notif_type='low_stock', product=shop_product.product,
            ).exists()
        )

    def test_out_of_stock_notification_fires_when_stock_hits_zero(self):
        shop_product = make_product(self.shopkeeper, stock=2, low_stock_threshold=5)
        order = self._order_for(shop_product, quantity=2)
        _deduct_order_items(order, self.shopkeeper)
        shop_product.refresh_from_db()
        self.assertEqual(shop_product.stock, 0)
        self.assertTrue(
            Notification.objects.filter(
                shopkeeper=self.shopkeeper, notif_type='out_of_stock', product=shop_product.product,
            ).exists()
        )

    def test_shortfall_raises_instead_of_silently_clamping(self):
        # Regression test: this used to clamp stock to 0 and let the order
        # go through even when there wasn't enough stock to cover it. Now
        # it raises so the caller's transaction rolls back instead of
        # recording a sale for stock that was never actually deducted.
        shop_product = make_product(self.shopkeeper, stock=1, low_stock_threshold=5)
        order = self._order_for(shop_product, quantity=5)  # more than available
        with self.assertRaises(InsufficientStockError):
            _deduct_order_items(order, self.shopkeeper)
        shop_product.refresh_from_db()
        self.assertEqual(shop_product.stock, 1)  # untouched


# ---------------------------------------------------------------------------
# "Notify me when back in stock"
# ---------------------------------------------------------------------------
class NotifyMeTests(TestCase):
    def setUp(self):
        self.shopkeeper = make_shopkeeper()
        self.customer = make_customer()
        login_as_customer(self.client, self.customer)

    def test_subscribe_to_out_of_stock_product(self):
        shop_product = make_product(self.shopkeeper, stock=0)
        resp = self.client.post(f'/product/{shop_product.pk}/notify-me/')
        self.assertRedirects(resp, f'/product/{shop_product.pk}/')
        self.assertTrue(StockAlert.objects.filter(customer=self.customer, shop_product=shop_product).exists())

    def test_cannot_subscribe_to_in_stock_product(self):
        shop_product = make_product(self.shopkeeper, stock=5)
        self.client.post(f'/product/{shop_product.pk}/notify-me/')
        self.assertFalse(StockAlert.objects.filter(customer=self.customer, shop_product=shop_product).exists())

    def test_cancel_subscription(self):
        shop_product = make_product(self.shopkeeper, stock=0)
        StockAlert.objects.create(customer=self.customer, shop_product=shop_product)
        self.client.post(f'/product/{shop_product.pk}/notify-me/cancel/')
        self.assertFalse(StockAlert.objects.filter(customer=self.customer, shop_product=shop_product).exists())

    def test_restocking_notifies_and_clears_subscribers(self):
        shop_product = make_product(self.shopkeeper, stock=0)
        StockAlert.objects.create(customer=self.customer, shop_product=shop_product)

        from apps.products.views import notify_back_in_stock
        shop_product.stock = 3
        shop_product.save(update_fields=['stock'])
        notify_back_in_stock(shop_product)

        self.assertTrue(
            Notification.objects.filter(customer=self.customer, notif_type='back_in_stock').exists()
        )
        self.assertFalse(StockAlert.objects.filter(customer=self.customer, shop_product=shop_product).exists())

    def test_notify_me_requires_login(self):
        self.client.session.flush()
        shop_product = make_product(self.shopkeeper, stock=0)
        resp = self.client.post(f'/product/{shop_product.pk}/notify-me/')
        self.assertRedirects(resp, '/login/')


# ---------------------------------------------------------------------------
# New-offer notifications
# ---------------------------------------------------------------------------
class OfferNotificationTests(LoggedInShopkeeperTestCase):
    shopkeeper_kwargs = {'latitude': Decimal("17.000000"), 'longitude': Decimal("78.000000")}

    def _post(self, **overrides):
        today = timezone.localdate()
        data = dict(
            title='10% off', discount_percent='10', product='',
            start_date=today.isoformat(), end_date=(today + timedelta(days=7)).isoformat(),
        )
        data.update(overrides)
        return self.client.post('/offers/add/', data)

    def test_only_notifies_customers_within_radius(self):
        # Regression test: creating an offer used to notify every customer
        # in the system regardless of distance from the shop.
        nearby = make_customer(
            mobile_number='9000000001', email='nearby@example.com',
            latitude=Decimal("17.010000"), longitude=Decimal("78.010000"),  # ~1.5km away
        )
        far_away = make_customer(
            mobile_number='9000000002', email='faraway@example.com',
            latitude=Decimal("28.700000"), longitude=Decimal("77.100000"),  # Delhi, >1000km away
        )
        no_location = make_customer(mobile_number='9000000003', email='nolocation@example.com')

        resp = self._post()
        self.assertRedirects(resp, '/offers/')

        self.assertTrue(
            Notification.objects.filter(customer=nearby, notif_type='new_offer').exists()
        )
        self.assertFalse(
            Notification.objects.filter(customer=far_away, notif_type='new_offer').exists()
        )
        self.assertFalse(
            Notification.objects.filter(customer=no_location, notif_type='new_offer').exists()
        )


# ---------------------------------------------------------------------------
# Offer.apply_to() -- shared discount-price calculation
# ---------------------------------------------------------------------------
class OfferApplyToTests(TestCase):
    # Regression tests: this used to be reimplemented at 4 separate call
    # sites (3 of them via float, 1 via Decimal), risking the same binary
    # floating-point rounding error fixed for product price itself.

    def test_applies_percentage_discount(self):
        offer = Offer(discount_percent=10)
        self.assertEqual(offer.apply_to(Decimal('250.00')), Decimal('225.00'))

    def test_result_is_always_decimal_with_two_places(self):
        offer = Offer(discount_percent=33)
        result = offer.apply_to(Decimal('19.99'))
        self.assertIsInstance(result, Decimal)
        self.assertEqual(result, Decimal('13.39'))  # 19.99 * 0.67 = 13.3933, rounds to 13.39

    def test_zero_discount_returns_original_price(self):
        offer = Offer(discount_percent=0)
        self.assertEqual(offer.apply_to(Decimal('100.00')), Decimal('100.00'))


# ---------------------------------------------------------------------------
# Model-level constraints (ShopProduct price, Offer discount/dates) -- the
# database-level backstop behind the view-layer checks in
# _validate_shop_product_fields / _validate_offer_fields above.
# ---------------------------------------------------------------------------
class ProductModelConstraintTests(TestCase):
    def setUp(self):
        self.shopkeeper = make_shopkeeper()

    def test_negative_shop_product_price_rejected_at_the_database_level(self):
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                make_product(self.shopkeeper, price=Decimal('-1.00'))

    def test_zero_discount_offer_rejected_at_the_database_level(self):
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                Offer.objects.create(
                    shopkeeper=self.shopkeeper, title='Bad offer', discount_percent=0,
                    start_date=timezone.localdate(), end_date=timezone.localdate(),
                )

    def test_over_100_percent_discount_offer_rejected_at_the_database_level(self):
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                Offer.objects.create(
                    shopkeeper=self.shopkeeper, title='Bad offer', discount_percent=101,
                    start_date=timezone.localdate(), end_date=timezone.localdate(),
                )

    def test_offer_end_date_before_start_date_rejected_at_the_database_level(self):
        today = timezone.localdate()
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                Offer.objects.create(
                    shopkeeper=self.shopkeeper, title='Bad offer', discount_percent=10,
                    start_date=today, end_date=today - timedelta(days=1),
                )
