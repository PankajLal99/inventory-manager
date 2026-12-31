from django.db.models.signals import post_save, pre_delete
from django.dispatch import receiver

from backend.parties.models import Customer, InternalLedgerEntry
from backend.pos.models import Invoice

from .customer_sync import sync_linked_credit_customers_from_party
from .ledger_sync import (
    sync_internal_ledger_entry_to_credit,
    sync_wholesale_pos_credit_invoice,
    unsync_internal_ledger_entry_from_credit,
    unsync_wholesale_pos_credit_invoice,
)


@receiver(post_save, sender=Customer)
def sync_credit_customer_on_party_save(sender, instance, **kwargs):
    """When a parties customer is saved, mirror profile fields to linked credit customers."""
    if getattr(instance, '_skip_credit_sync', False):
        return
    sync_linked_credit_customers_from_party(instance)


@receiver(post_save, sender=Invoice)
def sync_wholesale_credit_invoice_on_pos_save(sender, instance, **kwargs):
    """Mirror wholesale-created POS credit invoices into the credit ledger."""
    if getattr(instance, '_skip_credit_ledger_sync', False):
        return
    sync_wholesale_pos_credit_invoice(instance)


@receiver(pre_delete, sender=Invoice)
def unsync_wholesale_credit_invoice_on_pos_delete(sender, instance, **kwargs):
    """Remove mirrored credit-ledger rows before a POS invoice is deleted."""
    unsync_wholesale_pos_credit_invoice(instance.pk)


@receiver(post_save, sender=InternalLedgerEntry)
def sync_internal_ledger_to_credit_on_save(sender, instance, **kwargs):
    """Mirror Shop Boys (InternalLedgerEntry) rows into CreditLedgerEntry."""
    if getattr(instance, '_skip_credit_ledger_sync', False):
        return
    sync_internal_ledger_entry_to_credit(instance)


@receiver(pre_delete, sender=InternalLedgerEntry)
def unsync_internal_ledger_from_credit_on_delete(sender, instance, **kwargs):
    """Remove mirrored CreditLedgerEntry rows before an InternalLedgerEntry is deleted."""
    unsync_internal_ledger_entry_from_credit(instance.pk)
