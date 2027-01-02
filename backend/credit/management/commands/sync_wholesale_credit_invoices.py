from datetime import datetime, timedelta

from django.core.management.base import BaseCommand
from django.utils import timezone

from backend.credit.customer_sync import link_heart_credit_customers
from backend.credit.ledger_sync import (
    get_credit_ledger_sync_config,
    get_effective_sync_start_date,
    sync_wholesale_pos_credit_invoice,
    unsync_wholesale_pos_credit_invoice,
)
from backend.credit.models import CreditLedgerEntry
from backend.pos.models import Invoice
from backend.platform_admin.management import TenantCommandMixin


class Command(TenantCommandMixin, BaseCommand):
    help = 'Link heart-marked customers and sync wholesale/wholesale1/wholesale2 POS credit invoices.'

    def add_arguments(self, parser):
        super().add_arguments(parser)
        parser.add_argument(
            '--days',
            type=int,
            default=0,
            help='How many recent days back from today to scan (default: 0 = today only).',
        )
        parser.add_argument(
            '--invoice-number',
            type=str,
            default='',
            help='Sync a specific invoice number.',
        )
        parser.add_argument(
            '--skip-link-customers',
            action='store_true',
            help='Skip bulk linking of heart-marked customers.',
        )
        parser.add_argument(
            '--dry-run',
            action='store_true',
            help='List matching customers and invoices without writing changes.',
        )

    def handle(self, *args, **options):
        days = options['days']
        invoice_number = (options['invoice_number'] or '').strip()
        skip_link = options['skip_link_customers']
        dry_run = options['dry_run']

        if not skip_link:
            link_stats = link_heart_credit_customers(dry_run=dry_run)
            self.stdout.write(
                f"Heart customer link: linked_existing={link_stats['linked_existing']}, "
                f"created={link_stats['created']}, already_linked={link_stats['already_linked']}"
            )
            for msg in link_stats['actions']:
                self.stdout.write(f'  {msg}')

        sync_cfg = get_credit_ledger_sync_config()
        if not sync_cfg['enabled']:
            self.stdout.write(self.style.WARNING('Credit ledger sync is disabled in WABA Config.'))
            return
        cfg_start_date = sync_cfg['start_date']

        # Remove any synced entries whose POS invoice is before its effective start date
        stale_entries = list(
            CreditLedgerEntry.objects.filter(source_pos_invoice__isnull=False)
            .select_related('source_pos_invoice', 'source_pos_invoice__created_by', 'customer')
            .order_by('id')
        )
        pruned = 0
        for stale in stale_entries:
            inv = stale.source_pos_invoice
            uname = getattr(getattr(inv, 'created_by', None), 'username', '') if inv else ''
            eff_start = get_effective_sync_start_date(sync_cfg, uname)
            if inv and inv.created_at and timezone.localtime(inv.created_at).date() < eff_start:
                if dry_run:
                    self.stdout.write(
                        f'  WOULD PRUNE pre-{eff_start} entry: '
                        f'{inv.invoice_number} ({inv.created_at}) from CreditCustomer #{stale.customer_id} ({stale.customer.name})'
                    )
                else:
                    unsync_wholesale_pos_credit_invoice(inv.pk)
                    pruned += 1
                    self.stdout.write(
                        f'  Pruned pre-{eff_start} entry: '
                        f'{inv.invoice_number} from CreditCustomer #{stale.customer_id} ({stale.customer.name})'
                    )

        qs = Invoice.objects.select_related('created_by', 'customer').filter(
            status='credit',
            invoice_type='credit',
            customer__isnull=False,
        ).order_by('created_at', 'id')
        if not sync_cfg['all_users']:
            qs = qs.filter(created_by__username__in=sync_cfg['usernames'])

        if invoice_number:
            qs = qs.filter(invoice_number=invoice_number)
        else:
            start_date = max(
                timezone.localdate() - timedelta(days=max(days, 0)),
                cfg_start_date,
            )
            cutoff = timezone.make_aware(
                datetime.combine(start_date, datetime.min.time()),
                timezone.get_current_timezone(),
            )
            qs = qs.filter(created_at__gte=cutoff)

        invoices = list(qs)
        self.stdout.write(f'Found {len(invoices)} wholesale credit invoice(s).')

        synced = 0
        for inv in invoices:
            already = CreditLedgerEntry.objects.filter(source_pos_invoice=inv).first()
            if dry_run:
                status_str = f'synced -> customer #{already.customer_id}' if already else 'NOT synced'
                self.stdout.write(
                    f'  {inv.invoice_number} | by={inv.created_by.username} | '
                    f'party={inv.customer.name} (#{inv.customer_id}) | total={inv.total} | {status_str}'
                )
                continue
            sync_wholesale_pos_credit_invoice(inv, user=inv.created_by)
            entry = CreditLedgerEntry.objects.filter(source_pos_invoice=inv).select_related('customer').first()
            if entry:
                synced += 1
                self.stdout.write(
                    f'  Synced {inv.invoice_number} ({inv.total}) -> '
                    f'CreditCustomer #{entry.customer_id} ({entry.customer.name})'
                )

        if not dry_run:
            self.stdout.write(self.style.SUCCESS(f'Done. Synced {synced} invoice(s).'))
