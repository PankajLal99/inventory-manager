"""Nightly 11:45 PM IST WABA job:
1. Auto-pending: convert unattended zero-rate POS carts (customer + items, no rates) to pending
   invoices and dispatch quantity-only PNG(s) to global `mt_group` (skipping already-sent).
2. Auto-ledger: render and dispatch Credit Ledger PNG(s) with a short balance caption to every
   customer who had credit bills today.
"""

from __future__ import annotations

from datetime import datetime, time, timedelta
from decimal import Decimal

from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone

from backend.credit.models import CreditCustomer, CreditInvoice, CreditPayment
from backend.pos.models import Cart, Invoice, InvoiceItem
from backend.waba.models import WABAConfig, WABADispatchLog
from backend.waba.renderer import render_credit_ledger_pngs, render_pos_invoice_pngs
from backend.waba.services import (
    dispatch_credit_ledger_images,
    dispatch_pos_pending_images,
    normalize_indian_phone,
)
from backend.platform_admin.management import TenantCommandMixin


WHOLESALE_PENDING_USERNAMES = {'wholesale', 'wholesale1', 'wholesale2'}


def _is_wholesale_pending_creator(user) -> bool:
    if not user:
        return False
    return (getattr(user, 'username', '') or '').strip().lower() in WHOLESALE_PENDING_USERNAMES


def _day_bounds(target_date):
    tz = timezone.get_current_timezone()
    start = timezone.make_aware(datetime.combine(target_date, time.min), tz)
    end = timezone.make_aware(datetime.combine(target_date, time.max), tz)
    return start, end


def _convert_unattended_cart_to_pending(cart: Cart) -> Invoice | None:
    items = list(cart.items.select_related('product', 'variant').all())
    if not items or not cart.customer_id:
        return None
    # Only convert when no rates have been applied to the cart items
    if any(Decimal(str(it.unit_price or 0)) > 0 or Decimal(str(it.manual_unit_price or 0)) > 0 for it in items):
        return None

    with transaction.atomic():
        inv_num = f'PND-{timezone.localtime().strftime("%Y%m%d")}-{cart.id}'
        if Invoice.objects.filter(invoice_number=inv_num).exists():
            inv_num = f'{inv_num}-{int(timezone.now().timestamp())}'
        invoice = Invoice.objects.create(
            invoice_number=inv_num,
            cart=cart,
            store=cart.store,
            customer=cart.customer,
            status='draft',
            invoice_type='pending',
            subtotal=Decimal('0.00'),
            total=Decimal('0.00'),
            due_amount=Decimal('0.00'),
            created_by=cart.created_by,
        )
        for it in items:
            InvoiceItem.objects.create(
                invoice=invoice,
                product=it.product,
                variant=it.variant,
                quantity=it.quantity,
                unit_price=Decimal('0.00'),
                line_total=Decimal('0.00'),
                scanned_at=it.scanned_at,
            )
        cart.status = 'completed'
        cart.invoice_type = 'pending'
        cart.locked = True
        cart.save(update_fields=['status', 'invoice_type', 'locked', 'updated_at'])
        return invoice


def _resolve_credit_customer(party_customer) -> CreditCustomer | None:
    cc = CreditCustomer.objects.filter(linked_customer=party_customer).first()
    if cc:
        return cc
    phone = normalize_indian_phone(getattr(party_customer, 'phone', None))
    if phone:
        cc = CreditCustomer.objects.filter(phone__endswith=phone).first()
        if cc:
            return cc
    if getattr(party_customer, 'name', None):
        return CreditCustomer.objects.filter(name__iexact=party_customer.name.strip()).first()
    return None


class Command(TenantCommandMixin, BaseCommand):
    help = 'Run nightly 11:45 PM auto-pending (mt_group) and auto-ledger (credit_invoice) WhatsApp dispatches.'

    def add_arguments(self, parser):
        super().add_arguments(parser)
        parser.add_argument('--dry-run', action='store_true', help='Do not send messages via IntraFlow')
        parser.add_argument('--date', type=str, default='', help='Target date YYYY-MM-DD (default: today IST)')

    def handle(self, *args, **options):
        dry_run = bool(options.get('dry_run'))
        cfg = WABAConfig.get_manish_traders_config()
        if not cfg.is_enabled:
            self.stdout.write(self.style.WARNING('Nightly WABA jobs skipped: WABA Config is disabled.'))
            return
        rules = cfg.rules or {}
        allowed_pending_users = {
            str(u).strip().lower()
            for u in (rules.get('pending_wholesale_usernames') or WHOLESALE_PENDING_USERNAMES)
        }
        pending_wholesale_only = bool(rules.get('pending_wholesale_only', True))
        run_auto_pending = bool(rules.get('nightly_auto_pending', True))
        run_auto_ledger = bool(rules.get('nightly_auto_ledger', True))

        raw_date = (options.get('date') or '').strip()
        target_date = datetime.strptime(raw_date, '%Y-%m-%d').date() if raw_date else timezone.localdate()
        start_dt, end_dt = _day_bounds(target_date)
        date_str = target_date.isoformat()

        # 1. Convert unattended zero-rate carts from target_date into pending invoices (wholesale/wholesale2 only)
        converted = 0
        if run_auto_pending:
            carts = (
                Cart.objects.filter(
                    status__in=['active', 'held'],
                    customer__isnull=False,
                    created_at__range=(start_dt, end_dt),
                )
                .select_related('created_by')
                .prefetch_related('items')
            )
            for cart in carts:
                uname = (getattr(cart.created_by, 'username', '') or '').strip().lower()
                if pending_wholesale_only and uname not in allowed_pending_users:
                    continue
                items = list(cart.items.all())
                if not items or any(Decimal(str(it.unit_price or 0)) > 0 or Decimal(str(it.manual_unit_price or 0)) > 0 for it in items):
                    continue
                if dry_run:
                    converted += 1
                elif _convert_unattended_cart_to_pending(cart):
                    converted += 1

        # 2. Dispatch quantity-only PNGs for today's pending invoices not yet sent to mt_group (wholesale/wholesale2 only)
        pending_sent = 0
        if run_auto_pending:
            pending_invoices = (
                Invoice.objects.filter(invoice_type='pending', created_at__range=(start_dt, end_dt))
                .exclude(status='void')
                .select_related('customer', 'store', 'created_by')
                .prefetch_related('items__product__brand')
            )
            for inv in pending_invoices:
                uname = (getattr(inv.created_by, 'username', '') or '').strip().lower()
                if pending_wholesale_only and uname not in allowed_pending_users:
                    continue
                already_sent = WABADispatchLog.objects.filter(
                    event_type=WABADispatchLog.EVENT_POS_PENDING,
                    dedupe_key__startswith=f'pospending:{inv.id}:{date_str}:',
                    status__in=['sent', 'simulated', 'queued', 'queued_intraflow'],
                ).exists()
                if already_sent:
                    continue
                pages = render_pos_invoice_pngs(inv, quantity_only=True)
                logs = dispatch_pos_pending_images(inv, pages=pages, dry_run=dry_run, force=False, bypass_rate_cap=True)
                if logs:
                    pending_sent += 1

        # 3. Auto-ledger for all customers who had credit bills today
        ledger_sent = 0
        if run_auto_ledger:
            party_customers: dict[int, object] = {}
            for inv in (
                Invoice.objects.filter(created_at__range=(start_dt, end_dt))
                .filter(invoice_type='credit')
                .exclude(status='void')
                .select_related('customer')
            ):
                if inv.customer_id:
                    party_customers[inv.customer_id] = inv.customer

            credit_customers: dict[int, CreditCustomer] = {}
            for cc_id, party_cust in party_customers.items():
                cc = _resolve_credit_customer(party_cust)
                if cc:
                    credit_customers[cc.id] = cc

            for cinv in CreditInvoice.objects.filter(created_at__range=(start_dt, end_dt)).exclude(status='void').select_related('customer'):
                if cinv.customer_id:
                    credit_customers[cinv.customer_id] = cinv.customer

            for cpay in CreditPayment.objects.filter(created_at__range=(start_dt, end_dt)).select_related('customer'):
                if cpay.customer_id:
                    credit_customers[cpay.customer_id] = cpay.customer

            nightly_cutoff = end_dt - timedelta(hours=1)
            for cc in credit_customers.values():
                already_sent_nightly = WABADispatchLog.objects.filter(
                    event_type='credit_ledger_image',
                    dedupe_key__startswith=f'credledger:{cc.id}:{date_str}:',
                    created_at__gte=nightly_cutoff,
                    status__in=['sent', 'simulated', 'queued', 'queued_intraflow'],
                ).exists()
                if already_sent_nightly:
                    continue
                pages = render_credit_ledger_pngs(cc, only_last_page=True)
                logs = dispatch_credit_ledger_images(
                    cc,
                    pages=pages,
                    dry_run=dry_run,
                    force=True,
                    bypass_rate_cap=True,
                )
                if logs:
                    ledger_sent += 1

        synced = {}
        if not dry_run and (pending_sent > 0 or ledger_sent > 0):
            import time
            from backend.waba.services import sync_intraflow_delivery_statuses

            time.sleep(5)
            try:
                synced = sync_intraflow_delivery_statuses(max_age_seconds=0)
            except Exception:
                synced = {}

        self.stdout.write(
            self.style.SUCCESS(
                f'Nightly WABA jobs ({date_str}, dry_run={dry_run}): '
                f'converted_carts={converted}, pending_sent={pending_sent}, ledgers_sent={ledger_sent}, '
                f'synced={synced}'
            )
        )
