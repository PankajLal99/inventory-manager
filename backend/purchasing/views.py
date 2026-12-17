from rest_framework import status
from rest_framework.decorators import api_view, permission_classes
from rest_framework.response import Response
from rest_framework.permissions import IsAuthenticated, AllowAny
from django.shortcuts import get_object_or_404
from .models import Purchase, PurchaseItem, PurchaseStockMovement
from .serializers import PurchaseSerializer, PurchaseItemSerializer
from backend.core.utils import create_audit_log
from backend.core.tenant_api import require_active_retailer, get_user_allowed_store_ids
from backend.inventory.models import Stock
from decimal import Decimal


def _resolve_retailer_or_legacy(request):
    """Return active retailer or explicit selection/create error."""
    retailer, tenant_err = require_active_retailer(request)
    return retailer, tenant_err


def _resolve_default_purchase_location(request, retailer):
    user = request.user
    assigned_ids = list(
        user.assigned_stores.filter(retailer_id=retailer.id, is_active=True).values_list('id', flat=True)
    )
    if len(assigned_ids) == 1:
        return {'store': assigned_ids[0]}
    if not assigned_ids and getattr(user, 'default_store_id', None):
        return {'store': user.default_store_id}
    if not assigned_ids and getattr(retailer, 'primary_store_id', None):
        return {'store': retailer.primary_store_id}
    return {}


@api_view(['GET', 'POST'])
@permission_classes([IsAuthenticated])
def purchase_list_create(request):
    """List all purchases or create a new purchase"""
    retailer, tenant_err = _resolve_retailer_or_legacy(request)
    if tenant_err:
        return tenant_err
    if request.method == 'GET':
        queryset = Purchase.objects.select_related('supplier', 'store', 'created_by').all()
        if retailer:
            queryset = queryset.filter(retailer_id=retailer.id)
        allowed_store_ids = get_user_allowed_store_ids(request.user, retailer)
        should_scope_to_allowed = bool(
            request.user.assigned_stores.filter(retailer_id=retailer.id, is_active=True).exists()
            or getattr(request.user, 'default_store_id', None)
        )
        
        # Filters
        supplier = request.query_params.get('supplier', None)
        product = request.query_params.get('product', None)
        date_from = request.query_params.get('date_from', None)
        date_to = request.query_params.get('date_to', None)
        status_filter = request.query_params.get('status', None)
        store_id = request.query_params.get('store', None)

        if supplier:
            queryset = queryset.filter(supplier_id=supplier)
        if product:
            queryset = queryset.filter(items__product_id=product).distinct()
        if date_from:
            queryset = queryset.filter(purchase_date__gte=date_from)
        if date_to:
            queryset = queryset.filter(purchase_date__lte=date_to)
        if status_filter:
            queryset = queryset.filter(status=status_filter)
        if store_id:
            try:
                sid = int(store_id)
            except (TypeError, ValueError):
                return Response({'detail': 'Invalid store filter.'}, status=status.HTTP_400_BAD_REQUEST)
            if sid not in allowed_store_ids:
                return Response({'detail': 'Store access denied.'}, status=status.HTTP_403_FORBIDDEN)
            queryset = queryset.filter(store_id=sid)
        elif should_scope_to_allowed:
            if not allowed_store_ids:
                queryset = queryset.none()
            else:
                queryset = queryset.filter(store_id__in=allowed_store_ids)

        # Order by latest purchase creation (most recently created first)
        queryset = queryset.order_by('-id', '-created_at')
        
        # Pagination
        from django.core.paginator import Paginator
        page = int(request.query_params.get('page', 1))
        limit = int(request.query_params.get('limit', 15))
        
        paginator = Paginator(queryset, limit)
        page_obj = paginator.get_page(page)
        page_purchases = list(page_obj.object_list)

        from django.db.models import Count, prefetch_related_objects
        from backend.catalog.models import Barcode
        prefetch_related_objects(
            page_purchases,
            'items',
            'items__product',
            'items__variant',
            'items__tax_rate',
        )
        item_ids = [item.id for p in page_purchases for item in p.items.all()]
        sold_counts_by_item = {}
        if item_ids:
            sold_counts_by_item = dict(
                Barcode.objects.filter(purchase_item_id__in=item_ids, tag='sold')
                .values('purchase_item_id')
                .annotate(c=Count('id'))
                .values_list('purchase_item_id', 'c')
            )

        serializer = PurchaseSerializer(
            page_purchases,
            many=True,
            context={'sold_counts_by_item': sold_counts_by_item},
        )
        response = Response({
            'results': serializer.data,
            'count': paginator.count,
            'next': page_obj.next_page_number() if page_obj.has_next() else None,
            'previous': page_obj.previous_page_number() if page_obj.has_previous() else None,
            'page': page,
            'page_size': limit,
            'total_pages': paginator.num_pages,
        })
        # Reduced cache time + must-revalidate for fresh data
        # Frontend React Query will handle caching better
        response['Cache-Control'] = 'private, max-age=10, must-revalidate'
        
        # Add timestamp to help with cache busting
        from django.utils import timezone
        response['X-Data-Version'] = timezone.now().isoformat()
        
        return response
    else:  # POST
        data = request.data.copy()
        items_data = data.pop('items', [])
        allowed_store_ids = get_user_allowed_store_ids(request.user, retailer)
        if retailer and not data.get('store') and not data.get('warehouse'):
            location_defaults = _resolve_default_purchase_location(request, retailer)
            for key, value in location_defaults.items():
                data[key] = value
        if data.get('store'):
            try:
                sid = int(data.get('store'))
            except (TypeError, ValueError):
                return Response({'detail': 'Invalid store.'}, status=status.HTTP_400_BAD_REQUEST)
            if sid not in allowed_store_ids:
                return Response({'detail': 'Store access denied.'}, status=status.HTTP_403_FORBIDDEN)
        
        serializer = PurchaseSerializer(
            data=data,
            context={'items_data': items_data, 'request': request, 'is_vendor_purchase': False}
        )
        if serializer.is_valid():
            save_kwargs = {'created_by': request.user}
            if retailer:
                save_kwargs['retailer_id'] = retailer.id
            purchase = serializer.save(**save_kwargs)
            return Response(PurchaseSerializer(purchase).data, status=status.HTTP_201_CREATED)
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)


@api_view(['GET', 'PUT', 'PATCH', 'DELETE'])
@permission_classes([IsAuthenticated])
def purchase_detail(request, pk):
    """Retrieve, update or delete a purchase"""
    retailer, tenant_err = _resolve_retailer_or_legacy(request)
    if tenant_err:
        return tenant_err
    purchase_qs = Purchase.objects.prefetch_related('items', 'items__product').all()
    if retailer:
        purchase_qs = purchase_qs.filter(retailer_id=retailer.id)
        allowed_store_ids = get_user_allowed_store_ids(request.user, retailer)
        should_scope_to_allowed = bool(
            request.user.assigned_stores.filter(retailer_id=retailer.id, is_active=True).exists()
            or getattr(request.user, 'default_store_id', None)
        )
        if should_scope_to_allowed:
            purchase_qs = purchase_qs.filter(store_id__in=allowed_store_ids)
    purchase = get_object_or_404(purchase_qs, pk=pk)
    
    if request.method == 'GET':
        serializer = PurchaseSerializer(purchase)
        return Response(serializer.data)
    elif request.method == 'PUT':
        data = request.data.copy()
        items_data = data.pop('items', None)
        if retailer and data.get('store'):
            allowed_store_ids = get_user_allowed_store_ids(request.user, retailer)
            try:
                sid = int(data.get('store'))
            except (TypeError, ValueError):
                return Response({'detail': 'Invalid store.'}, status=status.HTTP_400_BAD_REQUEST)
            if sid not in allowed_store_ids:
                return Response({'detail': 'Store access denied.'}, status=status.HTTP_403_FORBIDDEN)
        
        serializer = PurchaseSerializer(
            purchase, 
            data=data,
            context={'items_data': items_data, 'request': request, 'is_vendor_purchase': False}
        )
        if serializer.is_valid():
            serializer.save()
            # Refresh so reverse relation (items) is correct after deletes
            serializer.instance.refresh_from_db()
            return Response(PurchaseSerializer(serializer.instance, context=serializer.context).data)
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)
    elif request.method == 'PATCH':
        data = request.data.copy()
        items_data = data.pop('items', None)
        if retailer and data.get('store'):
            allowed_store_ids = get_user_allowed_store_ids(request.user, retailer)
            try:
                sid = int(data.get('store'))
            except (TypeError, ValueError):
                return Response({'detail': 'Invalid store.'}, status=status.HTTP_400_BAD_REQUEST)
            if sid not in allowed_store_ids:
                return Response({'detail': 'Store access denied.'}, status=status.HTTP_403_FORBIDDEN)
        
        serializer = PurchaseSerializer(
            purchase, 
            data=data, 
            partial=True,
            context={'items_data': items_data, 'request': request, 'is_vendor_purchase': False}
        )
        if serializer.is_valid():
            serializer.save()
            serializer.instance.refresh_from_db()
            return Response(PurchaseSerializer(serializer.instance, context=serializer.context).data)
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)
    else:  # DELETE
        from backend.catalog.models import Barcode
        from django.db import transaction
        
        purchase_number = purchase.purchase_number
        purchase_id = str(purchase.id)
        
        with transaction.atomic():
            # Soft-delete barcodes for this purchase (except sold — those stay visible for invoices)
            barcodes_to_delete = Barcode.objects.filter(
                purchase=purchase
            ).exclude(tag='sold').select_related('product', 'variant')
            
            for bc in barcodes_to_delete.select_related('product', 'variant'):
                label = bc.audit_display_label()
                create_audit_log(
                    request=request,
                    action='delete',
                    model_name='Barcode',
                    object_id=str(bc.id),
                    object_name=bc.product.name if bc.product else 'Unknown Product',
                    object_reference=bc.product.sku if bc.product else None,
                    barcode=label,
                    changes={
                        'barcode': label,
                        'product_id': bc.product_id,
                        'product_name': bc.product.name if bc.product else None,
                        'product_sku': bc.product.sku if bc.product else None,
                        'variant_id': bc.variant_id,
                        'purchase_id': purchase_id,
                        'purchase_number': purchase_number,
                        'reason': 'Purchase deleted - non-sold barcodes soft-deleted (rows retained)',
                    }
                )
            
            deleted_barcode_count = barcodes_to_delete.delete()[0]
            
            purchase_items = list(purchase.items.select_related('product', 'variant').all())
            purchase_items_count = len(purchase_items)
            
            # Update Stock model ONLY if purchase was finalized (stock was actually added)
            # Draft purchases never added stock, so no need to reverse
            from backend.inventory.models import Stock
            from decimal import Decimal
            
            # Only reverse stock if purchase was finalized and has a location (store/warehouse)
            if purchase.status == 'finalized' and (purchase.store or purchase.warehouse):
                # Process all purchase items to reverse stock
                for item in purchase_items:
                    # Try to get existing stock entry (don't create if it doesn't exist)
                    # If stock doesn't exist, it means stock was never added or already removed
                    try:
                        stock = Stock.objects.get(
                            product=item.product,
                            variant=item.variant,
                            store=purchase.store,
                            warehouse=purchase.warehouse
                        )
                        
                        # Reverse the stock addition (subtract quantity)
                        quantity_to_remove = Decimal(str(item.quantity))
                        old_stock_quantity = stock.quantity
                        
                        if stock.quantity >= quantity_to_remove:
                            stock.quantity -= quantity_to_remove
                        else:
                            # If stock is less than quantity, set to 0 (shouldn't happen, but safety check)
                            stock.quantity = Decimal('0')
                        stock.save()
                        
                        # Create audit log for stock adjustment
                        create_audit_log(
                            request=request,
                            action='stock_adjust',
                            model_name='Stock',
                            object_id=str(stock.id),
                            object_name=item.product.name if item.product else 'Unknown Product',
                            object_reference=item.product.sku if item.product else None,
                            barcode=None,
                            changes={
                                'product_id': item.product.id if item.product else None,
                                'product_name': item.product.name if item.product else None,
                                'product_sku': item.product.sku if item.product else None,
                                'variant_id': item.variant.id if item.variant else None,
                                'adjustment_type': 'out',
                                'quantity': str(quantity_to_remove),
                                'reason': 'Purchase deleted - stock reversed',
                                'purchase_id': purchase_id,
                                'purchase_number': purchase_number,
                                'old_stock_quantity': str(old_stock_quantity),
                                'new_stock_quantity': str(stock.quantity),
                            }
                        )
                    except Stock.DoesNotExist:
                        # Stock entry doesn't exist - this means stock was never added or already removed
                        # This can happen if:
                        # 1. Purchase was finalized but stock update failed
                        # 2. Stock was already manually adjusted/removed
                        # 3. Purchase items were modified after finalization
                        # Just log it but don't fail
                        import logging
                        logger = logging.getLogger(__name__)
                        logger.warning(
                            f"Stock entry not found when deleting purchase {purchase_number} "
                            f"for product {item.product.name if item.product else 'Unknown'} "
                            f"(ID: {item.product.id if item.product else None}). "
                            f"Stock may have never been added or already removed."
                        )
                        # Still create an audit log to track this
                        create_audit_log(
                            request=request,
                            action='stock_adjust',
                            model_name='Stock',
                            object_id=f'purchase_{purchase_id}_item_{item.id}',
                            object_name=item.product.name if item.product else 'Unknown Product',
                            object_reference=item.product.sku if item.product else None,
                            barcode=None,
                            changes={
                                'product_id': item.product.id if item.product else None,
                                'product_name': item.product.name if item.product else None,
                                'product_sku': item.product.sku if item.product else None,
                                'variant_id': item.variant.id if item.variant else None,
                                'adjustment_type': 'out',
                                'quantity': str(item.quantity),
                                'reason': 'Purchase deleted - stock reversal attempted but stock entry not found',
                                'purchase_id': purchase_id,
                                'purchase_number': purchase_number,
                                'note': 'Stock entry did not exist - may have never been added or already removed',
                            }
                        )
            
            # Soft-delete purchase (line items and sold barcodes remain in DB)
            purchase.delete()
            
            create_audit_log(
                request=request,
                action='delete',
                model_name='Purchase',
                object_id=purchase_id,
                object_name=f"Purchase {purchase_number}",
                object_reference=purchase_number,
                barcode=None,
                changes={
                    'purchase_number': purchase_number,
                    'barcodes_soft_deleted': deleted_barcode_count,
                    'purchase_items_count': purchase_items_count,
                    'purchase_status': purchase.status,
                    'note': 'Purchase soft-deleted; purchase rows, items, and sold barcodes kept in DB. Non-sold barcodes soft-deleted.'
                    + (', stock reversed' if purchase.status == 'finalized' and (purchase.store or purchase.warehouse) else '')
                    + '. Products were not deleted.',
                }
            )
        
        return Response(status=status.HTTP_204_NO_CONTENT)


@api_view(['GET', 'POST', 'PUT', 'PATCH', 'DELETE'])
@permission_classes([IsAuthenticated])
def purchase_items(request, pk):
    """Get, create, update or delete items for a purchase"""
    retailer, tenant_err = _resolve_retailer_or_legacy(request)
    if tenant_err:
        return tenant_err
    purchase_qs = Purchase.objects.all()
    if retailer:
        purchase_qs = purchase_qs.filter(retailer_id=retailer.id)
    purchase = get_object_or_404(purchase_qs, pk=pk)
    
    if request.method == 'GET':
        items = purchase.items.all().select_related('product')
        serializer = PurchaseItemSerializer(items, many=True)
        return Response(serializer.data)
    elif request.method == 'POST':
        # Create new item
        serializer = PurchaseItemSerializer(data=request.data)
        if serializer.is_valid():
            serializer.save(purchase=purchase)
            return Response(serializer.data, status=status.HTTP_201_CREATED)
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)
    elif request.method == 'PUT':
        # Replace all items
        items_data = request.data if isinstance(request.data, list) else [request.data]
        purchase.items.all().delete()
        created_items = []
        for item_data in items_data:
            serializer = PurchaseItemSerializer(data=item_data)
            if serializer.is_valid():
                item = serializer.save(purchase=purchase)
                created_items.append(item)
            else:
                return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)
        return Response(PurchaseItemSerializer(created_items, many=True).data)
    elif request.method == 'PATCH':
        # Update existing items
        items_data = request.data if isinstance(request.data, list) else [request.data]
        for item_data in items_data:
            item_id = item_data.get('id')
            if item_id:
                item = get_object_or_404(PurchaseItem, id=item_id, purchase=purchase)
                serializer = PurchaseItemSerializer(item, data=item_data, partial=True)
                if serializer.is_valid():
                    serializer.save()
                else:
                    return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)
        return Response({'status': 'updated'})
    else:  # DELETE
        item_id = request.query_params.get('item_id')
        if item_id:
            item = get_object_or_404(PurchaseItem, id=item_id, purchase=purchase)
            item.delete()
            return Response(status=status.HTTP_204_NO_CONTENT)
        return Response({'error': 'item_id required'}, status=status.HTTP_400_BAD_REQUEST)


@api_view(['PATCH'])
@permission_classes([IsAuthenticated])
def purchase_item_update_printed(request, item_id):
    """Update the printed status of a purchase item"""
    from django.utils import timezone
    retailer, tenant_err = _resolve_retailer_or_legacy(request)
    if tenant_err:
        return tenant_err
    item_qs = PurchaseItem.objects.all()
    if retailer:
        item_qs = item_qs.filter(purchase__retailer_id=retailer.id)
    item = get_object_or_404(item_qs, pk=item_id)
    
    printed = request.data.get('printed', None)
    
    if printed is None:
        return Response({'error': 'printed field is required'}, status=status.HTTP_400_BAD_REQUEST)
    
    # Update printed status (using is_printed field name)
    item.is_printed = printed
    
    # Update printed_at timestamp
    if printed:
        item.printed_at = timezone.now()
    else:
        item.printed_at = None
    
    item.save()
    
    # Return updated item
    serializer = PurchaseItemSerializer(item)
    return Response(serializer.data)


@api_view(['GET', 'POST'])
@permission_classes([IsAuthenticated])
def vendor_purchases(request):
    """Public endpoint for vendors to view and create their purchases"""
    from backend.core.utils import create_audit_log
    retailer, tenant_err = _resolve_retailer_or_legacy(request)
    if tenant_err:
        return tenant_err
    
    supplier_id = request.query_params.get('supplier', None)
    
    if not supplier_id:
        return Response({'error': 'supplier parameter is required'}, status=status.HTTP_400_BAD_REQUEST)
    
    if request.method == 'GET':
        queryset = Purchase.objects.filter(supplier_id=supplier_id).prefetch_related('items', 'items__product')
        if retailer:
            queryset = queryset.filter(retailer_id=retailer.id)
        
        # Optional filters
        date_from = request.query_params.get('date_from', None)
        date_to = request.query_params.get('date_to', None)
        status_filter = request.query_params.get('status', None)
        
        if date_from:
            queryset = queryset.filter(purchase_date__gte=date_from)
        if date_to:
            queryset = queryset.filter(purchase_date__lte=date_to)
        if status_filter:
            queryset = queryset.filter(status=status_filter)
        
        serializer = PurchaseSerializer(queryset, many=True)
        
        # Audit log for vendor viewing purchases
        try:
            from backend.parties.models import Supplier
            supplier = Supplier.objects.get(id=supplier_id)
            create_audit_log(
                request=request,
                action='vendor_view_purchases',
                model_name='Purchase',
                object_id=None,
                object_name=f"Vendor purchases list - {supplier.name}",
                object_reference=f"supplier_{supplier_id}",
                barcode=None,
                changes={
                    'supplier_id': supplier_id,
                    'supplier_name': supplier.name,
                    'action': 'view_purchases_list',
                    'filters': {
                        'date_from': date_from,
                        'date_to': date_to,
                        'status': status_filter
                    }
                }
            )
        except Exception:
            pass  # Don't fail if audit log fails
        
        return Response(serializer.data)
    else:  # POST
        data = request.data.copy()
        items_data = data.pop('items', [])
        
        # Ensure supplier matches URL parameter
        data['supplier'] = supplier_id
        # Always create as draft
        data['status'] = 'draft'
        
        serializer = PurchaseSerializer(
            data=data,
            context={'items_data': items_data, 'request': request, 'is_vendor_purchase': True}
        )
        if serializer.is_valid():
            if retailer:
                purchase = serializer.save(retailer_id=retailer.id)  # No created_by for vendor purchases
            else:
                purchase = serializer.save()
            
            # Audit log for vendor purchase creation
            try:
                from backend.parties.models import Supplier
                supplier = Supplier.objects.get(id=supplier_id)
                items_summary = [f"{item.product.name if item.product else 'Unknown'} x{item.quantity}" for item in purchase.items.all()]
                create_audit_log(
                    request=request,
                    action='vendor_create_purchase',
                    model_name='Purchase',
                    object_id=str(purchase.id),
                    object_name=f"Purchase {purchase.purchase_number}",
                    object_reference=purchase.purchase_number,
                    barcode=None,
                    changes={
                        'supplier_id': supplier_id,
                        'supplier_name': supplier.name,
                        'purchase_number': purchase.purchase_number,
                        'purchase_date': str(purchase.purchase_date),
                        'items_count': purchase.items.count(),
                        'items': items_summary,
                        'total': str(purchase.get_total()),
                        'created_by': 'vendor',
                        'ip_address': request.META.get('REMOTE_ADDR', 'unknown')
                    }
                )
            except Exception:
                pass  # Don't fail if audit log fails
            
            return Response(PurchaseSerializer(purchase).data, status=status.HTTP_201_CREATED)
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)


@api_view(['GET', 'PATCH'])
@permission_classes([IsAuthenticated])
def vendor_purchase_detail(request, pk):
    """Public endpoint for vendors to view and update their purchases"""
    retailer, tenant_err = _resolve_retailer_or_legacy(request)
    if tenant_err:
        return tenant_err
    supplier_id = request.query_params.get('supplier', None)
    
    if not supplier_id:
        return Response({'error': 'supplier parameter is required'}, status=status.HTTP_400_BAD_REQUEST)
    
    purchase_qs = Purchase.objects.prefetch_related('items', 'items__product').filter(supplier_id=supplier_id)
    if retailer:
        purchase_qs = purchase_qs.filter(retailer_id=retailer.id)
    purchase = get_object_or_404(purchase_qs, pk=pk)
    
    # Vendors can only edit draft purchases
    if request.method == 'PATCH' and purchase.status != 'draft':
        return Response(
            {'error': 'Cannot edit purchase that is not in draft status'},
            status=status.HTTP_400_BAD_REQUEST
        )
    
    if request.method == 'GET':
        serializer = PurchaseSerializer(purchase)
        return Response(serializer.data)
    else:  # PATCH
        data = request.data.copy()
        items_data = data.pop('items', None)
        
        # Prevent status change from vendor endpoint
        if 'status' in data:
            data.pop('status')
        
        serializer = PurchaseSerializer(
            purchase,
            data=data,
            partial=True,
            context={'items_data': items_data, 'request': request, 'is_vendor_purchase': True}
        )
        if serializer.is_valid():
            serializer.save()
            return Response(serializer.data)
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)


@api_view(['POST'])
@permission_classes([IsAuthenticated])  # Only authenticated admins can finalize
def purchase_finalize(request, pk):
    """Finalize a purchase - updates inventory and changes status to finalized"""
    retailer, tenant_err = _resolve_retailer_or_legacy(request)
    if tenant_err:
        return tenant_err
    purchase_qs = Purchase.objects.prefetch_related('items', 'items__product').all()
    if retailer:
        purchase_qs = purchase_qs.filter(retailer_id=retailer.id)
    purchase = get_object_or_404(purchase_qs, pk=pk)
    
    if purchase.status != 'draft':
        return Response(
            {'error': f'Cannot finalize purchase with status {purchase.status}. Only draft purchases can be finalized.'},
            status=status.HTTP_400_BAD_REQUEST
        )
    
    # Get adjusted items from request (admin can adjust quantities/prices)
    items_data = request.data.get('items', None)
    
    # Prepare update data
    update_data = {'status': 'finalized'}
    
    # If items are provided, validate and include them
    if items_data:
        # Validate quantities are positive
        for item_data in items_data:
            quantity = Decimal(str(item_data.get('quantity', 0)))
            if quantity <= 0:
                return Response(
                    {'error': f'Quantity must be greater than 0 for all items'},
                    status=status.HTTP_400_BAD_REQUEST
                )
    
    # Update purchase through serializer (will handle stock updates when status changes to finalized)
    serializer = PurchaseSerializer(
        purchase,
        data=update_data,
        partial=True,
        context={'items_data': items_data, 'request': request, 'is_vendor_purchase': False}
    )
    if serializer.is_valid():
        purchase = serializer.save()
    else:
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)
    
    # Create audit log for finalization
    create_audit_log(
        request=request,
        action='finalize',
        model_name='Purchase',
        object_id=str(purchase.id),
        object_name=f"Purchase {purchase.purchase_number}",
        object_reference=purchase.purchase_number,
        barcode=None,
        changes={
            'purchase_number': purchase.purchase_number,
            'status': 'finalized',
            'finalized_by': request.user.username if request.user else None,
            }
        )
    
    return Response(PurchaseSerializer(purchase).data, status=status.HTTP_200_OK)


@api_view(['POST'])
@permission_classes([IsAuthenticated])
def vendor_purchase_cancel(request, pk):
    """Cancel a draft purchase (vendor endpoint) - deletes non-sold barcodes, keeps product"""
    from backend.catalog.models import Barcode
    from django.db import transaction
    retailer, tenant_err = _resolve_retailer_or_legacy(request)
    if tenant_err:
        return tenant_err
    
    supplier_id = request.query_params.get('supplier', None)
    
    if not supplier_id:
        return Response({'error': 'supplier parameter is required'}, status=status.HTTP_400_BAD_REQUEST)
    
    purchase_qs = Purchase.objects.prefetch_related('items', 'items__product').filter(supplier_id=supplier_id)
    if retailer:
        purchase_qs = purchase_qs.filter(retailer_id=retailer.id)
    purchase = get_object_or_404(purchase_qs, pk=pk)
    
    if purchase.status != 'draft':
        return Response(
            {'error': 'Can only cancel draft purchases'},
            status=status.HTTP_400_BAD_REQUEST
        )
    
    barcodes_to_delete = Barcode.objects.filter(
        purchase=purchase
    ).exclude(
        tag='sold'  # Exclude sold barcodes - they should be kept
    )
    
    with transaction.atomic():
        deleted_count = barcodes_to_delete.delete()[0]
        
        # Update purchase status to cancelled
        purchase.status = 'cancelled'
        purchase.save()
        
        # Create audit log
        create_audit_log(
            request=request,
            action='cancel',
            model_name='Purchase',
            object_id=str(purchase.id),
            object_name=f"Purchase {purchase.purchase_number}",
            object_reference=purchase.purchase_number,
            barcode=None,
            changes={
                'purchase_number': purchase.purchase_number,
                'status': 'cancelled',
                'barcodes_soft_deleted': deleted_count,
                'note': 'Non-sold barcodes soft-deleted, product kept'
            }
        )
    
    return Response(PurchaseSerializer(purchase).data, status=status.HTTP_200_OK)
@api_view(['POST'])
@permission_classes([IsAuthenticated])
def purchase_redistribute_stock(request, pk):
    """Redistribute stock for a finalized purchase between explicit locations."""
    from django.db import transaction
    from backend.inventory.models import Stock
    from backend.catalog.models import Barcode
    from backend.locations.models import Store, Warehouse
    from decimal import Decimal
    retailer, tenant_err = _resolve_retailer_or_legacy(request)
    if tenant_err:
        return tenant_err
    purchase_qs = Purchase.objects.select_related('store', 'warehouse').prefetch_related('items', 'items__product').all()
    if retailer:
        purchase_qs = purchase_qs.filter(retailer_id=retailer.id)
    purchase = get_object_or_404(purchase_qs, pk=pk)
    
    if purchase.status != 'finalized':
        return Response(
            {'error': 'Can only redistribute stock for finalized purchases.'},
            status=status.HTTP_400_BAD_REQUEST
        )
    
    # Expecting items distribution data
    # format: [{"item_id": 1, "shop_quantity": 20, "warehouse_quantity": 10}, ...]
    items_distribution = request.data.get('items', [])
    
    if not items_distribution:
        return Response({'error': 'Distribution data is required.'}, status=status.HTTP_400_BAD_REQUEST)
    
    # Use purchase's explicit store/warehouse only.
    shop_store = purchase.store

    warehouse_obj = purchase.warehouse
    warehouse_store = None  # Store with shop_type='warehouse' as alternative
    if not warehouse_obj and shop_store and shop_store.shop_type == 'warehouse':
        warehouse_store = shop_store

    if not shop_store and not warehouse_obj and not warehouse_store:
        return Response(
            {'error': 'Purchase has no location. Set store or warehouse before redistribution.'},
            status=status.HTTP_400_BAD_REQUEST,
        )

    with transaction.atomic():
        for dist in items_distribution:
            item_id = dist.get('item_id')
            new_shop_qty = Decimal(str(dist.get('shop_quantity', 0)))
            new_wh_qty = Decimal(str(dist.get('warehouse_quantity', 0)))
            
            item = get_object_or_404(PurchaseItem, pk=item_id, purchase=purchase)
            old_shop = item.shop_quantity
            old_wh = item.warehouse_quantity

            # Validation: Sum must equal total quantity and quantities cannot be negative
            if new_shop_qty < 0 or new_wh_qty < 0:
                return Response(
                    {'error': f"Quantities for {item.product.name} cannot be negative."},
                    status=status.HTTP_400_BAD_REQUEST
                )
                
            if new_shop_qty + new_wh_qty != item.quantity:
                return Response(
                    {'error': f"Distribution sum ({new_shop_qty + new_wh_qty}) for {item.product.name} must equal total quantity ({item.quantity})."},
                    status=status.HTTP_400_BAD_REQUEST
                )

            if new_shop_qty > 0 and not shop_store:
                return Response(
                    {'error': f'{item.product.name} has shop quantity but purchase.store is not set.'},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            if new_wh_qty > 0 and not (warehouse_obj or warehouse_store):
                return Response(
                    {'error': f'{item.product.name} has warehouse quantity but purchase.warehouse is not set.'},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            
            # Calculate differences to update Stock model
            shop_diff = new_shop_qty - item.shop_quantity
            wh_diff = new_wh_qty - item.warehouse_quantity
            
            # Validation: ensure Stock won't go negative (shop/warehouse may have less than PurchaseItem due to sales)
            if shop_diff < 0 and shop_store:
                shop_stock, _ = Stock.objects.get_or_create(
                    product=item.product, variant=item.variant, store=shop_store, warehouse=None,
                    defaults={'quantity': Decimal('0.000')}
                )
                if shop_stock.quantity + shop_diff < 0:
                    return Response(
                        {'error': f"Cannot move {abs(shop_diff)} from shop for {item.product.name}. "
                                  f"Only {shop_stock.quantity} in shop (some may have been sold)."},
                        status=status.HTTP_400_BAD_REQUEST
                    )
            if wh_diff < 0:
                wh_stock = None
                if warehouse_obj:
                    wh_stock, _ = Stock.objects.get_or_create(
                        product=item.product, variant=item.variant, store=None, warehouse=warehouse_obj,
                        defaults={'quantity': Decimal('0.000')}
                    )
                elif warehouse_store:
                    wh_stock, _ = Stock.objects.get_or_create(
                        product=item.product, variant=item.variant, store=warehouse_store, warehouse=None,
                        defaults={'quantity': Decimal('0.000')}
                    )
                if wh_stock and wh_stock.quantity + wh_diff < 0:
                    return Response(
                        {'error': f"Cannot move {abs(wh_diff)} from warehouse for {item.product.name}. "
                                  f"Only {wh_stock.quantity} in warehouse."},
                        status=status.HTTP_400_BAD_REQUEST
                    )
            
            # Update PurchaseItem
            item.shop_quantity = new_shop_qty
            item.warehouse_quantity = new_wh_qty
            item.save()

            shop_diff = new_shop_qty - old_shop
            if shop_diff != 0:
                PurchaseStockMovement.objects.create(
                    purchase=purchase,
                    purchase_item=item,
                    quantity=abs(shop_diff),
                    direction='warehouse_to_shop' if shop_diff > 0 else 'shop_to_warehouse',
                    shop_quantity_before=old_shop,
                    warehouse_quantity_before=old_wh,
                    shop_quantity_after=new_shop_qty,
                    warehouse_quantity_after=new_wh_qty,
                    created_by=request.user if request.user.is_authenticated else None,
                )
            
            # Update Shop Stock (use Store model: purchase.store or first retail store)
            if shop_diff != 0 and shop_store:
                stock, _ = Stock.objects.get_or_create(
                    product=item.product, variant=item.variant, store=shop_store, warehouse=None,
                    defaults={'quantity': Decimal('0.000')}
                )
                stock.quantity += shop_diff
                stock.save()
            
            # Update Warehouse Stock (use Warehouse model or Store with shop_type='warehouse')
            if wh_diff != 0:
                if warehouse_obj:
                    stock, _ = Stock.objects.get_or_create(
                        product=item.product, variant=item.variant, store=None, warehouse=warehouse_obj,
                        defaults={'quantity': Decimal('0.000')}
                    )
                    stock.quantity += wh_diff
                    stock.save()
                elif warehouse_store:
                    stock, _ = Stock.objects.get_or_create(
                        product=item.product, variant=item.variant, store=warehouse_store, warehouse=None,
                        defaults={'quantity': Decimal('0.000')}
                    )
                    stock.quantity += wh_diff
                    stock.save()

            # Keep barcode ownership aligned with redistribution.
            move_qty = int(abs(shop_diff))
            if move_qty > 0:
                if shop_diff > 0:
                    source_qs = Barcode.objects.select_for_update().filter(
                        purchase_item=item,
                        tag__in=['new', 'returned'],
                    )
                    if warehouse_obj:
                        source_qs = source_qs.filter(current_warehouse=warehouse_obj)
                    elif warehouse_store:
                        source_qs = source_qs.filter(current_store=warehouse_store)
                    to_move = list(source_qs.order_by('id')[:move_qty])
                    if len(to_move) != move_qty:
                        return Response(
                            {'error': f'Barcode ownership mismatch: not enough warehouse barcodes for {item.product.name}.'},
                            status=status.HTTP_400_BAD_REQUEST,
                        )
                    Barcode.objects.filter(id__in=[b.id for b in to_move]).update(
                        current_store=shop_store,
                        current_warehouse=None,
                    )
                else:
                    source_qs = Barcode.objects.select_for_update().filter(
                        purchase_item=item,
                        tag__in=['new', 'returned'],
                        current_store=shop_store,
                    )
                    to_move = list(source_qs.order_by('id')[:move_qty])
                    if len(to_move) != move_qty:
                        return Response(
                            {'error': f'Barcode ownership mismatch: not enough shop barcodes for {item.product.name}.'},
                            status=status.HTTP_400_BAD_REQUEST,
                        )
                    if warehouse_obj:
                        Barcode.objects.filter(id__in=[b.id for b in to_move]).update(
                            current_store=None,
                            current_warehouse=warehouse_obj,
                        )
                    elif warehouse_store:
                        Barcode.objects.filter(id__in=[b.id for b in to_move]).update(
                            current_store=warehouse_store,
                            current_warehouse=None,
                        )
            
        # Create audit log for redistribution
        create_audit_log(
            request=request,
            action='redistribute_stock',
            model_name='Purchase',
            object_id=str(purchase.id),
            object_name=f"Purchase {purchase.purchase_number}",
            object_reference=purchase.purchase_number,
            changes={'items': items_distribution}
        )
        
    return Response(PurchaseSerializer(purchase).data)
