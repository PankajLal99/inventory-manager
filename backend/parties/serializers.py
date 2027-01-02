import re
from rest_framework import serializers
from decimal import Decimal
from backend.pos.models import Payment
from backend.platform_admin.serializer_fields import TenantPrimaryKeyRelatedField
from .models import Customer, CustomerGroup, Supplier, LedgerEntry, PersonalCustomer, PersonalLedgerEntry, InternalCustomer, InternalLedgerEntry, PaymentReminder


class CustomerGroupSerializer(serializers.ModelSerializer):
    class Meta:
        model = CustomerGroup
        fields = ['id', 'name', 'description', 'discount_percentage', 'is_active', 'created_at', 'updated_at']


class CustomerSerializer(serializers.ModelSerializer):
    customer_group_name = serializers.CharField(source='customer_group.name', read_only=True)
    has_credit_customer = serializers.SerializerMethodField()
    credit_customer_id = serializers.SerializerMethodField()
    credit_customer_name = serializers.SerializerMethodField()
    salary_book_employee_id = serializers.SerializerMethodField()
    salary_book_employee_code = serializers.SerializerMethodField()
    waba_group_links = serializers.SerializerMethodField()

    class Meta:
        model = Customer
        fields = [
            'id', 'name', 'phone', 'email', 'address', 'customer_group', 'customer_group_name',
            'credit_limit', 'credit_balance', 'is_active', 'has_credit_customer',
            'credit_customer_id', 'credit_customer_name',
            'salary_book_employee_id', 'salary_book_employee_code', 'waba_group_links',
            'created_at', 'updated_at'
        ]

    def validate_phone(self, value):
        raw = str(value or '').strip()
        if not raw:
            return value
        cleaned = re.sub(r'[\s()-]', '', raw)
        if self.instance and cleaned == re.sub(r'[\s()-]', '', str(self.instance.phone or '').strip()):
            return value
        if not re.match(r'^(\+91)?[6-9]\d{9}$', cleaned):
            raise serializers.ValidationError('Enter a valid 10-digit mobile number.')
        return cleaned

    def _active_credit_customer(self, obj):
        if hasattr(obj, '_prefetched_objects_cache') and 'credit_customers' in obj._prefetched_objects_cache:
            for cc in obj.credit_customers.all():
                if cc.is_active:
                    return cc
            return None
        return obj.credit_customers.filter(is_active=True).order_by('id').first()

    def get_has_credit_customer(self, obj):
        return self._active_credit_customer(obj) is not None

    def get_credit_customer_id(self, obj):
        cc = self._active_credit_customer(obj)
        return cc.id if cc else None

    def get_credit_customer_name(self, obj):
        cc = self._active_credit_customer(obj)
        return cc.name if cc else None

    def get_salary_book_employee_id(self, obj):
        emp = getattr(obj, 'salary_book_employee', None)
        return emp.id if emp else None

    def get_salary_book_employee_code(self, obj):
        emp = getattr(obj, 'salary_book_employee', None)
        return emp.employee_id if emp else None

    def get_waba_group_links(self, obj):
        if hasattr(obj, '_prefetched_objects_cache') and 'waba_group_links' in obj._prefetched_objects_cache:
            links = [
                lnk for lnk in obj.waba_group_links.all()
                if lnk.waba_group.is_active
            ]
        else:
            links = obj.waba_group_links.select_related('waba_group').filter(
                waba_group__is_active=True
            )
        return [
            {
                'id': lnk.id,
                'waba_group_id': lnk.waba_group_id,
                'name': lnk.waba_group.name,
                'group_link': lnk.waba_group.group_link,
                'group_jid': lnk.waba_group.group_jid,
                'tag': lnk.tag,
                'notify_on_checkin': lnk.notify_on_checkin,
                'notify_on_invoice': lnk.notify_on_invoice,
                'notify_on_reminder': lnk.notify_on_reminder,
                'is_active': lnk.is_active,
            }
            for lnk in links
        ]


class SupplierSerializer(serializers.ModelSerializer):
    def validate_code(self, value):
        code = (value or '').strip()
        if not code:
            return code

        queryset = Supplier.objects.filter(code__iexact=code)
        if self.instance:
            queryset = queryset.exclude(pk=self.instance.pk)
        if queryset.exists():
            raise serializers.ValidationError('Vendor code already exists. Please use a different code.')
        return code

    class Meta:
        model = Supplier
        fields = ['id', 'name', 'code', 'phone', 'email', 'address', 'contact_person', 'is_active', 'created_at', 'updated_at']


class LedgerEntrySerializer(serializers.ModelSerializer):
    customer_name = serializers.CharField(source='customer.name', read_only=True)
    customer_group_name = serializers.CharField(source='customer.customer_group.name', read_only=True)
    invoice_number = serializers.CharField(source='invoice.invoice_number', read_only=True)
    created_by_username = serializers.CharField(source='created_by.username', read_only=True)
    created_at = serializers.DateTimeField(required=False, allow_null=True)  # Allow custom dates

    class Meta:
        model = LedgerEntry
        fields = [
            'id', 'customer', 'customer_name', 'customer_group_name', 'invoice', 'invoice_number',
            'entry_type', 'payment_mode', 'cash_amount', 'upi_amount', 'amount', 'quantity', 'description', 'is_sent', 'created_by', 'created_by_username', 'created_at'
        ]

    def validate(self, attrs):
        instance = getattr(self, 'instance', None)
        payment_mode = attrs.get('payment_mode', getattr(instance, 'payment_mode', 'other'))
        amount = attrs.get('amount', getattr(instance, 'amount', None))
        cash_amount = attrs.get('cash_amount', getattr(instance, 'cash_amount', None))
        upi_amount = attrs.get('upi_amount', getattr(instance, 'upi_amount', None))

        if payment_mode == 'mixed':
            if cash_amount is None or upi_amount is None:
                raise serializers.ValidationError('For mixed payment mode, both cash_amount and upi_amount are required.')
            if Decimal(str(cash_amount)) < Decimal('0.00') or Decimal(str(upi_amount)) < Decimal('0.00'):
                raise serializers.ValidationError('cash_amount and upi_amount cannot be negative.')
            if amount is None:
                raise serializers.ValidationError('Amount is required for mixed payment mode.')
            split_total = Decimal(str(cash_amount)) + Decimal(str(upi_amount))
            if split_total != Decimal(str(amount)):
                raise serializers.ValidationError('For mixed payment mode, cash_amount + upi_amount must match amount.')
        else:
            # Keep non-mixed entries clean; split values should not persist accidentally.
            attrs['cash_amount'] = None
            attrs['upi_amount'] = None

        return attrs


class PersonalCustomerSerializer(serializers.ModelSerializer):
    class Meta:
        model = PersonalCustomer
        fields = [
            'id', 'name', 'phone', 'email', 'address',
            'credit_balance', 'is_active', 'created_at', 'updated_at'
        ]


class PersonalLedgerEntrySerializer(serializers.ModelSerializer):
    customer_name = serializers.CharField(source='customer.name', read_only=True)
    created_by_username = serializers.CharField(source='created_by.username', read_only=True)
    created_at = serializers.DateTimeField(required=False, allow_null=True)  # Allow custom dates

    class Meta:
        model = PersonalLedgerEntry
        fields = [
            'id', 'customer', 'customer_name',
            'entry_type', 'amount', 'description', 'created_by', 'created_by_username', 'created_at'
        ]


class InternalCustomerSerializer(serializers.ModelSerializer):
    customer_group_name = serializers.CharField(source='customer_group.name', read_only=True, allow_null=True)

    class Meta:
        model = InternalCustomer
        fields = [
            'id', 'name', 'phone', 'email', 'address',
            'customer_group', 'customer_group_name',
            'credit_balance', 'is_active', 'created_at', 'updated_at'
        ]


class InternalLedgerEntrySerializer(serializers.ModelSerializer):
    customer_name = serializers.CharField(source='customer.name', read_only=True)
    created_by_username = serializers.CharField(source='created_by.username', read_only=True)
    created_at = serializers.DateTimeField(required=False, allow_null=True)  # Allow custom dates
    invoice = serializers.SerializerMethodField()
    invoice_number = serializers.SerializerMethodField()

    class Meta:
        model = InternalLedgerEntry
        fields = [
            'id', 'customer', 'customer_name', 'invoice', 'invoice_number',
            'entry_type', 'amount', 'description', 'created_by', 'created_by_username', 'created_at'
        ]

    def _invoice_ref(self, obj):
        return self.context.get('invoice_map', {}).get(obj.id, (None, None))

    def get_invoice(self, obj):
        invoice_id, _ = self._invoice_ref(obj)
        return invoice_id

    def get_invoice_number(self, obj):
        _, invoice_number = self._invoice_ref(obj)
        return invoice_number


class PaymentReminderSerializer(serializers.ModelSerializer):
    customer_name = serializers.CharField(source='customer.name', read_only=True)
    customer_group = serializers.IntegerField(source='customer.customer_group_id', read_only=True)
    customer_group_name = serializers.CharField(source='customer.customer_group.name', read_only=True, allow_null=True)
    settled_payment = TenantPrimaryKeyRelatedField(
        queryset=Payment.all_tenants.all(),
        required=False,
        allow_null=True,
    )
    settled_payment_amount = serializers.CharField(source='settled_payment.amount', read_only=True)
    settled_payment_method = serializers.CharField(source='settled_payment.payment_method', read_only=True)

    class Meta:
        model = PaymentReminder
        fields = [
            'id', 'customer', 'customer_name', 'customer_group', 'customer_group_name',
            'due_date', 'due_amount', 'is_settled', 'settled_at',
            'settled_payment', 'settled_payment_amount', 'settled_payment_method',
            'created_at', 'updated_at'
        ]
