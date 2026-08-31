from collections import Counter

from django.db import models
from django.shortcuts import render, redirect, get_object_or_404
from django.urls import reverse
from django.http import JsonResponse
from django.utils import timezone
from django.db.models import Prefetch
from django.views.decorators.cache import never_cache

from django.utils.translation import get_language, gettext as _

from apps.products.models import ShopProduct, ProductCategory, Offer
from apps.shops.models import Shopkeeper
from apps.common.validators import parse_coord
from apps.common.suggestions import build_product_suggestions
from apps.accounts.models import CartItem, StockAlert
from apps.common.geo import DEFAULT_RADIUS_KM, haversine_km
from ._shared import _get_session_customer, _require_customer, _cart_count, _best_offer_for_product


def _annotate_notify_subscriptions(customer, products):
    """Set `is_notify_subscribed` on each out-of-stock product (a
    ShopProduct) depending on whether this customer already has a pending
    back-in-stock alert for it."""
    out_of_stock_ids = {p.pk for p in products if not p.in_stock}
    subscribed_ids = set(
        StockAlert.objects.filter(customer=customer, shop_product_id__in=out_of_stock_ids)
        .values_list('shop_product_id', flat=True)
    ) if out_of_stock_ids else set()
    for product in products:
        product.is_notify_subscribed = product.pk in subscribed_ids


def _valid_category_or_blank(value):
    """Returns `value` if it's a real ProductCategory key, else '' -- used
    to silently ignore an unknown/stale category filter instead of
    erroring out on it."""
    if not value:
        return ''
    return value if ProductCategory.objects.filter(key=value).exists() else ''

@never_cache
def home_view(request):
    customer, bounce = _require_customer(request)
    if bounce:
        return bounce

    available = ShopProduct.objects.filter(
        shopkeeper__is_approved=True, is_active=True, is_available=True,
    ).select_related('shopkeeper', 'product', 'product__category')

    # Only show products from shops within the customer's region -- same
    # default radius used on the nearby-shops page -- instead of every
    # approved shop regardless of distance. Without a saved location at
    # all, there's no region to scope to -- show nothing (matching
    # nearby_shops_api_view's own "location required" stance) rather than
    # falling back to every approved shop nationwide, which would put
    # far-away, out-of-region products in front of a customer under a
    # "Popular Products" heading that implies they're nearby.
    if customer.latitude is not None and customer.longitude is not None:
        in_range_ids = [
            shop_product.pk for shop_product in available
            if (d := haversine_km(customer.latitude, customer.longitude,
                                    shop_product.shopkeeper.latitude, shop_product.shopkeeper.longitude)) is not None
            and d <= DEFAULT_RADIUS_KM
        ]
        available = available.filter(pk__in=in_range_ids)
    else:
        available = available.none()
    search_query = request.GET.get('q', '').strip()
    selected_category = _valid_category_or_blank(request.GET.get('category', ''))

    # "Popular" means most bought by customers in this region: rank by total
    # quantity sold (across completed/in-progress orders, excluding
    # cancelled ones) for the products already scoped to the customer's
    # region above. Actually-sold products always rank first (nulls_last
    # puts every zero-sales product after every real sale); zero-sales
    # products still fill out the rest of the list (newest first) rather
    # than being excluded, so this never looks emptier than the region
    # actually is just because few real sales exist yet.
    # order_items is on the catalogue Product (OrderItem.product), reached
    # here through ShopProduct.product.
    products = available.annotate(
        region_sales=models.Sum(
            'product__order_items__quantity',
            filter=~models.Q(product__order_items__order__status='cancelled'),
        )
    ).order_by(models.F('region_sales').desc(nulls_last=True), '-created_at')
    if selected_category:
        products = products.filter(product__category__key=selected_category)
    if search_query:
        products = products.filter(product__name__icontains=search_query)

    lang = get_language()
    category_cards = [
        {
            'value': category.key,
            'label': category.localized_name(lang),
            'count': available.filter(product__category=category).count(),
            'active': category.key == selected_category,
        }
        for category in ProductCategory.objects.all()
    ]

    selected_category_label = next(
        (c.localized_name(lang) for c in ProductCategory.objects.all() if c.key == selected_category), ''
    )

    popular_products = list(products[:20])

    # Attach the best live offer (if any) to each product, same rule as the
    # product detail page: an offer targeted at this exact product wins over
    # a shop-wide offer, and among ties the higher discount wins.
    today = timezone.localdate()
    if popular_products:
        shopkeeper_ids = {p.shopkeeper_id for p in popular_products}
        catalogue_product_ids = {p.product_id for p in popular_products}

        live_offers = Offer.objects.filter(
            shopkeeper_id__in=shopkeeper_ids,
            is_active=True,
            start_date__lte=today,
            end_date__gte=today,
        ).filter(
            models.Q(product_id__in=catalogue_product_ids) | models.Q(product__isnull=True)
        ).order_by('-discount_percent')

        offer_by_product = {}
        offer_by_shop = {}
        for offer in live_offers:
            if offer.product_id:
                offer_by_product.setdefault(offer.product_id, offer)
            else:
                offer_by_shop.setdefault(offer.shopkeeper_id, offer)

        for shop_product in popular_products:
            best_offer = offer_by_product.get(shop_product.product_id) or offer_by_shop.get(shop_product.shopkeeper_id)
            shop_product.active_offer = best_offer
            shop_product.discounted_price = best_offer.apply_to(shop_product.price) if best_offer else None

        _annotate_notify_subscriptions(customer, popular_products)

    js_messages = {
        'noGeoSupport': _('Location services are not available on this device.'),
        'updateFailed': _('Could not update your location. Please try again.'),
        'accessDenied': _('Could not access your location. Please check location permissions and try again.'),
        'locationImprecise': _('Your location was not precise enough to save. Please try again.'),
    }
    context = {
        'customer': customer,
        'popular_products': popular_products,
        'category_cards': category_cards,
        'selected_category': selected_category,
        'selected_category_label': selected_category_label,
        'search_query': search_query,
        'cart_count': _cart_count(customer),
        'js_messages': js_messages,
    }
    return render(request, 'accounts/home.html', context)
def product_search_suggestions_view(request):
    """Returns up to 8 matching product suggestions as JSON for the
    customer home page's live search dropdown. Scoped to products from
    approved, active shopkeepers."""
    if not request.user.is_authenticated or not hasattr(request.user, 'customer'):
        return JsonResponse({'suggestions': []}, status=401)

    query = request.GET.get('q', '').strip()
    if not query or len(query) < 2:
        return JsonResponse({'suggestions': []})

    matches = ShopProduct.objects.filter(
        shopkeeper__is_approved=True,
        is_active=True,
    ).filter(
        models.Q(product__name__icontains=query) | models.Q(product__brand__icontains=query)
    ).select_related('shopkeeper', 'product').order_by('product__name')[:8]

    return JsonResponse({'suggestions': build_product_suggestions(matches, include_extra=True)})


@never_cache
def nearby_shops_view(request):
    """Renders the search + map page. Shop data itself is fetched by the
    page's JS from nearby_shops_api_view, once it has a lat/lng to search
    with (either fresh from the browser, or the customer's saved location)."""
    customer, bounce = _require_customer(request)
    if bounce:
        return bounce

    search_query = request.GET.get('q', '').strip()
    selected_category = _valid_category_or_blank(request.GET.get('category', '').strip())

    lang = get_language()
    # Translated once, server-side, then handed to the template as plain
    # data (see nearby_shops.html's json_script use) rather than as
    # {% trans %} tags inside the page's own <script> tag -- keeps that
    # script's actual executable content to just the JSON.parse call, so
    # a strict CSP (script-src with no 'unsafe-inline') has far less
    # inline-script surface to grant an exception for.
    js_messages = {
        'usingSavedLocation': _('Showing your saved address, not your current location.'),
        'gettingLocation': _('Getting your current location...'),
        'noGeoSupport': _('This browser does not support location access.'),
        'locationError': _('Could not get your location. Check that location access is allowed for this site, and that you are on a secure (https) connection.'),
        'youAreHere': _('You are here'),
        'viewShop': _('View Shop'),
        'noProductsFound': _('No products found nearby'),
        'noShopsFound': _('No shops found nearby'),
        'emptyResults': _('No nearby shops have this product in stock right now.'),
        'noPhoto': _('No photo'),
        'typeMore': _('Type at least 2 characters to search, or clear the box to see all nearby shops.'),
        'needLocation': _('We need your location to find nearby shops.'),
        'searching': _('Searching nearby shops...'),
        'finding': _('Finding shops near you...'),
        'somethingWrong': _('Something went wrong.'),
        'serverError': _('Could not reach the server. Please try again.'),
        'enableLocation': _('Enable location access, or set your address in your profile, to see nearby shops.'),
        'locationImprecise': _("Your device's current location isn't precise enough, so we're showing results for your saved address instead."),
        'locationImpreciseNoFallback': _('Your location may not be precise -- results might not be from your exact area. Set your address in your profile for better accuracy.'),
    }
    context = {
        'customer': customer,
        'search_query': search_query,
        'selected_category': selected_category,
        'category_choices': [(c.key, c.localized_name(lang)) for c in ProductCategory.objects.all()],
        'default_radius_km': DEFAULT_RADIUS_KM,
        'cart_count': _cart_count(customer),
        'js_messages': js_messages,
    }
    return render(request, 'accounts/nearby_shops.html', context)

@never_cache
def nearby_shops_api_view(request):
    """GET /api/shops/nearby/?q=<product>&lat=..&lng=..&radius=..

    Returns shops (from approved shopkeepers) with matching, in-stock,
    active products, within `radius` km of (lat, lng), nearest first.
    """
    customer = _get_session_customer(request)
    if not customer:
        return JsonResponse({'error': 'login_required', 'message': 'Please log in.'}, status=401)

    # A product query narrows results to shops carrying that product.
    # An empty query is allowed -- it just means "show me the nearest
    # shops", same as opening the page for the first time.
    query = request.GET.get('q', '').strip()
    if query and len(query) < 2:
        return JsonResponse({
            'error': 'invalid_query',
            'message': 'Enter at least 2 characters to search for a product.',
        }, status=400)

    # An optional category filter (e.g. "tools", "groceries"). Silently
    # ignored if it isn't one of the known categories, same as elsewhere
    # in this file, rather than erroring out on a stray/stale value.
    category = _valid_category_or_blank(request.GET.get('category', '').strip())

    # Prefer coordinates sent for this request (fresh browser geolocation),
    # fall back to the customer's saved location. Both are validated --
    # never trust raw lat/lng from the client for anything beyond a
    # read-only distance calculation.
    lat = parse_coord(request.GET.get('lat'), -90, 90)
    lng = parse_coord(request.GET.get('lng'), -180, 180)
    if lat is None or lng is None:
        lat = float(customer.latitude) if customer.latitude is not None else None
        lng = float(customer.longitude) if customer.longitude is not None else None

    if lat is None or lng is None:
        return JsonResponse({
            'error': 'location_required',
            'message': 'We need your location to find nearby shops.',
        }, status=400)

    try:
        radius_km = float(request.GET.get('radius', 5))
    except (TypeError, ValueError):
        radius_km = 5
    radius_km = max(1, min(radius_km, 25))  # keep the radius within an allowed range

    matches = ShopProduct.objects.filter(
        shopkeeper__is_approved=True,
        is_active=True,
        is_available=True,
        stock__gt=0,
        shopkeeper__latitude__isnull=False,
        shopkeeper__longitude__isnull=False,
    ).select_related('shopkeeper', 'shopkeeper__village', 'product', 'product__category').order_by('price')

    if query:
        matches = matches.filter(models.Q(product__name__icontains=query) | models.Q(product__brand__icontains=query))

    if category:
        matches = matches.filter(product__category__key=category)

    # With no product query, cap how many sample products we attach per
    # shop (there's no specific product to narrow on, so just show a
    # preview rather than every item they stock).
    max_products_per_shop = None if query else 5

    lang = getattr(request, 'LANGUAGE_CODE', 'en')
    shops_by_id = {}
    # Tallies how many matched products fall into each category, per shop,
    # so the shop's marker can use an icon for its dominant category
    # instead of one generic icon for every shop.
    category_counts_by_shop = {}
    # Groups same-named products together (case-insensitive) so a search
    # shows one card per product with all the shops carrying it, rather
    # than one card per shop-product pairing.
    groups_by_name = {}
    for shop_product in matches:
        shop = shop_product.shopkeeper
        distance_km = haversine_km(lat, lng, shop.latitude, shop.longitude)
        if distance_km is None or distance_km > radius_km:
            continue

        entry = shops_by_id.get(shop.pk)
        if entry is None:
            address_parts = [shop.street, shop.village.name, shop.mandal, shop.district]
            entry = {
                'shop_id': shop.pk,
                'shop_name': shop.shop_name,
                'shop_photo': shop.shop_photo.url if shop.shop_photo else '',
                'latitude': float(shop.latitude),
                'longitude': float(shop.longitude),
                'address': ', '.join(part for part in address_parts if part),
                'distance_km': round(distance_km, 2),
                'delivery_available': shop.delivery_available,
                'pickup_available': shop.pickup_available,
                'shop_url': reverse('accounts:shop_products', args=[shop.pk]),
                'products': [],
            }
            shops_by_id[shop.pk] = entry

        category_counts_by_shop.setdefault(shop.pk, Counter())[shop_product.category.key] += 1

        localized_name = shop_product.localized_name(lang)

        product_entry = {
            'id': shop_product.pk,
            'name': localized_name,
            'category': shop_product.category.key,
            'photo': shop_product.photo.url if shop_product.photo else '',
            'price': float(shop_product.price),
            'stock': shop_product.stock,
            'detail_url': reverse('accounts:product_detail', args=[shop_product.pk]),
            # Shop context, so an offer row can be shown inside a grouped
            # product card without a further lookup.
            'shop_id': shop.pk,
            'shop_name': shop.shop_name,
            'distance_km': round(distance_km, 2),
            'shop_url': reverse('accounts:shop_products', args=[shop.pk]),
        }

        if max_products_per_shop is None or len(entry['products']) < max_products_per_shop:
            entry['products'].append(product_entry)

        if query:
            # Group key is the localized name, lowercased -- "Rice" and
            # "rice" from two different shopkeepers should collapse into
            # one card, but distinct products (e.g. "Rice 5kg" vs "Rice
            # Bran Oil") should not.
            group_key = localized_name.strip().lower()
            group = groups_by_name.get(group_key)
            if group is None:
                group = {
                    'name': localized_name,
                    'photo': product_entry['photo'],
                    'offers': [],
                }
                groups_by_name[group_key] = group
            group['offers'].append(product_entry)
            if not group['photo'] and product_entry['photo']:
                group['photo'] = product_entry['photo']

    # A shop can carry products across several categories, so there's no
    # single stored "category" on the shop itself -- use whichever
    # category shows up most among this shop's matched products so the
    # map marker can reflect what the shop is mainly known for here.
    for shop_id, entry in shops_by_id.items():
        counts = category_counts_by_shop.get(shop_id)
        entry['category'] = counts.most_common(1)[0][0] if counts else ''

    shops = sorted(shops_by_id.values(), key=lambda s: s['distance_km'])

    products_flat = []
    for group in groups_by_name.values():
        offers = group['offers']

        # Rank each shop's offer by distance only -- nearest shop first,
        # price as a tiebreaker when two shops are equally far.
        offers.sort(key=lambda o: (o['distance_km'], o['price']))

        prices = [o['price'] for o in offers]
        distances = [o['distance_km'] for o in offers]

        group['shop_count'] = len(offers)
        group['min_price'] = min(prices)
        group['min_distance_km'] = min(distances)
        products_flat.append(group)

    # Groups themselves are ordered by their nearest offer, so the
    # product with a shop closest to the customer shows first.
    products_flat.sort(key=lambda g: g['offers'][0]['distance_km'])

    return JsonResponse({
        'query': query,
        'category': category,
        'radius_km': radius_km,
        'user_lat': lat,
        'user_lng': lng,
        'shop_count': len(shops),
        'product_count': len(products_flat),
        'shops': shops,
        'products': products_flat,
    })

@never_cache
def product_detail_view(request, pk):
    customer, bounce = _require_customer(request)
    if bounce:
        return bounce

    product = get_object_or_404(
        ShopProduct.objects.select_related('shopkeeper', 'product', 'product__category'),
        pk=pk,
        shopkeeper__is_approved=True,
        is_active=True,
        is_available=True,
    )

    today = timezone.localdate()
    offer = _best_offer_for_product(product, today)

    discounted_price = offer.apply_to(product.price) if offer else None

    distance_km = haversine_km(
        customer.latitude, customer.longitude,
        product.shopkeeper.latitude, product.shopkeeper.longitude,
    )

    # So the page can show "already in your cart: N" with a quantity
    # stepper instead of a plain "Add to Cart" button when this
    # product is already sitting in the customer's cart.
    cart_item = CartItem.objects.filter(customer=customer, shop_product=product).first()

    context = {
        'customer': customer,
        'product': product,
        'offer': offer,
        'discounted_price': discounted_price,
        'delivery_available': product.shopkeeper.delivery_available,
        'pickup_available': product.shopkeeper.pickup_available,
        'distance_km': distance_km,
        'cart_count': _cart_count(customer),
        'cart_item': cart_item,
        'cart_quantity': cart_item.quantity if cart_item else 0,
        'is_notify_subscribed': (
            not product.in_stock
            and StockAlert.objects.filter(customer=customer, shop_product=product).exists()
        ),

    }
    return render(request, 'accounts/product_detail.html', context)


@never_cache
def category_view(request, category):
    customer, bounce = _require_customer(request)
    if bounce:
        return bounce

    category_obj = ProductCategory.objects.filter(key=category).first()
    if not category_obj:
        return redirect('accounts:home')
    category_label = category_obj.localized_name(get_language())

    products = ShopProduct.objects.filter(
        shopkeeper__is_approved=True, product__category=category_obj, is_active=True, is_available=True,
    ).select_related('shopkeeper', 'product', 'product__category').order_by('-created_at')

    search_query = request.GET.get('q', '').strip()
    if search_query:
        products = products.filter(product__name__icontains=search_query)

    products = list(products)
    _annotate_notify_subscriptions(customer, products)

    context = {
        'customer': customer,
        'category': category,
        'category_label': category_label,
        'products': products,
        'search_query': search_query,
    }
    return render(request, 'accounts/category.html', context)


@never_cache
def category_shops_view(request, category):
    customer, bounce = _require_customer(request)
    if bounce:
        return bounce

    if _valid_category_or_blank(category) != category:
        return redirect('accounts:home')

    category_obj = ProductCategory.objects.filter(key=category).first()
    category_label = category_obj.localized_name(get_language()) if category_obj else ''

    shops = Shopkeeper.objects.filter(
        is_approved=True,
        shop_products__product__category=category_obj,
        shop_products__is_active=True,
        shop_products__is_available=True,
    ).distinct().prefetch_related(
        Prefetch(
            'shop_products',
            queryset=ShopProduct.objects.filter(
                product__category=category_obj, is_active=True, is_available=True,
            ).select_related('product', 'product__category').order_by('-created_at'),
            to_attr='category_products',
        )
    )

    shops = list(shops)
    for shop in shops:
        shop.distance_km = haversine_km(customer.latitude, customer.longitude, shop.latitude, shop.longitude)

    # Drop shops outside the customer's region -- previously every approved
    # shop with a matching product was shown regardless of distance.
    if customer.latitude is not None and customer.longitude is not None:
        shops = [s for s in shops if s.distance_km is not None and s.distance_km <= DEFAULT_RADIUS_KM]

    shops.sort(key=lambda s: (s.distance_km is None, s.distance_km))
    _annotate_notify_subscriptions(
        customer, [product for shop in shops for product in shop.category_products]
    )

    context = {
        'customer': customer,
        'category': category,
        'category_label': category_label,
        'shops': shops,
    }
    return render(request, 'accounts/category_shops.html', context)


@never_cache
def shop_products_view(request, pk):
    """All active products for a single shop -- reached by tapping a shop
    card in the nearby-shops list."""
    customer, bounce = _require_customer(request)
    if bounce:
        return bounce

    shop = get_object_or_404(Shopkeeper, pk=pk, is_approved=True)

    products = ShopProduct.objects.filter(
        shopkeeper=shop, is_active=True, is_available=True,
    ).select_related('product', 'product__category').order_by('-created_at')

    _annotate_notify_subscriptions(customer, products)

    context = {
        'customer': customer,
        'shop': shop,
        'distance_km': haversine_km(customer.latitude, customer.longitude, shop.latitude, shop.longitude),
        'products': products,
    }
    return render(request, 'accounts/shop_products.html', context)

def customer_offers_view(request):
    customer, bounce = _require_customer(request)
    if bounce:
        return bounce

    today = timezone.localdate()
    offers = Offer.objects.filter(
        shopkeeper__is_approved=True,
        is_active=True,
        start_date__lte=today,
        end_date__gte=today,
    ).select_related('shopkeeper', 'product').order_by('-created_at')

    offers = list(offers)

    # offer.product is the shared catalogue item -- its price (to show
    # "was ₹X, now ₹Y") and the link to view/add it are both shop-specific,
    # so resolve each offer's actual ShopProduct too.
    shop_products_by_key = {
        (sp.shopkeeper_id, sp.product_id): sp
        for sp in ShopProduct.objects.filter(
            shopkeeper_id__in={o.shopkeeper_id for o in offers},
            product_id__in={o.product_id for o in offers if o.product_id},
        ).select_related('product')
    }
    for offer in offers:
        shop_product = shop_products_by_key.get((offer.shopkeeper_id, offer.product_id)) if offer.product_id else None
        offer.shop_product = shop_product
        offer.discounted_price = offer.apply_to(shop_product.price) if shop_product else None

    context = {
        'customer': customer,
        'offers': offers,
    }
    return render(request, 'accounts/offers.html', context)
