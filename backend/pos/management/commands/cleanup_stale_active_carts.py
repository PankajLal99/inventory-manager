"""
Safely clean up stale/abandoned active POS carts (non-EDIT carts) using discard_cart_safely().

Default mode is --dry-run so nothing is deleted unless --apply is passed.

Examples:
  python manage.py cleanup_stale_active_carts
  python manage.py cleanup_stale_active_carts --days 7 --empty-only --apply
  python manage.py cleanup_stale_active_carts --days 14 --apply
"""
from datetime import timedelta

from django.core.management.base import BaseCommand
from django.utils import timezone

from backend.pos.cart_discard import discard_cart_safely
from backend.pos.models import Cart
from backend.platform_admin.management import TenantCommandMixin


class Command(TenantCommandMixin, BaseCommand):
    help = 'List or safely discard stale active/held non-EDIT POS carts.'

    def add_arguments(self, parser):
        super().add_arguments(parser)
        parser.add_argument(
            '--days',
            type=int,
            default=7,
            help='Only target carts older than this many days (default: 7).',
        )
        parser.add_argument(
            '--empty-only',
            action='store_true',
            help='Only target active carts with 0 items.',
        )
        parser.add_argument(
            '--apply',
            action='store_true',
            help='Actually discard matching carts (without this flag, runs dry-run).',
        )

    def handle(self, *args, **options):
        days = max(1, int(options['days'] or 7))
        empty_only = bool(options['empty_only'])
        apply_changes = bool(options['apply'])
        cutoff = timezone.now() - timedelta(days=days)

        qs = (
            Cart.objects.filter(status__in=['active', 'held'], created_at__lt=cutoff)
            .exclude(cart_number__istartswith='EDIT-')
            .order_by('created_at', 'id')
        )
        if empty_only:
            qs = qs.filter(items__isnull=True)

        carts = list(qs.distinct())
        self.stdout.write(
            f'Found {len(carts)} stale cart(s) (days>{days}, empty_only={empty_only}, apply={apply_changes})'
        )
        discarded = 0
        skipped = 0
        for cart in carts:
            item_count = cart.items.count()
            if not apply_changes:
                self.stdout.write(
                    f'  [DRY-RUN] Cart {cart.id} {cart.cart_number} status={cart.status} items={item_count} created={cart.created_at.date()}'
                )
                continue
            try:
                discard_cart_safely(cart, user=None, reason='stale_active_cart_cleanup')
                discarded += 1
                self.stdout.write(
                    self.style.SUCCESS(f'  Discarded Cart {cart.id} {cart.cart_number} (items={item_count})')
                )
            except Exception as exc:
                skipped += 1
                self.stdout.write(
                    self.style.WARNING(f'  Skipped Cart {cart.id} {cart.cart_number}: {exc}')
                )

        if apply_changes:
            self.stdout.write(self.style.SUCCESS(f'Done: discarded={discarded}, skipped={skipped}'))
