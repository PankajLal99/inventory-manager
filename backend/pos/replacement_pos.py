"""
Replacement POS: lookup sold lines by barcode / short code / sold_barcode_value snapshot,
and create replacement-return invoices (`Invoice.is_replacement_return`).

Endpoints mounted at `pos/replacement-pos/lookup/` and `pos/replacement-pos/create/` (see urls).
"""
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from datetime import datetime, time
import uuid

from django.db import transaction
from django.db.models import Q
from django.shortcuts import get_object_or_404
from django.utils import timezone

from rest_framework import status
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from backend.catalog.barcode_cache import invalidate_barcode_cache
from backend.catalog.barcode_resolution import single_barcode_for_untracked_product
from backend.catalog.models import DefectiveProductItem
from backend.core.utils import create_audit_log
from backend.inventory.models import Stock
from backend.locations.models import Store
from backend.parties.internal_ledger_utils import create_internal_ledger_entry_if_mtshop
from backend.parties.models import Customer, LedgerEntry

from .models import Invoice, InvoiceItem, Payment
from .serializers import InvoiceSerializer
from .sold_price_utils import effective_sold_unit_price
from .views import resolve_invoice_item_barcode, update_invoice_totals, validate_barcode_for_replacement


RETURN_TAGS = frozenset({'returned', 'unknown', 'defective'})
ELIGIBLE_ORIGINAL_INV_STATUSES = frozenset({'paid', 'partial', 'credit'})
AMBI_MATCH_CAP = 25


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
        ok, msg = validate_barcode_for_replacement(barcode_obj)
        return (True, None) if ok else (False, msg or 'Barcode not eligible for return')

    pb = single_barcode_for_untracked_product(product)
    if pb:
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
            ok, msg = validate_barcode_for_replacement(barcode_obj)
            if not ok:
                raise ValueError(msg or 'Barcode became ineligible.')

        product = item.product
        if product and product.track_inventory and not barcode_obj:
            pname = product.name if product else 'item'
            raise ValueError(f'Cannot finalize: barcode missing on original line ({pname}).')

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
    first_err = None
    for inv_item in candidates:
        ok, msg = _validate_lookup_eligibility(inv_item)
        if ok:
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
        acc_dec = _parse_decimal(acc, 'accepted_return_price')
        if acc_dec <= Decimal('0'):
            raise ValueError('accepted_return_price must be greater than zero.')

        if oid_int in seen_ids:
            raise ValueError('Duplicate original_invoice_item_id in request.')
        seen_ids.add(oid_int)

        parsed_lines.append(
            {'original_invoice_item_id': oid_int, 'return_tag': tag, 'accepted_return_price': acc_dec}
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
    source_summaries = []
    customer_ids_seen = set()
    for oid in line_ids_requested:
        o_item = by_pk[oid]
        inv = o_item.invoice
        if inv.status not in ELIGIBLE_ORIGINAL_INV_STATUSES:
            raise ValueError(f'Original invoice line {oid} is not on a finalized sale.')
        store_ids.add(inv.store_id)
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
        raise ValueError('Original sales span multiple stores.')

    inferred_store_id = next(iter(store_ids))
    store_obj = Store.objects.filter(pk=inferred_store_id).first()
    if not store_obj:
        raise ValueError('Original store missing.')

    store_param = request.data.get('store')
    if store_param not in (None, ''):
        try:
            if int(store_param) != inferred_store_id:
                raise ValueError('store must match the store of all original sale lines.')
        except (TypeError, ValueError):
            raise ValueError('store must be an integer.')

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

    for pd in parsed_lines:
        oid = pd['original_invoice_item_id']
        orig = by_pk[oid]
        qty = orig.quantity

        ceil_u = effective_sold_unit_price(orig)
        ceil_u_q = ceil_u.quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)

        accepted = pd['accepted_return_price']
        accepted_q = accepted.quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)

        if accepted_q > ceil_u_q:
            raise ValueError(
                'Accepted price cannot exceed original sold unit price for each line.'
            )

        tag = pd['return_tag']
        cust_name_snap = ''
        if orig.invoice and orig.invoice.customer:
            cust_name_snap = orig.invoice.customer.name or ''

        line_total = (qty * accepted).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)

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
            purchase_price=orig.purchase_price,
            replaced_quantity=Decimal('0.000'),
            original_invoice=orig.invoice,
            original_invoice_item=orig,
            replacement_return_tag=tag,
            accepted_return_price=accepted_q,
            original_sold_unit_price=ceil_u_q,
            original_sold_line_total=orig.line_total,
            original_invoice_number=(orig.invoice.invoice_number if orig.invoice else ''),
            original_customer_name=cust_name_snap[:200],
        )
    invoice.refresh_from_db()
    update_invoice_totals(invoice)
    invoice.refresh_from_db()

    if mode == 'instant':
        st_use = settlement_type if settlement_type in ('cash', 'upi', 'mixed', 'credit') else 'cash'
        _apply_replacement_pos_checkout(
            invoice, request, st_use,
            cash_amount=cash_amt_req,
            upi_amount=upi_amt_req,
            replacement_effective_at=replacement_effective_at,
        )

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
    return Response(InvoiceSerializer(invoice).data, status=status.HTTP_201_CREATED)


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
        data = InvoiceSerializer(invoice).data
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
    return Response(InvoiceSerializer(invoice).data, status=status.HTTP_200_OK)


def rollback_replacement_invoice_on_delete(invoice, request, *, restore_stock: bool = True):
    """
    Validate and roll back a replacement-return invoice before deletion.
    - Draft replacements had no stock/barcode/ledger impact, so nothing to roll back.
    - Finalized replacements verify that no returned barcode was resold, put in-cart,
      or moved out as defective; then subtract added stock (for non-defective lines)
      and restore barcode.tag back to 'sold'.
    """
    if invoice.status == 'draft' or (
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
