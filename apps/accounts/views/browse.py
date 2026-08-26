import math
from collections import Counter

from django.db import models
from django.shortcuts import render, redirect, get_object_or_404
from django.urls import reverse
from django.http import JsonResponse
from django.utils import timezone
from django.db.models import Prefetch
from django.views.decorators.cache import never_cache

from apps.products.models import Product, Offer
from apps.shops.models import Shopkeeper
from apps.common.validators import parse_coord
from apps.accounts.models import CartItem, StockAlert
from ._shared import _get_session_customer, _cart_count, _best_offer_for_product

DEFAULT_RADIUS_KM = 5
def _haversine_km(lat1, lon1, lat2, lon2):
    """Great-circle distance between two lat/lng points, in km. None if any value is missing."""
    if lat1 is None or lon1 is None or lat2 is None or lon2 is None:
        return None
    lat1, lon1, lat2, lon2 = float(lat1), float(lon1), float(lat2), float(lon2)
    r = 6371  # Earth radius in km
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlambda = math.radians(lon2 - lon1)
    a = math.sin(dphi / 2) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(dlambda / 2) ** 2
    return r * 2 * math.asin(math.sqrt(a))


def _annotate_notify_subscriptions(customer, products):
    """Set `is_notify_subscribed` on each out-of-stock product depending
    on whether this customer already has a pending back-in-stock alert
    for it."""
    out_of_stock_ids = {p.pk for p in products if not p.in_stock}
    subscribed_ids = set(
        StockAlert.objects.filter(customer=customer, product_id__in=out_of_stock_ids)
        .values_list('product_id', flat=True)
    ) if out_of_stock_ids else set()
    for product in products:
        product.is_notify_subscribed = product.pk in subscribed_ids

@never_cache
def home_view(request):
    customer = _get_session_customer(request)
    if not customer:
        return redirect('login')

    available = Product.objects.filter(shopkeeper__is_approved=True, is_active=True).select_related('shopkeeper')

    # Only show products from shops within the customer's region -- same
    # default radius used on the nearby-shops page -- instead of every
    # approved shop regardless of distance.
    if customer.latitude is not None and customer.longitude is not None:
        in_range_ids = [
            product.pk for product in available
            if (d := _haversine_km(customer.latitude, customer.longitude,
                                    product.shopkeeper.latitude, product.shopkeeper.longitude)) is not None
            and d <= DEFAULT_RADIUS_KM
        ]
        available = available.filter(pk__in=in_range_ids)
    search_query = request.GET.get('q', '').strip()
    selected_category = request.GET.get('category', '')
    if selected_category not in dict(Product.CATEGORY_CHOICES):
        selected_category = ''

    # "Popular" means most bought by customers in this region: rank by total
    # quantity sold (across completed/in-progress orders, excluding
    # cancelled ones) for the products already scoped to the customer's
    # region above. Products with no sales yet still show up, ordered by
    # recency, so new listings aren't hidden behind best-sellers.
    products = available.select_related('shopkeeper').annotate(
        region_sales=models.Sum(
            'order_items__quantity',
            filter=~models.Q(order_items__order__status='cancelled'),
        )
    ).order_by(models.F('region_sales').desc(nulls_last=True), '-created_at')
    if selected_category:
        products = products.filter(category=selected_category)
    if search_query:
        products = products.filter(name__icontains=search_query)

    category_cards = [
        {
            'value': value,
            'label': label,
            'count': available.filter(category=value).count(),
            'active': value == selected_category,
        }
        for value, label in Product.CATEGORY_CHOICES
    ]

    selected_category_label = dict(Product.CATEGORY_CHOICES).get(selected_category, '')

    popular_products = list(products[:20])

    # Attach the best live offer (if any) to each product, same rule as the
    # product detail page: an offer targeted at this exact product wins over
    # a shop-wide offer, and among ties the higher discount wins.
    today = timezone.localdate()
    if popular_products:
        shopkeeper_ids = {p.shopkeeper_id for p in popular_products}
        product_ids = {p.pk for p in popular_products}

        live_offers = Offer.objects.filter(
            shopkeeper_id__in=shopkeeper_ids,
            is_active=True,
            start_date__lte=today,
            end_date__gte=today,
        ).filter(
            models.Q(product_id__in=product_ids) | models.Q(product__isnull=True)
        ).order_by('-discount_percent')

        offer_by_product = {}
        offer_by_shop = {}
        for offer in live_offers:
            if offer.product_id:
                offer_by_product.setdefault(offer.product_id, offer)
            else:
                offer_by_shop.setdefault(offer.shopkeeper_id, offer)

        for product in popular_products:
            best_offer = offer_by_product.get(product.pk) or offer_by_shop.get(product.shopkeeper_id)
            product.active_offer = best_offer
            product.discounted_price = (
                round(float(product.price) * (100 - best_offer.discount_percent) / 100, 2)
                if best_offer else None
            )

        _annotate_notify_subscriptions(customer, popular_products)

    context = {
        'customer': customer,
        'popular_products': popular_products,
        'category_cards': category_cards,
        'selected_category': selected_category,
        'selected_category_label': selected_category_label,
        'search_query': search_query,
        'cart_count': _cart_count(customer),
    }
    return render(request, 'accounts/home.html', context)
def product_search_suggestions_view(request):
    """Returns up to 8 matching product suggestions as JSON for the
    customer home page's live search dropdown. Scoped to products from
    approved, active shopkeepers."""
    if not request.session.get('customer_id'):
        return JsonResponse({'suggestions': []}, status=401)

    query = request.GET.get('q', '').strip()
    if not query or len(query) < 2:
        return JsonResponse({'suggestions': []})

    matches = Product.objects.filter(
        shopkeeper__is_approved=True,
        is_active=True,
    ).filter(
        models.Q(name__icontains=query) | models.Q(brand__icontains=query)
    ).select_related('shopkeeper').order_by('name')[:8]

    suggestions = []
    seen = set()
    for product in matches:
        label = f"{product.name} · {product.brand}" if product.brand else product.name
        if label in seen:
            continue
        seen.add(label)
        suggestions.append({
            'label': label,
            'value': product.name,
            'pk': product.pk,
            'photo': product.photo.url if product.photo else '',
        })

    return JsonResponse({'suggestions': suggestions})


@never_cache
def nearby_shops_view(request):
    """Renders the search + map page. Shop data itself is fetched by the
    page's JS from nearby_shops_api_view, once it has a lat/lng to search
    with (either fresh from the browser, or the customer's saved location)."""
    customer = _get_session_customer(request)
    if not customer:
        return redirect('login')

    search_query = request.GET.get('q', '').strip()
    selected_category = request.GET.get('category', '').strip()
    if selected_category not in dict(Product.CATEGORY_CHOICES):
        selected_category = ''

    context = {
        'customer': customer,
        'search_query': search_query,
        'selected_category': selected_category,
        'category_choices': Product.CATEGORY_CHOICES,
        'default_radius_km': DEFAULT_RADIUS_KM,
        'cart_count': _cart_count(customer),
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
    category = request.GET.get('category', '').strip()
    if category not in dict(Product.CATEGORY_CHOICES):
        category = ''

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

    matches = Product.objects.filter(
        shopkeeper__is_approved=True,
        is_active=True,
        stock__gt=0,
        shopkeeper__latitude__isnull=False,
        shopkeeper__longitude__isnull=False,
    ).select_related('shopkeeper').order_by('price')

    if query:
        matches = matches.filter(models.Q(name__icontains=query) | models.Q(brand__icontains=query))

    if category:
        matches = matches.filter(category=category)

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
    for product in matches:
        shop = product.shopkeeper
        distance_km = _haversine_km(lat, lng, shop.latitude, shop.longitude)
        if distance_km is None or distance_km > radius_km:
            continue

        entry = shops_by_id.get(shop.id)
        if entry is None:
            address_parts = [shop.street, shop.village, shop.mandal, shop.district]
            entry = {
                'shop_id': shop.id,
                'shop_name': shop.shop_name,
                'shop_photo': shop.shop_photo.url if shop.shop_photo else '',
                'latitude': float(shop.latitude),
                'longitude': float(shop.longitude),
                'address': ', '.join(part for part in address_parts if part),
                'distance_km': round(distance_km, 2),
                'delivery_available': shop.delivery_available,
                'pickup_available': shop.pickup_available,
                'shop_url': reverse('shop_products', args=[shop.id]),
                'products': [],
            }
            shops_by_id[shop.id] = entry

        category_counts_by_shop.setdefault(shop.id, Counter())[product.category] += 1

        localized_name = product.localized_name(lang)

        product_entry = {
            'id': product.pk,
            'name': localized_name,
            'category': product.category,
            'photo': product.photo.url if product.photo else '',
            'price': float(product.price),
            'stock': product.stock,
            'detail_url': reverse('product_detail', args=[product.pk]),
            # Shop context, so an offer row can be shown inside a grouped
            # product card without a further lookup.
            'shop_id': shop.id,
            'shop_name': shop.shop_name,
            'distance_km': round(distance_km, 2),
            'shop_url': reverse('shop_products', args=[shop.id]),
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
    customer = _get_session_customer(request)
    if not customer:
        return redirect('login')

    product = get_object_or_404(
        Product.objects.select_related('shopkeeper'),
        pk=pk,
        shopkeeper__is_approved=True,
        is_active=True,
    )

    today = timezone.localdate()
    offer = _best_offer_for_product(product, today)

    discounted_price = None
    if offer:
        discounted_price = round(float(product.price) * (100 - offer.discount_percent) / 100, 2)

    distance_km = _haversine_km(
        customer.latitude, customer.longitude,
        product.shopkeeper.latitude, product.shopkeeper.longitude,
    )

    # So the page can show "already in your cart: N" with a quantity
    # stepper instead of a plain "Add to Cart" button when this
    # product is already sitting in the customer's cart.
    cart_item = CartItem.objects.filter(customer=customer, product=product).first()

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
            and StockAlert.objects.filter(customer=customer, product=product).exists()
        ),

    }
    return render(request, 'accounts/product_detail.html', context)


@never_cache
def category_view(request, category):
    customer = _get_session_customer(request)
    if not customer:
        return redirect('login')

    category_label = dict(Product.CATEGORY_CHOICES).get(category)
    if not category_label:
        return redirect('home')

    products = Product.objects.filter(
        shopkeeper__is_approved=True, category=category, is_active=True
    ).select_related('shopkeeper').order_by('-created_at')

    search_query = request.GET.get('q', '').strip()
    if search_query:
        products = products.filter(name__icontains=search_query)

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
    customer = _get_session_customer(request)
    if not customer:
        return redirect('login')

    if category not in dict(Product.CATEGORY_CHOICES):
        return redirect('home')

    category_label = dict(Product.CATEGORY_CHOICES).get(category)

    shops = Shopkeeper.objects.filter(
        is_approved=True,
        products__category=category,
        products__is_active=True,
    ).distinct().prefetch_related(
        Prefetch(
            'products',
            queryset=Product.objects.filter(category=category, is_active=True).order_by('-created_at'),
            to_attr='category_products',
        )
    )

    shops = list(shops)
    for shop in shops:
        shop.distance_km = _haversine_km(customer.latitude, customer.longitude, shop.latitude, shop.longitude)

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
    customer = _get_session_customer(request)
    if not customer:
        return redirect('login')

    shop = get_object_or_404(Shopkeeper, pk=pk, is_approved=True)

    products = Product.objects.filter(
        shopkeeper=shop, is_active=True
    ).order_by('-created_at')

    _annotate_notify_subscriptions(customer, products)

    context = {
        'customer': customer,
        'shop': shop,
        'distance_km': _haversine_km(customer.latitude, customer.longitude, shop.latitude, shop.longitude),
        'products': products,
    }
    return render(request, 'accounts/shop_products.html', context)

def customer_offers_view(request):
    customer = _get_session_customer(request)
    if not customer:
        return redirect('login')

    today = timezone.localdate()
    offers = Offer.objects.filter(
        shopkeeper__is_approved=True,
        is_active=True,
        start_date__lte=today,
        end_date__gte=today,
    ).select_related('shopkeeper', 'product').order_by('-created_at')

    offers = list(offers)
    for offer in offers:
        if offer.product:
            offer.discounted_price = round(
                float(offer.product.price) * (100 - offer.discount_percent) / 100, 2
            )
        else:
            offer.discounted_price = None

    context = {
        'customer': customer,
        'offers': offers,
    }
    return render(request, 'accounts/offers.html', context)
