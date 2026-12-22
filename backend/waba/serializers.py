import re
from rest_framework import serializers
from .models import CustomerWABAGroup, WABADispatchLog, WABAGroup


class WABAGroupSerializer(serializers.ModelSerializer):
    category_ids = serializers.PrimaryKeyRelatedField(
        source='categories',
        many=True,
        read_only=True,
    )
    category_names = serializers.SerializerMethodField()
    brand_ids = serializers.PrimaryKeyRelatedField(
        source='brands',
        many=True,
        read_only=True,
    )
    brand_names = serializers.SerializerMethodField()
    customers_count = serializers.SerializerMethodField()

    class Meta:
        model = WABAGroup
        fields = [
            'id',
            'name',
            'group_link',
            'group_jid',
            'tag',
            'extra_tags',
            'description',
            'auto_send_attendance',
            'auto_post_stock_morning',
            'daily_stock_time',
            'last_stock_posted_date',
            'only_active_customers',
            'is_active',
            'category_ids',
            'category_names',
            'brand_ids',
            'brand_names',
            'customers_count',
            'created_at',
            'updated_at',
        ]
        read_only_fields = ['id', 'last_stock_posted_date', 'created_at', 'updated_at']

    def get_category_names(self, obj):
        return list(obj.categories.values_list('name', flat=True))

    def get_brand_names(self, obj):
        return list(obj.brands.values_list('name', flat=True))

    def get_customers_count(self, obj):
        return obj.customer_links.filter(is_active=True).count()

    def to_internal_value(self, data):
        if isinstance(data, dict) and data.get('group_link'):
            raw_link = str(data['group_link']).strip()
            m = re.search(r'(?:https?://)?chat\.whatsapp\.com/([A-Za-z0-9_-]+(?:\?[^\s]*)?)', raw_link, re.IGNORECASE)
            if m:
                path = m.group(1).rstrip('.,;!?')
                data = {**data, 'group_link': f'https://chat.whatsapp.com/{path}'}
            elif re.match(r'^[A-Za-z0-9_-]{15,32}$', raw_link):
                data = {**data, 'group_link': f'https://chat.whatsapp.com/{raw_link}'}
            elif raw_link and not re.match(r'^https?://', raw_link, re.IGNORECASE) and '.' in raw_link:
                data = {**data, 'group_link': f'https://{raw_link}'}
        return super().to_internal_value(data)

    def validate(self, attrs):
        qs = WABAGroup.objects.filter(is_active=True)
        if self.instance is not None:
            qs = qs.exclude(pk=self.instance.pk)

        jid = str(attrs.get('group_jid', getattr(self.instance, 'group_jid', '')) or '').strip()
        if jid:
            dup_jid = qs.filter(group_jid=jid).first()
            if dup_jid:
                raise serializers.ValidationError({'group_jid': f'Already assigned to group "{dup_jid.name}".'})

        link = str(attrs.get('group_link', getattr(self.instance, 'group_link', '')) or '').strip()
        if link:
            m = re.search(r'chat\.whatsapp\.com/([A-Za-z0-9]+)', link)
            code = m.group(1) if m else link
            dup_link = qs.filter(group_link__icontains=code).first()
            if dup_link:
                raise serializers.ValidationError({'group_link': f'Invite link already assigned to group "{dup_link.name}".'})

        return attrs


class CustomerWABAGroupSerializer(serializers.ModelSerializer):
    customer_name = serializers.CharField(source='customer.name', read_only=True)
    waba_group_name = serializers.CharField(source='waba_group.name', read_only=True)
    group_link = serializers.CharField(source='waba_group.group_link', read_only=True)
    group_jid = serializers.CharField(source='waba_group.group_jid', read_only=True)
    group_primary_tag = serializers.CharField(source='waba_group.tag', read_only=True)

    class Meta:
        model = CustomerWABAGroup
        fields = [
            'id',
            'customer',
            'customer_name',
            'waba_group',
            'waba_group_name',
            'group_link',
            'group_jid',
            'group_primary_tag',
            'tag',
            'notify_on_checkin',
            'notify_on_invoice',
            'notify_on_reminder',
            'is_active',
            'created_at',
            'updated_at',
        ]
        read_only_fields = ['id', 'created_at', 'updated_at']


class WABADispatchLogSerializer(serializers.ModelSerializer):
    waba_group_name = serializers.CharField(source='waba_group.name', read_only=True, allow_null=True)
    customer_name = serializers.CharField(source='customer.name', read_only=True, allow_null=True)
    employee_name = serializers.CharField(source='employee.name', read_only=True, allow_null=True)
    invoice_number = serializers.CharField(source='credit_invoice.invoice_number', read_only=True, allow_null=True)

    class Meta:
        model = WABADispatchLog
        fields = [
            'id',
            'event_type',
            'dedupe_key',
            'waba_group',
            'waba_group_name',
            'customer',
            'customer_name',
            'employee',
            'employee_name',
            'credit_invoice',
            'invoice_number',
            'payment_reminder',
            'recipient',
            'message_text',
            'has_image',
            'status',
            'provider_response',
            'created_at',
        ]
