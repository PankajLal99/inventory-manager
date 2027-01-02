"""
Finalize draft + invoice_type=pending invoices where every line still has 0 sell price:
set unit_price = purchase_unit_cost + profit (default ₹10), mark barcodes sold (checkout parity),
then move to credit / ledger (same as invoice_mark_credit + pending_cleared_at).

Prefer scoping by store: use --shop-type wholesale (or retail, repair, etc.) so you do not
finalize every store by mistake. After a run, counts by shop for a given day:
  python manage.py report_pending_cleared_credit_by_shop
If retail/repair were finalized by error, revert (no payments) with:
  python manage.py revert_bulk_credit_wrong_shops --username YOUR_USER --dry-run

Examples:
  python manage.py bulk_unpriced_pending_to_credit --dry-run
  python manage.py bulk_unpriced_pending_to_credit --username admin --shop-type wholesale
  python manage.py bulk_unpriced_pending_to_credit --profit 20 --username admin   # override default ₹10

If you already finalized with the wrong --profit (e.g. used 20 but meant 10) on credit invoices,
fix line prices + totals + ledger with:
  python manage.py adjust_credit_invoice_unit_price_delta --invoice-ids ID --from-profit 20 --to-profit 10 --username USER
  # or: --subtract-per-unit 10
"""
from decimal import Decimal, ROUND_HALF_UP

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.db.models import Q

from backend.pos.invoice_credit_service import (
    all_lines_have_resolvable_purchase_cost,
    finalize_invoice_mark_credit_core,
    invoice_has_only_unpriced_positive_lines,
    resolve_item_purchase_unit_cost,
    resolve_item_target_unit_price,
)
from backend.pos.models import Invoice
from backend.platform_admin.management import TenantCommandMixin

User = get_user_model()


class Command(TenantCommandMixin, BaseCommand):
    help = (
        'Find draft pending invoices with items but all sell prices still 0; '
        'set unit price = purchase cost + profit, mark barcodes sold, mark credit + ledger.'
    )

    def add_arguments(self, parser):
        super().add_arguments(parser)
        parser.add_argument(
            '--profit',
            type=str,
            default='10',
            help='Fixed profit per unit (₹) added to purchase cost for unit_price. Default: 10',
        )
        parser.add_argument(
            '--dry-run',
            action='store_true',
            help='List matching invoices and planned prices without saving.',
        )
        parser.add_argument(
            '--username',
            type=str,
            default='',
            help='User for ledger created_by and audit (required unless --dry-run).',
        )
        parser.add_argument(
            '--limit',
            type=int,
            default=0,
            help='Max invoices to process (0 = no limit).',
        )
        parser.add_argument(
            '--invoice-ids',
            type=str,
            default='',
            help='Comma-separated invoice IDs to restrict (must still match other filters).',
        )
        parser.add_argument(
            '--store-id',
            type=int,
            default=0,
            help='Only invoices for this store id (0 = any).',
        )
        parser.add_argument(
            '--shop-type',
            type=str,
            default='',
            choices=['', 'retail', 'wholesale', 'repair', 'warehouse', 'other'],
            help='Filter by store.shop_type (empty = all).',
        )
        parser.add_argument(
            '--include-repair',
            action='store_true',
            help='Include invoices linked to a repair (default: skip repair invoices).',
        )
        parser.add_argument(
            '--use-purchase-selling-price',
            action='store_true',
            help='Keep existing line price or PurchaseItem.selling_price when > 0; otherwise cost + profit.',
        )
        parser.add_argument(
            '--include-paid-pending',
            action='store_true',
            help='Also include invoice_type=pending invoices with status=paid that have 0 payments.',
        )

    def handle(self, *args, **options):
        dry_run: bool = options['dry_run']
        username: str = (options['username'] or '').strip()
        limit: int = options['limit'] or 0
        include_repair: bool = options['include_repair']
        use_purchase_selling_price: bool = options['use_purchase_selling_price']
        include_paid_pending: bool = options['include_paid_pending']

        try:
            profit = Decimal(str(options['profit']))
        except Exception as e:
            raise CommandError(f'Invalid --profit: {e}') from e
        if profit < 0:
            raise CommandError('--profit must be >= 0')

        user = None
        if not dry_run:
            if not username:
                raise CommandError('--username is required unless --dry-run')
            user = User.objects.filter(username=username).first()
            if not user:
                raise CommandError(f'User not found: {username}')

        raw_ids = (options['invoice_ids'] or '').strip()
        id_list = []
        if raw_ids:
            for part in raw_ids.split(','):
                part = part.strip()
                if not part:
                    continue
                try:
                    id_list.append(int(part))
                except ValueError:
                    raise CommandError(f'Invalid invoice id: {part}')

        allowed_statuses = ['draft', 'paid'] if include_paid_pending else ['draft']
        qs = (
            Invoice.objects.filter(status__in=allowed_statuses, invoice_type='pending', is_replacement_return=False)
            .exclude(status='void')
            .exclude(Q(cart__isnull=False) & ~Q(cart__status='completed'))
            .select_related('store', 'customer')
            .prefetch_related('items__product', 'items__barcode__purchase_item')
            .order_by('id')
        )
        if include_paid_pending:
            qs = qs.filter(payments__isnull=True)
        if not include_repair:
            qs = qs.filter(repair__isnull=True).exclude(store__shop_type='repair')
        if id_list:
            qs = qs.filter(pk__in=id_list)
        sid = int(options['store_id'] or 0)
        if sid:
            qs = qs.filter(store_id=sid)
        st = (options['shop_type'] or '').strip()
        if st:
            qs = qs.filter(store__shop_type=st)

        candidates = []
        skipped_missing_price = 0
        for inv in qs:
            if not inv.customer_id:
                continue
            items_list = list(inv.items.all())
            if not items_list:
                continue
            if use_purchase_selling_price:
                if any(it.quantity is None or it.quantity <= 0 for it in items_list):
                    continue
                if any(resolve_item_target_unit_price(it, profit)[0] is None for it in items_list):
                    skipped_missing_price += 1
                    continue
            else:
                if not invoice_has_only_unpriced_positive_lines(inv):
                    continue
                if not all_lines_have_resolvable_purchase_cost(inv):
                    skipped_missing_price += 1
                    continue
            candidates.append(inv)
            if limit and len(candidates) >= limit:
                break

        if not candidates:
            self.stdout.write(self.style.WARNING(f'No matching invoices. (skipped_missing_price={skipped_missing_price})'))
            return

        self.stdout.write(
            self.style.NOTICE(
                f'Found {len(candidates)} invoice(s) (skipped_missing_price={skipped_missing_price}). '
                f'profit=₹{profit}/unit use_purchase_selling_price={use_purchase_selling_price} dry_run={dry_run}\n'
            )
        )

        source_counts = {'line_price': 0, 'purchase_selling_price': 0, 'cost_plus_profit': 0}
        planned_grand_total = Decimal('0.00')

        for inv in candidates:
            lines = []
            inv_planned_total = Decimal('0.00')
            for it in inv.items.select_related('product', 'barcode__purchase_item').all():
                if it.quantity is None or it.quantity <= 0:
                    continue
                if use_purchase_selling_price:
                    sale, src = resolve_item_target_unit_price(it, profit)
                    source_counts[src] = source_counts.get(src, 0) + 1
                else:
                    cost = resolve_item_purchase_unit_cost(it)
                    sale = (cost + profit).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
                    src = 'cost_plus_profit'
                    source_counts[src] += 1
                line_amt = (it.quantity * sale - it.discount_amount + it.tax_amount).quantize(Decimal('0.01'))
                inv_planned_total += line_amt
                lines.append(
                    f"  item {it.id} {getattr(it.product, 'sku', '')} qty={it.quantity} [{src}] -> unit_price={sale}"
                )
            planned_grand_total += inv_planned_total

            if not dry_run or len(candidates) <= 20:
                self.stdout.write(f'Invoice {inv.id} {inv.invoice_number} store={inv.store_id} customer={inv.customer_id} total=₹{inv_planned_total}')
                for L in lines:
                    self.stdout.write(L)

            if dry_run:
                if len(candidates) <= 20:
                    self.stdout.write(self.style.WARNING('  (dry-run: no changes)\n'))
                continue

            try:
                with transaction.atomic():
                    # Do not combine select_related/prefetch with select_for_update on Postgres:
                    # nullable FK joins become outer joins and FOR UPDATE is rejected on them.
                    locked = Invoice.objects.select_for_update().get(pk=inv.pk)
                    allowed_lock_statuses = ('draft', 'paid') if include_paid_pending else ('draft',)
                    if locked.status not in allowed_lock_statuses or locked.invoice_type != 'pending':
                        self.stdout.write(
                            self.style.ERROR(
                                '  skipped: no longer eligible pending under lock '
                                f'(status={locked.status!r}, invoice_type={locked.invoice_type!r}). '
                                'Another user/process may have finalized it, or the row changed after the scan.'
                            )
                        )
                        continue
                    if include_paid_pending and locked.payments.exists():
                        self.stdout.write(self.style.ERROR('  skipped: invoice has payments'))
                        continue
                    locked_items = list(locked.items.select_related('product', 'barcode__purchase_item').all())
                    if use_purchase_selling_price:
                        if any(resolve_item_target_unit_price(it, profit)[0] is None for it in locked_items):
                            self.stdout.write(self.style.ERROR('  skipped: missing selling price and purchase cost'))
                            continue
                    else:
                        if not invoice_has_only_unpriced_positive_lines(locked):
                            self.stdout.write(
                                self.style.ERROR(
                                    '  skipped: lines no longer all unpriced (prices may have been set since scan)'
                                )
                            )
                            continue
                        if not all_lines_have_resolvable_purchase_cost(locked):
                            self.stdout.write(
                                self.style.ERROR('  skipped: purchase cost missing on one or more lines')
                            )
                            continue

                    pre_type = locked.invoice_type
                    pre_stat = locked.status

                    for it in locked_items:
                        if it.quantity is None or it.quantity <= 0:
                            continue
                        if use_purchase_selling_price:
                            sale, _ = resolve_item_target_unit_price(it, profit)
                        else:
                            cost = resolve_item_purchase_unit_cost(it)
                            sale = (cost + profit).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
                        it.manual_unit_price = None
                        it.unit_price = sale
                        it.line_total = (
                            it.quantity * sale - it.discount_amount + it.tax_amount
                        )
                        it.save(
                            update_fields=[
                                'manual_unit_price',
                                'unit_price',
                                'line_total',
                            ]
                        )

                    finalize_invoice_mark_credit_core(
                        locked,
                        user,
                        pre_mark_invoice_type=pre_type,
                        pre_mark_status=pre_stat,
                        request=None,
                        mark_barcodes_sold=True,
                    )
                self.stdout.write(self.style.SUCCESS(f'  OK -> credit, ledger, pending_cleared_at\n'))
            except Exception as e:
                self.stdout.write(self.style.ERROR(f'  FAILED: {e}'))

        if dry_run:
            self.stdout.write(
                self.style.SUCCESS(
                    f'\nDRY-RUN SUMMARY: invoices={len(candidates)}, skipped_missing_price={skipped_missing_price}, '
                    f'planned_total=₹{planned_grand_total}, line_sources={source_counts}'
                )
            )
