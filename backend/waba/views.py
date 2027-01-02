"""REST API endpoints for WABA Groups, MT Employee Sync, 10 AM Stock Broadcasts, Payment Reminders & Credit Invoice PNGs."""

from __future__ import annotations

import base64
from datetime import date
from decimal import Decimal

from django.db.models import Q
from django.http import HttpResponse
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import status
from rest_framework.decorators import api_view, parser_classes, permission_classes
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from backend.catalog.models import Brand, Category
from backend.credit.models import CreditCustomer, CreditInvoice
from backend.pos.models import Invoice
from backend.parties.models import Customer, PaymentReminder
from backend.salary_book.models import Attendance, Employee
from .models import CustomerWABAGroup, WABAConfig, WABADispatchLog, WABAGroup
from .serializers import (
    CustomerWABAGroupSerializer,
    WABADispatchLogSerializer,
    WABAGroupSerializer,
)
from .services import (
    build_and_dispatch_stock_updates,
    build_stock_message_for_filter,
    check_group_membership_via_intraflow,
    count_invoice_photo_targets,
    dispatch_credit_invoice_image,
    dispatch_credit_ledger_images,
    dispatch_payment_reminder,
    dispatch_pos_invoice_images,
    notify_attendance_event,
    save_invoice_snapshots,
    sync_mt_group_customers_and_employees,
)


def _apply_catalog_links(group: WABAGroup, data: dict):
    if 'category_ids' in data and isinstance(data['category_ids'], list):
        cats = list(Category.objects.filter(id__in=data['category_ids']))
        group.categories.set(cats)
    if 'brand_ids' in data and isinstance(data['brand_ids'], list):
        brs = list(Brand.objects.filter(id__in=data['brand_ids']))
        group.brands.set(brs)


@api_view(['GET', 'POST'])
@permission_classes([IsAuthenticated])
def waba_group_list_create(request):
    if request.method == 'GET':
        qs = WABAGroup.objects.prefetch_related('categories', 'brands', 'customer_links').all()
        tag = (request.query_params.get('tag') or '').strip()
        if tag:
            qs = qs.filter(tag__iexact=tag)
        active_only = (request.query_params.get('active_only') or '').strip().lower()
        if active_only in {'1', 'true', 'yes'}:
            qs = qs.filter(is_active=True)
        return Response({'results': WABAGroupSerializer(qs, many=True).data, 'count': qs.count()})

    data = dict(request.data) if isinstance(request.data, dict) else {}
    existing = None
    if data.get('id'):
        existing = WABAGroup.objects.filter(pk=data['id']).first()
    elif data.get('name'):
        existing = WABAGroup.objects.filter(name__iexact=str(data['name']).strip()).first()

    serializer = WABAGroupSerializer(instance=existing, data=data, partial=bool(existing))
    serializer.is_valid(raise_exception=True)
    grp = serializer.save()
    if existing and 'is_active' not in data and not grp.is_active:
        grp.is_active = True
        grp.save(update_fields=['is_active', 'updated_at'])
    _apply_catalog_links(grp, data)
    if grp.group_link and not grp.group_jid:
        check_res = check_group_membership_via_intraflow(grp.group_link, grp.name)
        if check_res.get('is_member') and check_res.get('group_jid'):
            grp.group_jid = str(check_res['group_jid']).strip()
            grp.save(update_fields=['group_jid', 'updated_at'])
    return Response(
        WABAGroupSerializer(grp).data,
        status=status.HTTP_200_OK if existing else status.HTTP_201_CREATED,
    )


@api_view(['POST'])
@permission_classes([IsAuthenticated])
def waba_group_check_membership_view(request, pk: int):
    """Check if our WhatsApp session is already added to this group and extract its @g.us JID."""
    grp = get_object_or_404(WABAGroup, pk=pk)
    res = check_group_membership_via_intraflow(grp.group_link, grp.name)
    if res.get('is_member') and res.get('group_jid'):
        grp.group_jid = str(res['group_jid']).strip()
        grp.save(update_fields=['group_jid', 'updated_at'])
    return Response(
        {
            'waba_group_id': grp.id,
            'is_member': bool(res.get('is_member')),
            'group_jid': grp.group_jid,
            'group_name': res.get('group_name') or grp.name,
            'message': res.get('message') or '',
        }
    )


@api_view(['GET', 'PUT', 'PATCH', 'DELETE'])
@permission_classes([IsAuthenticated])
def waba_group_detail(request, pk: int):
    grp = get_object_or_404(WABAGroup, pk=pk)
    if request.method == 'GET':
        return Response(WABAGroupSerializer(grp).data)
    if request.method == 'DELETE':
        grp.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)
    data = dict(request.data) if isinstance(request.data, dict) else {}
    serializer = WABAGroupSerializer(grp, data=data, partial=(request.method == 'PATCH'))
    serializer.is_valid(raise_exception=True)
    grp = serializer.save()
    _apply_catalog_links(grp, data)
    return Response(WABAGroupSerializer(grp).data)


@api_view(['GET', 'POST', 'DELETE'])
@permission_classes([IsAuthenticated])
def customer_waba_group_links(request):
    """List, create/upsert, or delete Customer <-> WABAGroup tagged bindings."""
    if request.method == 'GET':
        from django.db.models import Q

        qs = CustomerWABAGroup.objects.select_related('customer', 'waba_group').all()
        cid = request.query_params.get('customer_id')
        gid = request.query_params.get('waba_group_id')
        tag = request.query_params.get('tag')
        search = (request.query_params.get('search') or '').strip()
        if cid:
            qs = qs.filter(customer_id=cid)
        if gid:
            qs = qs.filter(waba_group_id=gid)
        if tag:
            qs = qs.filter(tag__iexact=tag.strip())
        if search:
            qs = qs.filter(
                Q(customer__name__icontains=search)
                | Q(waba_group__name__icontains=search)
                | Q(tag__icontains=search)
            )

        total = qs.count()
        fetch_all = (request.query_params.get('all') or '').strip().lower() in {'1', 'true', 'yes'}
        try:
            offset = max(0, int(request.query_params.get('offset') or 0))
        except ValueError:
            offset = 0
        if fetch_all:
            page_qs = qs[offset:]
            returned_limit = total
        else:
            try:
                limit = max(1, min(int(request.query_params.get('limit') or 200), 2000))
            except ValueError:
                limit = 200
            page_qs = qs[offset : offset + limit]
            returned_limit = limit

        compact = (request.query_params.get('compact') or '').strip().lower() in {'1', 'true', 'yes'}
        if compact:
            results = [
                {
                    'id': row.id,
                    'customer': row.customer_id,
                    'customer_name': row.customer.name if row.customer else '',
                    'waba_group': row.waba_group_id,
                    'waba_group_name': row.waba_group.name if row.waba_group else '',
                    'tag': row.tag,
                    'is_active': row.is_active,
                }
                for row in page_qs
            ]
        else:
            results = CustomerWABAGroupSerializer(page_qs, many=True).data

        return Response(
            {
                'results': results,
                'count': total,
                'offset': offset,
                'limit': returned_limit,
                'has_more': (offset + len(results)) < total,
            }
        )

    if request.method == 'DELETE':
        link_id = request.query_params.get('id') or (request.data.get('id') if isinstance(request.data, dict) else None)
        if not link_id:
            return Response({'detail': 'Provide link id to delete.'}, status=status.HTTP_400_BAD_REQUEST)
        link = get_object_or_404(CustomerWABAGroup, pk=link_id)
        linked_customer = link.customer
        link.delete()
        if linked_customer:
            from backend.core.model_cache import invalidate_customer_cache
            invalidate_customer_cache(linked_customer)
        return Response(status=status.HTTP_204_NO_CONTENT)

    data = request.data if isinstance(request.data, dict) else {}
    customer = get_object_or_404(Customer, pk=data.get('customer_id') or data.get('customer'))
    grp = get_object_or_404(WABAGroup, pk=data.get('waba_group_id') or data.get('waba_group'))
    if not grp.is_active:
        grp.is_active = True
        grp.save(update_fields=['is_active', 'updated_at'])
    tag = str(data.get('tag') or grp.tag or WABAGroup.TAG_GENERAL).strip() or WABAGroup.TAG_GENERAL

    link, created = CustomerWABAGroup.objects.update_or_create(
        customer=customer,
        waba_group=grp,
        tag=tag,
        defaults={
            'notify_on_checkin': bool(data.get('notify_on_checkin', tag in {'attendance', 'checkin', 'attendance_checkin', 'mt_group'})),
            'notify_on_invoice': bool(data.get('notify_on_invoice', tag in {'credit_invoice', 'invoice', 'bill', 'ledger'})),
            'notify_on_reminder': bool(data.get('notify_on_reminder', tag in {'payment_reminder', 'reminder', 'collection', 'ledger'})),
            'is_active': bool(data.get('is_active', True)),
        },
    )
    from backend.core.model_cache import invalidate_customer_cache
    invalidate_customer_cache(customer)
    return Response(
        CustomerWABAGroupSerializer(link).data,
        status=status.HTTP_201_CREATED if created else status.HTTP_200_OK,
    )


@api_view(['POST'])
@permission_classes([IsAuthenticated])
def link_catalog_to_waba_group(request):
    """Link Categories and/or Brands to a WABAGroup for 10:00 AM daily stock updates."""
    data = request.data if isinstance(request.data, dict) else {}
    grp = get_object_or_404(WABAGroup, pk=data.get('waba_group_id'))
    mode = str(data.get('mode') or 'add').lower()  # 'add' or 'replace'

    cat_ids = data.get('category_ids')
    if isinstance(cat_ids, list):
        cats = list(Category.objects.filter(id__in=cat_ids))
        if mode == 'replace':
            grp.categories.set(cats)
        else:
            grp.categories.add(*cats)

    brand_ids = data.get('brand_ids')
    if isinstance(brand_ids, list):
        brs = list(Brand.objects.filter(id__in=brand_ids))
        if mode == 'replace':
            grp.brands.set(brs)
        else:
            grp.brands.add(*brs)

    if data.get('auto_post_stock_morning') is not None:
        grp.auto_post_stock_morning = bool(data['auto_post_stock_morning'])
        grp.save(update_fields=['auto_post_stock_morning', 'updated_at'])

    return Response(WABAGroupSerializer(grp).data)


@api_view(['GET', 'POST'])
@permission_classes([IsAuthenticated])
def sync_mt_employees_view(request):
    """Inspect (GET) or synchronize (POST) the 1:1 relation between MTSHOP Customers and Salary Book Employees."""
    if request.method == 'GET':
        emps = Employee.objects.select_related('mtshop_customer').all().order_by('id')
        rows = [
            {
                'employee_id': e.id,
                'employee_code': e.employee_id,
                'employee_name': e.name,
                'mobile': e.mobile,
                'status': e.status,
                'customer_id': e.mtshop_customer_id,
                'customer_name': e.mtshop_customer.name if e.mtshop_customer else None,
            }
            for e in emps
        ]
        return Response({'count': len(rows), 'unlinked_count': sum(1 for r in rows if not r['customer_id']), 'employees': rows})
    summary = sync_mt_group_customers_and_employees()
    return Response(summary)


@api_view(['POST'])
@permission_classes([IsAuthenticated])
def notify_attendance_checkin_view(request):
    """Trigger or simulate an attendance check-in/check-out WABA group notification."""
    data = request.data if isinstance(request.data, dict) else {}
    emp = get_object_or_404(Employee, pk=data.get('employee_id'))
    att_date_str = str(data.get('date') or timezone.localdate().isoformat())
    att_date = date.fromisoformat(att_date_str)
    event_type = str(data.get('event_type') or 'checkin').lower()
    dry_run = bool(data.get('dry_run', False))
    force = bool(data.get('force', True))

    att = Attendance.objects.filter(employee=emp, date=att_date).first()
    if att is None:
        now = timezone.now()
        att = Attendance(
            employee=emp,
            date=att_date,
            status=Attendance.STATUS_PRESENT,
            check_in_time=now,
            attendance_method=Attendance.METHOD_MANUAL,
        )
        if not dry_run and bool(data.get('record_attendance', False)):
            att._skip_waba_notify = True
            att.save()

    logs = notify_attendance_event(att, event_type=event_type, dry_run=dry_run, force=force)
    return Response(
        {
            'employee_id': emp.id,
            'employee_name': emp.name,
            'customer_id': emp.mtshop_customer_id,
            'dispatched_count': len(logs),
            'logs': WABADispatchLogSerializer(logs, many=True).data,
        }
    )


@api_view(['GET', 'POST'])
@permission_classes([IsAuthenticated])
def stock_updates_dispatch_view(request):
    """Preview (GET) or dispatch (POST) Category/Brand stock updates to linked WABA Groups."""
    if request.method == 'GET':
        gid = request.query_params.get('waba_group_id')
        cid = request.query_params.get('category_id')
        bid = request.query_params.get('brand_id')
        cats = list(Category.objects.filter(pk=cid)) if cid else []
        brs = list(Brand.objects.filter(pk=bid)) if bid else []
        grp_name = ''
        if gid:
            grp = get_object_or_404(WABAGroup, pk=gid)
            grp_name = grp.name
            if not cats:
                cats = list(grp.categories.filter(is_active=True))
            if not brs:
                brs = list(grp.brands.filter(is_active=True))
        msg, cnt = build_stock_message_for_filter(categories=cats, brands=brs, group_name=grp_name)
        return Response({'group_name': grp_name, 'items_count': cnt, 'message': msg})

    data = request.data if isinstance(request.data, dict) else {}
    results = build_and_dispatch_stock_updates(
        waba_group_id=int(data['waba_group_id']) if data.get('waba_group_id') else None,
        category_id=int(data['category_id']) if data.get('category_id') else None,
        brand_id=int(data['brand_id']) if data.get('brand_id') else None,
        only_due_morning=bool(data.get('only_due_morning', False)),
        dry_run=bool(data.get('dry_run', False)),
        force=bool(data.get('force', True)),
    )
    return Response({'count': len(results), 'results': results})


@api_view(['GET', 'POST'])
@permission_classes([IsAuthenticated])
def waba_payment_reminders_view(request):
    """List due payment reminders (GET) or create + optionally WhatsApp-dispatch a payment reminder (POST)."""
    if request.method == 'GET':
        include_settled = str(request.query_params.get('include_settled') or '').lower() in {'1', 'true', 'yes'}
        due_up_to = (request.query_params.get('due_up_to') or '').strip()
        qs = PaymentReminder.objects.select_related('customer').all()
        if not include_settled:
            qs = qs.filter(is_settled=False)
        if due_up_to:
            qs = qs.filter(due_date__lte=date.fromisoformat(due_up_to))
        rows = [
            {
                'id': r.id,
                'customer_id': r.customer_id,
                'customer_name': r.customer.name if r.customer else '',
                'customer_phone': (r.customer.phone or '') if r.customer else '',
                'due_date': r.due_date.isoformat(),
                'due_amount': str(r.due_amount),
                'is_settled': r.is_settled,
            }
            for r in qs[:100]
        ]
        return Response({'count': len(rows), 'results': rows})

    data = request.data if isinstance(request.data, dict) else {}
    customer = get_object_or_404(Customer, pk=data.get('customer_id'))
    due_date = date.fromisoformat(str(data.get('due_date') or timezone.localdate().isoformat()))
    due_amount = Decimal(str(data.get('due_amount') or customer.credit_balance or '0.00'))
    if due_amount <= 0:
        return Response({'detail': 'due_amount must be greater than 0.'}, status=status.HTTP_400_BAD_REQUEST)

    reminder = PaymentReminder.objects.create(
        customer=customer,
        due_date=due_date,
        due_amount=due_amount,
    )
    logs = []
    if bool(data.get('send_whatsapp', False)):
        logs = dispatch_payment_reminder(reminder, dry_run=bool(data.get('dry_run', False)))
    return Response(
        {
            'id': reminder.id,
            'customer_id': customer.id,
            'customer_name': customer.name,
            'due_date': reminder.due_date.isoformat(),
            'due_amount': str(reminder.due_amount),
            'dispatched_logs': WABADispatchLogSerializer(logs, many=True).data,
        },
        status=status.HTTP_201_CREATED,
    )


@api_view(['POST'])
@permission_classes([IsAuthenticated])
def waba_payment_reminder_send_view(request, reminder_id: int):
    reminder = get_object_or_404(PaymentReminder.objects.select_related('customer'), pk=reminder_id)
    data = request.data if isinstance(request.data, dict) else {}
    logs = dispatch_payment_reminder(reminder, dry_run=bool(data.get('dry_run', False)))
    return Response(
        {
            'reminder_id': reminder.id,
            'dispatched_count': len(logs),
            'logs': WABADispatchLogSerializer(logs, many=True).data,
        }
    )


def _invoice_or_404(invoice_id: int):
    return get_object_or_404(
        CreditInvoice.objects.select_related('customer', 'store').prefetch_related('items', 'waba_snapshots'),
        pk=invoice_id,
    )


def _photo_missing_response(invoice):
    return Response(
        {
            'invoice_id': invoice.id,
            'invoice_number': invoice.invoice_number,
            'dispatched_count': 0,
            'detail': (
                'No invoice Photo stored yet. The Photo image is generated in the browser: '
                'open the invoice and tap "Send to Group" (or create the invoice from Credit POS) once.'
            ),
        },
        status=status.HTTP_409_CONFLICT,
    )


@api_view(['GET', 'POST'])
@permission_classes([IsAuthenticated])
@parser_classes([MultiPartParser, FormParser, JSONParser])
def credit_invoice_photo_view(request, invoice_id: int):
    """GET: targets + stored Photo info. POST: upload the UI 'Photo' PNG page(s) and send to the linked WABAGroup(s).

    POST multipart: repeat field `image` once per page (in page order); optional `send` (default true),
    `force`, `dry_run`, `waba_group_id`.
    """
    invoice = _invoice_or_404(invoice_id)
    if request.method == 'GET':
        snaps = list(invoice.waba_snapshots.all())
        return Response(
            {
                'invoice_id': invoice.id,
                'invoice_number': invoice.invoice_number,
                'targets': count_invoice_photo_targets(invoice),
                'has_photo': bool(snaps),
                'pages': len(snaps),
                'size_bytes': sum(s.size_bytes for s in snaps),
            }
        )

    uploads = request.FILES.getlist('image')
    if not uploads:
        return Response({'detail': 'Attach the invoice Photo page(s) as multipart field "image".'}, status=status.HTTP_400_BAD_REQUEST)
    if len(uploads) > 10:
        return Response({'detail': 'At most 10 pages per invoice.'}, status=status.HTTP_400_BAD_REQUEST)
    pages = [u.read() for u in uploads]
    for png in pages:
        if not png.startswith(b'\x89PNG\r\n\x1a\n'):
            return Response({'detail': 'Every page must be a PNG image.'}, status=status.HTTP_400_BAD_REQUEST)
        if len(png) > 5_000_000:
            return Response({'detail': 'A page exceeds the 5 MB limit.'}, status=status.HTTP_400_BAD_REQUEST)

    save_invoice_snapshots(invoice, pages)

    def _flag(name, default):
        raw = request.data.get(name, default)
        return str(raw).strip().lower() in {'1', 'true', 'yes'}

    logs = []
    if _flag('send', True):
        gid = request.data.get('waba_group_id')
        logs = dispatch_credit_invoice_image(
            invoice,
            pages=pages,
            waba_group_id=int(gid) if gid else None,
            dry_run=_flag('dry_run', False),
            force=_flag('force', False),
        )
    return Response(
        {
            'invoice_id': invoice.id,
            'invoice_number': invoice.invoice_number,
            'saved': True,
            'pages': len(pages),
            'dispatched_count': len(logs),
            'logs': WABADispatchLogSerializer(logs, many=True).data,
        },
        status=status.HTTP_201_CREATED,
    )


def _read_png_uploads(request) -> tuple[list[bytes] | None, Response | None]:
    uploads = request.FILES.getlist('image')
    if not uploads:
        return None, Response(
            {'detail': 'Attach the Photo page(s) as multipart field "image".'},
            status=status.HTTP_400_BAD_REQUEST,
        )
    if len(uploads) > 10:
        return None, Response({'detail': 'At most 10 pages per dispatch.'}, status=status.HTTP_400_BAD_REQUEST)
    pages = [u.read() for u in uploads]
    for png in pages:
        if not png.startswith(b'\x89PNG\r\n\x1a\n'):
            return None, Response({'detail': 'Every page must be a PNG image.'}, status=status.HTTP_400_BAD_REQUEST)
        if len(png) > 5_000_000:
            return None, Response({'detail': 'A page exceeds the 5 MB limit.'}, status=status.HTTP_400_BAD_REQUEST)
    return pages, None


@api_view(['POST'])
@permission_classes([IsAuthenticated])
@parser_classes([MultiPartParser, FormParser, JSONParser])
def credit_ledger_photo_view(request, customer_id: int):
    """Upload multi-page Credit Ledger Photo PNG(s) and send them to the customer's linked WhatsApp group(s)."""
    credit_customer = get_object_or_404(CreditCustomer, pk=customer_id)
    pages, err = _read_png_uploads(request)
    if err is not None:
        return err
    gid = request.data.get('waba_group_id')
    dry_run = str(request.data.get('dry_run', False)).strip().lower() in {'1', 'true', 'yes'}
    force = str(request.data.get('force', True)).strip().lower() in {'1', 'true', 'yes'}
    logs = dispatch_credit_ledger_images(
        credit_customer,
        pages=pages,
        waba_group_id=int(gid) if gid else None,
        dry_run=dry_run,
        force=force,
    )
    return Response(
        {
            'customer_id': credit_customer.id,
            'customer_name': credit_customer.name,
            'pages': len(pages),
            'dispatched_count': len(logs),
            'logs': WABADispatchLogSerializer(logs, many=True).data,
        },
        status=status.HTTP_201_CREATED,
    )


@api_view(['POST'])
@permission_classes([IsAuthenticated])
@parser_classes([MultiPartParser, FormParser, JSONParser])
def pos_invoice_photo_view(request, invoice_id: int):
    """Upload multi-page POS Invoice Photo PNG(s) and send them to the customer's linked WhatsApp group(s)."""
    invoice = get_object_or_404(Invoice.objects.select_related('customer'), pk=invoice_id)
    pages, err = _read_png_uploads(request)
    if err is not None:
        return err
    gid = request.data.get('waba_group_id')
    dry_run = str(request.data.get('dry_run', False)).strip().lower() in {'1', 'true', 'yes'}
    force = str(request.data.get('force', True)).strip().lower() in {'1', 'true', 'yes'}
    logs = dispatch_pos_invoice_images(
        invoice,
        pages=pages,
        waba_group_id=int(gid) if gid else None,
        dry_run=dry_run,
        force=force,
    )
    return Response(
        {
            'invoice_id': invoice.id,
            'invoice_number': invoice.invoice_number,
            'pages': len(pages),
            'dispatched_count': len(logs),
            'logs': WABADispatchLogSerializer(logs, many=True).data,
        },
        status=status.HTTP_201_CREATED,
    )


@api_view(['GET'])
@permission_classes([IsAuthenticated])
def credit_invoice_image_view(request, invoice_id: int):
    """Return a stored UI Photo page (?page=N, default 1) as image/png, or base64 JSON with ?as=base64."""
    invoice = _invoice_or_404(invoice_id)
    try:
        page = max(1, int(request.query_params.get('page') or 1))
    except ValueError:
        page = 1
    snap = next((s for s in invoice.waba_snapshots.all() if s.part_index == page and s.image), None)
    if snap is None:
        return _photo_missing_response(invoice)
    png_bytes = snap.read_bytes()
    if (request.query_params.get('as') or '').lower() == 'base64':
        return Response(
            {
                'invoice_id': invoice.id,
                'invoice_number': invoice.invoice_number,
                'page': snap.part_index,
                'page_count': snap.part_count,
                'content_type': 'image/png',
                'size_bytes': len(png_bytes),
                'image_base64': base64.b64encode(png_bytes).decode('ascii'),
            }
        )
    resp = HttpResponse(png_bytes, content_type='image/png')
    resp['Content-Disposition'] = f'inline; filename="credit-invoice-{invoice.invoice_number}-p{snap.part_index}.png"'
    return resp


@api_view(['POST'])
@permission_classes([IsAuthenticated])
def credit_invoice_send_to_group_view(request, invoice_id: int):
    """Re-send the stored UI Photo page(s) to the customer's linked WABAGroup (or explicit waba_group_id)."""
    invoice = _invoice_or_404(invoice_id)
    if not invoice.waba_snapshots.exists():
        return _photo_missing_response(invoice)
    data = request.data if isinstance(request.data, dict) else {}
    logs = dispatch_credit_invoice_image(
        invoice,
        waba_group_id=int(data['waba_group_id']) if data.get('waba_group_id') else None,
        dry_run=bool(data.get('dry_run', False)),
        force=bool(data.get('force', True)),
    )
    return Response(
        {
            'invoice_id': invoice.id,
            'invoice_number': invoice.invoice_number,
            'dispatched_count': len(logs),
            'logs': WABADispatchLogSerializer(logs, many=True).data,
        }
    )


def _read_png_uploads(request) -> tuple[list[bytes] | None, Response | None]:
    uploads = request.FILES.getlist('image')
    if not uploads:
        return None, Response(
            {'detail': 'Attach the Photo page(s) as multipart field "image".'},
            status=status.HTTP_400_BAD_REQUEST,
        )
    if len(uploads) > 10:
        return None, Response({'detail': 'At most 10 pages per dispatch.'}, status=status.HTTP_400_BAD_REQUEST)
    pages = [u.read() for u in uploads]
    for png in pages:
        if not png.startswith(b'\x89PNG\r\n\x1a\n'):
            return None, Response({'detail': 'Every page must be a PNG image.'}, status=status.HTTP_400_BAD_REQUEST)
        if len(png) > 5_000_000:
            return None, Response({'detail': 'A page exceeds the 5 MB limit.'}, status=status.HTTP_400_BAD_REQUEST)
    return pages, None


@api_view(['POST'])
@permission_classes([IsAuthenticated])
@parser_classes([MultiPartParser, FormParser, JSONParser])
def credit_ledger_photo_view(request, customer_id: int):
    """Upload multi-page Credit Ledger Photo PNG(s) and send them to the customer's linked WhatsApp group(s)."""
    credit_customer = get_object_or_404(CreditCustomer, pk=customer_id)
    pages, err = _read_png_uploads(request)
    if err is not None:
        return err
    gid = request.data.get('waba_group_id')
    dry_run = str(request.data.get('dry_run', False)).strip().lower() in {'1', 'true', 'yes'}
    force = str(request.data.get('force', True)).strip().lower() in {'1', 'true', 'yes'}
    logs = dispatch_credit_ledger_images(
        credit_customer,
        pages=pages,
        waba_group_id=int(gid) if gid else None,
        dry_run=dry_run,
        force=force,
    )
    return Response(
        {
            'customer_id': credit_customer.id,
            'customer_name': credit_customer.name,
            'pages': len(pages),
            'dispatched_count': len(logs),
            'logs': WABADispatchLogSerializer(logs, many=True).data,
        },
        status=status.HTTP_201_CREATED,
    )


@api_view(['POST'])
@permission_classes([IsAuthenticated])
@parser_classes([MultiPartParser, FormParser, JSONParser])
def pos_invoice_photo_view(request, invoice_id: int):
    """Upload multi-page POS Invoice Photo PNG(s) and send them to the customer's linked WhatsApp group(s)."""
    invoice = get_object_or_404(Invoice.objects.select_related('customer'), pk=invoice_id)
    pages, err = _read_png_uploads(request)
    if err is not None:
        return err
    gid = request.data.get('waba_group_id')
    dry_run = str(request.data.get('dry_run', False)).strip().lower() in {'1', 'true', 'yes'}
    force = str(request.data.get('force', True)).strip().lower() in {'1', 'true', 'yes'}
    logs = dispatch_pos_invoice_images(
        invoice,
        pages=pages,
        waba_group_id=int(gid) if gid else None,
        dry_run=dry_run,
        force=force,
    )
    return Response(
        {
            'invoice_id': invoice.id,
            'invoice_number': invoice.invoice_number,
            'pages': len(pages),
            'dispatched_count': len(logs),
            'logs': WABADispatchLogSerializer(logs, many=True).data,
        },
        status=status.HTTP_201_CREATED,
    )


@api_view(['POST'])
@permission_classes([IsAuthenticated])
def pos_invoice_auto_dispatch_view(request, invoice_id: int):
    """Render POS/Repair Invoice PNG(s) via Playwright and dispatch to credit_invoice or mt_group."""
    from .renderer import render_pos_invoice_pngs
    from .services import dispatch_pos_invoice_images, dispatch_pos_pending_images

    invoice = get_object_or_404(
        Invoice.objects.select_related('customer', 'store', 'created_by').prefetch_related('items__product__brand'),
        pk=invoice_id,
    )
    data = request.data if isinstance(request.data, dict) else {}
    dry_run = bool(data.get('dry_run', False))
    force = bool(data.get('force', False))
    auto_retry = bool(data.get('auto_retry', False))
    cfg = WABAConfig.get_manish_traders_config()
    if not cfg.is_enabled:
        return Response({'invoice_id': invoice.id, 'dispatched_count': 0, 'skipped': 'waba_disabled'})

    inv_type_lower = str(invoice.invoice_type or '').lower()
    inv_status_lower = str(invoice.status or '').lower()
    is_pending = inv_type_lower == 'pending'
    is_defective = inv_type_lower == 'defective'
    is_replacement = bool(getattr(invoice, 'is_replacement_return', False))
    store_name = invoice.store.name if getattr(invoice, 'store', None) else ''
    is_repair = (hasattr(invoice, 'repair') and invoice.repair is not None) or (
        str(store_name or '').strip().lower() == 'repair'
    )
    is_credit = inv_type_lower == 'credit' or inv_status_lower == 'credit'
    is_sale_invoice = inv_type_lower in {'cash', 'upi', 'mixed'} or (
        inv_status_lower in {'paid', 'partial'} and not is_defective
    )
    if is_pending and not is_repair:
        target_event = WABADispatchLog.EVENT_POS_PENDING
    elif is_credit or is_replacement or is_sale_invoice:
        target_event = WABADispatchLog.EVENT_POS_INVOICE
    else:
        target_event = None

    # Prevent duplicate sends from multi-refresh, multiple open tabs, or rapid double-clicks.
    # Scope deduplication to target_event so a previously sent pending image does not block
    # sending the credit invoice image when the pending invoice is completed as credit.
    if not dry_run and target_event:
        from datetime import timedelta
        from django.core.cache import cache
        from .services import sync_intraflow_delivery_statuses

        # Always refresh real sent/failed status from IntraFlow before retrying.
        sync_intraflow_delivery_statuses(max_age_seconds=0)

        if target_event == WABADispatchLog.EVENT_POS_PENDING:
            existing_logs = list(
                WABADispatchLog.objects.filter(
                    event_type=WABADispatchLog.EVENT_POS_PENDING,
                )
                .filter(
                    Q(dedupe_key__startswith=f'pospending:{invoice.id}:')
                    | Q(dedupe_key__startswith=f'posinv:{invoice.id}:')
                )
                .order_by('-created_at')
                .values('status', 'created_at')
            )
        else:
            existing_logs = list(
                WABADispatchLog.objects.filter(
                    event_type=WABADispatchLog.EVENT_POS_INVOICE,
                    dedupe_key__startswith=f'posinv:{invoice.id}:',
                )
                .order_by('-created_at')
                .values('status', 'created_at')
            )

        if any(str(l.get('status') or '').lower() in _WA_SENT_STATUSES for l in existing_logs):
            return Response({'invoice_id': invoice.id, 'dispatched_count': 0, 'skipped': 'already_sent'})

        if any(str(l.get('status') or '').lower() in {'queued', 'queued_intraflow'} for l in existing_logs):
            return Response({'invoice_id': invoice.id, 'dispatched_count': 0, 'skipped': 'already_queued'})

        if auto_retry:
            # Never allow auto-retry to bypass deduplication.
            force = False
            if existing_logs and existing_logs[0].get('created_at'):
                if (timezone.now() - existing_logs[0]['created_at']) < timedelta(minutes=15):
                    return Response({'invoice_id': invoice.id, 'dispatched_count': 0, 'skipped': 'auto_retry_cooldown'})
            if not cache.add(f'waba:auto_retry:lock:{target_event}:{invoice.id}', 1, timeout=180):
                return Response({'invoice_id': invoice.id, 'dispatched_count': 0, 'skipped': 'auto_retry_in_flight'})
            # Global burst guard: at most 1 auto-retry per 60s across all invoices & tabs.
            if not cache.add('waba:auto_retry:global_lock', invoice.id, timeout=60):
                return Response({'invoice_id': invoice.id, 'dispatched_count': 0, 'skipped': 'auto_retry_global_cooldown'})
        else:
            if existing_logs and existing_logs[0].get('created_at'):
                if (timezone.now() - existing_logs[0]['created_at']) < timedelta(seconds=30):
                    return Response({'invoice_id': invoice.id, 'dispatched_count': 0, 'skipped': 'manual_retry_cooldown'})
            if not cache.add(f'waba:dispatch:lock:{target_event}:{invoice.id}', 1, timeout=60):
                return Response({'invoice_id': invoice.id, 'dispatched_count': 0, 'skipped': 'dispatch_in_flight'})
    rules = cfg.rules or {}
    allowed_pending_users = {
        str(u).strip().lower()
        for u in (rules.get('pending_wholesale_usernames') or ['wholesale', 'wholesale1', 'wholesale2'])
    }
    pending_wholesale_only = bool(rules.get('pending_wholesale_only', True))
    replacement_enabled = bool(rules.get('replacement_pos_enabled', True))

    creator_username = (invoice.created_by.username or '').strip().lower() if invoice.created_by else ''
    is_wholesale_pending_user = (not pending_wholesale_only) or (creator_username in allowed_pending_users)

    if is_replacement and not replacement_enabled:
        pages = []
        logs = [
            WABADispatchLog.objects.create(
                event_type=WABADispatchLog.EVENT_POS_INVOICE,
                dedupe_key=f'posinv:{invoice.id}:skipped:replacement_disabled',
                customer=invoice.customer,
                status='skipped',
                provider_response={'reason': 'replacement_pos_disabled_in_waba_config', 'invoice_number': invoice.invoice_number},
            )
        ]
    elif is_pending and not is_repair:
        pages = render_pos_invoice_pngs(invoice, quantity_only=True)
        logs = dispatch_pos_pending_images(invoice, pages=pages, dry_run=dry_run, force=force)
    elif is_credit or is_replacement or is_sale_invoice:
        pages = render_pos_invoice_pngs(invoice, quantity_only=False)
        logs = dispatch_pos_invoice_images(invoice, pages=pages, include_caption=is_sale_invoice and not is_credit, dry_run=dry_run, force=force)
    else:
        pages = []
        logs = []

    return Response(
        {
            'invoice_id': invoice.id,
            'invoice_number': invoice.invoice_number,
            'mode': 'pending_mt_group' if is_pending else 'credit_invoice',
            'pages': len(pages),
            'dispatched_count': len(logs),
            'logs': WABADispatchLogSerializer(logs, many=True).data,
        },
        status=status.HTTP_201_CREATED if logs else status.HTTP_200_OK,
    )


@api_view(['POST'])
@permission_classes([IsAuthenticated])
def payment_send_ledger_to_bills_group_view(request):
    """Render customer Credit Ledger PNG(s) as-is and dispatch with Summary + Last 5 Transactions caption."""
    from backend.parties.models import Customer
    from .renderer import render_credit_ledger_pngs
    from .services import dispatch_credit_ledger_images

    data = request.data if isinstance(request.data, dict) else {}
    parties_customer_id = data.get('customer_id')
    credit_customer_id = data.get('credit_customer_id')
    credit_customer = None
    if credit_customer_id:
        credit_customer = get_object_or_404(CreditCustomer, pk=int(credit_customer_id))
    elif parties_customer_id:
        party_customer = get_object_or_404(Customer, pk=int(parties_customer_id))
        credit_customer = CreditCustomer.objects.filter(linked_customer=party_customer).first()
        if not credit_customer and party_customer.phone:
            credit_customer = CreditCustomer.objects.filter(phone=party_customer.phone).first()
        if not credit_customer:
            credit_customer = CreditCustomer.objects.filter(name__iexact=party_customer.name.strip()).first()
        if not credit_customer:
            credit_customer = CreditCustomer.objects.create(
                name=party_customer.name,
                phone=party_customer.phone or '',
                linked_customer=party_customer,
            )
    else:
        return Response({'detail': 'customer_id is required.'}, status=status.HTTP_400_BAD_REQUEST)

    from backend.credit.models import CreditLedgerEntry
    latest_entry_id = (
        CreditLedgerEntry.objects.filter(customer_id=credit_customer.id)
        .order_by('-id')
        .values_list('id', flat=True)
        .first()
        or 0
    )
    is_dry_run = bool(data.get('dry_run', False))
    if not is_dry_run:
        dedupe_cache_key = f'waba:ledger_recent:{credit_customer.id}:{credit_customer.balance}:{latest_entry_id}'
        if not cache.add(dedupe_cache_key, 1, timeout=60):
            return Response(
                {
                    'credit_customer_id': credit_customer.id,
                    'customer_name': credit_customer.name,
                    'pages': 0,
                    'dispatched_count': 0,
                    'deduplicated': True,
                    'logs': [],
                },
                status=status.HTTP_200_OK,
            )

    pages = render_credit_ledger_pngs(credit_customer, only_last_page=True)
    logs = dispatch_credit_ledger_images(
        credit_customer,
        pages=pages,
        custom_caption=None,
        dry_run=is_dry_run,
        force=True,
    )
    return Response(
        {
            'credit_customer_id': credit_customer.id,
            'customer_name': credit_customer.name,
            'pages': len(pages),
            'dispatched_count': len(logs),
            'logs': WABADispatchLogSerializer(logs, many=True).data,
        },
        status=status.HTTP_201_CREATED if logs else status.HTTP_200_OK,
    )


@api_view(['GET', 'PATCH'])
@permission_classes([IsAuthenticated])
def waba_config_view(request):
    """Get or update Manish Traders WABA routing & matching rules."""
    from .models import DEFAULT_MANISH_TRADERS_RULES, WABAConfig
    from .services import DEFAULT_ROUTING_TAGS

    cfg = WABAConfig.get_manish_traders_config()
    if request.method == 'GET':
        merged_rules = {**DEFAULT_MANISH_TRADERS_RULES, **(cfg.rules or {})}
        merged_rules.pop('intraflow_pat', None)
        merged_rules['routing_tags'] = {
            **DEFAULT_ROUTING_TAGS,
            **(merged_rules.get('routing_tags') or {}),
        }
        return Response(
            {
                'tenant_name': cfg.tenant_name,
                'is_enabled': cfg.is_enabled,
                'rules': merged_rules,
                'updated_at': cfg.updated_at,
            }
        )

    is_admin = request.user.is_superuser or request.user.groups.filter(name__icontains='Admin').exists()
    if not is_admin:
        return Response({'detail': 'Only Admin users can modify WABA Config.'}, status=status.HTTP_403_FORBIDDEN)

    data = request.data if isinstance(request.data, dict) else {}
    if 'is_enabled' in data:
        cfg.is_enabled = bool(data['is_enabled'])
    if 'rules' in data and isinstance(data['rules'], dict):
        incoming_rules = dict(data['rules'])
        incoming_rules.pop('intraflow_pat', None)
        cfg.rules = {**DEFAULT_MANISH_TRADERS_RULES, **(cfg.rules or {}), **incoming_rules}
    cfg.save()
    safe_rules = dict(cfg.rules or {})
    safe_rules.pop('intraflow_pat', None)
    return Response(
        {
            'tenant_name': cfg.tenant_name,
            'is_enabled': cfg.is_enabled,
            'rules': safe_rules,
            'updated_at': cfg.updated_at,
        }
    )


@api_view(['GET', 'POST'])
@permission_classes([IsAuthenticated])
def intraflow_connection_view(request):
    """Check or update the IntraFlow PAT & URL used for WhatsApp dispatch."""
    from .models import WABAConfig
    from .services import _intraflow_config, check_intraflow_connection, verify_intraflow_credentials

    if request.method == 'GET':
        return Response(check_intraflow_connection())

    is_admin = request.user.is_superuser or request.user.groups.filter(name__icontains='Admin').exists()
    if not is_admin:
        return Response({'detail': 'Only Admin users can update IntraFlow connection.'}, status=status.HTTP_403_FORBIDDEN)

    data = request.data if isinstance(request.data, dict) else {}
    new_pat = str(data.get('intraflow_pat') or '').strip()
    if not new_pat:
        return Response({'detail': 'intraflow_pat is required.'}, status=status.HTTP_400_BAD_REQUEST)

    current_url, _ = _intraflow_config()
    target_url = str(data.get('intraflow_api_url') or '').strip().rstrip('/') or current_url
    verification = verify_intraflow_credentials(target_url, new_pat)
    if not verification.get('connected'):
        return Response(verification, status=status.HTTP_400_BAD_REQUEST)

    cfg = WABAConfig.get_manish_traders_config()
    rules = dict(cfg.rules or {})
    rules['intraflow_pat'] = new_pat
    if data.get('intraflow_api_url'):
        rules['intraflow_api_url'] = target_url
    cfg.rules = rules
    cfg.save()

    return Response({**verification, 'updated_at': cfg.updated_at})


@api_view(['GET'])
@permission_classes([IsAuthenticated])
def waba_dispatch_logs_view(request):
    qs = WABADispatchLog.objects.select_related(
        'waba_group', 'customer', 'employee', 'credit_invoice'
    ).all()
    ev = (request.query_params.get('event_type') or '').strip()
    if ev:
        qs = qs.filter(event_type=ev)
    return Response({'results': WABADispatchLogSerializer(qs[:50], many=True).data, 'count': qs.count()})


_WA_SENT_STATUSES = {'sent', 'delivered', 'read', 'simulated'}
_WA_PENDING_STATUSES = {'pending', 'queued', 'queued_intraflow'}
_WA_STATUS_PRIORITY = {
    'sent': 6,
    'failed': 5,
    'logged_offline': 4,
    'pending': 3,
    'skipped': 2,
    'dry_run': 1,
    'not_sent': 0,
}


def _normalize_wa_delivery_status(raw_status: str | None) -> str:
    s = str(raw_status or '').strip().lower()
    if s in _WA_SENT_STATUSES:
        return 'sent'
    if s in _WA_PENDING_STATUSES:
        return 'pending'
    if s in {'failed', 'logged_offline', 'skipped', 'dry_run'}:
        return s
    return 'not_sent'


def _extract_invoice_id_from_dedupe_key(dedupe_key: str | None) -> int | None:
    if not dedupe_key:
        return None
    parts = str(dedupe_key).split(':')
    if len(parts) >= 2 and parts[0] in {'posinv', 'pospending'}:
        try:
            return int(parts[1])
        except (TypeError, ValueError):
            return None
    return None


@api_view(['GET'])
@permission_classes([IsAuthenticated])
def invoice_delivery_report_view(request):
    """Return WhatsApp delivery status report across POS, Repair, and Replacement invoices."""
    from django.db.models import Q
    from backend.core.emergency_mask import clamp_emergency_date_from

    date_param = (request.query_params.get('date') or '').strip()
    date_from = (request.query_params.get('date_from') or '').strip()
    date_to = (request.query_params.get('date_to') or '').strip()
    store_id = (request.query_params.get('store') or '').strip()
    search = (request.query_params.get('search') or '').strip()
    channel_filter = (request.query_params.get('channel') or 'all').strip().lower()
    status_filter = (request.query_params.get('status') or 'all').strip().lower()

    if date_param:
        date_from = date_param
        date_to = date_param

    clamped_from = clamp_emergency_date_from(date_from or None)
    if clamped_from is not None:
        date_from = clamped_from.isoformat()

    qs = (
        Invoice.objects.select_related('store', 'customer', 'repair')
        .exclude(invoice_type='defective')
        .exclude(status='void')
    )
    if date_from:
        qs = qs.filter(created_at__date__gte=date_from)
    if date_to:
        qs = qs.filter(created_at__date__lte=date_to)
    if store_id:
        try:
            qs = qs.filter(store_id=int(store_id))
        except (TypeError, ValueError):
            pass
    if search:
        qs = qs.filter(Q(invoice_number__icontains=search) | Q(customer__name__icontains=search))

    rows = list(
        qs.order_by('-created_at', '-id').values(
            'id',
            'invoice_number',
            'store_id',
            'store__name',
            'customer_id',
            'customer__name',
            'invoice_type',
            'status',
            'total',
            'is_replacement_return',
            'repair__id',
            'created_at',
        )[:1000]
    )

    invoice_id_set = {r['id'] for r in rows}
    if invoice_id_set:
        from .services import sync_intraflow_delivery_statuses
        sync_intraflow_delivery_statuses(max_age_seconds=10)
    customer_id_set = {r['customer_id'] for r in rows if r.get('customer_id')}
    linked_customer_ids: set[int] = set()
    if customer_id_set:
        from .models import CustomerWABAGroup
        linked_customer_ids = set(
            CustomerWABAGroup.objects.filter(
                customer_id__in=customer_id_set,
                is_active=True,
                waba_group__is_active=True,
            ).values_list('customer_id', flat=True)
        )
    delivery_by_invoice: dict[int, dict] = {}

    if invoice_id_set:
        log_rows = (
            WABADispatchLog.objects.filter(
                event_type__in=[WABADispatchLog.EVENT_POS_INVOICE, WABADispatchLog.EVENT_POS_PENDING]
            )
            .order_by('-created_at', '-id')
            .values(
                'dedupe_key',
                'event_type',
                'status',
                'recipient',
                'waba_group__name',
                'provider_response',
                'created_at',
            )
        )
        for lr in log_rows:
            inv_id = _extract_invoice_id_from_dedupe_key(lr.get('dedupe_key'))
            if inv_id is None or inv_id not in invoice_id_set:
                continue
            norm_status = _normalize_wa_delivery_status(lr.get('status'))
            existing = delivery_by_invoice.get(inv_id)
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
            if existing is None:
                delivery_by_invoice[inv_id] = {
                    'delivery_status': norm_status,
                    'event_type': lr.get('event_type'),
                    'group_name': lr.get('waba_group__name') or '',
                    'recipient': lr.get('recipient') or '',
                    'sent_at': timezone.localtime(lr['created_at']).isoformat() if lr.get('created_at') else None,
                    'reason': reason,
                    'attempts': 1,
                }
            else:
                existing['attempts'] += 1
                if _WA_STATUS_PRIORITY.get(norm_status, 0) > _WA_STATUS_PRIORITY.get(existing['delivery_status'], 0):
                    existing['delivery_status'] = norm_status
                    existing['event_type'] = lr.get('event_type')
                    existing['group_name'] = lr.get('waba_group__name') or ''
                    existing['recipient'] = lr.get('recipient') or ''
                    existing['sent_at'] = (
                        timezone.localtime(lr['created_at']).isoformat() if lr.get('created_at') else None
                    )
                    existing['reason'] = reason

    def _empty_bucket():
        return {
            'total': 0,
            'sent': 0,
            'not_sent': 0,
            'failed': 0,
            'skipped': 0,
            'pending': 0,
            'logged_offline': 0,
            'dry_run': 0,
        }

    summary_all = _empty_bucket()
    summary_by_channel = {
        'pos': _empty_bucket(),
        'repair': _empty_bucket(),
        'replacement': _empty_bucket(),
    }

    all_items = []
    for r in rows:
        inv_type = str(r.get('invoice_type') or '').strip().lower()
        store_name = str(r.get('store__name') or '').strip()
        is_replacement = bool(r.get('is_replacement_return'))
        is_repair = bool(r.get('repair__id')) or store_name.lower() == 'repair' or inv_type in {'repair', 'pos_repair'}

        if is_replacement:
            channel = 'replacement'
        elif is_repair:
            channel = 'repair'
        else:
            channel = 'pos'

        dinfo = delivery_by_invoice.get(r['id'])
        dstatus = dinfo['delivery_status'] if dinfo else 'not_sent'

        has_linked_group = bool(r.get('customer_id') and r['customer_id'] in linked_customer_ids)
        has_real_dispatch = bool(dinfo and dstatus != 'skipped')
        if not has_linked_group and not has_real_dispatch:
            continue

        summary_all['total'] += 1
        summary_all[dstatus] = summary_all.get(dstatus, 0) + 1
        cb = summary_by_channel[channel]
        cb['total'] += 1
        cb[dstatus] = cb.get(dstatus, 0) + 1

        if channel_filter in {'pos', 'repair', 'replacement'} and channel != channel_filter:
            continue
        if status_filter != 'all':
            if status_filter == 'not_sent_any':
                if dstatus == 'sent':
                    continue
            elif dstatus != status_filter:
                continue

        reason_text = dinfo['reason'] if dinfo else ''
        if not dinfo and dstatus == 'not_sent':
            if inv_type in {'cash', 'upi', 'mixed'}:
                reason_text = f'Outside rule: {inv_type.upper()} sale (only credit invoices auto-send)'
            elif inv_type == 'pending' and is_repair:
                reason_text = 'Outside rule: pending repair draft'
            elif inv_type == 'pending':
                reason_text = 'Pending invoice not auto-dispatched'

        all_items.append(
            {
                'id': r['id'],
                'invoice_number': r['invoice_number'],
                'created_at': timezone.localtime(r['created_at']).isoformat() if r.get('created_at') else None,
                'store_name': store_name,
                'customer_name': r.get('customer__name') or 'Walk-in Customer',
                'invoice_type': inv_type,
                'status': r.get('status') or '',
                'total': f"{Decimal(str(r.get('total') or 0)):.2f}",
                'channel': channel,
                'delivery_status': dstatus,
                'event_type': dinfo['event_type'] if dinfo else None,
                'group_name': dinfo['group_name'] if dinfo else '',
                'recipient': dinfo['recipient'] if dinfo else '',
                'sent_at': dinfo['sent_at'] if dinfo else None,
                'reason': reason_text,
                'attempts': dinfo['attempts'] if dinfo else 0,
            }
        )

    return Response(
        {
            'date_from': date_from or None,
            'date_to': date_to or None,
            'summary': summary_all,
            'by_channel': summary_by_channel,
            'results': all_items,
            'count': len(all_items),
        }
    )


@api_view(['POST'])
@permission_classes([IsAuthenticated])
def openwa_send_view(request):
    """Send a WhatsApp text or document/PDF/image via IntraFlow OpenWA to a phone number or group."""
    import json as _json
    import urllib.error as _urllib_error
    import urllib.request as _urllib_request
    from .services import _intraflow_config

    data = request.data if isinstance(request.data, dict) else {}
    to = str(data.get('to') or '').strip()
    text = str(data.get('text') or data.get('message') or '').strip()
    file_url = str(data.get('file_url') or '').strip()
    file_base64 = str(data.get('file_base64') or data.get('image_base64') or '').strip()
    html_content = str(data.get('html_content') or '').strip()
    filename = str(data.get('filename') or data.get('image_filename') or '').strip()
    mimetype = str(data.get('mimetype') or '').strip()
    contact_name = str(data.get('contact_name') or '').strip()
    bypass_rate_cap = bool(data.get('bypass_rate_cap', True))

    if not to or (not text and not file_url and not file_base64 and not html_content):
        return Response(
            {'detail': 'to and at least one of text, file_url, file_base64, or html_content are required.'},
            status=status.HTTP_400_BAD_REQUEST,
        )

    if not file_base64 and not file_url and html_content:
        import base64 as _base64
        import io as _io
        try:
            from xhtml2pdf import pisa
        except ImportError:
            return Response({'detail': 'PDF renderer (xhtml2pdf) is not installed on server.'}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)
        pdf_buf = _io.BytesIO()
        pisa_status = pisa.CreatePDF(html_content, dest=pdf_buf, encoding='utf-8')
        pdf_bytes = pdf_buf.getvalue()
        if pisa_status.err or not pdf_bytes:
            return Response({'detail': 'Failed to render html_content to PDF.'}, status=status.HTTP_400_BAD_REQUEST)
        file_base64 = _base64.b64encode(pdf_bytes).decode('ascii')
        if not filename:
            filename = 'document.pdf'
        elif not filename.lower().endswith('.pdf'):
            filename = f'{filename}.pdf'
        if not mimetype:
            mimetype = 'application/pdf'

    base_url, pat = _intraflow_config()
    if not base_url:
        return Response({'detail': 'IntraFlow API URL is not configured.'}, status=status.HTTP_503_SERVICE_UNAVAILABLE)

    payload = {
        'to': to,
        'text': text,
        'contact_name': contact_name,
        'bypass_rate_cap': bypass_rate_cap,
    }
    if file_url:
        payload['file_url'] = file_url
    if file_base64:
        payload['file_base64'] = file_base64
    if filename:
        payload['filename'] = filename
    if mimetype:
        payload['mimetype'] = mimetype

    headers = {'Content-Type': 'application/json', 'Accept': 'application/json'}
    if pat:
        headers['Authorization'] = f'Bearer {pat}'

    req = _urllib_request.Request(
        f'{base_url.rstrip("/")}/api/v1/whatsapp/openwa/send',
        data=_json.dumps(payload).encode('utf-8'),
        headers=headers,
        method='POST',
    )
    try:
        with _urllib_request.urlopen(req, timeout=60) as resp:
            raw = resp.read().decode('utf-8', errors='replace')
            body = _json.loads(raw) if raw.strip() else {'status': 'queued'}
            return Response(body, status=resp.status)
    except _urllib_error.HTTPError as exc:
        err_raw = exc.read().decode('utf-8', errors='replace') if exc.fp else str(exc)
        try:
            err_body = _json.loads(err_raw)
        except Exception:
            err_body = {'detail': err_raw[:400]}
        return Response(err_body, status=exc.code)
    except Exception as exc:
        return Response({'detail': f'IntraFlow OpenWA request failed: {exc}'}, status=status.HTTP_502_BAD_GATEWAY)
