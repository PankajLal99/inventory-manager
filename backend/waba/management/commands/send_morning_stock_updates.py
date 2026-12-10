import json
from django.core.management.base import BaseCommand
from backend.waba.services import build_and_dispatch_stock_updates


class Command(BaseCommand):
    help = 'Dispatch 10:00 AM daily stock updates to WABAGroups linked to Categories and Brands'

    def add_arguments(self, parser):
        parser.add_argument('--dry-run', action='store_true', default=False)
        parser.add_argument('--force', action='store_true', default=False)

    def handle(self, *args, **options):
        results = build_and_dispatch_stock_updates(
            only_due_morning=not options['force'],
            dry_run=options['dry_run'],
            force=options['force'],
        )
        self.stdout.write(self.style.SUCCESS(json.dumps({'count': len(results), 'results': results}, indent=2)))
