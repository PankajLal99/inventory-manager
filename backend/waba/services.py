"""Core WABA Group sync, check-in alerts, 10 AM stock broadcasts, payment reminders & invoice PNG delivery."""

from __future__ import annotations

import base64
import json
import logging
import os
import re
import urllib.error
import urllib.request
import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from .models import CustomerWABAGroup, WABAConfig, WABADispatchLog, WABAGroup

logger = logging.getLogger('backend.waba')

_MT_TOKENS_RE = re.compile(r'\b(?:MT|SHOP|MTSHOP|BOY|BOYS|SHOPBOY)\b', re.IGNORECASE)


def normalize_indian_phone(phone: str | None) -> str:
    if not phone:
        return ''
    digits = re.sub(r'\D', '', str(phone))
    if len(digits) >= 10:
        tail = digits[-10:]
        if tail[0] in '6789':
            return tail
    return ''


def normalize_person_name(name: str | None) -> str:
    cleaned = _MT_TOKENS_RE.sub(' ', str(name or ''))
    cleaned = re.sub(r'[^A-Za-z0-9\s]', ' ', cleaned)
    return ' '.join(cleaned.split()).strip().upper()


@transaction.atomic
def sync_mt_group_customers_and_employees() -> dict[str, Any]:
    """
    Ensure 1:1 relation between Customer (CustomerGroup 'MTSHOP') and salary_book.Employee.
    - Links unlinked Employees to matching MTSHOP Customers by 10-digit mobile or normalized name.
    - Creates an MTSHOP Customer if an active Employee has none.
    - Creates/links a salary_book.Employee for any active MTSHOP Customer with a valid phone and no Employee.
    - Backfills missing Customer.phone from Employee.mobile when non-conflicting.
    """
    from backend.parties.models import Customer, CustomerGroup
    from backend.salary_book.models import Employee

    mt_group, _ = CustomerGroup.objects.get_or_create(
        name='MTSHOP',
        defaults={'description': 'MT Shop / Salary Book Employees'},
    )

    mt_customers = list(
        Customer.objects.filter(customer_group=mt_group, is_active=True).order_by('id')
    )
    employees = list(Employee.objects.all().order_by('id'))

    linked_customer_ids = {e.mtshop_customer_id for e in employees if e.mtshop_customer_id}
    linked_pairs: list[dict[str, Any]] = []
    created_customers = 0
    created_employees = 0
    phones_backfilled = 0

    # Pass 1: Link every Employee without mtshop_customer
    for emp in employees:
        if emp.mtshop_customer_id:
            cust = emp.mtshop_customer
            emp_phone = normalize_indian_phone(emp.mobile)
            if cust and cust.customer_group_id != mt_group.id:
                cust.customer_group = mt_group
                cust._skip_waba_sync = True
                cust.save(update_fields=['customer_group', 'updated_at'])
            if cust and emp_phone and not cust.phone and not Customer.objects.filter(phone=emp_phone).exists():
                cust.phone = emp_phone
                cust._skip_waba_sync = True
                cust.save(update_fields=['phone', 'updated_at'])
                phones_backfilled += 1
            linked_pairs.append(
                {
                    'employee_id': emp.id,
                    'employee_code': emp.employee_id,
                    'employee_name': emp.name,
                    'customer_id': emp.mtshop_customer_id,
                    'customer_name': cust.name if cust else '',
                    'action': 'already_linked',
                }
            )
            continue

        emp_phone = normalize_indian_phone(emp.mobile)
        emp_norm = normalize_person_name(emp.name)
        matched = None

        if emp_phone:
            for c in mt_customers:
                if c.id in linked_customer_ids:
                    continue
                if normalize_indian_phone(c.phone) == emp_phone:
                    matched = c
                    break

        if matched is None and emp_norm:
            for c in mt_customers:
                if c.id in linked_customer_ids:
                    continue
                if normalize_person_name(c.name) == emp_norm:
                    matched = c
                    break

        action = 'linked_existing'
        if matched is None:
            # Also check if a Customer outside MTSHOP group exists with exact `<NAME> MT SHOP`
            candidate_name = f'{emp.name.strip().upper()} MT SHOP'
            matched = Customer.objects.filter(name__iexact=candidate_name).first()
            if matched and matched.id not in linked_customer_ids:
                matched.customer_group = mt_group
                matched._skip_waba_sync = True
                matched.save(update_fields=['customer_group', 'updated_at'])
                mt_customers.append(matched)
            else:
                phone_to_set = emp_phone or None
                if phone_to_set and Customer.objects.filter(phone=phone_to_set).exists():
                    phone_to_set = None
                matched = Customer(
                    name=candidate_name,
                    phone=phone_to_set,
                    customer_group=mt_group,
                    is_active=(emp.status == Employee.STATUS_ACTIVE),
                )
                matched._skip_waba_sync = True
                matched.save()
                mt_customers.append(matched)
                created_customers += 1
                action = 'created_customer'

        # Backfill phone on matched customer if blank and non-conflicting
        if emp_phone and not matched.phone and not Customer.objects.filter(phone=emp_phone).exists():
            matched.phone = emp_phone
            matched._skip_waba_sync = True
            matched.save(update_fields=['phone', 'updated_at'])
            phones_backfilled += 1

        emp.mtshop_customer = matched
        emp._skip_waba_sync = True
        emp.save(update_fields=['mtshop_customer', 'updated_at'])
        linked_customer_ids.add(matched.id)
        linked_pairs.append(
            {
                'employee_id': emp.id,
                'employee_code': emp.employee_id,
                'employee_name': emp.name,
                'customer_id': matched.id,
                'customer_name': matched.name,
                'action': action,
            }
        )

    # Pass 2: Any remaining active MTSHOP Customer without an Employee gets an Employee created
    for cust in mt_customers:
        if cust.id in linked_customer_ids:
            continue
        cust_phone = normalize_indian_phone(cust.phone)
        if not cust_phone:
            continue
        clean_emp_name = normalize_person_name(cust.name) or cust.name.strip()
        join_date = timezone.localtime(cust.created_at).date() if cust.created_at else timezone.localdate()
        new_emp = Employee(
            name=clean_emp_name,
            mobile=cust_phone,
            date_of_joining=join_date,
            monthly_salary=Decimal('0.00'),
            mtshop_customer=cust,
            status=Employee.STATUS_ACTIVE,
            notes='Auto-linked from MTSHOP Customer Group',
        )
        new_emp._skip_waba_sync = True
        new_emp.save()
        linked_customer_ids.add(cust.id)
        created_employees += 1
        linked_pairs.append(
            {
                'employee_id': new_emp.id,
                'employee_code': new_emp.employee_id,
                'employee_name': new_emp.name,
                'customer_id': cust.id,
                'customer_name': cust.name,
                'action': 'created_employee',
            }
        )

    return {
        'mt_group_id': mt_group.id,
        'mt_group_name': mt_group.name,
        'total_linked': len(linked_pairs),
        'created_customers': created_customers,
        'created_employees': created_employees,
        'phones_backfilled': phones_backfilled,
        'pairs': linked_pairs,
    }


def _intraflow_config() -> tuple[str, str]:
    db_url = ''
    db_pat = ''
    try:
        cfg = WABAConfig.get_manish_traders_config()
        rules = cfg.rules or {}
        db_url = str(rules.get('intraflow_api_url') or '').strip()
        db_pat = str(rules.get('intraflow_pat') or '').strip()
    except Exception:
        pass
    url = (
        db_url
        or os.environ.get('INTRAFLOW_API_URL')
        or os.environ.get('INTRAFLOW_URL')
        or 'http://127.0.0.1:8000'
    ).rstrip('/')
    token = (
        db_pat
        or os.environ.get('INTRAFLOW_PAT')
        or os.environ.get('INTRAFLOW_DISPATCH_TOKEN')
        or ''
    ).strip()
    return url, token


def verify_intraflow_credentials(base_url: str, pat: str) -> dict[str, Any]:
    """Verify IntraFlow API reachability and PAT validity via GET /api/v1/whatsapp/sessions."""
    target_url = (base_url or '').strip().rstrip('/')
    token = (pat or '').strip()
    if not target_url or not token:
        return {
            'connected': False,
            'http_status': None,
            'intraflow_api_url': target_url,
            'has_pat': bool(token),
            'error': 'IntraFlow API URL or PAT is not configured.',
        }
    req = urllib.request.Request(
        f'{target_url}/api/v1/whatsapp/sessions',
        headers={'Accept': 'application/json', 'Authorization': f'Bearer {token}'},
        method='GET',
    )
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            return {
                'connected': 200 <= resp.status < 300,
                'http_status': resp.status,
                'intraflow_api_url': target_url,
                'has_pat': True,
                'error': None,
            }
    except urllib.error.HTTPError as exc:
        err_txt = exc.read().decode('utf-8', errors='ignore')[:300]
        return {
            'connected': False,
            'http_status': exc.code,
            'intraflow_api_url': target_url,
            'has_pat': True,
            'error': err_txt or f'HTTP {exc.code}',
        }
    except Exception as exc:
        return {
            'connected': False,
            'http_status': None,
            'intraflow_api_url': target_url,
            'has_pat': True,
            'error': str(exc),
        }


def check_intraflow_connection() -> dict[str, Any]:
    """Check whether the currently configured IntraFlow URL & PAT are valid."""
    base_url, pat = _intraflow_config()
    return verify_intraflow_credentials(base_url, pat)


def dispatch_to_intraflow(
    *,
    event_type: str,
    waba_group: WABAGroup | None,
    message_text: str,
    dedupe_key: str = '',
    customer=None,
    employee=None,
    credit_invoice=None,
    payment_reminder=None,
    fallback_phone: str = '',
    image_png_bytes: bytes | None = None,
    image_filename: str = '',
    dry_run: bool = False,
    force: bool = False,
    bypass_rate_cap: bool = False,
) -> WABADispatchLog:
    """Send a WhatsApp group message (or PNG image + caption) via IntraFlow and log it."""
    if dedupe_key and not force and not dry_run:
        existing = WABADispatchLog.objects.filter(
            dedupe_key=dedupe_key,
            status__in=['sent', 'simulated', 'queued', 'queued_intraflow'],
        ).first()
        if existing:
            return existing

    recipient = ''
    if waba_group:
        recipient = (waba_group.group_jid or waba_group.group_link or '').strip()
    if not waba_group or not recipient:
        group_only = False
        try:
            group_only = bool((WABAConfig.get_manish_traders_config().rules or {}).get('group_only_no_1to1', False))
        except Exception:
            group_only = False
        if fallback_phone and not group_only:
            return dispatch_1to1_openwa(
                event_type=event_type,
                phone=fallback_phone,
                message_text=message_text,
                dedupe_key=dedupe_key,
                customer=customer,
                contact_name=customer.name if customer else '',
                image_png_bytes=image_png_bytes,
                image_filename=image_filename,
                dry_run=dry_run,
                force=force,
                bypass_rate_cap=bypass_rate_cap,
            )
        return WABADispatchLog.objects.create(
            event_type=event_type,
            dedupe_key=dedupe_key,
            waba_group=waba_group,
            customer=customer,
            employee=employee,
            credit_invoice=credit_invoice,
            payment_reminder=payment_reminder,
            recipient='',
            message_text=message_text,
            has_image=bool(image_png_bytes),
            status='skipped',
            provider_response={
                'reason': 'group_only_no_1to1_fallback' if group_only else 'No number or groups attached to customer',
            },
        )

    log_row = WABADispatchLog.objects.create(
        event_type=event_type,
        dedupe_key=dedupe_key,
        waba_group=waba_group,
        customer=customer,
        employee=employee,
        credit_invoice=credit_invoice,
        payment_reminder=payment_reminder,
        recipient=recipient,
        message_text=message_text,
        has_image=bool(image_png_bytes),
        status='dry_run' if dry_run else 'pending',
    )
    if dry_run:
        log_row.provider_response = {'dry_run': True, 'recipient': recipient}
        log_row.save(update_fields=['provider_response'])
        return log_row

    base_url, pat = _intraflow_config()
    payload: dict[str, Any] = {
        'event_type': event_type,
        'group_name': waba_group.name if waba_group else '',
        'group_jid': (waba_group.group_jid if waba_group else '') or '',
        'group_link': (waba_group.group_link if waba_group else '') or '',
        'tag': (waba_group.tag if waba_group else '') or event_type,
        'fallback_phone': '',
        'message': message_text,
    }
    if image_png_bytes:
        payload['image_base64'] = base64.b64encode(image_png_bytes).decode('ascii')
        payload['image_filename'] = image_filename or 'credit-invoice.png'
    if bypass_rate_cap:
        payload['bypass_rate_cap'] = True

    headers = {'Content-Type': 'application/json', 'Accept': 'application/json'}
    if pat:
        headers['Authorization'] = f'Bearer {pat}'

    req = urllib.request.Request(
        f'{base_url}/api/v1/whatsapp/groups/dispatch',
        data=json.dumps(payload).encode('utf-8'),
        headers=headers,
        method='POST',
    )
    try:
        with urllib.request.urlopen(req, timeout=45) as resp:
            resp_body = json.loads(resp.read().decode('utf-8') or '{}')
            inner = resp_body.get('provider_response') if isinstance(resp_body.get('provider_response'), dict) else {}
            if resp_body.get('status') == 'duplicate_blocked':
                log_row.status = 'skipped'
            elif inner.get('queued') is False or inner.get('openwa_note'):
                note_str = str(inner.get('openwa_note') or '')
                log_row.status = 'skipped' if ('not in group' in note_str or 'not an admin' in note_str) else 'failed'
            else:
                log_row.status = str(resp_body.get('status') or 'sent')
            log_row.provider_response = resp_body
            log_row.save(update_fields=['status', 'provider_response'])
    except urllib.error.HTTPError as exc:
        err_txt = exc.read().decode('utf-8', errors='ignore')[:400]
        log_row.status = 'failed'
        log_row.provider_response = {'http_status': exc.code, 'error': err_txt}
        log_row.save(update_fields=['status', 'provider_response'])
    except Exception as exc:
        log_row.status = 'logged_offline'
        log_row.provider_response = {'note': 'IntraFlow unreachable; stored in WABADispatchLog', 'error': str(exc)}
        log_row.save(update_fields=['status', 'provider_response'])
    return log_row


def format_whatsapp_phone(phone: str | None) -> str:
    """Return digits-only WhatsApp phone (prefixed with 91 for 10-digit Indian numbers), or ''."""
    if not phone:
        return ''
    indian10 = normalize_indian_phone(phone)
    if indian10:
        return f'91{indian10}'
    digits = re.sub(r'\D', '', str(phone))
    if 10 <= len(digits) <= 15:
        return digits
    return ''


def dispatch_1to1_openwa(
    *,
    event_type: str,
    phone: str | None,
    message_text: str,
    dedupe_key: str = '',
    customer=None,
    contact_name: str = '',
    image_png_bytes: bytes | None = None,
    image_filename: str = '',
    dry_run: bool = False,
    force: bool = False,
    bypass_rate_cap: bool = True,
) -> WABADispatchLog:
    """Send a 1:1 WhatsApp text message (and optional PNG image) via IntraFlow OpenWA."""
    if dedupe_key and not force and not dry_run:
        existing = WABADispatchLog.objects.filter(
            dedupe_key=dedupe_key,
            status__in=['sent', 'simulated', 'queued', 'queued_intraflow'],
        ).first()
        if existing:
            return existing

    formatted_phone = format_whatsapp_phone(phone)
    if not formatted_phone:
        return WABADispatchLog.objects.create(
            event_type=event_type,
            dedupe_key=dedupe_key,
            waba_group=None,
            customer=customer,
            recipient='',
            message_text=message_text,
            has_image=bool(image_png_bytes),
            status='skipped',
            provider_response={
                'code': 'no_number_or_groups_attached_to_customer',
                'reason': 'No number or groups attached to customer',
            },
        )

    log_row = WABADispatchLog.objects.create(
        event_type=event_type,
        dedupe_key=dedupe_key,
        waba_group=None,
        customer=customer,
        recipient=formatted_phone,
        message_text=message_text,
        has_image=bool(image_png_bytes),
        status='dry_run' if dry_run else 'pending',
    )
    if dry_run:
        log_row.provider_response = {'dry_run': True, 'recipient': formatted_phone, 'channel': 'openwa_1to1'}
        log_row.save(update_fields=['provider_response'])
        return log_row

    base_url, pat = _intraflow_config()
    payload: dict[str, Any] = {
        'to': formatted_phone,
        'text': message_text,
        'message': message_text,
        'contact_name': contact_name or (customer.name if customer else ''),
        'bypass_rate_cap': bypass_rate_cap,
    }
    if image_png_bytes:
        payload['file_base64'] = base64.b64encode(image_png_bytes).decode('ascii')
        payload['filename'] = image_filename or 'invoice.png'
        payload['mimetype'] = 'image/png'

    headers = {'Content-Type': 'application/json', 'Accept': 'application/json'}
    if pat:
        headers['Authorization'] = f'Bearer {pat}'

    req = urllib.request.Request(
        f'{base_url}/api/v1/whatsapp/openwa/send',
        data=json.dumps(payload).encode('utf-8'),
        headers=headers,
        method='POST',
    )
    try:
        with urllib.request.urlopen(req, timeout=45) as resp:
            resp_body = json.loads(resp.read().decode('utf-8') or '{}')
            inner = resp_body.get('provider_response') if isinstance(resp_body.get('provider_response'), dict) else {}
            if resp_body.get('status') == 'duplicate_blocked':
                log_row.status = 'skipped'
            elif inner.get('queued') is False:
                log_row.status = 'failed'
            else:
                log_row.status = str(resp_body.get('status') or 'sent')
            log_row.provider_response = resp_body
            log_row.save(update_fields=['status', 'provider_response'])
    except urllib.error.HTTPError as exc:
        err_txt = exc.read().decode('utf-8', errors='ignore')[:400]
        log_row.status = 'failed'
        log_row.provider_response = {'http_status': exc.code, 'error': err_txt}
        log_row.save(update_fields=['status', 'provider_response'])
    except Exception as exc:
        log_row.status = 'logged_offline'
        log_row.provider_response = {'note': 'IntraFlow unreachable; stored in WABADispatchLog', 'error': str(exc)}
        log_row.save(update_fields=['status', 'provider_response'])
    return log_row


ATTENDANCE_TAGS = {'attendance', 'checkin', 'check_in', 'attendance_checkin', 'mt_attendance', 'mt_group'}
SALARY_TAGS = {'salary'}
MT_GROUP_TAGS = {'mt_group'}
INVOICE_TAGS = {'credit_invoice', 'invoice', 'bill', 'billing'}
LEDGER_TAGS = {'ledger'}
REMINDER_TAGS = {'payment_reminder', 'reminder', 'collection', 'payment'}
STOCK_TAGS = {'stock', 'stock_update', 'morning_stock', 'catalog'}

DEFAULT_ROUTING_TAGS: dict[str, list[str]] = {
    'attendance': sorted(ATTENDANCE_TAGS),
    'salary': sorted(SALARY_TAGS),
    'mt_group': sorted(MT_GROUP_TAGS),
    'invoice': sorted(INVOICE_TAGS),
    'ledger': sorted(LEDGER_TAGS),
    'reminder': sorted(REMINDER_TAGS),
    'stock': sorted(STOCK_TAGS),
}


def get_routing_tags(category: str) -> set[str]:
    """Return dynamic routing tags for `category` from WABAConfig.rules['routing_tags'], falling back to defaults."""
    defaults = set(DEFAULT_ROUTING_TAGS.get(category, ()))
    try:
        cfg = WABAConfig.get_manish_traders_config()
        rt = (cfg.rules or {}).get('routing_tags')
        if isinstance(rt, dict) and category in rt:
            raw = rt[category]
            if isinstance(raw, str):
                items = [s.strip().lower() for s in raw.split(',') if s.strip()]
                return set(items)
            if isinstance(raw, (list, tuple, set)):
                return {str(s).strip().lower() for s in raw if str(s).strip()}
    except Exception:
        pass
    return defaults


def check_group_membership_via_intraflow(group_link: str = '', group_name: str = '') -> dict[str, Any]:
    """Ask IntraFlow if our WhatsApp session is already a member of the group and extract its @g.us JID."""
    base_url, pat = _intraflow_config()
    headers = {'Content-Type': 'application/json', 'Accept': 'application/json'}
    if pat:
        headers['Authorization'] = f'Bearer {pat}'
    req = urllib.request.Request(
        f'{base_url}/api/v1/whatsapp/groups/check-invite',
        data=json.dumps({'group_link': group_link or '', 'group_name': group_name or ''}).encode('utf-8'),
        headers=headers,
        method='POST',
    )
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            return json.loads(resp.read().decode('utf-8') or '{}')
    except Exception as exc:
        return {
            'is_member': False,
            'group_jid': '',
            'group_name': group_name,
            'message': f'Could not reach IntraFlow to check group membership: {exc}',
        }


def resolve_customer_groups_for_tag(customer, accepted_tags: set[str], flag_field: str | None = None) -> list[WABAGroup]:
    """Return active WABAGroups linked to `customer` matching `accepted_tags` or boolean `flag_field`."""
    if not customer:
        return []
    links = list(
        CustomerWABAGroup.objects.select_related('waba_group').filter(
            customer=customer,
            is_active=True,
            waba_group__is_active=True,
        )
    )
    groups: list[WABAGroup] = []
    seen_ids: set[int] = set()
    for link in links:
        if link.waba_group.only_active_customers and not customer.is_active:
            continue
        link_tag = str(link.tag or '').strip().lower()
        grp_tags = link.waba_group.all_tags_lower()
        flag_ok = bool(getattr(link, flag_field, False)) if flag_field else False
        if flag_ok or link_tag in accepted_tags or bool(grp_tags & accepted_tags):
            if link.waba_group_id not in seen_ids:
                seen_ids.add(link.waba_group_id)
                groups.append(link.waba_group)
    return groups


class _SafeTemplateDict(dict):
    def __missing__(self, key):
        return ''


def _randomize_or_improve_message(text: str) -> str:
    """Optionally polish/vary message phrasing when WABAConfig.rules['ai_message_randomizer_enabled'] is True."""
    import random
    if not text:
        return text
    try:
        cfg = WABAConfig.get_manish_traders_config()
        enabled = bool((cfg.rules or {}).get('ai_message_randomizer_enabled', False))
    except Exception:
        enabled = False
    if not enabled:
        return text

    # Optional LLM polish if OPENAI_API_KEY is configured in environment
    api_key = os.environ.get('OPENAI_API_KEY', '').strip()
    if api_key:
        try:
            req = urllib.request.Request(
                'https://api.openai.com/v1/chat/completions',
                data=json.dumps({
                    'model': os.environ.get('OPENAI_WABA_MODEL', 'gpt-4o-mini'),
                    'temperature': 0.7,
                    'max_tokens': 250,
                    'messages': [
                        {
                            'role': 'system',
                            'content': (
                                'Lightly vary and polish this WhatsApp shop notification so it sounds warm and natural. '
                                'Preserve all names, numbers, ticket barcodes, invoice numbers, amounts, and dates verbatim.'
                            ),
                        },
                        {'role': 'user', 'content': text},
                    ],
                }).encode('utf-8'),
                headers={'Content-Type': 'application/json', 'Authorization': f'Bearer {api_key}'},
                method='POST',
            )
            with urllib.request.urlopen(req, timeout=4) as resp:
                data = json.loads(resp.read().decode('utf-8') or '{}')
                choices = data.get('choices') or []
                if choices:
                    polished = str((choices[0].get('message') or {}).get('content') or '').strip()
                    if polished:
                        return polished
        except Exception:
            pass

    # Built-in natural phrasing randomizer (zero-latency fallback)
    out = text
    for prefix in ('Hi *', 'Hello *', 'Namaste *'):
        if out.startswith(prefix):
            alt = random.choice(['Hi *', 'Hello *', 'Namaste *', 'Dear *'])
            out = alt + out[len(prefix):]
            break
    closings = [
        'We will keep you updated as your repair progresses.',
        'We will keep you posted with every update on your repair.',
        'You will receive live updates here as work progresses.',
    ]
    if closings[0] in out:
        out = out.replace(closings[0], random.choice(closings))
    thanks = [
        '🙏 Thank you for choosing Manish Traders!',
        '🙏 Thanks for trusting Manish Traders!',
        '🙏 We appreciate your visit to Manish Traders!',
    ]
    if thanks[0] in out:
        out = out.replace(thanks[0], random.choice(thanks))
    return out


def _render_waba_template(template_key: str, context: dict[str, Any]) -> str:
    """Render a customizable WABA message template from WABAConfig.rules['message_templates'] with safe fallback."""
    from .models import DEFAULT_MANISH_TRADERS_RULES
    defaults = DEFAULT_MANISH_TRADERS_RULES.get('message_templates') or {}
    raw_tpl = ''
    try:
        cfg = WABAConfig.get_manish_traders_config()
        tpl_map = (cfg.rules or {}).get('message_templates')
        if isinstance(tpl_map, dict):
            raw_tpl = str(tpl_map.get(template_key) or '').strip()
    except Exception:
        pass
    if not raw_tpl:
        raw_tpl = str(defaults.get(template_key) or '').strip()
    if not raw_tpl:
        return ''
    rendered = raw_tpl.format_map(_SafeTemplateDict(context))
    # Remove blank lines where optional placeholders (like booking_amount/delivery_date) were empty
    cleaned_lines = [ln for ln in rendered.splitlines() if ln.strip() and not ln.strip().endswith(': Rs.') and not ln.strip().endswith(':')]
    return _randomize_or_improve_message('\n'.join(cleaned_lines).strip())


def notify_attendance_event(
    attendance,
    *,
    event_type: str = 'checkin',
    dry_run: bool = False,
    force: bool = False,
) -> list[WABADispatchLog]:
    """Notify linked WABAGroups when an MT Employee checks in or checks out."""
    from backend.salary_book.models import Employee

    employee = attendance.employee
    if employee.status != Employee.STATUS_ACTIVE:
        return []
    customer = employee.mtshop_customer
    groups = resolve_customer_groups_for_tag(customer, get_routing_tags('attendance'), flag_field='notify_on_checkin')

    # Also include any global auto_send_attendance WABAGroup (e.g. main MT Staff Attendance group)
    for grp in WABAGroup.objects.filter(is_active=True, auto_send_attendance=True):
        if grp.only_active_customers and customer is not None and not customer.is_active:
            continue
        if all(g.id != grp.id for g in groups):
            groups.append(grp)

    if not groups:
        return []

    is_checkout = event_type.lower() in {'checkout', 'check_out', 'out'}
    ts = attendance.check_out_time if is_checkout else attendance.check_in_time
    if ts is not None and timezone.is_aware(ts):
        time_str = timezone.localtime(ts).strftime('%I:%M %p IST')
    elif ts is not None:
        time_str = ts.strftime('%I:%M %p')
    else:
        time_str = timezone.localtime(timezone.now()).strftime('%I:%M %p IST')

    if is_checkout:
        hrs = round((attendance.worked_minutes or 0) / 60.0, 2)
        ev_code = WABADispatchLog.EVENT_CHECKOUT
        msg = _render_waba_template(
            'attendance_checkout',
            {
                'employee_name': employee.name,
                'employee_code': employee.employee_id,
                'date': attendance.date.strftime('%d %b %Y'),
                'time': time_str,
                'worked_hours': hrs,
            },
        )
    else:
        ev_code = WABADispatchLog.EVENT_CHECKIN
        msg = _render_waba_template(
            'attendance_checkin',
            {
                'employee_name': employee.name,
                'employee_code': employee.employee_id,
                'date': attendance.date.strftime('%d %b %Y'),
                'time': time_str,
                'worked_hours': '',
            },
        )

    logs: list[WABADispatchLog] = []
    for grp in groups:
        dedupe = f'att:{employee.id}:{attendance.date.isoformat()}:{ev_code}:grp:{grp.id}'
        log_row = dispatch_to_intraflow(
            event_type=ev_code,
            waba_group=grp,
            message_text=msg,
            dedupe_key=dedupe,
            customer=customer,
            employee=employee,
            fallback_phone='',
            dry_run=dry_run,
            force=force,
            bypass_rate_cap=True,
        )
        logs.append(log_row)
    return logs


def build_stock_message_for_filter(*, categories=None, brands=None, group_name: str = '') -> tuple[str, int]:
    """Build customer-safe morning stock summary (strictly no purchase costs or barcodes)."""
    from backend.catalog.models import Product
    from backend.inventory.models import Stock

    qs = Product.objects.filter(is_active=True).select_related('category', 'brand')
    cat_list = list(categories or [])
    brand_list = list(brands or [])
    if cat_list and brand_list:
        qs = qs.filter(Q(category__in=cat_list) | Q(brand__in=brand_list))
    elif cat_list:
        qs = qs.filter(category__in=cat_list)
    elif brand_list:
        qs = qs.filter(brand__in=brand_list)

    products = list(qs.order_by('name')[:150])
    if not products:
        scope_lbl = ', '.join([c.name for c in cat_list] + [b.name for b in brand_list]) or 'Selected Catalog'
        return f'📦 *Manish Traders Morning Stock Update ({scope_lbl})*\nNo active products matched right now.', 0

    prod_ids = [p.id for p in products]
    stock_totals: dict[int, int] = {}
    for row in Stock.objects.filter(product_id__in=prod_ids):
        avail = max(0, int((row.quantity or 0) - (row.reserved_quantity or 0)))
        stock_totals[row.product_id] = stock_totals.get(row.product_id, 0) + avail

    in_stock_lines: list[str] = []
    for p in products:
        qty = stock_totals.get(p.id, 0)
        if qty <= 0 and len(products) > 15:
            continue
        brand_tag = f' [{p.brand.name}]' if p.brand_id and p.brand else ''
        qty_badge = f'{qty} pcs' if qty > 0 else 'Available on order'
        in_stock_lines.append(f'• *{p.name}*{brand_tag} — {qty_badge}')
        if len(in_stock_lines) >= 28:
            break

    if not in_stock_lines:
        for p in products[:15]:
            in_stock_lines.append(f'• *{p.name}* — Enquire for stock')

    scope_bits = []
    if cat_list:
        scope_bits.append('Categories: ' + ', '.join(c.name for c in cat_list))
    if brand_list:
        scope_bits.append('Brands: ' + ', '.join(b.name for b in brand_list))
    scope_header = ' | '.join(scope_bits) or group_name or 'Daily Stock'
    today_str = timezone.localdate().strftime('%d %b %Y')

    header = (
        f'📦 *Manish Traders — 10:00 AM Stock Update*\n'
        f'🗓️ {today_str} · _{scope_header}_\n\n'
    )
    footer = '\n\n💬 Reply in group or message +91 91836 35300 to place your order!'
    return header + '\n'.join(in_stock_lines) + footer, len(in_stock_lines)


def build_and_dispatch_stock_updates(
    *,
    waba_group_id: int | None = None,
    category_id: int | None = None,
    brand_id: int | None = None,
    only_due_morning: bool = False,
    dry_run: bool = False,
    force: bool = False,
) -> list[dict[str, Any]]:
    """Generate and post stock updates to linked Category / Brand WABAGroups."""
    from backend.catalog.models import Brand, Category

    today = timezone.localdate()
    results: list[dict[str, Any]] = []

    if waba_group_id:
        groups = list(WABAGroup.objects.filter(pk=waba_group_id, is_active=True))
    elif category_id or brand_id:
        q = Q()
        if category_id:
            q |= Q(categories__id=category_id)
        if brand_id:
            q |= Q(brands__id=brand_id)
        groups = list(WABAGroup.objects.filter(q, is_active=True).distinct())
        if not groups:
            cats = list(Category.objects.filter(pk=category_id)) if category_id else []
            brs = list(Brand.objects.filter(pk=brand_id)) if brand_id else []
            msg, cnt = build_stock_message_for_filter(categories=cats, brands=brs)
            return [{'group_id': None, 'group_name': 'Preview Only', 'items_count': cnt, 'message': msg, 'status': 'preview'}]
    else:
        qs = WABAGroup.objects.filter(is_active=True)
        if only_due_morning:
            qs = qs.filter(auto_post_stock_morning=True)
        groups = [g for g in qs if g.categories.exists() or g.brands.exists() or g.auto_post_stock_morning]

    for grp in groups:
        if only_due_morning and not force and grp.last_stock_posted_date == today:
            continue
        cats = list(grp.categories.filter(is_active=True))
        brs = list(grp.brands.filter(is_active=True))
        if category_id:
            cats = [c for c in cats if c.id == category_id] or list(Category.objects.filter(pk=category_id))
        if brand_id:
            brs = [b for b in brs if b.id == brand_id] or list(Brand.objects.filter(pk=brand_id))
        msg, cnt = build_stock_message_for_filter(categories=cats, brands=brs, group_name=grp.name)
        dedupe = f'stock:{grp.id}:{today.isoformat()}'
        log_row = dispatch_to_intraflow(
            event_type=WABADispatchLog.EVENT_STOCK,
            waba_group=grp,
            message_text=msg,
            dedupe_key=dedupe,
            dry_run=dry_run,
            force=force,
        )
        if not dry_run and log_row.status in {'sent', 'simulated', 'queued_intraflow', 'logged_offline'}:
            grp.last_stock_posted_date = today
            grp.save(update_fields=['last_stock_posted_date', 'updated_at'])
        results.append(
            {
                'log_id': log_row.id,
                'group_id': grp.id,
                'group_name': grp.name,
                'items_count': cnt,
                'status': log_row.status,
                'message': msg,
            }
        )
    return results


def dispatch_payment_reminder(reminder, *, dry_run: bool = False, force: bool = True) -> list[WABADispatchLog]:
    """Send a payment reminder for `parties.PaymentReminder` to the customer's WABA group or phone."""
    customer = reminder.customer
    if not customer:
        return []
    groups = resolve_customer_groups_for_tag(customer, get_routing_tags('reminder'), flag_field='notify_on_reminder')
    msg = (
        f'🔔 *Payment Reminder — Manish Traders*\n'
        f'👤 Customer: *{customer.name}*\n'
        f'💰 Amount Due: *Rs. {Decimal(str(reminder.due_amount)):,.2f}*\n'
        f'📅 Due Date: *{reminder.due_date.strftime("%d %b %Y")}*\n\n'
        f'Kindly arrange payment at your earliest convenience or reply with payment confirmation. Thank you!'
    )
    logs: list[WABADispatchLog] = []
    if not groups:
        return []
    for grp in groups:
        dedupe = f'rem:{reminder.id}:{date.today().isoformat()}:grp:{grp.id}'
        log_row = dispatch_to_intraflow(
            event_type=WABADispatchLog.EVENT_REMINDER,
            waba_group=grp,
            message_text=msg,
            dedupe_key=dedupe,
            customer=customer,
            payment_reminder=reminder,
            fallback_phone='',
            dry_run=dry_run,
            force=force,
        )
        logs.append(log_row)
    return logs


def resolve_party_customer_for_credit_invoice(invoice):
    """Resolve `parties.Customer` from `CreditInvoice.customer` (`linked_customer` or phone/name)."""
    from backend.parties.models import Customer

    cred_cust = invoice.customer
    if getattr(cred_cust, 'linked_customer_id', None):
        return cred_cust.linked_customer
    phone = normalize_indian_phone(getattr(cred_cust, 'phone', None))
    if phone:
        found = Customer.objects.filter(phone__endswith=phone, is_active=True).first()
        if found:
            return found
    if getattr(cred_cust, 'name', None):
        return Customer.objects.filter(name__iexact=cred_cust.name.strip(), is_active=True).first()
    return None


def count_invoice_photo_targets(invoice) -> int:
    """How many WABAGroups would receive this invoice's Photo (lets the UI skip rendering when 0)."""
    party_customer = resolve_party_customer_for_credit_invoice(invoice)
    return len(resolve_customer_groups_for_tag(party_customer, get_routing_tags('invoice'), flag_field='notify_on_invoice'))


def save_invoice_snapshots(invoice, pages: list[bytes]):
    """Persist the browser-rendered Photo pages (replaces any previous snapshot for this invoice)."""
    from django.core.files.base import ContentFile
    from .models import CreditInvoiceSnapshot

    for old in CreditInvoiceSnapshot.objects.filter(invoice=invoice):
        if old.image:
            old.image.delete(save=False)
        old.delete()
    total = len(pages)
    saved = []
    for idx, png in enumerate(pages, start=1):
        snap = CreditInvoiceSnapshot(invoice=invoice, part_index=idx, part_count=total, size_bytes=len(png))
        snap.image.save(f'invoice-{invoice.invoice_number}-p{idx}.png', ContentFile(png), save=False)
        snap.save()
        saved.append(snap)
    return saved


def stored_invoice_pages(invoice) -> list[bytes]:
    return [s.read_bytes() for s in invoice.waba_snapshots.all().order_by('part_index') if s.image]


def dispatch_credit_invoice_image(
    invoice,
    *,
    pages: list[bytes] | None = None,
    waba_group_id: int | None = None,
    dry_run: bool = False,
    force: bool = False,
) -> list[WABADispatchLog]:
    """Send the invoice's UI-generated Photo page(s) to the customer's linked WABAGroup(s).

    Images are never rendered on the server: pass `pages` (fresh upload) or the
    previously stored snapshot pages are used. With neither, nothing is sent.
    """
    if pages is None:
        pages = stored_invoice_pages(invoice)
    if not pages:
        return []

    party_customer = resolve_party_customer_for_credit_invoice(invoice)
    if waba_group_id:
        groups = list(WABAGroup.objects.filter(pk=waba_group_id, is_active=True))
    else:
        groups = resolve_customer_groups_for_tag(party_customer, get_routing_tags('invoice'))
        inv_type = (getattr(invoice, 'invoice_type', None) or '').strip().lower()
        if not groups and inv_type != 'credit':
            groups = resolve_customer_groups_for_tag(party_customer, get_routing_tags('mt_group'), flag_field='notify_on_invoice')

    if not groups:
        return []

    base_caption = (
        f'🧾 *Credit Invoice #{invoice.invoice_number} — Manish Traders*\n'
        f'👤 Customer: *{invoice.customer.name}*\n'
        f'💵 Invoice Amount: *Rs. {Decimal(str(invoice.total)):,.2f}*'
    )
    total = len(pages)
    logs: list[WABADispatchLog] = []
    for grp in groups:
        for idx, png_bytes in enumerate(pages, start=1):
            caption = base_caption if idx == 1 else f'🧾 Invoice #{invoice.invoice_number} — page {idx} of {total}'
            if idx == 1 and total > 1:
                caption += f'\n📄 Page 1 of {total}'
            log_row = dispatch_to_intraflow(
                event_type=WABADispatchLog.EVENT_INVOICE,
                waba_group=grp,
                message_text=caption,
                dedupe_key=f'credinv:{invoice.id}:grp:{grp.id}:p{idx}',
                customer=party_customer,
                credit_invoice=invoice,
                fallback_phone=invoice.customer.phone or (party_customer.phone if party_customer else '') or '',
                image_png_bytes=png_bytes,
                image_filename=f'invoice-{invoice.invoice_number}-p{idx}.png',
                dry_run=dry_run,
                force=force,
            )
            logs.append(log_row)
    return logs


def _resolve_party_customer_for_credit_customer(cred_cust):
    from backend.parties.models import Customer

    if getattr(cred_cust, 'linked_customer_id', None):
        return cred_cust.linked_customer
    phone = normalize_indian_phone(getattr(cred_cust, 'phone', None))
    if phone:
        found = Customer.objects.filter(phone__endswith=phone, is_active=True).first()
        if found:
            return found
    if getattr(cred_cust, 'name', None):
        return Customer.objects.filter(name__iexact=cred_cust.name.strip(), is_active=True).first()
    return None


def resolve_global_mt_groups() -> list[WABAGroup]:
    """Return all active WABAGroups tagged with `mt_group` (primary or extra_tags)."""
    groups: list[WABAGroup] = []
    mt_tags = get_routing_tags('mt_group')
    for grp in WABAGroup.objects.filter(is_active=True).order_by('id'):
        if grp.all_tags_lower() & mt_tags:
            groups.append(grp)
    return groups


def dispatch_credit_ledger_images(
    credit_customer,
    *,
    pages: list[bytes],
    waba_group_id: int | None = None,
    custom_caption: str | None = None,
    dry_run: bool = False,
    force: bool = True,
    bypass_rate_cap: bool = False,
) -> list[WABADispatchLog]:
    """Send multi-page Credit Ledger PNG snapshots to the customer's linked WABAGroup(s) and log every page."""
    if not pages:
        return []
    party_customer = _resolve_party_customer_for_credit_customer(credit_customer)
    if waba_group_id:
        groups = list(WABAGroup.objects.filter(pk=waba_group_id, is_active=True))
    else:
        groups = resolve_customer_groups_for_tag(party_customer, get_routing_tags('ledger'))
        if not groups:
            fallback_tags = get_routing_tags('invoice') | get_routing_tags('reminder')
            groups = resolve_customer_groups_for_tag(
                party_customer, fallback_tags, flag_field='notify_on_invoice'
            )
        if not groups:
            fallback_tags = get_routing_tags('invoice') | get_routing_tags('reminder')
            groups = resolve_customer_groups_for_tag(
                party_customer, fallback_tags, flag_field='notify_on_reminder'
            )
    if not groups:
        return []

    total = len(pages)
    bal = Decimal(str(getattr(credit_customer, 'balance', 0) or 0)).quantize(Decimal('0.01'))
    abs_bal = abs(bal)
    abs_bal_str = str(int(abs_bal)) if abs_bal == abs_bal.to_integral_value() else f'{abs_bal:.2f}'
    if custom_caption is not None:
        base_caption = custom_caption
    elif bal < 0:
        base_caption = f'*ADVANCE-{abs_bal_str}*'
    else:
        base_caption = f'*BAL-{abs_bal_str}*'
    now_local = timezone.localtime()
    today_str = now_local.date().isoformat()
    stamp = now_local.strftime('%y%m%d%H%M%S')
    uid = uuid.uuid4().hex[:6]
    logs: list[WABADispatchLog] = []
    for grp in groups:
        for idx, png_bytes in enumerate(pages, start=1):
            if custom_caption is not None:
                caption = base_caption if idx == 1 else ''
            else:
                caption = base_caption if idx == 1 else f'📒 Credit Ledger ({credit_customer.name}) — page {idx} of {total}'
                if idx == 1 and total > 1:
                    caption += f'\n📄 Page 1 of {total}'
            logs.append(
                dispatch_to_intraflow(
                    event_type=WABADispatchLog.EVENT_LEDGER,
                    waba_group=grp,
                    message_text=caption,
                    dedupe_key=f'credledger:{credit_customer.id}:{today_str}:grp:{grp.id}:p{idx}',
                    customer=party_customer,
                    fallback_phone=getattr(credit_customer, 'phone', '') or (party_customer.phone if party_customer else '') or '',
                    image_png_bytes=png_bytes,
                    image_filename=f'credit-ledger-{credit_customer.id}-{stamp}-{uid}-p{idx}.png',
                    dry_run=dry_run,
                    force=force,
                    bypass_rate_cap=bypass_rate_cap,
                )
            )
    return logs


def dispatch_pos_invoice_images(
    invoice,
    *,
    pages: list[bytes],
    waba_group_id: int | None = None,
    include_caption: bool = False,
    dry_run: bool = False,
    force: bool = True,
) -> list[WABADispatchLog]:
    """Send multi-page POS Invoice PNG snapshots to the customer's linked WABAGroup(s) and log every page."""
    if not pages:
        return []
    party_customer = getattr(invoice, 'customer', None)
    inv_type = (getattr(invoice, 'invoice_type', None) or '').strip().lower()
    is_cash_upi_mixed = inv_type in {'cash', 'upi', 'mixed'} and not bool(getattr(invoice, 'is_replacement_return', False))
    if waba_group_id:
        groups = list(WABAGroup.objects.filter(pk=waba_group_id, is_active=True))
    elif is_cash_upi_mixed:
        # Never send Cash/UPI/Mixed bills to customer WhatsApp groups; only send 1:1 if customer has a phone number.
        groups = []
    else:
        groups = resolve_customer_groups_for_tag(party_customer, get_routing_tags('invoice'))
        if not groups and inv_type != 'credit':
            groups = resolve_customer_groups_for_tag(party_customer, get_routing_tags('mt_group'), flag_field='notify_on_invoice')
    total = len(pages)
    cust_name = party_customer.name if party_customer else (getattr(invoice, 'customer_name', '') or 'Customer')
    if not groups:
        phone = format_whatsapp_phone(party_customer.phone if party_customer else '')
        if not phone:
            return [
                WABADispatchLog.objects.create(
                    event_type=WABADispatchLog.EVENT_POS_INVOICE,
                    dedupe_key=f'posinv:{invoice.id}:skipped:no_number_or_group',
                    customer=party_customer,
                    recipient='',
                    message_text='',
                    has_image=bool(pages),
                    status='skipped',
                    provider_response={
                        'code': 'no_number_or_groups_attached_to_customer',
                        'reason': 'No number or groups attached to customer',
                        'invoice_number': invoice.invoice_number,
                    },
                )
            ]
        phone_base_caption = (
            f'Hi *{cust_name}*,\n'
            f'Thank you for shopping at Manish Traders!\n'
            f'🧾 *Invoice #{invoice.invoice_number}*\n'
            f'💵 Total Amount: *Rs. {Decimal(str(invoice.total)):,.2f}*'
        )
        phone_logs: list[WABADispatchLog] = []
        for idx, png_bytes in enumerate(pages, start=1):
            caption = phone_base_caption if idx == 1 else f'🧾 Invoice #{invoice.invoice_number} — page {idx} of {total}'
            if idx == 1 and total > 1:
                caption += f'\n📄 Page 1 of {total}'
            phone_logs.append(
                dispatch_1to1_openwa(
                    event_type=WABADispatchLog.EVENT_POS_INVOICE,
                    phone=phone,
                    message_text=caption,
                    dedupe_key=f'posinv:{invoice.id}:phone:{phone}:p{idx}',
                    customer=party_customer,
                    contact_name=cust_name,
                    image_png_bytes=png_bytes,
                    image_filename=f'invoice-{invoice.invoice_number}-p{idx}.png',
                    dry_run=dry_run,
                    force=force,
                )
            )
        return phone_logs

    base_caption = ''
    if include_caption:
        base_caption = (
            f'🧾 *Invoice #{invoice.invoice_number} — Manish Traders*\n'
            f'👤 Customer: *{cust_name}*\n'
            f'💵 Invoice Amount: *Rs. {Decimal(str(invoice.total)):,.2f}*'
        )
    logs: list[WABADispatchLog] = []
    for grp in groups:
        for idx, png_bytes in enumerate(pages, start=1):
            caption = ''
            if include_caption:
                caption = base_caption if idx == 1 else f'🧾 Invoice #{invoice.invoice_number} — page {idx} of {total}'
                if idx == 1 and total > 1:
                    caption += f'\n📄 Page 1 of {total}'
            logs.append(
                dispatch_to_intraflow(
                    event_type=WABADispatchLog.EVENT_POS_INVOICE,
                    waba_group=grp,
                    message_text=caption,
                    dedupe_key=f'posinv:{invoice.id}:grp:{grp.id}:p{idx}',
                    customer=party_customer,
                    fallback_phone=(party_customer.phone if party_customer else '') or '',
                    image_png_bytes=png_bytes,
                    image_filename=f'invoice-{invoice.invoice_number}-p{idx}.png',
                    dry_run=dry_run,
                    force=force,
                )
            )
    return logs


def dispatch_pos_pending_images(
    invoice,
    *,
    pages: list[bytes],
    waba_group_id: int | None = None,
    dry_run: bool = False,
    force: bool = False,
    bypass_rate_cap: bool = False,
) -> list[WABADispatchLog]:
    """Send quantity-only Pending POS Invoice PNG(s) to the customer's linked `mt_group` WABAGroup(s) (1:1, never global broadcast)."""
    if not pages:
        return []
    party_customer = getattr(invoice, 'customer', None)
    if waba_group_id:
        groups = list(WABAGroup.objects.filter(pk=waba_group_id, is_active=True))
    else:
        groups = resolve_customer_groups_for_tag(party_customer, get_routing_tags('mt_group'))
    if not groups:
        return [
            WABADispatchLog.objects.create(
                event_type=WABADispatchLog.EVENT_POS_PENDING,
                dedupe_key=f'pospending:{invoice.id}:skipped:no_mt_group',
                customer=party_customer,
                recipient='',
                message_text='',
                has_image=bool(pages),
                status='skipped',
                provider_response={'reason': 'no_active_linked_mt_group_for_customer', 'invoice_number': invoice.invoice_number},
            )
        ]

    today_str = timezone.localdate().isoformat()
    logs: list[WABADispatchLog] = []
    for grp in groups:
        for idx, png_bytes in enumerate(pages, start=1):
            logs.append(
                dispatch_to_intraflow(
                    event_type=WABADispatchLog.EVENT_POS_PENDING,
                    waba_group=grp,
                    message_text='',
                    dedupe_key=f'pospending:{invoice.id}:{today_str}:grp:{grp.id}:p{idx}',
                    customer=party_customer,
                    fallback_phone=(party_customer.phone if party_customer else '') or '',
                    image_png_bytes=png_bytes,
                    image_filename=f'pending-{invoice.invoice_number}-p{idx}.png',
                    dry_run=dry_run,
                    force=force,
                    bypass_rate_cap=bypass_rate_cap,
                )
            )
    return logs


REPAIR_STATUS_LABELS = {
    'received': 'Received',
    'work_in_progress': 'Work in Progress',
    'done': 'Done (Ready for Pickup)',
    'delivered': 'Delivered',
    'not_repaired': 'Not Repaired',
    'cancelled': 'Cancelled',
}


def dispatch_repair_status_update(
    repair,
    *,
    event_kind: str = 'status_change',
    old_status: str = '',
    new_status: str = '',
    added_items: list[str] | None = None,
    dry_run: bool = False,
    force: bool = False,
) -> list[WABADispatchLog]:
    """Send WhatsApp repair registration / item-added / status-change update to customer's WABAGroup(s) or phone."""
    cfg = WABAConfig.get_manish_traders_config()
    if not cfg.is_enabled:
        return []

    invoice = getattr(repair, 'invoice', None)
    if not invoice:
        return []
    party_customer = getattr(invoice, 'customer', None)
    cust_name = (party_customer.name if party_customer else '') or 'Customer'
    current_status = new_status or getattr(repair, 'status', '') or 'received'
    status_label = REPAIR_STATUS_LABELS.get(current_status, current_status.replace('_', ' ').title())
    model_name = (getattr(repair, 'model_name', '') or 'Mobile').strip()
    barcode = (getattr(repair, 'barcode', '') or '').strip()
    description = (getattr(repair, 'description', '') or '').strip()
    booking_amt = getattr(repair, 'booking_amount', None)
    delivery_date = getattr(repair, 'delivery_date', None)
    inv_total = Decimal(str(getattr(invoice, 'total', None) or '0'))
    items_text = ', '.join(str(x).strip() for x in (added_items or []) if str(x).strip()) or 'Repair part / service'
    booking_str = f'{Decimal(str(booking_amt)):,.2f}' if (booking_amt and Decimal(str(booking_amt)) > 0) else ''
    delivery_str = str(delivery_date) if delivery_date else ''
    total_str = f'{inv_total:,.2f}' if inv_total > 0 else '0.00'

    if event_kind == 'registered':
        template_key = 'repair_received'
        dedupe_suffix = f'registered:{current_status}'
    elif event_kind == 'item_added':
        template_key = 'repair_item_added'
        dedupe_suffix = f'item_added:{uuid.uuid4().hex[:8]}'
    else:
        template_key = f'repair_{current_status}'
        dedupe_suffix = f'status:{old_status}->{current_status}'

    ctx = {
        'customer_name': cust_name,
        'model_name': model_name,
        'barcode': barcode,
        'invoice_number': invoice.invoice_number,
        'description': description or 'N/A',
        'booking_amount': booking_str,
        'delivery_date': delivery_str,
        'status_label': status_label,
        'added_items': items_text,
        'total': total_str,
    }
    message_text = _render_waba_template(template_key, ctx)
    if not message_text:
        message_text = (
            f'Hi *{cust_name}*,\n'
            f'Your *{model_name}* repair (Ticket: *{barcode}*) status is now: *{status_label}*.\n'
            f'🧾 Invoice: #{invoice.invoice_number}'
        )

    groups = resolve_customer_groups_for_tag(party_customer, get_routing_tags('invoice'))
    if not groups:
        groups = resolve_customer_groups_for_tag(party_customer, get_routing_tags('mt_group'), flag_field='notify_on_invoice')

    if groups:
        logs: list[WABADispatchLog] = []
        for grp in groups:
            logs.append(
                dispatch_to_intraflow(
                    event_type=WABADispatchLog.EVENT_REPAIR_UPDATE,
                    waba_group=grp,
                    message_text=message_text,
                    dedupe_key=f'repair:{repair.id}:{dedupe_suffix}:grp:{grp.id}',
                    customer=party_customer,
                    dry_run=dry_run,
                    force=force,
                    bypass_rate_cap=True,
                )
            )
        return logs

    phone = format_whatsapp_phone((party_customer.phone if party_customer else '') or getattr(repair, 'contact_no', '') or '')
    if not phone:
        return [
            WABADispatchLog.objects.create(
                event_type=WABADispatchLog.EVENT_REPAIR_UPDATE,
                dedupe_key=f'repair:{repair.id}:{dedupe_suffix}:skipped:no_number_or_group',
                customer=party_customer,
                recipient='',
                message_text=message_text,
                has_image=False,
                status='skipped',
                provider_response={
                    'code': 'no_number_or_groups_attached_to_customer',
                    'reason': 'No number or groups attached to customer',
                    'repair_barcode': barcode,
                    'invoice_number': invoice.invoice_number,
                },
            )
        ]

    return [
        dispatch_1to1_openwa(
            event_type=WABADispatchLog.EVENT_REPAIR_UPDATE,
            phone=phone,
            message_text=message_text,
            dedupe_key=f'repair:{repair.id}:{dedupe_suffix}:phone:{phone}',
            customer=party_customer,
            contact_name=cust_name,
            dry_run=dry_run,
            force=force,
            bypass_rate_cap=True,
        )
    ]


def _step_label_from_log(event_type: str | None, dedupe_key: str | None) -> str:
    ev = str(event_type or '').strip()
    dk = str(dedupe_key or '').strip()
    if ev == WABADispatchLog.EVENT_REPAIR_UPDATE:
        if ':registered:' in dk:
            return 'Repair Registered'
        if ':item_added:' in dk:
            return 'Item / Part Added'
        if ':status:' in dk:
            status_part = dk.split(':status:', 1)[1].split(':', 1)[0]
            if '->' in status_part:
                new_st = status_part.split('->', 1)[1]
                return f"Status → {REPAIR_STATUS_LABELS.get(new_st, new_st.replace('_', ' ').title())}"
        return 'Repair Update'
    if ev == WABADispatchLog.EVENT_POS_PENDING:
        return 'Pending Invoice'
    if ev == WABADispatchLog.EVENT_POS_INVOICE:
        return 'Invoice Photo'
    return ev or 'Message'


def build_waba_delivery_map_for_invoices(
    invoice_ids: set[int] | list[int],
    repair_id_to_invoice_id: dict[int, int] | None = None,
) -> dict[int, dict[str, Any]]:
    """Build per-invoice WhatsApp delivery summary + step-by-step message logs in one query."""
    inv_id_set = {int(i) for i in (invoice_ids or []) if i}
    if not inv_id_set:
        return {}
    rep_map = repair_id_to_invoice_id or {}

    sent_statuses = {'sent', 'delivered', 'read', 'simulated'}
    pending_statuses = {'pending', 'queued', 'queued_intraflow'}
    priority = {'sent': 6, 'failed': 5, 'logged_offline': 4, 'pending': 3, 'skipped': 2, 'dry_run': 1, 'not_sent': 0}

    q_filter = Q()
    for iid in inv_id_set:
        q_filter |= Q(dedupe_key__startswith=f'posinv:{iid}:') | Q(dedupe_key__startswith=f'pospending:{iid}:')
    for rid in rep_map.keys():
        q_filter |= Q(dedupe_key__startswith=f'repair:{rid}:')

    log_rows = (
        WABADispatchLog.objects.filter(
            event_type__in=[
                WABADispatchLog.EVENT_POS_INVOICE,
                WABADispatchLog.EVENT_POS_PENDING,
                WABADispatchLog.EVENT_REPAIR_UPDATE,
            ]
        )
        .filter(q_filter)
        .order_by('-created_at', '-id')
        .values(
            'dedupe_key',
            'event_type',
            'status',
            'recipient',
            'waba_group__name',
            'message_text',
            'provider_response',
            'created_at',
        )
    )

    delivery_by_invoice: dict[int, dict[str, Any]] = {}
    for lr in log_rows:
        dk = str(lr.get('dedupe_key') or '')
        parts = dk.split(':')
        inv_id: int | None = None
        if len(parts) >= 2 and parts[0] in {'posinv', 'pospending'}:
            try:
                inv_id = int(parts[1])
            except (TypeError, ValueError):
                inv_id = None
        elif len(parts) >= 2 and parts[0] == 'repair':
            try:
                inv_id = rep_map.get(int(parts[1]))
            except (TypeError, ValueError):
                inv_id = None
        if inv_id is None or inv_id not in inv_id_set:
            continue

        raw_st = str(lr.get('status') or '').strip().lower()
        if raw_st in sent_statuses:
            norm_status = 'sent'
        elif raw_st in pending_statuses:
            norm_status = 'pending'
        elif raw_st in {'failed', 'logged_offline', 'skipped', 'dry_run'}:
            norm_status = raw_st
        else:
            norm_status = 'not_sent'

        pr = lr.get('provider_response') if isinstance(lr.get('provider_response'), dict) else {}
        inner_pr = pr.get('provider_response') if isinstance(pr.get('provider_response'), dict) else {}
        inner_errors = inner_pr.get('errors') if isinstance(inner_pr.get('errors'), list) else []
        if inner_pr.get('queued') is False or inner_errors:
            norm_status = 'failed'
        reason = str(
            pr.get('reason')
            or pr.get('openwa_note')
            or inner_pr.get('openwa_note')
            or pr.get('error')
            or (inner_errors[0] if inner_errors else '')
            or ''
        )[:180]
        if norm_status == 'pending' and not reason:
            reason = 'Queued in IntraFlow (delivery not confirmed)'

        sent_at_iso = timezone.localtime(lr['created_at']).isoformat() if lr.get('created_at') else None
        step_entry = {
            'event_type': lr.get('event_type'),
            'step_label': _step_label_from_log(lr.get('event_type'), dk),
            'status': norm_status,
            'recipient': lr.get('recipient') or '',
            'group_name': lr.get('waba_group__name') or '',
            'message_text': lr.get('message_text') or '',
            'reason': reason,
            'sent_at': sent_at_iso,
        }

        existing = delivery_by_invoice.get(inv_id)
        if existing is None:
            delivery_by_invoice[inv_id] = {
                'delivery_status': norm_status,
                'event_type': lr.get('event_type'),
                'group_name': lr.get('waba_group__name') or '',
                'recipient': lr.get('recipient') or '',
                'sent_at': sent_at_iso,
                'reason': reason,
                'message_text': lr.get('message_text') or '',
                'attempts': 1,
                'steps': [step_entry],
            }
        else:
            existing['attempts'] += 1
            existing['steps'].append(step_entry)
            if priority.get(norm_status, 0) > priority.get(existing['delivery_status'], 0):
                existing['delivery_status'] = norm_status
                existing['event_type'] = lr.get('event_type')
                existing['group_name'] = lr.get('waba_group__name') or ''
                existing['recipient'] = lr.get('recipient') or ''
                existing['sent_at'] = sent_at_iso
                existing['reason'] = reason
                if lr.get('message_text'):
                    existing['message_text'] = lr.get('message_text') or ''

    return delivery_by_invoice


def notify_salary_group_payment(
    customer,
    *,
    entry_type: str,
    amount,
    payment_mode: str,
    description: str = '',
    cash_amount=None,
    upi_amount=None,
    source_key: str = '',
    dry_run: bool = False,
) -> list[WABADispatchLog]:
    """Send a Cash/UPI/Mix payment/entry notification to the customer/employee's linked `salary` WABAGroup(s)."""
    mode = (payment_mode or '').strip().lower()
    if mode not in {'cash', 'upi', 'mix', 'mixed', 'ledger'} or not customer:
        return []

    cfg = WABAConfig.get_manish_traders_config()
    if not cfg.is_enabled:
        return []

    salary_tags = get_routing_tags('salary')
    groups = resolve_customer_groups_for_tag(customer, salary_tags)
    if not groups:
        try:
            from backend.salary_book.services.mtshop_advances import find_employee_for_mtshop_customer

            emp = find_employee_for_mtshop_customer(customer)
            if emp and emp.mtshop_customer_id and emp.mtshop_customer_id != customer.id:
                groups = resolve_customer_groups_for_tag(emp.mtshop_customer, salary_tags)
        except Exception:
            groups = []
    if not groups:
        return []

    amt = Decimal(str(amount or 0))
    if amt <= 0:
        return []

    if mode in {'mix', 'mixed'}:
        parts = []
        if cash_amount is not None and Decimal(str(cash_amount or 0)) > 0:
            parts.append(f'Cash ₹{Decimal(str(cash_amount)):,.2f}')
        if upi_amount is not None and Decimal(str(upi_amount or 0)) > 0:
            parts.append(f'UPI ₹{Decimal(str(upi_amount)):,.2f}')
        mode_label = f"MIX ({' + '.join(parts)})" if parts else 'MIX'
    else:
        mode_label = mode.upper()

    if mode == 'ledger':
        mode_str = ''
    else:
        mode_str = f' ({mode_label})'

    etype_label = 'Credit (+)' if (entry_type or '').lower() == 'credit' else 'Debit (-)'
    lines = [
        '💸 *Cash / UPI Entry — Manish Traders*',
        f'👤 *{customer.name}*',
        f'💰 Amount: *₹{amt:,.2f}*{mode_str}',
        f'📌 Type: {etype_label}',
    ]
    note = (description or '').strip()
    if note:
        lines.append(f'📝 Note: {note}')
    msg = '\n'.join(lines)

    key_base = source_key or f'{customer.id}:{timezone.now().timestamp()}'
    logs: list[WABADispatchLog] = []
    for grp in groups:
        logs.append(
            dispatch_to_intraflow(
                event_type=WABADispatchLog.EVENT_LEDGER,
                waba_group=grp,
                message_text=msg,
                dedupe_key=f'salpay:{key_base}:grp:{grp.id}',
                customer=customer,
                fallback_phone=getattr(customer, 'phone', '') or '',
                dry_run=dry_run,
                force=True,
                bypass_rate_cap=True,
            )
        )
    return logs


def sync_intraflow_delivery_statuses(max_age_seconds: int = 10) -> dict[str, int]:
    """Pull recent dispatch outcomes from IntraFlow and update local WABADispatchLog rows.

    Matches IntraFlow `GET /api/v1/analytics/delivery-report` items to local
    `WABADispatchLog` rows by recipient prefix (`customer_phone`) and closest timestamp.
    """
    from datetime import datetime, timedelta, timezone as dt_timezone
    from django.core.cache import cache

    stats = {'checked': 0, 'updated': 0}
    cache_key = 'waba:intraflow_delivery_sync:ts'
    if max_age_seconds > 0 and cache.get(cache_key):
        return stats

    base_url, pat = _intraflow_config()
    if not base_url or not pat:
        return stats

    url = f'{base_url}/api/v1/analytics/delivery-report'
    headers = {'Accept': 'application/json', 'Authorization': f'Bearer {pat}'}
    req = urllib.request.Request(url, headers=headers, method='GET')
    try:
        with urllib.request.urlopen(req, timeout=4) as resp:
            payload = json.loads(resp.read().decode('utf-8') or '{}')
    except Exception as exc:
        logger.warning('IntraFlow delivery-report sync failed: %s', exc)
        return stats

    if max_age_seconds > 0:
        cache.set(cache_key, 1, timeout=max_age_seconds)

    recent = payload.get('recent') if isinstance(payload, dict) else None
    if not isinstance(recent, list) or not recent:
        return stats

    sync_events = {
        WABADispatchLog.EVENT_POS_INVOICE,
        WABADispatchLog.EVENT_POS_PENDING,
        WABADispatchLog.EVENT_INVOICE,
        WABADispatchLog.EVENT_LEDGER,
        WABADispatchLog.EVENT_STOCK,
        WABADispatchLog.EVENT_CHECKIN,
        WABADispatchLog.EVENT_CHECKOUT,
        WABADispatchLog.EVENT_REMINDER,
    }
    since = timezone.now() - timedelta(hours=48)
    # Include waba_group__name so invite-link recipients can match by group_name too
    local_logs = list(
        WABADispatchLog.objects.filter(
            event_type__in=sync_events,
            created_at__gte=since,
        )
        .select_related('waba_group')
        .exclude(recipient='')
        .order_by('-created_at', '-id')
    )
    if not local_logs:
        return stats

    for item in recent:
        if not isinstance(item, dict):
            continue
        ev = str(item.get('event_type') or '').strip()
        if ev not in sync_events:
            continue
        raw_ts = str(item.get('created_at') or '').strip()
        if not raw_ts:
            continue
        try:
            dt = datetime.fromisoformat(raw_ts.replace('Z', '+00:00'))
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=dt_timezone.utc)
        except ValueError:
            continue

        cphone = str(item.get('customer_phone') or '').strip()
        gname = str(item.get('group_name') or '').strip().lower()
        if not cphone and not gname:
            continue
        stats['checked'] += 1

        # Match closest local log for same event_type within 90s by recipient prefix OR group_name
        best_log = None
        best_delta = 91.0
        for lr in local_logs:
            if lr.event_type != ev:
                continue
            recip = str(lr.recipient or '').strip()
            local_gname = str(lr.waba_group.name if lr.waba_group_id and lr.waba_group else '').strip().lower()
            phone_match = bool(cphone and recip and (recip == cphone or recip.startswith(cphone) or cphone.startswith(recip)))
            name_match = bool(gname and local_gname and local_gname == gname)
            if not (phone_match or name_match):
                continue
            delta = abs((lr.created_at - dt).total_seconds())
            if delta < best_delta:
                best_delta = delta
                best_log = lr

        if best_log is None:
            continue

        raw_status = str(item.get('status') or '').strip().lower()
        note = str(item.get('note') or '').strip()
        msg_id = str(item.get('id') or '').strip()

        if raw_status == 'failed':
            target_status = 'failed'
        elif raw_status == 'skipped':
            target_status = 'skipped'
        elif raw_status in {'sent', 'delivered', 'read'} or (raw_status == 'queued' and not note):
            target_status = 'sent'
        else:
            continue

        pr = dict(best_log.provider_response) if isinstance(best_log.provider_response, dict) else {}
        changed = False
        if best_log.status != target_status:
            best_log.status = target_status
            changed = True
        if note and pr.get('openwa_note') != note:
            pr['openwa_note'] = note
            changed = True
        if msg_id and pr.get('intraflow_message_id') != msg_id:
            pr['intraflow_message_id'] = msg_id
            changed = True
        if changed:
            best_log.provider_response = pr
            best_log.save(update_fields=['status', 'provider_response'])
            stats['updated'] += 1

    return stats
