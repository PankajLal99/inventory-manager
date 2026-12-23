from decimal import Decimal
from django.test import TransactionTestCase
from backend.core.test_utils import TestDataFactory, AuthenticatedAPIClient
from rest_framework import status
from backend.catalog.models import Product, Barcode
from backend.catalog.serializers import _get_supplier_breakdown_for_product, ProductSerializer


class ProductListStockFromPurchaseTests(TransactionTestCase):
    """Tests for ProductListSerializer: shop/warehouse from purchase, available = (new+returned) - warehouse."""

    def setUp(self):
        Barcode.all_objects.all().delete()
        Product.all_objects.all().delete()
        self.client = AuthenticatedAPIClient()
        self.user = TestDataFactory.create_user(is_staff=True)
        self.client.authenticate_user(self.user)
        self.product = TestDataFactory.create_product(name="Stock Test Product", track_inventory=True)

    def test_shop_warehouse_from_finalized_purchase_only(self):
        """Shop and warehouse qty are sums from PurchaseItem (finalized purchases only)."""
        purchase = TestDataFactory.create_purchase(user=self.user, status='finalized')
        TestDataFactory.create_purchase_item(
            purchase=purchase, product=self.product,
            quantity=Decimal('10'), shop_quantity=Decimal('7'), warehouse_quantity=Decimal('3')
        )
        # Barcodes don't change shop/warehouse numbers
        TestDataFactory.create_barcode_with_purchase(self.user, self.product, tag='new')
        TestDataFactory.create_barcode_with_purchase(self.user, self.product, tag='new')
        response = self.client.get('/api/v1/products/')
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        product_data = next((p for p in response.data.get('results', []) if p['id'] == self.product.id), None)
        self.assertIsNotNone(product_data)
        self.assertEqual(product_data['shop_stock'], 7.0)
        self.assertEqual(product_data['warehouse_stock'], 3.0)

    def test_available_quantity_is_new_returned_minus_warehouse(self):
        """Available = max(0, (new+returned barcode count) - warehouse_qty)."""
        purchase = TestDataFactory.create_purchase(user=self.user, status='finalized')
        TestDataFactory.create_purchase_item(
            purchase=purchase, product=self.product,
            quantity=Decimal('10'), shop_quantity=Decimal('7'), warehouse_quantity=Decimal('3')
        )
        # 5 new+returned barcodes; warehouse=3 -> available = 5 - 3 = 2
        for _ in range(3):
            TestDataFactory.create_barcode_with_purchase(self.user, self.product, tag='new')
        TestDataFactory.create_barcode_with_purchase(self.user, self.product, tag='returned')
        TestDataFactory.create_barcode_with_purchase(self.user, self.product, tag='returned')
        response = self.client.get('/api/v1/products/')
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        product_data = next((p for p in response.data.get('results', []) if p['id'] == self.product.id), None)
        self.assertIsNotNone(product_data)
        self.assertEqual(product_data['available_quantity'], 2.0)

    def test_available_quantity_negative_capped_at_zero(self):
        """If (new+returned) - warehouse < 0, available is 0."""
        purchase = TestDataFactory.create_purchase(user=self.user, status='finalized')
        TestDataFactory.create_purchase_item(
            purchase=purchase, product=self.product,
            quantity=Decimal('10'), shop_quantity=Decimal('2'), warehouse_quantity=Decimal('8')
        )
        # Only 1 new barcode; warehouse=8 -> 1-8 = -7 -> available = 0
        TestDataFactory.create_barcode_with_purchase(self.user, self.product, tag='new')
        response = self.client.get('/api/v1/products/')
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        product_data = next((p for p in response.data.get('results', []) if p['id'] == self.product.id), None)
        self.assertIsNotNone(product_data)
        self.assertEqual(product_data['available_quantity'], 0.0)

    def test_in_cart_barcode_excluded_from_available(self):
        """Barcodes with tag in-cart are not in new+returned, so they don't increase available."""
        purchase = TestDataFactory.create_purchase(user=self.user, status='finalized')
        TestDataFactory.create_purchase_item(
            purchase=purchase, product=self.product,
            quantity=Decimal('5'), shop_quantity=Decimal('5'), warehouse_quantity=Decimal('0')
        )
        TestDataFactory.create_barcode_with_purchase(self.user, self.product, tag='new')
        TestDataFactory.create_barcode_with_purchase(self.user, self.product, tag='in-cart')
        response = self.client.get('/api/v1/products/')
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        product_data = next((p for p in response.data.get('results', []) if p['id'] == self.product.id), None)
        self.assertIsNotNone(product_data)
        # Only 'new' counts; in-cart does not -> available = 1 - 0 = 1
        self.assertEqual(product_data['available_quantity'], 1.0)

    def test_supplier_breakdown_from_purchase_not_tag(self):
        """Breakdown one row per purchase; shop_barcode_count = available (new+returned) for that batch; purchase_date present."""
        supp_a = TestDataFactory.create_supplier(name="SupplierA")
        supp_b = TestDataFactory.create_supplier(name="SupplierB")
        p1 = TestDataFactory.create_purchase(user=self.user, supplier=supp_a, status='finalized')
        item1 = TestDataFactory.create_purchase_item(
            purchase=p1, product=self.product,
            quantity=Decimal('10'), shop_quantity=Decimal('6'), warehouse_quantity=Decimal('4')
        )
        p2 = TestDataFactory.create_purchase(user=self.user, supplier=supp_b, status='finalized')
        item2 = TestDataFactory.create_purchase_item(
            purchase=p2, product=self.product,
            quantity=Decimal('5'), shop_quantity=Decimal('1'), warehouse_quantity=Decimal('4')
        )
        from backend.catalog.models import Barcode
        for i in range(6):
            b = TestDataFactory.create_barcode(
                product=self.product, tag='new', purchase_item=item1,
                barcode=f"BC-A-{i}-{TestDataFactory.random_string(4)}"
            )
            b.purchase = p1
            b.save()
        b2 = TestDataFactory.create_barcode(
            product=self.product, tag='new', purchase_item=item2,
            barcode=f"BC-B-{TestDataFactory.random_string(4)}"
        )
        b2.purchase = p2
        b2.save()
        response = self.client.get('/api/v1/products/')
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        product_data = next((p for p in response.data.get('results', []) if p['id'] == self.product.id), None)
        self.assertIsNotNone(product_data)
        breakdown_list = product_data.get('supplier_breakdown', [])
        breakdown = {b['supplier']: b for b in breakdown_list}
        self.assertIn(supp_a.name, breakdown)
        self.assertIn(supp_b.name, breakdown)
        self.assertEqual(breakdown[supp_a.name]['shop_stock'], 6.0)
        self.assertEqual(breakdown[supp_a.name]['warehouse_stock'], 4.0)
        self.assertEqual(breakdown[supp_b.name]['shop_stock'], 1.0)
        self.assertEqual(breakdown[supp_b.name]['warehouse_stock'], 4.0)
        self.assertEqual(breakdown[supp_a.name]['shop_barcode_count'], 6.0)
        self.assertEqual(breakdown[supp_b.name]['shop_barcode_count'], 1.0)
        self.assertIn('purchase_date', breakdown[supp_a.name])
        self.assertIn('purchase_date', breakdown[supp_b.name])

    def test_draft_purchase_excluded_from_shop_warehouse(self):
        """Only finalized purchases contribute to shop_stock and warehouse_stock."""
        purchase = TestDataFactory.create_purchase(user=self.user, status='draft')
        TestDataFactory.create_purchase_item(
            purchase=purchase, product=self.product,
            quantity=Decimal('10'), shop_quantity=Decimal('7'), warehouse_quantity=Decimal('3')
        )
        TestDataFactory.create_barcode_with_purchase(self.user, self.product, tag='new')
        response = self.client.get('/api/v1/products/')
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        product_data = next((p for p in response.data.get('results', []) if p['id'] == self.product.id), None)
        self.assertIsNotNone(product_data)
        self.assertEqual(product_data['shop_stock'], 0.0)
        self.assertEqual(product_data['warehouse_stock'], 0.0)
        self.assertEqual(product_data['available_quantity'], 1.0)  # 1 new - 0 warehouse

    def test_supplier_breakdown_ordered_by_purchase_date_desc(self):
        """Newest purchase_date first; same-day batches tie-break by purchase_item_id (not supplier name)."""
        from datetime import date, timedelta

        older = date.today() - timedelta(days=30)
        newer = date.today()
        supp_old = TestDataFactory.create_supplier(name="OldSupp")
        supp_new = TestDataFactory.create_supplier(name="ZebraSupp")
        p_old = TestDataFactory.create_purchase(
            user=self.user, supplier=supp_old, status='finalized', purchase_date=older
        )
        TestDataFactory.create_purchase_item(
            purchase=p_old, product=self.product,
            quantity=Decimal('1'), shop_quantity=Decimal('1'), warehouse_quantity=Decimal('0')
        )
        p_new = TestDataFactory.create_purchase(
            user=self.user, supplier=supp_new, status='finalized', purchase_date=newer
        )
        TestDataFactory.create_purchase_item(
            purchase=p_new, product=self.product,
            quantity=Decimal('1'), shop_quantity=Decimal('1'), warehouse_quantity=Decimal('0')
        )
        breakdown = _get_supplier_breakdown_for_product(self.product, exclude_fully_zero_rows=False)
        self.assertGreaterEqual(len(breakdown), 2)
        self.assertEqual(breakdown[0]['purchase_date_iso'], newer.isoformat())
        self.assertEqual(breakdown[1]['purchase_date_iso'], older.isoformat())

    def test_supplier_breakdown_shop_qty_is_shop_minus_sold(self):
        """Shop Qty (shop_barcode_count) = max(0, purchase shop_quantity - sold barcode count) per supplier."""
        supp = TestDataFactory.create_supplier(name="SupplierAMS")
        purchase = TestDataFactory.create_purchase(user=self.user, supplier=supp, status='finalized')
        purchase_item = TestDataFactory.create_purchase_item(
            purchase=purchase, product=self.product,
            quantity=Decimal('20'), shop_quantity=Decimal('20'), warehouse_quantity=Decimal('0')
        )
        # Create 12 sold barcodes linked to this purchase so they count under this supplier
        for i in range(12):
            b = TestDataFactory.create_barcode(
                product=self.product,
                barcode=f"BC-SOLD-{i}-{TestDataFactory.random_string(4)}",
                tag='sold',
                purchase_item=purchase_item
            )
            b.purchase = purchase
            b.save()
        # 8 new barcodes (remaining in shop)
        for i in range(8):
            b = TestDataFactory.create_barcode(
                product=self.product,
                barcode=f"BC-NEW-{i}-{TestDataFactory.random_string(4)}",
                tag='new',
                purchase_item=purchase_item
            )
            b.purchase = purchase
            b.save()
        breakdown = _get_supplier_breakdown_for_product(self.product)
        by_supp = {b['supplier']: b for b in breakdown}
        self.assertIn(supp.name, by_supp)
        row = by_supp[supp.name]
        self.assertEqual(row['shop_stock'], 20.0)
        self.assertEqual(row['warehouse_stock'], 0.0)
        self.assertEqual(row['shop_barcode_count'], 8.0)  # 20 - 12 sold

    def test_supplier_breakdown_keeps_warehouse_only_row_when_filtering_zeros(self):
        """With exclude_fully_zero_rows, omit row only if both shop and warehouse available are zero."""
        supp = TestDataFactory.create_supplier(name="SupplierWhOnly")
        purchase = TestDataFactory.create_purchase(user=self.user, supplier=supp, status='finalized')
        TestDataFactory.create_purchase_item(
            purchase=purchase, product=self.product,
            quantity=Decimal('5'), shop_quantity=Decimal('0'), warehouse_quantity=Decimal('5')
        )
        hidden = _get_supplier_breakdown_for_product(self.product, exclude_fully_zero_rows=True)
        shown = _get_supplier_breakdown_for_product(self.product, exclude_fully_zero_rows=False)
        self.assertEqual(len(shown), 1)
        self.assertEqual(shown[0]['warehouse_available'], 5.0)
        self.assertEqual(shown[0]['shop_barcode_count'], 0.0)
        self.assertEqual(len(hidden), 1)
        self.assertEqual(hidden[0]['supplier'], supp.name)

    def test_supplier_breakdown_deducts_sold_overflow_from_warehouse(self):
        """When sold/used barcodes exceed shop_quantity, overflow reduces warehouse_available."""
        supp = TestDataFactory.create_supplier(name="SupplierWhSold")
        purchase = TestDataFactory.create_purchase(user=self.user, supplier=supp, status='finalized')
        item = TestDataFactory.create_purchase_item(
            purchase=purchase, product=self.product,
            quantity=Decimal('5'), shop_quantity=Decimal('0'), warehouse_quantity=Decimal('5')
        )
        for i in range(5):
            b = TestDataFactory.create_barcode(
                product=self.product,
                barcode=f"BC-WHSOLD-{i}-{TestDataFactory.random_string(4)}",
                tag='sold',
                purchase_item=item,
            )
            b.purchase = purchase
            b.save()
        hidden = _get_supplier_breakdown_for_product(self.product, exclude_fully_zero_rows=True)
        shown = _get_supplier_breakdown_for_product(self.product, exclude_fully_zero_rows=False)
        self.assertEqual(hidden, [])
        self.assertEqual(len(shown), 1)
        self.assertEqual(shown[0]['warehouse_available'], 0.0)
        self.assertEqual(shown[0]['shop_barcode_count'], 0.0)
        detail = ProductSerializer(self.product).data
        self.assertEqual(detail['warehouse_stock'], 0)

    def test_supplier_breakdown_deducts_unlinked_sold_barcodes_fifo(self):
        """Sold barcodes missing purchase_item_id still reduce breakdown quantities."""
        supp = TestDataFactory.create_supplier(name="SupplierUnlinked")
        purchase = TestDataFactory.create_purchase(user=self.user, supplier=supp, status='finalized')
        TestDataFactory.create_purchase_item(
            purchase=purchase, product=self.product,
            quantity=Decimal('4'), shop_quantity=Decimal('4'), warehouse_quantity=Decimal('0')
        )
        for i in range(4):
            TestDataFactory.create_barcode(
                product=self.product,
                barcode=f"BC-UNLINK-{i}-{TestDataFactory.random_string(4)}",
                tag='sold',
            )
        hidden = _get_supplier_breakdown_for_product(self.product, exclude_fully_zero_rows=True)
        self.assertEqual(hidden, [])

    def test_supplier_breakdown_deducts_untracked_invoice_sales(self):
        """Non-tracked products deduct finalized InvoiceItem quantities from breakdown."""
        from backend.pos.models import Invoice, InvoiceItem

        untracked = TestDataFactory.create_product(name='Untracked Folder', track_inventory=False)
        supp = TestDataFactory.create_supplier(name="SupplierUntracked")
        purchase = TestDataFactory.create_purchase(user=self.user, supplier=supp, status='finalized')
        TestDataFactory.create_purchase_item(
            purchase=purchase, product=untracked,
            quantity=Decimal('10'), shop_quantity=Decimal('10'), warehouse_quantity=Decimal('0')
        )
        store = TestDataFactory.create_store()
        invoice = Invoice.objects.create(
            invoice_number=f"INV-UT-{TestDataFactory.random_string(6)}",
            store=store,
            invoice_type='cash',
            status='paid',
            created_by=self.user,
        )
        InvoiceItem.objects.create(
            invoice=invoice,
            product=untracked,
            quantity=Decimal('10'),
            unit_price=Decimal('100.00'),
            line_total=Decimal('1000.00'),
        )
        hidden = _get_supplier_breakdown_for_product(untracked, exclude_fully_zero_rows=True)
        shown = _get_supplier_breakdown_for_product(untracked, exclude_fully_zero_rows=False)
        self.assertEqual(hidden, [])
        self.assertEqual(len(shown), 1)
        self.assertEqual(shown[0]['shop_barcode_count'], 0.0)

    def test_supplier_breakdown_caps_tracked_shop_qty_to_actual_available_barcodes(self):
        """For tracked products with barcodes, shop_barcode_count cannot exceed actual new+returned barcodes."""
        supp_new = TestDataFactory.create_supplier(name="APES")
        supp_old = TestDataFactory.create_supplier(name="BBK")
        p_new = TestDataFactory.create_purchase(user=self.user, supplier=supp_new, status='finalized')
        item_new = TestDataFactory.create_purchase_item(
            purchase=p_new, product=self.product,
            quantity=Decimal('20'), shop_quantity=Decimal('20'), warehouse_quantity=Decimal('0')
        )
        p_old = TestDataFactory.create_purchase(user=self.user, supplier=supp_old, status='finalized')
        TestDataFactory.create_purchase_item(
            purchase=p_old, product=self.product,
            quantity=Decimal('50'), shop_quantity=Decimal('50'), warehouse_quantity=Decimal('0')
        )
        # Only 3 new barcodes remain on item_new; the rest were sold/removed without sold barcode rows.
        for i in range(3):
            b = TestDataFactory.create_barcode(
                product=self.product,
                barcode=f"BC-CAP-{i}-{TestDataFactory.random_string(4)}",
                tag='new',
                purchase_item=item_new,
            )
            b.purchase = p_new
            b.save()

        hidden = _get_supplier_breakdown_for_product(self.product, exclude_fully_zero_rows=True)
        self.assertEqual(len(hidden), 1)
        self.assertEqual(hidden[0]['supplier'], 'APES')
        self.assertEqual(hidden[0]['shop_barcode_count'], 3.0)
        detail = ProductSerializer(self.product).data
        self.assertEqual(detail['shop_stock'], 3)

    def test_supplier_breakdown_zeroes_tracked_shop_qty_when_no_barcodes_exist(self):
        """Tracked product with finalized shop purchases but zero active barcodes must report 0 shop_stock."""
        from backend.catalog.serializers import ProductListSerializer

        supp = TestDataFactory.create_supplier(name="NAVEE")
        p1 = TestDataFactory.create_purchase(user=self.user, supplier=supp, status='finalized')
        TestDataFactory.create_purchase_item(
            purchase=p1, product=self.product,
            quantity=Decimal('2'), shop_quantity=Decimal('2'), warehouse_quantity=Decimal('0')
        )
        p2 = TestDataFactory.create_purchase(user=self.user, supplier=supp, status='finalized')
        TestDataFactory.create_purchase_item(
            purchase=p2, product=self.product,
            quantity=Decimal('2'), shop_quantity=Decimal('2'), warehouse_quantity=Decimal('0')
        )

        hidden = _get_supplier_breakdown_for_product(self.product, exclude_fully_zero_rows=True)
        self.assertEqual(hidden, [])
        shown = _get_supplier_breakdown_for_product(self.product, exclude_fully_zero_rows=False)
        self.assertEqual(len(shown), 2)
        self.assertTrue(all(row['shop_barcode_count'] == 0.0 for row in shown))

        detail = ProductSerializer(self.product).data
        self.assertEqual(detail['shop_stock'], 0)
        self.assertEqual(detail['available_quantity'], 0.0)
        self.assertEqual(detail['supplier_breakdown'], [])

        list_data = ProductListSerializer(self.product).data
        self.assertEqual(list_data['shop_stock'], 0.0)
        self.assertEqual(list_data['available_quantity'], 0.0)
        self.assertEqual(list_data['supplier_breakdown'], [])

    def test_product_serializer_shop_warehouse_tie_to_breakdown(self):
        """ProductSerializer (detail) shop_stock and warehouse_stock equal sum of breakdown columns."""
        supp_a = TestDataFactory.create_supplier(name="SupplierA")
        supp_b = TestDataFactory.create_supplier(name="SupplierB")
        p1 = TestDataFactory.create_purchase(user=self.user, supplier=supp_a, status='finalized')
        item1 = TestDataFactory.create_purchase_item(
            purchase=p1, product=self.product,
            quantity=Decimal('10'), shop_quantity=Decimal('6'), warehouse_quantity=Decimal('4')
        )
        p2 = TestDataFactory.create_purchase(user=self.user, supplier=supp_b, status='finalized')
        item2 = TestDataFactory.create_purchase_item(
            purchase=p2, product=self.product,
            quantity=Decimal('5'), shop_quantity=Decimal('1'), warehouse_quantity=Decimal('4')
        )
        for i in range(6):
            b = TestDataFactory.create_barcode(
                product=self.product, tag='new', purchase_item=item1,
                barcode=f"BC-TIE-{i}-{TestDataFactory.random_string(4)}"
            )
            b.purchase = p1
            b.save()
        b2 = TestDataFactory.create_barcode(
            product=self.product, tag='new', purchase_item=item2,
            barcode=f"BC-TIE-B-{TestDataFactory.random_string(4)}"
        )
        b2.purchase = p2
        b2.save()
        data = ProductSerializer(self.product).data
        self.assertIn('supplier_breakdown', data)
        breakdown = data['supplier_breakdown']
        self.assertEqual(len(breakdown), 2)
        sum_shop = sum(b['shop_barcode_count'] for b in breakdown)
        sum_whse = sum(b['warehouse_stock'] for b in breakdown)
        self.assertEqual(data['shop_stock'], sum_shop)
        self.assertEqual(data['warehouse_stock'], sum_whse)
        self.assertEqual(data['shop_stock'], 7)   # 6 + 1 (int from serializer)
        self.assertEqual(data['warehouse_stock'], 8)  # 4 + 4


    def test_lite_list_skips_breakdown_and_keeps_available(self):
        """Products page lite=true skips unused fields but still returns stock counts."""
        purchase = TestDataFactory.create_purchase(user=self.user, status='finalized')
        TestDataFactory.create_purchase_item(
            purchase=purchase, product=self.product,
            quantity=Decimal('10'), shop_quantity=Decimal('7'), warehouse_quantity=Decimal('3')
        )
        for _ in range(5):
            TestDataFactory.create_barcode_with_purchase(self.user, self.product, tag='new')
        response = self.client.get('/api/v1/products/', {'lite': 'true', 'tag': 'new'})
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        product_data = next((p for p in response.data.get('results', []) if p['id'] == self.product.id), None)
        self.assertIsNotNone(product_data)
        self.assertEqual(product_data['available_quantity'], 2.0)
        self.assertEqual(product_data.get('supplier_breakdown'), [])
        self.assertEqual(product_data.get('stock_bifurcation'), '')
        self.assertEqual(product_data.get('price_bifurcation'), '')
        self.assertIsNone(product_data.get('purchase_price'))
        self.assertEqual(product_data.get('barcodes'), [])

    def test_lite_list_include_prices_returns_purchase_and_breakdown(self):
        """PDF export sends include_prices=true so lite lists still include prices."""
        purchase = TestDataFactory.create_purchase(user=self.user, status='finalized')
        TestDataFactory.create_purchase_item(
            purchase=purchase, product=self.product,
            quantity=Decimal('10'), shop_quantity=Decimal('7'), warehouse_quantity=Decimal('3'),
            unit_price=Decimal('665.00'),
        )
        for _ in range(5):
            TestDataFactory.create_barcode_with_purchase(self.user, self.product, tag='new')
        response = self.client.get('/api/v1/products/', {
            'lite': 'true',
            'tag': 'new',
            'include_prices': 'true',
        })
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        product_data = next((p for p in response.data.get('results', []) if p['id'] == self.product.id), None)
        self.assertIsNotNone(product_data)
        self.assertEqual(product_data.get('purchase_price'), 665.0)
        self.assertIsInstance(product_data.get('supplier_breakdown'), list)
        self.assertGreater(len(product_data.get('supplier_breakdown') or []), 0)
        self.assertEqual(product_data.get('barcodes'), [])

    def test_lite_does_not_change_full_list_shape(self):
        """Default list (no lite) still includes supplier breakdown for other screens."""
        purchase = TestDataFactory.create_purchase(user=self.user, status='finalized')
        TestDataFactory.create_purchase_item(
            purchase=purchase, product=self.product,
            quantity=Decimal('10'), shop_quantity=Decimal('7'), warehouse_quantity=Decimal('3')
        )
        TestDataFactory.create_barcode_with_purchase(self.user, self.product, tag='new')
        response = self.client.get('/api/v1/products/')
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        product_data = next((p for p in response.data.get('results', []) if p['id'] == self.product.id), None)
        self.assertIsNotNone(product_data)
        self.assertIsInstance(product_data.get('supplier_breakdown'), list)
        self.assertGreater(len(product_data.get('supplier_breakdown') or []), 0)


class ProductQuantityTests(TransactionTestCase):
    def setUp(self):
        # TransactionTestCase ensures a clean state, but let's be super sure
        Barcode.all_objects.all().delete()
        Product.all_objects.all().delete()
        
        self.client = AuthenticatedAPIClient()
        self.user = TestDataFactory.create_user(is_staff=True)
        self.client.authenticate_user(self.user)
        
        # Create product
        self.product = TestDataFactory.create_product(name="Test Product")
        
        # Create barcodes with different tags
        TestDataFactory.create_barcode_with_purchase(self.user, self.product, tag='new') # 1
        TestDataFactory.create_barcode_with_purchase(self.user, self.product, tag='new') # 2
        TestDataFactory.create_barcode_with_purchase(self.user, self.product, tag='defective') # 3
        TestDataFactory.create_barcode_with_purchase(self.user, self.product, tag='defective') # 4
        TestDataFactory.create_barcode_with_purchase(self.user, self.product, tag='defective') # 5
        TestDataFactory.create_barcode_with_purchase(self.user, self.product, tag='sold') # 6
        
    def test_quantity_with_new_tag(self):
        """Test quantity when filtered by 'new' tag"""
        response = self.client.get('/api/v1/products/', {'tag': 'new'})
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        
        results = response.data.get('results', [])
        # Find OUR product
        product_data = next((p for p in results if p['id'] == self.product.id), None)
        
        self.assertIsNotNone(product_data)
        
        # available_quantity should be 2 (new barcodes)
        self.assertEqual(product_data['available_quantity'], 2.0)
        # stock_quantity should be 2 (counted tagged barcodes)
        self.assertEqual(product_data['stock_quantity'], 2.0)
        
    def test_quantity_with_defective_tag(self):
        """Test quantity when filtered by 'defective' tag"""
        response = self.client.get('/api/v1/products/', {'tag': 'defective'})
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        
        results = response.data.get('results', [])
        product_data = next((p for p in results if p['id'] == self.product.id), None)
        
        self.assertIsNotNone(product_data)
        
        # In a 'defective' view, stock_quantity should show the count of defective barcodes
        self.assertEqual(product_data['stock_quantity'], 3.0)


class DefectiveMoveOutSupplierSplitTests(TransactionTestCase):
    """Tests for defective_product_move_out: one invoice per supplier."""

    def setUp(self):
        from backend.catalog.models import DefectiveProductMoveOut
        from backend.pos.models import Invoice
        Barcode.all_objects.all().delete()
        Product.all_objects.all().delete()
        DefectiveProductMoveOut.objects.all().delete()
        Invoice.objects.all().delete()

        self.client = AuthenticatedAPIClient()
        self.user = TestDataFactory.create_user(is_staff=True)
        self.client.authenticate_user(self.user)
        self.store = TestDataFactory.create_store()

        self.supplier_a = TestDataFactory.create_supplier(name='Supplier A')
        self.supplier_b = TestDataFactory.create_supplier(name='Supplier B')

        self.product1 = TestDataFactory.create_product(name='Product Alpha', track_inventory=True)
        self.product2 = TestDataFactory.create_product(name='Product Beta', track_inventory=True)

    def _make_defective_barcode(self, product, supplier):
        """Create a defective barcode linked to the given supplier's purchase."""
        purchase = TestDataFactory.create_purchase(user=self.user, supplier=supplier, store=self.store)
        purchase_item = TestDataFactory.create_purchase_item(purchase=purchase, product=product, quantity=Decimal('1'))
        return TestDataFactory.create_barcode(product=product, tag='defective', purchase_item=purchase_item)

    def test_single_supplier_creates_one_move_out(self):
        """Selecting barcodes from one supplier should produce exactly one move-out and one invoice."""
        from backend.catalog.models import DefectiveProductMoveOut
        from backend.pos.models import Invoice
        from backend.parties.models import Customer as PartyCustomer

        b1 = self._make_defective_barcode(self.product1, self.supplier_a)
        b2 = self._make_defective_barcode(self.product1, self.supplier_a)

        response = self.client.post('/api/v1/defective-products/move-out/', {
            'store': self.store.id,
            'product_ids': [self.product1.id],
            'barcode_ids': [b1.id, b2.id],
            'reason': 'defective',
            'notes': '',
        }, format='json')

        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        data = response.data
        self.assertEqual(data['total_move_outs'], 1)
        self.assertEqual(len(data['move_outs']), 1)
        self.assertEqual(DefectiveProductMoveOut.objects.count(), 1)
        invoice = Invoice.objects.get(invoice_type='defective')
        self.assertIsNotNone(invoice.customer)
        self.assertEqual(invoice.customer.name, self.supplier_a.name)
        self.assertTrue(PartyCustomer.objects.filter(name=self.supplier_a.name).exists())
        # Barcodes should remain defective after move-out (move-out is NOT a sale)
        b1.refresh_from_db()
        b2.refresh_from_db()
        self.assertEqual(b1.tag, 'defective')
        self.assertEqual(b2.tag, 'defective')

    def test_two_suppliers_creates_two_move_outs(self):
        """Barcodes from two different suppliers should produce two separate move-outs/invoices."""
        from backend.catalog.models import DefectiveProductMoveOut
        from backend.pos.models import Invoice

        b1 = self._make_defective_barcode(self.product1, self.supplier_a)
        b2 = self._make_defective_barcode(self.product2, self.supplier_b)

        response = self.client.post('/api/v1/defective-products/move-out/', {
            'store': self.store.id,
            'product_ids': [self.product1.id, self.product2.id],
            'barcode_ids': [b1.id, b2.id],
            'reason': 'defective',
            'notes': 'batch test',
        }, format='json')

        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        data = response.data
        self.assertEqual(data['total_move_outs'], 2)
        self.assertEqual(len(data['move_outs']), 2)
        self.assertEqual(DefectiveProductMoveOut.objects.count(), 2)
        # Two separate invoices
        self.assertEqual(Invoice.objects.filter(invoice_type='defective').count(), 2)
        # Barcodes should remain defective after move-out
        b1.refresh_from_db()
        b2.refresh_from_db()
        self.assertEqual(b1.tag, 'defective')
        self.assertEqual(b2.tag, 'defective')
        # Each move-out notes should mention its supplier
        notes_values = list(DefectiveProductMoveOut.objects.values_list('notes', flat=True))
        self.assertTrue(any('Supplier A' in n for n in notes_values))
        self.assertTrue(any('Supplier B' in n for n in notes_values))

    def test_five_suppliers_creates_five_move_outs(self):
        """5 barcodes from 5 different suppliers → 5 move-outs."""
        from backend.catalog.models import DefectiveProductMoveOut

        suppliers = [TestDataFactory.create_supplier(name=f'S{i}') for i in range(5)]
        product = TestDataFactory.create_product(name='Multi Supplier Product', track_inventory=True)
        barcodes = [self._make_defective_barcode(product, s) for s in suppliers]

        response = self.client.post('/api/v1/defective-products/move-out/', {
            'store': self.store.id,
            'product_ids': [product.id],
            'barcode_ids': [b.id for b in barcodes],
            'reason': 'defective',
            'notes': '',
        }, format='json')

        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertEqual(response.data['total_move_outs'], 5)
        self.assertEqual(DefectiveProductMoveOut.objects.count(), 5)

    def test_no_supplier_barcodes_grouped_together(self):
        """Barcodes with no purchase (no supplier) should be grouped into one 'No Supplier' move-out."""
        from backend.catalog.models import DefectiveProductMoveOut

        # Barcodes with no purchase_item → no supplier
        b1 = TestDataFactory.create_barcode(product=self.product1, tag='defective')
        b2 = TestDataFactory.create_barcode(product=self.product2, tag='defective')

        response = self.client.post('/api/v1/defective-products/move-out/', {
            'store': self.store.id,
            'product_ids': [self.product1.id, self.product2.id],
            'barcode_ids': [b1.id, b2.id],
            'reason': 'defective',
            'notes': '',
        }, format='json')

        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        # Both no-supplier barcodes grouped into one move-out
        self.assertEqual(response.data['total_move_outs'], 1)
        self.assertIn('No Supplier', DefectiveProductMoveOut.objects.first().notes)


class BarcodeSerializerSupplierTests(TransactionTestCase):
    """Tests for BarcodeSerializer supplier_name/supplier_id via both Path A and Path B."""

    def setUp(self):
        Barcode.all_objects.all().delete()
        Product.all_objects.all().delete()
        self.user = TestDataFactory.create_user(is_staff=True)
        self.supplier = TestDataFactory.create_supplier(name='TestVendor')
        self.product = TestDataFactory.create_product(name='Supplier Test Product', track_inventory=True)

    def test_supplier_name_via_path_a(self):
        """supplier_name returned when barcode.purchase.supplier is set (Path A)."""
        from backend.catalog.serializers import BarcodeSerializer
        purchase = TestDataFactory.create_purchase(user=self.user, supplier=self.supplier, status='finalized')
        purchase_item = TestDataFactory.create_purchase_item(purchase=purchase, product=self.product, quantity=Decimal('1'))
        barcode = TestDataFactory.create_barcode(product=self.product, tag='defective', purchase_item=purchase_item)
        barcode.purchase = purchase
        barcode.save()

        data = BarcodeSerializer(barcode).data
        self.assertEqual(data['supplier_name'], 'TestVendor')
        self.assertEqual(data['supplier_id'], self.supplier.id)

    def test_supplier_name_via_path_b(self):
        """supplier_name returned via purchase_item.purchase.supplier when barcode.purchase is None (Path B)."""
        from backend.catalog.serializers import BarcodeSerializer
        purchase = TestDataFactory.create_purchase(user=self.user, supplier=self.supplier, status='finalized')
        purchase_item = TestDataFactory.create_purchase_item(purchase=purchase, product=self.product, quantity=Decimal('1'))
        barcode = TestDataFactory.create_barcode(product=self.product, tag='defective', purchase_item=purchase_item)
        # Ensure barcode.purchase is None to exercise Path B
        barcode.purchase = None
        barcode.save()

        data = BarcodeSerializer(barcode).data
        self.assertEqual(data['supplier_name'], 'TestVendor')
        self.assertEqual(data['supplier_id'], self.supplier.id)

    def test_supplier_none_when_no_purchase(self):
        """supplier_name and supplier_id are None when barcode has no purchase at all."""
        from backend.catalog.serializers import BarcodeSerializer
        barcode = TestDataFactory.create_barcode(product=self.product, tag='defective')

        data = BarcodeSerializer(barcode).data
        self.assertIsNone(data['supplier_name'])
        self.assertIsNone(data['supplier_id'])

    def test_supplier_id_field_present(self):
        """supplier_id is included in serialized output."""
        from backend.catalog.serializers import BarcodeSerializer
        barcode = TestDataFactory.create_barcode(product=self.product, tag='new')
        data = BarcodeSerializer(barcode).data
        self.assertIn('supplier_id', data)


class DefectiveMoveOutAddItemsTests(TransactionTestCase):
    """Tests for the add-items-to-existing-move-out endpoint."""

    def setUp(self):
        from backend.catalog.models import DefectiveProductMoveOut, DefectiveProductItem
        from backend.pos.models import Invoice
        Barcode.all_objects.all().delete()
        Product.all_objects.all().delete()
        DefectiveProductMoveOut.objects.all().delete()
        Invoice.objects.all().delete()

        self.client = AuthenticatedAPIClient()
        self.user = TestDataFactory.create_user(is_staff=True)
        self.client.authenticate_user(self.user)
        self.store = TestDataFactory.create_store()
        self.supplier = TestDataFactory.create_supplier(name='AddItemsSupplier')
        self.product = TestDataFactory.create_product(name='Product X', track_inventory=True)

    def _make_defective_barcode(self, product=None, supplier=None):
        product = product or self.product
        supplier = supplier or self.supplier
        purchase = TestDataFactory.create_purchase(user=self.user, supplier=supplier, store=self.store)
        purchase_item = TestDataFactory.create_purchase_item(purchase=purchase, product=product, quantity=Decimal('1'))
        return TestDataFactory.create_barcode(product=product, tag='defective', purchase_item=purchase_item)

    def _create_move_out(self, barcodes):
        """Create a move-out via the API and return the move-out id."""
        product_ids = list({b.product_id for b in barcodes})
        barcode_ids = [b.id for b in barcodes]
        response = self.client.post('/api/v1/defective-products/move-out/', {
            'store': self.store.id,
            'product_ids': product_ids,
            'barcode_ids': barcode_ids,
            'reason': 'defective',
            'notes': '',
        }, format='json')
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        return response.data['move_outs'][0]['id']

    def test_add_items_success(self):
        """Adding new defective barcodes to an existing move-out should succeed."""
        from backend.catalog.models import DefectiveProductMoveOut, DefectiveProductItem

        b1 = self._make_defective_barcode()
        move_out_id = self._create_move_out([b1])

        # Add a second barcode
        b2 = self._make_defective_barcode()
        response = self.client.post(f'/api/v1/defective-products/move-outs/{move_out_id}/add-items/', {
            'barcode_ids': [b2.id],
            'product_ids': [self.product.id],
        }, format='json')

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data['added_items'], 1)

        move_out = DefectiveProductMoveOut.objects.get(pk=move_out_id)
        self.assertEqual(move_out.total_items, 2)
        self.assertEqual(DefectiveProductItem.objects.filter(move_out=move_out).count(), 2)

    def test_add_items_updates_totals(self):
        """total_loss and total_items should be updated after adding items."""
        from backend.catalog.models import DefectiveProductMoveOut

        b1 = self._make_defective_barcode()
        move_out_id = self._create_move_out([b1])
        original = DefectiveProductMoveOut.objects.get(pk=move_out_id)
        original_loss = original.total_loss
        original_items = original.total_items

        b2 = self._make_defective_barcode()
        self.client.post(f'/api/v1/defective-products/move-outs/{move_out_id}/add-items/', {
            'barcode_ids': [b2.id],
            'product_ids': [self.product.id],
        }, format='json')

        updated = DefectiveProductMoveOut.objects.get(pk=move_out_id)
        self.assertEqual(updated.total_items, original_items + 1)
        self.assertGreaterEqual(updated.total_loss, original_loss)

    def test_add_items_rejects_already_moved_barcode(self):
        """Barcodes already in a move-out should be rejected."""
        b1 = self._make_defective_barcode()
        move_out_id = self._create_move_out([b1])

        # Try to add b1 again — it's already in the move-out
        response = self.client.post(f'/api/v1/defective-products/move-outs/{move_out_id}/add-items/', {
            'barcode_ids': [b1.id],
            'product_ids': [self.product.id],
        }, format='json')

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn('already in a move-out', response.data['error'])

    def test_add_items_rejects_empty_barcode_ids(self):
        """Empty barcode_ids should return 400."""
        b1 = self._make_defective_barcode()
        move_out_id = self._create_move_out([b1])

        response = self.client.post(f'/api/v1/defective-products/move-outs/{move_out_id}/add-items/', {
            'barcode_ids': [],
            'product_ids': [self.product.id],
        }, format='json')

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn('No barcodes provided', response.data['error'])

    def test_add_items_rejects_non_defective_barcode(self):
        """Non-defective barcodes should not be added."""
        b1 = self._make_defective_barcode()
        move_out_id = self._create_move_out([b1])

        # Create a 'new' tag barcode
        purchase = TestDataFactory.create_purchase(user=self.user, supplier=self.supplier, store=self.store)
        purchase_item = TestDataFactory.create_purchase_item(purchase=purchase, product=self.product, quantity=Decimal('1'))
        b_new = TestDataFactory.create_barcode(product=self.product, tag='new', purchase_item=purchase_item)

        response = self.client.post(f'/api/v1/defective-products/move-outs/{move_out_id}/add-items/', {
            'barcode_ids': [b_new.id],
            'product_ids': [self.product.id],
        }, format='json')

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    def test_add_items_nonexistent_move_out_returns_404(self):
        """Adding items to a nonexistent move-out should return 404."""
        b1 = self._make_defective_barcode()

        response = self.client.post('/api/v1/defective-products/move-outs/99999/add-items/', {
            'barcode_ids': [b1.id],
            'product_ids': [self.product.id],
        }, format='json')

        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)

    def test_add_multiple_items_at_once(self):
        """Adding multiple barcodes in a single call should work correctly."""
        from backend.catalog.models import DefectiveProductMoveOut

        b1 = self._make_defective_barcode()
        move_out_id = self._create_move_out([b1])

        b2 = self._make_defective_barcode()
        b3 = self._make_defective_barcode()
        b4 = self._make_defective_barcode()

        response = self.client.post(f'/api/v1/defective-products/move-outs/{move_out_id}/add-items/', {
            'barcode_ids': [b2.id, b3.id, b4.id],
            'product_ids': [self.product.id],
        }, format='json')

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data['added_items'], 3)

        move_out = DefectiveProductMoveOut.objects.get(pk=move_out_id)
        self.assertEqual(move_out.total_items, 4)  # 1 original + 3 added

    def test_add_items_skips_already_moved_reports_count(self):
        """When some barcodes are already moved, they should be skipped and reported."""
        b1 = self._make_defective_barcode()
        b2 = self._make_defective_barcode()
        move_out_id = self._create_move_out([b1])

        # b3 is new and should be added; b1 already in move-out and should be skipped
        b3 = self._make_defective_barcode()
        response = self.client.post(f'/api/v1/defective-products/move-outs/{move_out_id}/add-items/', {
            'barcode_ids': [b1.id, b3.id],
            'product_ids': [self.product.id],
        }, format='json')

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data['added_items'], 1)
        self.assertEqual(response.data['skipped_already_moved'], 1)

    def test_add_items_updates_invoice_totals(self):
        """Invoice subtotal/total should be updated when items are added."""
        from backend.pos.models import Invoice

        b1 = self._make_defective_barcode()
        move_out_id = self._create_move_out([b1])

        from backend.catalog.models import DefectiveProductMoveOut
        move_out = DefectiveProductMoveOut.objects.select_related('invoice').get(pk=move_out_id)
        invoice = move_out.invoice
        original_total = invoice.total

        b2 = self._make_defective_barcode()
        self.client.post(f'/api/v1/defective-products/move-outs/{move_out_id}/add-items/', {
            'barcode_ids': [b2.id],
            'product_ids': [self.product.id],
        }, format='json')

        invoice.refresh_from_db()
        self.assertGreaterEqual(invoice.total, original_total)


class DefectiveMoveOutListTests(TransactionTestCase):
    """Tests for the defective move-out list endpoint."""

    def setUp(self):
        from backend.catalog.models import DefectiveProductMoveOut
        from backend.pos.models import Invoice
        Barcode.all_objects.all().delete()
        Product.all_objects.all().delete()
        DefectiveProductMoveOut.objects.all().delete()
        Invoice.objects.all().delete()

        self.client = AuthenticatedAPIClient()
        self.user = TestDataFactory.create_user(is_staff=True)
        self.client.authenticate_user(self.user)
        self.store = TestDataFactory.create_store()
        self.supplier = TestDataFactory.create_supplier(name='ListTestSupplier')
        self.product = TestDataFactory.create_product(name='ListTestProduct', track_inventory=True)

    def _make_defective_barcode(self, product=None, supplier=None):
        product = product or self.product
        supplier = supplier or self.supplier
        purchase = TestDataFactory.create_purchase(user=self.user, supplier=supplier, store=self.store)
        purchase_item = TestDataFactory.create_purchase_item(purchase=purchase, product=product, quantity=Decimal('1'))
        return TestDataFactory.create_barcode(product=product, tag='defective', purchase_item=purchase_item)

    def test_list_returns_customer_name(self):
        """Move-out list should include the customer_name (supplier name) from invoice."""
        b1 = self._make_defective_barcode()
        self.client.post('/api/v1/defective-products/move-out/', {
            'store': self.store.id,
            'product_ids': [self.product.id],
            'barcode_ids': [b1.id],
            'reason': 'defective',
            'notes': '',
        }, format='json')

        response = self.client.get('/api/v1/defective-products/move-outs/')
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        results = response.data if isinstance(response.data, list) else response.data.get('results', response.data)
        if isinstance(results, list):
            move_out = results[0]
        else:
            move_out = results
        self.assertIn('customer_name', move_out)
        self.assertEqual(move_out['customer_name'], 'ListTestSupplier')

    def test_list_omits_item_rows(self):
        """List payload should not serialize every barcode; totals still come back."""
        b1 = self._make_defective_barcode()
        self.client.post('/api/v1/defective-products/move-out/', {
            'store': self.store.id,
            'product_ids': [self.product.id],
            'barcode_ids': [b1.id],
            'reason': 'defective',
            'notes': '',
        }, format='json')

        response = self.client.get('/api/v1/defective-products/move-outs/')
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        results = response.data if isinstance(response.data, list) else response.data.get('results', response.data)
        move_out = results[0]
        self.assertEqual(move_out.get('items'), [])
        self.assertGreaterEqual(move_out.get('total_items'), 1)
        self.assertIn('sent_date', move_out)
        self.assertIn('notes', move_out)

        detail = self.client.get(f'/api/v1/defective-products/move-outs/{move_out["id"]}/')
        self.assertEqual(detail.status_code, status.HTTP_200_OK)
        self.assertGreaterEqual(len(detail.data.get('items') or []), 1)

    def test_list_has_adjustment_returns_only_adjusted_invoices(self):
        """has_adjustment=true should return only move-outs with an invoice and adjustment > 0."""
        from backend.catalog.models import DefectiveProductMoveOut

        b1 = self._make_defective_barcode()
        b2 = self._make_defective_barcode()
        self.client.post('/api/v1/defective-products/move-out/', {
            'store': self.store.id,
            'product_ids': [self.product.id],
            'barcode_ids': [b1.id],
            'reason': 'defective',
            'notes': '',
        }, format='json')
        self.client.post('/api/v1/defective-products/move-out/', {
            'store': self.store.id,
            'product_ids': [self.product.id],
            'barcode_ids': [b2.id],
            'reason': 'defective',
            'notes': '',
        }, format='json')

        first, second = list(DefectiveProductMoveOut.objects.order_by('id'))
        first.total_adjustment = Decimal('25.00')
        first.save(update_fields=['total_adjustment'])

        response = self.client.get('/api/v1/defective-products/move-outs/', {'has_adjustment': 'true'})
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        results = response.data if isinstance(response.data, list) else response.data.get('results', response.data)
        ids = {row['id'] for row in results}
        self.assertIn(first.id, ids)
        self.assertNotIn(second.id, ids)
        self.assertEqual(len(results), 1)

        unadjusted = self.client.get('/api/v1/defective-products/move-outs/', {'has_adjustment': 'false'})
        self.assertEqual(unadjusted.status_code, status.HTTP_200_OK)
        unadjusted_results = unadjusted.data if isinstance(unadjusted.data, list) else unadjusted.data.get('results', unadjusted.data)
        unadjusted_ids = {row['id'] for row in unadjusted_results}
        self.assertNotIn(first.id, unadjusted_ids)
        self.assertIn(second.id, unadjusted_ids)

    def test_products_defective_list_excludes_already_moved_out_barcodes(self):
        """Defective products list should not include barcodes already linked to move-out items."""
        b1 = self._make_defective_barcode()
        b2 = self._make_defective_barcode()

        # Move out one barcode
        create_response = self.client.post('/api/v1/defective-products/move-out/', {
            'store': self.store.id,
            'product_ids': [self.product.id],
            'barcode_ids': [b1.id],
            'reason': 'defective',
            'notes': '',
        }, format='json')
        self.assertEqual(create_response.status_code, status.HTTP_201_CREATED)

        # Defective list should only show the remaining barcode
        list_response = self.client.get('/api/v1/products/', {'tag': 'defective', 'supplier': self.supplier.id})
        self.assertEqual(list_response.status_code, status.HTTP_200_OK)
        results = list_response.data.get('results', [])
        product_data = next((p for p in results if p['id'] == self.product.id), None)
        self.assertIsNotNone(product_data)

        barcodes = product_data.get('barcodes', [])
        barcode_ids = {b['id'] for b in barcodes}
        self.assertNotIn(b1.id, barcode_ids)
        self.assertIn(b2.id, barcode_ids)

    def test_lite_defective_list_returns_quickly_without_barcode_rows(self):
        """lite=true defective product list should 200 without embedding barcode rows."""
        b1 = self._make_defective_barcode()
        self.client.post('/api/v1/defective-products/move-out/', {
            'store': self.store.id,
            'product_ids': [self.product.id],
            'barcode_ids': [b1.id],
            'reason': 'defective',
            'notes': '',
        }, format='json')
        b2 = self._make_defective_barcode()

        response = self.client.get('/api/v1/products/', {
            'tag': 'defective',
            'lite': 'true',
            'exclude_other_custom': 'true',
            'page': 1,
            'limit': 50,
        })
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        results = response.data.get('results', [])
        product_data = next((p for p in results if p['id'] == self.product.id), None)
        self.assertIsNotNone(product_data)
        self.assertEqual(product_data.get('barcodes') or [], [])

        barcodes_response = self.client.get('/api/v1/defective-products/selectable-barcodes/', {
            'product_ids': str(self.product.id),
        })
        self.assertEqual(barcodes_response.status_code, status.HTTP_200_OK)
        barcode_ids = {row['id'] for row in barcodes_response.data}
        self.assertNotIn(b1.id, barcode_ids)
        self.assertIn(b2.id, barcode_ids)


class DefectiveMoveOutDeleteTests(TransactionTestCase):
    """Deleting a move-out (or its invoice) must free barcodes for another move-out."""

    def setUp(self):
        from backend.catalog.models import DefectiveProductMoveOut
        from backend.pos.models import Invoice
        Barcode.all_objects.all().delete()
        Product.all_objects.all().delete()
        DefectiveProductMoveOut.objects.all().delete()
        Invoice.objects.all().delete()

        self.client = AuthenticatedAPIClient()
        self.user = TestDataFactory.create_user(is_staff=True)
        self.client.authenticate_user(self.user)
        self.store = TestDataFactory.create_store()
        self.supplier = TestDataFactory.create_supplier(name='DeleteTestSupplier')
        self.product = TestDataFactory.create_product(name='DeleteTestProduct', track_inventory=True)

    def _make_defective_barcode(self):
        purchase = TestDataFactory.create_purchase(user=self.user, supplier=self.supplier, store=self.store)
        purchase_item = TestDataFactory.create_purchase_item(purchase=purchase, product=self.product, quantity=Decimal('1'))
        return TestDataFactory.create_barcode(product=self.product, tag='defective', purchase_item=purchase_item)

    def _create_move_out(self, barcode):
        response = self.client.post('/api/v1/defective-products/move-out/', {
            'store': self.store.id,
            'product_ids': [self.product.id],
            'barcode_ids': [barcode.id],
            'reason': 'return_to_supplier',
            'notes': '',
        }, format='json')
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        return response.data['move_outs'][0]

    def test_delete_move_out_removes_record_and_invoice(self):
        from backend.catalog.models import DefectiveProductMoveOut, DefectiveProductItem
        from backend.pos.models import Invoice

        barcode = self._make_defective_barcode()
        move_out = self._create_move_out(barcode)
        move_out_id = move_out['id']
        invoice_id = move_out['invoice']

        response = self.client.delete(f'/api/v1/defective-products/move-outs/{move_out_id}/')
        self.assertEqual(response.status_code, status.HTTP_204_NO_CONTENT)

        self.assertFalse(DefectiveProductMoveOut.objects.filter(pk=move_out_id).exists())
        self.assertFalse(DefectiveProductItem.objects.filter(move_out_id=move_out_id).exists())
        self.assertFalse(Invoice.objects.filter(pk=invoice_id).exists())

        barcode.refresh_from_db()
        self.assertEqual(barcode.tag, 'defective')

    def test_delete_move_out_unsticks_barcode_for_another_move_out(self):
        barcode = self._make_defective_barcode()
        move_out = self._create_move_out(barcode)

        list_response = self.client.get('/api/v1/products/', {'tag': 'defective', 'supplier': self.supplier.id})
        self.assertEqual(list_response.status_code, status.HTTP_200_OK)
        product_data = next((p for p in list_response.data.get('results', []) if p['id'] == self.product.id), None)
        self.assertIsNotNone(product_data)
        self.assertNotIn(barcode.id, {b['id'] for b in product_data.get('barcodes', [])})

        delete_response = self.client.delete(f'/api/v1/defective-products/move-outs/{move_out["id"]}/')
        self.assertEqual(delete_response.status_code, status.HTTP_204_NO_CONTENT)

        list_response = self.client.get('/api/v1/products/', {'tag': 'defective', 'supplier': self.supplier.id})
        product_data = next((p for p in list_response.data.get('results', []) if p['id'] == self.product.id), None)
        self.assertIsNotNone(product_data)
        self.assertIn(barcode.id, {b['id'] for b in product_data.get('barcodes', [])})

        recreate = self.client.post('/api/v1/defective-products/move-out/', {
            'store': self.store.id,
            'product_ids': [self.product.id],
            'barcode_ids': [barcode.id],
            'reason': 'return_to_supplier',
            'notes': '',
        }, format='json')
        self.assertEqual(recreate.status_code, status.HTTP_201_CREATED)

    def test_delete_invoice_also_deletes_move_out(self):
        from backend.catalog.models import DefectiveProductMoveOut, DefectiveProductItem
        from backend.pos.models import Invoice

        barcode = self._make_defective_barcode()
        move_out = self._create_move_out(barcode)
        move_out_id = move_out['id']
        invoice_id = move_out['invoice']

        response = self.client.delete(f'/api/v1/pos/invoices/{invoice_id}/')
        self.assertEqual(response.status_code, status.HTTP_204_NO_CONTENT)

        self.assertFalse(Invoice.objects.filter(pk=invoice_id).exists())
        self.assertFalse(DefectiveProductMoveOut.objects.filter(pk=move_out_id).exists())
        self.assertFalse(DefectiveProductItem.objects.filter(move_out_id=move_out_id).exists())

        barcode.refresh_from_db()
        self.assertEqual(barcode.tag, 'defective')


class DefectiveMoveOutDetailsAndInvoiceAddTests(TransactionTestCase):
    """Notes/sent_date updates and adding only defective barcodes to a move-out invoice."""

    def setUp(self):
        from backend.catalog.models import DefectiveProductMoveOut
        from backend.pos.models import Invoice
        Barcode.all_objects.all().delete()
        Product.all_objects.all().delete()
        DefectiveProductMoveOut.objects.all().delete()
        Invoice.objects.all().delete()

        self.client = AuthenticatedAPIClient()
        self.user = TestDataFactory.create_user(is_staff=True)
        self.client.authenticate_user(self.user)
        self.store = TestDataFactory.create_store()
        self.supplier = TestDataFactory.create_supplier(name='DetailsSupplier')
        self.product = TestDataFactory.create_product(name='DetailsProduct', track_inventory=True)

    def _make_barcode(self, tag='defective'):
        purchase = TestDataFactory.create_purchase(user=self.user, supplier=self.supplier, store=self.store)
        purchase_item = TestDataFactory.create_purchase_item(
            purchase=purchase, product=self.product, quantity=Decimal('1'), unit_price=Decimal('50.00')
        )
        return TestDataFactory.create_barcode(product=self.product, tag=tag, purchase_item=purchase_item)

    def _create_move_out(self, barcode):
        response = self.client.post('/api/v1/defective-products/move-out/', {
            'store': self.store.id,
            'product_ids': [self.product.id],
            'barcode_ids': [barcode.id],
            'reason': 'return_to_supplier',
            'notes': '',
        }, format='json')
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        return response.data['move_outs'][0]

    def test_patch_notes_and_sent_date(self):
        barcode = self._make_barcode()
        move_out = self._create_move_out(barcode)
        response = self.client.patch(f'/api/v1/defective-products/move-outs/{move_out["id"]}/', {
            'notes': 'Box 2, 4 frames',
            'sent_date': '2026-08-20',
        }, format='json')
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data['notes'], 'Box 2, 4 frames')
        self.assertEqual(str(response.data['sent_date']), '2026-08-20')
        self.assertIn('id', response.data)

    def test_add_defective_barcode_to_move_out_invoice(self):
        from backend.catalog.models import DefectiveProductItem
        first = self._make_barcode()
        extra = self._make_barcode()
        move_out = self._create_move_out(first)
        invoice_id = move_out['invoice']

        response = self.client.post(f'/api/v1/pos/invoices/{invoice_id}/items/', {
            'product': self.product.id,
            'quantity': '1',
            'unit_price': '0',
            'line_total': '0',
            'barcode_id': extra.id,
        }, format='json')
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        extra.refresh_from_db()
        self.assertEqual(extra.tag, 'defective')
        self.assertTrue(DefectiveProductItem.objects.filter(barcode=extra, move_out_id=move_out['id']).exists())

        from backend.pos.models import Invoice
        invoice = Invoice.objects.get(pk=invoice_id)
        self.assertEqual(invoice.total, Decimal('100.00'))
        self.assertEqual(invoice.paid_amount, invoice.total)
        self.assertEqual(invoice.due_amount, Decimal('0.00'))

    def test_reject_non_defective_barcode_on_move_out_invoice(self):
        first = self._make_barcode()
        fresh = self._make_barcode(tag='new')
        move_out = self._create_move_out(first)
        invoice_id = move_out['invoice']

        response = self.client.post(f'/api/v1/pos/invoices/{invoice_id}/items/', {
            'product': self.product.id,
            'quantity': '1',
            'unit_price': '0',
            'line_total': '0',
            'barcode_id': fresh.id,
        }, format='json')
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn('defective', str(response.data).lower())

    def test_reject_barcode_already_on_a_move_out(self):
        first = self._make_barcode()
        extra = self._make_barcode()
        first_move_out = self._create_move_out(first)
        self._create_move_out(extra)

        response = self.client.post(f'/api/v1/pos/invoices/{first_move_out["invoice"]}/items/', {
            'product': self.product.id,
            'quantity': '1',
            'unit_price': '0',
            'line_total': '0',
            'barcode_id': extra.id,
        }, format='json')
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn('already', str(response.data).lower())

    def test_reject_barcode_from_different_supplier(self):
        """KS move-out invoice must not accept a barcode purchased from another supplier."""
        other_supplier = TestDataFactory.create_supplier(name='OtherVendor')
        first = self._make_barcode()  # DetailsSupplier
        purchase = TestDataFactory.create_purchase(
            user=self.user, supplier=other_supplier, store=self.store
        )
        purchase_item = TestDataFactory.create_purchase_item(
            purchase=purchase, product=self.product, quantity=Decimal('1'), unit_price=Decimal('50.00')
        )
        other = TestDataFactory.create_barcode(
            product=self.product, tag='defective', purchase_item=purchase_item
        )

        move_out = self._create_move_out(first)
        response = self.client.post(f'/api/v1/pos/invoices/{move_out["invoice"]}/items/', {
            'product': self.product.id,
            'quantity': '1',
            'unit_price': '0',
            'line_total': '0',
            'barcode_id': other.id,
        }, format='json')
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn('belong', str(response.data).lower())
        other.refresh_from_db()
        self.assertEqual(other.tag, 'defective')

    def test_add_same_supplier_barcode_allowed(self):
        """Barcode from the same supplier as the invoice can be added."""
        from backend.catalog.models import DefectiveProductItem

        first = self._make_barcode()
        same_supplier = self._make_barcode()
        move_out = self._create_move_out(first)
        response = self.client.post(f'/api/v1/pos/invoices/{move_out["invoice"]}/items/', {
            'product': self.product.id,
            'quantity': '1',
            'unit_price': '0',
            'line_total': '0',
            'barcode_id': same_supplier.id,
        }, format='json')
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertTrue(
            DefectiveProductItem.objects.filter(
                barcode=same_supplier, move_out_id=move_out['id']
            ).exists()
        )

    def test_remove_barcode_from_move_out_invoice_keeps_defective_tag(self):
        """Removing a line from the supplier invoice must leave the barcode defective."""
        from backend.catalog.models import DefectiveProductItem, DefectiveProductMoveOut
        from backend.pos.models import Invoice, InvoiceItem

        first = self._make_barcode()
        second = self._make_barcode()
        move_out_data = self._create_move_out(first)
        invoice_id = move_out_data['invoice']
        move_out_id = move_out_data['id']

        # Add second barcode so we can remove one without emptying the invoice
        add_resp = self.client.post(f'/api/v1/pos/invoices/{invoice_id}/items/', {
            'product': self.product.id,
            'quantity': '1',
            'unit_price': '0',
            'line_total': '0',
            'barcode_id': second.id,
        }, format='json')
        self.assertEqual(add_resp.status_code, status.HTTP_201_CREATED)

        item_to_remove = InvoiceItem.objects.get(invoice_id=invoice_id, barcode=second)
        response = self.client.delete(
            f'/api/v1/pos/invoices/{invoice_id}/items/{item_to_remove.id}/'
        )
        self.assertEqual(response.status_code, status.HTTP_204_NO_CONTENT)

        second.refresh_from_db()
        self.assertEqual(second.tag, 'defective')
        self.assertFalse(
            DefectiveProductItem.objects.filter(barcode=second, move_out_id=move_out_id).exists()
        )
        self.assertTrue(
            DefectiveProductItem.objects.filter(barcode=first, move_out_id=move_out_id).exists()
        )

        move_out = DefectiveProductMoveOut.objects.get(pk=move_out_id)
        self.assertEqual(move_out.total_items, 1)
        self.assertEqual(move_out.total_loss, Decimal('50.00'))

        invoice = Invoice.objects.get(pk=invoice_id)
        self.assertEqual(invoice.items.count(), 1)
        self.assertEqual(invoice.total, Decimal('50.00'))
        self.assertEqual(invoice.paid_amount, invoice.total)
        self.assertEqual(invoice.due_amount, Decimal('0.00'))

    def test_removed_defective_barcode_can_be_re_added(self):
        """After remove, the still-defective barcode can be added back to the move-out."""
        from backend.catalog.models import DefectiveProductItem
        from backend.pos.models import InvoiceItem

        first = self._make_barcode()
        second = self._make_barcode()
        move_out_data = self._create_move_out(first)
        invoice_id = move_out_data['invoice']

        self.client.post(f'/api/v1/pos/invoices/{invoice_id}/items/', {
            'product': self.product.id,
            'quantity': '1',
            'unit_price': '0',
            'line_total': '0',
            'barcode_id': second.id,
        }, format='json')

        item_to_remove = InvoiceItem.objects.get(invoice_id=invoice_id, barcode=second)
        self.client.delete(f'/api/v1/pos/invoices/{invoice_id}/items/{item_to_remove.id}/')

        re_add = self.client.post(f'/api/v1/pos/invoices/{invoice_id}/items/', {
            'product': self.product.id,
            'quantity': '1',
            'unit_price': '0',
            'line_total': '0',
            'barcode_id': second.id,
        }, format='json')
        self.assertEqual(re_add.status_code, status.HTTP_201_CREATED)
        second.refresh_from_db()
        self.assertEqual(second.tag, 'defective')
        self.assertTrue(
            DefectiveProductItem.objects.filter(
                barcode=second, move_out_id=move_out_data['id']
            ).exists()
        )

    def test_patch_defective_invoice_item_rejected(self):
        """Defective move-out lines can be removed but not quantity/price patched."""
        from backend.pos.models import InvoiceItem

        barcode = self._make_barcode()
        move_out = self._create_move_out(barcode)
        item = InvoiceItem.objects.get(invoice_id=move_out['invoice'], barcode=barcode)
        response = self.client.patch(
            f'/api/v1/pos/invoices/{move_out["invoice"]}/items/{item.id}/',
            {'quantity': '2'},
            format='json',
        )
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn('removed', str(response.data).lower())


class BarcodeLookupPosScanTests(TransactionTestCase):
    """Validate POS-specific lightweight barcode lookup behavior."""

    def setUp(self):
        Barcode.all_objects.all().delete()
        Product.all_objects.all().delete()
        self.client = AuthenticatedAPIClient()
        self.user = TestDataFactory.create_user(is_staff=True)
        self.client.authenticate_user(self.user)
        self.product = TestDataFactory.create_product(name="POS Scan Product", track_inventory=True)
        self.barcode = TestDataFactory.create_barcode_with_purchase(
            user=self.user,
            product=self.product,
            barcode=f"POS-SCAN-{TestDataFactory.random_string(8).upper()}",
            tag='new',
        )

    def test_pos_scan_returns_lightweight_payload(self):
        response = self.client.get(
            f"/api/v1/barcodes/by-barcode/{self.barcode.barcode}/",
            {"barcode_only": "true", "pos_scan": "true", "no_cache": "true"},
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["id"], self.product.id)
        self.assertEqual(response.data["barcode_id"], self.barcode.id)
        self.assertIn("stock_quantity", response.data)
        self.assertIn("available_quantity", response.data)
        self.assertIn("matched_barcode", response.data)
        self.assertEqual(response.data.get("barcodes"), [])
        # Lightweight POS response should not include heavy serializer sections.
        self.assertNotIn("variants", response.data)
        self.assertNotIn("components", response.data)
        self.assertNotIn("supplier_breakdown", response.data)

    def test_regular_barcode_lookup_still_returns_full_product_shape(self):
        response = self.client.get(
            f"/api/v1/barcodes/by-barcode/{self.barcode.barcode}/",
            {"barcode_only": "true", "no_cache": "true"},
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        # Full serializer fields still exist for non-pos callers.
        self.assertIn("variants", response.data)
        self.assertIn("components", response.data)
        self.assertIn("supplier_breakdown", response.data)

    def test_pos_scan_sold_barcode_still_includes_invoice_number(self):
        from backend.pos.models import InvoiceItem

        self.barcode.tag = 'sold'
        self.barcode.save(update_fields=['tag'])

        invoice = TestDataFactory.create_invoice(user=self.user, invoice_type='cash', status='paid')
        InvoiceItem.objects.create(
            invoice=invoice,
            product=self.product,
            barcode=self.barcode,
            quantity=Decimal('1'),
            unit_price=Decimal('0'),
            line_total=Decimal('0'),
        )

        response = self.client.get(
            f"/api/v1/barcodes/by-barcode/{self.barcode.barcode}/",
            {"barcode_only": "true", "pos_scan": "true", "no_cache": "true"},
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data.get("barcode_available"), False)
        self.assertEqual(response.data.get("sold_invoice"), invoice.invoice_number)

    def test_pos_scan_defective_barcode_includes_supplier_and_move_out_metadata(self):
        from backend.catalog.models import DefectiveProductMoveOut, DefectiveProductItem
        from backend.parties.models import Supplier

        store = TestDataFactory.create_store()
        supplier = Supplier.objects.create(name="Delhi Supplier", code="DEL", is_active=True)
        purchase = TestDataFactory.create_purchase(supplier=supplier, store=store, user=self.user)
        self.barcode.tag = 'defective'
        self.barcode.purchase = purchase
        self.barcode.save(update_fields=['tag', 'purchase'])

        move_out = DefectiveProductMoveOut.objects.create(
            move_out_number="MO-DEL-001",
            store=store,
            reason='defective',
            created_by=self.user,
        )
        DefectiveProductItem.objects.create(
            move_out=move_out,
            product=self.product,
            barcode=self.barcode,
            purchase_price=Decimal('100.00'),
        )

        response = self.client.get(
            f"/api/v1/barcodes/by-barcode/{self.barcode.barcode}/",
            {"barcode_only": "true", "pos_scan": "true", "no_cache": "true"},
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data.get("barcode_tag"), "defective")
        self.assertEqual(response.data.get("supplier_id"), supplier.id)
        self.assertEqual(response.data.get("supplier_name"), "Delhi Supplier")
        self.assertEqual(response.data.get("defective_moved_out"), True)
        self.assertEqual(response.data.get("defective_move_out_number"), "MO-DEL-001")
        self.assertIn("purchase_price", response.data)
        self.assertNotIn("variants", response.data)

    def test_pos_scan_variant_defective_barcode_by_lowercase_short_code(self):
        from backend.catalog.models import ProductVariant

        variant = ProductVariant.objects.create(
            product=self.product,
            name="Variant A",
            sku="VAR-A-001",
            is_active=True,
        )
        variant_barcode = Barcode.objects.create(
            product=None,
            variant=variant,
            barcode="FOL-20260318-27786",
            short_code="FOL-27786",
            tag="defective",
        )

        response = self.client.get(
            "/api/v1/barcodes/by-barcode/",
            {
                "barcode": "fol-27786",
                "barcode_only": "true",
                "pos_scan": "true",
                "no_cache": "true",
            },
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data.get("barcode_id"), variant_barcode.id)
        self.assertEqual(response.data.get("barcode_tag"), "defective")
        self.assertEqual(response.data.get("matched_barcode"), "FOL-27786")

    def test_pos_scan_inactive_product_defective_barcode_succeeds(self):
        inactive_product = TestDataFactory.create_product(
            name="Inactive Defective Folder",
            track_inventory=True,
        )
        inactive_product.is_active = False
        inactive_product.save(update_fields=["is_active"])
        defective_barcode = Barcode.objects.create(
            product=inactive_product,
            barcode="FOLD-20260318-0030-3",
            short_code="FOL-27786-INACTIVE",
            tag="defective",
        )

        response = self.client.get(
            "/api/v1/barcodes/by-barcode/",
            {
                "barcode": "fol-27786-inactive",
                "barcode_only": "true",
                "pos_scan": "true",
                "no_cache": "true",
            },
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data.get("barcode_id"), defective_barcode.id)
        self.assertEqual(response.data.get("barcode_tag"), "defective")


class BarcodeLookupSlashAndSpaceTests(TransactionTestCase):
    """Barcodes with slashes must not 404; scanner-inserted spaces are stripped."""

    def setUp(self):
        Barcode.all_objects.all().delete()
        Product.all_objects.all().delete()
        self.client = AuthenticatedAPIClient()
        self.user = TestDataFactory.create_user(is_staff=True)
        self.client.authenticate_user(self.user)
        self.product = TestDataFactory.create_product(name="Slash Barcode Product", track_inventory=True)
        self.barcode = TestDataFactory.create_barcode_with_purchase(
            user=self.user,
            product=self.product,
            barcode="ON/-0185",
            tag='new',
        )

    def test_query_param_lookup_with_slash(self):
        response = self.client.get(
            "/api/v1/barcodes/by-barcode/",
            {"barcode": "ON/-0185", "barcode_only": "true", "pos_scan": "true", "no_cache": "true"},
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["id"], self.product.id)
        self.assertEqual(response.data.get("canonical_barcode"), "ON/-0185")

    def test_query_param_lookup_strips_scanner_space(self):
        response = self.client.get(
            "/api/v1/barcodes/by-barcode/",
            {"barcode": "ON/ -0185", "barcode_only": "true", "pos_scan": "true", "no_cache": "true"},
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["id"], self.product.id)

    def test_path_lookup_with_slash(self):
        response = self.client.get(
            "/api/v1/barcodes/by-barcode/ON/-0185/",
            {"barcode_only": "true", "pos_scan": "true", "no_cache": "true"},
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["id"], self.product.id)

    def test_lookup_strips_spaces_stored_in_db(self):
        spaced = TestDataFactory.create_barcode_with_purchase(
            user=self.user,
            product=self.product,
            barcode="DD -0002",
            tag='new',
        )
        spaced.short_code = "DD -0002"
        spaced.save(update_fields=['short_code'])

        for query in ("DD-0002", "DD -0002", "dd -0002"):
            response = self.client.get(
                "/api/v1/barcodes/by-barcode/",
                {"barcode": query, "barcode_only": "true", "pos_scan": "true", "no_cache": "true"},
            )
            self.assertEqual(response.status_code, status.HTTP_200_OK, msg=query)
            self.assertEqual(response.data["id"], self.product.id)
            self.assertEqual(response.data.get("canonical_barcode"), "DD -0002")


class BarcodeTagTransitionTests(TransactionTestCase):
    """Tag update rules for catalog barcode status changes."""

    def setUp(self):
        Barcode.all_objects.all().delete()
        Product.all_objects.all().delete()
        self.client = AuthenticatedAPIClient()
        self.user = TestDataFactory.create_user(is_staff=True)
        self.client.authenticate_user(self.user)
        self.product = TestDataFactory.create_product(name='Tag Transition Product', track_inventory=True)
        self.barcode = TestDataFactory.create_barcode(product=self.product, tag='new')

    def test_fresh_barcode_can_be_marked_defective(self):
        response = self.client.patch(
            f'/api/v1/barcodes/{self.barcode.id}/update-tag/',
            {'tag': 'defective'},
            format='json',
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.barcode.refresh_from_db()
        self.assertEqual(self.barcode.tag, 'defective')

    def test_fresh_barcode_cannot_be_marked_returned(self):
        response = self.client.patch(
            f'/api/v1/barcodes/{self.barcode.id}/update-tag/',
            {'tag': 'returned'},
            format='json',
        )
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.barcode.refresh_from_db()
        self.assertEqual(self.barcode.tag, 'new')

    def test_bulk_fresh_to_defective(self):
        response = self.client.post(
            '/api/v1/barcodes/bulk-update-tags/',
            {'barcode_ids': [self.barcode.id], 'tag': 'defective'},
            format='json',
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(len(response.data.get('updated_barcodes', [])), 1)
        self.barcode.refresh_from_db()
        self.assertEqual(self.barcode.tag, 'defective')

    def test_cannot_manually_set_sold_tag(self):
        response = self.client.patch(
            f'/api/v1/barcodes/{self.barcode.id}/update-tag/',
            {'tag': 'sold'},
            format='json',
        )
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.barcode.refresh_from_db()
        self.assertEqual(self.barcode.tag, 'new')

        bulk_response = self.client.post(
            '/api/v1/barcodes/bulk-update-tags/',
            {'barcode_ids': [self.barcode.id], 'tag': 'sold'},
            format='json',
        )
        self.assertEqual(bulk_response.status_code, status.HTTP_400_BAD_REQUEST)
        self.barcode.refresh_from_db()
        self.assertEqual(self.barcode.tag, 'new')

    def test_unknown_barcode_can_be_marked_returned(self):
        self.barcode.tag = 'unknown'
        self.barcode.save(update_fields=['tag'])
        response = self.client.post(
            '/api/v1/barcodes/bulk-update-tags/',
            {'barcode_ids': [self.barcode.id], 'tag': 'returned'},
            format='json',
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.barcode.refresh_from_db()
        self.assertEqual(self.barcode.tag, 'returned')
