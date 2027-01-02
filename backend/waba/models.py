from datetime import time
from django.db import models
from backend.core.models import TenantModel


def waba_invoice_upload(instance, filename):
    return (
        f'tenants/{instance.tenant_id}/waba/credit-invoices/'
        f'{filename}'
    )


class WABAGroup(TenantModel):
    """WhatsApp Business / Customer / Catalog broadcast group registry."""

    TAG_GENERAL = 'general'
    TAG_ATTENDANCE = 'attendance_checkin'
    TAG_STOCK = 'stock_update'
    TAG_INVOICE = 'credit_invoice'
    TAG_REMINDER = 'payment_reminder'
    TAG_MT_GROUP = 'mt_group'
    TAG_SALARY = 'salary'

    name = models.CharField(max_length=200)
    group_link = models.URLField(
        max_length=500,
        blank=True,
        default='',
        help_text='WhatsApp group invite link (https://chat.whatsapp.com/...)',
    )
    group_jid = models.CharField(
        max_length=160,
        blank=True,
        default='',
        db_index=True,
        help_text='Meta Cloud API group_id, OpenWA @g.us JID, or fallback WhatsApp phone',
    )
    tag = models.CharField(
        max_length=64,
        default=TAG_GENERAL,
        db_index=True,
        help_text='Primary routing tag: attendance_checkin, stock_update, credit_invoice, payment_reminder, mt_group, or custom',
    )
    extra_tags = models.JSONField(default=list, blank=True)
    description = models.TextField(blank=True, default='')
    auto_send_attendance = models.BooleanField(
        default=False,
        help_text='Automatically post attendance check-in/check-out alerts when linked MT employees punch in/out',
    )
    auto_post_stock_morning = models.BooleanField(
        default=False,
        help_text='Automatically post daily stock update for linked Categories & Brands at daily_stock_time',
    )
    daily_stock_time = models.TimeField(default=time(10, 0))
    last_stock_posted_date = models.DateField(null=True, blank=True)
    only_active_customers = models.BooleanField(
        default=True,
        help_text='Only send to active customers even when group links exist',
    )
    is_active = models.BooleanField(default=True, db_index=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'waba_groups'
        ordering = ['name', 'id']

    def __str__(self):
        return f'{self.name} [{self.tag}]'

    def all_tags_lower(self) -> set[str]:
        tags = {str(self.tag or '').strip().lower()}
        for item in self.extra_tags or []:
            val = str(item or '').strip().lower()
            if val:
                tags.add(val)
        return {t for t in tags if t}


class CustomerWABAGroup(TenantModel):
    """Many-to-many link between a Customer (= MT Employee) and a WABAGroup with per-link routing tag."""

    customer = models.ForeignKey(
        'parties.Customer',
        on_delete=models.CASCADE,
        related_name='waba_group_links',
    )
    waba_group = models.ForeignKey(
        WABAGroup,
        on_delete=models.CASCADE,
        related_name='customer_links',
    )
    tag = models.CharField(
        max_length=64,
        default=WABAGroup.TAG_GENERAL,
        db_index=True,
        help_text='Tag controlling what events post to this group for this customer (e.g. attendance_checkin, credit_invoice, payment_reminder)',
    )
    notify_on_checkin = models.BooleanField(default=False)
    notify_on_invoice = models.BooleanField(default=False)
    notify_on_reminder = models.BooleanField(default=False)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'customer_waba_groups'
        ordering = ['customer_id', 'waba_group_id']
        constraints = [
            models.UniqueConstraint(
                fields=['tenant', 'customer', 'waba_group', 'tag'],
                name='uniq_customer_waba_group_tag',
            )
        ]

    def __str__(self):
        return f'{self.customer_id} -> {self.waba_group.name} ({self.tag})'


class CreditInvoiceSnapshot(TenantModel):
    """One page of the exact 'Photo' PNG the Inventory Manager UI renders for a credit invoice.

    Uploaded by the browser (html2canvas) so WhatsApp always receives the same
    image users already trust. Never regenerated server-side. Multi-page invoices
    stay as separate pages, mirroring the Photo button.
    """

    invoice = models.ForeignKey(
        'credit.CreditInvoice',
        on_delete=models.CASCADE,
        related_name='waba_snapshots',
    )
    part_index = models.PositiveSmallIntegerField(default=1)
    part_count = models.PositiveSmallIntegerField(default=1)
    image = models.FileField(upload_to=waba_invoice_upload)
    size_bytes = models.PositiveIntegerField(default=0)
    updated_at = models.DateTimeField(auto_now=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'waba_credit_invoice_snapshots'
        ordering = ['invoice_id', 'part_index']
        constraints = [
            models.UniqueConstraint(
                fields=['tenant', 'invoice', 'part_index'],
                name='uniq_waba_snapshot_part',
            ),
        ]

    def read_bytes(self) -> bytes:
        self.image.open('rb')
        try:
            return self.image.read()
        finally:
            self.image.close()


class WABADispatchLog(TenantModel):
    """Audit log of automated WhatsApp group messages & invoice images dispatched via IntraFlow."""

    EVENT_CHECKIN = 'attendance_checkin'
    EVENT_CHECKOUT = 'attendance_checkout'
    EVENT_STOCK = 'stock_update'
    EVENT_REMINDER = 'payment_reminder'
    EVENT_INVOICE = 'credit_invoice_image'
    EVENT_LEDGER = 'credit_ledger_image'
    EVENT_POS_INVOICE = 'pos_invoice_image'
    EVENT_POS_PENDING = 'pos_pending_image'
    EVENT_REPAIR_UPDATE = 'repair_update'

    event_type = models.CharField(max_length=48, db_index=True)
    dedupe_key = models.CharField(max_length=160, blank=True, default='', db_index=True)
    waba_group = models.ForeignKey(
        WABAGroup,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='dispatch_logs',
    )
    customer = models.ForeignKey(
        'parties.Customer',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='waba_dispatch_logs',
    )
    employee = models.ForeignKey(
        'salary_book.Employee',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='waba_dispatch_logs',
    )
    credit_invoice = models.ForeignKey(
        'credit.CreditInvoice',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='waba_dispatch_logs',
    )
    payment_reminder = models.ForeignKey(
        'parties.PaymentReminder',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='waba_dispatch_logs',
    )
    recipient = models.CharField(max_length=255, blank=True, default='')
    message_text = models.TextField(blank=True, default='')
    has_image = models.BooleanField(default=False)
    status = models.CharField(max_length=32, default='queued', db_index=True)
    provider_response = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'waba_dispatch_logs'
        ordering = ['-created_at', '-id']
        constraints = [
            models.UniqueConstraint(
                fields=('tenant', 'dedupe_key'),
                condition=~models.Q(dedupe_key=''),
                name='uniq_waba_dispatch_tenant_key',
            ),
        ]

    def __str__(self):
        return f'{self.event_type} [{self.status}] @ {self.created_at}'


DEFAULT_MANISH_TRADERS_RULES = {
    'group_only_no_1to1': False,
    'no_auto_join_groups': True,
    'credit_invoice_target_tag': 'credit_invoice',
    'shop_boy_fallback_tag': 'mt_group',
    'pending_wholesale_only': True,
    'pending_wholesale_usernames': ['wholesale', 'wholesale1', 'wholesale2'],
    'pending_target_tag': 'mt_group',
    'credit_ledger_sync_enabled': True,
    'credit_ledger_sync_all_users': False,
    'credit_ledger_sync_usernames': [
        'wholesale',
        'wholesale1',
        'wholesale2',
        'counter1',
        'counter2',
        'manishtraders',
        'sunny',
    ],
    'credit_ledger_sync_start_date': '2026-12-23',
    'credit_ledger_sync_user_start_dates': {
        'counter1': '2026-12-24',
        'counter2': '2026-12-24',
        'manishtraders': '2026-12-24',
        'sunny': '2026-12-30',
    },
    'replacement_pos_enabled': True,
    'repair_direct_credit': True,
    'payment_ledger_caption': True,
    'nightly_job_time': '23:45',
    'nightly_auto_pending': True,
    'nightly_auto_ledger': False,
    'auto_send_ledger_on_entry': True,
    'attendance_master_group_name': 'MT ATTENDANCE',
    'attendance_salary_tag': 'salary',
    'ai_message_randomizer_enabled': False,
    'message_templates': {
        'attendance_checkin': (
            '✅ *Attendance Check-In — Manish Traders*\n'
            '👤 *{employee_name}* ({employee_code})\n'
            '📅 Date: {date}\n'
            '🕘 Checked In: *{time}*'
        ),
        'attendance_checkout': (
            '🏁 *Attendance Check-Out — Manish Traders*\n'
            '👤 *{employee_name}* ({employee_code})\n'
            '📅 Date: {date}\n'
            '🕒 Checked Out: *{time}*\n'
            '⏱️ Worked: {worked_hours} hrs'
        ),
        'repair_received': (
            'Hi *{customer_name}*,\n'
            'We have received your *{model_name}* for repair at Manish Traders.\n'
            '🎫 Ticket: *{barcode}*\n'
            '🧾 Invoice: #{invoice_number}\n'
            '🔧 Issue / Details: {description}\n'
            '💰 Booking Amount: Rs. {booking_amount}\n'
            '📅 Expected Delivery: {delivery_date}\n'
            'We will keep you updated as your repair progresses.'
        ),
        'repair_item_added': (
            'Hi *{customer_name}*,\n'
            'Update on your *{model_name}* repair (Ticket: *{barcode}*):\n'
            '🛠️ Status: *{status_label}*\n'
            '➕ Added: {added_items}\n'
            '💵 Updated Total: Rs. {total}'
        ),
        'repair_work_in_progress': (
            'Hi *{customer_name}*,\n'
            'Your *{model_name}* repair (Ticket: *{barcode}*) is now *{status_label}*.\n'
            '🧾 Invoice: #{invoice_number}\n'
            '💵 Total Amount: Rs. {total}'
        ),
        'repair_done': (
            'Hi *{customer_name}*,\n'
            'Your *{model_name}* repair (Ticket: *{barcode}*) is *{status_label}*!\n'
            '🧾 Invoice: #{invoice_number}\n'
            '💵 Total Amount: Rs. {total}\n'
            '✅ Your device is ready for pickup!'
        ),
        'repair_delivered': (
            'Hi *{customer_name}*,\n'
            'Your *{model_name}* repair (Ticket: *{barcode}*) has been *{status_label}*.\n'
            '🧾 Invoice: #{invoice_number}\n'
            '💵 Total Amount: Rs. {total}\n'
            '📅 Delivery Date: {delivery_date}\n'
            '🙏 Thank you for choosing Manish Traders!'
        ),
        'repair_not_repaired': (
            'Hi *{customer_name}*,\n'
            'Update on your *{model_name}* repair (Ticket: *{barcode}*): Status is *{status_label}*.\n'
            '🧾 Invoice: #{invoice_number}'
        ),
        'repair_cancelled': (
            'Hi *{customer_name}*,\n'
            'Your *{model_name}* repair (Ticket: *{barcode}*) has been *{status_label}*.\n'
            '🧾 Invoice: #{invoice_number}'
        ),
    },
    'custom_rules': [
        {
            'id': 'mt-wholesale-credit',
            'name': 'Main POS Credit → Bills Group',
            'trigger': 'pos_credit',
            'users': 'All POS users',
            'target_tag': 'credit_invoice',
            'quantity_only': False,
            'include_caption': False,
            'enabled': True,
        },
        {
            'id': 'mt-wholesale-pending',
            'name': 'Manual Pending Invoice Created → MT Group (All IDs)',
            'trigger': 'pos_pending',
            'users': 'All POS users (when invoice is created)',
            'target_tag': 'mt_group',
            'quantity_only': True,
            'include_caption': False,
            'enabled': True,
        },
        {
            'id': 'mt-replacement-pos',
            'name': 'Replacement POS (Pending → MT Group / Instant → Bills)',
            'trigger': 'replacement_pos',
            'users': 'All POS users',
            'target_tag': 'mt_group / credit_invoice',
            'quantity_only': False,
            'include_caption': False,
            'enabled': True,
        },
        {
            'id': 'mt-repair-credit',
            'name': 'Repairing Credit → Bills Group (No Pending)',
            'trigger': 'repair_credit',
            'users': 'All Repair users',
            'target_tag': 'credit_invoice',
            'quantity_only': False,
            'include_caption': False,
            'enabled': True,
        },
        {
            'id': 'mt-shop-boy',
            'name': 'Shop Boy (Ladka) Credit → MT Group',
            'trigger': 'shop_boy_credit',
            'users': 'Customers linked to mt_group',
            'target_tag': 'mt_group',
            'quantity_only': False,
            'include_caption': False,
            'enabled': True,
        },
        {
            'id': 'mt-payment-ledger',
            'name': 'Payments "Send to bills group" → Ledger + Last 5 Txns',
            'trigger': 'payment_send_ledger',
            'users': 'Accounts / Admin',
            'target_tag': 'credit_invoice',
            'quantity_only': False,
            'include_caption': True,
            'enabled': True,
        },
        {
            'id': 'mt-nightly-2345',
            'name': '11:45 PM Auto-Pending & Auto-Ledger',
            'trigger': 'nightly_2345',
            'users': 'wholesale, wholesale1, wholesale2',
            'target_tag': 'mt_group + credit_invoice',
            'quantity_only': True,
            'include_caption': True,
            'enabled': True,
        },
        {
            'id': 'mt-attendance',
            'name': 'Staff Attendance → MT ATTENDANCE + Salary Group',
            'trigger': 'attendance_checkin_out',
            'users': 'Active MT Employees',
            'target_tag': 'attendance_checkin + salary',
            'quantity_only': False,
            'include_caption': True,
            'enabled': True,
        },
    ],
}


class WABAConfig(TenantModel):
    """Tenant-level WhatsApp (WABA) routing & automation rules configuration."""

    tenant_name = models.CharField(max_length=120, default='Manish Traders')
    is_enabled = models.BooleanField(default=True)
    rules = models.JSONField(default=dict, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'waba_config'
        constraints = [
            models.UniqueConstraint(
                fields=('tenant',),
                name='uniq_waba_config_tenant',
            ),
            models.UniqueConstraint(
                fields=('tenant', 'tenant_name'),
                name='uniq_waba_config_tenant_name',
            ),
        ]

    def __str__(self):
        return f'WABA Config ({self.tenant_name})'

    @classmethod
    def get_manish_traders_config(cls) -> 'WABAConfig':
        obj, created = cls.objects.get_or_create(
            tenant_name='Manish Traders',
            defaults={'is_enabled': True, 'rules': DEFAULT_MANISH_TRADERS_RULES},
        )
        if not created and not obj.rules:
            obj.rules = DEFAULT_MANISH_TRADERS_RULES
            obj.save(update_fields=['rules', 'updated_at'])
        return obj
