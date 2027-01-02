import calendar
import logging
from datetime import date, datetime, timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.db import transaction
from django.db.models import Count, Q, Sum
from django.http import FileResponse, Http404
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import status
from rest_framework.decorators import api_view, parser_classes, permission_classes
from rest_framework.exceptions import ValidationError
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework_simplejwt.exceptions import AuthenticationFailed, InvalidToken, TokenError

from backend.core.views import CustomTokenObtainPairSerializer
from backend.core.utils import parse_optional_limit
from backend.salary_book.authentication import (
    issue_salary_book_tokens,
    password_fingerprint,
)
from rest_framework_simplejwt.tokens import RefreshToken

User = get_user_model()
logger = logging.getLogger(__name__)

from .models import (
    Attendance,
    Employee,
    EmployeeAttendanceRule,
    LeaveRecord,
    SalaryAdvance,
    SalaryBookSettings,
    SalaryPayment,
    SalaryRecord,
    ShopHoliday,
)
from .permissions import IsSalaryBookUser, user_can_access_salary_book, user_is_salary_book_admin
from .serializers import (
    AttendanceSerializer,
    EmployeeAttendanceRuleSerializer,
    EmployeeSerializer,
    LeaveRecordSerializer,
    SalaryAdvanceSerializer,
    SalaryBookSettingsSerializer,
    SalaryPaymentSerializer,
    SalaryRecordSerializer,
)
from .services.attendance_gps import (
    validate_checkout_gps_and_photo,
    validate_create_gps_and_photo,
)
from .services.attendance_evaluator import (
    evaluate_check_in,
    evaluate_manual_attendance,
    refresh_worked_minutes,
)
from .services.image_utils import maybe_compress, validate_and_compress_image
from .services.salary_calculator import (
    apply_calculation_to_record,
    calculate_employee_month,
    cycle_day_for,
    cycle_end_marker,
    cycle_range,
    month_is_finalized,
    month_range,
    paid_cycle_range,
    period_containing,
    refresh_payment_status,
)
from .services.schedule_utils import combine_local, minutes_early_at, minutes_late_at


def _paginate(queryset, request, serializer_class):
    limit = parse_optional_limit(request.query_params)
    try:
        page = int(request.query_params.get('page', 1))
        page_size = limit if limit is not None else int(request.query_params.get('page_size', 25))
    except (TypeError, ValueError):
        page, page_size = 1, limit if limit is not None else 25
    page = max(page, 1)
    page_size = min(max(page_size, 1), 100)
    total = queryset.count()
    start = (page - 1) * page_size
    page_qs = queryset[start:start + page_size]
    return Response({
        'count': total,
        'page': page,
        'page_size': page_size,
        'results': serializer_class(page_qs, many=True, context={'request': request}).data,
    })


def _err(message, http_status=status.HTTP_400_BAD_REQUEST):
    return Response({'error': message}, status=http_status)


def _parse_date(value, field='date'):
    if not value:
        raise ValidationError({field: 'This field is required.'})
    if isinstance(value, date) and not isinstance(value, datetime):
        return value
    try:
        return date.fromisoformat(str(value)[:10])
    except ValueError:
        raise ValidationError({field: 'Enter a valid date (YYYY-MM-DD).'})


def _parse_attendance_datetime(value, att_date, field='check_in_time'):
    """Parse HH:MM / HH:MM:SS / ISO datetime into an aware datetime on att_date."""
    if value is None or value == '':
        return None
    if isinstance(value, datetime):
        dt = value
        if timezone.is_naive(dt):
            return timezone.make_aware(dt, timezone.get_current_timezone())
        return dt

    raw = str(value).strip()
    if 'T' in raw or (len(raw) > 10 and ' ' in raw):
        try:
            parsed = datetime.fromisoformat(raw.replace('Z', '+00:00'))
            if timezone.is_naive(parsed):
                parsed = timezone.make_aware(parsed, timezone.get_current_timezone())
            return parsed
        except ValueError:
            pass

    for fmt, size in (('%H:%M:%S', 8), ('%H:%M', 5)):
        try:
            clock = datetime.strptime(raw[:size], fmt).time()
            return combine_local(att_date, clock)
        except ValueError:
            continue

    raise ValidationError({field: 'Enter a valid time (HH:MM).'})


def _captured_at(data, key='location_captured_at'):
    raw = data.get(key)
    if not raw:
        return timezone.now()
    if isinstance(raw, datetime):
        return raw
    try:
        parsed = datetime.fromisoformat(str(raw).replace('Z', '+00:00'))
        if timezone.is_naive(parsed):
            parsed = timezone.make_aware(parsed, timezone.get_current_timezone())
        return parsed
    except ValueError:
        return timezone.now()


def _assert_month_open(employee, for_date):
    if month_is_finalized(employee, for_date):
        raise ValidationError(
            'This month is finalized. Reopen the salary record to make changes.'
        )


def _request_data(request):
    return request.data if hasattr(request, 'data') else {}


# ---------------------------------------------------------------------------
# Auth
# ---------------------------------------------------------------------------

@api_view(['POST'])
@permission_classes([AllowAny])
def salary_book_login(request):
    serializer = CustomTokenObtainPairSerializer(data=request.data)
    try:
        serializer.is_valid(raise_exception=True)
    except (AuthenticationFailed, InvalidToken, TokenError):
        return _err('Invalid user ID or password.', status.HTTP_401_UNAUTHORIZED)
    except ValidationError:
        return _err('Invalid user ID or password.', status.HTTP_401_UNAUTHORIZED)
    user = serializer.user
    if not user_can_access_salary_book(user):
        return _err('You do not have access to Salary Book.', status.HTTP_403_FORBIDDEN)
    return Response(issue_salary_book_tokens(user, getattr(serializer, 'membership', None)))


@api_view(['POST'])
@permission_classes([AllowAny])
def salary_book_refresh(request):
    raw = request.data.get('refresh')
    if not raw:
        return _err('Session expired. Please log in again.', status.HTTP_401_UNAUTHORIZED)
    try:
        token = RefreshToken(raw)
    except TokenError:
        return _err('Session expired. Please log in again.', status.HTTP_401_UNAUTHORIZED)
    user = User.objects.filter(pk=token.get('user_id'), is_active=True).first()
    if not user or not user_can_access_salary_book(user):
        return _err('Session expired. Please log in again.', status.HTTP_401_UNAUTHORIZED)
    if token.get('pwd') != password_fingerprint(user):
        return _err('Password changed. Please log in again.', status.HTTP_401_UNAUTHORIZED)
    memberships = list(user.tenant_memberships.select_related('tenant').filter(
        is_active=True,
        tenant__is_active=True,
    ))
    membership = None
    if token.get('tenant_id'):
        membership = next(
            (item for item in memberships if str(item.tenant_id) == str(token.get('tenant_id'))),
            None,
        )
        if membership is None:
            return _err('Session expired. Please log in again.', status.HTTP_401_UNAUTHORIZED)
        if (
            token.get('membership_version') != membership.token_version
            or token.get('tenant_version') != membership.tenant.config_version
        ):
            return _err('Session expired. Please log in again.', status.HTTP_401_UNAUTHORIZED)
    elif len(memberships) == 1 and memberships[0].tenant.slug == 'manish-traders':
        membership = memberships[0]
    elif memberships:
        return _err('Workspace selection is required.', status.HTTP_401_UNAUTHORIZED)
    return Response(issue_salary_book_tokens(user, membership))


def _user_profile(user):
    return {
        'id': user.id,
        'username': user.username,
        'email': user.email or '',
        'first_name': user.first_name or '',
        'last_name': user.last_name or '',
        'phone': getattr(user, 'phone', None) or '',
        'groups': list(user.groups.values_list('name', flat=True)),
        'is_superuser': user.is_superuser,
        'is_staff': user.is_staff,
        'date_joined': user.date_joined.isoformat() if user.date_joined else None,
    }


@api_view(['GET', 'PATCH'])
@permission_classes([IsAuthenticated, IsSalaryBookUser])
def salary_book_me(request):
    user = request.user
    if request.method == 'GET':
        return Response(_user_profile(user))

    first_name = request.data.get('first_name', user.first_name)
    last_name = request.data.get('last_name', user.last_name)
    email = request.data.get('email', user.email)
    phone = request.data.get('phone', getattr(user, 'phone', '') or '')
    if first_name is not None:
        user.first_name = str(first_name).strip()[:150]
    if last_name is not None:
        user.last_name = str(last_name).strip()[:150]
    if email is not None:
        user.email = str(email).strip()[:254]
    if phone is not None and hasattr(user, 'phone'):
        user.phone = str(phone).strip()[:20]
    user.save()
    return Response(_user_profile(user))


@api_view(['POST'])
@permission_classes([IsAuthenticated, IsSalaryBookUser])
def salary_book_change_password(request):
    user = request.user
    current = request.data.get('current_password') or ''
    new = request.data.get('new_password') or ''
    if not user.check_password(current):
        return _err('Current password is incorrect.')
    if len(str(new)) < 8:
        return _err('New password must be at least 8 characters.')
    if current == new:
        return _err('New password must be different from the current password.')
    user.set_password(new)
    user.save()
    return Response(issue_salary_book_tokens(user))


# ---------------------------------------------------------------------------
# Settings
# ---------------------------------------------------------------------------

@api_view(['GET', 'PATCH'])
@permission_classes([IsAuthenticated, IsSalaryBookUser])
@parser_classes([MultiPartParser, FormParser, JSONParser])
def settings_view(request):
    obj = SalaryBookSettings.get_solo()
    if request.method == 'GET':
        return Response(SalaryBookSettingsSerializer(obj).data)
    data = request.data.copy()
    if (
        ('require_gps' in data or 'attendance_capture_mode' in data)
        and not user_is_salary_book_admin(request.user)
    ):
        return _err('Only admins can change attendance capture mode.', status.HTTP_403_FORBIDDEN)
    serializer = SalaryBookSettingsSerializer(obj, data=data, partial=True)
    if serializer.is_valid():
        serializer.save()
        return Response(serializer.data)
    return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)


@api_view(['GET'])
@permission_classes([IsAuthenticated, IsSalaryBookUser])
def settings_logo(request):
    obj = SalaryBookSettings.get_solo()
    if not obj.shop_logo:
        raise Http404('No logo')
    try:
        handle = obj.shop_logo.open('rb')
    except FileNotFoundError:
        raise Http404('No logo')
    name = (obj.shop_logo.name or '').lower()
    if name.endswith('.png'):
        content_type = 'image/png'
    elif name.endswith('.webp'):
        content_type = 'image/webp'
    else:
        content_type = 'image/jpeg'
    return FileResponse(handle, content_type=content_type)


# ---------------------------------------------------------------------------
# Employees
# ---------------------------------------------------------------------------

@api_view(['GET', 'POST'])
@permission_classes([IsAuthenticated, IsSalaryBookUser])
@parser_classes([MultiPartParser, FormParser, JSONParser])
def employee_list_create(request):
    if request.method == 'GET':
        qs = Employee.objects.select_related('mtshop_customer').all()
        status_filter = request.query_params.get('status')
        if status_filter:
            qs = qs.filter(status=status_filter.upper())
        q = (request.query_params.get('q') or '').strip()
        if q:
            qs = qs.filter(
                Q(name__icontains=q) | Q(employee_id__icontains=q) | Q(mobile__icontains=q)
            )
        return _paginate(qs, request, EmployeeSerializer)

    data = request.data.copy()
    photo = maybe_compress(request.FILES, 'profile_photo')
    serializer = EmployeeSerializer(data=data, context={'request': request})
    if not serializer.is_valid():
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)
    employee = serializer.save()
    if photo:
        employee.profile_photo = photo
        employee.save(update_fields=['profile_photo'])
    return Response(
        EmployeeSerializer(employee, context={'request': request}).data,
        status=status.HTTP_201_CREATED,
    )


@api_view(['GET', 'PATCH', 'DELETE'])
@permission_classes([IsAuthenticated, IsSalaryBookUser])
@parser_classes([MultiPartParser, FormParser, JSONParser])
def employee_detail(request, pk):
    employee = get_object_or_404(Employee.objects.select_related('mtshop_customer'), pk=pk)
    if request.method == 'GET':
        return Response(EmployeeSerializer(employee, context={'request': request}).data)

    if request.method == 'DELETE':
        return _delete_salary_book_employee(employee)

    if 'monthly_salary' in request.data:
        try:
            new_salary = Decimal(str(request.data.get('monthly_salary')))
        except Exception:
            return _err('Invalid salary amount.')
        if new_salary != employee.monthly_salary:
            pass  # confirmation happens on the client; still apply
    serializer = EmployeeSerializer(
        employee, data=request.data, partial=True, context={'request': request}
    )
    if not serializer.is_valid():
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)
    old_name = employee.name
    old_join = employee.date_of_joining
    employee = serializer.save()
    photo = maybe_compress(request.FILES, 'profile_photo')
    if photo:
        employee.profile_photo = photo
        employee.save(update_fields=['profile_photo'])
    if employee.name != old_name:
        from backend.attendance.services.commands import sync_employee_name_to_devices

        sync_employee_name_to_devices(employee.employee_id, employee.name)
    if employee.date_of_joining != old_join:
        from backend.attendance.services.attendance import (
            resync_employee_after_joining_date_change,
        )

        try:
            resync_employee_after_joining_date_change(employee, previous_join=old_join)
        except Exception:
            logger.exception(
                'Failed to resync attendance after joining-date change employee=%s',
                employee.employee_id,
            )
    return Response(EmployeeSerializer(employee, context={'request': request}).data)


def _delete_salary_book_employee(employee: Employee):
    """Remove an employee and their salary-book history only (not main-app users)."""
    from backend.attendance.models import DeviceUserMapping
    from backend.attendance.services.commands import queue_delete_user

    employee_code = employee.employee_id
    with transaction.atomic():
        mappings = list(
            DeviceUserMapping.objects.select_related('device').filter(employee_id=employee_code)
        )
        for mapping in mappings:
            if mapping.device.is_accepted and mapping.is_active:
                queue_delete_user(
                    mapping.device,
                    mapping.device_user_id,
                    employee_id=mapping.employee_id,
                )
            mapping.delete()

        SalaryPayment.objects.filter(employee=employee).delete()
        SalaryRecord.objects.filter(employee=employee).delete()
        SalaryAdvance.objects.filter(employee=employee).delete()
        Attendance.objects.filter(employee=employee).delete()
        LeaveRecord.objects.filter(employee=employee).delete()
        employee.delete()

    return Response(status=status.HTTP_204_NO_CONTENT)


@api_view(['GET', 'POST'])
@permission_classes([IsAuthenticated, IsSalaryBookUser])
def employee_attendance_rule_list(request, pk):
    employee = get_object_or_404(Employee, pk=pk)
    if request.method == 'GET':
        qs = employee.attendance_rules.all()
        return Response(EmployeeAttendanceRuleSerializer(qs, many=True).data)

    serializer = EmployeeAttendanceRuleSerializer(data=request.data)
    if not serializer.is_valid():
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)
    rule = serializer.save(employee=employee)
    return Response(EmployeeAttendanceRuleSerializer(rule).data, status=status.HTTP_201_CREATED)


@api_view(['GET', 'PATCH', 'DELETE'])
@permission_classes([IsAuthenticated, IsSalaryBookUser])
def employee_attendance_rule_detail(request, pk, rule_id):
    employee = get_object_or_404(Employee, pk=pk)
    rule = get_object_or_404(EmployeeAttendanceRule, pk=rule_id, employee=employee)
    if request.method == 'GET':
        return Response(EmployeeAttendanceRuleSerializer(rule).data)
    if request.method == 'DELETE':
        rule.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)
    serializer = EmployeeAttendanceRuleSerializer(rule, data=request.data, partial=True)
    if not serializer.is_valid():
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)
    serializer.save()
    return Response(serializer.data)


@api_view(['GET'])
@permission_classes([IsAuthenticated, IsSalaryBookUser])
def employee_photo(request, pk):
    employee = get_object_or_404(Employee, pk=pk)
    if not employee.profile_photo:
        raise Http404('No photo')
    try:
        handle = employee.profile_photo.open('rb')
    except FileNotFoundError:
        raise Http404('No photo')
    return FileResponse(handle, content_type='image/jpeg')


def _employee_history_month_filter(qs, request, date_field, employee=None):
    month = request.query_params.get('month')
    year = request.query_params.get('year')
    if month and year:
        try:
            y, m = int(year), int(month)
            if employee is not None:
                start, end = paid_cycle_range(employee, y, m)
            else:
                start, end = month_range(y, m)
            qs = qs.filter(**{f'{date_field}__gte': start, f'{date_field}__lte': end})
        except (TypeError, ValueError, calendar.IllegalMonthError):
            pass
    return qs


def _filter_qs_by_employee_cycles(qs, year, month, date_field='date', employee_id=None):
    """Filter rows so each employee uses their own paid salary cycle for (year, month)."""
    if employee_id:
        employee = Employee.objects.filter(pk=employee_id).first()
        if not employee:
            return qs.none()
        start, end = paid_cycle_range(employee, year, month)
        return qs.filter(**{f'{date_field}__gte': start, f'{date_field}__lte': end})

    q = Q()
    has_any = False
    for emp in Employee.objects.only('id', 'salary_cycle_start_day'):
        start, end = paid_cycle_range(emp, year, month)
        q |= Q(**{'employee_id': emp.id, f'{date_field}__gte': start, f'{date_field}__lte': end})
        has_any = True
    if not has_any:
        start, end = month_range(year, month)
        return qs.filter(**{f'{date_field}__gte': start, f'{date_field}__lte': end})
    return qs.filter(q)


@api_view(['GET'])
@permission_classes([IsAuthenticated, IsSalaryBookUser])
def employee_attendance_history(request, pk):
    employee = get_object_or_404(Employee, pk=pk)
    qs = Attendance.objects.filter(employee=employee)
    qs = _employee_history_month_filter(qs, request, 'date', employee=employee)
    status_filter = request.query_params.get('status')
    if status_filter:
        qs = qs.filter(status=status_filter.upper())
    return _paginate(qs, request, AttendanceSerializer)


@api_view(['GET'])
@permission_classes([IsAuthenticated, IsSalaryBookUser])
def employee_leave_history(request, pk):
    employee = get_object_or_404(Employee, pk=pk)
    qs = LeaveRecord.objects.filter(employee=employee)
    qs = _employee_history_month_filter(qs, request, 'start_date', employee=employee)
    return _paginate(qs, request, LeaveRecordSerializer)


@api_view(['GET'])
@permission_classes([IsAuthenticated, IsSalaryBookUser])
def employee_advance_history(request, pk):
    """Ledger-style advance history for one employee (optional year/month filter)."""
    employee = get_object_or_404(Employee, pk=pk)
    qs = SalaryAdvance.objects.filter(employee=employee).select_related('employee')
    qs = _employee_history_month_filter(qs, request, 'date', employee=employee)
    # Ledger reads oldest-first by default; allow order=desc for newest-first views.
    order = (request.query_params.get('order') or '').strip().lower()
    qs = qs.order_by('-date', '-id') if order == 'desc' else qs.order_by('date', 'id')
    total_active = qs.filter(status=SalaryAdvance.STATUS_ACTIVE).aggregate(total=Sum('amount'))['total'] or 0
    total_paid = qs.filter(status=SalaryAdvance.STATUS_PAID).aggregate(total=Sum('amount'))['total'] or 0
    start = end = end_marker = None
    year = request.query_params.get('year')
    month = request.query_params.get('month')
    if year and month:
        try:
            start, end = cycle_range(employee, int(year), int(month))
            end_marker = cycle_end_marker(employee, int(year), int(month))
        except (TypeError, ValueError, calendar.IllegalMonthError):
            pass
    page = _paginate(qs, request, SalaryAdvanceSerializer)
    page.data['employee_id'] = employee.id
    page.data['employee_name'] = employee.name
    page.data['employee_code'] = employee.employee_id
    page.data['salary_cycle_start_day'] = cycle_day_for(employee)
    page.data['period_start'] = start.isoformat() if start else None
    page.data['period_end'] = end.isoformat() if end else None
    page.data['period_end_marker'] = end_marker.isoformat() if end_marker else None
    page.data['total_active'] = str(total_active)
    page.data['total_paid'] = str(total_paid)
    return page


@api_view(['POST'])
@permission_classes([IsAuthenticated, IsSalaryBookUser])
def employee_advance_reset_opening(request, pk):
    """
    Hard-delete all advances for an employee, then optionally create one ACTIVE
    opening-balance advance that salary still deducts.
    """
    employee = get_object_or_404(Employee, pk=pk)
    try:
        amount = Decimal(str(request.data.get('amount', '0')))
    except Exception:
        return _err('Enter a valid opening amount.')
    if amount < 0:
        return _err('Opening amount cannot be negative.')

    today = timezone.localdate()
    if amount > 0:
        try:
            _assert_month_open(employee, today)
        except ValidationError as exc:
            return _err(str(exc.detail if hasattr(exc, 'detail') else exc))

    remarks = (request.data.get('remarks') or '').strip()
    deleted = 0
    opening = None
    with transaction.atomic():
        deleted, _ = SalaryAdvance.objects.filter(employee=employee).delete()
        if amount > 0:
            opening = SalaryAdvance.objects.create(
                employee=employee,
                date=today,
                amount=amount,
                reason='Opening balance',
                remarks=remarks,
                status=SalaryAdvance.STATUS_ACTIVE,
                source=SalaryAdvance.SOURCE_MANUAL,
                created_by=request.user,
            )

        draft_months = list(
            SalaryRecord.objects.filter(
                employee=employee,
                status=SalaryRecord.STATUS_DRAFT,
            ).values_list('year', 'month')
        )
        current_period = period_containing(employee, today)
        if current_period not in draft_months:
            draft_months.append(current_period)
        refreshed = []
        for year, month in draft_months:
            record, _ = _upsert_draft(employee, year, month)
            refreshed.append({'year': year, 'month': month, 'id': record.id})

    payload = {
        'deleted': deleted,
        'opening': (
            SalaryAdvanceSerializer(opening, context={'request': request}).data
            if opening
            else None
        ),
        'refreshed_drafts': refreshed,
    }
    return Response(payload)


@api_view(['GET'])
@permission_classes([IsAuthenticated, IsSalaryBookUser])
def employee_salary_history(request, pk):
    employee = get_object_or_404(Employee, pk=pk)
    qs = SalaryRecord.objects.filter(employee=employee)
    return _paginate(qs, request, SalaryRecordSerializer)


@api_view(['POST'])
@permission_classes([IsAuthenticated, IsSalaryBookUser])
def employee_settle_month(request, pk):
    """
    Settle one salary cycle for an employee:
    - mark active advances in that cycle as paid (clears Taken)
    - recalculate salary
    - record payment for any remaining net
    - finalize the month as PAID
    """
    employee = get_object_or_404(Employee, pk=pk)
    data = request.data or {}
    try:
        year = int(data.get('year'))
        month = int(data.get('month'))
    except (TypeError, ValueError):
        return _err('year and month are required.')
    if month < 1 or month > 12:
        return _err('Month must be between 1 and 12.')

    mode = (data.get('payment_mode') or SalaryPayment.MODE_CASH).upper()
    if mode not in dict(SalaryPayment.MODE_CHOICES):
        return _err('Invalid payment mode.')

    paid_start, paid_end = paid_cycle_range(employee, year, month)

    with transaction.atomic():
        record, _ = _upsert_draft(employee, year, month)
        if record.status == SalaryRecord.STATUS_FINALIZED:
            # Allow re-settling unpaid finalized months by reopening first.
            if record.payment_status == SalaryRecord.PAY_PAID:
                return Response({
                    'already_settled': True,
                    'salary': SalaryRecordSerializer(record, context={'request': request}).data,
                    'advances_marked_paid': 0,
                    'payment': None,
                })
            record.status = SalaryRecord.STATUS_DRAFT
            record.finalized_by = None
            record.finalized_at = None
            record.save(update_fields=['status', 'finalized_by', 'finalized_at', 'updated_at'])

        advances = list(
            SalaryAdvance.objects.select_for_update().filter(
                employee=employee,
                status=SalaryAdvance.STATUS_ACTIVE,
                date__gte=paid_start,
                date__lte=paid_end,
            )
        )
        advances_marked = 0
        for advance in advances:
            advance.status = SalaryAdvance.STATUS_PAID
            advance.updated_by = request.user
            note = f'Settled with salary {month:02d}/{year}'
            advance.remarks = ((advance.remarks + '\n') if advance.remarks else '') + note
            advance.save(update_fields=['status', 'updated_by', 'remarks', 'updated_at'])
            advances_marked += 1

        # Recalculate after advances are cleared from the deduction pool.
        calc = calculate_employee_month(employee, year, month)
        apply_calculation_to_record(record, calc)
        record.save()
        paid_so_far = refresh_payment_status(record)
        record.refresh_from_db()

        remaining = Decimal(str(record.net_salary)) - Decimal(str(paid_so_far))
        payment = None
        if remaining > 0:
            payment = SalaryPayment.objects.create(
                employee=employee,
                salary_record=record,
                payment_date=timezone.localdate(),
                amount=remaining,
                payment_mode=mode,
                remarks=f'Settlement for {month:02d}/{year}',
                created_by=request.user,
            )
            refresh_payment_status(record)
            record.refresh_from_db()

        record.status = SalaryRecord.STATUS_FINALIZED
        record.finalized_by = request.user
        record.finalized_at = timezone.now()
        record.save(update_fields=['status', 'finalized_by', 'finalized_at', 'updated_at'])
        refresh_payment_status(record)
        record.refresh_from_db()

    return Response({
        'already_settled': False,
        'salary': SalaryRecordSerializer(record, context={'request': request}).data,
        'advances_marked_paid': advances_marked,
        'payment': (
            SalaryPaymentSerializer(payment, context={'request': request}).data
            if payment
            else None
        ),
        'period_start': paid_start.isoformat(),
        'period_end': paid_end.isoformat(),
    })


# ---------------------------------------------------------------------------
# Attendance
# ---------------------------------------------------------------------------

@api_view(['GET', 'POST'])
@permission_classes([IsAuthenticated, IsSalaryBookUser])
@parser_classes([MultiPartParser, FormParser, JSONParser])
def attendance_list_create(request):
    if request.method == 'GET':
        qs = Attendance.objects.select_related('employee').all()
        date_str = request.query_params.get('date')
        if date_str:
            qs = qs.filter(date=_parse_date(date_str))
        employee_id = request.query_params.get('employee')
        if employee_id:
            qs = qs.filter(employee_id=employee_id)
        status_filter = request.query_params.get('status')
        if status_filter:
            qs = qs.filter(status=status_filter.upper())
        return _paginate(qs, request, AttendanceSerializer)

    data = request.data
    try:
        employee = Employee.objects.get(pk=data.get('employee'))
    except (Employee.DoesNotExist, ValueError, TypeError):
        return _err('Select a valid employee.')

    att_date = _parse_date(data.get('date') or timezone.localdate().isoformat())
    att_status = (data.get('status') or Attendance.STATUS_PRESENT).upper()
    if employee.status != Employee.STATUS_ACTIVE:
        return _err('Inactive employees cannot be marked in daily attendance.')
    if employee.date_of_joining and att_date < employee.date_of_joining:
        return _err(
            f'Cannot mark attendance before date of joining '
            f'({employee.date_of_joining.isoformat()}).'
        )
    if att_status not in dict(Attendance.STATUS_CHOICES):
        return _err('Invalid attendance status.')

    manual_in_raw = data.get('check_in_time')
    manual_out_raw = data.get('check_out_time')
    timed_manual = bool(manual_in_raw or manual_out_raw)

    try:
        _assert_month_open(employee, att_date)
        if timed_manual:
            if not manual_in_raw or not manual_out_raw:
                return _err('Both check-in and check-out times are required.')
            check_in = _parse_attendance_datetime(
                manual_in_raw, att_date, 'check_in_time'
            )
            check_out = _parse_attendance_datetime(
                manual_out_raw, att_date, 'check_out_time'
            )
            if check_out <= check_in:
                return _err('Check-out must be after check-in.')
            gps = {
                'latitude': None,
                'longitude': None,
                'location_accuracy': None,
                'photo': None,
                'manual': True,
            }
        else:
            check_in = None
            check_out = None
            gps = validate_create_gps_and_photo(data, request.FILES, att_status)
    except ValidationError as exc:
        detail = exc.detail if hasattr(exc, 'detail') else str(exc)
        if isinstance(detail, dict):
            msg = next(iter(detail.values()))
            if isinstance(msg, list):
                msg = msg[0]
            return _err(str(msg))
        if isinstance(detail, list) and detail:
            return _err(str(detail[0]))
        return _err(str(detail))

    if Attendance.objects.filter(employee=employee, date=att_date).exists():
        return _err('Attendance for this employee on this date already exists.')

    photo = gps['photo']
    if photo:
        try:
            photo = validate_and_compress_image(photo, 'photo')
        except ValidationError as exc:
            detail = exc.detail
            msg = next(iter(detail.values())) if isinstance(detail, dict) else detail
            if isinstance(msg, list):
                msg = msg[0]
            return _err(str(msg))

    is_manual = bool(gps.get('manual'))
    method = Attendance.METHOD_MANUAL if is_manual else (
        Attendance.METHOD_CAMERA if photo else Attendance.METHOD_MANUAL
    )
    if timed_manual:
        if att_status not in Attendance.PHOTO_STATUSES:
            att_status = Attendance.STATUS_PRESENT
        evaluated = evaluate_manual_attendance(employee, att_date, att_status)
        late = minutes_late_at(check_in, employee, att_date)
        evaluated.minutes_late = late
        evaluated.is_late = late > 0
    elif not is_manual and att_status in Attendance.PHOTO_STATUSES:
        check_in = timezone.now()
        check_out = None
        evaluated = evaluate_check_in(employee, att_date, att_status, check_in)
    elif is_manual:
        check_in = None
        check_out = None
        evaluated = evaluate_manual_attendance(employee, att_date, att_status)
    else:
        check_out = None
        evaluated = evaluate_check_in(employee, att_date, att_status, check_in)
    remarks = data.get('remarks') or ''
    if evaluated.rule_penalty_applied:
        extra = evaluated.rule_remarks
        remarks = f'{remarks} {extra}'.strip() if remarks else extra

    captured_at = _captured_at(data) if gps.get('latitude') is not None else None

    attendance = Attendance.objects.create(
        employee=employee,
        date=att_date,
        status=evaluated.status,
        check_in_time=check_in,
        check_out_time=check_out,
        photo=photo,
        latitude=gps.get('latitude'),
        longitude=gps.get('longitude'),
        location_accuracy=gps.get('location_accuracy'),
        location_captured_at=captured_at,
        attendance_method=method,
        remarks=remarks,
        minutes_late=evaluated.minutes_late,
        is_late=evaluated.is_late,
        worked_minutes=evaluated.worked_minutes,
        payable_minutes=evaluated.payable_minutes,
        rule_penalty_applied=evaluated.rule_penalty_applied,
        rule_remarks=evaluated.rule_remarks,
        created_by=request.user,
    )
    if check_out is not None:
        refresh_worked_minutes(attendance)
        attendance.save(
            update_fields=['worked_minutes', 'payable_minutes']
        )
    return Response(
        AttendanceSerializer(attendance, context={'request': request}).data,
        status=status.HTTP_201_CREATED,
    )


@api_view(['GET', 'PATCH'])
@permission_classes([IsAuthenticated, IsSalaryBookUser])
@parser_classes([MultiPartParser, FormParser, JSONParser])
def attendance_detail(request, pk):
    attendance = get_object_or_404(Attendance.objects.select_related('employee'), pk=pk)
    if request.method == 'GET':
        return Response(AttendanceSerializer(attendance, context={'request': request}).data)

    try:
        _assert_month_open(attendance.employee, attendance.date)
    except ValidationError as exc:
        return _err(str(exc.detail if hasattr(exc, 'detail') else exc))

    data = request.data
    action = (data.get('action') or '').lower()

    if action == 'checkout' or data.get('check_out') in (True, 'true', '1', 1):
        if attendance.check_out_time:
            return _err('Check-out has already been recorded.')
        if attendance.status not in Attendance.PHOTO_STATUSES:
            return _err('Check-out is only for present or half-day attendance.')
        try:
            lat, lng, accuracy, photo = validate_checkout_gps_and_photo(data, request.FILES)
        except ValidationError as exc:
            detail = exc.detail if hasattr(exc, 'detail') else str(exc)
            if isinstance(detail, dict):
                msg = next(iter(detail.values()))
                if isinstance(msg, list):
                    msg = msg[0]
                return _err(str(msg))
            return _err(str(detail))
        if photo:
            photo = validate_and_compress_image(photo, 'check_out_photo')
        attendance.check_out_time = timezone.now()
        if lat is not None:
            attendance.check_out_latitude = lat
            attendance.check_out_longitude = lng
            attendance.check_out_accuracy = accuracy
            attendance.check_out_captured_at = _captured_at(data, 'check_out_captured_at')
        if photo:
            attendance.check_out_photo = photo
        refresh_worked_minutes(attendance)
        attendance.save()
        return Response(AttendanceSerializer(attendance, context={'request': request}).data)

    # Manual edit: status and/or in/out times (emergency early leave, corrections).
    new_status = data.get('status')
    if new_status is not None:
        new_status = str(new_status).upper()
        if new_status not in dict(Attendance.STATUS_CHOICES):
            return _err('Invalid attendance status.')
        attendance.status = new_status

    manual_in_raw = data.get('check_in_time')
    manual_out_raw = data.get('check_out_time')
    has_time_payload = 'check_in_time' in data or 'check_out_time' in data

    if has_time_payload:
        if attendance.status not in Attendance.PHOTO_STATUSES:
            # Non-present statuses should not keep punch times.
            attendance.check_in_time = None
            attendance.check_out_time = None
            attendance.minutes_late = 0
            attendance.is_late = False
        else:
            if not manual_in_raw or not manual_out_raw:
                return _err('Both check-in and check-out times are required.')
            try:
                check_in = _parse_attendance_datetime(
                    manual_in_raw, attendance.date, 'check_in_time'
                )
                check_out = _parse_attendance_datetime(
                    manual_out_raw, attendance.date, 'check_out_time'
                )
            except ValidationError as exc:
                detail = exc.detail if hasattr(exc, 'detail') else str(exc)
                if isinstance(detail, dict):
                    msg = next(iter(detail.values()))
                    if isinstance(msg, list):
                        msg = msg[0]
                    return _err(str(msg))
                return _err(str(detail))
            if check_out <= check_in:
                return _err('Check-out must be after check-in.')
            attendance.check_in_time = check_in
            attendance.check_out_time = check_out
            late = minutes_late_at(check_in, attendance.employee, attendance.date)
            attendance.minutes_late = late
            attendance.is_late = late > 0
            attendance.attendance_method = Attendance.METHOD_MANUAL
    elif new_status is not None:
        if attendance.status not in Attendance.PHOTO_STATUSES:
            attendance.check_in_time = None
            attendance.check_out_time = None
            attendance.minutes_late = 0
            attendance.is_late = False
        elif (
            attendance.status in Attendance.PHOTO_STATUSES
            and not attendance.check_in_time
            and attendance.attendance_method != Attendance.METHOD_MANUAL
        ):
            attendance.check_in_time = timezone.now()

    if 'remarks' in data:
        attendance.remarks = data.get('remarks') or ''
    refresh_worked_minutes(attendance)
    attendance.save()
    return Response(AttendanceSerializer(attendance, context={'request': request}).data)


@api_view(['GET'])
@permission_classes([IsAuthenticated, IsSalaryBookUser])
def attendance_photo(request, pk):
    attendance = get_object_or_404(Attendance, pk=pk)
    kind = request.query_params.get('kind', 'check_in')
    field = attendance.check_out_photo if kind == 'check_out' else attendance.photo
    if not field:
        raise Http404('No photo')
    try:
        handle = field.open('rb')
    except FileNotFoundError:
        raise Http404('No photo')
    return FileResponse(handle, content_type='image/jpeg')


# ---------------------------------------------------------------------------
# Leaves
# ---------------------------------------------------------------------------

def _daterange(start, end):
    cursor = start
    while cursor <= end:
        yield cursor
        cursor += timedelta(days=1)


@api_view(['GET', 'POST'])
@permission_classes([IsAuthenticated, IsSalaryBookUser])
def leave_list_create(request):
    if request.method == 'GET':
        qs = LeaveRecord.objects.select_related('employee').all()
        employee_id = request.query_params.get('employee')
        if employee_id:
            qs = qs.filter(employee_id=employee_id)
        status_filter = request.query_params.get('status')
        if status_filter:
            qs = qs.filter(status=status_filter.upper())
        leave_type = request.query_params.get('leave_type')
        if leave_type:
            qs = qs.filter(leave_type=leave_type.upper())
        month = request.query_params.get('month')
        year = request.query_params.get('year')
        if month and year:
            y, m = int(year), int(month)
            if employee_id:
                emp = Employee.objects.filter(pk=employee_id).first()
                if emp:
                    start, end = cycle_range(emp, y, m)
                    qs = qs.filter(start_date__lte=end, end_date__gte=start)
                else:
                    qs = qs.none()
            else:
                q = Q()
                for emp in Employee.objects.only('id', 'salary_cycle_start_day'):
                    start, end = cycle_range(emp, y, m)
                    q |= Q(employee_id=emp.id, start_date__lte=end, end_date__gte=start)
                qs = qs.filter(q) if q else qs.none()
        return _paginate(qs, request, LeaveRecordSerializer)

    data = request.data
    try:
        employee = Employee.objects.get(pk=data.get('employee'))
    except (Employee.DoesNotExist, ValueError, TypeError):
        return _err('Select a valid employee.')

    start = _parse_date(data.get('start_date') or data.get('date'), 'start_date')
    end = _parse_date(data.get('end_date') or start, 'end_date')
    if end < start:
        return _err('End date cannot be before start date.')
    leave_type = (data.get('leave_type') or '').upper()
    if leave_type not in dict(LeaveRecord.TYPE_CHOICES):
        return _err('Leave type must be Paid or Unpaid.')

    overlap = LeaveRecord.objects.filter(
        employee=employee,
        status=LeaveRecord.STATUS_ACTIVE,
        start_date__lte=end,
        end_date__gte=start,
    ).exists()
    if overlap:
        return _err('This employee already has leave overlapping these dates.')

    existing_att = Attendance.objects.filter(employee=employee, date__gte=start, date__lte=end)
    if existing_att.exists():
        return _err('Attendance already exists for one or more days in this range.')

    for day in _daterange(start, end):
        try:
            _assert_month_open(employee, day)
        except ValidationError as exc:
            return _err(str(exc.detail if hasattr(exc, 'detail') else exc))

    try:
        gps = validate_create_gps_and_photo(
            data,
            None,
            Attendance.STATUS_PAID_LEAVE,
        )
    except ValidationError as exc:
        detail = exc.detail if hasattr(exc, 'detail') else str(exc)
        if isinstance(detail, dict):
            msg = next(iter(detail.values()))
            if isinstance(msg, list):
                msg = msg[0]
            return _err(str(msg))
        return _err(str(detail))

    att_status = (
        Attendance.STATUS_PAID_LEAVE
        if leave_type == LeaveRecord.TYPE_PAID
        else Attendance.STATUS_UNPAID_LEAVE
    )
    captured = _captured_at(data)

    with transaction.atomic():
        leave = LeaveRecord(
            employee=employee,
            leave_type=leave_type,
            start_date=start,
            end_date=end,
            reason=data.get('reason') or '',
            remarks=data.get('remarks') or '',
            created_by=request.user,
        )
        leave.save()
        rows = [
            Attendance(
                employee=employee,
                date=day,
                status=att_status,
                latitude=gps.get('latitude'),
                longitude=gps.get('longitude'),
                location_accuracy=gps.get('location_accuracy'),
                location_captured_at=captured if gps.get('latitude') is not None else None,
                attendance_method=Attendance.METHOD_MANUAL,
                leave=leave,
                remarks=data.get('reason') or '',
                created_by=request.user,
            )
            for day in _daterange(start, end)
        ]
        Attendance.objects.bulk_create(rows)

    return Response(
        LeaveRecordSerializer(leave, context={'request': request}).data,
        status=status.HTTP_201_CREATED,
    )


@api_view(['POST'])
@permission_classes([IsAuthenticated, IsSalaryBookUser])
def leave_void(request, pk):
    leave = get_object_or_404(LeaveRecord, pk=pk)
    if leave.status == LeaveRecord.STATUS_VOID:
        return _err('This leave is already voided.')
    for day in _daterange(leave.start_date, leave.end_date):
        try:
            _assert_month_open(leave.employee, day)
        except ValidationError as exc:
            return _err(str(exc.detail if hasattr(exc, 'detail') else exc))
    with transaction.atomic():
        leave.attendance_rows.all().delete()
        leave.status = LeaveRecord.STATUS_VOID
        leave.save(update_fields=['status', 'updated_at'])
    return Response(LeaveRecordSerializer(leave, context={'request': request}).data)


# ---------------------------------------------------------------------------
# Advances
# ---------------------------------------------------------------------------

@api_view(['GET', 'POST'])
@permission_classes([IsAuthenticated, IsSalaryBookUser])
def advance_list_create(request):
    if request.method == 'GET':
        qs = SalaryAdvance.objects.select_related('employee').all()
        employee_id = request.query_params.get('employee')
        if employee_id:
            qs = qs.filter(employee_id=employee_id)
        status_filter = request.query_params.get('status')
        if status_filter:
            qs = qs.filter(status=status_filter.upper())
        month = request.query_params.get('month')
        year = request.query_params.get('year')
        if month and year:
            qs = _filter_qs_by_employee_cycles(
                qs, int(year), int(month), date_field='date', employee_id=employee_id
            )
        return _paginate(qs, request, SalaryAdvanceSerializer)

    data = request.data
    try:
        employee = Employee.objects.get(pk=data.get('employee'))
    except (Employee.DoesNotExist, ValueError, TypeError):
        return _err('Select a valid employee.')
    adv_date = _parse_date(data.get('date') or timezone.localdate().isoformat())
    try:
        _assert_month_open(employee, adv_date)
        amount = Decimal(str(data.get('amount')))
    except ValidationError as exc:
        return _err(str(exc.detail if hasattr(exc, 'detail') else exc))
    except Exception:
        return _err('Enter a valid amount.')
    if amount <= 0:
        return _err('Advance amount must be greater than zero.')

    payment_mode = (data.get('payment_mode') or '').upper().strip()
    if payment_mode and payment_mode not in {
        SalaryAdvance.MODE_CASH,
        SalaryAdvance.MODE_UPI,
    }:
        return _err('Payment mode must be Cash or UPI.')

    advance = SalaryAdvance.objects.create(
        employee=employee,
        date=adv_date,
        amount=amount,
        reason=data.get('reason') or '',
        remarks=data.get('remarks') or '',
        payment_mode=payment_mode,
        created_by=request.user,
    )
    return Response(
        SalaryAdvanceSerializer(advance, context={'request': request}).data,
        status=status.HTTP_201_CREATED,
    )


@api_view(['POST'])
@permission_classes([IsAuthenticated, IsSalaryBookUser])
def advance_void(request, pk):
    advance = get_object_or_404(SalaryAdvance, pk=pk)
    if advance.status == SalaryAdvance.STATUS_VOID:
        return _err('This advance is already voided.')
    if advance.status == SalaryAdvance.STATUS_PAID:
        return _err('This advance is already marked paid. Void is not needed.')
    try:
        _assert_month_open(advance.employee, advance.date)
    except ValidationError as exc:
        return _err(str(exc.detail if hasattr(exc, 'detail') else exc))
    advance.status = SalaryAdvance.STATUS_VOID
    advance.updated_by = request.user
    advance.save(update_fields=['status', 'updated_by', 'updated_at'])
    return Response(SalaryAdvanceSerializer(advance, context={'request': request}).data)


@api_view(['POST'])
@permission_classes([IsAuthenticated, IsSalaryBookUser])
def advance_unvoid(request, pk):
    """Restore a voided advance to ACTIVE so it deducts from salary again."""
    advance = get_object_or_404(SalaryAdvance, pk=pk)
    if advance.status != SalaryAdvance.STATUS_VOID:
        return _err('Only voided advances can be restored.')
    try:
        _assert_month_open(advance.employee, advance.date)
    except ValidationError as exc:
        return _err(str(exc.detail if hasattr(exc, 'detail') else exc))
    advance.status = SalaryAdvance.STATUS_ACTIVE
    advance.updated_by = request.user
    advance.save(update_fields=['status', 'updated_by', 'updated_at'])
    return Response(SalaryAdvanceSerializer(advance, context={'request': request}).data)


@api_view(['POST'])
@permission_classes([IsAuthenticated, IsSalaryBookUser])
def advance_mark_paid(request, pk):
    """
    Mark an advance as paid (full or partial).

    Optional body field `amount`:
    - omitted / equal to outstanding → mark whole advance PAID
    - less than outstanding → create a PAID slice and leave remaining ACTIVE
    """
    advance = get_object_or_404(SalaryAdvance, pk=pk)
    if advance.status == SalaryAdvance.STATUS_PAID:
        return _err('This advance is already marked paid.')
    if advance.status == SalaryAdvance.STATUS_VOID:
        return _err('Cannot mark a voided advance as paid.')
    try:
        _assert_month_open(advance.employee, advance.date)
    except ValidationError as exc:
        return _err(str(exc.detail if hasattr(exc, 'detail') else exc))

    raw_amount = request.data.get('amount', None)
    try:
        if raw_amount is None or raw_amount == '':
            pay_amount = advance.amount
        else:
            pay_amount = Decimal(str(raw_amount))
    except Exception:
        return _err('Enter a valid paid amount.')
    if pay_amount <= 0:
        return _err('Paid amount must be greater than zero.')
    if pay_amount > advance.amount:
        return _err('Paid amount cannot exceed the outstanding advance.')

    note = (request.data.get('remarks') or '').strip()
    ctx = {'request': request}

    if pay_amount == advance.amount:
        advance.status = SalaryAdvance.STATUS_PAID
        advance.updated_by = request.user
        if note:
            advance.remarks = ((advance.remarks + '\n') if advance.remarks else '') + note
        elif not advance.remarks:
            advance.remarks = 'Marked paid in Salary Book'
        advance.save(update_fields=['status', 'updated_by', 'remarks', 'updated_at'])
        return Response({
            'advance': SalaryAdvanceSerializer(advance, context=ctx).data,
            'paid_entry': SalaryAdvanceSerializer(advance, context=ctx).data,
            'partial': False,
        })

    # Partial: record a PAID slice; shrink the ACTIVE outstanding.
    paid_entry = SalaryAdvance.objects.create(
        employee=advance.employee,
        date=advance.date,
        amount=pay_amount,
        reason=advance.reason or 'Partial advance payment',
        remarks=(
            note
            or f'Partial payment of ₹{pay_amount} against advance #{advance.id}'
        ),
        status=SalaryAdvance.STATUS_PAID,
        source=advance.source,
        source_invoice_number=advance.source_invoice_number,
        created_by=request.user,
        updated_by=request.user,
    )
    advance.amount = advance.amount - pay_amount
    advance.updated_by = request.user
    partial_note = f'Partial paid ₹{pay_amount} (entry #{paid_entry.id})'
    advance.remarks = ((advance.remarks + '\n') if advance.remarks else '') + partial_note
    advance.save(update_fields=['amount', 'updated_by', 'remarks', 'updated_at'])
    return Response({
        'advance': SalaryAdvanceSerializer(advance, context=ctx).data,
        'paid_entry': SalaryAdvanceSerializer(paid_entry, context=ctx).data,
        'partial': True,
    })


@api_view(['POST'])
@permission_classes([IsAuthenticated, IsSalaryBookUser])
def advance_mark_unpaid(request, pk):
    """Restore a paid advance to ACTIVE so it deducts from salary again."""
    advance = get_object_or_404(SalaryAdvance, pk=pk)
    if advance.status != SalaryAdvance.STATUS_PAID:
        return _err('Only paid advances can be marked unpaid.')
    try:
        _assert_month_open(advance.employee, advance.date)
    except ValidationError as exc:
        return _err(str(exc.detail if hasattr(exc, 'detail') else exc))
    advance.status = SalaryAdvance.STATUS_ACTIVE
    advance.updated_by = request.user
    note = (request.data.get('remarks') or '').strip() or 'Marked unpaid in Salary Book'
    advance.remarks = ((advance.remarks + '\n') if advance.remarks else '') + note
    advance.save(update_fields=['status', 'updated_by', 'remarks', 'updated_at'])
    return Response(SalaryAdvanceSerializer(advance, context={'request': request}).data)


@api_view(['GET'])
@permission_classes([IsAuthenticated, IsSalaryBookUser])
def mtshop_customers(request):
    """List MTSHOP / Shop Boys customers for linking to Salary Book employees."""
    from backend.parties.models import Customer

    qs = Customer.objects.filter(
        Q(customer_group__name__iexact='MTSHOP')
        | Q(name__icontains='MT SHOP')
        | Q(name__icontains='SHOP BOY')
    ).filter(is_active=True).order_by('name')
    search = (request.query_params.get('search') or '').strip()
    if search:
        qs = qs.filter(Q(name__icontains=search) | Q(phone__icontains=search))
    customers = list(qs[:200])
    linked_map = {
        emp.mtshop_customer_id: emp.id
        for emp in Employee.objects.filter(
            mtshop_customer_id__in=[c.id for c in customers]
        ).only('id', 'mtshop_customer_id')
    }
    results = [
        {
            'id': c.id,
            'name': c.name,
            'phone': c.phone or '',
            'linked_employee_id': linked_map.get(c.id),
        }
        for c in customers
    ]
    return Response({'results': results, 'count': len(results)})


# ---------------------------------------------------------------------------
# Salaries
# ---------------------------------------------------------------------------

def _upsert_draft(employee, year, month):
    existing = SalaryRecord.objects.filter(employee=employee, year=year, month=month).first()
    if existing and existing.status == SalaryRecord.STATUS_FINALIZED:
        return existing, False
    calc = calculate_employee_month(employee, year, month)
    if existing:
        apply_calculation_to_record(existing, calc)
        existing.save()
        refresh_payment_status(existing)
        return existing, False
    record = SalaryRecord(employee=employee, year=year, month=month, status=SalaryRecord.STATUS_DRAFT)
    apply_calculation_to_record(record, calc)
    record.save()
    refresh_payment_status(record)
    return record, True


@api_view(['GET'])
@permission_classes([IsAuthenticated, IsSalaryBookUser])
def salary_list(request):
    today = timezone.localdate()
    try:
        year = int(request.query_params.get('year', today.year))
        month = int(request.query_params.get('month', today.month))
    except (TypeError, ValueError):
        return _err('Invalid month or year.')
    if month < 1 or month > 12:
        return _err('Month must be between 1 and 12.')

    employees = Employee.objects.filter(status=Employee.STATUS_ACTIVE).order_by('name')
    records = []
    for emp in employees:
        record, _ = _upsert_draft(emp, year, month)
        records.append(record)

    serializer = SalaryRecordSerializer(records, many=True, context={'request': request})
    totals = {
        'total_employees': len(records),
        'total_gross_salary': str(sum((r.gross_salary for r in records), Decimal('0'))),
        'total_leave_deduction': str(sum((r.leave_deduction for r in records), Decimal('0'))),
        'total_advances': str(sum((r.total_advances for r in records), Decimal('0'))),
        'total_net_payable': str(sum((r.net_salary for r in records), Decimal('0'))),
        'year': year,
        'month': month,
    }
    return Response({'totals': totals, 'results': serializer.data})


@api_view(['POST'])
@permission_classes([IsAuthenticated, IsSalaryBookUser])
def salary_generate(request):
    today = timezone.localdate()
    try:
        year = int(request.data.get('year', today.year))
        month = int(request.data.get('month', today.month))
    except (TypeError, ValueError):
        return _err('Invalid month or year.')
    created = updated = skipped = 0
    for emp in Employee.objects.filter(status=Employee.STATUS_ACTIVE):
        existing = SalaryRecord.objects.filter(employee=emp, year=year, month=month).first()
        if existing and existing.status == SalaryRecord.STATUS_FINALIZED:
            skipped += 1
            continue
        _, was_created = _upsert_draft(emp, year, month)
        if was_created:
            created += 1
        else:
            updated += 1
    return Response({'created': created, 'updated': updated, 'skipped_finalized': skipped, 'year': year, 'month': month})


@api_view(['GET'])
@permission_classes([IsAuthenticated, IsSalaryBookUser])
def salary_detail(request, pk):
    record = get_object_or_404(SalaryRecord.objects.select_related('employee'), pk=pk)
    if record.status != SalaryRecord.STATUS_FINALIZED:
        calc = calculate_employee_month(record.employee, record.year, record.month)
        apply_calculation_to_record(record, calc)
        record.save()
        refresh_payment_status(record)
        record.refresh_from_db()
    payments = SalaryPayment.objects.filter(salary_record=record)
    data = SalaryRecordSerializer(record, context={'request': request}).data
    data['payments'] = SalaryPaymentSerializer(payments, many=True).data
    return Response(data)


@api_view(['POST'])
@permission_classes([IsAuthenticated, IsSalaryBookUser])
def salary_finalize(request, pk):
    record = get_object_or_404(SalaryRecord, pk=pk)
    if record.status == SalaryRecord.STATUS_FINALIZED:
        return _err('This salary is already finalized.')
    calc = calculate_employee_month(record.employee, record.year, record.month)
    apply_calculation_to_record(record, calc)
    record.status = SalaryRecord.STATUS_FINALIZED
    record.finalized_by = request.user
    record.finalized_at = timezone.now()
    record.save()
    refresh_payment_status(record)
    return Response(SalaryRecordSerializer(record, context={'request': request}).data)


@api_view(['POST'])
@permission_classes([IsAuthenticated, IsSalaryBookUser])
def salary_reopen(request, pk):
    record = get_object_or_404(SalaryRecord, pk=pk)
    if record.status != SalaryRecord.STATUS_FINALIZED:
        return _err('Only finalized salaries can be reopened.')
    record.status = SalaryRecord.STATUS_DRAFT
    record.finalized_by = None
    record.finalized_at = None
    record.save(update_fields=['status', 'finalized_by', 'finalized_at', 'updated_at'])
    calc = calculate_employee_month(record.employee, record.year, record.month)
    apply_calculation_to_record(record, calc)
    record.save()
    refresh_payment_status(record)
    return Response(SalaryRecordSerializer(record, context={'request': request}).data)


# ---------------------------------------------------------------------------
# Payments
# ---------------------------------------------------------------------------

@api_view(['GET', 'POST'])
@permission_classes([IsAuthenticated, IsSalaryBookUser])
def payment_list_create(request):
    if request.method == 'GET':
        qs = SalaryPayment.objects.select_related('employee', 'salary_record').all()
        record_id = request.query_params.get('salary_record')
        if record_id:
            qs = qs.filter(salary_record_id=record_id)
        employee_id = request.query_params.get('employee')
        if employee_id:
            qs = qs.filter(employee_id=employee_id)
        return _paginate(qs, request, SalaryPaymentSerializer)

    data = request.data
    record = get_object_or_404(SalaryRecord, pk=data.get('salary_record'))
    try:
        amount = Decimal(str(data.get('amount')))
    except Exception:
        return _err('Enter a valid amount.')
    if amount <= 0:
        return _err('Payment amount must be greater than zero.')
    pay_date = _parse_date(data.get('payment_date') or timezone.localdate().isoformat(), 'payment_date')
    mode = (data.get('payment_mode') or SalaryPayment.MODE_CASH).upper()
    if mode not in dict(SalaryPayment.MODE_CHOICES):
        return _err('Invalid payment mode.')

    payment = SalaryPayment.objects.create(
        employee=record.employee,
        salary_record=record,
        payment_date=pay_date,
        amount=amount,
        payment_mode=mode,
        reference_number=data.get('reference_number') or '',
        remarks=data.get('remarks') or '',
        created_by=request.user,
    )
    refresh_payment_status(record)
    return Response(
        SalaryPaymentSerializer(payment, context={'request': request}).data,
        status=status.HTTP_201_CREATED,
    )


@api_view(['POST'])
@permission_classes([IsAuthenticated, IsSalaryBookUser])
def payment_void(request, pk):
    payment = get_object_or_404(SalaryPayment, pk=pk)
    if payment.status == SalaryPayment.STATUS_VOID:
        return _err('This payment is already voided.')
    payment.status = SalaryPayment.STATUS_VOID
    payment.updated_by = request.user
    payment.save(update_fields=['status', 'updated_by', 'updated_at'])
    refresh_payment_status(payment.salary_record)
    return Response(SalaryPaymentSerializer(payment, context={'request': request}).data)


# ---------------------------------------------------------------------------
# Attendance calendar
# ---------------------------------------------------------------------------

def _status_counts():
    counts = {key: 0 for key, _ in Attendance.STATUS_CHOICES}
    counts['unmarked'] = 0
    return counts


def _dt_iso(value):
    if value is None:
        return None
    if hasattr(value, 'isoformat'):
        return value.isoformat()
    return str(value)


def _calendar_day_cell(marked, emp, settings_obj):
    early = minutes_early_at(
        marked['check_out_time'],
        emp,
        marked['date'],
        settings_obj,
    )
    return {
        'id': marked['id'],
        'status': marked['status'],
        'check_in_time': _dt_iso(marked['check_in_time']),
        'check_out_time': _dt_iso(marked['check_out_time']),
        'minutes_late': marked['minutes_late'],
        'is_late': marked['is_late'],
        'minutes_early': early,
        'is_early': early > 0,
        'rule_penalty_applied': marked['rule_penalty_applied'],
    }


@api_view(['GET'])
@permission_classes([IsAuthenticated, IsSalaryBookUser])
def attendance_calendar(request):
    today = timezone.localdate()
    employee_id = request.query_params.get('employee')
    year_param = request.query_params.get('year')
    month_param = request.query_params.get('month')

    # Single-employee view with no month selected → open salary period containing today
    # so a new cycle starts with cleared Taken / Salary Generated.
    if employee_id and (year_param is None or month_param is None):
        emp_for_default = Employee.objects.filter(pk=employee_id).first()
        if emp_for_default:
            year, month = period_containing(emp_for_default, today)
        else:
            year, month = today.year, today.month
    else:
        try:
            year = int(year_param if year_param is not None else today.year)
            month = int(month_param if month_param is not None else today.month)
        except (TypeError, ValueError):
            year, month = today.year, today.month

    try:
        calendar_start, calendar_end = month_range(year, month)
    except (calendar.IllegalMonthError, ValueError):
        return _err('Invalid month.')

    days_in_month = calendar.monthrange(year, month)[1]
    if employee_id:
        employees = list(Employee.objects.filter(pk=employee_id))
        if not employees:
            return _err('Employee not found.', status.HTTP_404_NOT_FOUND)
        view = 'employee'
        # Single-employee view follows their salary cycle (e.g. 14 Oct → 13 Nov).
        period_start, period_end = cycle_range(employees[0], year, month)
        period_end_marker = cycle_end_marker(employees[0], year, month)
        # Calendar UI shows the full paid window through payday.
        range_start, range_end = period_start, period_end_marker
    else:
        employees = list(Employee.objects.filter(status=Employee.STATUS_ACTIVE).order_by('name'))
        view = 'admin'
        period_start, period_end = calendar_start, calendar_end
        period_end_marker = calendar_end
        range_start, range_end = calendar_start, calendar_end
        # Current calendar month → each person's *open* cycle (rolls the day
        # after payday). Other year/month → payday-keyed strip for history.
        use_open_cycle = (year, month) == (today.year, today.month)
        for emp in employees:
            py, pm = period_containing(emp, today) if use_open_cycle else (year, month)
            s, _ = cycle_range(emp, py, pm)
            em = cycle_end_marker(emp, py, pm)
            if s < range_start:
                range_start = s
            if em > range_end:
                range_end = em

    settings_obj = SalaryBookSettings.get_solo()
    shop_holidays = dict(
        ShopHoliday.objects.filter(
            date__gte=range_start,
            date__lte=range_end,
        ).values_list('date', 'name')
    )
    rows = Attendance.objects.filter(
        employee_id__in=[emp.id for emp in employees],
        date__gte=range_start,
        date__lte=range_end,
    ).values(
        'id',
        'employee_id',
        'date',
        'status',
        'check_in_time',
        'check_out_time',
        'minutes_late',
        'is_late',
        'rule_penalty_applied',
    )

    by_emp_date = {}
    for row in rows:
        by_emp_date.setdefault(row['employee_id'], {})[row['date']] = row

    team = _status_counts()
    payload = []
    for emp in employees:
        counts = _status_counts()
        days = {}
        if view == 'admin':
            use_open_cycle = (year, month) == (today.year, today.month)
            period_year, period_month = (
                period_containing(emp, today) if use_open_cycle else (year, month)
            )
            emp_start, emp_end = cycle_range(emp, period_year, period_month)
            paid_start, paid_end = paid_cycle_range(emp, period_year, period_month)
            emp_end_marker = cycle_end_marker(emp, period_year, period_month)
        else:
            period_year, period_month = year, month
            emp_start, emp_end = period_start, period_end
            paid_start, paid_end = paid_cycle_range(emp, year, month)
            emp_end_marker = cycle_end_marker(emp, year, month)

        # Calendar-month day map (employee month grid / legacy).
        for day in range(1, days_in_month + 1):
            cell_date = date(year, month, day)
            in_cycle = paid_start <= cell_date <= paid_end
            if emp.date_of_joining and cell_date < emp.date_of_joining:
                days[str(day)] = {'status': 'BEFORE_JOINING', 'in_cycle': in_cycle}
                continue
            marked = by_emp_date.get(emp.id, {}).get(cell_date)
            if cell_date in shop_holidays and (not marked or marked['status'] in (Attendance.STATUS_ABSENT, Attendance.STATUS_UNPAID_LEAVE)):
                days[str(day)] = {
                    'status': Attendance.STATUS_HOLIDAY,
                    'holiday_name': shop_holidays[cell_date] or 'Shop Holiday',
                    'is_shop_holiday': True,
                    'in_cycle': in_cycle,
                }
                continue
            if cell_date > today:
                days[str(day)] = {'status': None, 'in_cycle': in_cycle}
                continue
            if marked:
                cell = _calendar_day_cell(marked, emp, settings_obj)
                cell['in_cycle'] = in_cycle
                days[str(day)] = cell
            else:
                days[str(day)] = {'status': None, 'in_cycle': in_cycle}

        # Full UI cycle strip + present/absent counts for that strip.
        cycle_days = {}
        cursor = emp_start
        while cursor <= emp_end_marker:
            iso = cursor.isoformat()
            in_salary_window = paid_start <= cursor <= paid_end
            if emp.date_of_joining and cursor < emp.date_of_joining:
                cycle_days[iso] = {
                    'status': 'BEFORE_JOINING',
                    'in_cycle': in_salary_window,
                    'is_cycle_end_marker': cursor == emp_end_marker,
                }
            elif cursor in shop_holidays and (
                not by_emp_date.get(emp.id, {}).get(cursor)
                or by_emp_date[emp.id][cursor]['status'] in (Attendance.STATUS_ABSENT, Attendance.STATUS_UNPAID_LEAVE)
            ):
                cycle_days[iso] = {
                    'status': Attendance.STATUS_HOLIDAY,
                    'holiday_name': shop_holidays[cursor] or 'Shop Holiday',
                    'is_shop_holiday': True,
                    'in_cycle': in_salary_window,
                    'is_cycle_end_marker': cursor == emp_end_marker,
                }
                if (in_salary_window or view == 'admin') and cursor <= today:
                    counts[Attendance.STATUS_HOLIDAY] += 1
                    team[Attendance.STATUS_HOLIDAY] += 1
            elif cursor > today:
                cycle_days[iso] = {
                    'status': None,
                    'in_cycle': in_salary_window,
                    'is_cycle_end_marker': cursor == emp_end_marker,
                }
            else:
                marked = by_emp_date.get(emp.id, {}).get(cursor)
                if marked:
                    cell = _calendar_day_cell(marked, emp, settings_obj)
                    cell['in_cycle'] = in_salary_window
                    cell['is_cycle_end_marker'] = cursor == emp_end_marker
                    cycle_days[iso] = cell
                    if in_salary_window or view == 'admin':
                        counts[marked['status']] += 1
                        team[marked['status']] += 1
                else:
                    cycle_days[iso] = {
                        'status': None,
                        'in_cycle': in_salary_window,
                        'is_cycle_end_marker': cursor == emp_end_marker,
                    }
                    if in_salary_window or view == 'admin':
                        counts['unmarked'] += 1
                        team['unmarked'] += 1
            cursor = cursor + timedelta(days=1)

        record, _ = _upsert_draft(emp, period_year, period_month)
        breakdown = record.breakdown if isinstance(record.breakdown, dict) else {}
        slip = breakdown.get('salary_slip') if isinstance(breakdown.get('salary_slip'), dict) else {}
        if not slip:
            # Finalized months keep their saved pay figures, but the slip is still shown live.
            live = calculate_employee_month(emp, period_year, period_month)
            live_breakdown = live.get('breakdown') if isinstance(live.get('breakdown'), dict) else {}
            slip = live_breakdown.get('salary_slip') if isinstance(live_breakdown.get('salary_slip'), dict) else {}
        if slip:
            salary_generated = slip.get('salary_generated') or '0.00'
            taken_amount = slip.get('taken_less') or '0.00'
        else:
            salary_generated = breakdown.get('earned_salary') or str(record.gross_salary)
            taken_amount = str(record.total_advances)
        payload.append({
            'id': emp.id,
            'name': emp.name,
            'employee_id': emp.employee_id,
            'date_of_joining': emp.date_of_joining.isoformat() if emp.date_of_joining else None,
            'salary_cycle_start_day': cycle_day_for(emp),
            'period_start': emp_start.isoformat(),
            'period_end': emp_end.isoformat(),
            'period_end_marker': emp_end_marker.isoformat(),
            'period_year': period_year,
            'period_month': period_month,
            'days': days,
            'cycle_days': cycle_days,
            'counts': counts,
            'salary_generated': str(salary_generated),
            'taken': str(taken_amount),
            'net_salary': str(slip.get('final_payable') or record.net_salary),
            'salary_slip': slip or None,
        })

    considered = (
        team[Attendance.STATUS_PRESENT]
        + team[Attendance.STATUS_ABSENT]
        + team[Attendance.STATUS_HALF_DAY]
        + team[Attendance.STATUS_PAID_LEAVE]
        + team[Attendance.STATUS_UNPAID_LEAVE]
        + team[Attendance.STATUS_HOLIDAY]
        + team['unmarked']
    )
    paid_presence = (
        team[Attendance.STATUS_PRESENT]
        + team[Attendance.STATUS_HOLIDAY]
        + team[Attendance.STATUS_PAID_LEAVE]
        + Decimal(team[Attendance.STATUS_HALF_DAY]) / 2
    )
    rate = (paid_presence / considered * 100) if considered else Decimal('0')

    # Today-only snapshot (for calendar header blocks)
    active_employees = Employee.objects.filter(status=Employee.STATUS_ACTIVE)
    today_rows = Attendance.objects.filter(
        date=today,
        employee_id__in=active_employees.values_list('id', flat=True),
    )
    today_counts = {key: 0 for key, _ in Attendance.STATUS_CHOICES}
    for row in today_rows.values('status').annotate(n=Count('id')):
        today_counts[row['status']] = row['n']
    today_marked_ids = set(today_rows.values_list('employee_id', flat=True))
    today_unmarked = active_employees.exclude(id__in=today_marked_ids).count()
    today_out = today_rows.exclude(check_out_time__isnull=True).count()

    return Response({
        'year': year,
        'month': month,
        'days_in_month': days_in_month,
        'period_start': period_start.isoformat(),
        'period_end': period_end.isoformat(),
        'period_end_marker': period_end_marker.isoformat(),
        'salary_cycle_start_day': (
            cycle_day_for(employees[0]) if view == 'employee' and employees else 1
        ),
        'today': today.isoformat(),
        'view': view,
        'kpis': {
            'employees': len(employees),
            'present': team[Attendance.STATUS_PRESENT],
            'absent': team[Attendance.STATUS_ABSENT],
            'half_day': team[Attendance.STATUS_HALF_DAY],
            'paid_leave': team[Attendance.STATUS_PAID_LEAVE],
            'unpaid_leave': team[Attendance.STATUS_UNPAID_LEAVE],
            'holiday': team[Attendance.STATUS_HOLIDAY],
            'unmarked': team['unmarked'],
            'out': today_out,
            'attendance_rate': str(rate.quantize(Decimal('0.1'))),
        },
        'today_kpis': {
            'total_employees': active_employees.count(),
            'present': today_counts.get(Attendance.STATUS_PRESENT, 0),
            'absent': today_counts.get(Attendance.STATUS_ABSENT, 0),
            'half_day': today_counts.get(Attendance.STATUS_HALF_DAY, 0),
            'paid_leave': today_counts.get(Attendance.STATUS_PAID_LEAVE, 0),
            'unpaid_leave': today_counts.get(Attendance.STATUS_UNPAID_LEAVE, 0),
            'holiday': today_counts.get(Attendance.STATUS_HOLIDAY, 0),
            'unmarked': today_unmarked,
            'out': today_out,
        },
        'employees': payload,
    })


# ---------------------------------------------------------------------------
# Dashboard + reports
# ---------------------------------------------------------------------------

@api_view(['GET'])
@permission_classes([IsAuthenticated, IsSalaryBookUser])
def dashboard(request):
    today = timezone.localdate()
    try:
        year = int(request.query_params.get('year', today.year))
        month = int(request.query_params.get('month', today.month))
    except (TypeError, ValueError):
        year, month = today.year, today.month

    today_rows = Attendance.objects.filter(date=today).select_related('employee')
    counts = {key: 0 for key, _ in Attendance.STATUS_CHOICES}
    for row in today_rows.values('status').annotate(n=Count('id')):
        counts[row['status']] = row['n']
    checked_out = today_rows.exclude(check_out_time__isnull=True).count()

    employees = Employee.objects.filter(status=Employee.STATUS_ACTIVE)
    marked_ids = set(today_rows.values_list('employee_id', flat=True))
    unmarked_employees = list(
        employees.exclude(id__in=marked_ids).order_by('name').values('id', 'name', 'employee_id')
    )
    # Oldest marked first so newly marked rows sink to the bottom of the marked group.
    live_marked = sorted(
        today_rows,
        key=lambda row: (
            0 if row.check_in_time else 1,
            row.check_in_time.timestamp() if row.check_in_time else 0,
            row.updated_at.timestamp() if row.updated_at else 0,
        ),
    )
    payroll = Decimal('0')
    advances = Decimal('0')
    pending = Decimal('0')
    for emp in employees:
        # Each employee rolls into the period that contains today when no override,
        # but honour explicit year/month (period end month) from the query.
        record, _ = _upsert_draft(emp, year, month)
        payroll += record.gross_salary
        advances += record.total_advances
        if record.payment_status != SalaryRecord.PAY_PAID:
            paid = record.payments.filter(status=SalaryPayment.STATUS_ACTIVE).aggregate(
                total=Sum('amount')
            )['total'] or Decimal('0')
            remaining = record.net_salary - paid
            if remaining > 0:
                pending += remaining

    hour = timezone.localtime().hour
    if hour < 12:
        greeting = 'Good Morning'
    elif hour < 17:
        greeting = 'Good Afternoon'
    else:
        greeting = 'Good Evening'

    return Response({
        'greeting': greeting,
        'today': today.isoformat(),
        'today_attendance': {
            'present': counts.get(Attendance.STATUS_PRESENT, 0),
            'absent': counts.get(Attendance.STATUS_ABSENT, 0),
            'paid_leave': counts.get(Attendance.STATUS_PAID_LEAVE, 0),
            'unpaid_leave': counts.get(Attendance.STATUS_UNPAID_LEAVE, 0),
            'half_day': counts.get(Attendance.STATUS_HALF_DAY, 0),
            'holiday': counts.get(Attendance.STATUS_HOLIDAY, 0),
            'unmarked': len(unmarked_employees),
            'out': checked_out,
        },
        'live': {
            'updated_at': timezone.localtime().isoformat(),
            'marked': AttendanceSerializer(live_marked, many=True, context={'request': request}).data,
            'unmarked': unmarked_employees,
        },
        'month': {
            'year': year,
            'month': month,
            'total_employees': employees.count(),
            'monthly_payroll': str(payroll),
            'advances': str(advances),
            'salary_pending': str(pending),
        },
    })


def _report_filters(request):
    params = {}
    employee = request.query_params.get('employee')
    if employee:
        params['employee_id'] = employee
    date_from = request.query_params.get('date_from')
    date_to = request.query_params.get('date_to')
    month = request.query_params.get('month')
    year = request.query_params.get('year')
    return params, date_from, date_to, month, year


@api_view(['GET'])
@permission_classes([IsAuthenticated, IsSalaryBookUser])
def report_attendance(request):
    qs = Attendance.objects.select_related('employee').all()
    params, date_from, date_to, month, year = _report_filters(request)
    if params.get('employee_id'):
        qs = qs.filter(employee_id=params['employee_id'])
    if date_from:
        qs = qs.filter(date__gte=_parse_date(date_from, 'date_from'))
    if date_to:
        qs = qs.filter(date__lte=_parse_date(date_to, 'date_to'))
    if month and year:
        qs = _filter_qs_by_employee_cycles(
            qs, int(year), int(month), date_field='date', employee_id=params.get('employee_id')
        )
    status_filter = request.query_params.get('status')
    if status_filter:
        qs = qs.filter(status=status_filter.upper())
    return _paginate(qs, request, AttendanceSerializer)


@api_view(['GET'])
@permission_classes([IsAuthenticated, IsSalaryBookUser])
def report_leaves(request):
    qs = LeaveRecord.objects.select_related('employee').all()
    params, date_from, date_to, month, year = _report_filters(request)
    if params.get('employee_id'):
        qs = qs.filter(employee_id=params['employee_id'])
    if month and year:
        y, m = int(year), int(month)
        emp_id = params.get('employee_id')
        if emp_id:
            employee = Employee.objects.filter(pk=emp_id).first()
            if employee:
                start, end = cycle_range(employee, y, m)
                qs = qs.filter(start_date__lte=end, end_date__gte=start)
            else:
                qs = qs.none()
        else:
            q = Q()
            for emp in Employee.objects.only('id', 'salary_cycle_start_day'):
                start, end = cycle_range(emp, y, m)
                q |= Q(employee_id=emp.id, start_date__lte=end, end_date__gte=start)
            qs = qs.filter(q) if q else qs.none()
    return _paginate(qs, request, LeaveRecordSerializer)


@api_view(['GET'])
@permission_classes([IsAuthenticated, IsSalaryBookUser])
def report_advances(request):
    qs = SalaryAdvance.objects.select_related('employee').all()
    params, date_from, date_to, month, year = _report_filters(request)
    if params.get('employee_id'):
        qs = qs.filter(employee_id=params['employee_id'])
    if month and year:
        qs = _filter_qs_by_employee_cycles(
            qs, int(year), int(month), date_field='date', employee_id=params.get('employee_id')
        )
    if date_from:
        qs = qs.filter(date__gte=_parse_date(date_from, 'date_from'))
    if date_to:
        qs = qs.filter(date__lte=_parse_date(date_to, 'date_to'))
    page = _paginate(qs, request, SalaryAdvanceSerializer)
    total = qs.filter(status=SalaryAdvance.STATUS_ACTIVE).aggregate(total=Sum('amount'))['total'] or 0
    page.data['total_active'] = str(total)
    return page


@api_view(['GET'])
@permission_classes([IsAuthenticated, IsSalaryBookUser])
def report_salaries(request):
    today = timezone.localdate()
    try:
        year = int(request.query_params.get('year', today.year))
        month = int(request.query_params.get('month', today.month))
    except (TypeError, ValueError):
        year, month = today.year, today.month
    qs = SalaryRecord.objects.select_related('employee').filter(year=year, month=month)
    employee = request.query_params.get('employee')
    if employee:
        qs = qs.filter(employee_id=employee)
    return _paginate(qs, request, SalaryRecordSerializer)


@api_view(['GET', 'POST'])
@permission_classes([IsAuthenticated, IsSalaryBookUser])
def holiday_list_create(request):
    from .serializers import ShopHolidaySerializer

    if request.method == 'GET':
        qs = ShopHoliday.objects.all()
        year = request.query_params.get('year')
        month = request.query_params.get('month')
        if year:
            try:
                qs = qs.filter(date__year=int(year))
            except (TypeError, ValueError):
                pass
        if month:
            try:
                qs = qs.filter(date__month=int(month))
            except (TypeError, ValueError):
                pass
        return Response({'results': ShopHolidaySerializer(qs, many=True).data})

    if not user_is_salary_book_admin(request.user):
        return _err('Admin access required.', status.HTTP_403_FORBIDDEN)

    serializer = ShopHolidaySerializer(data=request.data)
    if not serializer.is_valid():
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)
    holiday = serializer.save(created_by=request.user)
    return Response(ShopHolidaySerializer(holiday).data, status=status.HTTP_201_CREATED)


@api_view(['DELETE'])
@permission_classes([IsAuthenticated, IsSalaryBookUser])
def holiday_detail(request, pk):
    if not user_is_salary_book_admin(request.user):
        return _err('Admin access required.', status.HTTP_403_FORBIDDEN)
    holiday = get_object_or_404(ShopHoliday, pk=pk)
    holiday.delete()
    return Response(status=status.HTTP_204_NO_CONTENT)
