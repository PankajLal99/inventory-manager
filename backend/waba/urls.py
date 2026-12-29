from django.urls import path
from . import views

urlpatterns = [
    path('groups/', views.waba_group_list_create, name='waba-group-list-create'),
    path('groups/<int:pk>/', views.waba_group_detail, name='waba-group-detail'),
    path('groups/<int:pk>/check-membership/', views.waba_group_check_membership_view, name='waba-group-check-membership'),
    path('customer-groups/', views.customer_waba_group_links, name='waba-customer-groups'),
    path('catalog-links/', views.link_catalog_to_waba_group, name='waba-catalog-links'),
    path('sync-mt-employees/', views.sync_mt_employees_view, name='waba-sync-mt-employees'),
    path('attendance/notify/', views.notify_attendance_checkin_view, name='waba-attendance-notify'),
    path('stock-updates/dispatch/', views.stock_updates_dispatch_view, name='waba-stock-updates-dispatch'),
    path('payment-reminders/', views.waba_payment_reminders_view, name='waba-payment-reminders'),
    path('payment-reminders/<int:reminder_id>/send/', views.waba_payment_reminder_send_view, name='waba-payment-reminder-send'),
    path('credit-invoices/<int:invoice_id>/photo/', views.credit_invoice_photo_view, name='waba-credit-invoice-photo'),
    path('credit-invoices/<int:invoice_id>/image/', views.credit_invoice_image_view, name='waba-credit-invoice-image'),
    path('credit-invoices/<int:invoice_id>/send-to-group/', views.credit_invoice_send_to_group_view, name='waba-credit-invoice-send'),
    path('credit-ledger/<int:customer_id>/photo/', views.credit_ledger_photo_view, name='waba-credit-ledger-photo'),
    path('invoices/<int:invoice_id>/photo/', views.pos_invoice_photo_view, name='waba-pos-invoice-photo'),
    path('invoices/<int:invoice_id>/auto-dispatch/', views.pos_invoice_auto_dispatch_view, name='waba-pos-invoice-auto-dispatch'),
    path('invoice-delivery-report/', views.invoice_delivery_report_view, name='waba-invoice-delivery-report'),
    path('payments/send-to-bills-group/', views.payment_send_ledger_to_bills_group_view, name='waba-payment-send-ledger'),
    path('config/', views.waba_config_view, name='waba-config'),
    path('intraflow-connection/', views.intraflow_connection_view, name='waba-intraflow-connection'),
    path('openwa/send/', views.openwa_send_view, name='waba-openwa-send'),
    path('logs/', views.waba_dispatch_logs_view, name='waba-dispatch-logs'),
]
