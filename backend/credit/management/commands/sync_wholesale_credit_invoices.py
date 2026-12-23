from datetime import timedelta

from django.core.management.base import BaseCommand
from django.utils import timezone

from backend.credit.customer_sync import link_heart_credit_customers
from backend.credit.ledger_sync import (
    WHOLESALE_CREDIT_LEDGER_SYNC_USERNAMES,
    sync_wholesale_pos_credit_invoice,
)
from backend.credit.models import CreditLedgerEntry
from backend.pos.models import Invoice


class Command(BaseCommand):
    help = 'Link heart-marked customers and sync wholesale/wholesale1/wholesale2 POS credit invoices.'

    def add_arguments(self, parser):
        parser.add_argument(
            '--days',
            type=int,
            default=7,
            help='How many recent days of invoices to scan (default: 7; 0 = all).',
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

        qs = Invoice.objects.select_related('created_by', 'customer').filter(
            status='credit',
            invoice_type='credit',
            customer__isnull=False,
            created_by__username__in=WHOLESALE_CREDIT_LEDGER_SYNC_USERNAMES,
        ).order_by('created_at', 'id')

        if invoice_number:
            qs = qs.filter(invoice_number=invoice_number)
        elif days > 0:
            cutoff = timezone.now() - timedelta(days=days)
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
