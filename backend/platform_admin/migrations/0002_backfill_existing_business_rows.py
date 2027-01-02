from django.db import migrations


TENANT_OWNED_MODELS = (
    ("core", "Setting"),
    ("core", "CustomNavLink"),
    ("core", "AuditLog"),
    ("locations", "Store"),
    ("locations", "Warehouse"),
    ("catalog", "Category"),
    ("catalog", "Brand"),
    ("catalog", "TaxRate"),
    ("catalog", "Product"),
    ("catalog", "ProductVariant"),
    ("catalog", "Barcode"),
    ("catalog", "ProductComponent"),
    ("catalog", "BarcodeLabel"),
    ("catalog", "DefectiveProductMoveOut"),
    ("catalog", "DefectiveProductItem"),
    ("inventory", "Stock"),
    ("inventory", "StockBatch"),
    ("inventory", "StockAdjustment"),
    ("inventory", "StockTransfer"),
    ("inventory", "StockTransferItem"),
    ("parties", "CustomerGroup"),
    ("parties", "Customer"),
    ("parties", "PaymentReminder"),
    ("parties", "Supplier"),
    ("parties", "LedgerEntry"),
    ("parties", "PersonalCustomer"),
    ("parties", "PersonalLedgerEntry"),
    ("parties", "InternalCustomer"),
    ("parties", "InternalLedgerEntry"),
    ("purchasing", "Purchase"),
    ("purchasing", "PurchaseItem"),
    ("purchasing", "PurchaseStockMovement"),
    ("pricing", "PriceList"),
    ("pricing", "PriceListItem"),
    ("pricing", "BulkPriceUpdateLog"),
    ("pricing", "Promotion"),
    ("pos", "POSSession"),
    ("pos", "Cart"),
    ("pos", "CartItem"),
    ("pos", "ReplacementCart"),
    ("pos", "ReplacementCartItem"),
    ("pos", "Invoice"),
    ("pos", "InvoiceTag"),
    ("pos", "Repair"),
    ("pos", "InvoiceItem"),
    ("pos", "Payment"),
    ("pos", "Return"),
    ("pos", "ReturnItem"),
    ("pos", "CreditNote"),
    ("pos", "Exchange"),
    ("pos", "Expenses"),
    ("credit", "CreditCustomer"),
    ("credit", "CreditCollectionEvent"),
    ("credit", "CreditProduct"),
    ("credit", "CreditCart"),
    ("credit", "CreditCartItem"),
    ("credit", "CreditInvoice"),
    ("credit", "CreditInvoiceItem"),
    ("credit", "CreditReturn"),
    ("credit", "CreditReturnItem"),
    ("credit", "CreditPayment"),
    ("credit", "CreditLedgerEntry"),
    ("salary_book", "SalaryBookSettings"),
    ("salary_book", "Employee"),
    ("salary_book", "EmployeeAttendanceRule"),
    ("salary_book", "LeaveRecord"),
    ("salary_book", "Attendance"),
    ("salary_book", "SalaryAdvance"),
    ("salary_book", "SalaryRecord"),
    ("salary_book", "SalaryPayment"),
    ("salary_book", "ShopHoliday"),
    ("attendance", "Device"),
    ("attendance", "DeviceUserMapping"),
    ("attendance", "AttendanceEvent"),
    ("attendance", "DeviceCommand"),
    ("waba", "WABAGroup"),
    ("waba", "CustomerWABAGroup"),
    ("waba", "CreditInvoiceSnapshot"),
    ("waba", "WABADispatchLog"),
    ("waba", "WABAConfig"),
)


def backfill_manish_traders(apps, schema_editor):
    Tenant = apps.get_model("platform_admin", "Tenant")
    tenant, _ = Tenant.objects.get_or_create(
        slug="manish-traders",
        defaults={
            "name": "Manish Traders",
            "short_code": "MT",
            "is_active": True,
            "currency": "INR",
            "timezone": "Asia/Kolkata",
        },
    )
    for app_label, model_name in TENANT_OWNED_MODELS:
        model = apps.get_model(app_label, model_name)
        model._base_manager.filter(tenant__isnull=True).update(tenant=tenant)
        stranded = model._base_manager.filter(tenant__isnull=True).count()
        if stranded:
            raise RuntimeError(f"{app_label}.{model_name} has {stranded} tenant-less rows")


class Migration(migrations.Migration):
    atomic = True

    dependencies = [
        ("platform_admin", "0001_initial"),
        ("core", "0006_auditlog_tenant_customnavlink_tenant_setting_tenant"),
        ("locations", "0004_store_tenant_warehouse_tenant"),
        ("catalog", "0023_barcode_tenant_barcodelabel_tenant_brand_tenant_and_more"),
        ("inventory", "0007_stock_tenant_stockadjustment_tenant_and_more"),
        ("parties", "0022_customer_tenant_customergroup_tenant_and_more"),
        ("purchasing", "0012_purchase_tenant_purchaseitem_tenant_and_more"),
        ("pricing", "0003_bulkpriceupdatelog_tenant_pricelist_tenant_and_more"),
        ("pos", "0043_cart_tenant_cartitem_tenant_creditnote_tenant_and_more"),
        ("credit", "0012_creditcart_tenant_creditcartitem_tenant_and_more"),
        ("salary_book", "0021_attendance_tenant_employee_tenant_and_more"),
        ("attendance", "0005_attendanceevent_tenant_device_tenant_and_more"),
        ("waba", "0005_creditinvoicesnapshot_tenant_and_more"),
    ]

    operations = [
        migrations.RunPython(
            backfill_manish_traders,
            migrations.RunPython.noop,
        ),
    ]
