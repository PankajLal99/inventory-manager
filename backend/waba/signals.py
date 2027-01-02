"""Signals keeping MT Group Customers <-> Salary Book Employees synced and dispatching check-in alerts."""

from __future__ import annotations

import logging
import threading
import time
from datetime import timedelta
from decimal import Decimal
from django.core.cache import cache
from django.db import close_old_connections, transaction
from django.db.models.signals import post_save, pre_save
from django.dispatch import receiver
from django.utils import timezone

from backend.credit.models import CreditCustomer, CreditLedgerEntry
from backend.parties.models import Customer, CustomerGroup
from backend.salary_book.models import Attendance, Employee
from .models import WABAConfig
from .services import normalize_indian_phone, normalize_person_name, notify_attendance_event

logger = logging.getLogger('backend.waba.signals')


@receiver(post_save, sender=Employee)
def auto_link_mtshop_customer_on_employee_save(sender, instance: Employee, **kwargs):
    """Ensure every Salary Book Employee has a linked Customer in the MTSHOP group."""
    if getattr(instance, '_skip_waba_sync', False):
        return
    if instance.mtshop_customer_id:
        return
    try:
        mt_group, _ = CustomerGroup.objects.get_or_create(
            name='MTSHOP',
            defaults={'description': 'MT Shop / Salary Book Employees'},
        )
        phone = normalize_indian_phone(instance.mobile)
        norm_name = normalize_person_name(instance.name)
        matched = None
        for c in Customer.objects.filter(customer_group=mt_group, is_active=True):
            if hasattr(c, 'salary_book_employee'):
                continue
            if (phone and normalize_indian_phone(c.phone) == phone) or (
                norm_name and normalize_person_name(c.name) == norm_name
            ):
                matched = c
                break
        if matched is None:
            cname = f'{instance.name.strip().upper()} MT SHOP'
            phone_val = phone if (phone and not Customer.objects.filter(phone=phone).exists()) else None
            matched = Customer(name=cname, phone=phone_val, customer_group=mt_group, is_active=True)
            matched._skip_waba_sync = True
            matched.save()
        elif phone and not matched.phone and not Customer.objects.filter(phone=phone).exists():
            matched.phone = phone
            matched._skip_waba_sync = True
            matched.save(update_fields=['phone', 'updated_at'])
        Employee.objects.filter(pk=instance.pk).update(mtshop_customer=matched)
        instance.mtshop_customer = matched
    except Exception:
        logger.exception('Failed auto-linking MTSHOP customer for employee=%s', instance.pk)


@receiver(post_save, sender=Customer)
def auto_link_employee_on_mtshop_customer_save(sender, instance: Customer, **kwargs):
    """Ensure every active Customer in MTSHOP group has a linked Salary Book Employee."""
    if getattr(instance, '_skip_waba_sync', False):
        return
    if not instance.is_active or not instance.customer_group_id:
        return
    try:
        if (instance.customer_group.name or '').strip().upper() != 'MTSHOP':
            return
        if Employee.objects.filter(mtshop_customer=instance).exists():
            return
        phone = normalize_indian_phone(instance.phone)
        norm_name = normalize_person_name(instance.name)
        matched_emp = None
        for emp in Employee.objects.filter(mtshop_customer__isnull=True):
            if (phone and normalize_indian_phone(emp.mobile) == phone) or (
                norm_name and normalize_person_name(emp.name) == norm_name
            ):
                matched_emp = emp
                break
        if matched_emp is not None:
            Employee.objects.filter(pk=matched_emp.pk).update(mtshop_customer=instance)
        elif phone:
            emp = Employee(
                name=norm_name or instance.name.strip(),
                mobile=phone,
                date_of_joining=timezone.localdate(),
                monthly_salary=Decimal('0.00'),
                mtshop_customer=instance,
                status=Employee.STATUS_ACTIVE,
                notes='Auto-linked from MTSHOP Customer Group',
            )
            emp._skip_waba_sync = True
            emp.save()
    except Exception:
        logger.exception('Failed auto-linking Salary Book employee for customer=%s', instance.pk)


@receiver(pre_save, sender=Attendance)
def capture_previous_attendance_times(sender, instance: Attendance, **kwargs):
    if not instance.pk:
        instance._prev_check_in_time = None
        instance._prev_check_out_time = None
        instance._prev_status = None
        return
    prev = Attendance.objects.filter(pk=instance.pk).values('check_in_time', 'check_out_time', 'status').first()
    instance._prev_check_in_time = prev['check_in_time'] if prev else None
    instance._prev_check_out_time = prev['check_out_time'] if prev else None
    instance._prev_status = prev['status'] if prev else None


_ATTENDANCE_ALERT_MAX_AGE = timedelta(hours=3)


def _is_recent_attendance_event(att_date, event_ts) -> bool:
    """Allow live today punches and recent overnight check-outs (within 3h); skip past/stale backfills."""
    now = timezone.now()
    today = timezone.localdate(now)
    if att_date is None or att_date > today:
        return False
    if event_ts is None:
        return att_date == today
    ts = event_ts
    if timezone.is_naive(ts):
        ts = timezone.make_aware(ts, timezone.get_current_timezone())
    if att_date < today - timedelta(days=1):
        return False
    return (now - ts) <= _ATTENDANCE_ALERT_MAX_AGE


@receiver(post_save, sender=Attendance)
def dispatch_waba_on_attendance_save(sender, instance: Attendance, created: bool, **kwargs):
    """Send check-in / check-out notification to tagged WABA group when employee punches in/out."""
    if getattr(instance, '_skip_waba_notify', False):
        return
    if instance.status not in {Attendance.STATUS_PRESENT, Attendance.STATUS_HALF_DAY}:
        return

    prev_in = getattr(instance, '_prev_check_in_time', None)
    prev_out = getattr(instance, '_prev_check_out_time', None)
    prev_status = getattr(instance, '_prev_status', None)

    checked_in_now = (
        (prev_in is None and instance.check_in_time is not None)
        or (
            created
            and instance.check_in_time is None
            and instance.attendance_method != Attendance.METHOD_HARDWARE
            and instance.status in {Attendance.STATUS_PRESENT, Attendance.STATUS_HALF_DAY}
        )
        or (
            prev_status not in {Attendance.STATUS_PRESENT, Attendance.STATUS_HALF_DAY}
            and instance.check_in_time is None
            and instance.attendance_method != Attendance.METHOD_HARDWARE
            and not created
        )
    )
    checked_out_now = prev_out is None and instance.check_out_time is not None

    if checked_in_now and not _is_recent_attendance_event(instance.date, instance.check_in_time):
        logger.info(
            'Skipping stale WABA check-in alert for attendance_id=%s date=%s check_in=%s',
            instance.pk,
            instance.date,
            instance.check_in_time,
        )
        checked_in_now = False

    if checked_out_now and not _is_recent_attendance_event(instance.date, instance.check_out_time):
        logger.info(
            'Skipping stale WABA check-out alert for attendance_id=%s date=%s check_out=%s',
            instance.pk,
            instance.date,
            instance.check_out_time,
        )
        checked_out_now = False

    if not checked_in_now and not checked_out_now:
        return

    att_pk = instance.pk

    def _fire():
        try:
            fresh = Attendance.objects.select_related('employee', 'employee__mtshop_customer').filter(pk=att_pk).first()
            if not fresh:
                return
            if checked_in_now:
                notify_attendance_event(fresh, event_type='checkin')
            if checked_out_now:
                notify_attendance_event(fresh, event_type='checkout')
        except Exception:
            logger.exception('WABA attendance dispatch failed for attendance_id=%s', att_pk)

    transaction.on_commit(_fire)


@receiver(post_save, sender=CreditLedgerEntry)
def dispatch_waba_ledger_on_entry_save(sender, instance: CreditLedgerEntry, created: bool, **kwargs):
    """Auto-send customer's Credit Ledger PNG via WABA whenever a ledger entry is added or its amount changes."""
    if getattr(instance, '_skip_waba_ledger_notify', False):
        return
    update_fields = kwargs.get('update_fields')
    if not created and not (update_fields and 'amount' in update_fields):
        return
    customer_id = getattr(instance, 'customer_id', None)
    if not customer_id:
        return
    source_pos_invoice_id = getattr(instance, 'source_pos_invoice_id', None)

    def _send_ledger():
        try:
            cfg = WABAConfig.get_manish_traders_config()
            rules = cfg.rules or {}
            if not cfg.is_enabled or not bool(rules.get('auto_send_ledger_on_entry', True)):
                return
            if source_pos_invoice_id:
                from .models import WABADispatchLog

                deadline = time.monotonic() + 15.0
                while time.monotonic() < deadline:
                    inv_dispatched = (
                        WABADispatchLog.objects.filter(
                            event_type=WABADispatchLog.EVENT_POS_INVOICE,
                            dedupe_key__startswith=f'posinv:{source_pos_invoice_id}:',
                        )
                        .exclude(status='pending')
                        .exists()
                    )
                    if inv_dispatched:
                        time.sleep(1.0)
                        break
                    time.sleep(0.5)
            credit_customer = CreditCustomer.objects.filter(pk=customer_id).first()
            if not credit_customer:
                return
            latest_entry_id = (
                CreditLedgerEntry.objects.filter(customer_id=customer_id)
                .order_by('-id')
                .values_list('id', flat=True)
                .first()
                or 0
            )
            dedupe_cache_key = f'waba:ledger_recent:{credit_customer.id}:{credit_customer.balance}:{latest_entry_id}'
            if not cache.add(dedupe_cache_key, 1, timeout=60):
                return
            from .renderer import render_credit_ledger_pngs
            from .services import dispatch_credit_ledger_images

            pages = render_credit_ledger_pngs(credit_customer, only_last_page=True)
            if not pages:
                return
            retry_delays = (5.0, 15.0)
            for attempt in range(len(retry_delays) + 1):
                try:
                    logs = dispatch_credit_ledger_images(
                        credit_customer,
                        pages=pages,
                        custom_caption=None,
                        dry_run=False,
                        force=True,
                    )
                    if not logs or not any(
                        getattr(lg, 'status', '') in {'failed', 'logged_offline', 'pending'}
                        for lg in logs
                    ):
                        return
                    logger.warning(
                        'WABA auto-ledger dispatch attempt %s had retryable status for credit_customer_id=%s: %s',
                        attempt + 1,
                        customer_id,
                        [getattr(lg, 'status', '') for lg in logs],
                    )
                except Exception:
                    logger.exception(
                        'WABA auto-ledger dispatch attempt %s raised error for credit_customer_id=%s',
                        attempt + 1,
                        customer_id,
                    )
                if attempt < len(retry_delays):
                    time.sleep(retry_delays[attempt])
        except Exception:
            logger.exception('WABA auto-ledger dispatch failed for credit_customer_id=%s', customer_id)
        finally:
            close_old_connections()

    def _on_commit():
        t = threading.Thread(target=_send_ledger, daemon=True)
        t.start()

    transaction.on_commit(_on_commit)
