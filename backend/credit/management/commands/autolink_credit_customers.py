import re
from difflib import SequenceMatcher

from django.core.management.base import BaseCommand

from backend.credit.models import CreditCustomer
from backend.credit.views import CREDIT_ELIGIBLE_NAME_MARKER, _normalize_credit_match_phone
from backend.parties.models import Customer
from backend.platform_admin.management import TenantCommandMixin


def _clean_name_for_match(value: str | None) -> str:
    if not value:
        return ''
    s = (
        str(value)
        .replace(CREDIT_ELIGIBLE_NAME_MARKER, ' ')
        .replace('\ufe0f', ' ')
        .lower()
    )
    s = re.sub(r'[^a-z0-9\s]', ' ', s)
    s = re.sub(r'\s+', ' ', s).strip()
    return s


class Command(TenantCommandMixin, BaseCommand):
    help = 'Auto-link unlinked CreditCustomers to parties.Customer by phone, normalized name, or spelling similarity.'

    def add_arguments(self, parser):
        super().add_arguments(parser)
        parser.add_argument(
            '--threshold',
            type=float,
            default=0.88,
            help='Minimum spelling similarity ratio (0-1) for fuzzy name matching (default: 0.88; 1.0 disables fuzzy).',
        )
        parser.add_argument(
            '--dry-run',
            action='store_true',
            help='Preview links without saving to the database.',
        )

    def handle(self, *args, **options):
        threshold = float(options['threshold'])
        dry_run = bool(options['dry_run'])

        already_linked_party_ids = set(
            CreditCustomer.objects.filter(is_active=True, linked_customer__isnull=False)
            .values_list('linked_customer_id', flat=True)
        )
        available_parties = list(
            Customer.objects.filter(is_active=True)
            .exclude(pk__in=already_linked_party_ids)
            .order_by('id')
        )
        unlinked_ccs = list(
            CreditCustomer.objects.filter(is_active=True, linked_customer__isnull=True)
            .order_by('id')
        )

        self.stdout.write(
            f'Unlinked CreditCustomers: {len(unlinked_ccs)} | Available POS Customers: {len(available_parties)}'
        )

        parties_by_phone: dict[str, list[Customer]] = {}
        parties_by_name: dict[str, list[Customer]] = {}
        party_clean_names: dict[int, str] = {}
        for p in available_parties:
            np = _normalize_credit_match_phone(p.phone)
            if np:
                parties_by_phone.setdefault(np, []).append(p)
            cn = _clean_name_for_match(p.name)
            if cn:
                party_clean_names[p.id] = cn
                parties_by_name.setdefault(cn, []).append(p)

        used_party_ids: set[int] = set()
        linked_phone = 0
        linked_exact = 0
        linked_fuzzy = 0
        remaining_ccs: list[CreditCustomer] = []

        # Pass 1: exact phone or exact normalized name
        for cc in unlinked_ccs:
            matched: Customer | None = None
            reason = ''

            np = _normalize_credit_match_phone(cc.phone)
            if np:
                cands = [p for p in parties_by_phone.get(np, []) if p.id not in used_party_ids]
                if len(cands) == 1:
                    matched = cands[0]
                    reason = 'phone'
                    linked_phone += 1

            if matched is None:
                cn = _clean_name_for_match(cc.name)
                if cn:
                    cands = [p for p in parties_by_name.get(cn, []) if p.id not in used_party_ids]
                    if len(cands) == 1:
                        matched = cands[0]
                        reason = 'exact_name'
                        linked_exact += 1

            if matched is not None:
                used_party_ids.add(matched.id)
                self._apply_link(cc, matched, reason, dry_run)
            else:
                remaining_ccs.append(cc)

        # Pass 2: spelling similarity on remaining unlinked CreditCustomers
        if threshold < 1.0:
            for cc in remaining_ccs:
                cn = _clean_name_for_match(cc.name)
                if len(cn) < 3:
                    continue
                scored: list[tuple[float, Customer]] = []
                for p in available_parties:
                    if p.id in used_party_ids:
                        continue
                    pn = party_clean_names.get(p.id, '')
                    if len(pn) < 3:
                        continue
                    ratio = SequenceMatcher(None, cn, pn).ratio()
                    if ratio >= threshold:
                        scored.append((ratio, p))
                if not scored:
                    continue
                scored.sort(key=lambda x: x[0], reverse=True)
                best_ratio, best_party = scored[0]
                if len(scored) > 1 and (best_ratio - scored[1][0]) < 0.03:
                    # Ambiguous tie between two candidates
                    continue
                used_party_ids.add(best_party.id)
                linked_fuzzy += 1
                self._apply_link(cc, best_party, f'spelling {best_ratio:.0%}', dry_run)

        total = linked_phone + linked_exact + linked_fuzzy
        verb = 'Would link' if dry_run else 'Linked'
        self.stdout.write(
            self.style.SUCCESS(
                f'{verb} {total} customer(s): phone={linked_phone}, exact_name={linked_exact}, spelling={linked_fuzzy}.'
            )
        )

    def _apply_link(self, cc: CreditCustomer, party: Customer, reason: str, dry_run: bool) -> None:
        prefix = 'WOULD LINK' if dry_run else 'LINKED'
        self.stdout.write(
            f'  [{prefix}] ({reason}) CreditCustomer #{cc.id} "{cc.name}" <-> POS #{party.id} "{party.name}"'
        )
        if not dry_run:
            cc.linked_customer = party
            cc.save(update_fields=['linked_customer', 'updated_at'])
