"""
Ultra-fast stock endpoints backed by the PostgreSQL SQL VIEW `product_stock_summary_view`
and Redis caching.

Designed for MCP / AI agents and high-speed stock lookups without touching any existing
website endpoints (`/products/`, `/stock/`, `/reports/stock-ordering/`).
"""
from __future__ import annotations

import logging
from typing import Any

from django.core.cache import cache
from django.db.models import Case, Count, IntegerField, Q, Sum, Value, When
from django.shortcuts import get_object_or_404
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from backend.catalog.models import Barcode, Product
from backend.catalog.product_name_relevance import order_product_ids_by_name_relevance
from backend.catalog.serializers import _get_supplier_breakdown_for_product
from backend.inventory.models import ProductStockSummary
from backend.pos.models import CartItem

logger = logging.getLogger(__name__)

FAST_STOCK_CACHE_TTL = 30  # seconds


def _parse_int(value: Any, default: int, minimum: int = 1, maximum: int = 100) -> int:
    try:
        parsed = int(value)
    except (TypeError, ValueError):
        return default
    return max(minimum, min(parsed, maximum))


def _active_cart_reserved_by_product(product_ids: list[int]) -> dict[int, int]:
    """Count active-cart scanned barcodes for only the given product IDs (1 tiny query)."""
    if not product_ids:
        return {}
    codes: set[str] = set()
    for scanned in (
        CartItem.objects.filter(cart__status='active', product_id__in=product_ids)
        .exclude(scanned_barcodes__isnull=True)
        .exclude(scanned_barcodes=[])
        .values_list('scanned_barcodes', flat=True)
    ):
        if scanned:
            codes.update(scanned)
    if not codes:
        return {}
    return {
        row['product_id']: int(row['c'])
        for row in Barcode.objects.filter(
            product_id__in=product_ids,
            tag__in=['new', 'returned'],
            barcode__in=codes,
        )
        .values('product_id')
        .annotate(c=Count('id'))
    }


def _serialize_row(
    row: ProductStockSummary,
    *,
    reserved: int = 0,
    supplier_breakdown: list[dict[str, Any]] | None = None,
    compact: bool = False,
) -> dict[str, Any]:
    total_stock = max(0, int(row.total_stock or 0) - reserved)
    wh_alloc = float(row.warehouse_allocated or 0)
    available_qty = max(0.0, float(total_stock) - wh_alloc)
    warehouse_qty = min(float(total_stock), wh_alloc)
    threshold = int(row.low_stock_threshold or 0)
    if total_stock == 0:
        status_val = 'out_of_stock'
    elif threshold > 0 and total_stock <= threshold:
        status_val = 'low_stock'
    else:
        status_val = 'in_stock'

    if compact:
        return {
            'id': row.product_id,
            'name': row.product_name,
            'sku': row.sku or '',
            'limit': threshold,
            'total': total_stock,
            'shop': available_qty,
            'wh': warehouse_qty,
            'status': status_val,
        }

    payload: dict[str, Any] = {
        'id': row.product_id,
        'product_id': row.product_id,
        'name': row.product_name,
        'sku': row.sku or '',
        'category_id': row.category_id,
        'category_name': row.category_name or None,
        'brand_id': row.brand_id,
        'brand_name': row.brand_name or None,
        'track_inventory': bool(row.track_inventory),
        'low_stock_threshold': threshold,
        'total_stock': total_stock,
        'available_quantity': available_qty,
        'shop_stock': available_qty,
        'shop_allocated': float(row.shop_allocated or 0),
        'warehouse_stock': warehouse_qty,
        'warehouse_allocated': wh_alloc,
        'reserved_quantity': reserved,
        'sold_count': int(row.sold_count or 0),
        'defective_count': int(row.defective_count or 0),
        'purchase_price': float(row.purchase_price or 0) or None,
        'selling_price': float(row.selling_price or 0) or None,
        'stock_status': status_val,
    }
    if supplier_breakdown is not None:
        payload['supplier_breakdown'] = supplier_breakdown
    return payload


@api_view(['GET'])
@permission_classes([IsAuthenticated])
def fast_stock_summary_list(request):
    """
    Ultra-fast stock lookup backed by SQL VIEW `product_stock_summary_view` + Redis cache.

    Query params:
    - search: multi-word search across product name & SKU (relevance-ranked)
    - product_id: filter to a single product ID
    - category / brand: filter by category_id / brand_id
    - status: 'in_stock' | 'low_stock' | 'out_of_stock'
    - in_stock / low_stock / out_of_stock: 'true' shortcuts for status
    - summary_only: 'true' returns only aggregate totals in 1 SQL query
    - include_breakdown: 'true' attaches per-supplier purchase batch breakdown
    - page: 1-indexed page (default 1)
    - limit / page_size: items per page (default 20, max 100)
    - refresh: '1'/'true' bypasses Redis cache
    """
    search = (request.query_params.get('search') or '').strip()
    product_id = request.query_params.get('product_id') or request.query_params.get('product')
    category_id = request.query_params.get('category')
    brand_id = request.query_params.get('brand')
    status_param = (request.query_params.get('status') or '').strip().lower()
    if not status_param:
        if str(request.query_params.get('in_stock', '')).lower() in ('true', '1', 'yes'):
            status_param = 'in_stock'
        elif str(request.query_params.get('low_stock', '')).lower() in ('true', '1', 'yes'):
            status_param = 'low_stock'
        elif str(request.query_params.get('out_of_stock', '')).lower() in ('true', '1', 'yes'):
            status_param = 'out_of_stock'

    summary_only = str(request.query_params.get('summary_only', '')).lower() in ('true', '1', 'yes')
    compact = str(request.query_params.get('compact', '')).lower() in ('true', '1', 'yes')
    include_breakdown = (
        not compact
        and str(request.query_params.get('include_breakdown', '')).lower() in ('true', '1', 'yes')
    )
    warehouse_qty_gt_zero = str(request.query_params.get('warehouse_qty_gt_zero', '')).lower() in ('true', '1', 'yes')
    bypass_cache = str(request.query_params.get('refresh', '')).lower() in ('true', '1', 'yes')
    page = _parse_int(request.query_params.get('page'), 1, minimum=1, maximum=10000)
    limit = _parse_int(
        request.query_params.get('limit') or request.query_params.get('page_size'),
        20,
        minimum=1,
        maximum=500 if compact else 100,
    )

    cache_key = (
        f"stock_fast:v2:{search}:{product_id}:{category_id}:{brand_id}:"
        f"{status_param}:{warehouse_qty_gt_zero}:{summary_only}:{compact}:{include_breakdown}:{page}:{limit}"
    )
    if not bypass_cache:
        try:
            cached = cache.get(cache_key)
            if cached is not None:
                resp = Response(cached)
                resp['X-Cache'] = 'HIT'
                resp['X-Stock-Source'] = 'sql_view'
                return resp
        except Exception as exc:
            logger.debug('fast stock cache get skipped: %s', exc)

    qs = ProductStockSummary.objects.all()
    if product_id:
        qs = qs.filter(product_id=product_id)
    if category_id:
        qs = qs.filter(category_id=category_id)
    if brand_id:
        qs = qs.filter(brand_id=brand_id)
    if status_param == 'in_stock':
        qs = qs.filter(total_stock__gt=0)
    elif status_param == 'low_stock':
        qs = qs.filter(stock_status='low_stock')
    elif status_param == 'out_of_stock':
        qs = qs.filter(total_stock=0)
    if warehouse_qty_gt_zero:
        qs = qs.filter(warehouse_allocated__gt=0)

    if search:
        tokens = [t for t in search.split() if t]
        for tok in tokens:
            qs = qs.filter(Q(product_name__icontains=tok) | Q(sku__icontains=tok))

    if summary_only:
        agg = qs.aggregate(
            total_products=Count('product_id'),
            in_stock_count=Count('product_id', filter=Q(total_stock__gt=0)),
            low_stock_count=Count('product_id', filter=Q(stock_status='low_stock')),
            out_of_stock_count=Count('product_id', filter=Q(total_stock=0)),
            total_units=Sum('total_stock'),
            total_available_quantity=Sum('available_quantity'),
            total_warehouse_stock=Sum('warehouse_stock'),
        )
        data = {
            'source': 'product_stock_summary_view',
            'summary': {
                'total_products': int(agg['total_products'] or 0),
                'in_stock_count': int(agg['in_stock_count'] or 0),
                'low_stock_count': int(agg['low_stock_count'] or 0),
                'out_of_stock_count': int(agg['out_of_stock_count'] or 0),
                'total_units': int(agg['total_units'] or 0),
                'total_available_quantity': float(agg['total_available_quantity'] or 0),
                'total_warehouse_stock': float(agg['total_warehouse_stock'] or 0),
            },
        }
        try:
            cache.set(cache_key, data, FAST_STOCK_CACHE_TTL)
        except Exception:
            pass
        resp = Response(data)
        resp['X-Cache'] = 'MISS'
        resp['X-Stock-Source'] = 'sql_view'
        return resp

    offset = (page - 1) * limit
    if search:
        pairs = [
            {'id': r['product_id'], 'name': r['product_name']}
            for r in qs.values('product_id', 'product_name')[:2000]
        ]
        ordered_ids = order_product_ids_by_name_relevance(pairs, search, len(pairs))
        total_count = len(ordered_ids)
        page_ids = ordered_ids[offset : offset + limit]
        if page_ids:
            order_case = Case(
                *[When(product_id=pid, then=Value(idx)) for idx, pid in enumerate(page_ids)],
                output_field=IntegerField(),
            )
            page_rows = list(qs.filter(product_id__in=page_ids).annotate(_rank=order_case).order_by('_rank'))
        else:
            page_rows = []
        has_next = offset + limit < total_count
    else:
        ordered_qs = qs.order_by('-total_stock', '-updated_at', 'product_id')
        total_count = ordered_qs.count()
        page_rows = list(ordered_qs[offset : offset + limit])
        has_next = offset + limit < total_count

    page_ids = [r.product_id for r in page_rows]
    reserved_map = _active_cart_reserved_by_product(page_ids)

    breakdowns_by_id: dict[int, list[dict[str, Any]]] = {}
    if include_breakdown and page_ids:
        from backend.catalog.serializers import prefetch_supplier_breakdowns_for_products

        breakdowns_by_id = prefetch_supplier_breakdowns_for_products(
            list(Product.objects.filter(id__in=page_ids))
        )

    results = [
        _serialize_row(
            row,
            reserved=reserved_map.get(row.product_id, 0),
            supplier_breakdown=breakdowns_by_id.get(row.product_id) if include_breakdown else None,
            compact=compact,
        )
        for row in page_rows
    ]

    data = {
        'source': 'product_stock_summary_view',
        'count': total_count,
        'page': page,
        'page_size': limit,
        'total_pages': max(1, (total_count + limit - 1) // limit),
        'next': page + 1 if has_next else None,
        'previous': page - 1 if page > 1 else None,
        'results': results,
    }
    try:
        cache.set(cache_key, data, FAST_STOCK_CACHE_TTL)
    except Exception:
        pass

    resp = Response(data)
    resp['X-Cache'] = 'MISS'
    resp['X-Stock-Source'] = 'sql_view'
    return resp


@api_view(['GET'])
@permission_classes([IsAuthenticated])
def fast_stock_summary_detail(request, product_id: int):
    """Single-product ultra-fast stock lookup from `product_stock_summary_view` + supplier breakdown."""
    row = get_object_or_404(ProductStockSummary, product_id=product_id)
    reserved_map = _active_cart_reserved_by_product([product_id])
    include_breakdown = str(request.query_params.get('include_breakdown', 'true')).lower() not in ('false', '0', 'no')
    breakdown = None
    if include_breakdown:
        prod = Product.objects.filter(id=product_id).first()
        if prod:
            breakdown = _get_supplier_breakdown_for_product(prod, exclude_fully_zero_rows=True)
    return Response(
        _serialize_row(
            row,
            reserved=reserved_map.get(product_id, 0),
            supplier_breakdown=breakdown,
        )
    )
