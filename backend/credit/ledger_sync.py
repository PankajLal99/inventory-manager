"""
Mirror main-app manual payment ledger entries (Payments page, is_sent) into credit ledger.
"""
from datetime import date
from decimal import Decimal
import re

from django.db import transaction
from django.db.models import F
from django.utils import timezone

from backend.parties.models import Customer

from .collection_crm import auto_bump_follow_up_after_payment
from .models import CreditCustomer, CreditLedgerEntry, CreditPayment
from .views import CREDIT_ELIGIBLE_NAME_MARKER, ensure_credit_customer

_PAYMENT_METHOD_LABELS = dict(CreditPayment.PAYMENT_METHOD_CHOICES)


def _map_payment_method(payment_mode: str | None) -> str:
    mode = (payment_mode or 'cash').strip().lower()
    if mode in ('cash', 'upi', 'mixed'):
        return mode
    return 'cash'


def _parties_customer_is_credit_eligible(customer: Customer | None) -> bool:
    if not customer:
        return False
    if CreditCustomer.objects.filter(linked_customer=customer, is_active=True).exists():
        return True
    return CREDIT_ELIGIBLE_NAME_MARKER in (customer.name or '')


def _payment_amounts(method: str, amount: Decimal, cash_raw, upi_raw):
    if method == 'cash':
        return amount, Decimal('0.00')
    if method == 'upi':
        return Decimal('0.00'), amount
    cash_amount = Decimal(str(cash_raw or 0)).quantize(Decimal('0.01'))
    upi_amount = Decimal(str(upi_raw or 0)).quantize(Decimal('0.01'))
    if cash_amount == 0 and upi_amount == 0:
        return amount, Decimal('0.00')
    return cash_amount, upi_amount


def _ledger_description(method: str, notes: str) -> str:
    parts = [f'Payment ({_PAYMENT_METHOD_LABELS.get(method, method)})']
    if notes:
        parts.append(notes)
    text = ' — '.join(parts)
    return f'From main ledger — {text}' if text else 'From main ledger — Payment received'


def _local_midnight_of(dt):
    """12:00 AM on the local calendar day of dt so the credit row leads that day."""
    if dt is None:
        dt = timezone.now()
    local = timezone.localtime(dt)
    return local.replace(hour=0, minute=0, second=0, microsecond=0)


def _create_synced_payment(
    *,
    credit_customer,
    method: str,
    amount: Decimal,
    notes: str,
    paid_at,
    user,
    ledger_entry_id: int,
) -> CreditPayment:
    """Create one credit payment + ledger row and reduce customer balance."""
    if method == 'cash':
        cash_amount, upi_amount = amount, Decimal('0.00')
    else:
        cash_amount, upi_amount = Decimal('0.00'), amount

    payment = CreditPayment.objects.create(
        customer=credit_customer,
        payment_method=method,
        amount=amount,
        cash_amount=cash_amount,
        upi_amount=upi_amount,
        notes=notes,
        paid_at=paid_at,
        created_by=user,
        source_ledger_entry_id=ledger_entry_id,
    )
    CreditLedgerEntry.objects.create(
        customer=credit_customer,
        payment=payment,
        entry_type='credit',
        amount=amount,
        description=_ledger_description(method, notes),
        created_by=user,
        created_at=paid_at,
    )
    credit_customer.balance = F('balance') - amount
    credit_customer.save(update_fields=['balance', 'updated_at'])
    return payment


def unsync_main_ledger_payment(ledger_entry) -> None:
    """Remove mirrored credit payment(s) when main entry is unsent or deleted."""
    ledger_entry_id = getattr(ledger_entry, 'id', None)
    if not ledger_entry_id:
        return
    payments = list(
        CreditPayment.objects.filter(source_ledger_entry_id=ledger_entry_id)
        .select_related('customer')
        .order_by('id')
    )
    if not payments:
        return
    with transaction.atomic():
        # All synced rows belong to the same credit customer for one source entry.
        customer = CreditCustomer.objects.select_for_update().get(pk=payments[0].customer_id)
        total = Decimal('0.00')
        for payment in payments:
            total += payment.amount
            CreditLedgerEntry.objects.filter(payment=payment).delete()
            payment.delete()
        if total:
            customer.balance = F('balance') + total
            customer.save(update_fields=['balance', 'updated_at'])


def revert_main_ledger_sent_for_payment(payment) -> None:
    """Uncheck Sent on Payments page when a mirrored credit payment is removed."""
    source_id = getattr(payment, 'source_ledger_entry_id', None)
    if not source_id:
        return
    # Mixed sync creates cash + UPI rows; keep Sent until every sibling is gone.
    siblings = CreditPayment.objects.filter(source_ledger_entry_id=source_id)
    payment_pk = getattr(payment, 'pk', None)
    if payment_pk is not None:
        siblings = siblings.exclude(pk=payment_pk)
    if siblings.exists():
        return
    from backend.parties.models import LedgerEntry

    LedgerEntry.objects.filter(pk=source_id, is_sent=True).update(is_sent=False)


def revert_main_ledger_sent_for_payment_queryset(payments_qs) -> None:
    """Batch-uncheck Sent for all main ledger entries linked to credit payments."""
    source_ids = list(
        payments_qs.exclude(source_ledger_entry_id__isnull=True).values_list(
            'source_ledger_entry_id', flat=True
        )
    )
    if not source_ids:
        return
    from backend.parties.models import LedgerEntry

    LedgerEntry.objects.filter(pk__in=source_ids, is_sent=True).update(is_sent=False)


def sync_main_ledger_payment(ledger_entry, user=None) -> None:
    """
    When a manual main-ledger payment is marked sent, post matching credit to the
    linked / heart-marked credit customer.

    Mixed Payments-page entries are mirrored as two ledger rows (cash + UPI).
    """
    if ledger_entry.invoice_id is not None or ledger_entry.entry_type != 'credit':
        unsync_main_ledger_payment(ledger_entry)
        return
    if not ledger_entry.customer_id:
        unsync_main_ledger_payment(ledger_entry)
        return

    customer = ledger_entry.customer
    if customer is None:
        customer = Customer.objects.filter(pk=ledger_entry.customer_id).first()
    if not _parties_customer_is_credit_eligible(customer):
        unsync_main_ledger_payment(ledger_entry)
        return
    if not ledger_entry.is_sent:
        unsync_main_ledger_payment(ledger_entry)
        return

    with transaction.atomic():
        credit_customer = ensure_credit_customer(parties_customer_id=customer.id)
        credit_customer = CreditCustomer.objects.select_for_update().get(pk=credit_customer.pk)

        # Rebuild mirrors so mixed ↔ single (or amount edits) stay consistent.
        existing = list(
            CreditPayment.objects.filter(source_ledger_entry_id=ledger_entry.id).order_by('id')
        )
        if existing:
            restored = Decimal('0.00')
            for payment in existing:
                restored += payment.amount
                CreditLedgerEntry.objects.filter(payment=payment).delete()
                payment.delete()
            if restored:
                credit_customer.balance = F('balance') + restored
                credit_customer.save(update_fields=['balance', 'updated_at'])
                credit_customer.refresh_from_db(fields=['balance'])

        method = _map_payment_method(ledger_entry.payment_mode)
        amount = Decimal(str(ledger_entry.amount)).quantize(Decimal('0.01'))
        cash_amount, upi_amount = _payment_amounts(
            method, amount, ledger_entry.cash_amount, ledger_entry.upi_amount
        )
        notes = (ledger_entry.description or '').strip()
        # Stamp midnight of the Payments-page entry date (not the Sent-click day),
        # so credit-ledger date matches the payment entry date.
        paid_at = _local_midnight_of(ledger_entry.created_at)

        if method == 'mixed':
            # Two separate credit-ledger rows so cash and UPI appear distinctly.
            if cash_amount > 0:
                _create_synced_payment(
                    credit_customer=credit_customer,
                    method='cash',
                    amount=cash_amount,
                    notes=notes,
                    paid_at=paid_at,
                    user=user,
                    ledger_entry_id=ledger_entry.id,
                )
                credit_customer.refresh_from_db(fields=['balance'])
            if upi_amount > 0:
                _create_synced_payment(
                    credit_customer=credit_customer,
                    method='upi',
                    amount=upi_amount,
                    notes=notes,
                    paid_at=paid_at,
                    user=user,
                    ledger_entry_id=ledger_entry.id,
                )
        else:
            _create_synced_payment(
                credit_customer=credit_customer,
                method=method,
                amount=amount,
                notes=notes,
                paid_at=paid_at,
                user=user,
                ledger_entry_id=ledger_entry.id,
            )

        credit_customer.refresh_from_db(
            fields=['balance', 'next_follow_up_date', 'collection_reason']
        )
        auto_bump_follow_up_after_payment(credit_customer, user=user)


WHOLESALE_CREDIT_LEDGER_SYNC_USERNAMES = frozenset({
    'wholesale',
    'wholesale1',
    'wholesale2',
    'counter1',
    'counter2',
    'manishtraders',
    'sunny',
    'anshul',
    'replacement',
    'pankajlal',
    'account',
    'account1',
    'account3',
})
WHOLESALE_CREDIT_LEDGER_SYNC_START_DATE = date(2026, 12, 23)
DEFAULT_CREDIT_LEDGER_SYNC_USER_START_DATES = {
    'counter1': date(2026, 12, 24),
    'counter2': date(2026, 12, 24),
    'manishtraders': date(2026, 12, 24),
    'sunny': date(2026, 12, 25),
    'anshul': date(2026, 12, 30),
    'replacement': date(2026, 12, 30),
    'pankajlal': date(2026, 12, 30),
    'account': date(2026, 12, 30),
    'account1': date(2026, 12, 30),
    'account3': date(2026, 12, 30),
}


def get_credit_ledger_sync_config() -> dict:
    """
    Read dynamic POS-to-Credit-Ledger sync settings from WABAConfig.rules,
    falling back to module defaults when unavailable.
    """
    enabled = True
    all_users = False
    usernames = set(WHOLESALE_CREDIT_LEDGER_SYNC_USERNAMES)
    start_date = WHOLESALE_CREDIT_LEDGER_SYNC_START_DATE
    user_start_dates = dict(DEFAULT_CREDIT_LEDGER_SYNC_USER_START_DATES)

    try:
        from backend.waba.models import WABAConfig

        cfg = WABAConfig.get_manish_traders_config()
        rules = cfg.rules or {}
        if 'credit_ledger_sync_enabled' in rules:
            enabled = bool(rules.get('credit_ledger_sync_enabled'))
        if 'credit_ledger_sync_all_users' in rules:
            all_users = bool(rules.get('credit_ledger_sync_all_users'))
        raw_users = rules.get('credit_ledger_sync_usernames')
        if isinstance(raw_users, list):
            parsed = {str(u).strip().lower() for u in raw_users if str(u).strip()}
            if parsed:
                usernames = parsed
        raw_date = str(rules.get('credit_ledger_sync_start_date') or '').strip()
        if raw_date:
            try:
                start_date = date.fromisoformat(raw_date)
            except ValueError:
                pass
        raw_user_dates = rules.get('credit_ledger_sync_user_start_dates')
        if isinstance(raw_user_dates, dict):
            for raw_uname, raw_udate in raw_user_dates.items():
                uname = str(raw_uname or '').strip().lower()
                if not uname:
                    continue
                try:
                    user_start_dates[uname] = date.fromisoformat(str(raw_udate or '').strip())
                except ValueError:
                    pass
    except Exception:
        pass

    return {
        'enabled': enabled,
        'all_users': all_users,
        'usernames': frozenset(usernames),
        'start_date': start_date,
        'user_start_dates': user_start_dates,
    }


def get_effective_sync_start_date(cfg: dict, username: str) -> date:
    """Return the effective sync start date for a POS invoice creator username."""
    base = cfg['start_date']
    uname = (username or '').strip().lower()
    per_user = (cfg.get('user_start_dates') or {}).get(uname)
    return max(base, per_user) if per_user else base


def is_wholesale_pos_credit_invoice(invoice) -> bool:
    """
    Return True when a main-POS Invoice matches the dynamic Credit Ledger sync
    rules (from WABAConfig) and is an active credit invoice with a customer and
    positive total on/after the configured start date.
    """
    if not invoice or not getattr(invoice, 'pk', None):
        return False
    if not getattr(invoice, 'customer_id', None):
        return False
    if getattr(invoice, 'status', None) != 'credit' or getattr(invoice, 'invoice_type', None) != 'credit':
        return False
    cfg = get_credit_ledger_sync_config()
    if not cfg['enabled']:
        return False
    total = Decimal(str(getattr(invoice, 'total', None) or 0))
    if total <= Decimal('0.00'):
        return False
    created_by = getattr(invoice, 'created_by', None)
    username = (getattr(created_by, 'username', None) or '').strip().lower()
    if not cfg['all_users'] and username not in cfg['usernames']:
        return False
    created_at = getattr(invoice, 'created_at', None)
    effective_start = get_effective_sync_start_date(cfg, username)
    if created_at is not None and timezone.localtime(created_at).date() < effective_start:
        return False
    return True


def unsync_wholesale_pos_credit_invoice(invoice_or_id) -> None:
    """Remove mirrored CreditLedgerEntry rows for a POS invoice and restore customer balance."""
    invoice_id = getattr(invoice_or_id, 'pk', invoice_or_id)
    if not invoice_id:
        return
    entries = list(
        CreditLedgerEntry.objects.filter(source_pos_invoice_id=invoice_id).order_by('id')
    )
    if not entries:
        return

    with transaction.atomic():
        # Re-read under transaction so balance reversal is exact.
        entries = list(
            CreditLedgerEntry.objects.filter(source_pos_invoice_id=invoice_id).order_by('id')
        )
        if not entries:
            return
        deltas_by_customer = {}
        for entry in entries:
            delta = -entry.amount if entry.entry_type == 'debit' else entry.amount
            deltas_by_customer[entry.customer_id] = (
                deltas_by_customer.get(entry.customer_id, Decimal('0.00')) + delta
            )
        CreditLedgerEntry.objects.filter(pk__in=[e.pk for e in entries]).delete()
        for customer_id, delta in deltas_by_customer.items():
            if delta == Decimal('0.00'):
                continue
            credit_customer = CreditCustomer.objects.select_for_update().get(pk=customer_id)
            credit_customer.balance = F('balance') + delta
            credit_customer.save(update_fields=['balance', 'updated_at'])


def sync_wholesale_pos_credit_invoice(invoice, user=None) -> None:
    """
    Mirror a wholesale-created POS credit invoice into CreditLedgerEntry so
    /credit-ledger/ stays in sync with POS credit invoices.
    Replacement-return credit invoices mirror as 'credit' (reducing balance),
    while normal credit sales mirror as 'debit' (increasing balance).
    """
    if not invoice or not getattr(invoice, 'pk', None):
        return
    if not is_wholesale_pos_credit_invoice(invoice):
        unsync_wholesale_pos_credit_invoice(invoice.pk)
        return

    is_replacement = bool(getattr(invoice, 'is_replacement_return', False))
    target_entry_type = 'credit' if is_replacement else 'debit'
    amount = Decimal(str(invoice.total)).quantize(Decimal('0.01'))
    event_at = invoice.created_at or timezone.now()
    description = (
        f'Replacement Return {invoice.invoice_number}'
        if is_replacement
        else f'Credit Invoice {invoice.invoice_number}'
    )
    actor = user or invoice.created_by

    with transaction.atomic():
        credit_customer = ensure_credit_customer(parties_customer_id=invoice.customer_id)
        credit_customer = CreditCustomer.objects.select_for_update().get(pk=credit_customer.pk)

        existing = list(
            CreditLedgerEntry.objects.filter(source_pos_invoice_id=invoice.pk).order_by('id')
        )
        if (
            len(existing) == 1
            and existing[0].customer_id == credit_customer.pk
            and existing[0].entry_type == target_entry_type
        ):
            entry = existing[0]
            delta = (entry.amount - amount) if target_entry_type == 'credit' else (amount - entry.amount)
            changed_fields = []
            if entry.amount != amount:
                entry.amount = amount
                changed_fields.append('amount')
            if entry.created_at != event_at:
                entry.created_at = event_at
                changed_fields.append('created_at')
            if entry.description != description:
                entry.description = description
                changed_fields.append('description')
            if changed_fields:
                entry.save(update_fields=changed_fields)
            if delta != Decimal('0.00'):
                credit_customer.balance = F('balance') + delta
                credit_customer.save(update_fields=['balance', 'updated_at'])
            return

        if existing:
            unsync_wholesale_pos_credit_invoice(invoice.pk)

        CreditLedgerEntry.objects.create(
            customer=credit_customer,
            source_pos_invoice_id=invoice.pk,
            entry_type=target_entry_type,
            amount=amount,
            description=description,
            created_by=actor,
            created_at=event_at,
        )
        balance_delta = -amount if target_entry_type == 'credit' else amount
        credit_customer.balance = F('balance') + balance_delta
        credit_customer.save(update_fields=['balance', 'updated_at'])

        # Remove any Shop Boys (InternalLedgerEntry) mirror for this same invoice number to prevent double-counting.
        if invoice.invoice_number:
            dup_entries = list(
                CreditLedgerEntry.objects.filter(
                    customer=credit_customer,
                    source_internal_ledger_entry__isnull=False,
                    description__icontains=invoice.invoice_number,
                )
            )
            for dup in dup_entries:
                unsync_internal_ledger_entry_from_credit(dup.source_internal_ledger_entry_id)


_CASH_UPI_INTERNAL_RE = re.compile(r'\((cash|upi|mix|mixed)\)', re.IGNORECASE)
_INV_NUM_INTERNAL_RE = re.compile(r'\bINV-\d{8}-[A-Z0-9]+\b', re.IGNORECASE)


def unsync_internal_ledger_entry_from_credit(internal_entry_or_id) -> None:
    """Remove mirrored CreditLedgerEntry row(s) for an InternalLedgerEntry and restore balance."""
    internal_id = getattr(internal_entry_or_id, 'pk', internal_entry_or_id)
    if not internal_id:
        return
    entries = list(
        CreditLedgerEntry.objects.filter(source_internal_ledger_entry_id=internal_id).order_by('id')
    )
    if not entries:
        return

    with transaction.atomic():
        entries = list(
            CreditLedgerEntry.objects.filter(source_internal_ledger_entry_id=internal_id).order_by('id')
        )
        if not entries:
            return
        deltas_by_customer = {}
        for entry in entries:
            delta = -entry.amount if entry.entry_type == 'debit' else entry.amount
            deltas_by_customer[entry.customer_id] = (
                deltas_by_customer.get(entry.customer_id, Decimal('0.00')) + delta
            )
        CreditLedgerEntry.objects.filter(pk__in=[e.pk for e in entries]).delete()
        for customer_id, delta in deltas_by_customer.items():
            if delta == Decimal('0.00'):
                continue
            credit_customer = CreditCustomer.objects.select_for_update().get(pk=customer_id)
            credit_customer.balance = F('balance') + delta
            credit_customer.save(update_fields=['balance', 'updated_at'])


def sync_internal_ledger_entry_to_credit(internal_entry, user=None, *, skip_waba_notify: bool = False) -> None:
    """Mirror a Shop Boys (InternalLedgerEntry) row into CreditLedgerEntry without double-counting."""
    if not internal_entry or not getattr(internal_entry, 'pk', None):
        return
    if not getattr(internal_entry, 'customer_id', None):
        unsync_internal_ledger_entry_from_credit(internal_entry.pk)
        return

    from backend.parties.internal_ledger_utils import _customer_is_mtshop

    customer = getattr(internal_entry, 'customer', None)
    if customer is None:
        customer = Customer.objects.select_related('customer_group').filter(pk=internal_entry.customer_id).first()
    if not customer or not _customer_is_mtshop(customer):
        unsync_internal_ledger_entry_from_credit(internal_entry.pk)
        return

    desc = str(getattr(internal_entry, 'description', '') or '').strip()
    if _CASH_UPI_INTERNAL_RE.search(desc):
        unsync_internal_ledger_entry_from_credit(internal_entry.pk)
        return

    entry_type = getattr(internal_entry, 'entry_type', None)
    if entry_type not in ('debit', 'credit'):
        unsync_internal_ledger_entry_from_credit(internal_entry.pk)
        return

    amount = Decimal(str(getattr(internal_entry, 'amount', None) or 0)).quantize(Decimal('0.01'))
    if amount <= Decimal('0.00'):
        unsync_internal_ledger_entry_from_credit(internal_entry.pk)
        return

    # Skip if already mirrored via main-ledger payment or POS credit invoice.
    src_le_id = getattr(internal_entry, 'source_ledger_entry_id', None)
    if src_le_id and CreditPayment.objects.filter(source_ledger_entry_id=src_le_id).exists():
        unsync_internal_ledger_entry_from_credit(internal_entry.pk)
        return

    inv_match = _INV_NUM_INTERNAL_RE.search(desc)
    if inv_match:
        inv_num = inv_match.group(0).upper()
        if CreditLedgerEntry.objects.filter(source_pos_invoice__invoice_number=inv_num).exists():
            unsync_internal_ledger_entry_from_credit(internal_entry.pk)
            return

    event_at = internal_entry.created_at or timezone.now()
    description = desc or f'Shop Boy {entry_type.title()}'
    actor = user or getattr(internal_entry, 'created_by', None)

    with transaction.atomic():
        credit_customer = ensure_credit_customer(parties_customer_id=customer.id)
        credit_customer = CreditCustomer.objects.select_for_update().get(pk=credit_customer.pk)

        existing = list(
            CreditLedgerEntry.objects.filter(source_internal_ledger_entry_id=internal_entry.pk).order_by('id')
        )
        if (
            len(existing) == 1
            and existing[0].customer_id == credit_customer.pk
            and existing[0].entry_type == entry_type
        ):
            entry = existing[0]
            delta = (entry.amount - amount) if entry_type == 'credit' else (amount - entry.amount)
            changed_fields = []
            if entry.amount != amount:
                entry.amount = amount
                changed_fields.append('amount')
            if entry.created_at != event_at:
                entry.created_at = event_at
                changed_fields.append('created_at')
            if entry.description != description:
                entry.description = description
                changed_fields.append('description')
            if changed_fields:
                if skip_waba_notify:
                    entry._skip_waba_ledger_notify = True
                entry.save(update_fields=changed_fields)
            if delta != Decimal('0.00'):
                credit_customer.balance = F('balance') + delta
                credit_customer.save(update_fields=['balance', 'updated_at'])
            return

        if existing:
            unsync_internal_ledger_entry_from_credit(internal_entry.pk)

        new_entry = CreditLedgerEntry(
            customer=credit_customer,
            source_internal_ledger_entry_id=internal_entry.pk,
            entry_type=entry_type,
            amount=amount,
            description=description,
            created_by=actor,
            created_at=event_at,
        )
        if skip_waba_notify:
            new_entry._skip_waba_ledger_notify = True
        new_entry.save()
        balance_delta = -amount if entry_type == 'credit' else amount
        credit_customer.balance = F('balance') + balance_delta
        credit_customer.save(update_fields=['balance', 'updated_at'])
