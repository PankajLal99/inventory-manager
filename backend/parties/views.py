from rest_framework import status
from rest_framework.decorators import api_view, permission_classes
from rest_framework.response import Response
from rest_framework.permissions import IsAuthenticated
from django.db.models import Q, Sum, Count, F, Case, When, Value, Subquery, OuterRef
from django.db import IntegrityError, transaction
from django.shortcuts import get_object_or_404
from django.core.cache import cache
from datetime import date, datetime
from calendar import monthrange
from decimal import Decimal
from hashlib import sha256
import json
import re
from .models import Customer, CustomerGroup, Supplier, LedgerEntry, PersonalCustomer, PersonalLedgerEntry, InternalCustomer, InternalLedgerEntry, PaymentReminder
from .serializers import CustomerSerializer, CustomerGroupSerializer, SupplierSerializer, LedgerEntrySerializer, PersonalCustomerSerializer, PersonalLedgerEntrySerializer, InternalCustomerSerializer, InternalLedgerEntrySerializer, PaymentReminderSerializer
from .internal_ledger_utils import resolve_invoices_for_internal_entries
from backend.credit.ledger_sync import sync_main_ledger_payment, unsync_main_ledger_payment

INTERNAL_LEDGER_GROUP_NAME = 'MTSHOP'


def _credit_invoice_plus_manual_payment_filter():
    """Credit-ledger view = invoices moved to ledger (status=credit) + manual received payments.
    Pending invoices do not affect ledger until user does 'Move to Ledger' (mark credit)."""
    return (
        Q(invoice__status='credit')
        # Replacement-return finalize credits are posted to ledger while invoice ends as paid.
        | Q(invoice__is_replacement_return=True, entry_type='credit')
        | Q(invoice__isnull=True, entry_type='credit')
    )


def _exclude_standard_ledger_group_entries(queryset):
    """Exclude ledger entries belonging to MTSHOP group."""
    return queryset.filter(
        Q(customer__isnull=True) | (
            ~Q(customer__customer_group__name__iexact=INTERNAL_LEDGER_GROUP_NAME)
        )
    )


def is_admin_user(user):
    """
    Check if user is an admin user.
    Returns True if:
    - User is in 'Admin' group, OR
    - User is superuser/staff and not in any application group (fallback)
    """
    user_groups = user.groups.values_list('name', flat=True)
    user_group_names = list(user_groups)
    
    # Check if user is in Admin group
    if 'Admin' in user_group_names:
        return True
    
    # Check if user is superuser/staff but not in any application group (fallback)
    application_groups = ['Admin', 'Retail', 'RetailAdmin', 'Wholesale', 'WholesaleAdmin', 'Repair', 'RepairAdmin']
    has_application_group = any(group in user_group_names for group in application_groups)
    
    if not has_application_group and (user.is_superuser or user.is_staff):
        return True
    
    return False


def can_access_personal_ledger(user):
    """Admin or Admin2 (Admin2 may also belong to other groups)."""
    if is_admin_user(user):
        return True
    return 'Admin2' in set(user.groups.values_list('name', flat=True))


def is_retail_admin_user(user):
    """Retail managers: same app nav as Retail but elevated (e.g. Payments delete)."""
    return 'RetailAdmin' in set(user.groups.values_list('name', flat=True))


def can_view_manual_payments_ledger(user):
    """
    Whether a non-admin may GET /ledger/entries/?manual_only=true (Payments page).

    Must stay aligned with frontend nav for Payments (Admin, RetailAdmin, Retail).
    Admins use is_admin_user() and bypass this.
    """
    names = set(user.groups.values_list('name', flat=True))
    return bool(names & {'Retail', 'RetailAdmin'})


def can_create_manual_payments(user):
    """Whether user may create manual payment ledger entries from Payments page."""
    names = set(user.groups.values_list('name', flat=True))
    return bool(names & {'Retail', 'RetailAdmin'})


# CustomerGroup views
@api_view(['GET', 'POST'])
@permission_classes([IsAuthenticated])
def customer_group_list_create(request):
    """List all customer groups or create a new group"""
    if request.method == 'GET':
        groups = CustomerGroup.objects.all()
        serializer = CustomerGroupSerializer(groups, many=True)
        return Response(serializer.data)
    else:
        serializer = CustomerGroupSerializer(data=request.data)
        if serializer.is_valid():
            serializer.save()
            return Response(serializer.data, status=status.HTTP_201_CREATED)
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)


@api_view(['GET', 'PUT', 'PATCH', 'DELETE'])
@permission_classes([IsAuthenticated])
def customer_group_detail(request, pk):
    """Retrieve, update or delete a customer group"""
    group = get_object_or_404(CustomerGroup, pk=pk)
    
    if request.method == 'GET':
        serializer = CustomerGroupSerializer(group)
        return Response(serializer.data)
    elif request.method == 'PUT':
        serializer = CustomerGroupSerializer(group, data=request.data)
        if serializer.is_valid():
            serializer.save()
            return Response(serializer.data)
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)
    elif request.method == 'PATCH':
        serializer = CustomerGroupSerializer(group, data=request.data, partial=True)
        if serializer.is_valid():
            serializer.save()
            return Response(serializer.data)
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)
    else:  # DELETE
        group.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)


def _set_no_cache_headers(response):
    """Set headers so the response is not stored in browser disk or memory cache."""
    response['Cache-Control'] = 'no-store, no-cache, must-revalidate, max-age=0'
    response['Pragma'] = 'no-cache'
    response['Expires'] = '0'


# Customer views
@api_view(['GET', 'POST'])
@permission_classes([IsAuthenticated])
def customer_list_create(request):
    """List all customers or create a new customer"""
    if request.method == 'GET':
        search = request.query_params.get('search', None)
        emoji_filter = (request.query_params.get('emoji') or '').strip()
        exact_name = request.query_params.get('exact_name', None)
        customer_group = request.query_params.get('customer_group', None)
        exclude_group = request.query_params.get('exclude_group', None)
        exclude_group_name = request.query_params.get('exclude_group_name', None)
        exclude_repair_and_ungrouped = (request.query_params.get('exclude_repair_and_ungrouped') or '').strip().lower() in {'1', 'true', 'yes'}
        limit_param = (request.query_params.get('limit') or '').strip().lower()
        is_active = (request.query_params.get('is_active') or '').strip().lower()
        if is_active not in {'', 'true', 'false'}:
            return Response({'is_active': ['Must be true or false.']}, status=status.HTTP_400_BAD_REQUEST)

        # Always fetch fresh customer list from database (no server-side cache)
        # Optimize with select_related / prefetch_related to prevent N+1 queries
        queryset = (
            Customer.objects.select_related('customer_group', 'salary_book_employee')
            .prefetch_related('credit_customers', 'waba_group_links__waba_group')
            .all()
            .order_by('-created_at')
        )
        if exact_name:
            queryset = queryset.filter(name__iexact=exact_name.strip())
        if search:
            search_clean = search.replace(' ', '').replace('-', '').replace('(', '').replace(')', '')
            queryset = queryset.filter(
                Q(name__icontains=search) |
                Q(phone__icontains=search) |
                Q(phone__icontains=search_clean) |
                Q(email__icontains=search)
            )
        if customer_group:
            queryset = queryset.filter(customer_group_id=customer_group)
        if is_active:
            queryset = queryset.filter(is_active=is_active == 'true')
        if emoji_filter:
            from backend.core.emoji_filters import build_emoji_name_q
            queryset = queryset.filter(build_emoji_name_q('name', emoji_filter))
        if exclude_group:
            queryset = queryset.exclude(customer_group_id=exclude_group)
        if exclude_group_name:
            group_pattern = rf'^\s*{re.escape(exclude_group_name.strip())}\s*$'
            queryset = queryset.exclude(customer_group__name__iregex=group_pattern)
        if exclude_repair_and_ungrouped:
            queryset = queryset.exclude(customer_group__name__iexact='REPAIR').exclude(
                Q(customer_group__isnull=True) | Q(customer_group__name__isnull=True) | Q(customer_group__name__exact='')
            )
        if limit_param == 'all':
            pass
        elif limit_param.isdigit() and int(limit_param) > 0:
            queryset = queryset[:int(limit_param)]
        else:
            queryset = queryset[:100]  # Limit results for search performance
        serializer = CustomerSerializer(queryset, many=True)
        response = Response(serializer.data)
        _set_no_cache_headers(response)
        return response
    else:
        serializer = CustomerSerializer(data=request.data)
        if serializer.is_valid():
            customer = serializer.save()
            from backend.core.model_cache import invalidate_customer_cache
            invalidate_customer_cache(customer)  # clears list cache so new customer appears
            # Ledger account is auto-created implicitly through the model relationship
            return Response(serializer.data, status=status.HTTP_201_CREATED)
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)


@api_view(['GET', 'PUT', 'PATCH', 'DELETE'])
@permission_classes([IsAuthenticated])
def customer_detail(request, pk):
    """Retrieve, update or delete a customer"""
    customer = get_object_or_404(Customer, pk=pk)
    
    if request.method == 'GET':
        serializer = CustomerSerializer(customer)
        response = Response(serializer.data)
        _set_no_cache_headers(response)
        return response
    elif request.method == 'PUT':
        sync_raw = request.data.get('sync_to_credit_ledger', True)
        sync_to_credit = (
            str(sync_raw).lower() in ('1', 'true', 'yes')
            if isinstance(sync_raw, str)
            else bool(sync_raw)
        )
        if not sync_to_credit:
            customer._skip_credit_sync = True
        serializer = CustomerSerializer(customer, data=request.data)
        if serializer.is_valid():
            serializer.save()
            from backend.core.model_cache import invalidate_customer_cache
            invalidate_customer_cache(customer)  # clears detail + list cache
            return Response(serializer.data)
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)
    elif request.method == 'PATCH':
        sync_raw = request.data.get('sync_to_credit_ledger', True)
        sync_to_credit = (
            str(sync_raw).lower() in ('1', 'true', 'yes')
            if isinstance(sync_raw, str)
            else bool(sync_raw)
        )
        if not sync_to_credit:
            customer._skip_credit_sync = True
        serializer = CustomerSerializer(customer, data=request.data, partial=True)
        if serializer.is_valid():
            serializer.save()
            from backend.core.model_cache import invalidate_customer_cache
            invalidate_customer_cache(customer)  # clears detail + list cache
            return Response(serializer.data)
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)
    else:  # DELETE
        from backend.core.model_cache import invalidate_customer_cache
        invalidate_customer_cache(customer)
        customer.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)


@api_view(['GET'])
@permission_classes([IsAuthenticated])
def customer_balance(request, pk):
    """Get customer credit balance"""
    customer = get_object_or_404(Customer, pk=pk)
    return Response({'credit_balance': customer.credit_balance, 'credit_limit': customer.credit_limit})


@api_view(['POST'])
@permission_classes([IsAuthenticated])
def customer_adjust_credit(request, pk):
    """Adjust customer credit balance"""
    from decimal import Decimal
    customer = get_object_or_404(Customer, pk=pk)
    amount = Decimal(str(request.data.get('amount', 0)))
    customer.credit_balance += amount
    customer.save()
    return Response({'credit_balance': customer.credit_balance})


@api_view(['GET', 'POST'])
@permission_classes([IsAuthenticated])
def payment_reminder_list_create(request):
    """List payment reminders or create a new reminder."""
    if request.method == 'GET':
        queryset = PaymentReminder.objects.select_related('customer', 'customer__customer_group').all()
        search = request.query_params.get('search')
        customer_group = request.query_params.get('customer_group')
        customer_id = request.query_params.get('customer')
        date_from = request.query_params.get('date_from')
        date_to = request.query_params.get('date_to')
        month = request.query_params.get('month')
        include_settled = request.query_params.get('include_settled', 'false').lower() == 'true'

        if not include_settled:
            queryset = queryset.filter(is_settled=False)

        if search:
            queryset = queryset.filter(
                Q(customer__name__icontains=search) |
                Q(customer__phone__icontains=search) |
                Q(customer__email__icontains=search)
            )
        if customer_group:
            queryset = queryset.filter(customer__customer_group_id=customer_group)
        if customer_id:
            queryset = queryset.filter(customer_id=customer_id)
        if date_from:
            queryset = queryset.filter(due_date__gte=date_from)
        if date_to:
            queryset = queryset.filter(due_date__lte=date_to)
        if month:
            try:
                month_start = datetime.strptime(f"{month}-01", "%Y-%m-%d").date()
                month_end = date(month_start.year, month_start.month, monthrange(month_start.year, month_start.month)[1])
                queryset = queryset.filter(due_date__gte=month_start, due_date__lte=month_end)
            except ValueError:
                return Response({'error': 'Invalid month format. Use YYYY-MM.'}, status=status.HTTP_400_BAD_REQUEST)

        queryset = queryset.order_by('due_date', 'customer__name')
        serializer = PaymentReminderSerializer(queryset, many=True)
        return Response(serializer.data)

    else:
        serializer = PaymentReminderSerializer(data=request.data)
        if serializer.is_valid():
            serializer.save()
            return Response(serializer.data, status=status.HTTP_201_CREATED)
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)


@api_view(['GET', 'PATCH', 'DELETE'])
@permission_classes([IsAuthenticated])
def payment_reminder_detail(request, reminder_id):
    """Retrieve, update, or delete a payment reminder."""
    reminder = get_object_or_404(PaymentReminder, pk=reminder_id)
    if request.method == 'GET':
        return Response(PaymentReminderSerializer(reminder).data)
    if request.method == 'PATCH':
        serializer = PaymentReminderSerializer(reminder, data=request.data, partial=True)
        if serializer.is_valid():
            updated_reminder = serializer.save()
            if updated_reminder.is_settled and not updated_reminder.settled_at:
                from django.utils import timezone
                updated_reminder.settled_at = timezone.now()
                updated_reminder.save(update_fields=['settled_at'])
            if not updated_reminder.is_settled and (updated_reminder.settled_at or updated_reminder.settled_payment_id):
                updated_reminder.settled_at = None
                updated_reminder.settled_payment = None
                updated_reminder.save(update_fields=['settled_at', 'settled_payment'])
            return Response(PaymentReminderSerializer(updated_reminder).data)
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)
    reminder.delete()
    return Response(status=status.HTTP_204_NO_CONTENT)


@api_view(['GET'])
@permission_classes([IsAuthenticated])
def payment_reminder_calendar(request):
    """Calendar data for payment reminders with customer/date/group filters."""
    month_param = request.query_params.get('month')
    date_from = request.query_params.get('date_from')
    date_to = request.query_params.get('date_to')
    search = request.query_params.get('search')
    customer_group = request.query_params.get('customer_group')

    today = date.today()
    if month_param:
        try:
            month_start = datetime.strptime(f"{month_param}-01", "%Y-%m-%d").date()
        except ValueError:
            return Response({'error': 'Invalid month format. Use YYYY-MM.'}, status=status.HTTP_400_BAD_REQUEST)
    else:
        month_start = date(today.year, today.month, 1)

    month_end = date(month_start.year, month_start.month, monthrange(month_start.year, month_start.month)[1])
    visible_start = month_start
    visible_end = month_end

    if date_from:
        try:
            from_date = datetime.strptime(date_from, "%Y-%m-%d").date()
        except ValueError:
            return Response({'error': 'Invalid date_from format. Use YYYY-MM-DD.'}, status=status.HTTP_400_BAD_REQUEST)
        if from_date > visible_start:
            visible_start = from_date

    if date_to:
        try:
            to_date = datetime.strptime(date_to, "%Y-%m-%d").date()
        except ValueError:
            return Response({'error': 'Invalid date_to format. Use YYYY-MM-DD.'}, status=status.HTTP_400_BAD_REQUEST)
        if to_date < visible_end:
            visible_end = to_date

    if visible_start > visible_end:
        return Response({'error': 'date_from cannot be greater than date_to.'}, status=status.HTTP_400_BAD_REQUEST)

    customers_qs = Customer.objects.select_related('customer_group').all()
    if search:
        customers_qs = customers_qs.filter(
            Q(name__icontains=search) |
            Q(phone__icontains=search) |
            Q(email__icontains=search)
        )
    if customer_group:
        customers_qs = customers_qs.filter(customer_group_id=customer_group)

    # Match Ledger (Vyapaar) "Credit Only" behavior:
    # use only credit-invoice ledger entries and compute due as debit - credit.
    ledger_grouped = LedgerEntry.objects.filter(
        customer__in=customers_qs,
        customer__isnull=False,
    ).filter(
        _credit_invoice_plus_manual_payment_filter()
    ).values('customer').annotate(
        total_credit=Sum(Case(When(entry_type='credit', then=F('amount')), default=Value(Decimal('0.00')))),
        total_debit=Sum(Case(When(entry_type='debit', then=F('amount')), default=Value(Decimal('0.00')))),
    )

    outstanding_by_customer = {}
    eligible_customer_ids = []
    for row in ledger_grouped:
        total_credit = row.get('total_credit') or Decimal('0.00')
        total_debit = row.get('total_debit') or Decimal('0.00')
        outstanding = total_debit - total_credit
        if outstanding > 0:
            customer_id = row['customer']
            eligible_customer_ids.append(customer_id)
            outstanding_by_customer[customer_id] = outstanding

    customers_qs = customers_qs.filter(id__in=eligible_customer_ids).order_by('name')

    reminders_qs = PaymentReminder.objects.select_related('customer', 'customer__customer_group').filter(
        customer__in=customers_qs,
        due_date__gte=visible_start,
        due_date__lte=visible_end,
        is_settled=False,
    )

    reminders = list(reminders_qs)
    reminders_by_customer = {}
    for reminder in reminders:
        key = reminder.customer_id
        due_key = reminder.due_date.isoformat()
        if key not in reminders_by_customer:
            reminders_by_customer[key] = {}
        outstanding_amount = outstanding_by_customer.get(key, Decimal('0.00'))
        if outstanding_amount <= 0:
            continue
        existing = reminders_by_customer[key].get(due_key, Decimal('0.00'))
        # Show outstanding ledger amount on each due date cell.
        reminders_by_customer[key][due_key] = outstanding_amount if outstanding_amount > existing else existing

    # If customer has ledger outstanding but no reminder in visible range,
    # place the amount on a fallback day so it is visible in calendar.
    fallback_day = today if visible_start <= today <= visible_end else visible_start
    fallback_day_key = fallback_day.isoformat()
    for customer_id in eligible_customer_ids:
        if outstanding_by_customer.get(customer_id, Decimal('0.00')) <= 0:
            continue
        customer_days = reminders_by_customer.setdefault(customer_id, {})
        if customer_days:
            continue
        customer_days[fallback_day_key] = outstanding_by_customer[customer_id]

    days = []
    cursor = visible_start
    while cursor <= visible_end:
        days.append(cursor.isoformat())
        cursor = cursor.fromordinal(cursor.toordinal() + 1)

    customers = []
    total_due = Decimal('0.00')
    for customer in customers_qs:
        daily_totals = reminders_by_customer.get(customer.id, {})
        customer_total = outstanding_by_customer.get(customer.id, Decimal('0.00'))
        total_due += customer_total
        customers.append({
            'id': customer.id,
            'name': customer.name,
            'customer_group': customer.customer_group_id,
            'customer_group_name': customer.customer_group.name if customer.customer_group else '',
            'daily_totals': {k: str(v) for k, v in daily_totals.items()},
            'total_due': str(customer_total),
        })

    reminder_data = PaymentReminderSerializer(reminders, many=True).data
    return Response({
        'month': month_start.strftime('%Y-%m'),
        'month_start': visible_start.isoformat(),
        'month_end': visible_end.isoformat(),
        'calendar_month_start': month_start.isoformat(),
        'calendar_month_end': month_end.isoformat(),
        'days': days,
        'total_due': str(total_due),
        'customers_count': len(customers),
        'customers': customers,
        'reminders': reminder_data,
    })


# Supplier views
def _sync_customer_name_for_supplier_rename(old_name: str, new_name: str) -> None:
    """
    Keep customer/ledger naming in sync when a supplier is renamed.
    Ledger screens read customer.name via FK, so renaming the customer is enough.
    """
    old_name = (old_name or '').strip()
    new_name = (new_name or '').strip()
    if not old_name or not new_name:
        return
    if old_name.lower() == new_name.lower():
        return

    matching_customers = Customer.objects.filter(name__iexact=old_name).exclude(name__iexact=new_name)
    if not matching_customers.exists():
        return

    # Customer.name is unique, so if target name already exists, skip rename safely.
    if Customer.objects.filter(name__iexact=new_name).exclude(name__iexact=old_name).exists():
        return

    from backend.core.model_cache import invalidate_customer_cache

    for customer in matching_customers:
        customer.name = new_name
        try:
            with transaction.atomic():
                customer.save(update_fields=['name'])
        except IntegrityError:
            # Keep supplier update successful even if customer rename conflicts.
            continue
        invalidate_customer_cache(customer)


@api_view(['GET', 'POST'])
@permission_classes([IsAuthenticated])
def supplier_list_create(request):
    """List all suppliers or create a new supplier"""
    if request.method == 'GET':
        queryset = Supplier.objects.all().order_by('name')
        search = request.query_params.get('search', None)
        if search:
            queryset = queryset.filter(
                Q(name__icontains=search) | 
                Q(phone__icontains=search) | 
                Q(code__icontains=search) |
                Q(email__icontains=search)
            )
        serializer = SupplierSerializer(queryset, many=True)
        return Response(serializer.data)
    else:
        serializer = SupplierSerializer(data=request.data)
        if serializer.is_valid():
            serializer.save()
            return Response(serializer.data, status=status.HTTP_201_CREATED)
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)


@api_view(['GET', 'PUT', 'PATCH', 'DELETE'])
@permission_classes([IsAuthenticated])
def supplier_detail(request, pk):
    """Retrieve, update or delete a supplier"""
    supplier = get_object_or_404(Supplier, pk=pk)
    
    if request.method == 'GET':
        serializer = SupplierSerializer(supplier)
        return Response(serializer.data)
    elif request.method == 'PUT':
        old_name = supplier.name
        serializer = SupplierSerializer(supplier, data=request.data)
        if serializer.is_valid():
            updated_supplier = serializer.save()
            _sync_customer_name_for_supplier_rename(old_name, updated_supplier.name)
            return Response(serializer.data)
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)
    elif request.method == 'PATCH':
        old_name = supplier.name
        serializer = SupplierSerializer(supplier, data=request.data, partial=True)
        if serializer.is_valid():
            updated_supplier = serializer.save()
            _sync_customer_name_for_supplier_rename(old_name, updated_supplier.name)
            return Response(serializer.data)
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)
    else:  # DELETE
        supplier.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)


# Ledger views (Admin only)


def _ledger_entries_base_queryset(request):
    """Build base LedgerEntry queryset from request query params (same filters as list view)."""
    from backend.core.emergency_mask import clamp_emergency_date_from

    queryset = _exclude_standard_ledger_group_entries(LedgerEntry.objects.all())
    customer_id = request.query_params.get('customer', None)
    customer_group_id = request.query_params.get('customer_group', None)
    date_from = request.query_params.get('date_from', None)
    date_to = request.query_params.get('date_to', None)
    entry_type = request.query_params.get('entry_type', None)
    payment_mode = request.query_params.get('payment_mode', None)
    search = request.query_params.get('search', None)
    store_id = request.query_params.get('store', None)
    invoice_status = request.query_params.get('invoice_status', None)
    manual_only = (request.query_params.get('manual_only') or '').strip().lower() in {'1', 'true', 'yes'}

    # Emergency mask: raise floor so older ledger rows are hidden (not deleted)
    clamped_from = clamp_emergency_date_from(date_from)
    if clamped_from is not None:
        date_from = clamped_from.isoformat()

    # Ledger views should include:
    # - all invoice-linked entries
    # - manual entries only when marked as sent
    # Payments page passes manual_only=true and needs unsent rows visible there.
    if not manual_only:
        queryset = queryset.filter(
            Q(invoice__isnull=False) | Q(invoice__isnull=True, is_sent=True)
        )

    if invoice_status:
        if invoice_status == 'credit':
            queryset = queryset.filter(_credit_invoice_plus_manual_payment_filter())
        else:
            queryset = queryset.filter(invoice__status=invoice_status)
    if store_id:
        queryset = queryset.filter(
            Q(invoice__store_id=store_id) | Q(invoice__isnull=True)
        )
    if customer_id:
        queryset = queryset.filter(customer_id=customer_id)
    if customer_group_id:
        queryset = queryset.filter(customer__customer_group_id=customer_group_id)
    if date_from or date_to:
        date_filter = Q()
        if date_from and date_to:
            date_filter = Q(created_at__isnull=True) | (Q(created_at__date__gte=date_from) & Q(created_at__date__lte=date_to))
        elif date_from:
            date_filter = Q(created_at__isnull=True) | Q(created_at__date__gte=date_from)
        elif date_to:
            date_filter = Q(created_at__isnull=True) | Q(created_at__date__lte=date_to)
        queryset = queryset.filter(date_filter)
    if entry_type:
        queryset = queryset.filter(entry_type=entry_type)
    if payment_mode:
        queryset = queryset.filter(payment_mode=payment_mode)
    if manual_only:
        queryset = queryset.filter(invoice__isnull=True)
    if search:
        queryset = queryset.filter(
            Q(customer__name__icontains=search) |
            Q(customer__phone__icontains=search) |
            Q(description__icontains=search) |
            Q(invoice__invoice_number__icontains=search)
        )
    return queryset


@api_view(['GET'])
@permission_classes([IsAuthenticated])
def ledger_by_customer(request):
    """Get ledger entries aggregated by customer (Admin only). Returns one row per customer with totals.
    Use this for credit-only view to avoid loading all entries; supports same filters as entries list."""
    if not is_admin_user(request.user):
        return Response({'error': 'Only Admin users can access ledger'}, status=status.HTTP_403_FORBIDDEN)
    base = _ledger_entries_base_queryset(request)
    latest_desc = base.filter(customer_id=OuterRef('customer')).order_by('-created_at', '-id').values('description')[:1]
    grouped = base.values('customer', 'customer__name', 'customer__customer_group__name').annotate(
        total_credit=Sum(Case(When(entry_type='credit', then=F('amount')), default=Value(Decimal('0')))),
        total_debit=Sum(Case(When(entry_type='debit', then=F('amount')), default=Value(Decimal('0')))),
        entry_count=Count('id'),
        latest_description=Subquery(latest_desc)
    ).order_by('customer__name')
    out = []
    for row in grouped:
        total_credit = row['total_credit'] or Decimal('0.00')
        total_debit = row['total_debit'] or Decimal('0.00')
        net = total_credit - total_debit
        out.append({
            'customer_id': row['customer'],
            'customer_name': row['customer__name'] or 'Anonymous',
            'customer_group_name': row['customer__customer_group__name'] or '',
            'total_credit': str(total_credit),
            'total_debit': str(total_debit),
            'net_amount': str(net),
            'entry_count': row['entry_count'],
            'latest_description': row['latest_description'] or '',
        })
    return Response(out)


@api_view(['GET', 'POST'])
@permission_classes([IsAuthenticated])
def ledger_entry_list_create(request):
    """List ledger entries; non-admin create is limited to manual payments.

    Non-admin users are allowed:
    - GET only for manual payments view (`manual_only=true`)
    - POST only for manual credit payments (Payments page flow)
    """
    is_admin = is_admin_user(request.user)
    if not is_admin:
        if request.method == 'GET':
            manual_only = (request.query_params.get('manual_only') or '').strip().lower() in {'1', 'true', 'yes'}
            if not manual_only:
                return Response({'error': 'Only Admin users can access ledger'}, status=status.HTTP_403_FORBIDDEN)
            if not can_view_manual_payments_ledger(request.user):
                return Response({'error': 'You do not have permission to view manual payments'}, status=status.HTTP_403_FORBIDDEN)
        else:  # POST
            if not can_create_manual_payments(request.user):
                return Response({'error': 'Only Admin users can access ledger'}, status=status.HTTP_403_FORBIDDEN)

    if request.method == 'GET':
        queryset = _exclude_standard_ledger_group_entries(
            LedgerEntry.objects.select_related('customer', 'customer__customer_group', 'invoice', 'created_by').all()
        )
        customer_id = request.query_params.get('customer', None)
        customer_group_id = request.query_params.get('customer_group', None)
        date_from = request.query_params.get('date_from', None)
        date_to = request.query_params.get('date_to', None)
        entry_type = request.query_params.get('entry_type', None)
        payment_mode = request.query_params.get('payment_mode', None)
        search = request.query_params.get('search', None)
        store_id = request.query_params.get('store', None)
        invoice_status = request.query_params.get('invoice_status', None)
        manual_only = (request.query_params.get('manual_only') or '').strip().lower() in {'1', 'true', 'yes'}

        # For ledger screens (manual_only=false), show only sent manual entries.
        if not manual_only:
            queryset = queryset.filter(
                Q(invoice__isnull=False) | Q(invoice__isnull=True, is_sent=True)
            )
        
        # Filter by invoice status if provided (only show entries from invoices with this status)
        if invoice_status:
            if invoice_status == 'credit':
                queryset = queryset.filter(_credit_invoice_plus_manual_payment_filter())
            else:
                queryset = queryset.filter(invoice__status=invoice_status)
        
        # Filter by store if provided (through invoice relationship)
        if store_id:
            queryset = queryset.filter(
                Q(invoice__store_id=store_id) | Q(invoice__isnull=True)
            )
        
        if customer_id:
            queryset = queryset.filter(customer_id=customer_id)
        if customer_group_id:
            queryset = queryset.filter(customer__customer_group_id=customer_group_id)
        if date_from or date_to:
            date_filter = Q()
            if date_from and date_to:
                date_filter = Q(created_at__isnull=True) | (Q(created_at__date__gte=date_from) & Q(created_at__date__lte=date_to))
            elif date_from:
                date_filter = Q(created_at__isnull=True) | Q(created_at__date__gte=date_from)
            elif date_to:
                date_filter = Q(created_at__isnull=True) | Q(created_at__date__lte=date_to)
            queryset = queryset.filter(date_filter)
        if entry_type:
            queryset = queryset.filter(entry_type=entry_type)
        if payment_mode:
            queryset = queryset.filter(payment_mode=payment_mode)
        if manual_only:
            queryset = queryset.filter(invoice__isnull=True)
        if search:
            queryset = queryset.filter(
                Q(customer__name__icontains=search) |
                Q(customer__phone__icontains=search) |
                Q(description__icontains=search) |
                Q(invoice__invoice_number__icontains=search)
            )
        
        queryset = queryset.order_by('-created_at', '-id')
        serializer = LedgerEntrySerializer(queryset, many=True)
        return Response(serializer.data)
    else:  # POST
        if not is_admin:
            entry_type = (request.data.get('entry_type') or '').strip().lower()
            customer_id = request.data.get('customer')
            if entry_type != 'credit' or not customer_id:
                return Response({'error': 'Only manual credit payments are allowed'}, status=status.HTTP_403_FORBIDDEN)
        serializer = LedgerEntrySerializer(data=request.data)
        if serializer.is_valid():
            customer = serializer.validated_data.get('customer')
            if customer and customer.customer_group and (customer.customer_group.name or '').upper() == INTERNAL_LEDGER_GROUP_NAME:
                return Response(
                    {'error': f'Customers in {INTERNAL_LEDGER_GROUP_NAME} group are only allowed in Internal Ledger.'},
                    status=status.HTTP_400_BAD_REQUEST
                )
            # Handle custom date if provided, otherwise use current time
            from django.utils import timezone
            entry = serializer.save(created_by=request.user)
            # Set created_at if not provided (defaults to now)
            if not entry.created_at:
                entry.created_at = timezone.now()
                entry.save(update_fields=['created_at'])
            
            # Manual entries should affect ledger only when sent is checked.
            # Invoice-linked entries always affect ledger balance.
            if _entry_affects_customer_balance(entry):
                _apply_ledger_entry_balance(entry)
            # Propagate edit to any mirrored Shop Boy (InternalLedgerEntry) row
            try:
                mirrored_rows = list(InternalLedgerEntry.objects.filter(source_ledger_entry_id=entry.id))
                for m in mirrored_rows:
                    _reverse_ledger_entry_balance(m)
                    m.entry_type = entry.entry_type
                    m.amount = entry.amount
                    if entry.description is not None:
                        m.description = entry.description
                    m.created_at = entry.created_at
                    m.save(update_fields=['entry_type', 'amount', 'description', 'created_at'])
                    _apply_ledger_entry_balance(m)
            except Exception:
                pass
            if entry.invoice_id is None and entry.entry_type == 'credit':
                sync_main_ledger_payment(entry, request.user)
                if (entry.payment_mode or '').strip().lower() in {'cash', 'upi', 'mix', 'mixed'}:
                    try:
                        from backend.waba.services import notify_salary_group_payment

                        notify_salary_group_payment(
                            entry.customer,
                            entry_type=entry.entry_type,
                            amount=entry.amount,
                            payment_mode=entry.payment_mode,
                            description=entry.description or '',
                            cash_amount=entry.cash_amount,
                            upi_amount=entry.upi_amount,
                            source_key=f'le:{entry.id}',
                        )
                    except Exception:
                        pass
            
            return Response(LedgerEntrySerializer(entry).data, status=status.HTTP_201_CREATED)
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)


def _reverse_ledger_entry_balance(entry):
    """Reverse the effect of a ledger entry on customer credit_balance."""
    if entry.customer:
        if entry.entry_type == 'credit':
            entry.customer.credit_balance -= entry.amount
        elif entry.entry_type == 'debit':
            entry.customer.credit_balance += entry.amount
        entry.customer.save()


def _apply_ledger_entry_balance(entry):
    """Apply the effect of a ledger entry on customer credit_balance."""
    if entry.customer:
        if entry.entry_type == 'credit':
            entry.customer.credit_balance += entry.amount
        elif entry.entry_type == 'debit':
            entry.customer.credit_balance -= entry.amount
        entry.customer.save()


def _entry_affects_customer_balance(entry):
    """Invoice entries always count; manual entries count only when sent."""
    if entry.invoice_id is not None:
        return True
    return bool(entry.is_sent)


@api_view(['GET', 'PATCH', 'DELETE'])
@permission_classes([IsAuthenticated])
def ledger_entry_retrieve_update_destroy(request, entry_id):
    """Retrieve, update or delete a ledger entry.

    Admin: full access.
    RetailAdmin: full access for manual entries.
    Retail: PATCH manual entries with `is_sent` only.
    """
    entry = get_object_or_404(_exclude_standard_ledger_group_entries(LedgerEntry.objects.all()), pk=entry_id)
    is_admin = is_admin_user(request.user)
    retail_admin_manual = (
        not is_admin
        and is_retail_admin_user(request.user)
        and entry.invoice_id is None
    )
    retail_manual = (
        not is_admin
        and can_view_manual_payments_ledger(request.user)
        and entry.invoice_id is None
    )
    if request.method == 'DELETE':
        if not is_admin and not retail_admin_manual:
            return Response({'error': 'Only Admin users can edit/delete ledger entries'}, status=status.HTTP_403_FORBIDDEN)
    else:
        if not is_admin and not retail_manual:
            return Response({'error': 'Only Admin users can edit/delete ledger entries'}, status=status.HTTP_403_FORBIDDEN)
    if request.method == 'GET':
        serializer = LedgerEntrySerializer(entry)
        return Response(serializer.data)
    if request.method == 'PATCH':
        # Reverse/apply only when entry participates in customer balance.
        old_affects_balance = _entry_affects_customer_balance(entry)
        if old_affects_balance:
            _reverse_ledger_entry_balance(entry)
        partial_data = request.data
        if is_admin or is_retail_admin_user(request.user):
            allowed = {'entry_type', 'payment_mode', 'cash_amount', 'upi_amount', 'amount', 'description', 'created_at', 'is_sent'}
        else:
            allowed = {'is_sent'}
        update_data = {k: v for k, v in partial_data.items() if k in allowed}
        if not update_data:
            if old_affects_balance:
                _apply_ledger_entry_balance(entry)
            return Response({'error': 'No editable fields provided'}, status=status.HTTP_400_BAD_REQUEST)
        serializer = LedgerEntrySerializer(entry, data=update_data, partial=True)
        if serializer.is_valid():
            entry = serializer.save()
            if _entry_affects_customer_balance(entry):
                _apply_ledger_entry_balance(entry)
            # Propagate edit to any mirrored Shop Boy (InternalLedgerEntry) row
            try:
                mirrored_rows = list(InternalLedgerEntry.objects.filter(source_ledger_entry_id=entry.id))
                for m in mirrored_rows:
                    _reverse_ledger_entry_balance(m)
                    m.entry_type = entry.entry_type
                    m.amount = entry.amount
                    if entry.description is not None:
                        m.description = entry.description
                    m.created_at = entry.created_at
                    m.save(update_fields=['entry_type', 'amount', 'description', 'created_at'])
                    _apply_ledger_entry_balance(m)
            except Exception:
                pass
            if entry.invoice_id is None and entry.entry_type == 'credit':
                sync_main_ledger_payment(entry, request.user)
                if (entry.payment_mode or '').strip().lower() in {'cash', 'upi', 'mix', 'mixed'}:
                    try:
                        from backend.waba.services import notify_salary_group_payment

                        notify_salary_group_payment(
                            entry.customer,
                            entry_type=entry.entry_type,
                            amount=entry.amount,
                            payment_mode=entry.payment_mode,
                            description=entry.description or '',
                            cash_amount=entry.cash_amount,
                            upi_amount=entry.upi_amount,
                            source_key=f'le:{entry.id}',
                        )
                    except Exception:
                        pass
            return Response(LedgerEntrySerializer(entry).data)
        if old_affects_balance:
            _apply_ledger_entry_balance(entry)  # Restore on validation error
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)
    if request.method == 'DELETE':
        # Propagate delete to any mirrored Shop Boy (InternalLedgerEntry) row
        try:
            mirrored_rows = list(InternalLedgerEntry.objects.filter(source_ledger_entry_id=entry.id))
            for m in mirrored_rows:
                m_id = m.id
                _reverse_ledger_entry_balance(m)
                m.delete()
                try:
                    from backend.salary_book.services.mtshop_advances import (
                        void_advance_for_internal_entry,
                    )
                    void_advance_for_internal_entry(m_id, updated_by=request.user)
                except Exception:
                    pass
        except Exception:
            pass
        if entry.invoice_id is None and entry.entry_type == 'credit':
            unsync_main_ledger_payment(entry)
        if _entry_affects_customer_balance(entry):
            _reverse_ledger_entry_balance(entry)
        entry.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)


@api_view(['GET'])
@permission_classes([IsAuthenticated])
def ledger_summary(request):
    """Get ledger summary: Total Credit, Total Debit, Number of Accounts (Admin only)"""
    # Check Admin permission
    if not is_admin_user(request.user):
        return Response({'error': 'Only Admin users can access ledger'}, status=status.HTTP_403_FORBIDDEN)
    store_id = request.query_params.get('store', None)
    invoice_status = request.query_params.get('invoice_status', None)
    
    # Base queryset - filter by store if provided (through invoice relationship)
    # Note: LedgerEntry doesn't have direct store field, but can filter via invoice__store
    # Include manual entries (without invoices) OR entries with invoices from the selected store
    base_queryset = _exclude_standard_ledger_group_entries(LedgerEntry.objects.all()).filter(
        Q(invoice__isnull=False) | Q(invoice__isnull=True, is_sent=True)
    )
    
    # Filter by invoice status if provided (only show entries from invoices with this status)
    if invoice_status:
        if invoice_status == 'credit':
            base_queryset = base_queryset.filter(_credit_invoice_plus_manual_payment_filter())
        else:
            base_queryset = base_queryset.filter(invoice__status=invoice_status)
    
    if store_id:
        # Include entries that have invoices from the specified store OR manual entries (no invoice)
        # But if invoice_status is set, we only want entries with invoices (no manual entries)
        if invoice_status:
            base_queryset = base_queryset.filter(invoice__store_id=store_id)
        else:
            base_queryset = base_queryset.filter(
                Q(invoice__store_id=store_id) | Q(invoice__isnull=True)
            )
    
    total_credit = base_queryset.filter(entry_type='credit').aggregate(
        total=Sum('amount')
    )['total'] or Decimal('0.00')
    
    total_debit = base_queryset.filter(entry_type='debit').aggregate(
        total=Sum('amount')
    )['total'] or Decimal('0.00')
    
    # Count unique customers with ledger entries (filtered by store and invoice_status if provided)
    if store_id or invoice_status:
        num_accounts = Customer.objects.filter(
            ledger_entries__in=base_queryset
        ).distinct().count()
    else:
        num_accounts = Customer.objects.filter(ledger_entries__isnull=False).distinct().count()
    
    return Response({
        'total_credit': str(total_credit),
        'total_debit': str(total_debit),
        'num_accounts': num_accounts,
        'balance': str(total_credit - total_debit)
    })


@api_view(['GET'])
@permission_classes([IsAuthenticated])
def ledger_customer_detail(request, customer_id):
    """Get ledger entries for a specific customer with running balance (Admin only).
    Query params: store, date_from, date_to, entry_type, search, invoice_status (e.g. 'credit')."""
    # Check Admin permission
    if not is_admin_user(request.user):
        return Response({'error': 'Only Admin users can access ledger'}, status=status.HTTP_403_FORBIDDEN)
    customer = get_object_or_404(
        Customer.objects.exclude(customer_group__name__iexact=INTERNAL_LEDGER_GROUP_NAME),
        pk=customer_id
    )
    store_id = request.query_params.get('store', None)
    date_from = request.query_params.get('date_from', None)
    date_to = request.query_params.get('date_to', None)
    entry_type = request.query_params.get('entry_type', None)
    search = request.query_params.get('search', None)
    invoice_status = request.query_params.get('invoice_status', None)
    
    # Base queryset for this customer
    entries = LedgerEntry.objects.filter(customer=customer).filter(
        Q(invoice__isnull=False) | Q(invoice__isnull=True, is_sent=True)
    ).select_related('customer', 'customer__customer_group', 'invoice', 'created_by')
    
    # Filter by invoice status if provided (e.g. only entries from invoices with status='credit')
    if invoice_status:
        if invoice_status == 'credit':
            entries = entries.filter(_credit_invoice_plus_manual_payment_filter())
        else:
            entries = entries.filter(invoice__status=invoice_status)
    
    # Filter by store if provided (through invoice relationship)
    if store_id:
        entries = entries.filter(
            Q(invoice__store_id=store_id) | Q(invoice__isnull=True)
        )
    if date_from or date_to:
        date_filter = Q()
        if date_from and date_to:
            date_filter = Q(created_at__isnull=True) | (Q(created_at__date__gte=date_from) & Q(created_at__date__lte=date_to))
        elif date_from:
            date_filter = Q(created_at__isnull=True) | Q(created_at__date__gte=date_from)
        elif date_to:
            date_filter = Q(created_at__isnull=True) | Q(created_at__date__lte=date_to)
        entries = entries.filter(date_filter)
    if entry_type:
        entries = entries.filter(entry_type=entry_type)
    if search:
        entries = entries.filter(
            Q(description__icontains=search)
            | Q(invoice__invoice_number__icontains=search)
            | Q(customer__name__icontains=search)
        )
    
    entries = entries.order_by('created_at')

    serializer = LedgerEntrySerializer(entries, many=True)
    entries_data = serializer.data

    # Calculate running balance
    running_balance = Decimal('0.00')
    for entry in entries_data:
        if entry['entry_type'] == 'credit':
            running_balance += Decimal(str(entry['amount']))
        else:
            running_balance -= Decimal(str(entry['amount']))
        entry['running_balance'] = str(running_balance)
    
    from backend.pos.models import Invoice, InvoiceItem
    pending_invoices = Invoice.objects.filter(
        customer=customer,
        invoice_type='pending',
    ).exclude(
        status='void'
    )
    if store_id:
        pending_invoices = pending_invoices.filter(store_id=store_id)
    if date_from:
        pending_invoices = pending_invoices.filter(created_at__date__gte=date_from)
    if date_to:
        pending_invoices = pending_invoices.filter(created_at__date__lte=date_to)
    pending_total = Decimal('0.00')
    for inv in pending_invoices:
        invoice_total = inv.total or Decimal('0.00')
        if invoice_total > 0:
            pending_total += invoice_total
            continue

        # Fallback when invoice total is missing/zero:
        # sum product purchase value = qty * COALESCE(barcode.purchase_item.unit_price, invoice_item.purchase_price, 0)
        item_total = InvoiceItem.objects.filter(invoice=inv).aggregate(
            total=Sum(
                Case(
                    When(
                        barcode__purchase_item__unit_price__isnull=False,
                        then=F('barcode__purchase_item__unit_price') * F('quantity'),
                    ),
                    When(
                        purchase_price__isnull=False,
                        then=F('purchase_price') * F('quantity'),
                    ),
                    default=Value(Decimal('0.00')),
                )
            )
        )['total'] or Decimal('0.00')
        pending_total += item_total

    return Response({
        'customer': {
            'id': customer.id,
            'name': customer.name,
            'phone': customer.phone,
        },
        'entries': entries_data,
        'final_balance': str(running_balance),
        'pending_invoice_total': str(pending_total),
    })


@api_view(['GET'])
@permission_classes([IsAuthenticated])
def ledger_customer_invoice_items_by_category(request, customer_id):
    """Get count of invoice items (products sold) by category for a ledger customer (Admin only).
    Query params: store (optional), categories (optional comma-separated category ids),
    date_from (optional YYYY-MM-DD), date_to (optional YYYY-MM-DD).
    When categories are provided, returns total_count and by_category for those categories only."""
    if not is_admin_user(request.user):
        return Response({'error': 'Only Admin users can access ledger'}, status=status.HTTP_403_FORBIDDEN)
    from backend.pos.models import InvoiceItem

    customer = get_object_or_404(Customer, pk=customer_id)
    store_id = request.query_params.get('store', None)
    categories_param = request.query_params.get('categories', None)
    date_from = request.query_params.get('date_from', None)
    date_to = request.query_params.get('date_to', None)
    category_ids = None
    if categories_param:
        try:
            category_ids = [int(x.strip()) for x in categories_param.split(',') if x.strip()]
        except ValueError:
            pass

    # Invoice items for this customer's invoices (exclude void)
    qs = InvoiceItem.objects.filter(
        invoice__customer=customer
    ).exclude(
        invoice__status='void'
    ).select_related('product', 'product__category')

    if store_id:
        qs = qs.filter(invoice__store_id=store_id)

    if date_from:
        qs = qs.filter(invoice__created_at__date__gte=date_from)
    if date_to:
        qs = qs.filter(invoice__created_at__date__lte=date_to)

    if category_ids is not None and len(category_ids) > 0:
        qs = qs.filter(product__category_id__in=category_ids)

    # Total count = sum of quantities
    total_result = qs.aggregate(total=Sum('quantity'))
    total_count = int(total_result['total'] or 0)

    # By category: group by category
    by_category_qs = qs.values('product__category_id', 'product__category__name').annotate(
        count=Sum('quantity')
    ).order_by('product__category__name')

    by_category = []
    for row in by_category_qs:
        cat_id = row['product__category_id']
        cat_name = row['product__category__name'] or 'Uncategorized'
        by_category.append({
            'id': cat_id,
            'name': cat_name,
            'count': int(row['count'] or 0),
        })

    return Response({
        'total_count': total_count,
        'by_category': by_category,
    })


# Personal Customer views
@api_view(['GET', 'POST'])
@permission_classes([IsAuthenticated])
def personal_customer_list_create(request):
    """List all personal customers or create a new personal customer"""
    if request.method == 'GET':
        queryset = PersonalCustomer.objects.all().order_by('name')
        search = request.query_params.get('search', None)
        if search:
            queryset = queryset.filter(Q(name__icontains=search) | Q(phone__icontains=search) | Q(email__icontains=search))
        serializer = PersonalCustomerSerializer(queryset, many=True)
        return Response(serializer.data)
    else:
        serializer = PersonalCustomerSerializer(data=request.data)
        if serializer.is_valid():
            serializer.save()
            return Response(serializer.data, status=status.HTTP_201_CREATED)
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)


@api_view(['GET', 'PUT', 'PATCH', 'DELETE'])
@permission_classes([IsAuthenticated])
def personal_customer_detail(request, pk):
    """Retrieve, update or delete a personal customer"""
    customer = get_object_or_404(PersonalCustomer, pk=pk)
    
    if request.method == 'GET':
        serializer = PersonalCustomerSerializer(customer)
        return Response(serializer.data)
    elif request.method == 'PUT':
        serializer = PersonalCustomerSerializer(customer, data=request.data)
        if serializer.is_valid():
            serializer.save()
            return Response(serializer.data)
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)
    elif request.method == 'PATCH':
        serializer = PersonalCustomerSerializer(customer, data=request.data, partial=True)
        if serializer.is_valid():
            serializer.save()
            return Response(serializer.data)
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)
    else:  # DELETE
        customer.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)


# Personal Ledger views (Admin only)
@api_view(['GET', 'POST'])
@permission_classes([IsAuthenticated])
def personal_ledger_entry_list_create(request):
    """List all personal ledger entries or create a new entry (Admin / Admin2)"""
    if not can_access_personal_ledger(request.user):
        return Response({'error': 'Only Admin users can access personal ledger'}, status=status.HTTP_403_FORBIDDEN)
    if request.method == 'GET':
        queryset = PersonalLedgerEntry.objects.select_related('customer', 'created_by').all()
        customer_id = request.query_params.get('customer', None)
        customer_group_id = request.query_params.get('customer_group', None)
        date_from = request.query_params.get('date_from', None)
        date_to = request.query_params.get('date_to', None)
        entry_type = request.query_params.get('entry_type', None)
        search = request.query_params.get('search', None)
        store_id = request.query_params.get('store', None)
        
        # Note: Personal ledger doesn't have invoice/store relationship, but we keep store param for consistency
        # Store filtering is not applicable for personal ledger
        # Personal customers don't have customer groups
        
        if customer_id:
            queryset = queryset.filter(customer_id=customer_id)
        # Skip customer_group_id filter as personal customers don't have groups
        if date_from or date_to:
            # Build date filter: include entries with None created_at OR entries within date range
            date_filter = Q()
            if date_from and date_to:
                # Both dates specified: include None OR entries within range
                date_filter = Q(created_at__isnull=True) | (Q(created_at__date__gte=date_from) & Q(created_at__date__lte=date_to))
            elif date_from:
                # Only from date: include None OR entries >= date_from
                date_filter = Q(created_at__isnull=True) | Q(created_at__date__gte=date_from)
            elif date_to:
                # Only to date: include None OR entries <= date_to
                date_filter = Q(created_at__isnull=True) | Q(created_at__date__lte=date_to)
            queryset = queryset.filter(date_filter)
        if entry_type:
            queryset = queryset.filter(entry_type=entry_type)
        if search:
            queryset = queryset.filter(
                Q(customer__name__icontains=search) |
                Q(customer__phone__icontains=search) |
                Q(description__icontains=search)
            )
        
        # Order by created_at (None values will be sorted last)
        queryset = queryset.order_by('-created_at', '-id')
        serializer = PersonalLedgerEntrySerializer(queryset, many=True)
        return Response(serializer.data)
    else:  # POST
        serializer = PersonalLedgerEntrySerializer(data=request.data)
        if serializer.is_valid():
            # Handle custom date if provided, otherwise use current time
            from django.utils import timezone
            entry = serializer.save(created_by=request.user)
            # Set created_at if not provided (defaults to now)
            if not entry.created_at:
                entry.created_at = timezone.now()
                entry.save(update_fields=['created_at'])
            
            # Update customer credit_balance based on entry type
            if entry.customer:
                if entry.entry_type == 'credit':
                    entry.customer.credit_balance += entry.amount
                elif entry.entry_type == 'debit':
                    entry.customer.credit_balance -= entry.amount
                entry.customer.save()
            
            return Response(PersonalLedgerEntrySerializer(entry).data, status=status.HTTP_201_CREATED)
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)


@api_view(['GET', 'PATCH', 'DELETE'])
@permission_classes([IsAuthenticated])
def personal_ledger_entry_retrieve_update_destroy(request, entry_id):
    """Retrieve, update or delete a personal ledger entry (Admin / Admin2)."""
    if not can_access_personal_ledger(request.user):
        return Response({'error': 'Only Admin users can edit/delete personal ledger entries'}, status=status.HTTP_403_FORBIDDEN)
    entry = get_object_or_404(PersonalLedgerEntry, pk=entry_id)
    if request.method == 'GET':
        serializer = PersonalLedgerEntrySerializer(entry)
        return Response(serializer.data)
    if request.method == 'PATCH':
        _reverse_ledger_entry_balance(entry)
        partial_data = request.data
        allowed = {'entry_type', 'amount', 'description', 'created_at'}
        update_data = {k: v for k, v in partial_data.items() if k in allowed}
        serializer = PersonalLedgerEntrySerializer(entry, data=update_data, partial=True)
        if serializer.is_valid():
            entry = serializer.save()
            _apply_ledger_entry_balance(entry)
            return Response(PersonalLedgerEntrySerializer(entry).data)
        _apply_ledger_entry_balance(entry)
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)
    if request.method == 'DELETE':
        _reverse_ledger_entry_balance(entry)
        entry.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)


@api_view(['GET'])
@permission_classes([IsAuthenticated])
def personal_ledger_summary(request):
    """Get personal ledger summary: Total Credit, Total Debit, Number of Accounts (Admin / Admin2)"""
    if not can_access_personal_ledger(request.user):
        return Response({'error': 'Only Admin users can access personal ledger'}, status=status.HTTP_403_FORBIDDEN)
    store_id = request.query_params.get('store', None)
    
    # Base queryset - Personal ledger doesn't have store relationship
    # Store param is kept for API consistency but not used
    base_queryset = PersonalLedgerEntry.objects.all()
    
    total_credit = base_queryset.filter(entry_type='credit').aggregate(
        total=Sum('amount')
    )['total'] or Decimal('0.00')
    
    total_debit = base_queryset.filter(entry_type='debit').aggregate(
        total=Sum('amount')
    )['total'] or Decimal('0.00')
    
    # Count unique personal customers with personal ledger entries
    num_accounts = PersonalCustomer.objects.filter(personal_ledger_entries__isnull=False).distinct().count()
    
    return Response({
        'total_credit': str(total_credit),
        'total_debit': str(total_debit),
        'num_accounts': num_accounts,
        'balance': str(total_credit - total_debit)
    })


@api_view(['GET'])
@permission_classes([IsAuthenticated])
def personal_ledger_customer_detail(request, customer_id):
    """Get personal ledger entries for a specific customer with running balance (Admin / Admin2).
    Query params: date_from, date_to, entry_type, search."""
    if not can_access_personal_ledger(request.user):
        return Response({'error': 'Only Admin users can access personal ledger'}, status=status.HTTP_403_FORBIDDEN)
    customer = get_object_or_404(PersonalCustomer, pk=customer_id)
    date_from = request.query_params.get('date_from', None)
    date_to = request.query_params.get('date_to', None)
    entry_type = request.query_params.get('entry_type', None)
    search = request.query_params.get('search', None)
    
    entries = PersonalLedgerEntry.objects.filter(customer=customer).select_related('customer', 'created_by')
    
    if date_from or date_to:
        date_filter = Q()
        if date_from and date_to:
            date_filter = Q(created_at__isnull=True) | (Q(created_at__date__gte=date_from) & Q(created_at__date__lte=date_to))
        elif date_from:
            date_filter = Q(created_at__isnull=True) | Q(created_at__date__gte=date_from)
        elif date_to:
            date_filter = Q(created_at__isnull=True) | Q(created_at__date__lte=date_to)
        entries = entries.filter(date_filter)
    if entry_type:
        entries = entries.filter(entry_type=entry_type)
    if search:
        entries = entries.filter(Q(description__icontains=search))
    
    entries = entries.order_by('created_at')
    
    serializer = PersonalLedgerEntrySerializer(entries, many=True)
    entries_data = serializer.data
    
    # Calculate running balance
    running_balance = Decimal('0.00')
    for entry in entries_data:
        if entry['entry_type'] == 'credit':
            running_balance += Decimal(str(entry['amount']))
        else:
            running_balance -= Decimal(str(entry['amount']))
        entry['running_balance'] = str(running_balance)
    
    return Response({
        'customer': {
            'id': customer.id,
            'name': customer.name,
            'phone': customer.phone,
        },
        'entries': entries_data,
        'final_balance': str(running_balance)
    })


# Internal Ledger views (Admin only) - show customers in MTSHOP group only


def _get_mtshop_group():
    """Return CustomerGroup with name MTSHOP, or None if it does not exist."""
    return CustomerGroup.objects.filter(name=INTERNAL_LEDGER_GROUP_NAME).first()


def _internal_ledger_customer_filter():
    """Q filter for customers included in internal ledger (MTSHOP group only)."""
    return Q(customer__customer_group__name__iexact=INTERNAL_LEDGER_GROUP_NAME)


def _serialize_internal_ledger_entries(entries):
    entries_list = list(entries)
    invoice_map = resolve_invoices_for_internal_entries(entries_list)
    serializer = InternalLedgerEntrySerializer(
        entries_list,
        many=True,
        context={'invoice_map': invoice_map},
    )
    return serializer.data


@api_view(['GET', 'POST'])
@permission_classes([IsAuthenticated])
def internal_customer_list_create(request):
    """List Customers in MTSHOP group or create one (Admin only). Uses Customer model only."""
    if not is_admin_user(request.user):
        return Response({'error': 'Only Admin users can access internal ledger'}, status=status.HTTP_403_FORBIDDEN)
    
    if request.method == 'GET':
        search = request.query_params.get('search', None)
        mtshop = _get_mtshop_group()
        if not mtshop:
            return Response([])
        queryset = Customer.objects.filter(customer_group=mtshop)
        if search:
            queryset = queryset.filter(
                Q(name__icontains=search) |
                Q(phone__icontains=search) |
                Q(email__icontains=search)
            )
        queryset = queryset.order_by('name')
        serializer = CustomerSerializer(queryset, many=True)
        return Response(serializer.data)
    else:  # POST
        mtshop = _get_mtshop_group()
        if not mtshop:
            return Response(
                {'error': f'Customer group "{INTERNAL_LEDGER_GROUP_NAME}" does not exist. Create it first.'},
                status=status.HTTP_400_BAD_REQUEST
            )
        data = dict(request.data)
        if not data.get('customer_group'):
            data['customer_group'] = mtshop.id
        serializer = CustomerSerializer(data=data)
        if serializer.is_valid():
            serializer.save()
            return Response(serializer.data, status=status.HTTP_201_CREATED)
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)


@api_view(['GET', 'PUT', 'PATCH', 'DELETE'])
@permission_classes([IsAuthenticated])
def internal_customer_detail(request, pk):
    """Retrieve, update or delete a Customer in MTSHOP group (Admin only). Uses Customer model only."""
    if not is_admin_user(request.user):
        return Response({'error': 'Only Admin users can access internal ledger'}, status=status.HTTP_403_FORBIDDEN)
    mtshop = _get_mtshop_group()
    if not mtshop:
        return Response({'error': 'MTSHOP group not found'}, status=status.HTTP_404_NOT_FOUND)
    customer = get_object_or_404(Customer, pk=pk, customer_group=mtshop)
    
    if request.method == 'GET':
        serializer = CustomerSerializer(customer)
        return Response(serializer.data)
    elif request.method == 'PUT':
        serializer = CustomerSerializer(customer, data=request.data)
        if serializer.is_valid():
            serializer.save()
            return Response(serializer.data)
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)
    elif request.method == 'PATCH':
        serializer = CustomerSerializer(customer, data=request.data, partial=True)
        if serializer.is_valid():
            serializer.save()
            return Response(serializer.data)
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)
    else:  # DELETE
        customer.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)


def _apply_internal_entry_payment_mode_and_notify(entry, request_data, user, *, is_update=False):
    """Tag [CASH]/[UPI]/[MIX] on description if payment_mode is given, sync salary advance, and notify salary WABA group."""
    raw_mode = (request_data.get('payment_mode') or '').strip().lower()
    cash_amt = request_data.get('cash_amount')
    upi_amt = request_data.get('upi_amount')

    if raw_mode in {'cash', 'upi', 'mix', 'mixed'}:
        if raw_mode in {'mix', 'mixed'}:
            parts = []
            if cash_amt not in (None, '', 0, '0'):
                parts.append(f'Cash ₹{cash_amt}')
            if upi_amt not in (None, '', 0, '0'):
                parts.append(f'UPI ₹{upi_amt}')
            tag = f"[MIX: {' + '.join(parts)}]" if parts else '[MIX]'
        else:
            tag = f'[{raw_mode.upper()}]'
        desc = (entry.description or '').strip()
        if tag.upper() not in desc.upper():
            entry.description = f'{desc} {tag}'.strip() if desc else tag
            entry.save(update_fields=['description'])

    from backend.parties.internal_ledger_utils import _sync_salary_advance
    _sync_salary_advance(entry, user)

    notify_mode = raw_mode
    if not notify_mode:
        upper_desc = (entry.description or '').upper()
        if '[UPI]' in upper_desc:
            notify_mode = 'upi'
        elif '[MIX' in upper_desc:
            notify_mode = 'mix'
        elif '[CASH]' in upper_desc:
            notify_mode = 'cash'

    if not notify_mode:
        notify_mode = 'ledger'

    if notify_mode in {'cash', 'upi', 'mix', 'mixed', 'ledger'} and entry.customer:
        try:
            from django.utils import timezone
            from backend.waba.services import notify_salary_group_payment

            key = f'ile:{entry.id}:edit:{int(timezone.now().timestamp())}' if is_update else f'ile:{entry.id}'
            notify_salary_group_payment(
                entry.customer,
                entry_type=entry.entry_type,
                amount=entry.amount,
                payment_mode=notify_mode,
                description=entry.description or '',
                cash_amount=cash_amt,
                upi_amount=upi_amt,
                source_key=key,
            )
        except Exception:
            pass


@api_view(['GET', 'POST'])
@permission_classes([IsAuthenticated])
def internal_ledger_entry_list_create(request):
    """List internal ledger entries for MTSHOP customers only, or create a new entry (Admin only)."""
    if not is_admin_user(request.user):
        return Response({'error': 'Only Admin users can access internal ledger'}, status=status.HTTP_403_FORBIDDEN)
    
    if request.method == 'GET':
        queryset = InternalLedgerEntry.objects.select_related('customer', 'created_by').filter(
            _internal_ledger_customer_filter()
        ).exclude(
            description__iregex=r'\((cash|upi|mix|mixed)\)'
        )
        customer_id = request.query_params.get('customer', None)
        date_from = request.query_params.get('date_from', None)
        date_to = request.query_params.get('date_to', None)
        entry_type = request.query_params.get('entry_type', None)
        search = request.query_params.get('search', None)
        
        if customer_id:
            queryset = queryset.filter(customer_id=customer_id)
        if date_from or date_to:
            date_filter = Q()
            if date_from and date_to:
                date_filter = Q(created_at__isnull=True) | (Q(created_at__date__gte=date_from) & Q(created_at__date__lte=date_to))
            elif date_from:
                date_filter = Q(created_at__isnull=True) | Q(created_at__date__gte=date_from)
            elif date_to:
                date_filter = Q(created_at__isnull=True) | Q(created_at__date__lte=date_to)
            queryset = queryset.filter(date_filter)
        if entry_type:
            queryset = queryset.filter(entry_type=entry_type)
        if search:
            queryset = queryset.filter(
                Q(customer__name__icontains=search) |
                Q(customer__phone__icontains=search) |
                Q(description__icontains=search)
            )
        
        queryset = queryset.order_by('-created_at', '-id')
        return Response(_serialize_internal_ledger_entries(queryset))
    else:  # POST
        serializer = InternalLedgerEntrySerializer(data=request.data)
        if serializer.is_valid():
            customer = serializer.validated_data.get('customer')
            if customer and ((customer.customer_group is None) or (customer.customer_group.name or '').upper() != INTERNAL_LEDGER_GROUP_NAME):
                return Response(
                    {'error': f'Customer must belong to "{INTERNAL_LEDGER_GROUP_NAME}" group for internal ledger.'},
                    status=status.HTTP_400_BAD_REQUEST
                )
            from django.utils import timezone
            entry = serializer.save(created_by=request.user)
            if not entry.created_at:
                entry.created_at = timezone.now()
                entry.save(update_fields=['created_at'])

            # Update customer credit_balance based on entry type
            if entry.customer:
                if entry.entry_type == 'credit':
                    entry.customer.credit_balance += entry.amount
                elif entry.entry_type == 'debit':
                    entry.customer.credit_balance -= entry.amount
                entry.customer.save()

            _apply_internal_entry_payment_mode_and_notify(entry, request.data, request.user, is_update=False)
            
            return Response(
                InternalLedgerEntrySerializer(
                    entry,
                    context={'invoice_map': resolve_invoices_for_internal_entries([entry])},
                ).data,
                status=status.HTTP_201_CREATED,
            )
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)


@api_view(['GET', 'PATCH', 'DELETE'])
@permission_classes([IsAuthenticated])
def internal_ledger_entry_retrieve_update_destroy(request, entry_id):
    """Retrieve, update or delete an internal ledger entry for MTSHOP customers only (Admin only)."""
    if not is_admin_user(request.user):
        return Response({'error': 'Only Admin users can edit/delete internal ledger entries'}, status=status.HTTP_403_FORBIDDEN)
    entry = get_object_or_404(InternalLedgerEntry, pk=entry_id)
    if entry.customer and ((entry.customer.customer_group is None) or (entry.customer.customer_group.name or '').upper() != INTERNAL_LEDGER_GROUP_NAME):
        return Response({'error': f'Entry not in internal ledger (customer group must be {INTERNAL_LEDGER_GROUP_NAME}).'}, status=status.HTTP_404_NOT_FOUND)
    if request.method == 'GET':
        invoice_map = resolve_invoices_for_internal_entries([entry])
        return Response(InternalLedgerEntrySerializer(entry, context={'invoice_map': invoice_map}).data)
    if request.method == 'PATCH':
        _reverse_ledger_entry_balance(entry)
        partial_data = request.data
        allowed = {'entry_type', 'amount', 'description', 'created_at'}
        update_data = {k: v for k, v in partial_data.items() if k in allowed}
        serializer = InternalLedgerEntrySerializer(entry, data=update_data, partial=True)
        if serializer.is_valid():
            entry = serializer.save()
            _apply_ledger_entry_balance(entry)
            # Propagate edit to linked Main LedgerEntry if present
            if entry.source_ledger_entry_id:
                try:
                    main_entry = LedgerEntry.objects.filter(pk=entry.source_ledger_entry_id).first()
                    if main_entry is not None:
                        old_main_affects = _entry_affects_customer_balance(main_entry)
                        if old_main_affects:
                            _reverse_ledger_entry_balance(main_entry)
                        main_entry.entry_type = entry.entry_type
                        main_entry.amount = entry.amount
                        if entry.description is not None:
                            main_entry.description = entry.description
                        main_entry.created_at = entry.created_at
                        main_entry.save(update_fields=['entry_type', 'amount', 'description', 'created_at'])
                        if _entry_affects_customer_balance(main_entry):
                            _apply_ledger_entry_balance(main_entry)
                        if main_entry.invoice_id is None and main_entry.entry_type == 'credit':
                            sync_main_ledger_payment(main_entry, request.user)
                except Exception:
                    pass
            _apply_internal_entry_payment_mode_and_notify(entry, partial_data, request.user, is_update=True)
            invoice_map = resolve_invoices_for_internal_entries([entry])
            return Response(InternalLedgerEntrySerializer(entry, context={'invoice_map': invoice_map}).data)
        _apply_ledger_entry_balance(entry)
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)
    if request.method == 'DELETE':
        entry_id = entry.id
        src_main_id = entry.source_ledger_entry_id
        _reverse_ledger_entry_balance(entry)
        entry.delete()
        if src_main_id:
            try:
                main_entry = LedgerEntry.objects.filter(pk=src_main_id).first()
                if main_entry is not None:
                    if main_entry.invoice_id is None and main_entry.entry_type == 'credit':
                        unsync_main_ledger_payment(main_entry)
                    if _entry_affects_customer_balance(main_entry):
                        _reverse_ledger_entry_balance(main_entry)
                    main_entry.delete()
            except Exception:
                pass
        try:
            from backend.salary_book.services.mtshop_advances import (
                void_advance_for_internal_entry,
            )
            void_advance_for_internal_entry(entry_id, updated_by=request.user)
        except Exception:
            pass
        return Response(status=status.HTTP_204_NO_CONTENT)


@api_view(['GET'])
@permission_classes([IsAuthenticated])
def internal_ledger_summary(request):
    """Get internal ledger summary for customers in MTSHOP group (Admin only).
    Optional query param entry_type=credit for credit-only totals."""
    if not is_admin_user(request.user):
        return Response({'error': 'Only Admin users can access internal ledger'}, status=status.HTTP_403_FORBIDDEN)
    base_queryset = InternalLedgerEntry.objects.filter(
        _internal_ledger_customer_filter()
    ).exclude(
        description__iregex=r'\((cash|upi|mix|mixed)\)'
    )
    entry_type_filter = request.query_params.get('entry_type', None)
    if entry_type_filter:
        base_queryset = base_queryset.filter(entry_type=entry_type_filter)
    total_credit = base_queryset.filter(entry_type='credit').aggregate(
        total=Sum('amount')
    )['total'] or Decimal('0.00')
    total_debit = base_queryset.filter(entry_type='debit').aggregate(
        total=Sum('amount')
    )['total'] or Decimal('0.00')
    num_accounts = Customer.objects.filter(
        customer_group__name__iexact=INTERNAL_LEDGER_GROUP_NAME,
        internal_ledger_entries__isnull=False
    ).distinct().count()
    if entry_type_filter == 'credit':
        num_accounts = base_queryset.filter(customer__isnull=False).values('customer').distinct().count()
    return Response({
        'total_credit': str(total_credit),
        'total_debit': str(total_debit),
        'num_accounts': num_accounts,
        'balance': str(total_credit - total_debit)
    })


@api_view(['GET'])
@permission_classes([IsAuthenticated])
def internal_ledger_customer_detail(request, customer_id):
    """Get internal ledger entries for a specific MTSHOP customer with running balance (Admin only).
    Query params: date_from, date_to, entry_type, search."""
    if not is_admin_user(request.user):
        return Response({'error': 'Only Admin users can access internal ledger'}, status=status.HTTP_403_FORBIDDEN)
    customer = get_object_or_404(Customer, pk=customer_id)
    if (customer.customer_group is None) or (customer.customer_group.name or '').upper() != INTERNAL_LEDGER_GROUP_NAME:
        return Response({'error': f'Customer must belong to {INTERNAL_LEDGER_GROUP_NAME} group for internal ledger.'}, status=status.HTTP_404_NOT_FOUND)
    date_from = request.query_params.get('date_from', None)
    date_to = request.query_params.get('date_to', None)
    entry_type = request.query_params.get('entry_type', None)
    search = request.query_params.get('search', None)
    
    entries = InternalLedgerEntry.objects.filter(customer=customer).exclude(
        description__iregex=r'\((cash|upi|mix|mixed)\)'
    ).select_related('customer', 'created_by')
    
    if date_from or date_to:
        date_filter = Q()
        if date_from and date_to:
            date_filter = Q(created_at__isnull=True) | (Q(created_at__date__gte=date_from) & Q(created_at__date__lte=date_to))
        elif date_from:
            date_filter = Q(created_at__isnull=True) | Q(created_at__date__gte=date_from)
        elif date_to:
            date_filter = Q(created_at__isnull=True) | Q(created_at__date__lte=date_to)
        entries = entries.filter(date_filter)
    if entry_type:
        entries = entries.filter(entry_type=entry_type)
    if search:
        entries = entries.filter(
            Q(description__icontains=search) | Q(customer__name__icontains=search) | Q(customer__phone__icontains=search)
        )
    
    entries = entries.order_by('created_at')
    
    entries_data = _serialize_internal_ledger_entries(entries)
    
    # Calculate running balance
    running_balance = Decimal('0.00')
    for entry in entries_data:
        if entry['entry_type'] == 'credit':
            running_balance += Decimal(str(entry['amount']))
        else:
            running_balance -= Decimal(str(entry['amount']))
        entry['running_balance'] = str(running_balance)
    
    return Response({
        'customer': {
            'id': customer.id,
            'name': customer.name,
            'phone': customer.phone,
        },
        'entries': entries_data,
        'final_balance': str(running_balance)
    })
