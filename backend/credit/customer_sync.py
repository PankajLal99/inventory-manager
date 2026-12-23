"""Keep linked CreditCustomer profile fields in sync with parties.Customer."""
from django.utils import timezone

from backend.parties.models import Customer

from .models import CreditCustomer


def sync_linked_credit_customers_from_party(party: Customer) -> int:
    """
    Push name / contact / group / active status from a parties.Customer to every
    CreditCustomer linked via linked_customer. Returns number of rows updated.
    """
    if not party or not party.pk:
        return 0

    return CreditCustomer.objects.filter(linked_customer_id=party.pk).update(
        name=party.name,
        phone=party.phone,
        email=party.email or '',
        address=party.address or '',
        customer_group_id=party.customer_group_id,
        is_active=party.is_active,
        updated_at=timezone.now(),
    )


def link_heart_credit_customers(*, dry_run: bool = False) -> dict:
    """
    Ensure every heart-marked parties.Customer is linked to a CreditCustomer, and
    link any unlinked heart-marked CreditCustomer to a unique matching parties.Customer
    by normalized phone or name.
    """
    from .views import (
        CREDIT_ELIGIBLE_NAME_MARKER,
        _normalize_credit_match_name,
        _normalize_credit_match_phone,
        ensure_credit_customer,
    )

    stats = {'linked_existing': 0, 'created': 0, 'already_linked': 0, 'actions': []}

    # 1. Link / create CreditCustomer for all active heart-marked parties.Customer rows
    heart_parties = list(
        Customer.objects.filter(is_active=True, name__contains=CREDIT_ELIGIBLE_NAME_MARKER).order_by('id')
    )
    for party in heart_parties:
        if CreditCustomer.objects.filter(linked_customer_id=party.pk).exists():
            stats['already_linked'] += 1
            continue
        if dry_run:
            stats['actions'].append(f'Would link/create CreditCustomer for party #{party.pk} ({party.name})')
            continue
        before_count = CreditCustomer.objects.count()
        cc = ensure_credit_customer(parties_customer_id=party.pk)
        if CreditCustomer.objects.count() > before_count:
            stats['created'] += 1
            stats['actions'].append(f'Created CreditCustomer #{cc.pk} ({cc.name}) -> party #{party.pk}')
        else:
            stats['linked_existing'] += 1
            stats['actions'].append(f'Linked CreditCustomer #{cc.pk} ({cc.name}) -> party #{party.pk}')

    # 2. Link any remaining unlinked heart-marked CreditCustomers to unique matching parties.Customer
    active_parties = list(Customer.objects.filter(is_active=True).order_by('id'))
    parties_by_phone = {}
    parties_by_name = {}
    for p in active_parties:
        np = _normalize_credit_match_phone(p.phone)
        if np:
            parties_by_phone.setdefault(np, []).append(p)
        nn = _normalize_credit_match_name(p.name)
        if nn:
            parties_by_name.setdefault(nn, []).append(p)

    unlinked_heart_cc = CreditCustomer.objects.filter(
        is_active=True,
        linked_customer__isnull=True,
        name__contains=CREDIT_ELIGIBLE_NAME_MARKER,
    ).order_by('id')

    for cc in unlinked_heart_cc:
        matched_party = None
        np = _normalize_credit_match_phone(cc.phone)
        if np and len(parties_by_phone.get(np, [])) == 1:
            matched_party = parties_by_phone[np][0]
        else:
            nn = _normalize_credit_match_name(cc.name)
            if nn and len(parties_by_name.get(nn, [])) == 1:
                matched_party = parties_by_name[nn][0]
        if not matched_party:
            continue
        if dry_run:
            stats['actions'].append(
                f'Would link CreditCustomer #{cc.pk} ({cc.name}) -> party #{matched_party.pk} ({matched_party.name})'
            )
            continue
        cc.linked_customer = matched_party
        cc.save(update_fields=['linked_customer', 'updated_at'])
        stats['linked_existing'] += 1
        stats['actions'].append(
            f'Linked CreditCustomer #{cc.pk} ({cc.name}) -> party #{matched_party.pk} ({matched_party.name})'
        )

    return stats
