"""
Comprehensive test suite for Reports module
Tests: Sales Summary, Top Products, Inventory Summary, Revenue, Customers, Stock Ordering
"""
from django.test import TestCase
from rest_framework import status
from datetime import timedelta
from django.utils import timezone
from decimal import Decimal
from django.core.cache import cache
from backend.core.test_utils import TestDataFactory, AuthenticatedAPIClient
from backend.pos.models import Expenses, Payment, InvoiceItem, Repair
from backend.catalog.models import DefectiveProductMoveOut


class ReportsTests(TestCase):
    """Test report endpoints"""
    
    def setUp(self):
        cache.clear()
        self.user = TestDataFactory.create_user()
        self.client = AuthenticatedAPIClient()
        self.client.authenticate_user(self.user)
        self.store = TestDataFactory.create_store()
        self.customer = TestDataFactory.create_customer()
    
    def test_sales_summary(self):
        """Test sales summary report"""
        response = self.client.get('/api/v1/reports/sales-summary/')
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertIsInstance(response.data, dict)
    
    def test_sales_summary_with_date_range(self):
        """Test sales summary with date range"""
        response = self.client.get('/api/v1/reports/sales-summary/?date_from=2024-01-01&date_to=2024-12-31')
        self.assertEqual(response.status_code, status.HTTP_200_OK)
    
    def test_top_products(self):
        """Test top products report"""
        response = self.client.get('/api/v1/reports/top-products/')
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertIsInstance(response.data, (list, dict))
    
    def test_inventory_summary(self):
        """Test inventory summary report"""
        response = self.client.get('/api/v1/reports/inventory-summary/')
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertIsInstance(response.data, dict)
    
    def test_revenue_report(self):
        """Test revenue report"""
        response = self.client.get('/api/v1/reports/revenue/')
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertIsInstance(response.data, dict)
    
    def test_customer_summary(self):
        """Test customer summary report"""
        response = self.client.get('/api/v1/reports/customers/')
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertIsInstance(response.data, (list, dict))
    
    def test_stock_ordering_report(self):
        """Test stock ordering report"""
        response = self.client.get('/api/v1/reports/stock-ordering/')
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertIsInstance(response.data, (list, dict))
        self.assertIn('out_of_stock', response.data)
        self.assertIn('low_stock', response.data)

    def test_stock_ordering_report_counts_only(self):
        """Lightweight counts payload for notification badge"""
        response = self.client.get('/api/v1/reports/stock-ordering/?counts_only=1')
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertIn('out_of_stock_count', response.data)
        self.assertIn('low_stock_count', response.data)
        self.assertIn('total_count', response.data)
        self.assertEqual(
            response.data['total_count'],
            response.data['out_of_stock_count'] + response.data['low_stock_count'],
        )

    def test_stock_ordering_includes_never_purchased_products(self):
        """Never-purchased products have qty 0 and must appear as sold out."""
        never_purchased = TestDataFactory.create_product(name='Never Purchased Widget')
        in_stock = TestDataFactory.create_product(name='Purchased In Stock')
        purchase = TestDataFactory.create_purchase(user=self.user, status='finalized')
        purchase_item = TestDataFactory.create_purchase_item(
            purchase=purchase,
            product=in_stock,
        )
        barcode = TestDataFactory.create_barcode(
            product=in_stock,
            tag='new',
            purchase_item=purchase_item,
        )
        barcode.purchase = purchase
        barcode.save(update_fields=['purchase'])

        inactive = TestDataFactory.create_product(name='Inactive Never Purchased')
        inactive.is_active = False
        inactive.save(update_fields=['is_active'])

        untracked = TestDataFactory.create_product(
            name='Custom Untracked',
            track_inventory=False,
        )

        response = self.client.get('/api/v1/reports/stock-ordering/?refresh=1')
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        out_ids = [row['product__id'] for row in response.data['out_of_stock']]
        self.assertIn(never_purchased.id, out_ids)
        self.assertNotIn(in_stock.id, out_ids)
        self.assertNotIn(inactive.id, out_ids)
        self.assertNotIn(untracked.id, out_ids)

        never_row = next(
            row for row in response.data['out_of_stock'] if row['product__id'] == never_purchased.id
        )
        self.assertEqual(never_row['available_quantity'], 0)
        self.assertEqual(never_row['supplier__name'], 'N/A')

        counts = self.client.get('/api/v1/reports/stock-ordering/?counts_only=1&refresh=1')
        self.assertEqual(counts.status_code, status.HTTP_200_OK)
        self.assertGreaterEqual(counts.data['out_of_stock_count'], 1)
        self.assertEqual(
            counts.data['out_of_stock_count'],
            len(response.data['out_of_stock']),
        )

    def test_dashboard_kpis_invoice_totals_cash_upi_expenses_inhand(self):
        """Dashboard sums Invoice.total for cash/upi types, expenses, and inhand = cash - expenses."""
        cash_inv = TestDataFactory.create_invoice(
            user=self.user,
            customer=self.customer,
            store=self.store,
            invoice_type='cash',
            status='paid',
        )
        cash_inv.total = Decimal('100.00')
        cash_inv.save(update_fields=['total'])

        upi_inv = TestDataFactory.create_invoice(
            user=self.user,
            customer=self.customer,
            store=self.store,
            invoice_type='upi',
            status='paid',
        )
        upi_inv.total = Decimal('40.00')
        upi_inv.save(update_fields=['total'])

        Expenses.objects.create(
            expense_date=timezone.now().date(),
            expense_type='rent',
            payment_choices_type='CASH',
            expense_amount=20.0,
            created_by=self.user,
            last_updated_by=self.user,
        )

        response = self.client.get('/api/v1/reports/dashboard-kpis/')
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        kpis = response.data['kpis']

        self.assertEqual(kpis['total_cash'], 100.0)
        self.assertEqual(kpis['total_upi'], 40.0)
        self.assertEqual(kpis['total_credit'], 0.0)
        self.assertEqual(kpis['cash_from_mixed'], 0.0)
        self.assertEqual(kpis['upi_from_mixed'], 0.0)
        self.assertEqual(kpis['total_expenses'], 20.0)
        self.assertEqual(kpis['total_inhand'], 80.0)
        self.assertEqual(kpis['total_payments'], 0.0)
        self.assertEqual(response.data['payments_by_method'], [])
        self.assertEqual(kpis['pending_invoice_purchase_total'], 0.0)
        self.assertEqual(response.data['pending_purchase_by_store'], [])
        self.assertIn('total_pending', kpis)
        self.assertEqual(kpis['total_pending'], 0.0)
        self.assertEqual(response.data.get('total_pending_by_store'), [])
        self.assertIn('total_pending_yet_to_finalize_purchase', kpis)
        self.assertEqual(kpis['total_pending_yet_to_finalize_purchase'], 0.0)
        self.assertIn('pending_invoice_purchase_yet_to_finalize_total', kpis)
        self.assertEqual(kpis['pending_invoice_purchase_yet_to_finalize_total'], 0.0)
        self.assertEqual(response.data.get('total_pending_yet_to_finalize_by_store'), [])
        self.assertEqual(response.data.get('pending_purchase_yet_to_finalize_by_store'), [])
        self.assertIn('counter_profit', kpis)
        self.assertIn('repair_profit', kpis)
        self.assertIn('overall_profit', kpis)
        self.assertEqual(kpis['counter_profit'], kpis['overall_profit'] - kpis['repair_profit'])
        self.assertIn('stock_value', kpis)
        self.assertIn('defective_move_out_net_loss', kpis)
        self.assertIn('defective_move_out_net_period', kpis)

        self.assertIsInstance(response.data.get('counter_profit_by_store'), list)
        self.assertIsInstance(response.data.get('counter_profit_by_invoice_type'), list)
        cp = float(kpis['counter_profit'])
        sum_by_store = sum(float(r['amount']) for r in response.data['counter_profit_by_store'])
        sum_by_type = sum(float(r['profit']) for r in response.data['counter_profit_by_invoice_type'])
        self.assertAlmostEqual(sum_by_store, cp, places=5)
        self.assertAlmostEqual(sum_by_type, cp, places=5)

        self.assertEqual(len(response.data['cash_by_store']), 1)
        self.assertEqual(response.data['cash_by_store'][0]['amount'], 100.0)
        self.assertEqual(response.data['cash_by_store'][0]['from_invoice_cash'], 100.0)
        self.assertEqual(response.data['cash_by_store'][0]['from_mixed_cash'], 0.0)
        self.assertEqual(len(response.data['upi_by_store']), 1)
        self.assertEqual(response.data['upi_by_store'][0]['amount'], 40.0)
        self.assertEqual(response.data['upi_by_store'][0]['from_invoice_upi'], 40.0)
        self.assertEqual(response.data['upi_by_store'][0]['from_mixed_upi'], 0.0)
        self.assertEqual(response.data['credit_by_store'], [])

    def test_dashboard_kpis_total_pending_draft_and_invoice_type_pending(self):
        """total_pending sums Invoice.total for status=draft, invoice_type=pending, by store."""
        product = TestDataFactory.create_product()
        draft_pending = TestDataFactory.create_invoice(
            user=self.user,
            customer=self.customer,
            store=self.store,
            invoice_type='pending',
            status='draft',
        )
        InvoiceItem.objects.create(
            invoice=draft_pending,
            product=product,
            quantity=Decimal('1'),
            unit_price=Decimal('180.00'),
            line_total=Decimal('180.00'),
            purchase_price=Decimal('55.00'),
        )
        draft_pending.total = Decimal('180.00')
        draft_pending.save(update_fields=['total'])

        response = self.client.get('/api/v1/reports/dashboard-kpis/')
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data['kpis']['total_pending'], 180.0)
        self.assertEqual(response.data['kpis']['total_pending_yet_to_finalize_purchase'], 55.0)
        rows = response.data.get('total_pending_by_store') or []
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]['amount'], 180.0)
        self.assertEqual(rows[0]['store_id'], self.store.id)
        ytf = response.data.get('total_pending_yet_to_finalize_by_store') or []
        self.assertEqual(len(ytf), 1)
        self.assertEqual(ytf[0]['amount'], 55.0)

    def test_dashboard_kpis_excludes_void_and_draft_invoices(self):
        """Void and draft invoices are excluded from cash/upi totals."""
        paid = TestDataFactory.create_invoice(
            user=self.user,
            customer=self.customer,
            store=self.store,
            invoice_type='cash',
            status='paid',
        )
        paid.total = Decimal('50.00')
        paid.save(update_fields=['total'])

        void_inv = TestDataFactory.create_invoice(
            user=self.user,
            customer=self.customer,
            store=self.store,
            invoice_type='cash',
            status='void',
        )
        void_inv.total = Decimal('999.00')
        void_inv.save(update_fields=['total'])

        draft_inv = TestDataFactory.create_invoice(
            user=self.user,
            customer=self.customer,
            store=self.store,
            invoice_type='cash',
            status='draft',
        )
        draft_inv.total = Decimal('888.00')
        draft_inv.save(update_fields=['total'])

        response = self.client.get('/api/v1/reports/dashboard-kpis/')
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data['kpis']['total_cash'], 50.0)

    def test_dashboard_kpis_mixed_invoice_splits_via_payments(self):
        """Mixed invoices contribute cash/UPI totals from Payment rows, not Invoice.total alone."""
        mixed = TestDataFactory.create_invoice(
            user=self.user,
            customer=self.customer,
            store=self.store,
            invoice_type='mixed',
            status='paid',
        )
        mixed.total = Decimal('100.00')
        mixed.save(update_fields=['total'])
        Payment.objects.create(
            invoice=mixed, payment_method='cash', amount=Decimal('65.00'), created_by=self.user
        )
        Payment.objects.create(
            invoice=mixed, payment_method='upi', amount=Decimal('35.00'), created_by=self.user
        )

        response = self.client.get('/api/v1/reports/dashboard-kpis/')
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        kpis = response.data['kpis']
        self.assertEqual(kpis['total_cash'], 65.0)
        self.assertEqual(kpis['total_upi'], 35.0)
        self.assertEqual(kpis['cash_from_mixed'], 65.0)
        self.assertEqual(kpis['upi_from_mixed'], 35.0)
        self.assertEqual(kpis['cash_from_invoice_type_cash'], 0.0)
        self.assertEqual(kpis['upi_from_invoice_type_upi'], 0.0)

        row = response.data['cash_by_store'][0]
        self.assertEqual(row['from_mixed_cash'], 65.0)
        self.assertEqual(row['from_invoice_cash'], 0.0)
        row_u = response.data['upi_by_store'][0]
        self.assertEqual(row_u['from_mixed_upi'], 35.0)
        self.assertEqual(row_u['from_invoice_upi'], 0.0)

        self.assertEqual(kpis['total_payments'], 100.0)
        pm = {r['payment_method']: r['amount'] for r in response.data['payments_by_method']}
        self.assertEqual(pm.get('cash'), 65.0)
        self.assertEqual(pm.get('upi'), 35.0)

    def test_dashboard_kpis_payments_exclude_void_invoice(self):
        """POS Payment rows on void invoices do not count toward dashboard payment totals."""
        void_inv = TestDataFactory.create_invoice(
            user=self.user,
            customer=self.customer,
            store=self.store,
            invoice_type='cash',
            status='void',
        )
        void_inv.total = Decimal('999.00')
        void_inv.save(update_fields=['total'])
        Payment.objects.create(
            invoice=void_inv, payment_method='cash', amount=Decimal('999.00'), created_by=self.user
        )

        paid_inv = TestDataFactory.create_invoice(
            user=self.user,
            customer=self.customer,
            store=self.store,
            invoice_type='cash',
            status='paid',
        )
        paid_inv.total = Decimal('10.00')
        paid_inv.save(update_fields=['total'])
        Payment.objects.create(
            invoice=paid_inv, payment_method='cash', amount=Decimal('10.00'), created_by=self.user
        )

        response = self.client.get('/api/v1/reports/dashboard-kpis/')
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data['kpis']['total_payments'], 10.0)
        self.assertEqual(len(response.data['payments_by_method']), 1)
        self.assertEqual(response.data['payments_by_method'][0]['payment_method'], 'cash')
        self.assertEqual(response.data['payments_by_method'][0]['amount'], 10.0)

    def test_dashboard_kpis_credit_by_store(self):
        """Credit invoice type sums Invoice.total by store."""
        cred = TestDataFactory.create_invoice(
            user=self.user,
            customer=self.customer,
            store=self.store,
            invoice_type='credit',
            status='credit',
        )
        cred.total = Decimal('250.00')
        cred.save(update_fields=['total'])

        response = self.client.get('/api/v1/reports/dashboard-kpis/')
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data['kpis']['total_credit'], 250.0)
        self.assertEqual(len(response.data['credit_by_store']), 1)
        self.assertEqual(response.data['credit_by_store'][0]['amount'], 250.0)

    def test_dashboard_kpis_online_repair_uses_delivery_date_for_older_invoice(self):
        """Repair UPI totals include old invoices when delivered and delivery_date falls in selected range."""
        repair_store = TestDataFactory.create_store()
        repair_store.shop_type = 'repair'
        repair_store.save(update_fields=['shop_type'])

        inv = TestDataFactory.create_invoice(
            user=self.user,
            customer=self.customer,
            store=repair_store,
            invoice_type='upi',
            status='paid',
        )
        inv.total = Decimal('1100.00')
        inv.created_at = timezone.now() - timedelta(days=7)
        inv.save(update_fields=['total', 'created_at'])
        Repair.objects.create(
            invoice=inv,
            model_name='Phone X',
            description='Screen change',
            barcode=f'REP-{timezone.now().strftime("%H%M%S%f")}',
            delivery_date=timezone.now().date(),
            status='delivered',
        )

        today = timezone.now().date().isoformat()
        response = self.client.get(f'/api/v1/reports/dashboard-kpis/?date_from={today}&date_to={today}')
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data['kpis']['online_breakdown']['repair'], 1100.0)

    def test_dashboard_kpis_mixed_repair_uses_delivery_date_for_older_invoice(self):
        """Mixed repair payments include old invoices when delivered and delivery_date falls in selected range."""
        repair_store = TestDataFactory.create_store()
        repair_store.shop_type = 'repair'
        repair_store.save(update_fields=['shop_type'])

        inv = TestDataFactory.create_invoice(
            user=self.user,
            customer=self.customer,
            store=repair_store,
            invoice_type='mixed',
            status='paid',
        )
        inv.total = Decimal('900.00')
        inv.created_at = timezone.now() - timedelta(days=9)
        inv.save(update_fields=['total', 'created_at'])
        Repair.objects.create(
            invoice=inv,
            model_name='Phone Y',
            description='Battery + speaker',
            barcode=f'REP-MIX-{timezone.now().strftime("%H%M%S%f")}',
            delivery_date=timezone.now().date(),
            status='delivered',
        )
        Payment.objects.create(
            invoice=inv,
            payment_method='cash',
            amount=Decimal('300.00'),
            created_by=self.user,
        )
        Payment.objects.create(
            invoice=inv,
            payment_method='upi',
            amount=Decimal('600.00'),
            created_by=self.user,
        )

        today = timezone.now().date().isoformat()
        response = self.client.get(f'/api/v1/reports/dashboard-kpis/?date_from={today}&date_to={today}')
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data['kpis']['cash_breakdown']['mix_cash'], 300.0)
        self.assertEqual(response.data['kpis']['online_breakdown']['mix_upi'], 600.0)

    def test_dashboard_kpis_repair_cash_upi_excludes_until_delivered(self):
        """Repair cash/UPI dashboard totals exclude jobs still in Done (not yet delivered)."""
        repair_store = TestDataFactory.create_store()
        repair_store.shop_type = 'repair'
        repair_store.save(update_fields=['shop_type'])

        inv = TestDataFactory.create_invoice(
            user=self.user,
            customer=self.customer,
            store=repair_store,
            invoice_type='upi',
            status='paid',
        )
        inv.total = Decimal('500.00')
        inv.created_at = timezone.now() - timedelta(days=5)
        inv.save(update_fields=['total', 'created_at'])
        Repair.objects.create(
            invoice=inv,
            model_name='Phone Z',
            description='WIP',
            barcode=f'REP-WIP-{timezone.now().strftime("%H%M%S%f")}',
            delivery_date=timezone.now().date(),
            status='done',
        )

        today = timezone.now().date().isoformat()
        response = self.client.get(f'/api/v1/reports/dashboard-kpis/?date_from={today}&date_to={today}')
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data['kpis']['online_breakdown']['repair'], 0.0)

    def test_dashboard_kpis_pending_invoice_purchase_cost_by_store(self):
        """Pending invoices: Σ purchase cost on lines (purchase_item unit_price × qty or purchase_price × qty)."""
        product = TestDataFactory.create_product()
        pending_inv = TestDataFactory.create_invoice(
            user=self.user,
            customer=self.customer,
            store=self.store,
            invoice_type='pending',
            status='pending',
        )
        InvoiceItem.objects.create(
            invoice=pending_inv,
            product=product,
            quantity=Decimal('2'),
            unit_price=Decimal('100.00'),
            line_total=Decimal('200.00'),
            purchase_price=Decimal('35.50'),
        )

        response = self.client.get('/api/v1/reports/dashboard-kpis/')
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data['kpis']['pending_invoice_purchase_total'], 71.0)
        self.assertEqual(response.data['kpis']['pending_invoice_purchase_yet_to_finalize_total'], 71.0)
        self.assertEqual(len(response.data['pending_purchase_by_store']), 1)
        row = response.data['pending_purchase_by_store'][0]
        self.assertEqual(row['amount'], 71.0)
        self.assertEqual(row['store_id'], self.store.id)
        self.assertEqual(len(response.data['pending_purchase_item_stats_by_store']), 1)
        stats_row = response.data['pending_purchase_item_stats_by_store'][0]
        self.assertEqual(stats_row['amount'], 71.0)
        self.assertEqual(stats_row['pending_qty'], 2.0)
        self.assertEqual(stats_row['distinct_product_count'], 1)
        self.assertEqual(len(response.data['pending_purchase_yet_to_finalize_by_store']), 1)
        self.assertEqual(response.data['pending_purchase_yet_to_finalize_by_store'][0]['amount'], 71.0)

    def test_dashboard_kpis_pending_purchase_cost_is_all_time_not_date_scoped(self):
        """Overall pending purchase-cost KPI includes pending invoices outside the selected date range."""
        product = TestDataFactory.create_product()

        old_pending = TestDataFactory.create_invoice(
            user=self.user,
            customer=self.customer,
            store=self.store,
            invoice_type='pending',
            status='pending',
        )
        old_pending.created_at = timezone.now() - timedelta(days=40)
        old_pending.save(update_fields=['created_at'])
        InvoiceItem.objects.create(
            invoice=old_pending,
            product=product,
            quantity=Decimal('2'),
            unit_price=Decimal('100.00'),
            line_total=Decimal('200.00'),
            purchase_price=Decimal('25.00'),
        )

        response = self.client.get('/api/v1/reports/dashboard-kpis/?date_from=2100-01-01&date_to=2100-01-02')
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        # 2 * 25.00 from an invoice outside the requested date window should still be included.
        self.assertEqual(response.data['kpis']['pending_invoice_purchase_total'], 50.0)
        self.assertEqual(response.data['kpis']['pending_invoice_purchase_yet_to_finalize_total'], 50.0)
        self.assertEqual(len(response.data['pending_purchase_by_store']), 1)
        self.assertEqual(response.data['pending_purchase_by_store'][0]['amount'], 50.0)
        self.assertEqual(len(response.data['pending_purchase_item_stats_by_store']), 1)
        self.assertEqual(response.data['pending_purchase_item_stats_by_store'][0]['pending_qty'], 2.0)
        self.assertEqual(response.data['pending_purchase_item_stats_by_store'][0]['distinct_product_count'], 1)
        self.assertEqual(len(response.data['pending_purchase_yet_to_finalize_by_store']), 1)
        self.assertEqual(response.data['pending_purchase_yet_to_finalize_by_store'][0]['amount'], 50.0)

    def test_dashboard_kpis_wholesale_pending_cleared_series(self):
        """Wholesale + pending_cleared_at in range: period totals and monthly breakdown."""
        product = TestDataFactory.create_product()
        wholesale_store = TestDataFactory.create_store()
        wholesale_store.shop_type = 'wholesale'
        wholesale_store.save(update_fields=['shop_type'])
        inv = TestDataFactory.create_invoice(
            user=self.user,
            customer=self.customer,
            store=wholesale_store,
            invoice_type='credit',
            status='credit',
        )
        inv.total = Decimal('500.00')
        inv.pending_cleared_at = timezone.now()
        inv.save(update_fields=['total', 'pending_cleared_at'])
        InvoiceItem.objects.create(
            invoice=inv,
            product=product,
            quantity=Decimal('2'),
            unit_price=Decimal('250.00'),
            line_total=Decimal('500.00'),
            purchase_price=Decimal('80.00'),
        )
        today = timezone.now().date().isoformat()
        response = self.client.get(
            f'/api/v1/reports/dashboard-kpis/?date_from={today}&date_to={today}'
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        win = response.data.get('wholesale_pending_cleared_billing_window') or {}
        self.assertIn('from', win)
        self.assertIn('to', win)
        kpis = response.data['kpis']
        self.assertEqual(kpis['wholesale_pending_cleared_invoice_count'], 1)
        self.assertEqual(kpis['wholesale_pending_cleared_selling_total'], 500.0)
        self.assertEqual(kpis['wholesale_pending_cleared_purchase_cost_total'], 160.0)
        series = response.data.get('wholesale_pending_cleared_by_month') or []
        self.assertEqual(len(series), 1)
        self.assertEqual(series[0]['invoice_count'], 1)
        self.assertEqual(series[0]['selling_total'], 500.0)
        self.assertEqual(series[0]['purchase_cost_total'], 160.0)
        # Billing bucket 11th → 10th (same as dashboard overall profit window), not calendar month.
        from datetime import date as date_cls

        d = timezone.now().date()
        if d.day >= 11:
            exp_start = date_cls(d.year, d.month, 11)
        elif d.month == 1:
            exp_start = date_cls(d.year - 1, 12, 11)
        else:
            exp_start = date_cls(d.year, d.month - 1, 11)
        if exp_start.month == 12:
            exp_end = date_cls(exp_start.year + 1, 1, 10)
        else:
            exp_end = date_cls(exp_start.year, exp_start.month + 1, 10)
        self.assertEqual(series[0]['period_start'], exp_start.isoformat())
        self.assertEqual(series[0]['period_end'], exp_end.isoformat())

    def test_dashboard_kpis_stock_value_excludes_draft_purchase_barcodes(self):
        """Stock value sums unit_price per new/returned barcode; draft purchase lines excluded."""
        product = TestDataFactory.create_product()
        purchase_ok = TestDataFactory.create_purchase(user=self.user, status='finalized')
        pi = TestDataFactory.create_purchase_item(
            purchase=purchase_ok,
            product=product,
            unit_price=Decimal('100.00'),
        )
        TestDataFactory.create_barcode(product=product, tag='new', purchase_item=pi)
        TestDataFactory.create_barcode(product=product, tag='returned', purchase_item=pi)

        purchase_draft = TestDataFactory.create_purchase(user=self.user, status='draft')
        pi_draft = TestDataFactory.create_purchase_item(
            purchase=purchase_draft,
            product=product,
            unit_price=Decimal('999.00'),
        )
        TestDataFactory.create_barcode(product=product, tag='new', purchase_item=pi_draft)

        response = self.client.get('/api/v1/reports/dashboard-kpis/')
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data['kpis']['stock_value'], 200.0)

    def test_dashboard_kpis_defective_and_move_out_net(self):
        """Defective counts/value and move-out net (all-time vs period) match catalog models."""
        product = TestDataFactory.create_product()
        purchase = TestDataFactory.create_purchase(user=self.user, status='finalized')
        pi = TestDataFactory.create_purchase_item(
            purchase=purchase,
            product=product,
            unit_price=Decimal('40.00'),
        )
        TestDataFactory.create_barcode(product=product, tag='defective', purchase_item=pi)
        TestDataFactory.create_barcode(product=product, tag='defective', purchase_item=pi)

        DefectiveProductMoveOut.objects.create(
            move_out_number='DEF-DASH-TEST-001',
            store=self.store,
            total_loss=Decimal('100.00'),
            total_adjustment=Decimal('30.00'),
            total_items=2,
        )

        today = timezone.now().date().isoformat()
        response = self.client.get(
            f'/api/v1/reports/dashboard-kpis/?date_from={today}&date_to={today}'
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        kpis = response.data['kpis']
        self.assertEqual(kpis['defective_product_count'], 1)
        self.assertEqual(kpis['defective_barcode_count'], 2)
        self.assertEqual(kpis['defective_purchase_value'], 80.0)
        self.assertEqual(kpis['defective_move_out_net_loss'], 70.0)
        self.assertEqual(kpis['defective_move_out_net_period'], 70.0)

        yesterday = (timezone.now().date() - timedelta(days=1)).isoformat()
        response2 = self.client.get(
            f'/api/v1/reports/dashboard-kpis/?date_from={yesterday}&date_to={yesterday}'
        )
        self.assertEqual(response2.data['kpis']['defective_move_out_net_period'], 0.0)
        self.assertEqual(response2.data['kpis']['defective_move_out_net_loss'], 70.0)

    def test_dashboard_counter_profit_matches_invoices_with_trade_in_and_excludes_replacement_return(self):
        """
        counter_profit subtracts trade-in purchase cost from computed_total (matching Invoices page)
        and excludes is_replacement_return=True invoices.
        """
        self.store.shop_type = 'retail'
        self.store.save(update_fields=['shop_type'])
        product = TestDataFactory.create_product()
        purchase = TestDataFactory.create_purchase(user=self.user, status='finalized')
        pi_returned = TestDataFactory.create_purchase_item(
            purchase=purchase,
            product=product,
            unit_price=Decimal('60.00'),
        )
        bc_returned = TestDataFactory.create_barcode(
            product=product, tag='returned', purchase_item=pi_returned
        )

        # Counter invoice with trade-in:
        # New item sold at 200 (cost 120), trade-in credit 80 (returned cost 60).
        # Invoices page: computed_paid = 200 - 80 = 120; computed_total = 120 - 60 = 60 -> profit = 60.
        inv = TestDataFactory.create_invoice(
            user=self.user,
            customer=self.customer,
            store=self.store,
            invoice_type='cash',
            status='paid',
        )
        inv.trade_in_credit = Decimal('80.00')
        inv.pos_trade_ins = [{'barcode': bc_returned.barcode, 'credit': '80.00'}]
        inv.total = Decimal('120.00')
        inv.paid_amount = Decimal('120.00')
        inv.save(update_fields=['trade_in_credit', 'pos_trade_ins', 'total', 'paid_amount'])
        InvoiceItem.objects.create(
            invoice=inv,
            product=product,
            quantity=Decimal('1'),
            unit_price=Decimal('200.00'),
            line_total=Decimal('200.00'),
            purchase_price=Decimal('120.00'),
        )

        # Standalone replacement return invoice must NOT enter counter_profit.
        rep_inv = TestDataFactory.create_invoice(
            user=self.user,
            customer=self.customer,
            store=self.store,
            invoice_type='cash',
            status='paid',
        )
        rep_inv.is_replacement_return = True
        rep_inv.total = Decimal('50.00')
        rep_inv.save(update_fields=['total', 'is_replacement_return'])
        InvoiceItem.objects.create(
            invoice=rep_inv,
            product=product,
            quantity=Decimal('1'),
            unit_price=Decimal('50.00'),
            line_total=Decimal('50.00'),
            purchase_price=Decimal('30.00'),
        )

        today = timezone.now().date().isoformat()
        dash_res = self.client.get(f'/api/v1/reports/dashboard-kpis/?date_from={today}&date_to={today}')
        self.assertEqual(dash_res.status_code, status.HTTP_200_OK)
        self.assertEqual(dash_res.data['kpis']['counter_profit'], 60.0)

        inv_res = self.client.get(f'/api/v1/pos/invoices/?date_from={today}&date_to={today}')
        self.assertEqual(inv_res.status_code, status.HTTP_200_OK)
        inv_profit = sum(
            float(r['computed_paid']) - float(r['computed_total'])
            for r in inv_res.data['results']
        )
        self.assertEqual(dash_res.data['kpis']['counter_profit'], inv_profit)

    def test_dashboard_status_credit_on_cash_invoice_classified_as_credit(self):
        """Invoices with status='credit' and invoice_type='cash' go to total_credit, not total_cash."""
        self.store.shop_type = 'retail'
        self.store.save(update_fields=['shop_type'])
        inv = TestDataFactory.create_invoice(
            user=self.user,
            customer=self.customer,
            store=self.store,
            invoice_type='cash',
            status='credit',
        )
        inv.total = Decimal('250.00')
        inv.save(update_fields=['total'])

        today = timezone.now().date().isoformat()
        dash_res = self.client.get(f'/api/v1/reports/dashboard-kpis/?date_from={today}&date_to={today}')
        self.assertEqual(dash_res.status_code, status.HTTP_200_OK)
        self.assertEqual(dash_res.data['kpis']['total_cash'], 0.0)
        self.assertEqual(dash_res.data['kpis']['total_credit'], 250.0)
