"""
Optimized product views with Redis caching and query optimization

Key optimizations:
1. Redis caching for expensive queries
2. Database query optimization (select_related, prefetch_related)
3. Reduced N+1 queries
4. Batch processing where possible
5. Early filtering to reduce dataset size
"""
from django.db.models import Q, Count, Sum, Prefetch, prefetch_related_objects
from django.core.cache import cache
from rest_framework import status
from rest_framework.decorators import api_view, permission_classes
from rest_framework.response import Response
from rest_framework.permissions import IsAuthenticated
from backend.core.cache_utils import (
    get_cached_products_list,
    cache_products_list,
    make_cache_key,
    PRODUCTS_LIST_CACHE_TTL,
)
from backend.catalog.models import Product, Barcode
from backend.catalog.serializers import ProductListSerializer
from backend.catalog.filters import ProductFilter
from backend.pos.models import CartItem, InvoiceItem
from backend.core.tenant_api import require_active_retailer, get_user_allowed_store_ids
import logging

logger = logging.getLogger(__name__)


# Public API with decorators for backwards compatibility
@api_view(['GET'])
@permission_classes([IsAuthenticated])
def optimized_product_list(request):
    """
    Public wrapper with decorators
    """
    return _optimized_product_list_internal(request)


def _optimized_product_list_internal(request):
    """
    INTERNAL: Optimized product list logic (no decorators)
    Use the wrapper in urls.py instead of calling this directly.
    
    Optimizations:
    1. Redis caching with 2-minute TTL
    2. Eager loading (select_related, prefetch_related)
    3. Batch queries for stock calculations
    4. Early filtering to reduce dataset
    """
    retailer, tenant_err = require_active_retailer(request)
    if tenant_err:
        return tenant_err

    allowed_store_ids = get_user_allowed_store_ids(request.user, retailer)
    should_scope_to_allowed = bool(
        request.user.assigned_stores.filter(retailer_id=retailer.id, is_active=True).exists()
        or getattr(request.user, 'default_store_id', None)
    )
    requested_store = request.query_params.get('store', '')
    effective_store_id = None
    if requested_store:
        try:
            effective_store_id = int(requested_store)
        except (TypeError, ValueError):
            return Response({'detail': 'Invalid store filter.'}, status=status.HTTP_400_BAD_REQUEST)
        if effective_store_id not in allowed_store_ids:
            return Response({'detail': 'Store access denied.'}, status=status.HTTP_403_FORBIDDEN)
    elif should_scope_to_allowed:
        if not allowed_store_ids:
            # No assigned/default shop: allow product catalog rows but return zero stock/barcode visibility.
            effective_store_id = -1
        else:
            effective_store_id = int(allowed_store_ids[0])

    # Build cache key from query parameters
    filters_dict = {
        'retailer_id': retailer.id,
        'search': request.query_params.get('search', ''),
        'search_mode': request.query_params.get('search_mode', ''),
        'category': request.query_params.get('category', ''),
        'brand': request.query_params.get('brand', ''),
        'supplier': request.query_params.get('supplier', ''),
        'stock_status': request.query_params.get('stock_status', ''),
        'tag': request.query_params.get('tag', 'new'),
        'in_stock': request.query_params.get('in_stock', ''),
        'low_stock': request.query_params.get('low_stock', ''),
        'out_of_stock': request.query_params.get('out_of_stock', ''),
        'exclude_other_custom': request.query_params.get('exclude_other_custom', ''),
        'warehouse_qty_gt_zero': request.query_params.get('warehouse_qty_gt_zero', ''),
        'store': effective_store_id or '',
        'page': request.query_params.get('page', 1),
        'limit': request.query_params.get('limit', 50),
    }
    
    # Try cache first (skip if Redis not available)
    try:
        cached_data, cache_key = get_cached_products_list(filters_dict)
        if cached_data:
            logger.info(f"Products list cache HIT (user: {request.user.username})")
            response = Response(cached_data)
            response['X-Cache'] = 'HIT'
            response['Cache-Control'] = 'private, max-age=0, must-revalidate'
            return response
        logger.info(f"Products list cache MISS (user: {request.user.username})")
    except Exception as e:
        logger.warning(f"Cache unavailable, proceeding without cache: {e}")
        cache_key = make_cache_key("products_list", **filters_dict)

    # OPTIMIZATION 1: Base queryset without barcodes (faster for simple lists)
    queryset = Product.objects.filter(retailer_id=retailer.id).select_related(
        'brand',
        'category',
        'tax_rate',
    )

    barcode_location_filter = Q()
    if effective_store_id is not None:
        barcode_location_filter = Q(barcodes__current_store_id=effective_store_id)
    
    # OPTIMIZATION 2: Only fetch barcodes when needed
    # Check if we need barcode data based on filters AND frontend request
    search = request.query_params.get('search', None)
    tag = request.query_params.get('tag', None)
    in_stock = request.query_params.get('in_stock', None)
    low_stock = request.query_params.get('low_stock', None)
    out_of_stock = request.query_params.get('out_of_stock', None)
    include_barcodes = request.query_params.get('include_barcodes', 'false')
    
    # Determine which barcode tags to count/fetch based on filter
    tag_to_barcode_tags = {
        'defective': ['defective'],
        'returned': ['returned'],
        'sold': ['sold'],
        'in-cart': ['in-cart'],
        'unknown': ['unknown'],
        'new': ['new', 'returned'],
    }
    barcode_tags = tag_to_barcode_tags.get(tag, ['new', 'returned'])

    # Tags that need individual barcode objects in the list response (or bifurcation when tag is None/'new')
    # 'sold' excluded: list only needs aggregate count; View SKU modal fetches details
    needs_barcode_prefetch = (
        tag in [None, 'new', 'defective', 'returned', 'in-cart', 'unknown'] or
        include_barcodes.lower() == 'true'
    )

    # NOTE: Do NOT annotate Count('barcodes', distinct=True) or prefetch barcodes before pagination.
    # Doing that on the full Product table forces Postgres to join/group every product before LIMIT.
    # Instead we paginate first, then bulk-load counts, barcodes, and supplier breakdown for the page_ids only.
    if needs_barcode_prefetch:
        logger.info(f"Will bulk-fetch barcodes with tags {barcode_tags} for current page only")
    else:
        logger.info(f"Using page-scoped bulk counts for tag '{tag}' (no full-table barcode prefetch)")
    
    # OPTIMIZATION 3: Apply filters using django-filter early to reduce dataset
    filterset = ProductFilter(request.query_params, queryset=queryset)
    queryset = filterset.qs
    
    # Exclude Other/Custom products (name starts with "Other -") when requested (e.g. Purchases, Products pages)
    if request.query_params.get('exclude_other_custom') in ('true', '1', 'yes'):
        queryset = queryset.exclude(name__startswith='Other -')
    
    # Filter: only products that have at least one PurchaseItem with warehouse_quantity > 0 (finalized purchases)
    if request.query_params.get('warehouse_qty_gt_zero') in ('true', '1', 'yes'):
        from backend.purchasing.models import PurchaseItem
        product_ids_with_wh = set(
            PurchaseItem.objects.filter(
                purchase__retailer_id=retailer.id,
                purchase__status='finalized',
                purchase__deleted_at__isnull=True,
                warehouse_quantity__gt=0
            ).values_list('product_id', flat=True).distinct()
        )
        queryset = queryset.filter(id__in=product_ids_with_wh)
    
    # OPTIMIZATION 4: Only do expensive stock filtering when explicitly requested
    # Skip stock calculations for search/tag filters that don't need them
    needs_stock_calculation = (in_stock == 'true' or low_stock == 'true' or out_of_stock == 'true')
    
    if needs_stock_calculation:
        # Get active cart barcodes ONCE
        active_cart_barcodes = set()
        cart_items = CartItem.objects.filter(
            cart__status='active',
            cart__retailer_id=retailer.id,
            **({'cart__store_id': effective_store_id} if effective_store_id is not None else {}),
        ).exclude(
            scanned_barcodes__isnull=True
        ).exclude(
            scanned_barcodes=[]
        ).only('scanned_barcodes')
        
        for cart_item in cart_items:
            if cart_item.scanned_barcodes:
                active_cart_barcodes.update(cart_item.scanned_barcodes)
        
        # Get all product IDs AFTER other filters are applied (smaller dataset)
        all_product_ids = list(queryset.values_list('id', flat=True))
        
        if not all_product_ids:
            queryset = queryset.none()
        else:
            # Get sold barcode IDs for these specific products
            all_barcode_ids = Barcode.objects.filter(
                product_id__in=all_product_ids,
                tag__in=['new', 'returned'],
                retailer_id=retailer.id,
                **({'current_store_id': effective_store_id} if effective_store_id is not None else {}),
            ).exclude(
                purchase__status='draft'
            ).filter(
                purchase__deleted_at__isnull=True
            ).values_list('id', flat=True)
            
            sold_barcode_ids = set(
                InvoiceItem.objects.filter(
                    barcode_id__in=all_barcode_ids,
                    invoice__retailer_id=retailer.id,
                ).exclude(
                    invoice__status='void'
                ).values_list('barcode_id', flat=True)
            )
            
            # BULK query: Get available barcode counts per product in ONE query
            available_barcodes = Barcode.objects.filter(
                product_id__in=all_product_ids,
                tag__in=['new', 'returned'],
                retailer_id=retailer.id,
                **({'current_store_id': effective_store_id} if effective_store_id is not None else {}),
            ).exclude(
                purchase__status='draft'
            ).filter(
                purchase__deleted_at__isnull=True
            ).exclude(
                id__in=sold_barcode_ids
            )
            
            if active_cart_barcodes:
                available_barcodes = available_barcodes.exclude(
                    barcode__in=active_cart_barcodes
                )
            
            # BULK aggregation: Count barcodes per product in ONE query
            product_barcode_counts = available_barcodes.values('product_id').annotate(
                count=Count('id')
            )
            
            # Create dict mapping product_id -> barcode count
            barcode_count_map = {item['product_id']: item['count'] for item in product_barcode_counts}
            
            # Get products with low_stock_threshold in bulk (ONE query)
            products = Product.objects.filter(
                id__in=all_product_ids, retailer_id=retailer.id
            ).only('id', 'low_stock_threshold')
            product_threshold_map = {p.id: (p.low_stock_threshold or 0) for p in products}
            
            # Filter products based on stock criteria (in memory, fast)
            product_ids_with_stock = []
            for product_id in all_product_ids:
                available_count = barcode_count_map.get(product_id, 0)
                low_stock_threshold = product_threshold_map.get(product_id, 0)
                
                if in_stock == 'true' and available_count > 0:
                    product_ids_with_stock.append(product_id)
                elif low_stock == 'true' and 0 < available_count <= low_stock_threshold:
                    product_ids_with_stock.append(product_id)
                elif out_of_stock == 'true' and available_count == 0:
                    product_ids_with_stock.append(product_id)
            
            queryset = queryset.filter(id__in=product_ids_with_stock)

    page = int(request.query_params.get('page', 1))
    limit = int(request.query_params.get('limit', 50))
    offset = (page - 1) * limit
    search_mode = (request.query_params.get('search_mode') or '').strip().lower()
    search_q = (search or '').strip() if search else ''
    use_name_relevance = bool(search_q and search_mode == 'name_only')

    # OPTIMIZATION 6: Only prepare cart context when barcodes were fetched
    if needs_barcode_prefetch:
        # Reuse active cart data if already calculated
        if 'active_cart_barcodes' not in locals():
            active_cart_barcodes = set()
            cart_items = CartItem.objects.filter(
                cart__status='active',
                cart__retailer_id=retailer.id,
                **({'cart__store_id': effective_store_id} if effective_store_id is not None else {}),
            ).exclude(
                scanned_barcodes__isnull=True
            ).exclude(
                scanned_barcodes=[]
            ).only('scanned_barcodes')
            
            for cart_item in cart_items:
                if cart_item.scanned_barcodes:
                    active_cart_barcodes.update(cart_item.scanned_barcodes)
        
        # Get product quantities in active carts (for non-tracked items)
        active_cart_product_quantities = {}
        for item in CartItem.objects.filter(
            cart__status='active', cart__retailer_id=retailer.id
        ).select_related('product'):
            if item.product_id:
                current_qty = active_cart_product_quantities.get(item.product_id, 0)
                try:
                    current_qty += float(item.quantity)
                except (ValueError, TypeError):
                    pass
                active_cart_product_quantities[item.product_id] = current_qty
    else:
        # No cart checks needed for simple product list
        active_cart_barcodes = set()
        active_cart_product_quantities = {}
    
    context = {
        'request': request,
        'selected_store_id': effective_store_id,
        'active_cart_barcodes': active_cart_barcodes,
        'active_cart_product_quantities': active_cart_product_quantities
    }

    # OPTIMIZATION 5: Order and paginate (name_only search shares global-search relevance ranking)
    if use_name_relevance:
        from django.db.models import Case, IntegerField, Value, When

        from backend.catalog.product_name_relevance import order_product_ids_by_name_relevance

        candidate_cap = min(2000, max(limit * 10, 200, offset + limit + 1))
        pairs = list(queryset.values('id', 'name')[:candidate_cap])
        ordered_ids = order_product_ids_by_name_relevance(pairs, search_q, len(pairs))
        page_slice = ordered_ids[offset : offset + limit + 1]
        has_next = len(page_slice) > limit
        if has_next:
            page_slice = page_slice[:limit]

        if page_slice:
            order_case = Case(
                *[When(pk=pid, then=Value(idx)) for idx, pid in enumerate(page_slice)],
                output_field=IntegerField(),
            )
            page_results = list(
                queryset.filter(pk__in=page_slice)
                .annotate(_name_relevance_rank=order_case)
                .order_by('_name_relevance_rank')
            )
        else:
            page_results = []

        has_previous = page > 1
        if len(pairs) < candidate_cap:
            estimated_count = len(ordered_ids)
        else:
            try:
                estimated_count = queryset.count()
            except Exception:
                estimated_count = offset + len(page_results) + (1 if has_next else 0)
    else:
        queryset = queryset.order_by('-updated_at', '-created_at')
        page_queryset = queryset[offset : offset + limit + 1]
        page_results = list(page_queryset)

        has_next = len(page_results) > limit
        if has_next:
            page_results = page_results[:limit]

        has_previous = page > 1
        if has_next:
            estimated_count = page * limit + 1
        else:
            estimated_count = offset + len(page_results)

    # Bulk-load counts, barcodes, and supplier breakdown ONLY for the current page (<=50 products)
    page_ids = [p.id for p in page_results]
    if page_ids:
        from collections import defaultdict
        from backend.purchasing.models import PurchaseItem

        store_bc_kw = {'current_store_id': effective_store_id} if effective_store_id is not None else {}

        # 1. Bulk annotated_barcode_count for the page
        page_counts = dict(
            Barcode.objects.filter(
                product_id__in=page_ids,
                retailer_id=retailer.id,
                tag__in=barcode_tags,
                purchase__deleted_at__isnull=True,
                **store_bc_kw,
            )
            .exclude(purchase__status='draft')
            .values('product_id')
            .annotate(c=Count('id'))
            .values_list('product_id', 'c')
        )
        for p in page_results:
            p.annotated_barcode_count = page_counts.get(p.id, 0)

        # 2. Prefetch barcodes for the page (needed for barcode list, price/gst, bifurcation)
        if needs_barcode_prefetch:
            prefetch_related_objects(
                page_results,
                Prefetch(
                    'barcodes',
                    queryset=Barcode.objects.filter(
                        tag__in=barcode_tags,
                        retailer_id=retailer.id,
                        purchase__deleted_at__isnull=True,
                        **store_bc_kw,
                    )
                    .exclude(purchase__status='draft')
                    .select_related('purchase', 'purchase__supplier', 'purchase_item'),
                ),
            )

        # 3. Bulk new/returned and sold barcode counts for the page
        tag_counts_rows = (
            Barcode.objects.filter(
                product_id__in=page_ids,
                retailer_id=retailer.id,
                tag__in=['new', 'returned', 'sold'],
                **store_bc_kw,
            )
            .values('product_id', 'tag')
            .annotate(c=Count('id'))
        )
        precomputed_nr_counts = defaultdict(int)
        precomputed_sold_counts = defaultdict(int)
        for row in tag_counts_rows:
            if row['tag'] in ('new', 'returned'):
                precomputed_nr_counts[row['product_id']] += row['c']
            elif row['tag'] == 'sold':
                precomputed_sold_counts[row['product_id']] += row['c']

        # 4. Bulk non-tracked sold quantities if any product on page has track_inventory=False
        nontracked_ids = [p.id for p in page_results if not p.track_inventory]
        precomputed_nontracked_sold = {}
        if nontracked_ids:
            precomputed_nontracked_sold = {
                row['product_id']: float(row['s'] or 0)
                for row in InvoiceItem.objects.filter(
                    product_id__in=nontracked_ids,
                    invoice__status__in=['paid', 'credit', 'partial'],
                    invoice__invoice_type__in=['sale', 'credit'],
                )
                .exclude(invoice__status='void')
                .values('product_id')
                .annotate(s=Sum('quantity'))
            }

        # 5. Bulk finalized PurchaseItems + used barcode counts for supplier breakdown & warehouse qty
        precomputed_purchase_items = defaultdict(list)
        precomputed_wh_totals = defaultdict(float)
        for item in (
            PurchaseItem.objects.filter(
                product_id__in=page_ids,
                purchase__status='finalized',
                purchase__deleted_at__isnull=True,
            )
            .select_related('purchase__supplier')
            .order_by('-purchase__purchase_date', 'purchase__supplier__name')
        ):
            precomputed_purchase_items[item.product_id].append(item)
            precomputed_wh_totals[item.product_id] += float(item.warehouse_quantity or 0)

        precomputed_used_per_item = defaultdict(dict)
        for row in (
            Barcode.objects.filter(
                product_id__in=page_ids,
                tag__in=['sold', 'defective', 'in-cart'],
                purchase_item_id__isnull=False,
            )
            .values('product_id', 'purchase_item_id')
            .annotate(c=Count('id'))
        ):
            precomputed_used_per_item[row['product_id']][row['purchase_item_id']] = row['c']

        # 6. Bulk primary barcode per product (for purchase_price, selling_price, gst_inclusive)
        precomputed_primary_barcodes = {}
        if tag != 'sold':
            for bc in (
                Barcode.objects.filter(product_id__in=page_ids, retailer_id=retailer.id)
                .select_related('purchase_item')
                .order_by('product_id', '-is_primary', 'id')
            ):
                if bc.product_id not in precomputed_primary_barcodes:
                    precomputed_primary_barcodes[bc.product_id] = bc

        context['precomputed_nr_counts'] = precomputed_nr_counts
        context['precomputed_sold_counts'] = precomputed_sold_counts
        context['precomputed_nontracked_sold'] = precomputed_nontracked_sold
        context['precomputed_purchase_items'] = precomputed_purchase_items
        context['precomputed_used_per_item'] = precomputed_used_per_item
        context['precomputed_wh_totals'] = precomputed_wh_totals
        context['precomputed_primary_barcodes'] = precomputed_primary_barcodes

    # Serialize only the current page
    serializer = ProductListSerializer(page_results, many=True, context=context)
    
    # Build response
    response_data = {
        'results': serializer.data,
        'count': estimated_count,  # Estimated (fast) instead of exact (slow)
        'next': page + 1 if has_next else None,
        'previous': page - 1 if has_previous else None,
        'page': page,
        'page_size': limit,
    }
    
    # Cache the response (skip if Redis not available)
    try:
        cache_products_list(cache_key, response_data, PRODUCTS_LIST_CACHE_TTL)
    except Exception as e:
        logger.warning(f"Unable to cache response: {e}")
    
    response = Response(response_data)
    response['X-Cache'] = 'MISS'
    response['Cache-Control'] = 'private, max-age=0, must-revalidate'  # No browser cache, only server cache
    
    # Add timestamp for cache busting
    from django.utils import timezone
    response['X-Data-Version'] = timezone.now().isoformat()
    
    logger.info(f"Products list query completed")
    
    return response
