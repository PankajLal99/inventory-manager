"""
Replacement POS: lookup sold lines by barcode / short code / sold_barcode_value snapshot,
and create replacement-return invoices (`Invoice.is_replacement_return`).

Endpoints mounted at `pos/replacement-pos/lookup/` and `pos/replacement-pos/create/` (see urls).
"""
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from datetime import datetime, time
import uuid

from django.db import transaction
from django.db.models import Max, Q
from django.shortcuts import get_object_or_404
from django.utils import timezone

from rest_framework import status
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from backend.catalog.barcode_cache import invalidate_barcode_cache
from backend.catalog.barcode_resolution import single_barcode_for_untracked_product
from backend.catalog.models import Barcode, DefectiveProductItem
from backend.core.utils import create_audit_log
from backend.inventory.models import Stock
from backend.locations.models import Store
from backend.parties.internal_ledger_utils import create_internal_ledger_entry_if_mtshop
from backend.parties.models import Customer, LedgerEntry

from .models import Invoice, InvoiceItem, Payment, ReplacementCart, ReplacementCartItem
from .serializers import InvoiceSerializer
from .sold_price_utils import effective_sold_unit_price
from .views import resolve_invoice_item_barcode, update_invoice_totals, validate_barcode_for_replacement


RETURN_TAGS = frozenset({'returned', 'unknown', 'defective'})
ELIGIBLE_ORIGINAL_INV_STATUSES = frozenset({'paid', 'partial', 'credit'})
AMBI_MATCH_CAP = 25


ACTUAL_SOLD_PRICE_GROUP = 'ReplacementActualSoldEditor'


def _is_owner_or_admin(user) -> bool:
    """Owner / Admin check (Admin group, or superuser/staff without other app groups)."""
    if not user or not getattr(user, 'is_authenticated', False):
        return False
    user_group_names = list(user.groups.values_list('name', flat=True))
    if 'Admin' in user_group_names:
        return True
    application_groups = ['Admin', 'Retail', 'RetailAdmin', 'Wholesale', 'WholesaleAdmin', 'Repair', 'RepairAdmin']
    has_application_group = any(g in user_group_names for g in application_groups)
    if not has_application_group and (getattr(user, 'is_superuser', False) or getattr(user, 'is_staff', False)):
        return True
    return False


def _can_edit_actual_sold_price(user) -> bool:
    """Allow Owner/Admin or members of ReplacementActualSoldEditor to view/set actual_sold_unit_price."""
    if _is_owner_or_admin(user):
        return True
    if not user or not getattr(user, 'is_authenticated', False):
        return False
    return user.groups.filter(name=ACTUAL_SOLD_PRICE_GROUP).exists()


def _norm_scan(value):
    if value is None:
        return ''
    return str(value).strip().upper()


def _serialize_lookup_line(inv_item):
    invoice = inv_item.invoice
    barcode_obj = resolve_invoice_item_barcode(inv_item, scanned_override=None, relink=False)
    eff = effective_sold_unit_price(inv_item)
    product = inv_item.product
    orig_cost = inv_item.purchase_price
    if (orig_cost is None or orig_cost <= 0) and barcode_obj:
        try:
            orig_cost = barcode_obj.get_purchase_price()
        except Exception:
            orig_cost = None

    product_purchase_date = None
    if barcode_obj:
        try:
            p = getattr(barcode_obj, 'purchase', None)
            if not p and getattr(barcode_obj, 'purchase_item', None):
                p = getattr(barcode_obj.purchase_item, 'purchase', None)
            if p and getattr(p, 'purchase_date', None):
                product_purchase_date = p.purchase_date.isoformat()
            elif getattr(barcode_obj, 'created_at', None):
                product_purchase_date = barcode_obj.created_at.date().isoformat()
        except Exception:
            product_purchase_date = None

    sold_date_iso = invoice.created_at.isoformat() if invoice.created_at else None

    return {
        'original_invoice_item_id': inv_item.id,
        'original_invoice_id': invoice.id,
        'original_invoice_number': invoice.invoice_number,
        'product_purchase_date': product_purchase_date,
        'original_sold_date': sold_date_iso,
        'original_purchase_date': sold_date_iso,
        'original_purchase_cost': str(Decimal(str(orig_cost)).quantize(Decimal('0.01'))) if orig_cost is not None else None,
        'store_id': invoice.store_id,
        'store_name': invoice.store.name if invoice.store_id else None,
        'store_shop_type': invoice.store.shop_type if invoice.store_id else None,
        'customer_id': invoice.customer_id,
        'customer_name': invoice.customer.name if invoice.customer_id else None,
        'product_id': product.id if product else None,
        'product_name': product.name if product else None,
        'product_sku': product.sku if product else None,
        'sold_barcode_value': inv_item.sold_barcode_value or '',
        'barcode_short': barcode_obj.short_code if barcode_obj else None,
        'barcode_full': barcode_obj.barcode if barcode_obj else None,
        'sold_unit_price': str(eff.quantize(Decimal('0.01'))),
        'quantity': str(inv_item.quantity),
        'barcode_tag': barcode_obj.tag if barcode_obj else None,
        'is_pending_cleared': bool(invoice.pending_cleared_at is not None),
    }


def _validate_lookup_eligibility(inv_item):
    """Return (ok bool, message_or_none)."""
    product = inv_item.product
    if not product:
        return False, 'Line has no product'

    barcode_obj = resolve_invoice_item_barcode(inv_item, scanned_override=None, relink=False)

    if product.track_inventory:
        if not barcode_obj:
            return False, (
                'This line has no resolvable catalog barcode. Restore it on the original invoice line first.'
            )
        if barcode_obj.tag == 'in-cart':
            active_rci = (
                ReplacementCartItem.objects.filter(cart__status='active', barcode=barcode_obj)
                .select_related('cart', 'cart__created_by')
                .first()
            )
            if active_rci:
                owner = active_rci.cart.created_by.username if active_rci.cart.created_by else 'another user'
                return False, f'Barcode is locked in Replacement Cart {active_rci.cart.cart_number} (by {owner}).'
        ok, msg = validate_barcode_for_replacement(barcode_obj)
        return (True, None) if ok else (False, msg or 'Barcode not eligible for return')

    pb = single_barcode_for_untracked_product(product)
    if pb:
        if pb.tag == 'in-cart':
            active_rci = (
                ReplacementCartItem.objects.filter(cart__status='active', barcode=pb)
                .select_related('cart', 'cart__created_by')
                .first()
            )
            if active_rci:
                owner = active_rci.cart.created_by.username if active_rci.cart.created_by else 'another user'
                return False, f'Barcode is locked in Replacement Cart {active_rci.cart.cart_number} (by {owner}).'
        ok, msg = validate_barcode_for_replacement(pb)
        return (True, None) if ok else (False, msg or 'Product barcode not eligible for return')
    return True, None


def _generate_invoice_number():
    num = f"INV-{timezone.now().strftime('%Y%m%d')}-{str(uuid.uuid4())[:8].upper()}"
    while Invoice.objects.filter(invoice_number=num).exists():
        num = f"INV-{timezone.now().strftime('%Y%m%d')}-{str(uuid.uuid4())[:8].upper()}"
    return num


def _parse_decimal(val, label):
    if val in (None, ''):
        raise ValueError(f'{label} is required')
    try:
        return Decimal(str(val)).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
    except (InvalidOperation, ValueError):
        raise ValueError(f'{label} is not a valid number')


def _parse_replacement_date(raw_value):
    if raw_value in (None, ''):
        return timezone.localdate()
    try:
        return datetime.strptime(str(raw_value), '%Y-%m-%d').date()
    except (TypeError, ValueError):
        raise ValueError('replacement_date must be in YYYY-MM-DD format.')


def _replacement_effective_at(replacement_date):
    local_now = timezone.localtime(timezone.now())
    naive_dt = datetime.combine(replacement_date, time(hour=local_now.hour, minute=local_now.minute, second=local_now.second))
    return timezone.make_aware(naive_dt, timezone.get_current_timezone())


def _apply_barcode_stock_for_return(invoice_item_new, tag, physical_store):
    """Update catalog barcode tags and stock for one replacement-return line (instant mode)."""
    orig = invoice_item_new.original_invoice_item
    product = invoice_item_new.product
    if not orig or not product:
        return
    qty = invoice_item_new.quantity

    barcode_obj = resolve_invoice_item_barcode(orig, scanned_override=None, relink=False)
    if product.track_inventory:
        if not barcode_obj:
            return
        if tag == 'defective':
            barcode_obj.tag = 'defective'
            barcode_obj.save(update_fields=['tag'])
            invalidate_barcode_cache(barcode_obj)
            return
        barcode_obj.tag = tag if tag in RETURN_TAGS else 'returned'
        barcode_obj.save(update_fields=['tag'])
        invalidate_barcode_cache(barcode_obj)
        variant = invoice_item_new.variant
        stock, _ = Stock.objects.get_or_create(
            product=product,
            variant=variant,
            store=physical_store,
            defaults={'quantity': Decimal('0.000')},
        )
        stock.quantity += qty
        stock.save()
        return

    pb = single_barcode_for_untracked_product(product)
    if not pb:
        return
    if tag == 'defective':
        pb.tag = 'defective'
        pb.save(update_fields=['tag'])
        invalidate_barcode_cache(pb)
        return
    pb.tag = tag if tag in RETURN_TAGS else 'returned'
    pb.save(update_fields=['tag'])
    invalidate_barcode_cache(pb)
    variant = invoice_item_new.variant
    stock, _ = Stock.objects.get_or_create(
        product=product,
        variant=variant,
        store=physical_store,
        defaults={'quantity': Decimal('0.000')},
    )
    stock.quantity += qty
    stock.save()


def _apply_replacement_pos_checkout(
    invoice,
    request,
    settlement_invoice_type,
    cash_amount=None,
    upi_amount=None,
    replacement_effective_at=None,
):
    if not invoice.customer:
        raise ValueError('Customer is required for instant replacement settlement.')

    invoice.refresh_from_db()
    Payment.objects.filter(invoice=invoice).delete()

    total = (invoice.total or Decimal('0')).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
    ledger_created_at = replacement_effective_at or timezone.now()

    if total <= 0:
        raise ValueError('Invoice total must be greater than zero before checkout.')

    orig_cust_names = []
    for src in (invoice.replacement_source_customers or []):
        if isinstance(src, dict):
            cname = (src.get('customer_name') or '').strip()
            cid = src.get('customer_id')
            if cname and cid != invoice.customer_id and cname not in orig_cust_names:
                orig_cust_names.append(cname)
    cross_note = f" · Orig. sold to {', '.join(orig_cust_names)}" if orig_cust_names else ''

    st = (settlement_invoice_type or 'cash').strip().lower()
    if st == 'mixed':
        ca = _parse_decimal(cash_amount, 'cash_amount')
        ua = _parse_decimal(upi_amount, 'upi_amount')
        if ca + ua != total:
            raise ValueError('Cash and UPI amounts must equal the invoice total.')
        if ca > 0:
            Payment.objects.create(
                invoice=invoice,
                payment_method='cash',
                amount=ca,
                reference=f'REPL-CASH-{invoice.invoice_number}',
                notes=f'Replacement POS refund (MIXED - Cash){cross_note}',
                created_by=request.user,
            )
        if ua > 0:
            Payment.objects.create(
                invoice=invoice,
                payment_method='upi',
                amount=ua,
                reference=f'REPL-UPI-{invoice.invoice_number}',
                notes=f'Replacement POS refund (MIXED - UPI){cross_note}',
                created_by=request.user,
            )
    elif st == 'cash':
        Payment.objects.create(
            invoice=invoice,
            payment_method='cash',
            amount=total,
            reference=f'REPL-CASH-{invoice.invoice_number}',
            notes=f'Replacement POS refund (CASH){cross_note}',
            created_by=request.user,
        )
    elif st == 'upi':
        Payment.objects.create(
            invoice=invoice,
            payment_method='upi',
            amount=total,
            reference=f'REPL-UPI-{invoice.invoice_number}',
            notes=f'Replacement POS refund (UPI){cross_note}',
            created_by=request.user,
        )
    elif st == 'credit':
        entry = LedgerEntry.objects.create(
            customer=invoice.customer,
            invoice=invoice,
            entry_type='credit',
            payment_mode='other',
            cash_amount=None,
            upi_amount=None,
            amount=total,
            description=f'Replacement POS return {invoice.invoice_number} (CREDIT){cross_note}',
            created_by=request.user,
            created_at=ledger_created_at,
        )
        create_internal_ledger_entry_if_mtshop(
            invoice.customer,
            'credit',
            total,
            entry.description,
            request.user,
            ledger_created_at,
            source_ledger_entry_id=entry.id,
        )
        invoice.customer.credit_balance += total
        invoice.customer.save(update_fields=['credit_balance'])
    else:
        raise ValueError('settlement_invoice_type must be cash, upi, mixed, or credit.')

    physical_store = invoice.store
    for item in invoice.items.select_related(
        'product', 'variant', 'original_invoice_item', 'original_invoice_item__invoice'
    ).all():
        tag = (item.replacement_return_tag or '').strip().lower()
        if tag not in RETURN_TAGS:
            raise ValueError('Invalid replacement_return_tag on line.')
        barcode_obj = None
        if item.original_invoice_item:
            barcode_obj = resolve_invoice_item_barcode(item.original_invoice_item, scanned_override=None, relink=False)
        if barcode_obj:
            # For pending drafts created after immediate-return was enabled, the
            # barcode/stock return was already applied at draft creation.
            # Also if the barcode was already resold on a newer invoice after the
            # pending draft was created, do NOT overwrite the newer sale's 'sold' tag.
            resold_after_pending = (
                invoice.replacement_mode == 'pending'
                and InvoiceItem.objects.filter(
                    barcode=barcode_obj,
                    invoice__is_replacement_return=False,
                    invoice_id__gt=invoice.id,
                )
                .exclude(invoice__status='void')
                .exists()
            )
            already_applied_on_pending = (
                invoice.replacement_mode == 'pending'
                and (barcode_obj.tag != 'sold' or resold_after_pending)
            )
            if not already_applied_on_pending:
                ok, msg = validate_barcode_for_replacement(barcode_obj)
                if not ok:
                    raise ValueError(msg or 'Barcode became ineligible.')
        else:
            already_applied_on_pending = invoice.replacement_mode == 'pending'

        product = item.product
        if product and product.track_inventory and not barcode_obj:
            pname = product.name if product else 'item'
            raise ValueError(f'Cannot finalize: barcode missing on original line ({pname}).')

        if not already_applied_on_pending:
            _apply_barcode_stock_for_return(item, tag, physical_store)

    if st == 'mixed':
        invoice.invoice_type = 'mixed'
    elif st == 'credit':
        invoice.invoice_type = 'credit'
    else:
        invoice.invoice_type = st

    # Credit settlement is already posted to customer ledger in this flow,
    # so invoice should be CREDIT (not PAID) to avoid extra "Move to Ledger".
    invoice.status = 'credit' if st == 'credit' else 'paid'
    invoice.paid_amount = Decimal('0.00') if st == 'credit' else total
    invoice.due_amount = Decimal('0.00')
    if replacement_effective_at is not None:
        invoice.created_at = replacement_effective_at
    update_fields = ['invoice_type', 'status', 'paid_amount', 'due_amount']
    if replacement_effective_at is not None:
        update_fields.append('created_at')
    invoice.save(update_fields=update_fields)


@api_view(['POST'])
@permission_classes([IsAuthenticated])
def replacement_pos_lookup(request):
    raw = request.data.get('barcode') or request.data.get('scanned')
    norm = _norm_scan(raw)
    if not norm:
        return Response(
            {'error': 'barcode is required', 'message': 'Provide barcode or scanned.'},
            status=status.HTTP_400_BAD_REQUEST,
        )

    qs = (
        InvoiceItem.objects.filter(
            quantity__gt=0,
            invoice__status__in=ELIGIBLE_ORIGINAL_INV_STATUSES,
        )
        .filter(
            Q(barcode__barcode=norm)
            | Q(barcode__short_code=norm)
            | Q(sold_barcode_value__iexact=norm)
        )
        .select_related('invoice', 'invoice__store', 'invoice__customer', 'product', 'barcode', 'variant')
        .order_by('-invoice__created_at', '-id')[:250]
    )
    candidates = list(qs)
    if not candidates:
        return Response(
            {'error': 'No sold line found', 'message': 'No eligible sold line matches this barcode.'},
            status=status.HTTP_404_NOT_FOUND,
        )

    valid_lines = []
    seen_barcode_keys = set()
    first_err = None
    for inv_item in candidates:
        ok, msg = _validate_lookup_eligibility(inv_item)
        if ok:
            # Keep only the latest sale per barcode (candidates is ordered by -invoice__created_at, -id).
            bc_key = (
                inv_item.barcode_id
                or (inv_item.sold_barcode_value or '').strip().upper()
                or f'item:{inv_item.id}'
            )
            if bc_key in seen_barcode_keys:
                continue
            seen_barcode_keys.add(bc_key)
            valid_lines.append(inv_item)
        elif first_err is None:
            first_err = msg

    if not valid_lines:
        return Response(
            {
                'error': 'Barcode not eligible',
                'message': first_err or 'No eligible returnable lines for this scan.',
            },
            status=status.HTTP_400_BAD_REQUEST,
        )

    if len(valid_lines) == 1:
        return Response({'ambiguous': False, 'line': _serialize_lookup_line(valid_lines[0])})

    trimmed = [_serialize_lookup_line(li) for li in valid_lines[:AMBI_MATCH_CAP]]
    return Response({'ambiguous': True, 'matches': trimmed})


@api_view(['POST'])
@permission_classes([IsAuthenticated])
@transaction.atomic
def replacement_pos_create(request):
    try:
        return _replacement_pos_create_body(request)
    except ValueError as e:
        return Response({'error': str(e), 'message': str(e)}, status=status.HTTP_400_BAD_REQUEST)


def _replacement_pos_create_body(request):
    mode = str(request.data.get('mode') or '').strip().lower()
    if mode not in ('instant', 'pending'):
        raise ValueError('mode must be instant or pending.')

    raw_lines = request.data.get('lines')
    if not isinstance(raw_lines, list) or len(raw_lines) == 0:
        raise ValueError('lines must be a non-empty list.')

    settlement_type = str(request.data.get('settlement_invoice_type') or 'cash').strip().lower()
    if settlement_type not in ('cash', 'upi', 'mixed', 'credit'):
        raise ValueError('settlement_invoice_type must be cash, upi, mixed, or credit.')
    replacement_date = _parse_replacement_date(request.data.get('replacement_date'))
    replacement_effective_at = _replacement_effective_at(replacement_date)

    line_ids_requested = []
    parsed_lines = []
    seen_ids = set()
    for row in raw_lines:
        if not isinstance(row, dict):
            raise ValueError('Each line must be an object.')
        oid = row.get('original_invoice_item_id')
        if oid in (None, ''):
            raise ValueError('Each line requires original_invoice_item_id.')
        try:
            oid_int = int(oid)
        except (TypeError, ValueError):
            raise ValueError('original_invoice_item_id must be an integer.')

        tag = row.get('return_tag') or row.get('replacement_return_tag')
        tag = str(tag or '').strip().lower()
        if tag not in RETURN_TAGS:
            raise ValueError('return_tag must be returned, unknown, or defective.')

        acc = row.get('accepted_return_price')
        if acc in (None, ''):
            if mode == 'pending':
                acc_dec = Decimal('0.00')
            else:
                raise ValueError('accepted_return_price must be greater than zero.')
        else:
            acc_dec = _parse_decimal(acc, 'accepted_return_price')
            if acc_dec < Decimal('0'):
                raise ValueError('accepted_return_price cannot be negative.')
            if mode == 'instant' and acc_dec <= Decimal('0'):
                raise ValueError('accepted_return_price must be greater than zero.')

        actual_raw = row.get('actual_sold_unit_price')
        actual_dec = None
        if actual_raw not in (None, ''):
            actual_dec = _parse_decimal(actual_raw, 'actual_sold_unit_price')
            if actual_dec <= Decimal('0'):
                raise ValueError('actual_sold_unit_price must be greater than zero.')

        if oid_int in seen_ids:
            raise ValueError('Duplicate original_invoice_item_id in request.')
        seen_ids.add(oid_int)

        parsed_lines.append(
            {
                'original_invoice_item_id': oid_int,
                'return_tag': tag,
                'accepted_return_price': acc_dec,
                'actual_sold_unit_price': actual_dec,
            }
        )
        line_ids_requested.append(oid_int)

    dup_returns = InvoiceItem.objects.filter(
        original_invoice_item_id__in=line_ids_requested,
        invoice__is_replacement_return=True,
    ).exclude(invoice__status='void')

    dup_ids_set = set(dup_returns.values_list('original_invoice_item_id', flat=True))
    if dup_ids_set:
        raise ValueError('One or more lines were already processed on another replacement-return invoice.')

    originals = InvoiceItem.objects.filter(pk__in=line_ids_requested).select_related(
        'invoice',
        'invoice__store',
        'invoice__customer',
        'product',
        'variant',
        'barcode',
    )
    by_pk = {o.id: o for o in originals}
    if len(by_pk) != len(line_ids_requested):
        missing = sorted(set(line_ids_requested) - set(by_pk.keys()))
        raise ValueError(f'Original line(s) not found: {missing}')

    store_ids = set()
    store_counts = {}
    store_shop_types = set()
    store_barcodes = {}
    source_summaries = []
    customer_ids_seen = set()
    for oid in line_ids_requested:
        o_item = by_pk[oid]
        inv = o_item.invoice
        if inv.status not in ELIGIBLE_ORIGINAL_INV_STATUSES:
            raise ValueError(f'Original invoice line {oid} is not on a finalized sale.')
        store_ids.add(inv.store_id)
        store_counts[inv.store_id] = store_counts.get(inv.store_id, 0) + 1
        if inv.store_id and inv.store:
            store_shop_types.add(inv.store.shop_type)
            s_label = inv.store.name or f'Store #{inv.store_id}'
            bc_label = o_item.sold_barcode_value or (o_item.barcode.barcode if o_item.barcode_id else f'line #{oid}')
            store_barcodes.setdefault(s_label, []).append(bc_label)
        if inv.customer_id:
            customer_ids_seen.add(inv.customer_id)
        source_summaries.append(
            {
                'original_invoice_number': inv.invoice_number,
                'original_invoice_id': inv.id,
                'customer_id': inv.customer_id,
                'customer_name': inv.customer.name if inv.customer_id else None,
            }
        )

    uniq_sources = []
    seen_pairs = set()
    for row in source_summaries:
        key = (row['original_invoice_id'], row.get('customer_id'))
        if key not in seen_pairs:
            seen_pairs.add(key)
            uniq_sources.append(row)

    if len(store_ids) > 1:
        # Allow multi-store returns across all stores; anchor the return invoice to the
        # explicit `store` param if valid, or the majority store among the scanned lines.
        pass

    store_param = request.data.get('store')
    parsed_store_param = None
    if store_param not in (None, ''):
        try:
            parsed_store_param = int(store_param)
        except (TypeError, ValueError):
            raise ValueError('store must be an integer.')

    if len(store_ids) == 1:
        inferred_store_id = next(iter(store_ids))
        if parsed_store_param is not None and parsed_store_param != inferred_store_id:
            raise ValueError('store must match the store of all original sale lines.')
    else:
        if parsed_store_param is not None and parsed_store_param in store_ids:
            inferred_store_id = parsed_store_param
        else:
            inferred_store_id = max(store_counts, key=lambda sid: store_counts[sid])

    store_obj = Store.objects.filter(pk=inferred_store_id).first()
    if not store_obj:
        raise ValueError('Original store missing.')

    cust_warning = len(customer_ids_seen) > 1
    customer_override = request.data.get('customer')
    if cust_warning:
        if customer_override in (None, ''):
            raise ValueError(
                'Multiple customers on originals — choose a customer for this return invoice.',
            )

    invoice_customer_id = customer_override if customer_override not in (None, '') else None
    if invoice_customer_id is not None:
        try:
            invoice_customer_id = int(invoice_customer_id)
        except (TypeError, ValueError):
            raise ValueError('customer must be an integer.')

    if invoice_customer_id is None and len(customer_ids_seen) == 1:
        invoice_customer_id = next(iter(customer_ids_seen))

    customer_obj = None
    if invoice_customer_id:
        customer_obj = get_object_or_404(Customer, pk=invoice_customer_id)

    if mode == 'instant' and not customer_obj:
        raise ValueError('Customer is required for instant settlement.')

    num = _generate_invoice_number()

    invoice = Invoice.objects.create(
        invoice_number=num,
        cart=None,
        store=store_obj,
        customer=customer_obj,
        status='draft',
        invoice_type='pending' if mode == 'pending' else 'cash',
        is_replacement_return=True,
        replacement_mode=mode,
        replacement_date=replacement_date,
        replacement_customer_warning=cust_warning,
        replacement_source_customers=uniq_sources,
        created_by=request.user,
        created_at=replacement_effective_at,
    )

    cash_amt_req = None
    upi_amt_req = None
    if mode == 'instant':
        settle = settlement_type if settlement_type in ('cash', 'upi', 'mixed', 'credit') else 'cash'
        if settle == 'mixed':
            cash_amt_req = request.data.get('cash_amount')
            upi_amt_req = request.data.get('upi_amount')

    can_edit_actual_sold = _can_edit_actual_sold_price(request.user)

    for pd in parsed_lines:
        oid = pd['original_invoice_item_id']
        orig = by_pk[oid]
        qty = orig.quantity

        orig_pending_cleared = bool(orig.invoice and orig.invoice.pending_cleared_at is not None)
        ceil_u = effective_sold_unit_price(orig)
        ceil_u_q = ceil_u.quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)

        actual_raw = pd.get('actual_sold_unit_price')
        if actual_raw is not None:
            if not can_edit_actual_sold:
                raise ValueError('Only Owner/Admin or ReplacementActualSoldEditor can enter actual_sold_unit_price.')
            if not orig_pending_cleared:
                raise ValueError('Actual sold price override is only allowed on pending-cleared bills.')
            actual_q = actual_raw.quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
        else:
            actual_q = ceil_u_q if (orig_pending_cleared and mode == 'instant') else None

        max_allowed = max(ceil_u_q, actual_q) if (orig_pending_cleared and actual_q is not None) else ceil_u_q

        accepted = pd['accepted_return_price']
        accepted_q = accepted.quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)

        if accepted_q > max_allowed:
            raise ValueError(
                'Accepted price cannot exceed original/actual sold unit price for each line.'
            )

        tag = pd['return_tag']
        cust_name_snap = ''
        if orig.invoice and orig.invoice.customer:
            cust_name_snap = orig.invoice.customer.name or ''

        line_total = (qty * accepted).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)

        orig_cost = orig.purchase_price
        if orig_cost is None or orig_cost <= 0:
            try:
                barcode_obj = resolve_invoice_item_barcode(orig, scanned_override=None, relink=False)
                if barcode_obj:
                    orig_cost = barcode_obj.get_purchase_price()
            except Exception:
                orig_cost = orig.purchase_price

        InvoiceItem.objects.create(
            invoice=invoice,
            product=orig.product,
            variant=orig.variant,
            barcode_id=orig.barcode_id,
            sold_barcode_value=orig.sold_barcode_value or '',
            quantity=qty,
            unit_price=ceil_u_q,
            manual_unit_price=accepted_q,
            discount_amount=Decimal('0.00'),
            tax_amount=Decimal('0.00'),
            line_total=line_total,
            purchase_price=orig_cost,
            replaced_quantity=Decimal('0.000'),
            original_invoice=orig.invoice,
            original_invoice_item=orig,
            replacement_return_tag=tag,
            accepted_return_price=accepted_q,
            original_sold_unit_price=ceil_u_q,
            actual_sold_unit_price=actual_q,
            original_sold_line_total=orig.line_total,
            original_invoice_number=(orig.invoice.invoice_number if orig.invoice else ''),
            original_customer_name=cust_name_snap[:200],
        )
    invoice.refresh_from_db()
    update_invoice_totals(invoice)
    invoice.refresh_from_db()

    replacement_cart_id = request.data.get('replacement_cart_id')
    replacement_cart = None
    if replacement_cart_id not in (None, ''):
        try:
            rc_id = int(replacement_cart_id)
        except (TypeError, ValueError):
            raise ValueError('replacement_cart_id must be an integer.')
        replacement_cart = (
            ReplacementCart.objects.select_for_update()
            .filter(pk=rc_id, status='active')
            .first()
        )
        if not replacement_cart:
            raise ValueError('Active replacement cart not found.')
        # Release any 'in-cart' barcode locks belonging to this replacement cart back to 'sold'
        # inside this atomic transaction so checkout validation/finalization can process them.
        cart_barcode_ids = list(
            replacement_cart.items.exclude(barcode_id__isnull=True).values_list('barcode_id', flat=True)
        )
        if cart_barcode_ids:
            for b_obj in Barcode.objects.select_for_update().filter(pk__in=cart_barcode_ids, tag='in-cart'):
                b_obj.tag = 'sold'
                b_obj.save(update_fields=['tag'])
                invalidate_barcode_cache(b_obj)

    if mode == 'instant':
        st_use = settlement_type if settlement_type in ('cash', 'upi', 'mixed', 'credit') else 'cash'
        _apply_replacement_pos_checkout(
            invoice, request, st_use,
            cash_amount=cash_amt_req,
            upi_amount=upi_amt_req,
            replacement_effective_at=replacement_effective_at,
        )
    else:
        # Pending replacement drafts still return the physical product immediately
        # so barcodes move out of 'sold' into their return_tag ('returned'/'defective'/'unknown').
        for item in invoice.items.select_related(
            'product', 'variant', 'original_invoice_item', 'original_invoice_item__invoice'
        ).all():
            tag = (item.replacement_return_tag or '').strip().lower()
            if tag not in RETURN_TAGS:
                tag = 'returned'
            barcode_obj = None
            if item.original_invoice_item:
                barcode_obj = resolve_invoice_item_barcode(
                    item.original_invoice_item, scanned_override=None, relink=False
                )
            if barcode_obj:
                ok, msg = validate_barcode_for_replacement(barcode_obj)
                if not ok:
                    raise ValueError(msg or 'Barcode became ineligible.')
            _apply_barcode_stock_for_return(item, tag, invoice.store)

    if replacement_cart is not None:
        replacement_cart.status = 'completed'
        replacement_cart.locked = False
        replacement_cart.save(update_fields=['status', 'locked', 'updated_at'])

    create_audit_log(
        request=request,
        action='invoice_create',
        model_name='Invoice',
        object_id=str(invoice.id),
        object_name=f"Replacement POS {invoice.invoice_number}",
        object_reference=invoice.invoice_number,
        barcode=None,
        changes={
            'replacement_pos': True,
            'replacement_mode': mode,
            'settlement_invoice_type': settlement_type if mode == 'instant' else None,
            'line_ids': line_ids_requested,
        },
    )

    invoice.refresh_from_db()
    return Response(InvoiceSerializer(invoice, context={'request': request}).data, status=status.HTTP_201_CREATED)


@api_view(['POST'])
@permission_classes([IsAuthenticated])
@transaction.atomic
def replacement_pos_finalize(request, pk):
    """
    Finalize a pending replacement-return invoice created via Replacement POS.
    Applies stock/barcode updates + ledger credit, marks invoice paid.
    """
    invoice = get_object_or_404(Invoice, pk=pk)

    if not invoice.is_replacement_return:
        return Response(
            {'error': 'This invoice is not a replacement-return invoice.'},
            status=status.HTTP_400_BAD_REQUEST,
        )
    # Idempotent finalize: if already finalized, return success payload instead of error.
    if invoice.status != 'draft':
        invoice.refresh_from_db()
        data = InvoiceSerializer(invoice, context={'request': request}).data
        data['already_finalized'] = True
        data['message'] = f'Invoice already finalized as {invoice.status}.'
        return Response(data, status=status.HTTP_200_OK)
    if invoice.replacement_mode != 'pending':
        return Response(
            {'error': 'Only pending replacement invoices can be finalized here.'},
            status=status.HTTP_400_BAD_REQUEST,
        )

    settlement_type = str(request.data.get('settlement_invoice_type') or 'cash').strip().lower()
    if settlement_type not in ('cash', 'upi', 'mixed', 'credit'):
        return Response(
            {'error': 'settlement_invoice_type must be cash, upi, mixed, or credit.'},
            status=status.HTTP_400_BAD_REQUEST,
        )

    cash_amount = request.data.get('cash_amount')
    upi_amount = request.data.get('upi_amount')
    replacement_date = _parse_replacement_date(
        request.data.get('replacement_date') or invoice.replacement_date
    )
    replacement_effective_at = _replacement_effective_at(replacement_date)
    invoice.replacement_date = replacement_date
    invoice.created_at = replacement_effective_at
    invoice.save(update_fields=['replacement_date', 'created_at'])

    lines_data = request.data.get('lines')
    if isinstance(lines_data, list) and lines_data:
        by_item_id = {
            item.id: item
            for item in invoice.items.select_related('original_invoice_item', 'original_invoice_item__invoice').all()
        }
        for raw_line in lines_data:
            if not isinstance(raw_line, dict):
                return Response({'error': 'Each line must be an object.'}, status=status.HTTP_400_BAD_REQUEST)
            try:
                item_id = int(raw_line.get('invoice_item_id'))
            except (TypeError, ValueError):
                return Response({'error': 'invoice_item_id must be an integer.'}, status=status.HTTP_400_BAD_REQUEST)
            item = by_item_id.get(item_id)
            if not item:
                return Response(
                    {'error': f'Invoice item {item_id} does not belong to this invoice.'},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            try:
                accepted = _parse_decimal(
                    raw_line.get('accepted_return_price'),
                    'accepted_return_price',
                )
                if accepted < Decimal('0'):
                    raise ValueError('accepted_return_price cannot be negative.')
            except ValueError as e:
                return Response({'error': str(e), 'message': str(e)}, status=status.HTTP_400_BAD_REQUEST)

            accepted_q = accepted.quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
            ceil_u_q = (
                item.original_sold_unit_price
                if item.original_sold_unit_price is not None
                else item.unit_price or Decimal('0.00')
            ).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)

            actual_raw = raw_line.get('actual_sold_unit_price')
            if actual_raw not in (None, ''):
                if not _can_edit_actual_sold_price(request.user):
                    return Response(
                        {'error': 'Only Owner/Admin or ReplacementActualSoldEditor can enter actual_sold_unit_price.'},
                        status=status.HTTP_400_BAD_REQUEST,
                    )
                if not (item.original_invoice and item.original_invoice.pending_cleared_at is not None):
                    return Response(
                        {'error': 'Actual sold price override is only allowed on pending-cleared bills.'},
                        status=status.HTTP_400_BAD_REQUEST,
                    )
                try:
                    actual_dec = _parse_decimal(actual_raw, 'actual_sold_unit_price')
                    if actual_dec < Decimal('0'):
                        raise ValueError('actual_sold_unit_price cannot be negative.')
                except ValueError as e:
                    return Response({'error': str(e), 'message': str(e)}, status=status.HTTP_400_BAD_REQUEST)
                actual_q = actual_dec.quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
                item.actual_sold_unit_price = actual_q
            else:
                actual_q = (
                    item.actual_sold_unit_price.quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
                    if item.actual_sold_unit_price is not None
                    else None
                )

            max_allowed = max(ceil_u_q, actual_q) if actual_q is not None else ceil_u_q
            if max_allowed > Decimal('0.00') and accepted_q > max_allowed:
                return Response(
                    {
                        'error': 'Accepted price cannot exceed original/actual sold unit price for each line.',
                        'message': 'Accepted price cannot exceed original/actual sold unit price for each line.',
                    },
                    status=status.HTTP_400_BAD_REQUEST,
                )

            item.manual_unit_price = accepted_q
            item.accepted_return_price = accepted_q
            item.line_total = (item.quantity * accepted_q).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
            item.save(
                update_fields=[
                    'manual_unit_price',
                    'accepted_return_price',
                    'line_total',
                    'actual_sold_unit_price',
                ]
            )

        update_invoice_totals(invoice)

    try:
        _apply_replacement_pos_checkout(
            invoice, request, settlement_type,
            cash_amount=cash_amount,
            upi_amount=upi_amount,
            replacement_effective_at=replacement_effective_at,
        )
    except ValueError as e:
        return Response({'error': str(e), 'message': str(e)}, status=status.HTTP_400_BAD_REQUEST)

    invoice.refresh_from_db()
    return Response(InvoiceSerializer(invoice, context={'request': request}).data, status=status.HTTP_200_OK)


def rollback_replacement_invoice_on_delete(invoice, request, *, restore_stock: bool = True):
    """
    Validate and roll back a replacement-return invoice before deletion.
    - Draft replacements had no stock/barcode/ledger impact, so nothing to roll back.
    - Finalized replacements verify that no returned barcode was resold, put in-cart,
      or moved out as defective; then subtract added stock (for non-defective lines)
      and restore barcode.tag back to 'sold'.
    """
    if (
        invoice.status == 'void'
        and invoice.invoice_type == 'pending'
        and not invoice.payments.exists()
        and not LedgerEntry.objects.filter(invoice=invoice).exists()
    ):
        return

    items = list(
        invoice.items.select_related(
            'product', 'variant', 'barcode', 'original_invoice_item'
        ).all()
    )
    resolved: list[tuple] = []

    for item in items:
        barcode_obj = item.barcode
        if not barcode_obj and item.original_invoice_item:
            barcode_obj = resolve_invoice_item_barcode(
                item.original_invoice_item, scanned_override=None, relink=False
            )
        if not barcode_obj and item.product and not item.product.track_inventory:
            barcode_obj = single_barcode_for_untracked_product(item.product)

        if barcode_obj:
            pname = item.product.name if item.product else 'item'
            if item.product and item.product.track_inventory:
                resold_item = (
                    InvoiceItem.objects.filter(
                        barcode=barcode_obj,
                        invoice__is_replacement_return=False,
                    )
                    .exclude(invoice__status='void')
                    .exclude(invoice_id=item.original_invoice_id or 0)
                    .filter(invoice_id__gt=invoice.id)
                    .select_related('invoice')
                    .first()
                )
                if resold_item:
                    raise ValueError(
                        f'Cannot delete replacement invoice: barcode {barcode_obj.barcode} ({pname}) '
                        f'was already sold on invoice {resold_item.invoice.invoice_number}.'
                    )
                if barcode_obj.tag == 'sold':
                    raise ValueError(
                        f'Cannot delete replacement invoice: barcode {barcode_obj.barcode} ({pname}) '
                        f'is already marked as sold.'
                    )
                if barcode_obj.tag == 'in-cart':
                    raise ValueError(
                        f'Cannot delete replacement invoice: barcode {barcode_obj.barcode} ({pname}) '
                        f'is currently in an active POS cart.'
                    )
                if DefectiveProductItem.objects.filter(
                    barcode=barcode_obj,
                    move_out__created_at__gte=invoice.created_at,
                ).exists():
                    raise ValueError(
                        f'Cannot delete replacement invoice: barcode {barcode_obj.barcode} ({pname}) '
                        f'has already been moved out as defective.'
                    )

        resolved.append((item, barcode_obj))

    for item, barcode_obj in resolved:
        tag = (item.replacement_return_tag or '').strip().lower()
        if restore_stock and invoice.store and tag != 'defective' and item.product:
            stock, _ = Stock.objects.select_for_update().get_or_create(
                product=item.product,
                variant=item.variant,
                store=invoice.store,
                defaults={'quantity': Decimal('0.000')},
            )
            stock.quantity = max(Decimal('0.000'), stock.quantity - item.quantity)
            stock.save()

        if restore_stock and barcode_obj:
            old_tag = barcode_obj.tag
            if old_tag != 'sold':
                barcode_obj.tag = 'sold'
                barcode_obj.save(update_fields=['tag'])
                invalidate_barcode_cache(barcode_obj)
                create_audit_log(
                    request=request,
                    action='barcode_tag_change',
                    model_name='Barcode',
                    object_id=str(barcode_obj.id),
                    object_name=item.product.name if item.product else '',
                    object_reference=invoice.invoice_number,
                    barcode=barcode_obj.barcode,
                    changes={
                        'tag': {'old': old_tag, 'new': 'sold'},
                        'barcode': barcode_obj.barcode,
                        'product_id': item.product_id,
                        'product_name': item.product.name if item.product else '',
                        'invoice_id': invoice.id,
                        'invoice_number': invoice.invoice_number,
                        'context': 'replacement_invoice_deleted_rollback',
                    },
                )


def _can_access_replacement_cart(request, cart):
    if cart.created_by_id == request.user.id:
        return True
    if getattr(request.user, 'is_superuser', False):
        return True
    return request.user.groups.filter(name__in=['Admin', 'Super']).exists()


def _get_replacement_cart(request, cart_id, *, lock=False):
    if lock:
        qs = ReplacementCart.objects.select_for_update()
    else:
        qs = ReplacementCart.objects.select_related('customer', 'created_by')
    cart = get_object_or_404(qs, pk=cart_id, status='active')
    if not _can_access_replacement_cart(request, cart):
        return None
    return cart


def _release_replacement_cart_item_barcode(item, request, context='replacement_cart_release'):
    barcode_obj = None
    if item.barcode_id:
        barcode_obj = Barcode.objects.select_for_update().filter(pk=item.barcode_id).first()
    if barcode_obj and barcode_obj.tag == 'in-cart':
        barcode_obj.tag = 'sold'
        barcode_obj.save(update_fields=['tag'])
        invalidate_barcode_cache(barcode_obj)
        create_audit_log(
            request=request,
            action='barcode_tag_change',
            model_name='Barcode',
            object_id=str(barcode_obj.id),
            object_name=barcode_obj.product.name if barcode_obj.product else '',
            object_reference=item.cart.cart_number if item.cart_id else None,
            barcode=barcode_obj.barcode,
            changes={
                'tag': {'old': 'in-cart', 'new': 'sold'},
                'context': context,
            },
        )


def _serialize_replacement_cart(cart, *, user=None):
    can_edit_actual_sold = _can_edit_actual_sold_price(user)
    items_out = []
    qs = (
        cart.items.select_related(
            'original_invoice_item',
            'original_invoice_item__invoice',
            'original_invoice_item__invoice__store',
            'original_invoice_item__invoice__customer',
            'original_invoice_item__product',
            'original_invoice_item__variant',
            'original_invoice_item__barcode',
        )
        .order_by('sort_order', 'id')
    )
    for item in qs:
        line_data = _serialize_lookup_line(item.original_invoice_item)
        line_data.update({
            'id': item.id,
            'lookup_input': item.lookup_input or '',
            'return_tag': item.return_tag if item.return_tag in RETURN_TAGS else None,
            'accepted_return_price': item.accepted_return_price or '',
            'actual_sold_unit_price': (
                (item.actual_sold_unit_price or '')
                if (can_edit_actual_sold and line_data.get('is_pending_cleared'))
                else ''
            ),
            'sort_order': item.sort_order,
        })
        items_out.append(line_data)

    return {
        'id': cart.id,
        'cart_number': cart.cart_number,
        'customer': cart.customer_id,
        'customer_name': cart.customer.name if cart.customer_id else None,
        'customer_phone': cart.customer.phone if cart.customer_id else None,
        'created_by': cart.created_by_id,
        'created_by_username': cart.created_by.username if cart.created_by_id else None,
        'mode': cart.mode,
        'replacement_date': cart.replacement_date.isoformat() if cart.replacement_date else timezone.localdate().isoformat(),
        'settlement_type': cart.settlement_type,
        'cash_amount': cart.cash_amount or '',
        'upi_amount': cart.upi_amount or '',
        'status': cart.status,
        'locked': bool(cart.locked),
        'created_at': cart.created_at.isoformat() if cart.created_at else None,
        'updated_at': cart.updated_at.isoformat() if cart.updated_at else None,
        'items': items_out,
    }


def _find_other_active_cart_for_customer(customer_id, exclude_cart_id=None):
    if not customer_id:
        return None
    qs = ReplacementCart.objects.filter(status='active', customer_id=customer_id).select_related('customer', 'created_by')
    if exclude_cart_id is not None:
        qs = qs.exclude(pk=exclude_cart_id)
    return qs.first()


@api_view(['GET', 'POST'])
@permission_classes([IsAuthenticated])
def replacement_pos_carts(request):
    """List active Replacement POS carts for the current user, or create a new one."""
    if request.method == 'GET':
        carts = (
            ReplacementCart.objects.filter(created_by=request.user, status='active')
            .select_related('customer', 'created_by')
            .order_by('created_at', 'id')
        )
        return Response([_serialize_replacement_cart(c, user=request.user) for c in carts])

    data = request.data if isinstance(request.data, dict) else {}
    mode = str(data.get('mode') or 'pending').strip().lower()
    if mode not in ('instant', 'pending'):
        mode = 'pending'
    settlement_type = str(data.get('settlement_type') or 'cash').strip().lower()
    if settlement_type not in ('cash', 'upi', 'mixed', 'credit'):
        settlement_type = 'cash'
    rep_date = _parse_replacement_date(data.get('replacement_date')) if data.get('replacement_date') else timezone.localdate()

    customer_obj = None
    if data.get('customer') not in (None, ''):
        customer_obj = Customer.objects.filter(pk=int(data['customer'])).first()
        if customer_obj:
            other_cart = _find_other_active_cart_for_customer(customer_obj.id)
            if other_cart:
                owner = other_cart.created_by.username if other_cart.created_by else 'another user'
                return Response(
                    {'error': f'Customer {customer_obj.name} already has an active Replacement Cart ({other_cart.cart_number} by {owner}).'},
                    status=status.HTTP_400_BAD_REQUEST,
                )

    cart_number = f"RCART-{timezone.now().strftime('%Y%m%d%H%M%S')}-{uuid.uuid4().hex[:4].upper()}"
    while ReplacementCart.objects.filter(cart_number=cart_number).exists():
        cart_number = f"RCART-{timezone.now().strftime('%Y%m%d%H%M%S')}-{uuid.uuid4().hex[:4].upper()}"

    cart = ReplacementCart.objects.create(
        cart_number=cart_number,
        customer=customer_obj,
        mode=mode,
        replacement_date=rep_date,
        settlement_type=settlement_type,
        cash_amount=str(data.get('cash_amount') or '')[:32],
        upi_amount=str(data.get('upi_amount') or '')[:32],
        created_by=request.user,
    )
    return Response(_serialize_replacement_cart(cart, user=request.user), status=status.HTTP_201_CREATED)


@api_view(['GET', 'PATCH', 'DELETE'])
@permission_classes([IsAuthenticated])
@transaction.atomic
def replacement_pos_cart_detail(request, cart_id):
    """Retrieve, update metadata, or discard (unlocking barcodes) a Replacement POS cart."""
    cart = _get_replacement_cart(request, cart_id, lock=(request.method != 'GET'))
    if cart is None:
        return Response({'error': 'Forbidden'}, status=status.HTTP_403_FORBIDDEN)

    if request.method == 'GET':
        return Response(_serialize_replacement_cart(cart, user=request.user))

    if request.method == 'DELETE':
        if cart.locked:
            return Response(
                {'error': 'Cart is locked.', 'detail': 'Unlock the cart before closing or discarding it.'},
                status=status.HTTP_400_BAD_REQUEST,
            )
        for item in cart.items.all():
            _release_replacement_cart_item_barcode(item, request, context='replacement_cart_deleted')
        cart.status = 'cancelled'
        cart.save(update_fields=['status', 'updated_at'])
        return Response(status=status.HTTP_204_NO_CONTENT)

    data = request.data if isinstance(request.data, dict) else {}
    update_fields = ['updated_at']

    if 'locked' in data:
        cart.locked = bool(data.get('locked'))
        update_fields.append('locked')

    if 'customer' in data:
        cid = data.get('customer')
        if cid in (None, ''):
            cart.customer = None
        else:
            cust_obj = get_object_or_404(Customer, pk=int(cid))
            other_cart = _find_other_active_cart_for_customer(cust_obj.id, exclude_cart_id=cart.id)
            if other_cart:
                owner = other_cart.created_by.username if other_cart.created_by else 'another user'
                return Response(
                    {'error': f'Customer {cust_obj.name} already has an active Replacement Cart ({other_cart.cart_number} by {owner}).'},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            cart.customer = cust_obj
        update_fields.append('customer')

    if 'mode' in data:
        m = str(data.get('mode') or '').strip().lower()
        if m in ('instant', 'pending'):
            cart.mode = m
            update_fields.append('mode')

    if 'replacement_date' in data:
        raw_d = data.get('replacement_date')
        cart.replacement_date = _parse_replacement_date(raw_d) if raw_d else timezone.localdate()
        update_fields.append('replacement_date')

    if 'settlement_type' in data:
        st = str(data.get('settlement_type') or '').strip().lower()
        if st in ('cash', 'upi', 'mixed', 'credit'):
            cart.settlement_type = st
            update_fields.append('settlement_type')

    if 'cash_amount' in data:
        cart.cash_amount = str(data.get('cash_amount') or '')[:32]
        update_fields.append('cash_amount')

    if 'upi_amount' in data:
        cart.upi_amount = str(data.get('upi_amount') or '')[:32]
        update_fields.append('upi_amount')

    cart.save(update_fields=update_fields)
    return Response(_serialize_replacement_cart(cart, user=request.user))


@api_view(['POST'])
@permission_classes([IsAuthenticated])
@transaction.atomic
def replacement_pos_cart_add_item(request, cart_id):
    """Add a sold invoice line to a Replacement POS cart and lock its barcode as in-cart."""
    cart = _get_replacement_cart(request, cart_id, lock=True)
    if cart is None:
        return Response({'error': 'Forbidden'}, status=status.HTTP_403_FORBIDDEN)
    if cart.locked:
        return Response(
            {'error': 'Cart is locked.', 'detail': 'Unlock the cart to add items.'},
            status=status.HTTP_400_BAD_REQUEST,
        )

    oid = request.data.get('original_invoice_item_id')
    if oid in (None, ''):
        return Response({'error': 'original_invoice_item_id is required.'}, status=status.HTTP_400_BAD_REQUEST)
    try:
        oid_int = int(oid)
    except (TypeError, ValueError):
        return Response({'error': 'original_invoice_item_id must be an integer.'}, status=status.HTTP_400_BAD_REQUEST)

    orig_item = get_object_or_404(
        InvoiceItem.objects.select_related('invoice', 'invoice__store', 'invoice__customer', 'product', 'variant', 'barcode'),
        pk=oid_int,
    )
    if not orig_item.invoice or orig_item.invoice.status not in ELIGIBLE_ORIGINAL_INV_STATUSES:
        return Response({'error': 'Original invoice line is not on a finalized sale.'}, status=status.HTTP_400_BAD_REQUEST)

    if cart.items.filter(original_invoice_item_id=oid_int).exists():
        return Response({'error': 'Already in this replacement cart.'}, status=status.HTTP_400_BAD_REQUEST)

    other_rci = (
        ReplacementCartItem.objects.filter(cart__status='active', original_invoice_item_id=oid_int)
        .exclude(cart_id=cart.id)
        .select_related('cart', 'cart__created_by')
        .first()
    )
    if other_rci:
        owner = other_rci.cart.created_by.username if other_rci.cart.created_by else 'another user'
        return Response(
            {'error': f'This item is already locked in Replacement Cart {other_rci.cart.cart_number} (by {owner}).'},
            status=status.HTTP_400_BAD_REQUEST,
        )

    if InvoiceItem.objects.filter(
        original_invoice_item_id=oid_int,
        invoice__is_replacement_return=True,
    ).exclude(invoice__status='void').exists():
        return Response(
            {'error': 'This line was already processed on another replacement-return invoice.'},
            status=status.HTTP_400_BAD_REQUEST,
        )

    if not cart.customer_id and orig_item.invoice and orig_item.invoice.customer_id:
        other_cart = _find_other_active_cart_for_customer(
            orig_item.invoice.customer_id, exclude_cart_id=cart.id
        )
        if other_cart:
            cust_name = orig_item.invoice.customer.name if orig_item.invoice.customer else f'Customer #{orig_item.invoice.customer_id}'
            owner = other_cart.created_by.username if other_cart.created_by else 'another user'
            return Response(
                {'error': f'Customer {cust_name} already has an active Replacement Cart ({other_cart.cart_number} by {owner}). Use that cart instead.'},
                status=status.HTTP_400_BAD_REQUEST,
            )

    barcode_obj = resolve_invoice_item_barcode(orig_item, scanned_override=None, relink=False)
    if orig_item.product and orig_item.product.track_inventory and not barcode_obj:
        return Response(
            {'error': 'This line has no resolvable catalog barcode. Restore it on the original invoice line first.'},
            status=status.HTTP_400_BAD_REQUEST,
        )
    if not barcode_obj and orig_item.product:
        barcode_obj = single_barcode_for_untracked_product(orig_item.product)

    locked_barcode = None
    if barcode_obj:
        locked_barcode = Barcode.objects.select_for_update().get(pk=barcode_obj.pk)
        if locked_barcode.tag == 'in-cart':
            active_rci = (
                ReplacementCartItem.objects.filter(cart__status='active', barcode=locked_barcode)
                .select_related('cart', 'cart__created_by')
                .first()
            )
            if active_rci:
                owner = active_rci.cart.created_by.username if active_rci.cart.created_by else 'another user'
                return Response(
                    {'error': f'Barcode is locked in Replacement Cart {active_rci.cart.cart_number} (by {owner}).'},
                    status=status.HTTP_400_BAD_REQUEST,
                )
        ok, msg = validate_barcode_for_replacement(locked_barcode)
        if not ok:
            return Response({'error': msg or 'Barcode not eligible for return.'}, status=status.HTTP_400_BAD_REQUEST)

        old_tag = locked_barcode.tag
        locked_barcode.tag = 'in-cart'
        locked_barcode.save(update_fields=['tag'])
        invalidate_barcode_cache(locked_barcode)
        create_audit_log(
            request=request,
            action='barcode_tag_change',
            model_name='Barcode',
            object_id=str(locked_barcode.id),
            object_name=orig_item.product.name if orig_item.product else '',
            object_reference=cart.cart_number,
            barcode=locked_barcode.barcode,
            changes={
                'tag': {'old': old_tag, 'new': 'in-cart'},
                'context': 'replacement_cart_add_item',
            },
        )

    next_order = (cart.items.aggregate(m=Max('sort_order'))['m'] or 0) + 1
    lookup_input = str(request.data.get('lookup_input') or '')[:255]
    ReplacementCartItem.objects.create(
        cart=cart,
        original_invoice_item=orig_item,
        barcode=locked_barcode,
        lookup_input=lookup_input,
        sort_order=next_order,
    )

    if not cart.customer_id and orig_item.invoice and orig_item.invoice.customer_id:
        cart.customer_id = orig_item.invoice.customer_id
        cart.save(update_fields=['customer', 'updated_at'])

    return Response(_serialize_replacement_cart(cart, user=request.user), status=status.HTTP_201_CREATED)


@api_view(['PATCH', 'DELETE'])
@permission_classes([IsAuthenticated])
@transaction.atomic
def replacement_pos_cart_item_detail(request, cart_id, item_id):
    """Update return_tag/accepted_return_price or remove an item (unlocking its barcode)."""
    cart = _get_replacement_cart(request, cart_id, lock=True)
    if cart is None:
        return Response({'error': 'Forbidden'}, status=status.HTTP_403_FORBIDDEN)
    if cart.locked:
        return Response(
            {'error': 'Cart is locked.', 'detail': 'Unlock the cart to edit items.'},
            status=status.HTTP_400_BAD_REQUEST,
        )

    item = get_object_or_404(ReplacementCartItem, pk=item_id, cart=cart)

    if request.method == 'DELETE':
        _release_replacement_cart_item_barcode(item, request, context='replacement_cart_remove_item')
        item.delete()
        return Response(_serialize_replacement_cart(cart, user=request.user))

    data = request.data if isinstance(request.data, dict) else {}
    update_fields = ['updated_at']
    if 'return_tag' in data:
        rt = data.get('return_tag')
        if rt in (None, ''):
            item.return_tag = None
        else:
            rt_norm = str(rt).strip().lower()
            if rt_norm not in RETURN_TAGS:
                return Response({'error': 'return_tag must be returned, unknown, or defective.'}, status=status.HTTP_400_BAD_REQUEST)
            item.return_tag = rt_norm
        update_fields.append('return_tag')

    if 'accepted_return_price' in data:
        item.accepted_return_price = str(data.get('accepted_return_price') or '')[:32]
        update_fields.append('accepted_return_price')

    if 'actual_sold_unit_price' in data:
        if not _is_owner_or_admin(request.user):
            return Response(
                {'error': 'Only Owner/Admin can edit actual_sold_unit_price.'},
                status=status.HTTP_403_FORBIDDEN,
            )
        orig_inv = item.original_invoice_item.invoice if item.original_invoice_item else None
        if not orig_inv or orig_inv.pending_cleared_at is None:
            return Response(
                {'error': 'Actual sold price override is only allowed on pending-cleared bills.'},
                status=status.HTTP_400_BAD_REQUEST,
            )
        item.actual_sold_unit_price = str(data.get('actual_sold_unit_price') or '')[:32]
        update_fields.append('actual_sold_unit_price')

    item.save(update_fields=update_fields)
    return Response(_serialize_replacement_cart(cart, user=request.user))


@api_view(['POST'])
@permission_classes([IsAuthenticated])
@transaction.atomic
def replacement_pos_cart_clear(request, cart_id):
    """Clear all items in a Replacement POS cart and unlock their barcodes."""
    cart = _get_replacement_cart(request, cart_id, lock=True)
    if cart is None:
        return Response({'error': 'Forbidden'}, status=status.HTTP_403_FORBIDDEN)
    if cart.locked:
        return Response(
            {'error': 'Cart is locked.', 'detail': 'Unlock the cart to clear items.'},
            status=status.HTTP_400_BAD_REQUEST,
        )
    for item in cart.items.all():
        _release_replacement_cart_item_barcode(item, request, context='replacement_cart_clear')
    cart.items.all().delete()
    return Response(_serialize_replacement_cart(cart, user=request.user))
