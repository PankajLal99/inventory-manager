from django.core.management.base import BaseCommand

from backend.credit.ledger_sync import sync_internal_ledger_entry_to_credit
from backend.parties.models import InternalLedgerEntry
from backend.platform_admin.management import TenantCommandMixin


class Command(TenantCommandMixin, BaseCommand):
    help = 'Backfill Shop Boys (InternalLedgerEntry) rows into CreditLedgerEntry without double-counting.'

    def add_arguments(self, parser):
        super().add_arguments(parser)
        parser.add_argument('--customer-id', type=int, default=None, help='Only sync for a specific Party Customer ID')
        parser.add_argument('--dry-run', action='store_true', help='Show count without modifying DB')

    def handle(self, *args, **options):
        customer_id = options.get('customer_id')
        dry_run = bool(options.get('dry_run'))

        qs = (
            InternalLedgerEntry.objects.select_related('customer', 'customer__customer_group', 'created_by')
            .filter(customer__isnull=False)
            .exclude(description__iregex=r'\((cash|upi|mix|mixed)\)')
            .order_by('created_at', 'id')
        )
        if customer_id:
            qs = qs.filter(customer_id=customer_id)

        entries = list(qs)
        self.stdout.write(f'Found {len(entries)} InternalLedgerEntry row(s).')
        if dry_run:
            return

        for entry in entries:
            sync_internal_ledger_entry_to_credit(entry, skip_waba_notify=True)

        self.stdout.write(self.style.SUCCESS(f'Done. Processed {len(entries)} InternalLedgerEntry row(s).'))
