from django.contrib import admin
from .models import CustomerWABAGroup, WABADispatchLog, WABAGroup


@admin.register(WABAGroup)
class WABAGroupAdmin(admin.ModelAdmin):
    list_display = ('id', 'name', 'tag', 'group_jid', 'auto_send_attendance', 'auto_post_stock_morning', 'only_active_customers', 'is_active')
    list_filter = ('tag', 'auto_send_attendance', 'auto_post_stock_morning', 'only_active_customers', 'is_active')
    search_fields = ('name', 'group_link', 'group_jid', 'tag')


@admin.register(CustomerWABAGroup)
class CustomerWABAGroupAdmin(admin.ModelAdmin):
    list_display = ('id', 'customer', 'waba_group', 'tag', 'notify_on_checkin', 'notify_on_invoice', 'notify_on_reminder', 'is_active')
    list_filter = ('tag', 'notify_on_checkin', 'notify_on_invoice', 'notify_on_reminder', 'is_active')
    search_fields = ('customer__name', 'waba_group__name', 'tag')


@admin.register(WABADispatchLog)
class WABADispatchLogAdmin(admin.ModelAdmin):
    list_display = ('id', 'event_type', 'waba_group', 'customer', 'employee', 'has_image', 'status', 'created_at')
    list_filter = ('event_type', 'status', 'has_image')
    search_fields = ('recipient', 'message_text', 'dedupe_key')
