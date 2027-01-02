from decimal import Decimal

from django.utils import timezone
from rest_framework import serializers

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
from .services.salary_calculator import divisor_for, effective_method
from .services.schedule_utils import FOUR, ZERO, _q, effective_schedule, hours_from_minutes, scheduled_hours


def _abs_url(request, path):
    if request:
        return request.build_absolute_uri(path)
    return path


class SalaryBookSettingsSerializer(serializers.ModelSerializer):
    confirm_machine_time_delta = serializers.BooleanField(
        required=False, write_only=True, default=False
    )
    clear_shop_logo = serializers.BooleanField(required=False, write_only=True, default=False)
    shop_logo_url = serializers.SerializerMethodField()

    class Meta:
        model = SalaryBookSettings
        fields = [
            'id',
            'salary_calculation_method',
            'fixed_working_days',
            'max_gps_accuracy_meters',
            'office_latitude',
            'office_longitude',
            'geofence_radius_meters',
            'attendance_capture_mode',
            'require_gps',
            'require_photo',
            'require_checkout_gps_photo',
            'default_check_in',
            'default_check_out',
            'machine_time_delta_minutes',
            'machine_time_delta_locked',
            'confirm_machine_time_delta',
            'shop_name',
            'shop_tagline',
            'shop_logo',
            'shop_logo_url',
            'clear_shop_logo',
            'updated_at',
        ]
        read_only_fields = ['id', 'updated_at', 'machine_time_delta_locked', 'shop_logo_url']
        extra_kwargs = {
            'shop_logo': {'required': False, 'allow_null': True, 'write_only': True},
        }

    def get_shop_logo_url(self, obj):
        if not obj.shop_logo:
            return None
        return '/salary-book/settings/logo/'

    def validate(self, attrs):
        cin = attrs.get('default_check_in', getattr(self.instance, 'default_check_in', None))
        cout = attrs.get('default_check_out', getattr(self.instance, 'default_check_out', None))
        if cin and cout and cout <= cin:
            raise serializers.ValidationError(
                {'default_check_out': 'Default check-out must be after default check-in.'}
            )
        mode = attrs.get('attendance_capture_mode')
        if mode is not None and mode not in {
            SalaryBookSettings.CAPTURE_HARDWARE,
            SalaryBookSettings.CAPTURE_GEO,
            SalaryBookSettings.CAPTURE_MANUAL,
        }:
            raise serializers.ValidationError({'attendance_capture_mode': 'Invalid capture mode.'})
        if 'machine_time_delta_minutes' in attrs:
            delta = attrs['machine_time_delta_minutes']
            if delta is not None and abs(int(delta)) > 24 * 60:
                raise serializers.ValidationError(
                    {
                        'machine_time_delta_minutes': (
                            'Delta must be between -1440 and 1440 minutes (±24 hours).'
                        )
                    }
                )
            instance = self.instance
            if instance is not None:
                old_delta = int(instance.machine_time_delta_minutes or 0)
                new_delta = int(delta if delta is not None else 0)
                if new_delta != old_delta and instance.machine_time_delta_locked:
                    raise serializers.ValidationError(
                        {
                            'machine_time_delta_minutes': (
                                'Machine time delta can only be changed once and is now locked.'
                            )
                        }
                    )
        if 'shop_name' in attrs:
            name = str(attrs.get('shop_name') or '').strip()
            if not name:
                raise serializers.ValidationError({'shop_name': 'Shop name is required.'})
            if len(name) > 120:
                raise serializers.ValidationError({'shop_name': 'Shop name must be 120 characters or fewer.'})
            attrs['shop_name'] = name
        if 'shop_tagline' in attrs:
            raw = str(attrs.get('shop_tagline') or '').replace('\r\n', '\n')
            lines = [line.strip() for line in raw.split('\n')]
            lines = [line for line in lines if line]
            if len(lines) > 4:
                raise serializers.ValidationError({'shop_tagline': 'Use at most 4 lines.'})
            if any(len(line) > 80 for line in lines):
                raise serializers.ValidationError(
                    {'shop_tagline': 'Each tagline line must be 80 characters or fewer.'}
                )
            attrs['shop_tagline'] = '\n'.join(lines)
        logo = attrs.get('shop_logo')
        if logo:
            if getattr(logo, 'size', 0) > 2 * 1024 * 1024:
                raise serializers.ValidationError({'shop_logo': 'Logo must be 2 MB or smaller.'})
            content_type = getattr(logo, 'content_type', '') or ''
            if content_type not in {'image/jpeg', 'image/png', 'image/webp'}:
                raise serializers.ValidationError({'shop_logo': 'Use a JPG, PNG, or WebP logo.'})
        return attrs

    def update(self, instance, validated_data):
        confirm = bool(validated_data.pop('confirm_machine_time_delta', False))
        clear_logo = bool(validated_data.pop('clear_shop_logo', False))
        if clear_logo and 'shop_logo' not in validated_data:
            if instance.shop_logo:
                instance.shop_logo.delete(save=False)
            instance.shop_logo = None
        elif validated_data.get('shop_logo') is not None and instance.shop_logo:
            instance.shop_logo.delete(save=False)

        if 'attendance_capture_mode' in validated_data:
            mode = validated_data['attendance_capture_mode']
            validated_data['require_gps'] = mode == SalaryBookSettings.CAPTURE_GEO
        elif 'require_gps' in validated_data:
            # Legacy clients toggling GPS map to GEO / MANUAL (not HARDWARE).
            validated_data['attendance_capture_mode'] = (
                SalaryBookSettings.CAPTURE_GEO
                if validated_data['require_gps']
                else SalaryBookSettings.CAPTURE_MANUAL
            )

        shift_minutes = 0
        if 'machine_time_delta_minutes' in validated_data:
            old_delta = int(instance.machine_time_delta_minutes or 0)
            new_delta = int(validated_data['machine_time_delta_minutes'] or 0)
            if new_delta == old_delta:
                validated_data.pop('machine_time_delta_minutes')
            else:
                if not confirm:
                    raise serializers.ValidationError(
                        {
                            'confirm_machine_time_delta': (
                                'Changing machine time delta updates existing hardware '
                                'attendance and salary calculations, and can only be done once. '
                                'Confirm to proceed.'
                            )
                        }
                    )
                shift_minutes = new_delta - old_delta
                validated_data['machine_time_delta_locked'] = True

        instance = super().update(instance, validated_data)
        if shift_minutes:
            from backend.salary_book.services.machine_time import (
                shift_hardware_attendance_times,
            )

            shift_hardware_attendance_times(shift_minutes)
        return instance


class EmployeeSerializer(serializers.ModelSerializer):
    profile_photo_url = serializers.SerializerMethodField()
    scheduled_hours = serializers.SerializerMethodField()
    daily_rate_preview = serializers.SerializerMethodField()
    hourly_rate_preview = serializers.SerializerMethodField()
    effective_check_in = serializers.SerializerMethodField()
    effective_check_out = serializers.SerializerMethodField()
    mtshop_customer_name = serializers.CharField(
        source='mtshop_customer.name', read_only=True, allow_null=True
    )
    mtshop_customer_phone = serializers.CharField(
        source='mtshop_customer.phone', read_only=True, allow_null=True
    )
    waba_group_links = serializers.SerializerMethodField()

    class Meta:
        model = Employee
        fields = [
            'id',
            'employee_id',
            'name',
            'mobile',
            'alternate_contact',
            'address',
            'blood_group',
            'date_of_joining',
            'salary_cycle_start_day',
            'designation',
            'department',
            'monthly_salary',
            'salary_calculation_method',
            'fixed_working_days',
            'expected_check_in',
            'expected_check_out',
            'overall_late_penalty_enabled',
            'overall_late_half_days',
            'overall_late_full_days',
            'check_in_buffer_minutes',
            'effective_check_in',
            'effective_check_out',
            'scheduled_hours',
            'daily_rate_preview',
            'hourly_rate_preview',
            'profile_photo',
            'profile_photo_url',
            'mtshop_customer',
            'mtshop_customer_name',
            'mtshop_customer_phone',
            'waba_group_links',
            'status',
            'notes',
            'created_at',
            'updated_at',
        ]
        read_only_fields = [
            'created_at',
            'updated_at',
            'profile_photo_url',
            'scheduled_hours',
            'daily_rate_preview',
            'hourly_rate_preview',
            'effective_check_in',
            'effective_check_out',
            'mtshop_customer_name',
            'mtshop_customer_phone',
        ]
        extra_kwargs = {
            'profile_photo': {'write_only': True, 'required': False},
            'employee_id': {'required': False, 'allow_blank': True},
            'expected_check_in': {'required': False, 'allow_null': True},
            'expected_check_out': {'required': False, 'allow_null': True},
            'mtshop_customer': {'required': False, 'allow_null': True},
        }

    def _settings(self):
        cached = self.context.get('_settings')
        if cached is None:
            cached = SalaryBookSettings.get_solo()
            self.context['_settings'] = cached
        return cached

    def get_waba_group_links(self, obj):
        cust = getattr(obj, 'mtshop_customer', None)
        if not cust:
            return []
        return [
            {
                'id': lnk.id,
                'waba_group_id': lnk.waba_group_id,
                'name': lnk.waba_group.name,
                'group_link': lnk.waba_group.group_link,
                'tag': lnk.tag,
                'notify_on_checkin': lnk.notify_on_checkin,
            }
            for lnk in cust.waba_group_links.select_related('waba_group').filter(is_active=True, waba_group__is_active=True)
        ]

    def get_profile_photo_url(self, obj):
        if not obj.profile_photo:
            return None
        return _abs_url(self.context.get('request'), f'/api/v1/salary-book/employees/{obj.pk}/photo/')

    def get_scheduled_hours(self, obj):
        return str(scheduled_hours(obj, self._settings()))

    def _schedule(self, obj):
        return effective_schedule(obj, self._settings())

    def get_effective_check_in(self, obj):
        cin, _ = self._schedule(obj)
        return cin.strftime('%H:%M:%S') if cin else None

    def get_effective_check_out(self, obj):
        _, cout = self._schedule(obj)
        return cout.strftime('%H:%M:%S') if cout else None

    def _daily_preview(self, obj):
        today = timezone.localdate()
        method, fixed_days = effective_method(obj, self._settings())
        from backend.salary_book.services.salary_calculator import period_containing

        year, month = period_containing(obj, today)
        divisor = divisor_for(year, month, method, fixed_days, employee=obj)
        if not divisor:
            return ZERO
        return _q(Decimal(obj.monthly_salary) / Decimal(divisor), FOUR)

    def validate_salary_cycle_start_day(self, value):
        if value is None:
            return 1
        if not (1 <= int(value) <= 31):
            raise serializers.ValidationError('Must be between 1 and 31.')
        return int(value)

    def validate_overall_late_half_days(self, value):
        if value is None:
            return 5
        value = int(value)
        if not 1 <= value <= 31:
            raise serializers.ValidationError('Must be between 1 and 31.')
        return value

    def validate_overall_late_full_days(self, value):
        if value is None:
            return 6
        value = int(value)
        if not 2 <= value <= 31:
            raise serializers.ValidationError('Must be between 2 and 31.')
        return value

    def validate_check_in_buffer_minutes(self, value):
        if value is None:
            return 0
        value = int(value)
        if value < 0:
            raise serializers.ValidationError('Buffer cannot be negative.')
        if value > 120:
            raise serializers.ValidationError('Buffer cannot exceed 120 minutes.')
        return value

    def get_daily_rate_preview(self, obj):
        return str(self._daily_preview(obj))

    def get_hourly_rate_preview(self, obj):
        hours = scheduled_hours(obj, self._settings())
        if not hours:
            return str(ZERO)
        return str(_q(self._daily_preview(obj) / hours, FOUR))

    def validate_monthly_salary(self, value):
        if value is not None and value < 0:
            raise serializers.ValidationError('Monthly salary cannot be negative.')
        return value

    def validate(self, attrs):
        for key in ('expected_check_in', 'expected_check_out', 'mtshop_customer'):
            if attrs.get(key) == '':
                attrs[key] = None
        cin = attrs.get('expected_check_in', getattr(self.instance, 'expected_check_in', None))
        cout = attrs.get('expected_check_out', getattr(self.instance, 'expected_check_out', None))
        if cin and cout and cout <= cin:
            raise serializers.ValidationError(
                {'expected_check_out': 'Check-out time must be after check-in time.'}
            )
        if bool(cin) != bool(cout):
            raise serializers.ValidationError(
                'Set both expected check-in and check-out, or leave both blank to use company defaults.'
            )
        half_days = attrs.get(
            'overall_late_half_days',
            getattr(self.instance, 'overall_late_half_days', 5) if self.instance else 5,
        )
        full_days = attrs.get(
            'overall_late_full_days',
            getattr(self.instance, 'overall_late_full_days', 6) if self.instance else 6,
        )
        if int(full_days or 0) <= int(half_days or 0):
            raise serializers.ValidationError(
                {'overall_late_full_days': 'Full-day late count must be higher than the half-day count.'}
            )
        mtshop = attrs.get('mtshop_customer', serializers.empty)
        employee_id = attrs.get('employee_id', serializers.empty)
        if employee_id is not serializers.empty and employee_id:
            qs = Employee.objects.filter(employee_id=employee_id)
            if self.instance:
                qs = qs.exclude(pk=self.instance.pk)
            if qs.exists():
                raise serializers.ValidationError(
                    {'employee_id': 'An employee with this ID already exists.'}
                )
        if mtshop is not serializers.empty and mtshop is not None:
            qs = Employee.objects.filter(mtshop_customer=mtshop)
            if self.instance:
                qs = qs.exclude(pk=self.instance.pk)
            if qs.exists():
                raise serializers.ValidationError(
                    {'mtshop_customer': 'This Shop Boys customer is already linked to another employee.'}
                )
        return attrs

    @staticmethod
    def _cycle_day_from_joining(join_date):
        if not join_date:
            return 1
        return max(1, min(31, int(join_date.day)))

    def create(self, validated_data):
        if validated_data.get('date_of_joining') and 'salary_cycle_start_day' not in validated_data:
            validated_data['salary_cycle_start_day'] = self._cycle_day_from_joining(
                validated_data['date_of_joining']
            )
        return super().create(validated_data)

    def update(self, instance, validated_data):
        # Calendar strip is keyed by salary_cycle_start_day. When joining date
        # changes without an explicit cycle day, keep the payday aligned with
        # the joining day-of-month — but only if cycle day was still following
        # the previous joining day (don't override a custom calendar-month cycle).
        if (
            'date_of_joining' in validated_data
            and 'salary_cycle_start_day' not in validated_data
            and validated_data['date_of_joining'] is not None
        ):
            old_join = instance.date_of_joining
            old_cycle = int(instance.salary_cycle_start_day or 1)
            old_join_day = self._cycle_day_from_joining(old_join) if old_join else 1
            # Treat legacy 28-cap (join 29–31 stored as 28) as still "aligned".
            was_aligned = (
                old_join is None
                or old_cycle == old_join_day
                or (old_cycle == 28 and old_join_day > 28)
            )
            if was_aligned:
                validated_data['salary_cycle_start_day'] = self._cycle_day_from_joining(
                    validated_data['date_of_joining']
                )
        return super().update(instance, validated_data)


class AttendanceSerializer(serializers.ModelSerializer):
    employee_name = serializers.CharField(source='employee.name', read_only=True)
    employee_code = serializers.CharField(source='employee.employee_id', read_only=True)
    photo_url = serializers.SerializerMethodField()
    check_out_photo_url = serializers.SerializerMethodField()
    worked_hours = serializers.SerializerMethodField()
    payable_hours = serializers.SerializerMethodField()
    expected_check_in = serializers.SerializerMethodField()
    expected_check_out = serializers.SerializerMethodField()

    class Meta:
        model = Attendance
        fields = [
            'id',
            'employee',
            'employee_name',
            'employee_code',
            'date',
            'status',
            'check_in_time',
            'check_out_time',
            'photo_url',
            'check_out_photo_url',
            'latitude',
            'longitude',
            'location_accuracy',
            'location_captured_at',
            'check_out_latitude',
            'check_out_longitude',
            'check_out_accuracy',
            'check_out_captured_at',
            'attendance_method',
            'remarks',
            'minutes_late',
            'is_late',
            'worked_minutes',
            'payable_minutes',
            'worked_hours',
            'payable_hours',
            'rule_penalty_applied',
            'rule_remarks',
            'expected_check_in',
            'expected_check_out',
            'leave',
            'created_at',
            'updated_at',
        ]
        read_only_fields = [
            'photo_url',
            'check_out_photo_url',
            'created_at',
            'updated_at',
            'employee_name',
            'employee_code',
            'minutes_late',
            'is_late',
            'worked_minutes',
            'payable_minutes',
            'worked_hours',
            'payable_hours',
            'rule_penalty_applied',
            'rule_remarks',
            'expected_check_in',
            'expected_check_out',
        ]

    def get_photo_url(self, obj):
        if not obj.photo:
            return None
        return _abs_url(
            self.context.get('request'),
            f'/api/v1/salary-book/attendance/{obj.pk}/photo/?kind=check_in',
        )

    def get_check_out_photo_url(self, obj):
        if not obj.check_out_photo:
            return None
        return _abs_url(
            self.context.get('request'),
            f'/api/v1/salary-book/attendance/{obj.pk}/photo/?kind=check_out',
        )

    def get_worked_hours(self, obj):
        return str(hours_from_minutes(obj.worked_minutes or 0))

    def get_payable_hours(self, obj):
        return str(hours_from_minutes(obj.payable_minutes or 0))

    def _schedule(self, obj):
        settings = self.context.get('_settings')
        if settings is None:
            settings = SalaryBookSettings.get_solo()
            self.context['_settings'] = settings
        return effective_schedule(obj.employee, settings)

    def get_expected_check_in(self, obj):
        cin, _ = self._schedule(obj)
        return cin.strftime('%H:%M:%S') if cin else None

    def get_expected_check_out(self, obj):
        _, cout = self._schedule(obj)
        return cout.strftime('%H:%M:%S') if cout else None


class EmployeeAttendanceRuleSerializer(serializers.ModelSerializer):
    class Meta:
        model = EmployeeAttendanceRule
        fields = [
            'id',
            'employee',
            'rule_type',
            'is_active',
            'late_threshold_minutes',
            'consecutive_late_days',
            'created_at',
            'updated_at',
        ]
        read_only_fields = ['id', 'employee', 'created_at', 'updated_at']

    def validate_late_threshold_minutes(self, value):
        if value is None or value < 1:
            raise serializers.ValidationError('Late threshold must be at least 1 minute.')
        return value

    def validate_consecutive_late_days(self, value):
        if value is None or value < 1:
            raise serializers.ValidationError('Consecutive late days must be at least 1.')
        return value

    def validate_rule_type(self, value):
        if value and value not in dict(EmployeeAttendanceRule.TYPE_CHOICES):
            raise serializers.ValidationError('Unsupported attendance rule type.')
        return value or EmployeeAttendanceRule.TYPE_CONSECUTIVE_LATE


class LeaveRecordSerializer(serializers.ModelSerializer):
    employee_name = serializers.CharField(source='employee.name', read_only=True)
    employee_code = serializers.CharField(source='employee.employee_id', read_only=True)

    class Meta:
        model = LeaveRecord
        fields = [
            'id',
            'employee',
            'employee_name',
            'employee_code',
            'leave_type',
            'start_date',
            'end_date',
            'days',
            'reason',
            'remarks',
            'status',
            'created_at',
            'updated_at',
        ]
        read_only_fields = ['days', 'status', 'created_at', 'updated_at']


class SalaryAdvanceSerializer(serializers.ModelSerializer):
    employee_name = serializers.CharField(source='employee.name', read_only=True)
    employee_code = serializers.CharField(source='employee.employee_id', read_only=True)
    source_invoice_id = serializers.SerializerMethodField()

    class Meta:
        model = SalaryAdvance
        fields = [
            'id',
            'employee',
            'employee_name',
            'employee_code',
            'date',
            'amount',
            'reason',
            'remarks',
            'payment_mode',
            'status',
            'source',
            'source_invoice_number',
            'source_invoice_id',
            'created_at',
            'updated_at',
        ]
        read_only_fields = [
            'status',
            'source',
            'source_invoice_number',
            'source_invoice_id',
            'created_at',
            'updated_at',
        ]

    def get_source_invoice_id(self, obj):
        number = (obj.source_invoice_number or '').strip()
        if not number:
            return None
        cache = self.context.setdefault('_invoice_id_by_number', {})
        if number in cache:
            return cache[number]
        from backend.pos.models import Invoice

        inv_id = (
            Invoice.objects.filter(invoice_number=number)
            .values_list('id', flat=True)
            .first()
        )
        cache[number] = inv_id
        return inv_id


class SalaryPaymentSerializer(serializers.ModelSerializer):
    employee_name = serializers.CharField(source='employee.name', read_only=True)

    class Meta:
        model = SalaryPayment
        fields = [
            'id',
            'employee',
            'salary_record',
            'employee_name',
            'payment_date',
            'amount',
            'payment_mode',
            'reference_number',
            'remarks',
            'status',
            'created_at',
            'updated_at',
        ]
        read_only_fields = ['status', 'created_at', 'updated_at', 'employee']


class SalaryRecordSerializer(serializers.ModelSerializer):
    employee_name = serializers.CharField(source='employee.name', read_only=True)
    employee_code = serializers.CharField(source='employee.employee_id', read_only=True)
    total_paid = serializers.SerializerMethodField()
    remaining = serializers.SerializerMethodField()
    hourly_rate = serializers.SerializerMethodField()
    earned_salary = serializers.SerializerMethodField()
    scheduled_hours = serializers.SerializerMethodField()

    class Meta:
        model = SalaryRecord
        fields = [
            'id',
            'employee',
            'employee_name',
            'employee_code',
            'year',
            'month',
            'gross_salary',
            'present_days',
            'absent_days',
            'paid_leave_days',
            'unpaid_leave_days',
            'half_days',
            'holiday_days',
            'unmarked_days',
            'leave_deduction',
            'other_deductions',
            'allowances',
            'total_advances',
            'net_salary',
            'calculation_method',
            'divisor_days',
            'daily_salary',
            'hourly_rate',
            'earned_salary',
            'scheduled_hours',
            'status',
            'payment_status',
            'breakdown',
            'total_paid',
            'remaining',
            'finalized_at',
            'created_at',
            'updated_at',
        ]
        read_only_fields = fields

    def _breakdown_value(self, obj, key, default='0.00'):
        breakdown = obj.breakdown or {}
        return str(breakdown.get(key, default))

    def get_hourly_rate(self, obj):
        return self._breakdown_value(obj, 'hourly_rate', '0.0000')

    def get_earned_salary(self, obj):
        return self._breakdown_value(obj, 'earned_salary', str(obj.net_salary))

    def get_scheduled_hours(self, obj):
        return self._breakdown_value(obj, 'scheduled_hours', '0.00')

    def get_total_paid(self, obj):
        paid = self.context.get('paid_map', {}).get(obj.pk)
        if paid is None:
            from django.db.models import Sum
            from .models import SalaryPayment
            paid = obj.payments.filter(status=SalaryPayment.STATUS_ACTIVE).aggregate(
                total=Sum('amount')
            )['total'] or 0
        return str(paid)

    def get_remaining(self, obj):
        from decimal import Decimal
        paid = Decimal(str(self.get_total_paid(obj)))
        remaining = obj.net_salary - paid
        if remaining < 0:
            remaining = Decimal('0')
        return str(remaining)


class ShopHolidaySerializer(serializers.ModelSerializer):
    created_by_name = serializers.CharField(source='created_by.username', read_only=True, default='')

    class Meta:
        model = ShopHoliday
        fields = [
            'id',
            'date',
            'name',
            'notes',
            'created_by',
            'created_by_name',
            'created_at',
            'updated_at',
        ]
        read_only_fields = ['id', 'created_by', 'created_by_name', 'created_at', 'updated_at']
