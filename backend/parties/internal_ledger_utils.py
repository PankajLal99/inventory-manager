"""
Helpers to mirror main ledger activity into the internal (Shop Boys) ledger
when the customer name contains "MT SHOP". Used from invoice creation, edit,
repair invoices, payments, returns, etc. in POS.
"""
import re

from django.utils import timezone

# Must match INTERNAL_LEDGER_NAME_CONTAINS in parties/views.py
INTERNAL_LEDGER_NAME_CONTAINS = 'MT SHOP'
_NON_CREDIT_DESCRIPTION_RE = re.compile(r'\((?:cash|upi|mix|mixed|pending|settlement)\b', re.I)
_NON_CREDIT_INVOICE_TYPES = frozenset({'cash', 'upi', 'mix', 'mixed', 'pending'})

_INVOICE_NUMBER_PATTERNS = (
    re.compile(r'(?:Credit\s+)?Invoice\s+(\S+)', re.I),
    re.compile(r'Payment(?:\s+adjustment)?\s+for\s+Invoice\s+(\S+)', re.I),
    re.compile(r'Credit note\s+\S+\s+for replacement of items from Invoice\s+(\S+)', re.I),
    re.compile(r'Refund for returned items from Invoice\s+(\S+)', re.I),
    re.compile(r'Replacement adjustment for Invoice\s+(\S+)', re.I),
    re.compile(r'Replacement POS return\s+(\S+)', re.I),
)


def _invoice_from_description(description):
    """Best-effort invoice lookup from mirrored internal-ledger description text."""
    if not description:
        return None, None
    from backend.pos.models import Invoice

    for pattern in _INVOICE_NUMBER_PATTERNS:
        for match in pattern.finditer(description):
            invoice_number = match.group(1).rstrip('.,)')
            invoice = Invoice.objects.filter(invoice_number=invoice_number).only('id', 'invoice_number').first()
            if invoice:
                return invoice.id, invoice.invoice_number
    return None, None


def resolve_invoices_for_internal_entries(entries):
    """
    Bulk-resolve (invoice_id, invoice_number) for InternalLedgerEntry rows.
    Uses source_ledger_entry_id, then main-ledger row match, then description parsing.
    """
    from .models import LedgerEntry

    entries = list(entries)
    result = {entry.id: (None, None) for entry in entries}
    if not entries:
        return result

    source_ids = [entry.source_ledger_entry_id for entry in entries if entry.source_ledger_entry_id]
    if source_ids:
        ledger_by_id = {
            le.id: le
            for le in LedgerEntry.objects.filter(pk__in=source_ids).select_related('invoice')
        }
        for entry in entries:
            if not entry.source_ledger_entry_id:
                continue
            ledger_entry = ledger_by_id.get(entry.source_ledger_entry_id)
            if ledger_entry and ledger_entry.invoice_id:
                result[entry.id] = (ledger_entry.invoice_id, ledger_entry.invoice.invoice_number)

    unresolved = [entry for entry in entries if result[entry.id][0] is None]
    if unresolved:
        ledger_qs = LedgerEntry.objects.filter(
            invoice__isnull=False,
            customer_id__in={entry.customer_id for entry in unresolved if entry.customer_id},
        ).select_related('invoice')
        ledger_rows = list(ledger_qs)
        for entry in unresolved:
            for ledger_entry in ledger_rows:
                if (
                    ledger_entry.customer_id == entry.customer_id
                    and ledger_entry.entry_type == entry.entry_type
                    and ledger_entry.amount == entry.amount
                    and ledger_entry.created_at == entry.created_at
                ):
                    result[entry.id] = (ledger_entry.invoice_id, ledger_entry.invoice.invoice_number)
                    break

    for entry in entries:
        if result[entry.id][0] is not None:
            continue
        result[entry.id] = _invoice_from_description(entry.description)

    return result


def _customer_group_name(customer):
    group = getattr(customer, 'customer_group', None)
    group_name = (getattr(group, 'name', None) or '').upper() if group else ''
    if not group_name and getattr(customer, 'customer_group_id', None):
        try:
            group_name = (customer.customer_group.name or '').upper()
        except Exception:
            group_name = ''
    return group_name


def _customer_is_empty_group(customer):
    """True when customer has no group (or blank group name)."""
    if not customer:
        return False
    return not _customer_group_name(customer)


def _customer_links_to_salary_employee(customer):
    """Best-effort: empty-group / repair customers matched to Salary Book employees."""
    if not customer:
        return False
    try:
        from backend.salary_book.services.mtshop_advances import (
            find_employee_for_mtshop_customer,
        )
        return find_employee_for_mtshop_customer(customer) is not None
    except Exception:
        return False


def _customer_is_mtshop(customer):
    """
    Return True for Shop Boys / MT Shop customers, or empty-group customers
    linked to a Salary Book employee (so repair/POS credits land in Taken).
    Matches name containing "MT SHOP" or "SHOP BOY", or MTSHOP customer group.
    """
    if not customer:
        return False
    name = (getattr(customer, 'name', None) or '').upper()
    if INTERNAL_LEDGER_NAME_CONTAINS.upper() in name:
        return True
    if 'SHOP BOY' in name or 'SHOPBOY' in name:
        return True
    group_name = _customer_group_name(customer)
    if group_name == 'MTSHOP':
        return True
    # Empty group + salary employee match: mirror repair/POS activity into Taken.
    if not group_name and _customer_links_to_salary_employee(customer):
        return True
    return False


def _is_non_credit_invoice_or_description(description, source_ledger_entry_id=None):
    """Return True for cash/UPI/mix/pending/settlement entries that must not enter MT SHOP ledger."""
    if description and _NON_CREDIT_DESCRIPTION_RE.search(description):
        return True
    if source_ledger_entry_id:
        from .models import LedgerEntry

        le = (
            LedgerEntry.objects.filter(pk=source_ledger_entry_id)
            .select_related('invoice')
            .only('id', 'invoice_id', 'invoice__invoice_type', 'invoice__status')
            .first()
        )
        if le and le.invoice_id:
            inv_type = (le.invoice.invoice_type or '').strip().lower()
            inv_status = (le.invoice.status or '').strip().lower()
            if inv_type in _NON_CREDIT_INVOICE_TYPES and inv_status != 'credit':
                return True
    return False


def _customer_has_whatsapp_invoice_dispatch(customer):
    """Return True only when WABA is enabled and customer has an active invoice/mt_group WhatsApp link."""
    if not customer:
        return False
    try:
        from backend.waba.models import WABAConfig
        from backend.waba.services import (
            INVOICE_TAGS,
            MT_GROUP_TAGS,
            resolve_customer_groups_for_tag,
        )

        cfg = WABAConfig.get_manish_traders_config()
        if not cfg.is_enabled:
            return False
        if resolve_customer_groups_for_tag(customer, INVOICE_TAGS):
            return True
        if resolve_customer_groups_for_tag(customer, MT_GROUP_TAGS, flag_field='notify_on_invoice'):
            return True
        return False
    except Exception:
        return False


def create_internal_ledger_entry_if_mtshop(
    customer,
    entry_type,
    amount,
    description,
    created_by,
    created_at=None,
    source_ledger_entry_id=None,
):
    """
    If customer is MT SHOP, entry is a credit (not cash/UPI/mix/pending/settlement),
    and customer has active WhatsApp invoice dispatch enabled, create an InternalLedgerEntry.
    Does NOT update customer.credit_balance (main ledger already did).
    """
    if not customer or not amount or amount <= 0:
        return
    if not _customer_is_mtshop(customer):
        return
    if _is_non_credit_invoice_or_description(description, source_ledger_entry_id=source_ledger_entry_id):
        return
    if not _customer_has_whatsapp_invoice_dispatch(customer):
        return
    from .models import InternalLedgerEntry
    entry = InternalLedgerEntry.objects.create(
        customer=customer,
        entry_type=entry_type,
        amount=amount,
        description=description or '',
        created_by=created_by,
        created_at=created_at or timezone.now(),
        source_ledger_entry_id=source_ledger_entry_id,
    )
    _sync_salary_advance(entry, created_by)
    return entry


def delete_mirrored_internal_ledger_entries_for_ledger_entries(ledger_entries, updated_by=None):
    """
    Remove mirrored InternalLedgerEntry rows corresponding to main LedgerEntry rows
    (used when editing/reconciling a credit invoice so the old amount is replaced cleanly
    rather than leaving 3 rows: old debit + reversal credit + new debit).
    Also voids any linked SalaryAdvance rows.
    """
    from .models import InternalLedgerEntry

    entries = list(ledger_entries.select_related('customer'))
    if not entries:
        return 0

    entry_ids = [e.id for e in entries if e.id]
    matched_ids = set()
    if entry_ids:
        matched_ids.update(
            InternalLedgerEntry.objects.filter(source_ledger_entry_id__in=entry_ids).values_list('id', flat=True)
        )

    # Fallback for older mirrored rows where source_ledger_entry_id was not populated
    for e in entries:
        if not e.customer_id or not e.amount:
            continue
        fallback_ids = InternalLedgerEntry.objects.filter(
            customer_id=e.customer_id,
            entry_type=e.entry_type,
            amount=e.amount,
            created_at=e.created_at,
        ).values_list('id', flat=True)
        matched_ids.update(fallback_ids)

    if not matched_ids:
        return 0

    try:
        from backend.salary_book.services.mtshop_advances import void_advance_for_internal_entry
    except Exception:
        void_advance_for_internal_entry = None

    for m_id in matched_ids:
        if void_advance_for_internal_entry is not None:
            try:
                void_advance_for_internal_entry(m_id, updated_by=updated_by)
            except Exception:
                pass

    deleted_count, _ = InternalLedgerEntry.objects.filter(id__in=matched_ids).delete()
    return deleted_count


def reverse_internal_ledger_entries_for_ledger_entries(
    ledger_entries,
    created_by,
    reason='Reversal',
    created_at=None,
):
    """
    Before deleting main LedgerEntries (e.g. invoice type change or invoice delete),
    create opposite InternalLedgerEntry for each if customer is MT SHOP and it was mirrored.
    Does NOT update customer.credit_balance (caller already reversed it).
    """
    from .models import InternalLedgerEntry
    for entry in ledger_entries.select_related('customer'):
        if not entry.customer or not entry.amount or entry.amount <= 0:
            continue
        if not _customer_is_mtshop(entry.customer):
            continue
        has_mirrored = bool(
            entry.id and InternalLedgerEntry.objects.filter(source_ledger_entry_id=entry.id).exists()
        )
        if not has_mirrored and (
            _is_non_credit_invoice_or_description(entry.description)
            or not _customer_has_whatsapp_invoice_dispatch(entry.customer)
        ):
            continue
        reverse_type = 'credit' if entry.entry_type == 'debit' else 'debit'
        reverse_entry = InternalLedgerEntry.objects.create(
            customer=entry.customer,
            entry_type=reverse_type,
            amount=entry.amount,
            description=f'{reason}: {entry.description or "ledger entry"}',
            created_by=created_by,
            created_at=created_at or timezone.now(),
        )
        _sync_salary_advance(reverse_entry, created_by)


def _sync_salary_advance(entry, created_by=None):
    """Push MT Shop ledger activity into Salary Book advances (best-effort)."""
    try:
        from backend.salary_book.services.mtshop_advances import (
            sync_salary_advance_from_internal_entry,
        )
        sync_salary_advance_from_internal_entry(entry, created_by=created_by)
    except Exception:
        # Never block POS / ledger flows if salary sync fails.
        pass
