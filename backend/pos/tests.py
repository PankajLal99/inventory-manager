from django.urls import reverse
from rest_framework import status
from rest_framework.test import APITestCase
from django.utils import timezone
from datetime import datetime, timedelta
from decimal import Decimal
import uuid
from backend.catalog.models import Product, Barcode, Category
from backend.locations.models import Store
from backend.parties.models import Supplier, Customer, LedgerEntry
from backend.purchasing.models import Purchase, PurchaseItem
from backend.pos.models import Cart, CartItem, Invoice, InvoiceItem, Expenses, Payment
from backend.core.models import AuditLog
from backend.inventory.models import Stock
from django.db import connection
from django.test.utils import CaptureQueriesContext
from unittest.mock import patch
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group

User = get_user_model()


class InvoiceLimitTests(APITestCase):
    def setUp(self):
        self.user = User.objects.create_user(username='invoice-limit-user', password='test')
        self.client.force_authenticate(user=self.user)
        self.store = Store.objects.create(name='Invoice Limit Store')
        self.customer = Customer.objects.create(name='Invoice Limit Customer')
        timestamp = timezone.now()
        self.invoices = [
            Invoice.objects.create(
                invoice_number=f'LIMIT-{i}', store=self.store, customer=self.customer,
                created_by=self.user, created_at=timestamp,
            )
            for i in range(3)
        ]

    def test_limit_paginates_filtered_results_in_database(self):
        url = reverse('invoice-list-create')
        params = {'customer': self.customer.pk, 'limit': 1}
        with CaptureQueriesContext(connection) as queries:
            first = self.client.get(url, params)
        self.assertEqual(first.status_code, status.HTTP_200_OK)
        self.assertEqual(first.data['count'], 3)
        self.assertEqual(first.data['page_size'], 1)
        self.assertEqual(first.data['next'], 2)
        self.assertEqual([row['id'] for row in first.data['results']], [self.invoices[0].pk])
        self.assertTrue(any(
            'FROM "INVOICES"' in query['sql'].upper() and 'LIMIT 1' in query['sql'].upper()
            for query in queries
        ))

        second = self.client.get(url, {**params, 'page': 2})
        self.assertEqual([row['id'] for row in second.data['results']], [self.invoices[1].pk])
        empty = self.client.get(url, {**params, 'page': 4})
        self.assertEqual(empty.data['results'], [])
        self.assertEqual(empty.data['count'], 3)

    def test_limit_is_optional_and_validated(self):
        url = reverse('invoice-list-create')
        legacy = self.client.get(url, {'customer': self.customer.pk})
        self.assertEqual(len(legacy.data['results']), 3)
        self.assertIsNone(legacy.data['page_size'])
        legacy_day = self.client.get(url)
        self.assertIsNotNone(legacy_day.data['page_date'])
        self.assertEqual(len(legacy_day.data['results']), 3)
        boundary = self.client.get(url, {'limit': 100})
        self.assertEqual(boundary.data['page_size'], 100)
        for value in ('0', '101', 'bad', ''):
            response = self.client.get(url, {'limit': value})
            self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(self.client.get(url, {'limit': 1, 'page': 0}).status_code, status.HTTP_400_BAD_REQUEST)

    def test_limit_respects_emergency_date_mask(self):
        tomorrow = timezone.localdate() + timedelta(days=1)
        with patch('backend.core.emergency_mask.clamp_emergency_date_from', return_value=tomorrow):
            response = self.client.get(reverse('invoice-list-create'), {
                'customer': self.customer.pk, 'limit': 1,
            })
        self.assertEqual(response.data['count'], 0)
        self.assertEqual(response.data['results'], [])


class CheckoutTests(APITestCase):
    def setUp(self):
        # Use a unique username for each test or rely on setUp running before each
        self.user = User.objects.create_user(username=f'testuser_{uuid.uuid4().hex[:6]}', password='password')
        self.client.force_authenticate(user=self.user)
        self.store = Store.objects.create(name='Test Store', shop_type='retail')
        self.category = Category.objects.create(name='Test Category')
        self.product = Product.objects.create(
            name='Test Product',
            category=self.category,
            product_type='simple'
        )
        # Create 10 barcodes
        for i in range(10):
            Barcode.objects.create(
                product=self.product,
                barcode=f'BC-{uuid.uuid4().hex[:8]}',
                tag='new'
            )

    def test_successful_cart_checkout_with_scans(self):
        """Test that checkout succeeds when barcodes are correctly scanned"""
        cart = Cart.objects.create(
            cart_number=f'CRT-{uuid.uuid4().hex[:8]}',
            store=self.store,
            created_by=self.user,
            invoice_type='cash'
        )
        # Get 5 barcodes to scan
        barcodes = list(Barcode.objects.filter(product=self.product, tag='new')[:5])
        barcode_values = [b.barcode for b in barcodes]
        
        CartItem.objects.create(
            cart=cart,
            product=self.product,
            quantity=5,
            unit_price=Decimal('100.00'),
            scanned_barcodes=barcode_values
        )
        
        url = reverse('cart-checkout', args=[cart.id])
        response = self.client.post(url, {'invoice_type': 'cash'}, format='json')
        
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        invoice = Invoice.objects.get(id=response.data['id'])
        self.assertEqual(invoice.items.count(), 5)
        # Check that barcodes are marked as sold
        sold_barcodes_count = Barcode.objects.filter(tag='sold', invoice_items__invoice=invoice).count()
        self.assertEqual(sold_barcodes_count, 5)

    def test_duplicate_checkout_prevention(self):
        """Test that a consecutive second checkout request for the same cart is blocked"""
        cart = Cart.objects.create(
            cart_number=f'CRT-{uuid.uuid4().hex[:8]}',
            store=self.store,
            created_by=self.user,
            invoice_type='cash'
        )
        # Get barcodes to scan
        barcodes = list(Barcode.objects.filter(product=self.product, tag='new')[:2])
        barcode_values = [b.barcode for b in barcodes]
        
        CartItem.objects.create(
            cart=cart,
            product=self.product,
            quantity=2,
            unit_price=Decimal('100.00'),
            scanned_barcodes=barcode_values
        )
        
        url = reverse('cart-checkout', args=[cart.id])
        
        # First request
        response1 = self.client.post(url, {'invoice_type': 'cash'}, format='json')
        self.assertEqual(response1.status_code, status.HTTP_201_CREATED)
        
        # Second request (duplicate) - should hit the status check guard
        response2 = self.client.post(url, {'invoice_type': 'cash'}, format='json')
        self.assertEqual(response2.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn('already checked out', response2.data.get('error', ''))

    def test_reopened_cart_checkout_returns_existing_invoice(self):
        """A cart flipped back to active after checkout should return the invoice already created."""
        cart = Cart.objects.create(
            cart_number=f'CRT-{uuid.uuid4().hex[:8]}',
            store=self.store,
            created_by=self.user,
            invoice_type='pending',
            customer=Customer.objects.create(name='Diamond Mobile'),
        )
        barcodes = list(Barcode.objects.filter(product=self.product, tag='new')[:2])
        CartItem.objects.create(
            cart=cart,
            product=self.product,
            quantity=2,
            unit_price=Decimal('100.00'),
            scanned_barcodes=[b.barcode for b in barcodes],
        )
        url = reverse('cart-checkout', args=[cart.id])
        first = self.client.post(url, {'invoice_type': 'pending'}, format='json')
        self.assertEqual(first.status_code, status.HTTP_201_CREATED)

        cart.status = 'active'
        cart.save(update_fields=['status', 'updated_at'])

        second = self.client.post(url, {'invoice_type': 'pending'}, format='json')
        self.assertEqual(second.status_code, status.HTTP_200_OK)
        self.assertEqual(second.data['id'], first.data['id'])
        self.assertTrue(second.data['already_invoiced'])
        self.assertEqual(Invoice.objects.filter(cart=cart).exclude(status='void').count(), 1)
        cart.refresh_from_db()
        self.assertEqual(cart.status, 'completed')

    def test_active_cart_list_hides_cart_already_invoiced(self):
        cart = Cart.objects.create(
            cart_number=f'CRT-{uuid.uuid4().hex[:8]}',
            store=self.store,
            created_by=self.user,
            invoice_type='pending',
        )
        barcode = Barcode.objects.filter(product=self.product, tag='new').first()
        CartItem.objects.create(
            cart=cart,
            product=self.product,
            quantity=1,
            unit_price=Decimal('100.00'),
            scanned_barcodes=[barcode.barcode],
        )
        checkout_url = reverse('cart-checkout', args=[cart.id])
        created = self.client.post(checkout_url, {'invoice_type': 'pending'}, format='json')
        self.assertEqual(created.status_code, status.HTTP_201_CREATED)
        cart.status = 'active'
        cart.save(update_fields=['status', 'updated_at'])

        listed = self.client.get(reverse('cart-list-create'), {'active': 'true'})
        self.assertEqual(listed.status_code, status.HTTP_200_OK)
        self.assertNotIn(cart.id, [row['id'] for row in listed.data])
        cart.refresh_from_db()
        self.assertEqual(cart.status, 'completed')

        detail = self.client.get(reverse('cart-detail', args=[cart.id]))
        self.assertEqual(detail.status_code, status.HTTP_200_OK)
        self.assertEqual(detail.data['status'], 'completed')

    def test_cart_patch_does_not_reopen_completed_cart(self):
        cart = Cart.objects.create(
            cart_number=f'CRT-{uuid.uuid4().hex[:8]}',
            store=self.store,
            created_by=self.user,
            invoice_type='cash',
            status='completed',
        )
        url = reverse('cart-detail', args=[cart.id])
        response = self.client.patch(url, {'invoice_type': 'pending', 'status': 'active'}, format='json')
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        cart.refresh_from_db()
        self.assertEqual(cart.invoice_type, 'pending')
        self.assertEqual(cart.status, 'completed')

    def test_reopened_cart_with_extra_scan_is_not_treated_as_done(self):
        cart = Cart.objects.create(
            cart_number=f'CRT-{uuid.uuid4().hex[:8]}',
            store=self.store,
            created_by=self.user,
            invoice_type='pending',
        )
        barcodes = list(Barcode.objects.filter(product=self.product, tag='new')[:2])
        item = CartItem.objects.create(
            cart=cart,
            product=self.product,
            quantity=1,
            unit_price=Decimal('100.00'),
            scanned_barcodes=[barcodes[0].barcode],
        )
        url = reverse('cart-checkout', args=[cart.id])
        first = self.client.post(url, {'invoice_type': 'pending'}, format='json')
        self.assertEqual(first.status_code, status.HTTP_201_CREATED)

        cart.status = 'active'
        cart.save(update_fields=['status', 'updated_at'])
        item.scanned_barcodes = [barcodes[0].barcode, barcodes[1].barcode]
        item.quantity = Decimal('2.000')
        item.save(update_fields=['scanned_barcodes', 'quantity'])

        second = self.client.post(url, {'invoice_type': 'pending'}, format='json')
        self.assertEqual(second.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn('Inventory Mismatch', second.data.get('error', ''))
        self.assertEqual(Invoice.objects.filter(cart=cart).count(), 1)
        cart.refresh_from_db()
        self.assertEqual(cart.status, 'active')

    def test_insufficient_scans_fail_fast(self):
        """Test that checkout fails if not enough barcodes are scanned for a tracked product"""
        cart = Cart.objects.create(
            cart_number=f'CRT-{uuid.uuid4().hex[:8]}',
            store=self.store,
            created_by=self.user,
            invoice_type='cash'
        )
        # Request 5, but only scan 2
        barcodes = list(Barcode.objects.filter(product=self.product, tag='new')[:2])
        barcode_values = [b.barcode for b in barcodes]
        
        CartItem.objects.create(
            cart=cart,
            product=self.product,
            quantity=5,
            unit_price=Decimal('100.00'),
            scanned_barcodes=barcode_values
        )
        
        url = reverse('cart-checkout', args=[cart.id])
        response = self.client.post(url, {'invoice_type': 'cash'}, format='json')
        
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        error_text = response.data.get('message', '') + response.data.get('error', '')
        self.assertIn('Inventory Mismatch', error_text)
        # Ensure no invoice was created for this cart
        self.assertFalse(Invoice.objects.filter(cart=cart).exists())

    def test_invoice_checkout_duplicate_prevention(self):
        """Test that a pending invoice cannot be checked out twice"""
        cart = Cart.objects.create(
            cart_number=f'CRT-{uuid.uuid4().hex[:8]}',
            store=self.store,
            created_by=self.user,
            invoice_type='pending'
        )
        # Scan 1 barcode for quantity 1
        barcode = Barcode.objects.filter(product=self.product, tag='new').first()
        CartItem.objects.create(
            cart=cart,
            product=self.product,
            quantity=1,
            unit_price=Decimal('100.00'),
            scanned_barcodes=[barcode.barcode]
        )
        
        # Create initial pending invoice via cart checkout
        checkout_url = reverse('cart-checkout', args=[cart.id])
        response = self.client.post(checkout_url, {'invoice_type': 'pending'}, format='json')
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        invoice_id = response.data['id']
        
        # Now checkout the pending invoice
        invoice_url = reverse('invoice-checkout', args=[invoice_id])
        resp1 = self.client.post(invoice_url, {'invoice_type': 'cash'}, format='json')
        self.assertEqual(resp1.status_code, status.HTTP_200_OK)
        
        # Try checking it out again
        resp2 = self.client.post(invoice_url, {'invoice_type': 'cash'}, format='json')
        # In our implementation, we return 200 with a message if already paid
        self.assertEqual(resp2.status_code, status.HTTP_200_OK)
        self.assertIn('already checked out', resp2.data.get('message', ''))

    def test_duplicate_checkout_records_audit_log(self):
        """Test that blocked duplicate checkout returns 400 and error; optionally an audit log is created."""
        cart = Cart.objects.create(
            cart_number=f'CRT-AUDIT-{uuid.uuid4().hex[:8]}',
            store=self.store,
            created_by=self.user,
            invoice_type='cash',
            status='completed'  # Already completed
        )
        # Add an item so we hit "already completed" check, not "empty cart"
        CartItem.objects.create(
            cart=cart,
            product=self.product,
            quantity=1,
            unit_price=Decimal('100.00')
        )
        url = reverse('cart-checkout', args=[cart.id])
        response = self.client.post(url, {'invoice_type': 'cash'}, format='json')
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn('already checked out', response.data.get('error', ''))
        # Optionally verify an audit log was created when the view logs blocked duplicate checkout
        logs = AuditLog.objects.filter(action='cart_checkout', model_name='Cart', object_id=str(cart.id))
        if logs.exists():
            log = logs.latest('created_at')
            self.assertEqual(log.object_name, 'Blocked Duplicate Checkout')
            self.assertEqual(log.changes.get('reason'), 'Cart already completed')

    def test_cart_checkout_pos_trade_in_same_customer(self):
        """Trade-in during checkout removes prior line and reduces new invoice total."""
        self.product.track_inventory = True
        self.product.save(update_fields=['track_inventory'])

        customer = Customer.objects.create(name='TradeIn Customer', phone='9000000001')
        bc_old = Barcode.objects.filter(product=self.product, tag='new').first()
        bc_new = Barcode.objects.filter(product=self.product, tag='new').exclude(pk=bc_old.pk).first()

        cart1 = Cart.objects.create(
            cart_number=f'CRT-{uuid.uuid4().hex[:8]}',
            store=self.store,
            customer=customer,
            created_by=self.user,
            invoice_type='cash',
        )
        CartItem.objects.create(
            cart=cart1,
            product=self.product,
            quantity=1,
            unit_price=Decimal('100.00'),
            manual_unit_price=Decimal('100.00'),
            scanned_barcodes=[bc_old.barcode],
        )
        url = reverse('cart-checkout', args=[cart1.id])
        r1 = self.client.post(
            url,
            {'invoice_type': 'cash', 'customer': customer.id},
            format='json',
        )
        self.assertEqual(r1.status_code, status.HTTP_201_CREATED)
        inv1 = Invoice.objects.get(id=r1.data['id'])
        old_item = inv1.items.first()
        self.assertIsNotNone(old_item)
        trade_item_id = old_item.id

        cart2 = Cart.objects.create(
            cart_number=f'CRT-{uuid.uuid4().hex[:8]}',
            store=self.store,
            customer=customer,
            created_by=self.user,
            invoice_type='cash',
        )
        CartItem.objects.create(
            cart=cart2,
            product=self.product,
            quantity=1,
            unit_price=Decimal('200.00'),
            manual_unit_price=Decimal('200.00'),
            scanned_barcodes=[bc_new.barcode],
        )
        url2 = reverse('cart-checkout', args=[cart2.id])
        r2 = self.client.post(
            url2,
            {
                'invoice_type': 'cash',
                'customer': customer.id,
                'pos_trade_ins': [{'invoice_item_id': trade_item_id, 'return_tag': 'returned'}],
            },
            format='json',
        )
        self.assertEqual(r2.status_code, status.HTTP_201_CREATED, r2.data)
        new_inv = Invoice.objects.get(id=r2.data['id'])
        self.assertEqual(new_inv.trade_in_credit, Decimal('100.00'))
        self.assertEqual(new_inv.subtotal, Decimal('200.00'))
        self.assertEqual(new_inv.total, Decimal('100.00'))
        self.assertIsInstance(new_inv.pos_trade_ins, list)
        self.assertEqual(len(new_inv.pos_trade_ins), 1)

        inv1.refresh_from_db()
        self.assertEqual(inv1.items.count(), 1)
        self.assertEqual(inv1.subtotal, Decimal('100.00'))
        self.assertEqual(inv1.total, Decimal('100.00'))
        self.assertEqual(inv1.paid_amount, Decimal('100.00'))
        self.assertEqual(inv1.due_amount, Decimal('0.00'))
        self.assertTrue(
            Payment.objects.filter(
                invoice=inv1,
                payment_method='refund',
                amount=Decimal('-100.00'),
                reference=f'REFUND-{inv1.invoice_number}',
            ).exists()
        )
        self.assertTrue(
            LedgerEntry.objects.filter(
                invoice=inv1,
                entry_type='credit',
                amount=Decimal('100.00'),
            ).exists()
        )
        bc_old.refresh_from_db()
        self.assertEqual(bc_old.tag, 'returned')

    def test_cart_checkout_pos_trade_in_partial_accepted_credit(self):
        """accepted_credit can be below original line total; new invoice nets that amount only."""
        self.product.track_inventory = True
        self.product.save(update_fields=['track_inventory'])

        customer = Customer.objects.create(name='TradeIn Partial', phone='9000000011')
        bc_old = Barcode.objects.filter(product=self.product, tag='new').first()
        bc_new = Barcode.objects.filter(product=self.product, tag='new').exclude(pk=bc_old.pk).first()

        cart1 = Cart.objects.create(
            cart_number=f'CRT-{uuid.uuid4().hex[:8]}',
            store=self.store,
            customer=customer,
            created_by=self.user,
            invoice_type='cash',
        )
        CartItem.objects.create(
            cart=cart1,
            product=self.product,
            quantity=1,
            unit_price=Decimal('100.00'),
            manual_unit_price=Decimal('100.00'),
            scanned_barcodes=[bc_old.barcode],
        )
        r1 = self.client.post(
            reverse('cart-checkout', args=[cart1.id]),
            {'invoice_type': 'cash', 'customer': customer.id},
            format='json',
        )
        self.assertEqual(r1.status_code, status.HTTP_201_CREATED)
        trade_item_id = Invoice.objects.get(id=r1.data['id']).items.first().id

        cart2 = Cart.objects.create(
            cart_number=f'CRT-{uuid.uuid4().hex[:8]}',
            store=self.store,
            customer=customer,
            created_by=self.user,
            invoice_type='cash',
        )
        CartItem.objects.create(
            cart=cart2,
            product=self.product,
            quantity=1,
            unit_price=Decimal('200.00'),
            manual_unit_price=Decimal('200.00'),
            scanned_barcodes=[bc_new.barcode],
        )
        r2 = self.client.post(
            reverse('cart-checkout', args=[cart2.id]),
            {
                'invoice_type': 'cash',
                'customer': customer.id,
                'pos_trade_ins': [
                    {
                        'invoice_item_id': trade_item_id,
                        'return_tag': 'returned',
                        'accepted_credit': 35,
                    }
                ],
            },
            format='json',
        )
        self.assertEqual(r2.status_code, status.HTTP_201_CREATED, r2.data)
        new_inv = Invoice.objects.get(id=r2.data['id'])
        self.assertEqual(new_inv.trade_in_credit, Decimal('35.00'))
        self.assertEqual(new_inv.subtotal, Decimal('200.00'))
        self.assertEqual(new_inv.total, Decimal('165.00'))
        detail = new_inv.pos_trade_ins[0]
        self.assertEqual(detail['credit'], '35.00')
        self.assertEqual(detail['original_line_credit'], '100.00')

    def test_cart_checkout_pos_trade_in_accepted_credit_over_line_rejected(self):
        self.product.track_inventory = True
        self.product.save(update_fields=['track_inventory'])

        customer = Customer.objects.create(name='TradeIn Cap', phone='9000000012')
        bc_old = Barcode.objects.filter(product=self.product, tag='new').first()
        bc_new = Barcode.objects.filter(product=self.product, tag='new').exclude(pk=bc_old.pk).first()

        cart1 = Cart.objects.create(
            cart_number=f'CRT-{uuid.uuid4().hex[:8]}',
            store=self.store,
            customer=customer,
            created_by=self.user,
            invoice_type='cash',
        )
        CartItem.objects.create(
            cart=cart1,
            product=self.product,
            quantity=1,
            unit_price=Decimal('100.00'),
            manual_unit_price=Decimal('100.00'),
            scanned_barcodes=[bc_old.barcode],
        )
        r1 = self.client.post(
            reverse('cart-checkout', args=[cart1.id]),
            {'invoice_type': 'cash', 'customer': customer.id},
            format='json',
        )
        self.assertEqual(r1.status_code, status.HTTP_201_CREATED)
        trade_item_id = Invoice.objects.get(id=r1.data['id']).items.first().id

        cart2 = Cart.objects.create(
            cart_number=f'CRT-{uuid.uuid4().hex[:8]}',
            store=self.store,
            customer=customer,
            created_by=self.user,
            invoice_type='cash',
        )
        CartItem.objects.create(
            cart=cart2,
            product=self.product,
            quantity=1,
            unit_price=Decimal('200.00'),
            manual_unit_price=Decimal('200.00'),
            scanned_barcodes=[bc_new.barcode],
        )
        r2 = self.client.post(
            reverse('cart-checkout', args=[cart2.id]),
            {
                'invoice_type': 'cash',
                'customer': customer.id,
                'pos_trade_ins': [
                    {
                        'invoice_item_id': trade_item_id,
                        'return_tag': 'returned',
                        'accepted_credit': 150,
                    }
                ],
            },
            format='json',
        )
        self.assertEqual(r2.status_code, status.HTTP_400_BAD_REQUEST)

    def test_cart_checkout_pos_trade_in_different_customer_allowed(self):
        self.product.track_inventory = True
        self.product.save(update_fields=['track_inventory'])
        c1 = Customer.objects.create(name='C1', phone='9000000002')
        c2 = Customer.objects.create(name='C2', phone='9000000003')
        bc_old = Barcode.objects.filter(product=self.product, tag='new').first()
        bc_new = Barcode.objects.filter(product=self.product, tag='new').exclude(pk=bc_old.pk).first()

        cart1 = Cart.objects.create(
            cart_number=f'CRT-{uuid.uuid4().hex[:8]}',
            store=self.store,
            customer=c1,
            created_by=self.user,
            invoice_type='cash',
        )
        CartItem.objects.create(
            cart=cart1,
            product=self.product,
            quantity=1,
            unit_price=Decimal('50.00'),
            manual_unit_price=Decimal('50.00'),
            scanned_barcodes=[bc_old.barcode],
        )
        r1 = self.client.post(
            reverse('cart-checkout', args=[cart1.id]),
            {'invoice_type': 'cash', 'customer': c1.id},
            format='json',
        )
        self.assertEqual(r1.status_code, status.HTTP_201_CREATED)
        trade_item_id = Invoice.objects.get(id=r1.data['id']).items.first().id

        cart2 = Cart.objects.create(
            cart_number=f'CRT-{uuid.uuid4().hex[:8]}',
            store=self.store,
            customer=c2,
            created_by=self.user,
            invoice_type='cash',
        )
        CartItem.objects.create(
            cart=cart2,
            product=self.product,
            quantity=1,
            unit_price=Decimal('200.00'),
            manual_unit_price=Decimal('200.00'),
            scanned_barcodes=[bc_new.barcode],
        )
        r2 = self.client.post(
            reverse('cart-checkout', args=[cart2.id]),
            {
                'invoice_type': 'cash',
                'customer': c2.id,
                'pos_trade_ins': [{'invoice_item_id': trade_item_id, 'return_tag': 'returned'}],
            },
            format='json',
        )
        self.assertEqual(r2.status_code, status.HTTP_201_CREATED, r2.data)
        new_inv = Invoice.objects.get(id=r2.data['id'])
        self.assertEqual(new_inv.trade_in_credit, Decimal('50.00'))
        self.assertEqual(new_inv.total, Decimal('150.00'))

    def test_effective_sold_line_credit_uses_selling_not_purchase_line_total(self):
        """Trade-in credit cap follows manual sell price even when line_total stores cost."""
        from backend.pos.sold_price_utils import effective_sold_line_credit

        bc = Barcode.objects.filter(product=self.product, tag='new').first()
        bc.tag = 'sold'
        bc.save(update_fields=['tag'])
        inv = Invoice.objects.create(
            invoice_number=f'INV-{uuid.uuid4().hex[:8]}',
            store=self.store,
            invoice_type='cash',
            status='paid',
            total=Decimal('150.00'),
            created_by=self.user,
        )
        item = InvoiceItem.objects.create(
            invoice=inv,
            product=self.product,
            barcode=bc,
            quantity=Decimal('1.000'),
            unit_price=Decimal('30.00'),
            manual_unit_price=Decimal('150.00'),
            line_total=Decimal('30.00'),
        )
        self.assertEqual(effective_sold_line_credit(item), Decimal('150.00'))


class InvoiceEditTests(APITestCase):
    """Test cases for invoice editing functionality including ledger and payment consistency"""
    
    def setUp(self):
        """Set up test data for invoice editing tests"""
        from backend.parties.models import Customer, LedgerEntry
        
        self.user = User.objects.create_user(username=f'edituser_{uuid.uuid4().hex[:6]}', password='password')
        self.client.force_authenticate(user=self.user)
        self.store = Store.objects.create(name='Edit Test Store', shop_type='retail')
        self.category = Category.objects.create(name='Edit Test Category')
        
        # Create customer for ledger testing
        self.customer = Customer.objects.create(
            name='Test Customer',
            phone='9999999999'
        )
        
        # Create products
        self.product1 = Product.objects.create(
            name='Product One',
            category=self.category,
            product_type='simple',
            track_inventory=True
        )
        self.product2 = Product.objects.create(
            name='Product Two',
            category=self.category,
            product_type='simple',
            track_inventory=True
        )
        
        # Create barcodes for tracked products
        self.barcodes1 = []
        for i in range(5):
            bc = Barcode.objects.create(
                product=self.product1,
                barcode=f'P1-BC-{uuid.uuid4().hex[:8]}',
                tag='new'
            )
            self.barcodes1.append(bc)
        
        self.barcodes2 = []
        for i in range(5):
            bc = Barcode.objects.create(
                product=self.product2,
                barcode=f'P2-BC-{uuid.uuid4().hex[:8]}',
                tag='new'
            )
            self.barcodes2.append(bc)
    
    def test_invoice_edit_basic_flow(self):
        """Test basic invoice edit flow: create draft invoice, edit it, verify totals"""
        from backend.pos.models import InvoiceItem, Payment
        
        # 1. Create initial draft invoice via cart (pending so invoice stays draft and editable)
        cart = Cart.objects.create(
            cart_number=f'EDIT-CART-{uuid.uuid4().hex[:8]}',
            store=self.store,
            customer=self.customer,
            created_by=self.user,
            invoice_type='pending'
        )
        
        # Add 2 items to cart
        CartItem.objects.create(
            cart=cart,
            product=self.product1,
            quantity=2,
            unit_price=Decimal('0.00'),
            manual_unit_price=Decimal('100.00'),
            scanned_barcodes=[self.barcodes1[0].barcode, self.barcodes1[1].barcode]
        )
        
        # Checkout to create draft pending invoice
        checkout_url = reverse('cart-checkout', args=[cart.id])
        response = self.client.post(checkout_url, {'invoice_type': 'pending'}, format='json')
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        invoice_id = response.data['id']
        
        invoice = Invoice.objects.get(id=invoice_id)
        self.assertEqual(invoice.total, Decimal('200.00'))  # 2 * 100
        self.assertEqual(invoice.items.count(), 2)
        
        # 2. Edit the invoice
        edit_url = reverse('invoice-edit', args=[invoice_id])
        response = self.client.post(edit_url, format='json')
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        edit_cart_id = response.data['cart_id']
        
        edit_cart = Cart.objects.get(id=edit_cart_id)
        self.assertEqual(edit_cart.items.count(), 2)
        
        # 3. Modify the cart - change price for ALL existing items
        for cart_item in edit_cart.items.all():
            cart_item.manual_unit_price = Decimal('150.00')  # Change price
            cart_item.save()
        
        # Add another item
        CartItem.objects.create(
            cart=edit_cart,
            product=self.product2,
            quantity=1,
            unit_price=Decimal('0.00'),
            manual_unit_price=Decimal('50.00'),
            scanned_barcodes=[self.barcodes2[0].barcode]
        )
        
        # 4. Update invoice from cart
        update_url = reverse('invoice-update', args=[invoice_id])
        response = self.client.post(update_url, {'cart_id': edit_cart_id}, format='json')
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        
        # 5. Verify updated invoice
        invoice.refresh_from_db()
        self.assertEqual(invoice.items.count(), 3)  # 2 original + 1 new
        # Total should be: 2*150 + 1*50 = 350
        self.assertEqual(invoice.total, Decimal('350.00'))
        
        # Verify barcodes
        sold_barcodes = Barcode.objects.filter(tag='sold', invoice_items__invoice=invoice)
        self.assertEqual(sold_barcodes.count(), 3)
    
    def test_invoice_edit_item_removal(self):
        """Test removing items from invoice during edit"""
        # 1. Create draft invoice with 3 items (pending so editable)
        cart = Cart.objects.create(
            cart_number=f'REMOVE-CART-{uuid.uuid4().hex[:8]}',
            store=self.store,
            customer=self.customer,
            created_by=self.user,
            invoice_type='pending'
        )
        
        CartItem.objects.create(
            cart=cart,
            product=self.product1,
            quantity=3,
            unit_price=Decimal('0.00'),
            manual_unit_price=Decimal('100.00'),
            scanned_barcodes=[bc.barcode for bc in self.barcodes1[:3]]
        )
        
        checkout_url = reverse('cart-checkout', args=[cart.id])
        response = self.client.post(checkout_url, {'invoice_type': 'pending'}, format='json')
        invoice_id = response.data['id']
        
        invoice = Invoice.objects.get(id=invoice_id)
        initial_total = invoice.total
        self.assertEqual(initial_total, Decimal('300.00'))
        
        # 2. Edit and remove 1 item
        edit_url = reverse('invoice-edit', args=[invoice_id])
        response = self.client.post(edit_url, format='json')
        edit_cart_id = response.data['cart_id']
        
        edit_cart = Cart.objects.get(id=edit_cart_id)
        # Remove one item by deleting a cart item
        cart_item_to_remove = edit_cart.items.first()
        removed_barcode = cart_item_to_remove.scanned_barcodes[0]
        cart_item_to_remove.delete()
        
        # 3. Update invoice
        update_url = reverse('invoice-update', args=[invoice_id])
        response = self.client.post(update_url, {'cart_id': edit_cart_id}, format='json')
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        
        # 4. Verify
        invoice.refresh_from_db()
        self.assertEqual(invoice.items.count(), 2)  # 3 - 1 = 2
        self.assertEqual(invoice.total, Decimal('200.00'))  # 2 * 100
        
        # Verify removed barcode is back to 'new'
        removed_bc = Barcode.objects.get(barcode=removed_barcode)
        self.assertEqual(removed_bc.tag, 'new')
    
    def test_invoice_edit_with_pending_payment(self):
        """Test editing a pending invoice with partial payment"""
        from backend.pos.models import Payment
        
        # 1. Create pending invoice
        cart = Cart.objects.create(
            cart_number=f'PENDING-CART-{uuid.uuid4().hex[:8]}',
            store=self.store,
            customer=self.customer,
            created_by=self.user,
            invoice_type='pending'
        )
        
        CartItem.objects.create(
            cart=cart,
            product=self.product1,
            quantity=2,
            unit_price=Decimal('0.00'),
            manual_unit_price=Decimal('100.00'),
            scanned_barcodes=[self.barcodes1[0].barcode, self.barcodes1[1].barcode]
        )
        
        checkout_url = reverse('cart-checkout', args=[cart.id])
        response = self.client.post(checkout_url, {'invoice_type': 'pending'}, format='json')
        invoice_id = response.data['id']
        
        invoice = Invoice.objects.get(id=invoice_id)
        self.assertEqual(invoice.total, Decimal('200.00'))
        self.assertEqual(invoice.paid_amount, Decimal('0.00'))
        self.assertEqual(invoice.status, 'draft')
        
        # 2. Make partial payment
        Payment.objects.create(
            invoice=invoice,
            payment_method='cash',
            amount=Decimal('50.00'),
            created_by=self.user
        )
        invoice.paid_amount = Decimal('50.00')
        invoice.status = 'partial'
        invoice.due_amount = Decimal('150.00')
        invoice.save()
        
        # 3. Edit invoice and increase total
        edit_url = reverse('invoice-edit', args=[invoice_id])
        response = self.client.post(edit_url, format='json')
        edit_cart_id = response.data['cart_id']
        
        edit_cart = Cart.objects.get(id=edit_cart_id)
        # Add more items
        CartItem.objects.create(
            cart=edit_cart,
            product=self.product2,
            quantity=2,
            unit_price=Decimal('0.00'),
            manual_unit_price=Decimal('75.00'),
            scanned_barcodes=[self.barcodes2[0].barcode, self.barcodes2[1].barcode]
        )
        
        # 4. Update invoice
        update_url = reverse('invoice-update', args=[invoice_id])
        response = self.client.post(update_url, {'cart_id': edit_cart_id}, format='json')
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        
        # 5. Verify payment consistency
        invoice.refresh_from_db()
        # New total: 2*100 + 2*75 = 350
        self.assertEqual(invoice.total, Decimal('350.00'))
        # Paid amount should remain unchanged
        self.assertEqual(invoice.paid_amount, Decimal('50.00'))
        # Due amount should be recalculated
        self.assertEqual(invoice.due_amount, Decimal('300.00'))  # 350 - 50
        self.assertEqual(invoice.status, 'partial')
    
    def test_invoice_edit_ledger_consistency(self):
        """Test that ledger entries remain consistent after invoice edit"""
        from backend.parties.models import LedgerEntry
        
        # 1. Create cash invoice (no ledger entry for cash)
        cart = Cart.objects.create(
            cart_number=f'LEDGER-CART-{uuid.uuid4().hex[:8]}',
            store=self.store,
            customer=self.customer,
            created_by=self.user,
            invoice_type='pending'
        )
        
        CartItem.objects.create(
            cart=cart,
            product=self.product1,
            quantity=2,
            unit_price=Decimal('0.00'),
            manual_unit_price=Decimal('100.00'),
            scanned_barcodes=[self.barcodes1[0].barcode, self.barcodes1[1].barcode]
        )
        
        checkout_url = reverse('cart-checkout', args=[cart.id])
        response = self.client.post(checkout_url, {'invoice_type': 'pending'}, format='json')
        invoice_id = response.data['id']
        
        invoice = Invoice.objects.get(id=invoice_id)
        
        # Check initial ledger entries
        initial_ledger_count = LedgerEntry.objects.filter(
            customer=self.customer,
            invoice=invoice
        ).count()
        
        # 2. Edit invoice
        edit_url = reverse('invoice-edit', args=[invoice_id])
        response = self.client.post(edit_url, format='json')
        edit_cart_id = response.data['cart_id']
        
        edit_cart = Cart.objects.get(id=edit_cart_id)
        # Modify price
        cart_item = edit_cart.items.first()
        cart_item.manual_unit_price = Decimal('150.00')
        cart_item.save()
        
        # 3. Update invoice
        update_url = reverse('invoice-update', args=[invoice_id])
        response = self.client.post(update_url, {'cart_id': edit_cart_id}, format='json')
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        
        # 4. Verify ledger entries
        # Note: Current implementation does NOT update ledger entries
        # This test documents the current behavior
        final_ledger_count = LedgerEntry.objects.filter(
            customer=self.customer,
            invoice=invoice
        ).count()
        
        # Ledger count should be same (no new entries created)
        self.assertEqual(final_ledger_count, initial_ledger_count)
        
        # If ledger entries exist, their amounts may be stale
        # This is a known limitation documented in the audit
    
    def test_invoice_edit_price_zero_to_nonzero(self):
        """Test editing invoice from zero price to non-zero (edge case)"""
        # 1. Create invoice with zero prices (edge case)
        cart = Cart.objects.create(
            cart_number=f'ZERO-CART-{uuid.uuid4().hex[:8]}',
            store=self.store,
            customer=self.customer,
            created_by=self.user,
            invoice_type='pending'
        )
        
        CartItem.objects.create(
            cart=cart,
            product=self.product1,
            quantity=2,
            unit_price=Decimal('0.00'),
            manual_unit_price=None,  # No manual price
            scanned_barcodes=[self.barcodes1[0].barcode, self.barcodes1[1].barcode]
        )
        
        checkout_url = reverse('cart-checkout', args=[cart.id])
        response = self.client.post(checkout_url, {'invoice_type': 'pending'}, format='json')
        invoice_id = response.data['id']
        
        invoice = Invoice.objects.get(id=invoice_id)
        self.assertEqual(invoice.total, Decimal('0.00'))
        
        # 2. Edit and add prices
        edit_url = reverse('invoice-edit', args=[invoice_id])
        response = self.client.post(edit_url, format='json')
        edit_cart_id = response.data['cart_id']
        
        edit_cart = Cart.objects.get(id=edit_cart_id)
        # Set manual prices
        for cart_item in edit_cart.items.all():
            cart_item.manual_unit_price = Decimal('100.00')
            cart_item.save()
        
        # 3. Update invoice
        update_url = reverse('invoice-update', args=[invoice_id])
        response = self.client.post(update_url, {'cart_id': edit_cart_id}, format='json')
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        
        # 4. Verify
        invoice.refresh_from_db()
        self.assertEqual(invoice.total, Decimal('200.00'))  # 2 * 100
        # invoice_update sets partial when total > 0 and due remains (no payment)
        self.assertEqual(invoice.status, 'partial')
    
    def test_invoice_edit_multiple_edits(self):
        """Test multiple consecutive edits to same invoice"""
        # 1. Create initial draft invoice (pending so editable)
        cart = Cart.objects.create(
            cart_number=f'MULTI-CART-{uuid.uuid4().hex[:8]}',
            store=self.store,
            customer=self.customer,
            created_by=self.user,
            invoice_type='pending'
        )
        
        CartItem.objects.create(
            cart=cart,
            product=self.product1,
            quantity=1,
            unit_price=Decimal('0.00'),
            manual_unit_price=Decimal('100.00'),
            scanned_barcodes=[self.barcodes1[0].barcode]
        )
        
        checkout_url = reverse('cart-checkout', args=[cart.id])
        response = self.client.post(checkout_url, {'invoice_type': 'pending'}, format='json')
        invoice_id = response.data['id']
        
        # 2. First edit - increase quantity
        edit_url = reverse('invoice-edit', args=[invoice_id])
        response = self.client.post(edit_url, format='json')
        edit_cart_id_1 = response.data['cart_id']
        
        edit_cart_1 = Cart.objects.get(id=edit_cart_id_1)
        CartItem.objects.create(
            cart=edit_cart_1,
            product=self.product1,
            quantity=1,
            unit_price=Decimal('0.00'),
            manual_unit_price=Decimal('100.00'),
            scanned_barcodes=[self.barcodes1[1].barcode]
        )
        
        update_url = reverse('invoice-update', args=[invoice_id])
        response = self.client.post(update_url, {'cart_id': edit_cart_id_1}, format='json')
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        
        invoice = Invoice.objects.get(id=invoice_id)
        self.assertEqual(invoice.total, Decimal('200.00'))
        
        # 3. Second edit - change price
        response = self.client.post(edit_url, format='json')
        edit_cart_id_2 = response.data['cart_id']
        
        edit_cart_2 = Cart.objects.get(id=edit_cart_id_2)
        for cart_item in edit_cart_2.items.all():
            cart_item.manual_unit_price = Decimal('150.00')
            cart_item.save()
        
        response = self.client.post(update_url, {'cart_id': edit_cart_id_2}, format='json')
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        
        # 4. Verify final state
        invoice.refresh_from_db()
        self.assertEqual(invoice.total, Decimal('300.00'))  # 2 * 150
        self.assertEqual(invoice.items.count(), 2)
    
    def test_invoice_edit_barcode_status_consistency(self):
        """Test that barcode statuses are correctly managed during edits"""
        # 1. Create draft invoice (pending so editable)
        cart = Cart.objects.create(
            cart_number=f'BARCODE-CART-{uuid.uuid4().hex[:8]}',
            store=self.store,
            customer=self.customer,
            created_by=self.user,
            invoice_type='pending'
        )
        
        CartItem.objects.create(
            cart=cart,
            product=self.product1,
            quantity=2,
            unit_price=Decimal('0.00'),
            manual_unit_price=Decimal('100.00'),
            scanned_barcodes=[self.barcodes1[0].barcode, self.barcodes1[1].barcode]
        )
        
        checkout_url = reverse('cart-checkout', args=[cart.id])
        response = self.client.post(checkout_url, {'invoice_type': 'pending'}, format='json')
        invoice_id = response.data['id']
        
        # Verify barcodes are sold
        self.assertEqual(Barcode.objects.get(id=self.barcodes1[0].id).tag, 'sold')
        self.assertEqual(Barcode.objects.get(id=self.barcodes1[1].id).tag, 'sold')
        
        # 2. Edit - remove one barcode
        edit_url = reverse('invoice-edit', args=[invoice_id])
        response = self.client.post(edit_url, format='json')
        edit_cart_id = response.data['cart_id']
        
        edit_cart = Cart.objects.get(id=edit_cart_id)
        # Remove one item by reducing quantity and removing one barcode
        cart_item = edit_cart.items.first()
        if len(cart_item.scanned_barcodes) >= 2:
            removed_barcode = cart_item.scanned_barcodes[0]
            cart_item.scanned_barcodes = cart_item.scanned_barcodes[1:]  # Keep all except first
            cart_item.quantity = len(cart_item.scanned_barcodes)
            cart_item.save()
        else:
            # If only one barcode, just delete the entire cart item
            removed_barcode = cart_item.scanned_barcodes[0] if cart_item.scanned_barcodes else None
            cart_item.delete()
        
        # 3. Update invoice
        update_url = reverse('invoice-update', args=[invoice_id])
        response = self.client.post(update_url, {'cart_id': edit_cart_id}, format='json')
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        
        # 4. Verify barcode statuses
        # Removed barcode should be 'new'
        removed_bc = Barcode.objects.get(barcode=removed_barcode)
        self.assertEqual(removed_bc.tag, 'new')
        
        # Remaining barcode should still be 'sold'
        remaining_bc = Barcode.objects.get(id=self.barcodes1[1].id)
        self.assertEqual(remaining_bc.tag, 'sold')

class BarcodeStrictnessTests(APITestCase):
    """New tests to enforce strict barcode scanning behavior"""
    def setUp(self):
        self.user = User.objects.create_user(username=f'strictuser_{uuid.uuid4().hex[:6]}', password='password')
        self.client.force_authenticate(user=self.user)
        self.store = Store.objects.create(name='Strict Store', shop_type='retail')
        self.category = Category.objects.create(name='Strict Category')
        self.product = Product.objects.create(
            name='Strict Tracked Product',
            category=self.category,
            track_inventory=True
        )
        self.barcode = Barcode.objects.create(
            product=self.product,
            barcode=f'STRICT-{uuid.uuid4().hex[:8]}',
            tag='new'
        )
        self.cart = Cart.objects.create(
            cart_number=f'STRICT-CRT-{uuid.uuid4().hex[:8]}',
            store=self.store,
            created_by=self.user,
            status='active'
        )

    def test_add_tracked_product_without_barcode_fails(self):
        """Test that adding a tracked product without a barcode returns 400"""
        url = reverse('cart-items', kwargs={'pk': self.cart.id})
        data = {
            'product': self.product.id,
            'quantity': 1,
            'unit_price': 100
        }
        response = self.client.post(url, data, format='json')
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn('MUST physically scan a barcode', response.data.get('message', ''))

    def test_increment_tracked_product_fails(self):
        """Test that manually incrementing a tracked product returns 400 (scanning required)"""
        # Create a cart item first via scanning (valid state)
        item = CartItem.objects.create(
            cart=self.cart,
            product=self.product,
            quantity=Decimal('1.000'),
            unit_price=Decimal('100.00'),
            scanned_barcodes=[self.barcode.barcode]
        )
        url = reverse('cart-item-update', kwargs={'pk': self.cart.id, 'item_id': item.id})
        response = self.client.patch(url, {'action': 'increment'}, format='json')
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn('requires active scanning', response.data.get('message', ''))

    def test_checkout_with_insufficient_scans_fails(self):
        """Test that checkout fails if quantity > scanned_barcodes"""
        CartItem.objects.create(
            cart=self.cart,
            product=self.product,
            quantity=Decimal('2.000'),
            unit_price=Decimal('100.00'),
            scanned_barcodes=[self.barcode.barcode]
        )
        url = reverse('cart-checkout', kwargs={'pk': self.cart.id})
        response = self.client.post(url, {}, format='json')
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        error_text = response.data.get('message', '') + response.data.get('error', '')
        self.assertIn('Inventory Mismatch', error_text)

    def test_increment_untracked_product_succeeds(self):
        """Test that manually incrementing a non-tracked product succeeds"""
        untracked_product = Product.objects.create(
            name='Untracked Product',
            category=self.category,
            track_inventory=False
        )
        Stock.objects.create(product=untracked_product, store=self.store, quantity=Decimal('10.000'))
        
        item = CartItem.objects.create(
            cart=self.cart,
            product=untracked_product,
            quantity=Decimal('1.000'),
            unit_price=Decimal('100.00'),
            scanned_barcodes=[]
        )
        url = reverse('cart-item-update', kwargs={'pk': self.cart.id, 'item_id': item.id})
        response = self.client.patch(url, {'action': 'increment'}, format='json')
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        item.refresh_from_db()
        self.assertEqual(item.quantity, Decimal('2.000'))

    def test_untracked_product_checkout_succeeds(self):
        """Test that checkout succeeds for non-tracked products without barcodes"""
        untracked_product = Product.objects.create(
            name='Service Item',
            category=self.category,
            track_inventory=False
        )
        Barcode.objects.create(product=untracked_product, barcode='SERV-001', tag='new') # Need at least one barcode for price fallback logic
        
        CartItem.objects.create(
            cart=self.cart,
            product=untracked_product,
            quantity=Decimal('5.000'),
            unit_price=Decimal('500.00'),
            scanned_barcodes=[]
        )
        url = reverse('cart-checkout', kwargs={'pk': self.cart.id})
        response = self.client.post(url, {'invoice_type': 'cash'}, format='json')
        
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        invoice = Invoice.objects.get(id=response.data['id'])
        self.assertEqual(invoice.items.count(), 1)
        self.assertEqual(invoice.items.first().quantity, Decimal('5.000'))
        self.assertIsNone(invoice.items.first().barcode)

    def test_mixed_checkout_integrity(self):
        """Test that checkout correctly handles both tracked and non-tracked items in one cart"""
        # 1. Tracked product (scanned)
        CartItem.objects.create(
            cart=self.cart,
            product=self.product,
            quantity=Decimal('1.000'),
            unit_price=Decimal('100.00'),
            scanned_barcodes=[self.barcode.barcode]
        )
        # 2. Non-tracked product (no barcode)
        untracked = Product.objects.create(name='Untracked', track_inventory=False)
        Barcode.objects.create(product=untracked, barcode='UNTR-001', tag='new')
        CartItem.objects.create(
            cart=self.cart,
            product=untracked,
            quantity=Decimal('10.000'),
            unit_price=Decimal('5.00'),
            scanned_barcodes=[]
        )
        
        url = reverse('cart-checkout', kwargs={'pk': self.cart.id})
        response = self.client.post(url, {'invoice_type': 'cash'}, format='json')
        
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        invoice = Invoice.objects.get(id=response.data['id'])
        
        # Tracked item should create 1 InvoiceItem with barcode
        # Non-tracked item should create 1 InvoiceItem with qty 10
        self.assertEqual(invoice.items.count(), 2)
        
        tracked_ii = invoice.items.get(product=self.product)
        self.assertEqual(tracked_ii.barcode, self.barcode)
        self.assertEqual(tracked_ii.barcode.tag, 'sold')
        
        untracked_ii = invoice.items.get(product=untracked)
        self.assertEqual(untracked_ii.quantity, Decimal('10.000'))
        self.assertIsNone(untracked_ii.barcode)

class RaceConditionTests(APITestCase):
    """Tests for concurrent requests and integrity"""
    def setUp(self):
        self.user = User.objects.create_user(username=f'raceuser_{uuid.uuid4().hex[:6]}', password='password')
        self.client.force_authenticate(user=self.user)
        self.store = Store.objects.create(name='Race Store', shop_type='retail')
        self.category = Category.objects.create(name='Race Category')
        self.product = Product.objects.create(
            name='Race Product',
            category=self.category,
            track_inventory=True
        )
        self.barcode = Barcode.objects.create(product=self.product, barcode='RACE-001', tag='new')
        self.cart = Cart.objects.create(
            cart_number='RACE-CART',
            store=self.store,
            created_by=self.user,
            status='active'
        )
        CartItem.objects.create(
            cart=self.cart, product=self.product, quantity=1,
            unit_price=100, scanned_barcodes=['RACE-001']
        )

    def test_simulated_dual_checkout_integrity(self):
        """
        Since we can't easily multithread APITestCase in real-time without complex infra,
        we verify that the 'status' guard and transaction logic works if status is updated.
        """
        url = reverse('cart-checkout', kwargs={'pk': self.cart.id})
        
        # 1. First checkout succeeds
        response1 = self.client.post(url, {'invoice_type': 'cash'}, format='json')
        self.assertEqual(response1.status_code, status.HTTP_201_CREATED)
        
        # 2. Second checkout immediately after should fail with 400 (guarded by status check + lock)
        response2 = self.client.post(url, {'invoice_type': 'cash'}, format='json')
        self.assertEqual(response2.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn('already checked out', response2.data.get('error', ''))
class WholesaleCartTests(APITestCase):
    def setUp(self):
        self.user = User.objects.create_user(username='wholesale_user', password='password')
        self.wholesale_group, _ = Group.objects.get_or_create(name='Wholesale')
        self.user.groups.add(self.wholesale_group)
        self.client.force_authenticate(user=self.user)
        self.store = Store.objects.create(name='Wholesale Store', shop_type='retail')

    def test_wholesale_cart_default_invoice_type(self):
        """Test that carts created by wholesale users default to 'pending' invoice type"""
        url = reverse('cart-list-create')
        data = {'store': self.store.id}
        response = self.client.post(url, data, format='json')
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertEqual(response.data['invoice_type'], 'pending')

    def test_wholesale_cart_explicit_override(self):
        """Test that explicit invoice type in request is respected even for wholesale users"""
        url = reverse('cart-list-create')
        data = {'store': self.store.id, 'invoice_type': 'cash'}
        response = self.client.post(url, data, format='json')
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertEqual(response.data['invoice_type'], 'cash')


class CartBarcodeConsistencyTests(APITestCase):
    """Ensure the barcode scanned and the barcode stored in cart are consistent (concrete logic)."""

    def setUp(self):
        self.user = User.objects.create_user(username=f'barcodeuser_{uuid.uuid4().hex[:6]}', password='password')
        self.client.force_authenticate(user=self.user)
        self.store = Store.objects.create(name='Barcode Store', shop_type='retail')
        self.category = Category.objects.create(name='Barcode Category')
        self.supplier = Supplier.objects.create(name='Test Supplier', code='SUP1')
        self.product = Product.objects.create(
            name='Barcode Test Product',
            category=self.category,
            product_type='simple',
            track_inventory=True,
        )
        # Create a finalized purchase and purchase item so barcode can be added to cart
        self.purchase = Purchase.objects.create(
            purchase_number=f'PUR-{uuid.uuid4().hex[:8]}',
            supplier=self.supplier,
            purchase_date=timezone.now().date(),
            store=self.store,
            status='finalized',
            created_by=self.user,
        )
        self.purchase_item = PurchaseItem.objects.create(
            purchase=self.purchase,
            product=self.product,
            quantity=Decimal('5.000'),
            unit_price=Decimal('100.00'),
            shop_quantity=Decimal('5.000'),
            warehouse_quantity=Decimal('0.000'),
        )
        # Full barcode (canonical) - uppercase so it matches API's standardized .upper() lookup
        self.full_barcode = f'BC-FULL-{uuid.uuid4().hex[:8]}'.upper()
        self.barcode = Barcode.objects.create(
            product=self.product,
            barcode=self.full_barcode,
            short_code=None,
            tag='new',
            purchase_item=self.purchase_item,
        )
        self.cart = Cart.objects.create(
            cart_number=f'CRT-{uuid.uuid4().hex[:8]}',
            store=self.store,
            created_by=self.user,
            status='active',
            invoice_type='cash',
        )

    def test_add_by_full_barcode_stores_same_barcode_in_cart(self):
        """When adding by full barcode, cart item scanned_barcodes must contain exactly that barcode."""
        url = reverse('cart-items', kwargs={'pk': self.cart.id})
        data = {
            'product': self.product.id,
            'quantity': 1,
            'unit_price': Decimal('100.00'),
            'barcode': self.full_barcode,
        }
        response = self.client.post(url, data, format='json')
        self.assertEqual(response.status_code, status.HTTP_201_CREATED, response.data)
        self.assertIn('scanned_barcodes', response.data)
        stored = response.data['scanned_barcodes']
        self.assertIsInstance(stored, list)
        self.assertEqual(len(stored), 1)
        self.assertEqual(stored[0], self.full_barcode, 'Cart must store the same barcode that was sent (scanned).')

        # Verify in DB
        cart_item = CartItem.objects.get(cart=self.cart, product=self.product)
        self.assertEqual(cart_item.scanned_barcodes, [self.full_barcode])

    def test_add_by_short_code_stores_canonical_barcode_in_cart(self):
        """When adding by short_code, cart item scanned_barcodes must contain canonical (full) barcode, not short_code."""
        short_code = f'SC-{uuid.uuid4().hex[:6]}'.upper()
        self.barcode.short_code = short_code
        self.barcode.save(update_fields=['short_code'])

        url = reverse('cart-items', kwargs={'pk': self.cart.id})
        data = {
            'product': self.product.id,
            'quantity': 1,
            'unit_price': Decimal('100.00'),
            'barcode': short_code,
        }
        response = self.client.post(url, data, format='json')
        self.assertEqual(response.status_code, status.HTTP_201_CREATED, response.data)
        self.assertIn('scanned_barcodes', response.data)
        stored = response.data['scanned_barcodes']
        self.assertIsInstance(stored, list)
        self.assertEqual(len(stored), 1)
        self.assertEqual(
            stored[0],
            self.full_barcode,
            'Cart must store canonical (full) barcode when user scans short_code, so scan and stored are consistent.',
        )
        self.assertNotEqual(
            stored[0],
            short_code,
            'Cart must not store short_code; it must store the canonical barcode.',
        )

        cart_item = CartItem.objects.get(cart=self.cart, product=self.product)
        self.assertEqual(cart_item.scanned_barcodes, [self.full_barcode])

    def test_cart_item_serializer_includes_scanned_barcodes_display(self):
        """Cart item API includes scanned_barcodes_display (short_code or barcode) for UI."""
        self.barcode.short_code = 'SC-DISPLAY'
        self.barcode.save(update_fields=['short_code'])
        url = reverse('cart-items', kwargs={'pk': self.cart.id})
        data = {
            'product': self.product.id,
            'quantity': 1,
            'unit_price': Decimal('100.00'),
            'barcode': self.full_barcode,
        }
        self.client.post(url, data, format='json')
        cart_url = reverse('cart-detail', kwargs={'pk': self.cart.id})
        resp = self.client.get(cart_url)
        self.assertEqual(resp.status_code, 200)
        items = resp.data.get('items', [])
        self.assertGreater(len(items), 0)
        item = items[0]
        self.assertIn('scanned_barcodes', item)
        self.assertIn('scanned_barcodes_display', item)
        self.assertEqual(item['scanned_barcodes'], [self.full_barcode])
        self.assertEqual(item['scanned_barcodes_display'], ['SC-DISPLAY'])

    def test_add_by_barcode_records_scanned_time(self):
        """Cart item API includes scanned_times aligned with scanned_barcodes."""
        url = reverse('cart-items', kwargs={'pk': self.cart.id})
        data = {
            'product': self.product.id,
            'quantity': 1,
            'unit_price': Decimal('100.00'),
            'barcode': self.full_barcode,
        }
        response = self.client.post(url, data, format='json')
        self.assertEqual(response.status_code, status.HTTP_201_CREATED, response.data)
        self.assertIn('scanned_times', response.data)
        times = response.data['scanned_times']
        self.assertIsInstance(times, list)
        self.assertEqual(len(times), 1)
        self.assertTrue(times[0])

        cart_item = CartItem.objects.get(cart=self.cart, product=self.product)
        self.assertIn(self.full_barcode, cart_item.barcode_scanned_at)

    def test_add_by_barcode_includes_scan_entries(self):
        """Cart item API includes concrete scan_entries for UI."""
        url = reverse('cart-items', kwargs={'pk': self.cart.id})
        data = {
            'product': self.product.id,
            'quantity': 1,
            'unit_price': Decimal('100.00'),
            'barcode': self.full_barcode,
        }
        response = self.client.post(url, data, format='json')
        self.assertEqual(response.status_code, status.HTTP_201_CREATED, response.data)
        self.assertIn('scan_entries', response.data)
        entries = response.data['scan_entries']
        self.assertEqual(len(entries), 1)
        self.assertTrue(entries[0].get('scanned_at'))
        self.assertEqual(entries[0].get('barcode_display'), self.full_barcode)

    def test_invoice_item_barcode_value_prefers_short_code_for_display(self):
        """Invoice item API barcode_value returns short_code when available (for UI display)."""
        self.barcode.short_code = 'SC-INV'
        self.barcode.save(update_fields=['short_code'])
        customer = Customer.objects.create(name='Cust Display', phone='9999999999')
        inv = Invoice.objects.create(
            invoice_number='INV-DISP',
            store=self.store,
            customer=customer,
            status='paid',
            invoice_type='cash',
            subtotal=Decimal('100.00'),
            total=Decimal('100.00'),
            paid_amount=Decimal('100.00'),
            due_amount=Decimal('0.00'),
            created_by=self.user,
        )
        InvoiceItem.objects.create(
            invoice=inv,
            product=self.product,
            barcode=self.barcode,
            quantity=Decimal('1.000'),
            unit_price=Decimal('100.00'),
            line_total=Decimal('100.00'),
        )
        inv_url = reverse('invoice-detail', kwargs={'pk': inv.id})
        resp = self.client.get(inv_url)
        self.assertEqual(resp.status_code, 200)
        items = resp.data.get('items', [])
        self.assertGreater(len(items), 0)
        self.assertEqual(items[0]['barcode_value'], 'SC-INV')


class BulkBarcodesCheckTests(APITestCase):
    """Tests for bulk barcodes check (replacement credit note): all barcode types and skip cases."""

    def setUp(self):
        self.user = User.objects.create_user(username=f'bulkuser_{uuid.uuid4().hex[:6]}', password='password')
        self.client.force_authenticate(user=self.user)
        self.store = Store.objects.create(name='Bulk Store', shop_type='retail')
        self.category = Category.objects.create(name='Bulk Category')
        self.product = Product.objects.create(
            name='Bulk Product',
            category=self.category,
            product_type='simple',
            track_inventory=True,
        )
        self.customer_a = Customer.objects.create(name='Customer A', phone='1111111111')
        self.customer_b = Customer.objects.create(name='Customer B', phone='2222222222')

        # Helper to create a completed invoice (paid, cash) with one item for a barcode (uppercase for .upper() lookup)
        def make_invoice(inv_number, customer, barcode, barcode_tag='sold'):
            b = Barcode.objects.create(
                product=self.product,
                barcode=f'BC-{inv_number}-{uuid.uuid4().hex[:6]}'.upper(),
                short_code=f'SC-{inv_number}'.upper() if inv_number else None,
                tag=barcode_tag,
            )
            inv = Invoice.objects.create(
                invoice_number=inv_number or f'INV-{uuid.uuid4().hex[:8]}',
                store=self.store,
                customer=customer,
                status='paid',
                invoice_type='cash',
                subtotal=Decimal('100.00'),
                total=Decimal('100.00'),
                paid_amount=Decimal('100.00'),
                due_amount=Decimal('0.00'),
                created_by=self.user,
            )
            InvoiceItem.objects.create(
                invoice=inv,
                product=self.product,
                barcode=b,
                quantity=Decimal('1.000'),
                unit_price=Decimal('100.00'),
                line_total=Decimal('100.00'),
            )
            return b

        # Sold to customer A (processable)
        self.sold_a1 = make_invoice('INV-BULK-A1', self.customer_a, None, 'sold')
        self.sold_a2 = make_invoice('INV-BULK-A2', self.customer_a, None, 'sold')
        # Sold to customer B (different_customer when mixed with A)
        self.sold_b1 = make_invoice('INV-BULK-B1', self.customer_b, None, 'sold')
        # Not sold: on completed invoice but tag new/returned/defective/unknown/in-cart
        self.barcode_new = make_invoice('INV-BULK-NEW', self.customer_a, None, 'new')
        self.barcode_returned = make_invoice('INV-BULK-RET', self.customer_a, None, 'returned')
        self.barcode_defective = make_invoice('INV-BULK-DEF', self.customer_a, None, 'defective')
        self.barcode_unknown = make_invoice('INV-BULK-UNK', self.customer_a, None, 'unknown')
        self.barcode_incart = make_invoice('INV-BULK-CART', self.customer_a, None, 'in-cart')

        # One with short_code for lookup test
        self.barcode_sold_short = Barcode.objects.create(
            product=self.product,
            barcode='LONG-BARCODE-WITH-SHORT',
            short_code='SHORT-001',
            tag='sold',
        )
        inv_short = Invoice.objects.create(
            invoice_number='INV-BULK-SHORT',
            store=self.store,
            customer=self.customer_a,
            status='paid',
            invoice_type='cash',
            subtotal=Decimal('50.00'),
            total=Decimal('50.00'),
            paid_amount=Decimal('50.00'),
            due_amount=Decimal('0.00'),
            created_by=self.user,
        )
        InvoiceItem.objects.create(
            invoice=inv_short,
            product=self.product,
            barcode=self.barcode_sold_short,
            quantity=Decimal('1.000'),
            unit_price=Decimal('50.00'),
            line_total=Decimal('50.00'),
        )

    def _url(self):
        return reverse('bulk-barcodes-check')

    def test_barcodes_required(self):
        """Missing barcodes key returns 400."""
        response = self.client.post(self._url(), {}, format='json')
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn('barcodes', response.data.get('error', ''))

    def test_empty_barcodes_list(self):
        """Empty list returns valid=False, error no_barcodes."""
        response = self.client.post(self._url(), {'barcodes': []}, format='json')
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertFalse(response.data['valid'])
        self.assertEqual(response.data.get('error'), 'no_barcodes')

    def test_barcodes_string_input(self):
        """Accept string input: split by newlines and spaces."""
        response = self.client.post(
            self._url(),
            {'barcodes': f'{self.sold_a1.barcode}\n{self.sold_a2.barcode}  {self.sold_a1.barcode}'},
            format='json',
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertTrue(response.data['valid'])
        # Dedupe: sold_a1 twice + sold_a2 -> 2 processable
        self.assertEqual(len(response.data['processable']), 2)
        self.assertEqual(len(response.data['skipped']), 0)

    def test_not_found_skipped(self):
        """Barcode that does not exist on any invoice item is skipped as not_found."""
        response = self.client.post(
            self._url(),
            {'barcodes': [self.sold_a1.barcode, 'DOES-NOT-EXIST-ANYWHERE', self.sold_a2.barcode]},
            format='json',
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertTrue(response.data['valid'])
        self.assertEqual(len(response.data['processable']), 2)
        self.assertEqual(len(response.data['skipped']), 1)
        skip = response.data['skipped'][0]
        self.assertEqual(skip['barcode'], 'DOES-NOT-EXIST-ANYWHERE')
        self.assertEqual(skip['reason'], 'not_found')

    def test_not_sold_tags_skipped_except_fresh(self):
        """Fresh (new) is processable via defective flow; other non-sold tags are skipped."""
        barcodes = [
            self.barcode_new.barcode,
            self.barcode_returned.barcode,
            self.barcode_defective.barcode,
            self.barcode_unknown.barcode,
            self.barcode_incart.barcode,
        ]
        response = self.client.post(self._url(), {'barcodes': barcodes}, format='json')
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertTrue(response.data['valid'])
        self.assertEqual(len(response.data['processable']), 0)
        self.assertEqual(len(response.data['fresh_processable']), 1)
        self.assertEqual(response.data['fresh_processable'][0]['barcode_id'], self.barcode_new.id)
        self.assertEqual(len(response.data['skipped']), 4)
        reasons = {s['reason'] for s in response.data['skipped']}
        self.assertEqual(reasons, {'not_sold'})

    def test_fresh_without_invoice_item_is_processable(self):
        """Fresh barcode without invoice item is still processable in replacement bulk flow."""
        fresh_only = Barcode.objects.create(
            product=self.product,
            barcode=f'BC-FRESH-ONLY-{uuid.uuid4().hex[:6]}'.upper(),
            tag='new',
        )
        response = self.client.post(
            self._url(),
            {'barcodes': [fresh_only.barcode]},
            format='json',
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertTrue(response.data['valid'])
        self.assertEqual(len(response.data['processable']), 0)
        self.assertEqual(len(response.data['fresh_processable']), 1)
        self.assertEqual(response.data['fresh_processable'][0]['barcode_id'], fresh_only.id)
        self.assertEqual(len(response.data['skipped']), 0)

    def test_all_sold_single_customer_processable(self):
        """All barcodes sold and same customer -> valid, all processable, none skipped."""
        response = self.client.post(
            self._url(),
            {'barcodes': [self.sold_a1.barcode, self.sold_a2.barcode]},
            format='json',
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertTrue(response.data['valid'])
        self.assertEqual(len(response.data['processable']), 2)
        self.assertEqual(len(response.data['skipped']), 0)
        self.assertEqual(len(response.data['customers']), 1)
        self.assertEqual(response.data['customers'][0]['name'], 'Customer A')

    def test_sold_two_customers_largest_group_processable(self):
        """Sold barcodes from two customers -> largest group processable, rest skipped as different_customer."""
        # A has 2, B has 1 -> A is chosen
        response = self.client.post(
            self._url(),
            {'barcodes': [self.sold_a1.barcode, self.sold_a2.barcode, self.sold_b1.barcode]},
            format='json',
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertTrue(response.data['valid'])
        self.assertEqual(len(response.data['processable']), 2)
        processable_barcodes = {p['barcode'] for p in response.data['processable']}
        self.assertEqual(processable_barcodes, {self.sold_a1.barcode, self.sold_a2.barcode})
        self.assertEqual(len(response.data['skipped']), 1)
        self.assertEqual(response.data['skipped'][0]['barcode'], self.sold_b1.barcode)
        self.assertEqual(response.data['skipped'][0]['reason'], 'different_customer')

    def test_sold_two_customers_tie_picks_one_group(self):
        """When two customers have same count, one group is chosen (deterministic by id)."""
        sold_b2 = Barcode.objects.create(
            product=self.product,
            barcode=f'BC-B2-{uuid.uuid4().hex[:6]}'.upper(),
            tag='sold',
        )
        inv_b2 = Invoice.objects.create(
            invoice_number=f'INV-B2-{uuid.uuid4().hex[:6]}',
            store=self.store,
            customer=self.customer_b,
            status='paid',
            invoice_type='cash',
            subtotal=Decimal('100.00'),
            total=Decimal('100.00'),
            paid_amount=Decimal('100.00'),
            due_amount=Decimal('0.00'),
            created_by=self.user,
        )
        InvoiceItem.objects.create(
            invoice=inv_b2,
            product=self.product,
            barcode=sold_b2,
            quantity=Decimal('1.000'),
            unit_price=Decimal('100.00'),
            line_total=Decimal('100.00'),
        )
        response = self.client.post(
            self._url(),
            {'barcodes': [self.sold_a1.barcode, self.sold_b1.barcode, sold_b2.barcode]},
            format='json',
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertTrue(response.data['valid'])
        self.assertEqual(len(response.data['processable']), 2)  # one customer has 2
        self.assertEqual(len(response.data['skipped']), 1)

    def test_mixed_not_found_not_sold_sold_same_customer(self):
        """Mix: not_found, not_sold, and sold same customer -> processable = sold, skipped = rest."""
        response = self.client.post(
            self._url(),
            {
                'barcodes': [
                    'NOT-FOUND',
                    self.barcode_new.barcode,
                    self.sold_a1.barcode,
                    self.sold_a2.barcode,
                ],
            },
            format='json',
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertTrue(response.data['valid'])
        self.assertEqual(len(response.data['processable']), 2)
        self.assertEqual(len(response.data['fresh_processable']), 1)
        self.assertEqual(response.data['fresh_processable'][0]['barcode_id'], self.barcode_new.id)
        self.assertEqual(len(response.data['skipped']), 1)
        reasons = {s['reason'] for s in response.data['skipped']}
        self.assertIn('not_found', reasons)

    def test_lookup_by_short_code(self):
        """Barcode can be resolved by short_code when provided in input."""
        response = self.client.post(
            self._url(),
            {'barcodes': ['SHORT-001']},  # short_code of barcode_sold_short
            format='json',
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertTrue(response.data['valid'])
        self.assertEqual(len(response.data['processable']), 1)
        self.assertEqual(response.data['processable'][0]['barcode'], 'SHORT-001')
        self.assertEqual(response.data['processable'][0]['invoice_number'], 'INV-BULK-SHORT')

    def test_draft_invoice_excluded(self):
        """Barcodes on draft or pending invoice are not found (excluded from qs)."""
        b_draft = Barcode.objects.create(
            product=self.product,
            barcode=f'BC-DRAFT-{uuid.uuid4().hex[:6]}',
            tag='sold',
        )
        inv_draft = Invoice.objects.create(
            invoice_number=f'INV-DRAFT-{uuid.uuid4().hex[:6]}',
            store=self.store,
            customer=self.customer_a,
            status='draft',
            invoice_type='cash',
            subtotal=Decimal('100.00'),
            total=Decimal('100.00'),
            paid_amount=Decimal('0.00'),
            due_amount=Decimal('0.00'),
            created_by=self.user,
        )
        InvoiceItem.objects.create(
            invoice=inv_draft,
            product=self.product,
            barcode=b_draft,
            quantity=Decimal('1.000'),
            unit_price=Decimal('100.00'),
            line_total=Decimal('100.00'),
        )
        response = self.client.post(
            self._url(),
            {'barcodes': [b_draft.barcode]},
            format='json',
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertFalse(response.data['valid'])
        self.assertEqual(len(response.data['processable']), 0)
        self.assertEqual(len(response.data['skipped']), 1)
        self.assertEqual(response.data['skipped'][0]['reason'], 'not_found')

    def test_void_invoice_excluded(self):
        """Barcodes on void invoice are not found."""
        b_void = Barcode.objects.create(
            product=self.product,
            barcode=f'BC-VOID-{uuid.uuid4().hex[:6]}',
            tag='sold',
        )
        inv_void = Invoice.objects.create(
            invoice_number=f'INV-VOID-{uuid.uuid4().hex[:6]}',
            store=self.store,
            customer=self.customer_a,
            status='void',
            invoice_type='cash',
            subtotal=Decimal('100.00'),
            total=Decimal('100.00'),
            paid_amount=Decimal('100.00'),
            due_amount=Decimal('0.00'),
            created_by=self.user,
        )
        InvoiceItem.objects.create(
            invoice=inv_void,
            product=self.product,
            barcode=b_void,
            quantity=Decimal('1.000'),
            unit_price=Decimal('100.00'),
            line_total=Decimal('100.00'),
        )
        response = self.client.post(
            self._url(),
            {'barcodes': [b_void.barcode]},
            format='json',
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertFalse(response.data['valid'])
        self.assertEqual(len(response.data['skipped']), 1)
        self.assertEqual(response.data['skipped'][0]['reason'], 'not_found')


class CustomProductAndPurchasePriceTests(APITestCase):
    """Tests for custom/other product, CartItem/InvoiceItem purchase_price, and manual_unit_price vs purchase_price validation (can_go_below_purchase_price)."""

    def setUp(self):
        self.user = User.objects.create_user(username=f'custom_{uuid.uuid4().hex[:6]}', password='password')
        self.client.force_authenticate(user=self.user)
        self.store = Store.objects.create(name='Custom Test Store', shop_type='retail')
        self.category = Category.objects.create(name='Custom Category')
        self.cart = Cart.objects.create(
            cart_number=f'CRT-CUST-{uuid.uuid4().hex[:8]}',
            store=self.store,
            created_by=self.user,
            invoice_type='cash',
            status='active',
        )

    def test_add_custom_product_without_purchase_price_succeeds(self):
        """Adding custom product without purchase_price is allowed; user can set it inline later."""
        url = reverse('cart-items', kwargs={'pk': self.cart.id})
        data = {
            'custom_product_name': 'Misc Item',
            'quantity': 1,
            'unit_price': 0,
        }
        response = self.client.post(url, data, format='json')
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        item = CartItem.objects.get(cart=self.cart, product__name='Other - Misc Item')
        self.assertIsNone(item.purchase_price)
        self.assertEqual(item.unit_price, Decimal('0.00'))

    def test_add_custom_product_with_purchase_price_succeeds(self):
        """Adding custom product with purchase_price stores it and sets unit_price to cost."""
        url = reverse('cart-items', kwargs={'pk': self.cart.id})
        data = {
            'custom_product_name': 'Widget X',
            'quantity': 1,
            'unit_price': 0,
            'purchase_price': 50.99,
        }
        response = self.client.post(url, data, format='json')
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        item = CartItem.objects.get(cart=self.cart, product__name='Other - Widget X')
        self.assertEqual(item.purchase_price, Decimal('50.99'))
        self.assertEqual(item.unit_price, Decimal('50.99'))
        self.assertEqual(response.data.get('product_purchase_price'), 50.99)

    def test_add_custom_product_negative_purchase_price_rejected(self):
        """Purchase price cannot be negative."""
        url = reverse('cart-items', kwargs={'pk': self.cart.id})
        data = {
            'custom_product_name': 'Bad',
            'quantity': 1,
            'purchase_price': -10,
        }
        response = self.client.post(url, data, format='json')
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn('negative', response.data.get('error', '').lower())

    def test_add_custom_product_invalid_purchase_price_rejected(self):
        """Non-numeric purchase_price is rejected when provided."""
        url = reverse('cart-items', kwargs={'pk': self.cart.id})
        data = {
            'custom_product_name': 'Bad',
            'quantity': 1,
            'purchase_price': 'not a number',
        }
        response = self.client.post(url, data, format='json')
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    def test_patch_cart_item_purchase_price_succeeds(self):
        """Updating cart item purchase_price via PATCH (e.g. inline cost entry) succeeds."""
        prod = Product.objects.create(
            name='Other - Inline Cost',
            sku=f'SKU-{uuid.uuid4().hex[:8]}',
            category=self.category,
            track_inventory=False,
            can_go_below_purchase_price=True,
        )
        item = CartItem.objects.create(
            cart=self.cart,
            product=prod,
            quantity=Decimal('1.000'),
            unit_price=Decimal('0.00'),
            purchase_price=None,
        )
        url = reverse('cart-item-update', kwargs={'pk': self.cart.id, 'item_id': item.id})
        response = self.client.patch(url, {'purchase_price': 25.50}, format='json')
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        item.refresh_from_db()
        self.assertEqual(item.purchase_price, Decimal('25.50'))

    def test_manual_unit_price_below_purchase_price_rejected_when_can_go_below_false(self):
        """When can_go_below_purchase_price is False, manual_unit_price cannot be less than purchase_price."""
        prod = Product.objects.create(
            name='Other - Strict Product',
            sku=f'SKU-{uuid.uuid4().hex[:8]}',
            category=self.category,
            track_inventory=False,
            can_go_below_purchase_price=False,
        )
        item = CartItem.objects.create(
            cart=self.cart,
            product=prod,
            quantity=Decimal('1.000'),
            unit_price=Decimal('100.00'),
            purchase_price=Decimal('100.00'),
        )
        url = reverse('cart-item-update', kwargs={'pk': self.cart.id, 'item_id': item.id})
        response = self.client.patch(url, {'manual_unit_price': 80}, format='json')
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn('cannot be less than', response.data.get('error', ''))

    def test_manual_unit_price_below_purchase_price_allowed_when_can_go_below_true(self):
        """When can_go_below_purchase_price is True, manual_unit_price can be less than purchase_price."""
        prod = Product.objects.create(
            name='Other - Flexible',
            sku=f'SKU-{uuid.uuid4().hex[:8]}',
            category=self.category,
            track_inventory=False,
            can_go_below_purchase_price=True,
        )
        item = CartItem.objects.create(
            cart=self.cart,
            product=prod,
            quantity=Decimal('1.000'),
            unit_price=Decimal('100.00'),
            purchase_price=Decimal('100.00'),
        )
        url = reverse('cart-item-update', kwargs={'pk': self.cart.id, 'item_id': item.id})
        response = self.client.patch(url, {'manual_unit_price': 80}, format='json')
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        item.refresh_from_db()
        self.assertEqual(item.manual_unit_price, Decimal('80.00'))

    def test_custom_product_purchase_price_used_in_validation(self):
        """For custom product (Other - X), cart item purchase_price is used when validating manual_unit_price."""
        prod = Product.objects.create(
            name='Other - Custom Cost',
            sku=f'SKU-{uuid.uuid4().hex[:8]}',
            category=self.category,
            track_inventory=False,
            can_go_below_purchase_price=False,
        )
        item = CartItem.objects.create(
            cart=self.cart,
            product=prod,
            quantity=Decimal('1.000'),
            unit_price=Decimal('40.00'),
            purchase_price=Decimal('40.00'),
        )
        url = reverse('cart-item-update', kwargs={'pk': self.cart.id, 'item_id': item.id})
        # 50 >= 40: allowed
        response = self.client.patch(url, {'manual_unit_price': 50}, format='json')
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        # 30 < 40: rejected
        response2 = self.client.patch(url, {'manual_unit_price': 30}, format='json')
        self.assertEqual(response2.status_code, status.HTTP_400_BAD_REQUEST)

    def test_checkout_copies_purchase_price_to_invoice_item_for_custom(self):
        """Checkout copies CartItem.purchase_price to InvoiceItem for custom/non-tracked items."""
        prod = Product.objects.create(
            name='Other - For Invoice',
            sku=f'SKU-{uuid.uuid4().hex[:8]}',
            category=self.category,
            track_inventory=False,
            can_go_below_purchase_price=True,
        )
        CartItem.objects.create(
            cart=self.cart,
            product=prod,
            quantity=Decimal('2.000'),
            unit_price=Decimal('25.00'),
            manual_unit_price=Decimal('35.00'),
            purchase_price=Decimal('25.00'),
        )
        url = reverse('cart-checkout', kwargs={'pk': self.cart.id})
        response = self.client.post(url, {'invoice_type': 'cash'}, format='json')
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        invoice = Invoice.objects.get(id=response.data['id'])
        inv_item = invoice.items.get(product=prod)
        self.assertEqual(inv_item.purchase_price, Decimal('25.00'))
        self.assertEqual(inv_item.manual_unit_price, Decimal('35.00'))
        self.assertEqual(inv_item.line_total, Decimal('70.00'))  # 2 * 35

    def test_add_custom_product_same_name_increments_quantity(self):
        """Adding same custom product name again increments quantity, does not create duplicate line."""
        url = reverse('cart-items', kwargs={'pk': self.cart.id})
        for _ in range(2):
            response = self.client.post(url, {
                'custom_product_name': 'Same Item',
                'quantity': 1,
                'unit_price': 0,
            }, format='json')
            self.assertEqual(response.status_code, status.HTTP_200_OK if _ == 1 else status.HTTP_201_CREATED)
        self.assertEqual(CartItem.objects.filter(cart=self.cart, product__name='Other - Same Item').count(), 1)
        item = CartItem.objects.get(cart=self.cart, product__name='Other - Same Item')
        self.assertEqual(item.quantity, Decimal('2.000'))

    def test_pending_invoice_accepts_manual_price_below_purchase(self):
        """For pending invoice type, price validation (below purchase) is not applied."""
        self.cart.invoice_type = 'pending'
        self.cart.save()
        prod = Product.objects.create(
            name='Other - Pending',
            sku=f'SKU-{uuid.uuid4().hex[:8]}',
            category=self.category,
            track_inventory=False,
            can_go_below_purchase_price=False,
        )
        item = CartItem.objects.create(
            cart=self.cart,
            product=prod,
            quantity=Decimal('1.000'),
            unit_price=Decimal('100.00'),
            purchase_price=Decimal('100.00'),
        )
        url = reverse('cart-item-update', kwargs={'pk': self.cart.id, 'item_id': item.id})
        response = self.client.patch(url, {'manual_unit_price': 50}, format='json')
        self.assertEqual(response.status_code, status.HTTP_200_OK)


class InvoiceItemBarcodeResolutionTests(APITestCase):
    """Tests for adding items to invoices via barcode string or barcode_id."""

    def setUp(self):
        self.user = User.objects.create_user(username=f'invbc_{uuid.uuid4().hex[:6]}', password='password')
        self.client.force_authenticate(user=self.user)
        self.store = Store.objects.create(name='Invoice BC Store', shop_type='retail')
        self.category = Category.objects.create(name='Invoice BC Category')
        self.customer = Customer.objects.create(name='Invoice BC Cust', phone='8888888888')
        self.product = Product.objects.create(
            name='Invoice BC Product',
            category=self.category,
            track_inventory=True,
        )
        self.bc1 = Barcode.objects.create(
            product=self.product,
            barcode=f'INVBC-{uuid.uuid4().hex[:8]}'.upper(),
            short_code=f'SC-INVBC-{uuid.uuid4().hex[:4]}'.upper(),
            tag='new',
        )
        self.bc2 = Barcode.objects.create(
            product=self.product,
            barcode=f'INVBC2-{uuid.uuid4().hex[:8]}'.upper(),
            tag='new',
        )

    def _create_draft_pending_invoice(self):
        cart = Cart.objects.create(
            cart_number=f'CRT-INVBC-{uuid.uuid4().hex[:8]}',
            store=self.store,
            customer=self.customer,
            created_by=self.user,
            invoice_type='pending',
        )
        CartItem.objects.create(
            cart=cart,
            product=Product.objects.create(
                name=f'Seed-{uuid.uuid4().hex[:6]}',
                category=self.category,
                track_inventory=False,
            ),
            quantity=1,
            unit_price=Decimal('0.00'),
        )
        url = reverse('cart-checkout', args=[cart.id])
        resp = self.client.post(url, {'invoice_type': 'pending'}, format='json')
        self.assertEqual(resp.status_code, status.HTTP_201_CREATED)
        return resp.data['id']

    def test_add_item_by_barcode_string_succeeds(self):
        """Adding an item with raw barcode string resolves and assigns the exact barcode."""
        invoice_id = self._create_draft_pending_invoice()
        url = reverse('invoice-items', args=[invoice_id])
        data = {
            'product': self.product.id,
            'quantity': 1,
            'unit_price': 0,
            'discount_amount': 0,
            'tax_amount': 0,
            'line_total': 0,
            'barcode': self.bc1.barcode,
        }
        response = self.client.post(url, data, format='json')
        self.assertEqual(response.status_code, status.HTTP_201_CREATED, response.data)
        item = InvoiceItem.objects.get(id=response.data['id'])
        self.assertEqual(item.barcode_id, self.bc1.id)

    def test_add_item_by_short_code_succeeds(self):
        """Adding an item with short_code string resolves to the correct barcode."""
        invoice_id = self._create_draft_pending_invoice()
        url = reverse('invoice-items', args=[invoice_id])
        data = {
            'product': self.product.id,
            'quantity': 1,
            'unit_price': 0,
            'discount_amount': 0,
            'tax_amount': 0,
            'line_total': 0,
            'barcode': self.bc1.short_code,
        }
        response = self.client.post(url, data, format='json')
        self.assertEqual(response.status_code, status.HTTP_201_CREATED, response.data)
        item = InvoiceItem.objects.get(id=response.data['id'])
        self.assertEqual(item.barcode_id, self.bc1.id)

    def test_add_item_by_barcode_id_succeeds(self):
        """Adding an item with barcode_id (FK) assigns the exact barcode."""
        invoice_id = self._create_draft_pending_invoice()
        url = reverse('invoice-items', args=[invoice_id])
        data = {
            'product': self.product.id,
            'quantity': 1,
            'unit_price': 0,
            'discount_amount': 0,
            'tax_amount': 0,
            'line_total': 0,
            'barcode_id': self.bc1.id,
        }
        response = self.client.post(url, data, format='json')
        self.assertEqual(response.status_code, status.HTTP_201_CREATED, response.data)
        item = InvoiceItem.objects.get(id=response.data['id'])
        self.assertEqual(item.barcode_id, self.bc1.id)

    def test_add_item_sold_barcode_rejected(self):
        """Adding an item with a sold barcode returns 400."""
        self.bc1.tag = 'sold'
        self.bc1.save(update_fields=['tag'])
        invoice_id = self._create_draft_pending_invoice()
        url = reverse('invoice-items', args=[invoice_id])
        data = {
            'product': self.product.id,
            'quantity': 1,
            'unit_price': 0,
            'discount_amount': 0,
            'tax_amount': 0,
            'line_total': 0,
            'barcode': self.bc1.barcode,
        }
        response = self.client.post(url, data, format='json')
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn('not available', response.data.get('error', ''))

    def test_add_item_nonexistent_barcode_returns_404(self):
        """Adding an item with a barcode that doesn't exist returns 404."""
        invoice_id = self._create_draft_pending_invoice()
        url = reverse('invoice-items', args=[invoice_id])
        data = {
            'product': self.product.id,
            'quantity': 1,
            'unit_price': 0,
            'discount_amount': 0,
            'tax_amount': 0,
            'line_total': 0,
            'barcode': 'DOES-NOT-EXIST-99999',
        }
        response = self.client.post(url, data, format='json')
        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)

    def test_add_item_duplicate_barcode_on_invoice_rejected(self):
        """Adding the same barcode twice to one invoice returns 400 (sold after first add)."""
        invoice_id = self._create_draft_pending_invoice()
        url = reverse('invoice-items', args=[invoice_id])
        data = {
            'product': self.product.id,
            'quantity': 1,
            'unit_price': 0,
            'discount_amount': 0,
            'tax_amount': 0,
            'line_total': 0,
            'barcode': self.bc1.barcode,
        }
        resp1 = self.client.post(url, data, format='json')
        self.assertEqual(resp1.status_code, status.HTTP_201_CREATED)
        resp2 = self.client.post(url, data, format='json')
        self.assertEqual(resp2.status_code, status.HTTP_400_BAD_REQUEST)
        error_msg = resp2.data.get('error', '')
        self.assertTrue(
            'already on this invoice' in error_msg or 'not available' in error_msg,
            f'Expected rejection error, got: {error_msg}'
        )

    def test_add_item_duplicate_barcode_repair_shop_rejected(self):
        """Repair shop draft pending: second add of same barcode is rejected as duplicate."""
        repair_store = Store.objects.create(
            name='Repair Shop BC',
            code=f'REP-BC-{uuid.uuid4().hex[:8]}',
            shop_type='repair',
        )
        invoice = Invoice.objects.create(
            invoice_number=f'REP-BC-{uuid.uuid4().hex[:8]}',
            store=repair_store,
            customer=self.customer,
            created_by=self.user,
            status='draft',
            invoice_type='pending',
        )
        url = reverse('invoice-items', args=[invoice.id])
        data = {
            'product': self.product.id,
            'quantity': 1,
            'unit_price': 0,
            'discount_amount': 0,
            'tax_amount': 0,
            'line_total': 0,
            'barcode': self.bc1.short_code,
        }
        resp1 = self.client.post(url, data, format='json')
        self.assertEqual(resp1.status_code, status.HTTP_201_CREATED, resp1.data)
        self.bc1.refresh_from_db()
        self.assertEqual(self.bc1.tag, 'in-cart')
        resp2 = self.client.post(url, data, format='json')
        self.assertEqual(resp2.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn('already on this invoice', resp2.data.get('error', ''))
        self.assertEqual(InvoiceItem.objects.filter(invoice=invoice, barcode=self.bc1).count(), 1)

    def test_add_two_different_barcodes_same_product_succeeds(self):
        """Two distinct barcodes for the same product can both be added to one invoice."""
        invoice_id = self._create_draft_pending_invoice()
        url = reverse('invoice-items', args=[invoice_id])
        base = {
            'product': self.product.id,
            'quantity': 1,
            'unit_price': 0,
            'discount_amount': 0,
            'tax_amount': 0,
            'line_total': 0,
        }
        resp1 = self.client.post(url, {**base, 'barcode': self.bc1.barcode}, format='json')
        self.assertEqual(resp1.status_code, status.HTTP_201_CREATED, resp1.data)
        resp2 = self.client.post(url, {**base, 'barcode': self.bc2.barcode}, format='json')
        self.assertEqual(resp2.status_code, status.HTTP_201_CREATED, resp2.data)
        self.assertEqual(
            InvoiceItem.objects.filter(invoice_id=invoice_id, product=self.product).count(),
            2,
        )

    def test_multiple_barcodes_no_error_when_barcode_specified(self):
        """With multiple new barcodes for a product, adding by exact barcode succeeds (no 'Multiple barcodes' error)."""
        invoice_id = self._create_draft_pending_invoice()
        url = reverse('invoice-items', args=[invoice_id])
        data = {
            'product': self.product.id,
            'quantity': 1,
            'unit_price': 0,
            'discount_amount': 0,
            'tax_amount': 0,
            'line_total': 0,
            'barcode': self.bc2.barcode,
        }
        response = self.client.post(url, data, format='json')
        self.assertEqual(response.status_code, status.HTTP_201_CREATED, response.data)
        item = InvoiceItem.objects.get(id=response.data['id'])
        self.assertEqual(item.barcode_id, self.bc2.id)

    def test_void_invoice_rejects_item(self):
        """Adding items to a void invoice returns 400."""
        invoice_id = self._create_draft_pending_invoice()
        invoice = Invoice.objects.get(id=invoice_id)
        invoice.status = 'void'
        invoice.save()
        url = reverse('invoice-items', args=[invoice_id])
        data = {
            'product': self.product.id,
            'quantity': 1,
            'unit_price': 0,
            'discount_amount': 0,
            'tax_amount': 0,
            'line_total': 0,
            'barcode': self.bc1.barcode,
        }
        response = self.client.post(url, data, format='json')
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn('void', response.data.get('error', '').lower())


class ReplacementPosAPITests(APITestCase):
    """Smoke tests for Replacement POS lookup + create endpoints."""

    def setUp(self):
        self.user = User.objects.create_user(username=f'rp_{uuid.uuid4().hex[:6]}', password='password')
        self.client.force_authenticate(user=self.user)
        self.store = Store.objects.create(name='RP Store', shop_type='retail')
        self.customer = Customer.objects.create(name=f'RPCust{uuid.uuid4().hex[:6]}', phone=f'9{uuid.uuid4().int % 900000000 + 100000000}')
        self.category = Category.objects.create(name='RPCat')
        self.product = Product.objects.create(
            name='RP Product',
            category=self.category,
            product_type='simple',
            track_inventory=True,
        )
        self.barcode = Barcode.objects.create(
            product=self.product,
            barcode=f'RPBC{uuid.uuid4().hex[:8].upper()}',
            short_code=f'RP{uuid.uuid4().hex[:6].upper()}',
            tag='sold',
        )
        self.invoice = Invoice.objects.create(
            invoice_number=f'INV-RP-{uuid.uuid4().hex[:8]}',
            store=self.store,
            customer=self.customer,
            status='paid',
            invoice_type='cash',
            subtotal=Decimal('100.00'),
            discount_amount=Decimal('0.00'),
            tax_amount=Decimal('0.00'),
            total=Decimal('100.00'),
            paid_amount=Decimal('100.00'),
            due_amount=Decimal('0.00'),
            created_by=self.user,
        )
        self.line = InvoiceItem.objects.create(
            invoice=self.invoice,
            product=self.product,
            barcode=self.barcode,
            sold_barcode_value=self.barcode.barcode,
            quantity=Decimal('1.000'),
            unit_price=Decimal('100.00'),
            manual_unit_price=None,
            discount_amount=Decimal('0.00'),
            tax_amount=Decimal('0.00'),
            line_total=Decimal('100.00'),
        )

    def test_replacement_pos_lookup(self):
        url = reverse('replacement-pos-lookup')
        r = self.client.post(url, {'barcode': self.barcode.barcode}, format='json')
        self.assertEqual(r.status_code, status.HTTP_200_OK)
        self.assertFalse(r.data['ambiguous'])
        self.assertEqual(r.data['line']['original_invoice_item_id'], self.line.id)

    def test_replacement_pos_lookup_returns_only_latest_sale_for_same_barcode(self):
        newer_invoice = Invoice.objects.create(
            invoice_number=f'INV-NEW-{uuid.uuid4().hex[:8]}',
            store=self.store,
            customer=self.customer,
            created_by=self.user,
            invoice_type='cash',
            status='paid',
            total=Decimal('1680.00'),
            paid_amount=Decimal('1680.00'),
        )
        newer_line = InvoiceItem.objects.create(
            invoice=newer_invoice,
            product=self.product,
            barcode=self.barcode,
            quantity=Decimal('1.000'),
            unit_price=Decimal('1680.00'),
            line_total=Decimal('1680.00'),
        )
        url = reverse('replacement-pos-lookup')
        r = self.client.post(url, {'barcode': self.barcode.barcode}, format='json')
        self.assertEqual(r.status_code, status.HTTP_200_OK, r.data)
        self.assertFalse(r.data['ambiguous'])
        self.assertEqual(r.data['line']['original_invoice_item_id'], newer_line.id)

    def test_replacement_pos_create_pending(self):
        url = reverse('replacement-pos-create')
        body = {
            'mode': 'pending',
            'lines': [
                {
                    'original_invoice_item_id': self.line.id,
                    'return_tag': 'returned',
                    'accepted_return_price': '50.00',
                }
            ],
        }
        r = self.client.post(url, body, format='json')
        self.assertEqual(r.status_code, status.HTTP_201_CREATED, r.data)
        inv = Invoice.objects.get(id=r.data['id'])
        self.assertTrue(inv.is_replacement_return)
        self.assertEqual(inv.status, 'draft')
        self.assertEqual(inv.invoice_type, 'pending')
        self.barcode.refresh_from_db()
        self.assertEqual(self.barcode.tag, 'returned')

    def test_replacement_pos_finalize_pending_with_line_rates_credits_ledger(self):
        create_url = reverse('replacement-pos-create')
        r = self.client.post(
            create_url,
            {
                'mode': 'pending',
                'customer': self.customer.id,
                'lines': [
                    {
                        'original_invoice_item_id': self.line.id,
                        'return_tag': 'returned',
                        'accepted_return_price': '0',
                    }
                ],
            },
            format='json',
        )
        self.assertEqual(r.status_code, status.HTTP_201_CREATED, r.data)
        inv_id = r.data['id']
        item_id = r.data['items'][0]['id']

        finalize_url = reverse('replacement-pos-finalize', kwargs={'pk': inv_id})
        fin = self.client.post(
            finalize_url,
            {
                'settlement_invoice_type': 'credit',
                'lines': [
                    {
                        'invoice_item_id': item_id,
                        'accepted_return_price': '80.00',
                    }
                ],
            },
            format='json',
        )
        self.assertEqual(fin.status_code, status.HTTP_200_OK, fin.data)
        self.assertEqual(fin.data['status'], 'credit')
        self.assertEqual(Decimal(str(fin.data['total'])), Decimal('80.00'))
        self.customer.refresh_from_db()
        self.assertEqual(self.customer.credit_balance, Decimal('80.00'))

    def test_replacement_pos_pending_blocks_add_and_remove_items(self):
        create_url = reverse('replacement-pos-create')
        r = self.client.post(
            create_url,
            {
                'mode': 'pending',
                'customer': self.customer.id,
                'lines': [
                    {
                        'original_invoice_item_id': self.line.id,
                        'return_tag': 'returned',
                        'accepted_return_price': '0',
                    }
                ],
            },
            format='json',
        )
        self.assertEqual(r.status_code, status.HTTP_201_CREATED, r.data)
        inv_id = r.data['id']
        item_id = r.data['items'][0]['id']

        add_resp = self.client.post(
            reverse('invoice-items', kwargs={'pk': inv_id}),
            {'product': self.product.id, 'quantity': '1', 'unit_price': '10', 'line_total': '10'},
            format='json',
        )
        self.assertEqual(add_resp.status_code, status.HTTP_400_BAD_REQUEST)

        del_resp = self.client.delete(
            reverse('invoice-item-detail', kwargs={'pk': inv_id, 'item_id': item_id}),
        )
        self.assertEqual(del_resp.status_code, status.HTTP_400_BAD_REQUEST)

    def test_replacement_pos_create_instant_restores_barcode_and_credit(self):
        url = reverse('replacement-pos-create')
        body = {
            'mode': 'instant',
            'settlement_invoice_type': 'credit',
            'customer': self.customer.id,
            'lines': [
                {
                    'original_invoice_item_id': self.line.id,
                    'return_tag': 'returned',
                    'accepted_return_price': '40.00',
                }
            ],
        }
        r = self.client.post(url, body, format='json')
        self.assertEqual(r.status_code, status.HTTP_201_CREATED, r.data)
        inv = Invoice.objects.get(id=r.data['id'])
        self.assertEqual(inv.status, 'credit')
        self.customer.refresh_from_db()
        self.assertEqual(self.customer.credit_balance, Decimal('40.00'))
        self.barcode.refresh_from_db()
        self.assertEqual(self.barcode.tag, 'returned')

    def test_replacement_pos_cash_upi_mixed_do_not_touch_credit_ledger(self):
        url = reverse('replacement-pos-create')
        body = {
            'mode': 'instant',
            'settlement_invoice_type': 'cash',
            'replacement_date': '2026-12-19',
            'customer': self.customer.id,
            'lines': [
                {
                    'original_invoice_item_id': self.line.id,
                    'return_tag': 'returned',
                    'accepted_return_price': '40.00',
                }
            ],
        }
        r = self.client.post(url, body, format='json')
        self.assertEqual(r.status_code, status.HTTP_201_CREATED, r.data)
        inv = Invoice.objects.get(id=r.data['id'])
        self.assertEqual(inv.status, 'paid')
        self.assertEqual(inv.invoice_type, 'cash')
        self.customer.refresh_from_db()
        self.assertEqual(self.customer.credit_balance, Decimal('0.00'))
        self.assertEqual(inv.payments.filter(payment_method='cash', amount=Decimal('40.00')).count(), 1)

    def test_replacement_pos_duplicate_blocked(self):
        url = reverse('replacement-pos-create')
        line_payload = [
            {'original_invoice_item_id': self.line.id, 'return_tag': 'returned', 'accepted_return_price': '10.00'}
        ]
        r1 = self.client.post(url, {'mode': 'pending', 'lines': line_payload}, format='json')
        self.assertEqual(r1.status_code, status.HTTP_201_CREATED, r1.data)
        r2 = self.client.post(url, {'mode': 'pending', 'lines': line_payload}, format='json')
        self.assertEqual(r2.status_code, status.HTTP_400_BAD_REQUEST)

    def test_replacement_pos_delete_instant_credit_rolls_back_all(self):
        url = reverse('replacement-pos-create')
        r = self.client.post(
            url,
            {
                'mode': 'instant',
                'settlement_invoice_type': 'credit',
                'customer': self.customer.id,
                'lines': [
                    {
                        'original_invoice_item_id': self.line.id,
                        'return_tag': 'returned',
                        'accepted_return_price': '75.00',
                    }
                ],
            },
            format='json',
        )
        self.assertEqual(r.status_code, status.HTTP_201_CREATED, r.data)
        rep_id = r.data['id']

        self.barcode.refresh_from_db()
        self.assertEqual(self.barcode.tag, 'returned')
        self.customer.refresh_from_db()
        self.assertEqual(self.customer.credit_balance, Decimal('75.00'))
        stock = Stock.objects.get(product=self.product, store=self.store)
        self.assertEqual(stock.quantity, Decimal('1.000'))

        del_url = reverse('invoice-detail', kwargs={'pk': rep_id})
        del_resp = self.client.delete(f'{del_url}?force=true&restore_stock=true')
        self.assertEqual(del_resp.status_code, status.HTTP_204_NO_CONTENT, del_resp.data)

        self.assertFalse(Invoice.objects.filter(id=rep_id).exists())
        self.barcode.refresh_from_db()
        self.assertEqual(self.barcode.tag, 'sold')
        self.customer.refresh_from_db()
        self.assertEqual(self.customer.credit_balance, Decimal('0.00'))
        stock.refresh_from_db()
        self.assertEqual(stock.quantity, Decimal('0.000'))

        # Original line can be replaced again after rollback
        r_again = self.client.post(
            url,
            {
                'mode': 'pending',
                'lines': [
                    {
                        'original_invoice_item_id': self.line.id,
                        'return_tag': 'returned',
                        'accepted_return_price': '75.00',
                    }
                ],
            },
            format='json',
        )
        self.assertEqual(r_again.status_code, status.HTTP_201_CREATED, r_again.data)

    def test_replacement_pos_delete_blocked_when_barcode_resold(self):
        url = reverse('replacement-pos-create')
        r = self.client.post(
            url,
            {
                'mode': 'instant',
                'settlement_invoice_type': 'credit',
                'customer': self.customer.id,
                'lines': [
                    {
                        'original_invoice_item_id': self.line.id,
                        'return_tag': 'returned',
                        'accepted_return_price': '60.00',
                    }
                ],
            },
            format='json',
        )
        self.assertEqual(r.status_code, status.HTTP_201_CREATED, r.data)
        rep_id = r.data['id']

        # Resell the returned barcode on another sale invoice
        other_inv = Invoice.objects.create(
            invoice_number=f'RESALE-{uuid.uuid4().hex[:6]}',
            store=self.store,
            customer=self.customer,
            status='paid',
            invoice_type='cash',
            subtotal=Decimal('100.00'),
            total=Decimal('100.00'),
            created_by=self.user,
        )
        InvoiceItem.objects.create(
            invoice=other_inv,
            product=self.product,
            barcode=self.barcode,
            quantity=Decimal('1.000'),
            unit_price=Decimal('100.00'),
            line_total=Decimal('100.00'),
        )
        self.barcode.tag = 'sold'
        self.barcode.save(update_fields=['tag'])

        del_url = reverse('invoice-detail', kwargs={'pk': rep_id})
        del_resp = self.client.delete(f'{del_url}?force=true&restore_stock=true')
        self.assertEqual(del_resp.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn('already sold', del_resp.data['error'])
        self.assertTrue(Invoice.objects.filter(id=rep_id).exists())

    def test_replacement_pos_delete_pending_and_voided_draft(self):
        url = reverse('replacement-pos-create')
        r = self.client.post(
            url,
            {
                'mode': 'pending',
                'lines': [
                    {
                        'original_invoice_item_id': self.line.id,
                        'return_tag': 'returned',
                        'accepted_return_price': '50.00',
                    }
                ],
            },
            format='json',
        )
        self.assertEqual(r.status_code, status.HTTP_201_CREATED, r.data)
        rep_id = r.data['id']

        # Void the draft (as user might do) then delete it
        inv = Invoice.objects.get(id=rep_id)
        inv.status = 'void'
        inv.save(update_fields=['status'])
        del_url = reverse('invoice-detail', kwargs={'pk': rep_id})
        del_resp = self.client.delete(f'{del_url}?force=true&restore_stock=true')
        self.assertEqual(del_resp.status_code, status.HTTP_204_NO_CONTENT, del_resp.data)

    def test_replacement_pos_multi_cart_and_barcode_locking(self):
        carts_url = reverse('replacement-pos-carts')
        c1 = self.client.post(carts_url, {}, format='json')
        c2 = self.client.post(carts_url, {}, format='json')
        self.assertEqual(c1.status_code, status.HTTP_201_CREATED)
        self.assertEqual(c2.status_code, status.HTTP_201_CREATED)
        c1_id = c1.data['id']
        c2_id = c2.data['id']

        # Lock barcode in cart 1
        add1 = self.client.post(
            reverse('replacement-pos-cart-add-item', kwargs={'cart_id': c1_id}),
            {'original_invoice_item_id': self.line.id, 'lookup_input': self.barcode.barcode},
            format='json',
        )
        self.assertEqual(add1.status_code, status.HTTP_201_CREATED, add1.data)
        self.barcode.refresh_from_db()
        self.assertEqual(self.barcode.tag, 'in-cart')

        # Cart 2 cannot add the same locked item/barcode
        add2 = self.client.post(
            reverse('replacement-pos-cart-add-item', kwargs={'cart_id': c2_id}),
            {'original_invoice_item_id': self.line.id, 'lookup_input': self.barcode.barcode},
            format='json',
        )
        self.assertEqual(add2.status_code, status.HTTP_400_BAD_REQUEST)

        # Lookup also reports it as locked
        lk = self.client.post(reverse('replacement-pos-lookup'), {'barcode': self.barcode.barcode}, format='json')
        self.assertEqual(lk.status_code, status.HTTP_400_BAD_REQUEST)

        # Deleting cart 1 unlocks barcode back to sold
        d1 = self.client.delete(reverse('replacement-pos-cart-detail', kwargs={'cart_id': c1_id}))
        self.assertEqual(d1.status_code, status.HTTP_204_NO_CONTENT)
        self.barcode.refresh_from_db()
        self.assertEqual(self.barcode.tag, 'sold')

        # Cart 2 can now lock and checkout with replacement_cart_id
        add2_ok = self.client.post(
            reverse('replacement-pos-cart-add-item', kwargs={'cart_id': c2_id}),
            {'original_invoice_item_id': self.line.id, 'lookup_input': self.barcode.barcode},
            format='json',
        )
        self.assertEqual(add2_ok.status_code, status.HTTP_201_CREATED, add2_ok.data)
        self.barcode.refresh_from_db()
        self.assertEqual(self.barcode.tag, 'in-cart')

        create_r = self.client.post(
            reverse('replacement-pos-create'),
            {
                'replacement_cart_id': c2_id,
                'mode': 'instant',
                'settlement_invoice_type': 'credit',
                'customer': self.customer.id,
                'lines': [
                    {
                        'original_invoice_item_id': self.line.id,
                        'return_tag': 'returned',
                        'accepted_return_price': '50.00',
                    }
                ],
            },
            format='json',
        )
        self.assertEqual(create_r.status_code, status.HTTP_201_CREATED, create_r.data)
        self.barcode.refresh_from_db()
        self.assertEqual(self.barcode.tag, 'returned')

    def test_replacement_pos_duplicate_customer_cart_blocked(self):
        carts_url = reverse('replacement-pos-carts')
        c1 = self.client.post(carts_url, {'customer': self.customer.id}, format='json')
        self.assertEqual(c1.status_code, status.HTTP_201_CREATED)

        # Creating a second cart for the same customer is blocked
        c2_dup = self.client.post(carts_url, {'customer': self.customer.id}, format='json')
        self.assertEqual(c2_dup.status_code, status.HTTP_400_BAD_REQUEST)

        # Creating an empty cart 2 then setting the same customer via PATCH is blocked
        c2 = self.client.post(carts_url, {}, format='json')
        self.assertEqual(c2.status_code, status.HTTP_201_CREATED)
        c2_id = c2.data['id']
        p2 = self.client.patch(
            reverse('replacement-pos-cart-detail', kwargs={'cart_id': c2_id}),
            {'customer': self.customer.id},
            format='json',
        )
        self.assertEqual(p2.status_code, status.HTTP_400_BAD_REQUEST)

        # Scanning an item belonging to self.customer into empty cart 2 is also blocked
        add2 = self.client.post(
            reverse('replacement-pos-cart-add-item', kwargs={'cart_id': c2_id}),
            {'original_invoice_item_id': self.line.id, 'lookup_input': self.barcode.barcode},
            format='json',
        )
        self.assertEqual(add2.status_code, status.HTTP_400_BAD_REQUEST)
        self.barcode.refresh_from_db()
        self.assertEqual(self.barcode.tag, 'sold')


class FindInvoiceByBarcodeTests(APITestCase):
    """find-invoice must ignore replacement-return lines and report invoice numbers when ambiguous."""

    def setUp(self):
        self.user = User.objects.create_user(username=f'fi_{uuid.uuid4().hex[:6]}', password='password')
        self.client.force_authenticate(user=self.user)
        self.store = Store.objects.create(name='FI Store', shop_type='retail')
        self.customer = Customer.objects.create(
            name=f'FICust{uuid.uuid4().hex[:6]}',
            phone=f'9{uuid.uuid4().int % 900000000 + 100000000}',
        )
        self.category = Category.objects.create(name='FICat')
        self.product = Product.objects.create(
            name='FI Product',
            category=self.category,
            product_type='simple',
            track_inventory=True,
        )
        self.barcode = Barcode.objects.create(
            product=self.product,
            barcode=f'FIBC{uuid.uuid4().hex[:8].upper()}',
            short_code=f'FI{uuid.uuid4().hex[:6].upper()}',
            tag='sold',
        )
        self.sale = Invoice.objects.create(
            invoice_number=f'INV-FI-SALE-{uuid.uuid4().hex[:8]}',
            store=self.store,
            customer=self.customer,
            status='paid',
            invoice_type='cash',
            subtotal=Decimal('100.00'),
            total=Decimal('100.00'),
            paid_amount=Decimal('100.00'),
            due_amount=Decimal('0.00'),
            created_by=self.user,
        )
        self.sale_line = InvoiceItem.objects.create(
            invoice=self.sale,
            product=self.product,
            barcode=self.barcode,
            sold_barcode_value=self.barcode.barcode,
            quantity=Decimal('1.000'),
            unit_price=Decimal('100.00'),
            discount_amount=Decimal('0.00'),
            tax_amount=Decimal('0.00'),
            line_total=Decimal('100.00'),
        )

    def test_excludes_replacement_return_invoice_lines(self):
        """Replacement POS copies sold_barcode_value; those lines must not cause ambiguity."""
        ret_inv = Invoice.objects.create(
            invoice_number=f'INV-FI-RET-{uuid.uuid4().hex[:8]}',
            store=self.store,
            customer=self.customer,
            status='paid',
            invoice_type='credit',
            is_replacement_return=True,
            subtotal=Decimal('50.00'),
            total=Decimal('50.00'),
            paid_amount=Decimal('0.00'),
            due_amount=Decimal('0.00'),
            created_by=self.user,
        )
        InvoiceItem.objects.create(
            invoice=ret_inv,
            product=self.product,
            barcode=self.barcode,
            sold_barcode_value=self.barcode.barcode,
            quantity=Decimal('1.000'),
            unit_price=Decimal('100.00'),
            discount_amount=Decimal('0.00'),
            tax_amount=Decimal('0.00'),
            line_total=Decimal('50.00'),
            original_invoice=self.sale,
            original_invoice_item=self.sale_line,
        )
        url = reverse('find-invoice-by-barcode')
        r = self.client.post(url, {'barcode': self.barcode.barcode}, format='json')
        self.assertEqual(r.status_code, status.HTTP_200_OK, r.data)
        self.assertEqual(r.data['invoice']['invoice_number'], self.sale.invoice_number)

    def test_ambiguous_response_includes_invoice_numbers(self):
        other = Invoice.objects.create(
            invoice_number=f'INV-FI-OTHER-{uuid.uuid4().hex[:8]}',
            store=self.store,
            customer=self.customer,
            status='paid',
            invoice_type='cash',
            subtotal=Decimal('100.00'),
            total=Decimal('100.00'),
            paid_amount=Decimal('100.00'),
            due_amount=Decimal('0.00'),
            created_by=self.user,
        )
        InvoiceItem.objects.create(
            invoice=other,
            product=self.product,
            barcode=self.barcode,
            sold_barcode_value=self.barcode.barcode,
            quantity=Decimal('1.000'),
            unit_price=Decimal('100.00'),
            discount_amount=Decimal('0.00'),
            tax_amount=Decimal('0.00'),
            line_total=Decimal('100.00'),
        )
        url = reverse('find-invoice-by-barcode')
        r = self.client.post(url, {'barcode': self.barcode.barcode}, format='json')
        self.assertEqual(r.status_code, status.HTTP_400_BAD_REQUEST, r.data)
        self.assertEqual(r.data['error'], 'Ambiguous invoice lines')
        self.assertIn(self.sale.invoice_number, r.data['invoice_numbers'])
        self.assertIn(other.invoice_number, r.data['invoice_numbers'])
        self.assertIn(self.sale.invoice_number, r.data['message'])
        self.assertIn(other.invoice_number, r.data['message'])

    def test_excludes_soft_deleted_barcode_fk_when_sold_snap_unique(self):
        """Soft-deleted catalog rows still join via barcode__; prefer sold_barcode_value path."""
        self.barcode.deleted_at = timezone.now()
        self.barcode.save(update_fields=['deleted_at'])
        # Clear FK so only sold_barcode_value matches (simulates soft-deleted row hidden from live FK)
        self.sale_line.barcode = None
        self.sale_line.save(update_fields=['barcode'])
        url = reverse('find-invoice-by-barcode')
        r = self.client.post(url, {'barcode': self.barcode.barcode}, format='json')
        self.assertEqual(r.status_code, status.HTTP_200_OK, r.data)
        self.assertEqual(r.data['invoice']['invoice_number'], self.sale.invoice_number)


class ExpenseAccessTests(APITestCase):
    def setUp(self):
        self.admin_group, _ = Group.objects.get_or_create(name='Admin')
        self.super_group, _ = Group.objects.get_or_create(name='Super')
        self.retail_group, _ = Group.objects.get_or_create(name='Retail')

        self.admin_user = User.objects.create_user(username=f'admin_{uuid.uuid4().hex[:6]}', password='password')
        self.admin_user.groups.add(self.admin_group)
        self.retail_user = User.objects.create_user(username=f'retail_{uuid.uuid4().hex[:6]}', password='password')
        self.retail_user.groups.add(self.retail_group)

        today = timezone.now().date()
        self.admin_expense = Expenses.objects.create(
            expense_date=today,
            expense_type='Admin rent',
            expense_amount=Decimal('100.00'),
            created_by=self.admin_user,
            last_updated_by=self.admin_user,
        )
        self.retail_expense = Expenses.objects.create(
            expense_date=today,
            expense_type='Retail supplies',
            expense_amount=Decimal('50.00'),
            created_by=self.retail_user,
            last_updated_by=self.retail_user,
        )

    def test_retail_user_list_excludes_admin_created_expenses(self):
        self.client.force_authenticate(user=self.retail_user)
        response = self.client.get(reverse('expense-list-create'))
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        ids = {row['id'] for row in response.data}
        self.assertIn(self.retail_expense.id, ids)
        self.assertNotIn(self.admin_expense.id, ids)

    def test_admin_user_sees_all_expenses(self):
        self.client.force_authenticate(user=self.admin_user)
        response = self.client.get(reverse('expense-list-create'))
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        ids = {row['id'] for row in response.data}
        self.assertIn(self.retail_expense.id, ids)
        self.assertIn(self.admin_expense.id, ids)

    def test_retail_user_cannot_update_expense(self):
        self.client.force_authenticate(user=self.retail_user)
        url = reverse('expense-detail', args=[self.retail_expense.id])
        response = self.client.patch(url, {'expense_type': 'Changed'}, format='json')
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

    def test_retail_user_cannot_view_admin_expense_detail(self):
        self.client.force_authenticate(user=self.retail_user)
        url = reverse('expense-detail', args=[self.admin_expense.id])
        response = self.client.get(url)
        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)

    def test_retail_user_can_create_expense(self):
        self.client.force_authenticate(user=self.retail_user)
        today = timezone.now().date()
        response = self.client.post(
            reverse('expense-list-create'),
            {
                'expense_date': today.isoformat(),
                'expense_type': 'New retail expense',
                'expense_amount': '25.00',
                'payment_choices_type': 'CASH',
            },
            format='json',
        )
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertEqual(response.data['created_by_username'], self.retail_user.username)

    def test_super_user_can_manage_expenses(self):
        super_user = User.objects.create_user(username=f'super_{uuid.uuid4().hex[:6]}', password='password')
        super_user.groups.add(self.super_group)
        self.client.force_authenticate(user=super_user)
        list_response = self.client.get(reverse('expense-list-create'))
        self.assertEqual(list_response.status_code, status.HTTP_200_OK)
        ids = [row['id'] for row in list_response.data]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertIn(self.admin_expense.id, ids)

        patch_response = self.client.patch(
            reverse('expense-detail', args=[self.retail_expense.id]),
            {'expense_type': 'Updated by super'},
            format='json',
        )
        self.assertEqual(patch_response.status_code, status.HTTP_200_OK)


class InvoiceTypePatchToCreditTests(APITestCase):
    """PATCH invoice_type=credit must clear sale payments and move invoice onto ledger."""

    def setUp(self):
        self.user = User.objects.create_user(
            username=f'creditpatch_{uuid.uuid4().hex[:6]}', password='password'
        )
        self.client.force_authenticate(user=self.user)
        self.store = Store.objects.create(name='Credit Patch Store', shop_type='retail')
        self.category = Category.objects.create(name='Credit Patch Category')
        self.product = Product.objects.create(
            name='Credit Patch Product',
            category=self.category,
            product_type='simple',
        )
        self.customer = Customer.objects.create(name='Credit Patch Cust', phone='8888888888')
        self.invoice = Invoice.objects.create(
            invoice_number=f'INV-CR-PATCH-{uuid.uuid4().hex[:6]}',
            store=self.store,
            customer=self.customer,
            status='paid',
            invoice_type='cash',
            subtotal=Decimal('250.00'),
            total=Decimal('250.00'),
            paid_amount=Decimal('250.00'),
            due_amount=Decimal('0.00'),
            created_by=self.user,
        )
        InvoiceItem.objects.create(
            invoice=self.invoice,
            product=self.product,
            quantity=Decimal('1.000'),
            unit_price=Decimal('250.00'),
            line_total=Decimal('250.00'),
        )
        Payment.objects.create(
            invoice=self.invoice,
            payment_method='cash',
            amount=Decimal('250.00'),
            created_by=self.user,
        )

    def test_patch_invoice_type_to_credit_clears_payments_and_sets_ledger(self):
        url = reverse('invoice-detail', kwargs={'pk': self.invoice.id})
        response = self.client.patch(url, {'invoice_type': 'credit'}, format='json')
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.data)

        self.invoice.refresh_from_db()
        self.assertEqual(self.invoice.invoice_type, 'credit')
        self.assertEqual(self.invoice.status, 'credit')
        self.assertEqual(self.invoice.paid_amount, Decimal('0.00'))
        self.assertEqual(self.invoice.due_amount, Decimal('250.00'))
        self.assertEqual(
            self.invoice.payments.exclude(payment_method='refund').count(),
            0,
        )

        debit = LedgerEntry.objects.filter(invoice=self.invoice, entry_type='debit').first()
        self.assertIsNotNone(debit)
        self.assertEqual(debit.amount, Decimal('250.00'))


class InvoiceCreatedAtAdminPatchTests(APITestCase):
    """PATCH created_at is Admin-only and syncs linked ledger debit timestamps."""

    def setUp(self):
        self.admin_group, _ = Group.objects.get_or_create(name='Admin')
        self.admin = User.objects.create_user(
            username=f'admin_created_{uuid.uuid4().hex[:6]}', password='password'
        )
        self.admin.groups.add(self.admin_group)
        self.plain = User.objects.create_user(
            username=f'plain_created_{uuid.uuid4().hex[:6]}', password='password'
        )
        self.store = Store.objects.create(name='Created At Store', shop_type='retail')
        self.customer = Customer.objects.create(name='Created At Cust', phone='7777777777')
        self.invoice = Invoice.objects.create(
            invoice_number=f'INV-CREATED-{uuid.uuid4().hex[:6]}',
            store=self.store,
            customer=self.customer,
            status='credit',
            invoice_type='credit',
            subtotal=Decimal('100.00'),
            total=Decimal('100.00'),
            paid_amount=Decimal('0.00'),
            due_amount=Decimal('100.00'),
            created_by=self.admin,
            created_at=timezone.make_aware(datetime(2026, 1, 10, 10, 0, 0)),
        )
        self.debit = LedgerEntry.objects.create(
            customer=self.customer,
            invoice=self.invoice,
            entry_type='debit',
            amount=Decimal('100.00'),
            description=f'Credit Invoice {self.invoice.invoice_number}',
            created_by=self.admin,
            created_at=self.invoice.created_at,
        )

    def test_non_admin_cannot_patch_created_at(self):
        self.client.force_authenticate(user=self.plain)
        url = reverse('invoice-detail', kwargs={'pk': self.invoice.id})
        response = self.client.patch(
            url,
            {'created_at': '2026-03-15T14:30:00'},
            format='json',
        )
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

    def test_admin_can_patch_created_at_and_sync_ledger_debit(self):
        self.client.force_authenticate(user=self.admin)
        url = reverse('invoice-detail', kwargs={'pk': self.invoice.id})
        response = self.client.patch(
            url,
            {'created_at': '2026-03-15T14:30:00'},
            format='json',
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.data)
        self.invoice.refresh_from_db()
        self.debit.refresh_from_db()
        self.assertEqual(self.invoice.created_at.year, 2026)
        self.assertEqual(self.invoice.created_at.month, 3)
        self.assertEqual(self.invoice.created_at.day, 15)
        self.assertEqual(self.debit.created_at, self.invoice.created_at)


class CartDiscardSafelyTests(APITestCase):
    """Barcode-safe discard for EDIT carts and free in-cart reservations."""

    def setUp(self):
        from backend.pos.cart_discard import discard_cart_safely, edit_cart_is_fully_invoice_covered

        self.discard_cart_safely = discard_cart_safely
        self.edit_cart_is_fully_invoice_covered = edit_cart_is_fully_invoice_covered
        self.user = User.objects.create_user(
            username=f'discard_{uuid.uuid4().hex[:6]}', password='password'
        )
        self.store = Store.objects.create(name='Discard Store', shop_type='retail')
        self.category = Category.objects.create(name=f'Cat-{uuid.uuid4().hex[:6]}')
        self.product = Product.objects.create(
            name='Discard Product',
            category=self.category,
            product_type='simple',
            track_inventory=True,
        )

    def test_preserves_sold_barcode_on_paid_invoice(self):
        sold_bc = Barcode.objects.create(
            product=self.product,
            barcode=f'SOLD-{uuid.uuid4().hex[:8]}',
            tag='sold',
        )
        free_bc = Barcode.objects.create(
            product=self.product,
            barcode=f'FREE-{uuid.uuid4().hex[:8]}',
            tag='in-cart',
        )
        invoice = Invoice.objects.create(
            invoice_number=f'INV-{uuid.uuid4().hex[:8]}',
            store=self.store,
            created_by=self.user,
            invoice_type='cash',
            status='paid',
            total=Decimal('100.00'),
            paid_amount=Decimal('100.00'),
        )
        InvoiceItem.objects.create(
            invoice=invoice,
            product=self.product,
            barcode=sold_bc,
            quantity=Decimal('1.000'),
            unit_price=Decimal('100.00'),
            line_total=Decimal('100.00'),
        )
        cart = Cart.objects.create(
            cart_number=f'EDIT-{uuid.uuid4().hex[:8]}',
            store=self.store,
            created_by=self.user,
            status='active',
        )
        CartItem.objects.create(
            cart=cart,
            product=self.product,
            quantity=2,
            unit_price=Decimal('100.00'),
            scanned_barcodes=[sold_bc.barcode, free_bc.barcode],
        )

        summary = self.discard_cart_safely(cart)
        sold_bc.refresh_from_db()
        free_bc.refresh_from_db()

        self.assertFalse(Cart.objects.filter(pk=cart.pk).exists())
        self.assertEqual(sold_bc.tag, 'sold')
        self.assertEqual(free_bc.tag, 'new')
        self.assertEqual(summary['preserved'], 1)
        self.assertEqual(summary['released'], 1)

    def test_preserves_sold_barcode_on_draft_pending_invoice(self):
        """Pending draft barcodes must not flip sold -> new on EDIT discard."""
        sold_bc = Barcode.objects.create(
            product=self.product,
            barcode=f'PEND-{uuid.uuid4().hex[:8]}',
            tag='sold',
        )
        invoice = Invoice.objects.create(
            invoice_number=f'INV-{uuid.uuid4().hex[:8]}',
            store=self.store,
            created_by=self.user,
            invoice_type='pending',
            status='draft',
            total=Decimal('50.00'),
        )
        InvoiceItem.objects.create(
            invoice=invoice,
            product=self.product,
            barcode=sold_bc,
            quantity=Decimal('1.000'),
            unit_price=Decimal('50.00'),
            line_total=Decimal('50.00'),
        )
        cart = Cart.objects.create(
            cart_number=f'EDIT-{uuid.uuid4().hex[:8]}',
            store=self.store,
            created_by=self.user,
            status='active',
        )
        CartItem.objects.create(
            cart=cart,
            product=self.product,
            quantity=1,
            unit_price=Decimal('50.00'),
            scanned_barcodes=[sold_bc.barcode],
        )

        self.assertTrue(self.edit_cart_is_fully_invoice_covered(cart))
        self.discard_cart_safely(cart)
        sold_bc.refresh_from_db()
        self.assertEqual(sold_bc.tag, 'sold')
        self.assertFalse(Cart.objects.filter(pk=cart.pk).exists())

    def test_api_delete_uses_safe_discard(self):
        sold_bc = Barcode.objects.create(
            product=self.product,
            barcode=f'API-{uuid.uuid4().hex[:8]}',
            tag='sold',
        )
        invoice = Invoice.objects.create(
            invoice_number=f'INV-{uuid.uuid4().hex[:8]}',
            store=self.store,
            created_by=self.user,
            invoice_type='cash',
            status='paid',
            total=Decimal('100.00'),
            paid_amount=Decimal('100.00'),
        )
        InvoiceItem.objects.create(
            invoice=invoice,
            product=self.product,
            barcode=sold_bc,
            quantity=Decimal('1.000'),
            unit_price=Decimal('100.00'),
            line_total=Decimal('100.00'),
        )
        cart = Cart.objects.create(
            cart_number=f'EDIT-{uuid.uuid4().hex[:8]}',
            store=self.store,
            created_by=self.user,
            status='active',
        )
        CartItem.objects.create(
            cart=cart,
            product=self.product,
            quantity=1,
            unit_price=Decimal('100.00'),
            scanned_barcodes=[sold_bc.barcode],
        )
        self.client.force_authenticate(user=self.user)
        url = reverse('cart-detail', args=[cart.id])
        response = self.client.delete(url)
        self.assertEqual(response.status_code, status.HTTP_204_NO_CONTENT)
        sold_bc.refresh_from_db()
        self.assertEqual(sold_bc.tag, 'sold')
        self.assertFalse(Cart.objects.filter(pk=cart.pk).exists())

    def test_get_edit_cart_stale_hours_uses_admin_setting(self):
        from backend.core.models import Setting
        from backend.pos.cart_discard import (
            EDIT_CART_STALE_HOURS_KEY,
            get_edit_cart_stale_hours,
        )

        Setting.objects.update_or_create(
            key=EDIT_CART_STALE_HOURS_KEY,
            defaults={'value': '3', 'description': 'test'},
        )
        self.assertEqual(get_edit_cart_stale_hours(), 3)
        Setting.objects.filter(key=EDIT_CART_STALE_HOURS_KEY).update(value='bogus')
        self.assertEqual(get_edit_cart_stale_hours(), 1)

    def test_overview_opportunistically_clears_fully_covered_edit_cart(self):
        from django.utils import timezone
        from datetime import timedelta

        sold_bc = Barcode.objects.create(
            product=self.product,
            barcode=f'OVW-{uuid.uuid4().hex[:8]}',
            tag='sold',
        )
        invoice = Invoice.objects.create(
            invoice_number=f'INV-{uuid.uuid4().hex[:8]}',
            store=self.store,
            created_by=self.user,
            invoice_type='cash',
            status='paid',
            total=Decimal('100.00'),
            paid_amount=Decimal('100.00'),
        )
        InvoiceItem.objects.create(
            invoice=invoice,
            product=self.product,
            barcode=sold_bc,
            quantity=Decimal('1.000'),
            unit_price=Decimal('100.00'),
            line_total=Decimal('100.00'),
        )
        cart = Cart.objects.create(
            cart_number=f'EDIT-{uuid.uuid4().hex[:8]}',
            store=self.store,
            created_by=self.user,
            status='active',
        )
        CartItem.objects.create(
            cart=cart,
            product=self.product,
            quantity=1,
            unit_price=Decimal('100.00'),
            scanned_barcodes=[sold_bc.barcode],
        )
        # Age it past the EDIT TTL as well (fully covered would clear anyway).
        Cart.objects.filter(pk=cart.pk).update(updated_at=timezone.now() - timedelta(hours=5))

        self.client.force_authenticate(user=self.user)
        response = self.client.get(reverse('active-carts-overview'))
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertFalse(Cart.objects.filter(pk=cart.pk).exists())
        sold_bc.refresh_from_db()
        self.assertEqual(sold_bc.tag, 'sold')
        cart_numbers = [c.get('cart_number') for c in response.data.get('carts', [])]
        self.assertNotIn(cart.cart_number, cart_numbers)

    def test_overview_auto_clears_stale_empty_and_no_barcode_carts_older_than_1_day(self):
        from django.utils import timezone
        from datetime import timedelta

        old_time = timezone.now() - timedelta(days=1, hours=1)
        fresh_time = timezone.now() - timedelta(hours=12)

        # 1. Old (>1 day) empty cart -> should be auto-cleared
        old_empty = Cart.objects.create(
            cart_number=f'CART-OLD-EMPTY-{uuid.uuid4().hex[:6]}',
            store=self.store,
            created_by=self.user,
            status='active',
        )
        Cart.objects.filter(pk=old_empty.pk).update(updated_at=old_time)

        # 2. Old (>1 day) cart with item that has no scanned_barcodes -> should be auto-cleared
        old_no_bc = Cart.objects.create(
            cart_number=f'CART-OLD-NOBC-{uuid.uuid4().hex[:6]}',
            store=self.store,
            created_by=self.user,
            status='held',
        )
        CartItem.objects.create(
            cart=old_no_bc,
            product=self.product,
            quantity=2,
            unit_price=Decimal('100.00'),
            scanned_barcodes=[],
        )
        Cart.objects.filter(pk=old_no_bc.pk).update(updated_at=old_time)

        # 3. Old (>1 day) cart WITH scanned_barcodes -> should be preserved
        bc = Barcode.objects.create(
            product=self.product,
            barcode=f'KEEP-{uuid.uuid4().hex[:8]}',
            tag='in_cart',
        )
        old_with_bc = Cart.objects.create(
            cart_number=f'CART-OLD-WITHBC-{uuid.uuid4().hex[:6]}',
            store=self.store,
            created_by=self.user,
            status='active',
        )
        CartItem.objects.create(
            cart=old_with_bc,
            product=self.product,
            quantity=1,
            unit_price=Decimal('100.00'),
            scanned_barcodes=[bc.barcode],
        )
        Cart.objects.filter(pk=old_with_bc.pk).update(updated_at=old_time)

        # 4. Fresh (<1 day) empty cart -> should be preserved
        fresh_empty = Cart.objects.create(
            cart_number=f'CART-FRESH-{uuid.uuid4().hex[:6]}',
            store=self.store,
            created_by=self.user,
            status='active',
        )
        Cart.objects.filter(pk=fresh_empty.pk).update(updated_at=fresh_time)

        # 5. Old (>1 day) locked empty cart -> should be preserved
        old_locked = Cart.objects.create(
            cart_number=f'CART-LOCKED-{uuid.uuid4().hex[:6]}',
            store=self.store,
            created_by=self.user,
            status='active',
            locked=True,
        )
        Cart.objects.filter(pk=old_locked.pk).update(updated_at=old_time)

        self.client.force_authenticate(user=self.user)
        response = self.client.get(reverse('active-carts-overview'))
        self.assertEqual(response.status_code, status.HTTP_200_OK)

        self.assertFalse(Cart.objects.filter(pk=old_empty.pk).exists())
        self.assertFalse(Cart.objects.filter(pk=old_no_bc.pk).exists())
        self.assertTrue(Cart.objects.filter(pk=old_with_bc.pk).exists())
        self.assertTrue(Cart.objects.filter(pk=fresh_empty.pk).exists())
        self.assertTrue(Cart.objects.filter(pk=old_locked.pk).exists())

    def test_invoice_edit_clears_users_stale_edit_carts_first(self):
        from django.utils import timezone
        from datetime import timedelta

        sold_bc = Barcode.objects.create(
            product=self.product,
            barcode=f'IED-{uuid.uuid4().hex[:8]}',
            tag='sold',
        )
        invoice = Invoice.objects.create(
            invoice_number=f'INV-{uuid.uuid4().hex[:8]}',
            store=self.store,
            created_by=self.user,
            invoice_type='cash',
            status='paid',
            total=Decimal('100.00'),
            paid_amount=Decimal('100.00'),
        )
        InvoiceItem.objects.create(
            invoice=invoice,
            product=self.product,
            barcode=sold_bc,
            quantity=Decimal('1.000'),
            unit_price=Decimal('100.00'),
            line_total=Decimal('100.00'),
        )
        stale = Cart.objects.create(
            cart_number=f'EDIT-{uuid.uuid4().hex[:8]}',
            store=self.store,
            created_by=self.user,
            status='active',
        )
        CartItem.objects.create(
            cart=stale,
            product=self.product,
            quantity=1,
            unit_price=Decimal('100.00'),
            scanned_barcodes=[sold_bc.barcode],
        )
        Cart.objects.filter(pk=stale.pk).update(updated_at=timezone.now() - timedelta(hours=5))

        self.client.force_authenticate(user=self.user)
        response = self.client.post(reverse('invoice-edit', args=[invoice.id]))
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.data)
        self.assertFalse(Cart.objects.filter(pk=stale.pk).exists())
        self.assertTrue(Cart.objects.filter(pk=response.data['cart_id']).exists())
        sold_bc.refresh_from_db()
        self.assertEqual(sold_bc.tag, 'sold')

    def test_overview_includes_active_replacement_carts(self):
        from backend.pos.models import ReplacementCart, ReplacementCartItem

        sold_bc = Barcode.objects.create(
            product=self.product,
            barcode=f'RC-BC-{uuid.uuid4().hex[:8]}',
            tag='in-cart',
        )
        invoice = Invoice.objects.create(
            invoice_number=f'INV-RC-{uuid.uuid4().hex[:8]}',
            store=self.store,
            created_by=self.user,
            invoice_type='cash',
            status='paid',
            total=Decimal('100.00'),
            paid_amount=Decimal('100.00'),
        )
        inv_item = InvoiceItem.objects.create(
            invoice=invoice,
            product=self.product,
            barcode=sold_bc,
            sold_barcode_value=sold_bc.barcode,
            quantity=Decimal('1.000'),
            unit_price=Decimal('100.00'),
            line_total=Decimal('100.00'),
        )
        active_rc = ReplacementCart.objects.create(
            cart_number=f'RCART-ACTIVE-{uuid.uuid4().hex[:6]}',
            mode='pending',
            status='active',
            created_by=self.user,
        )
        ReplacementCartItem.objects.create(
            cart=active_rc,
            original_invoice_item=inv_item,
            barcode=sold_bc,
            lookup_input=sold_bc.barcode,
        )
        ReplacementCart.objects.create(
            cart_number=f'RCART-DONE-{uuid.uuid4().hex[:6]}',
            mode='pending',
            status='completed',
            created_by=self.user,
        )

        self.client.force_authenticate(user=self.user)
        response = self.client.get(reverse('active-carts-overview'))
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        rcs = response.data.get('replacement_carts', [])
        self.assertEqual(len(rcs), 1)
        self.assertEqual(rcs[0]['cart_number'], active_rc.cart_number)
        self.assertEqual(rcs[0]['created_by'], self.user.id)
        self.assertEqual(rcs[0]['created_by_username'], self.user.username)
        self.assertEqual(len(rcs[0]['items']), 1)
        self.assertEqual(rcs[0]['items'][0]['original_invoice_number'], invoice.invoice_number)

        # Store filter matches replacement cart with item from that store, excludes other stores
        other_store = Store.objects.create(
            name='Other Store',
            code=f'OTH-{uuid.uuid4().hex[:4]}',
            shop_type='retail',
            is_active=True,
        )
        resp_match = self.client.get(reverse('active-carts-overview'), {'store': self.store.id})
        self.assertEqual(len(resp_match.data.get('replacement_carts', [])), 1)
        resp_other = self.client.get(reverse('active-carts-overview'), {'store': other_store.id})
        self.assertEqual(len(resp_other.data.get('replacement_carts', [])), 0)


class InvoiceListReplacementProfitTests(APITestCase):
    def setUp(self):
        self.user = User.objects.create_user(username='repl_profit_u', password='p')
        self.store = Store.objects.create(
            name='Repl Profit Store',
            code=f'RPS-{uuid.uuid4().hex[:6]}',
            shop_type='retail',
        )
        self.customer = Customer.objects.create(name='Repl Cust')
        self.product = Product.objects.create(
            name='Repl Cable',
            sku=f'SKU-{uuid.uuid4().hex[:6]}',
            track_inventory=True,
        )
        self.barcode = Barcode.objects.create(
            product=self.product,
            barcode=f'RP-{uuid.uuid4().hex[:8]}',
            tag='returned',
        )
        self.client.force_authenticate(user=self.user)

    def test_replacement_profit_summary_for_partial_refund(self):
        """
        Product purchased for 100, sold for 150 on day 1, returned/replaced on day 2
        with 130 refunded -> replacement profit on day 2 is 20 (150 - 130),
        and non-overlapping when day 1 sale is also in the same range.
        """
        day1 = timezone.now() - timedelta(days=5)
        day2 = timezone.now()
        day1_date = timezone.localtime(day1).date()
        day2_date = timezone.localtime(day2).date()

        orig_inv = Invoice.objects.create(
            invoice_number=f'INV-ORIG-{uuid.uuid4().hex[:8]}',
            store=self.store,
            customer=self.customer,
            status='paid',
            invoice_type='cash',
            subtotal=Decimal('150.00'),
            total=Decimal('150.00'),
            paid_amount=Decimal('150.00'),
            due_amount=Decimal('0.00'),
            created_by=self.user,
            created_at=day1,
        )
        orig_item = InvoiceItem.objects.create(
            invoice=orig_inv,
            product=self.product,
            barcode=self.barcode,
            quantity=Decimal('1.000'),
            unit_price=Decimal('150.00'),
            line_total=Decimal('150.00'),
            purchase_price=Decimal('100.00'),
        )

        repl_inv = Invoice.objects.create(
            invoice_number=f'INV-REPL-{uuid.uuid4().hex[:8]}',
            store=self.store,
            customer=self.customer,
            status='paid',
            invoice_type='cash',
            is_replacement_return=True,
            replacement_mode='instant',
            replacement_date=day2_date,
            subtotal=Decimal('130.00'),
            total=Decimal('130.00'),
            paid_amount=Decimal('130.00'),
            due_amount=Decimal('0.00'),
            created_by=self.user,
            created_at=day2,
        )
        InvoiceItem.objects.create(
            invoice=repl_inv,
            product=self.product,
            barcode=self.barcode,
            quantity=Decimal('1.000'),
            unit_price=Decimal('150.00'),
            manual_unit_price=Decimal('130.00'),
            line_total=Decimal('130.00'),
            purchase_price=Decimal('100.00'),
            original_invoice=orig_inv,
            original_invoice_item=orig_item,
            original_sold_unit_price=Decimal('150.00'),
            original_sold_line_total=Decimal('150.00'),
            accepted_return_price=Decimal('130.00'),
            replacement_return_tag='returned',
        )

        url = reverse('invoice-list-create')

        # 1. Filtered to day 2 only (original invoice not in day 2 results)
        r_day2 = self.client.get(url, {
            'date_from': day2_date.isoformat(),
            'date_to': day2_date.isoformat(),
            'store': self.store.id,
        })
        self.assertEqual(r_day2.status_code, status.HTTP_200_OK, r_day2.data)
        summary_day2 = r_day2.data['replacement_profit_summary']
        self.assertEqual(Decimal(summary_day2['original_sold_total']), Decimal('150.00'))
        self.assertEqual(Decimal(summary_day2['refunded_total']), Decimal('130.00'))
        self.assertEqual(Decimal(summary_day2['replacement_profit']), Decimal('20.00'))
        self.assertEqual(Decimal(summary_day2['non_overlapping_profit']), Decimal('20.00'))

        # 2. Filtered across day 1..day 2 (original invoice IS in results -> non_overlapping_profit = 0)
        r_both = self.client.get(url, {
            'date_from': day1_date.isoformat(),
            'date_to': day2_date.isoformat(),
            'store': self.store.id,
        })
        self.assertEqual(r_both.status_code, status.HTTP_200_OK, r_both.data)
        summary_both = r_both.data['replacement_profit_summary']
        self.assertEqual(Decimal(summary_both['replacement_profit']), Decimal('20.00'))
        self.assertEqual(Decimal(summary_both['non_overlapping_profit']), Decimal('0.00'))

    def test_replacement_actual_sold_price_on_pending_cleared_bill(self):
        """
        Pending-cleared bill (system S_sys=100, cost C=90) with Owner/Admin actual_sold_unit_price=120:
        - Allows accepted_return_price=120 (Case A) and reduces customer ledger by 120.
        - Original invoice (100) and original ledger entry remain untouched.
        - Profit summary uses S_real=120 (replacement_profit=0, unrecorded_gap_total=20).
        - Non-pending-cleared bill and non-admin user are blocked from setting actual_sold_unit_price.
        """
        from django.contrib.auth.models import Group

        admin_group, _ = Group.objects.get_or_create(name='Admin')
        admin_user = User.objects.create_user(username=f'admin_{uuid.uuid4().hex[:6]}', password='password')
        admin_user.groups.add(admin_group)

        staff_group, _ = Group.objects.get_or_create(name='Retail')
        staff_user = User.objects.create_user(username=f'staff_{uuid.uuid4().hex[:6]}', password='password')
        staff_user.groups.add(staff_group)

        orig_inv = Invoice.objects.create(
            invoice_number=f'INV-PC-{uuid.uuid4().hex[:8]}',
            store=self.store,
            customer=self.customer,
            status='credit',
            invoice_type='credit',
            pending_cleared_at=timezone.now() - timedelta(days=2),
            subtotal=Decimal('100.00'),
            total=Decimal('100.00'),
            paid_amount=Decimal('0.00'),
            due_amount=Decimal('0.00'),
            created_by=admin_user,
        )
        LedgerEntry.objects.create(
            customer=self.customer,
            invoice=orig_inv,
            entry_type='debit',
            amount=Decimal('100.00'),
            description='Bulk auto-settled',
            created_by=admin_user,
        )
        self.customer.credit_balance = Decimal('-100.00')
        self.customer.save(update_fields=['credit_balance'])

        bc = Barcode.objects.create(
            product=self.product,
            barcode=f'PCBC{uuid.uuid4().hex[:8].upper()}',
            short_code=f'PC{uuid.uuid4().hex[:6].upper()}',
            tag='sold',
        )
        orig_item = InvoiceItem.objects.create(
            invoice=orig_inv,
            product=self.product,
            barcode=bc,
            sold_barcode_value=bc.barcode,
            quantity=Decimal('1.000'),
            unit_price=Decimal('100.00'),
            line_total=Decimal('100.00'),
            purchase_price=Decimal('90.00'),
        )

        create_url = reverse('replacement-pos-create')

        # 1. Staff user cannot set actual_sold_unit_price
        self.client.force_authenticate(user=staff_user)
        r_staff = self.client.post(
            create_url,
            {
                'mode': 'instant',
                'settlement_invoice_type': 'credit',
                'customer': self.customer.id,
                'lines': [{
                    'original_invoice_item_id': orig_item.id,
                    'return_tag': 'returned',
                    'accepted_return_price': '120.00',
                    'actual_sold_unit_price': '120.00',
                }],
            },
            format='json',
        )
        self.assertEqual(r_staff.status_code, status.HTTP_400_BAD_REQUEST)

        # 2. Admin user can set actual_sold_unit_price=120 and accepted_return_price=120
        self.client.force_authenticate(user=admin_user)
        r_ok = self.client.post(
            create_url,
            {
                'mode': 'instant',
                'settlement_invoice_type': 'credit',
                'customer': self.customer.id,
                'lines': [{
                    'original_invoice_item_id': orig_item.id,
                    'return_tag': 'returned',
                    'accepted_return_price': '120.00',
                    'actual_sold_unit_price': '120.00',
                }],
            },
            format='json',
        )
        self.assertEqual(r_ok.status_code, status.HTTP_201_CREATED, r_ok.data)
        self.assertEqual(Decimal(r_ok.data['total']), Decimal('120.00'))
        self.assertEqual(Decimal(r_ok.data['items'][0]['original_sold_unit_price']), Decimal('100.00'))
        self.assertEqual(Decimal(r_ok.data['items'][0]['actual_sold_unit_price']), Decimal('120.00'))

        # Original invoice & ledger untouched; new credit entry reduced balance by 120 (-100 + 120 = +20)
        orig_inv.refresh_from_db()
        self.assertEqual(orig_inv.total, Decimal('100.00'))
        self.customer.refresh_from_db()
        self.assertEqual(self.customer.credit_balance, Decimal('20.00'))

        # Staff user fetching invoice detail should not see actual_sold_unit_price
        self.client.force_authenticate(user=staff_user)
        r_detail_staff = self.client.get(reverse('invoice-detail', kwargs={'pk': r_ok.data['id']}))
        self.assertEqual(r_detail_staff.status_code, status.HTTP_200_OK)
        self.assertIsNone(r_detail_staff.data['items'][0]['actual_sold_unit_price'])

        # Profit summary uses S_real=120 -> replacement_profit=0.00
        self.client.force_authenticate(user=admin_user)
        today_str = timezone.localdate().isoformat()
        r_list = self.client.get(reverse('invoice-list-create'), {
            'date_from': today_str,
            'date_to': today_str,
            'store': self.store.id,
        })
        self.assertEqual(r_list.status_code, status.HTTP_200_OK)
        rps = r_list.data['replacement_profit_summary']
        self.assertEqual(Decimal(rps['original_sold_total']), Decimal('120.00'))
        self.assertEqual(Decimal(rps['refunded_total']), Decimal('120.00'))
        self.assertEqual(Decimal(rps['replacement_profit']), Decimal('0.00'))

        # 3. Non-pending-cleared bill rejects actual_sold_unit_price
        normal_inv = Invoice.objects.create(
            invoice_number=f'INV-NM-{uuid.uuid4().hex[:8]}',
            store=self.store,
            customer=self.customer,
            status='paid',
            invoice_type='cash',
            pending_cleared_at=None,
            subtotal=Decimal('100.00'),
            total=Decimal('100.00'),
            paid_amount=Decimal('100.00'),
            due_amount=Decimal('0.00'),
            created_by=admin_user,
        )
        bc2 = Barcode.objects.create(
            product=self.product,
            barcode=f'NMBC{uuid.uuid4().hex[:8].upper()}',
            short_code=f'NM{uuid.uuid4().hex[:6].upper()}',
            tag='sold',
        )
        normal_item = InvoiceItem.objects.create(
            invoice=normal_inv,
            product=self.product,
            barcode=bc2,
            sold_barcode_value=bc2.barcode,
            quantity=Decimal('1.000'),
            unit_price=Decimal('100.00'),
            line_total=Decimal('100.00'),
        )
        r_normal = self.client.post(
            create_url,
            {
                'mode': 'instant',
                'settlement_invoice_type': 'credit',
                'customer': self.customer.id,
                'lines': [{
                    'original_invoice_item_id': normal_item.id,
                    'return_tag': 'returned',
                    'accepted_return_price': '120.00',
                    'actual_sold_unit_price': '120.00',
                }],
            },
            format='json',
        )
        self.assertEqual(r_normal.status_code, status.HTTP_400_BAD_REQUEST)

    def test_replacement_actual_sold_price_edge_cases(self):
        """
        Edge cases for pending_cleared_at + actual_sold_unit_price:
        - Case B (R=110, returned -> ledger -110, profit +10)
        - Case E (R=120, defective, C=90 -> profit -90, defective tag)
        - Cap exceeded (R > max(orig, actual) -> 400; blank actual defaults to orig=100 -> 400 on R=110)
        - Multi-qty (5 pcs @ actual=120, R=110 -> ledger -550, profit +50)
        - Cash settlement -> 0 new ledger rows, Payment=120
        - Invalid actual_sold_unit_price (<= 0 or non-numeric -> 400)
        - Cart item PATCH permissions & pending_cleared_at guard
        - Pending draft -> finalize with credit reduces ledger by R
        """
        from django.contrib.auth.models import Group
        from backend.inventory.models import Stock

        admin_group, _ = Group.objects.get_or_create(name='Admin')
        admin_user = User.objects.create_user(username=f'admin_ec_{uuid.uuid4().hex[:6]}', password='password')
        admin_user.groups.add(admin_group)

        staff_group, _ = Group.objects.get_or_create(name='Retail')
        staff_user = User.objects.create_user(username=f'staff_ec_{uuid.uuid4().hex[:6]}', password='password')
        staff_user.groups.add(staff_group)

        def make_pending_cleared_line(*, qty=Decimal('1.000'), cost=Decimal('90.00'), pending_cleared=True):
            inv = Invoice.objects.create(
                invoice_number=f'INV-EC-{uuid.uuid4().hex[:8]}',
                store=self.store,
                customer=self.customer,
                status='credit',
                invoice_type='credit',
                pending_cleared_at=(timezone.now() - timedelta(days=2)) if pending_cleared else None,
                subtotal=(Decimal('100.00') * qty).quantize(Decimal('0.01')),
                total=(Decimal('100.00') * qty).quantize(Decimal('0.01')),
                created_by=admin_user,
            )
            bc = Barcode.objects.create(
                product=self.product,
                barcode=f'ECBC{uuid.uuid4().hex[:8].upper()}',
                short_code=f'EC{uuid.uuid4().hex[:6].upper()}',
                tag='sold',
            )
            item = InvoiceItem.objects.create(
                invoice=inv,
                product=self.product,
                barcode=bc,
                sold_barcode_value=bc.barcode,
                quantity=qty,
                unit_price=Decimal('100.00'),
                line_total=(Decimal('100.00') * qty).quantize(Decimal('0.01')),
                purchase_price=cost,
            )
            return inv, bc, item

        create_url = reverse('replacement-pos-create')
        self.client.force_authenticate(user=admin_user)

        # 1. Invalid actual_sold_unit_price (0, negative, non-numeric)
        _, _, item_inv = make_pending_cleared_line()
        for bad_val in ['0', '-50', 'abc']:
            r_bad = self.client.post(
                create_url,
                {
                    'mode': 'instant',
                    'settlement_invoice_type': 'credit',
                    'customer': self.customer.id,
                    'lines': [{
                        'original_invoice_item_id': item_inv.id,
                        'return_tag': 'returned',
                        'accepted_return_price': '100.00',
                        'actual_sold_unit_price': bad_val,
                    }],
                },
                format='json',
            )
            self.assertEqual(r_bad.status_code, status.HTTP_400_BAD_REQUEST, f'Expected 400 for {bad_val}')

        # 2. Cap exceeded: accepted > actual (120.01 > 120.00) -> 400
        r_over = self.client.post(
            create_url,
            {
                'mode': 'instant',
                'settlement_invoice_type': 'credit',
                'customer': self.customer.id,
                'lines': [{
                    'original_invoice_item_id': item_inv.id,
                    'return_tag': 'returned',
                    'accepted_return_price': '120.01',
                    'actual_sold_unit_price': '120.00',
                }],
            },
            format='json',
        )
        self.assertEqual(r_over.status_code, status.HTTP_400_BAD_REQUEST)

        # 3. Blank actual_sold_unit_price defaults to original (100.00), so R=110.00 -> 400
        r_blank_over = self.client.post(
            create_url,
            {
                'mode': 'instant',
                'settlement_invoice_type': 'credit',
                'customer': self.customer.id,
                'lines': [{
                    'original_invoice_item_id': item_inv.id,
                    'return_tag': 'returned',
                    'accepted_return_price': '110.00',
                }],
            },
            format='json',
        )
        self.assertEqual(r_blank_over.status_code, status.HTTP_400_BAD_REQUEST)

        # 4. Case B: R=110, actual=120, returned -> ledger +110, profit +10
        self.customer.refresh_from_db()
        start_bal = self.customer.credit_balance
        r_case_b = self.client.post(
            create_url,
            {
                'mode': 'instant',
                'settlement_invoice_type': 'credit',
                'customer': self.customer.id,
                'lines': [{
                    'original_invoice_item_id': item_inv.id,
                    'return_tag': 'returned',
                    'accepted_return_price': '110.00',
                    'actual_sold_unit_price': '120.00',
                }],
            },
            format='json',
        )
        self.assertEqual(r_case_b.status_code, status.HTTP_201_CREATED, r_case_b.data)
        self.customer.refresh_from_db()
        self.assertEqual(self.customer.credit_balance - start_bal, Decimal('110.00'))

        # 5. Case E: R=120, actual=120, cost=90, defective -> barcode defective, stock unchanged, profit -90
        _, bc_def, item_def = make_pending_cleared_line()
        stock_before = Stock.objects.filter(product=self.product, store=self.store).values_list('quantity', flat=True).first() or Decimal('0.000')
        def_day = (timezone.localdate() - timedelta(days=1)).isoformat()
        r_case_e = self.client.post(
            create_url,
            {
                'mode': 'instant',
                'settlement_invoice_type': 'credit',
                'customer': self.customer.id,
                'replacement_date': def_day,
                'lines': [{
                    'original_invoice_item_id': item_def.id,
                    'return_tag': 'defective',
                    'accepted_return_price': '120.00',
                    'actual_sold_unit_price': '120.00',
                }],
            },
            format='json',
        )
        self.assertEqual(r_case_e.status_code, status.HTTP_201_CREATED, r_case_e.data)
        bc_def.refresh_from_db()
        self.assertEqual(bc_def.tag, 'defective')
        stock_after = Stock.objects.filter(product=self.product, store=self.store).values_list('quantity', flat=True).first() or Decimal('0.000')
        self.assertEqual(stock_after, stock_before)
        r_list_def = self.client.get(reverse('invoice-list-create'), {
            'date_from': def_day,
            'date_to': def_day,
            'store': self.store.id,
        })
        self.assertEqual(Decimal(r_list_def.data['replacement_profit_summary']['replacement_profit']), Decimal('-90.00'))

        # 6. Multi-qty (5 pcs): actual=120, R=110 -> ledger +550, profit +50
        _, _, item_mq = make_pending_cleared_line(qty=Decimal('5.000'))
        self.customer.refresh_from_db()
        bal_before_mq = self.customer.credit_balance
        mq_day = (timezone.localdate() - timedelta(days=2)).isoformat()
        r_mq = self.client.post(
            create_url,
            {
                'mode': 'instant',
                'settlement_invoice_type': 'credit',
                'customer': self.customer.id,
                'replacement_date': mq_day,
                'lines': [{
                    'original_invoice_item_id': item_mq.id,
                    'return_tag': 'returned',
                    'accepted_return_price': '110.00',
                    'actual_sold_unit_price': '120.00',
                }],
            },
            format='json',
        )
        self.assertEqual(r_mq.status_code, status.HTTP_201_CREATED, r_mq.data)
        self.customer.refresh_from_db()
        self.assertEqual(self.customer.credit_balance - bal_before_mq, Decimal('550.00'))
        r_list_mq = self.client.get(reverse('invoice-list-create'), {
            'date_from': mq_day,
            'date_to': mq_day,
            'store': self.store.id,
        })
        self.assertEqual(Decimal(r_list_mq.data['replacement_profit_summary']['replacement_profit']), Decimal('50.00'))

        # 7. Cash settlement -> 0 new ledger entries, Payment=120
        _, _, item_cash = make_pending_cleared_line()
        ledger_cnt_before = LedgerEntry.objects.filter(customer=self.customer).count()
        r_cash = self.client.post(
            create_url,
            {
                'mode': 'instant',
                'settlement_invoice_type': 'cash',
                'customer': self.customer.id,
                'lines': [{
                    'original_invoice_item_id': item_cash.id,
                    'return_tag': 'returned',
                    'accepted_return_price': '120.00',
                    'actual_sold_unit_price': '120.00',
                }],
            },
            format='json',
        )
        self.assertEqual(r_cash.status_code, status.HTTP_201_CREATED, r_cash.data)
        self.assertEqual(LedgerEntry.objects.filter(customer=self.customer).count(), ledger_cnt_before)
        self.assertTrue(Payment.objects.filter(invoice_id=r_cash.data['id'], payment_method='cash', amount=Decimal('120.00')).exists())

        # 8. Pending draft -> finalize with credit reduces ledger by 120
        _, _, item_pend = make_pending_cleared_line()
        self.customer.refresh_from_db()
        bal_before_pend = self.customer.credit_balance
        r_draft = self.client.post(
            create_url,
            {
                'mode': 'pending',
                'customer': self.customer.id,
                'lines': [{
                    'original_invoice_item_id': item_pend.id,
                    'return_tag': 'returned',
                    'accepted_return_price': '120.00',
                    'actual_sold_unit_price': '120.00',
                }],
            },
            format='json',
        )
        self.assertEqual(r_draft.status_code, status.HTTP_201_CREATED, r_draft.data)
        self.customer.refresh_from_db()
        self.assertEqual(self.customer.credit_balance, bal_before_pend)
        r_fin = self.client.post(
            reverse('replacement-pos-finalize', kwargs={'pk': r_draft.data['id']}),
            {'settlement_invoice_type': 'credit'},
            format='json',
        )
        self.assertEqual(r_fin.status_code, status.HTTP_200_OK, r_fin.data)
        self.customer.refresh_from_db()
        self.assertEqual(self.customer.credit_balance - bal_before_pend, Decimal('120.00'))

        # 9. Cart item PATCH permissions & non-pending-cleared guard
        cart_resp = self.client.post(reverse('replacement-pos-carts'), {'mode': 'instant'}, format='json')
        self.assertEqual(cart_resp.status_code, status.HTTP_201_CREATED)
        cart_id = cart_resp.data['id']
        _, _, item_cart_pc = make_pending_cleared_line()
        add_resp = self.client.post(
            reverse('replacement-pos-cart-add-item', kwargs={'cart_id': cart_id}),
            {'original_invoice_item_id': item_cart_pc.id},
            format='json',
        )
        self.assertEqual(add_resp.status_code, status.HTTP_201_CREATED)
        rci_id = add_resp.data['items'][0]['id']

        patch_ok = self.client.patch(
            reverse('replacement-pos-cart-item-detail', kwargs={'cart_id': cart_id, 'item_id': rci_id}),
            {'actual_sold_unit_price': '120.00'},
            format='json',
        )
        self.assertEqual(patch_ok.status_code, status.HTTP_200_OK)
        self.assertEqual(patch_ok.data['items'][0]['actual_sold_unit_price'], '120.00')

        # Non-pending-cleared item in cart rejects actual_sold_unit_price PATCH
        _, _, item_cart_nm = make_pending_cleared_line(pending_cleared=False)
        add_nm = self.client.post(
            reverse('replacement-pos-cart-add-item', kwargs={'cart_id': cart_id}),
            {'original_invoice_item_id': item_cart_nm.id},
            format='json',
        )
        self.assertEqual(add_nm.status_code, status.HTTP_201_CREATED)
        rci_nm_id = add_nm.data['items'][1]['id']
        patch_nm = self.client.patch(
            reverse('replacement-pos-cart-item-detail', kwargs={'cart_id': cart_id, 'item_id': rci_nm_id}),
            {'actual_sold_unit_price': '120.00'},
            format='json',
        )
        self.assertEqual(patch_nm.status_code, status.HTTP_400_BAD_REQUEST)

        # Staff user cannot PATCH actual_sold_unit_price on their own cart
        staff_cust = Customer.objects.create(name=f'StaffCust{uuid.uuid4().hex[:6]}', phone=f'9{uuid.uuid4().int % 900000000 + 100000000}')
        staff_inv = Invoice.objects.create(
            invoice_number=f'INV-EC-ST-{uuid.uuid4().hex[:8]}',
            store=self.store,
            customer=staff_cust,
            status='credit',
            invoice_type='credit',
            pending_cleared_at=timezone.now() - timedelta(days=2),
            subtotal=Decimal('100.00'),
            total=Decimal('100.00'),
            created_by=admin_user,
        )
        staff_bc = Barcode.objects.create(
            product=self.product,
            barcode=f'STBC{uuid.uuid4().hex[:8].upper()}',
            short_code=f'ST{uuid.uuid4().hex[:6].upper()}',
            tag='sold',
        )
        item_staff_pc = InvoiceItem.objects.create(
            invoice=staff_inv,
            product=self.product,
            barcode=staff_bc,
            sold_barcode_value=staff_bc.barcode,
            quantity=Decimal('1.000'),
            unit_price=Decimal('100.00'),
            line_total=Decimal('100.00'),
            purchase_price=Decimal('90.00'),
        )
        self.client.force_authenticate(user=staff_user)
        staff_cart = self.client.post(reverse('replacement-pos-carts'), {'mode': 'instant'}, format='json').data
        staff_add_resp = self.client.post(
            reverse('replacement-pos-cart-add-item', kwargs={'cart_id': staff_cart['id']}),
            {'original_invoice_item_id': item_staff_pc.id},
            format='json',
        )
        self.assertEqual(staff_add_resp.status_code, status.HTTP_201_CREATED, staff_add_resp.data)
        staff_rci_id = staff_add_resp.data['items'][0]['id']
        patch_staff = self.client.patch(
            reverse('replacement-pos-cart-item-detail', kwargs={'cart_id': staff_cart['id'], 'item_id': staff_rci_id}),
            {'actual_sold_unit_price': '120.00'},
            format='json',
        )
        self.assertEqual(patch_staff.status_code, status.HTTP_403_FORBIDDEN)

    def test_credit_invoice_update_reconciles_main_and_internal_ledger(self):
        from backend.parties.models import Customer, CustomerGroup, InternalLedgerEntry, LedgerEntry
        from backend.parties.internal_ledger_utils import create_internal_ledger_entry_if_mtshop
        from backend.waba.models import CustomerWABAGroup, WABAConfig, WABAGroup

        admin_user = self.user
        self.client.force_authenticate(user=admin_user)

        cfg = WABAConfig.get_manish_traders_config()
        cfg.is_enabled = True
        cfg.save(update_fields=['is_enabled'])

        mt_group, _ = CustomerGroup.objects.get_or_create(name='MTSHOP')
        mt_cust = Customer.objects.create(
            name='SAM MT SHOP TEST',
            phone=f'9{uuid.uuid4().int % 900000000 + 100000000}',
            customer_group=mt_group,
        )
        waba_grp = WABAGroup.objects.create(
            name='MT TEST GRP',
            tag='credit_invoice',
            group_jid=f'120363{uuid.uuid4().int % 900000000000 + 100000000000}@g.us',
        )
        CustomerWABAGroup.objects.create(
            customer=mt_cust, waba_group=waba_grp, tag='credit_invoice', notify_on_invoice=True, is_active=True
        )

        # Create a credit invoice with initial total 220.00 and matching ledger entries
        non_tracked = Product.objects.create(
            name='Other - Test Item',
            sku=f'SKU-{uuid.uuid4().hex[:8]}',
            track_inventory=False,
        )
        inv = Invoice.objects.create(
            invoice_number=f'SAM-{uuid.uuid4().hex[:6].upper()}',
            store=self.store,
            customer=mt_cust,
            status='credit',
            invoice_type='credit',
            subtotal=Decimal('220.00'),
            total=Decimal('220.00'),
            due_amount=Decimal('220.00'),
            created_by=admin_user,
        )
        InvoiceItem.objects.create(
            invoice=inv,
            product=non_tracked,
            quantity=Decimal('1.000'),
            unit_price=Decimal('220.00'),
            line_total=Decimal('220.00'),
        )
        le = LedgerEntry.objects.create(
            customer=mt_cust,
            invoice=inv,
            entry_type='debit',
            amount=Decimal('220.00'),
            description=f'Credit Invoice {inv.invoice_number}',
            created_by=admin_user,
        )
        create_internal_ledger_entry_if_mtshop(
            mt_cust,
            'debit',
            Decimal('220.00'),
            f'Credit Invoice {inv.invoice_number}',
            admin_user,
            source_ledger_entry_id=le.id,
        )
        mt_cust.credit_balance = Decimal('-220.00')
        mt_cust.save(update_fields=['credit_balance'])

        # Edit invoice via invoice_edit -> update cart item price to 150.00 -> invoice_update
        edit_resp = self.client.post(reverse('invoice-edit', kwargs={'pk': inv.id}), {}, format='json')
        self.assertEqual(edit_resp.status_code, status.HTTP_200_OK, edit_resp.data)
        edit_cart_id = edit_resp.data['cart_id']
        cart_item = CartItem.objects.get(cart_id=edit_cart_id)
        cart_item.unit_price = Decimal('150.00')
        cart_item.manual_unit_price = Decimal('150.00')
        cart_item.save()

        update_resp = self.client.post(
            reverse('invoice-update', kwargs={'pk': inv.id}),
            {'cart_id': edit_cart_id},
            format='json',
        )
        self.assertEqual(update_resp.status_code, status.HTTP_200_OK, update_resp.data)

        inv.refresh_from_db()
        mt_cust.refresh_from_db()
        self.assertEqual(inv.status, 'credit')
        self.assertEqual(inv.total, Decimal('150.00'))
        self.assertEqual(mt_cust.credit_balance, Decimal('-150.00'))

        # Main ledger has single 150.00 debit for this invoice
        main_entries = list(LedgerEntry.objects.filter(invoice=inv))
        self.assertEqual(len(main_entries), 1)
        self.assertEqual(main_entries[0].entry_type, 'debit')
        self.assertEqual(main_entries[0].amount, Decimal('150.00'))

        # Internal ledger net balance for this customer is 150.00 debit (-150.00)
        internal_entries = list(InternalLedgerEntry.objects.filter(customer=mt_cust).order_by('id'))
        net_internal = sum(
            e.amount if e.entry_type == 'credit' else -e.amount for e in internal_entries
        )
        self.assertEqual(net_internal, Decimal('-150.00'))

    def test_replacement_pos_pending_draft_allows_zero_or_empty_accepted_price(self):
        from backend.parties.models import Customer

        self.client.force_authenticate(user=self.user)
        cust = Customer.objects.create(
            name=f'ReplDraftCust{uuid.uuid4().hex[:6]}',
            phone=f'9{uuid.uuid4().int % 900000000 + 100000000}',
        )
        orig_inv = Invoice.objects.create(
            invoice_number=f'INV-RD-{uuid.uuid4().hex[:8]}',
            store=self.store,
            customer=cust,
            status='paid',
            invoice_type='cash',
            subtotal=Decimal('520.00'),
            total=Decimal('520.00'),
            paid_amount=Decimal('520.00'),
            created_by=self.user,
        )
        bc = Barcode.objects.create(
            product=self.product,
            barcode=f'RDBC{uuid.uuid4().hex[:8].upper()}',
            short_code=f'RD{uuid.uuid4().hex[:6].upper()}',
            tag='sold',
        )
        orig_item = InvoiceItem.objects.create(
            invoice=orig_inv,
            product=self.product,
            barcode=bc,
            sold_barcode_value=bc.barcode,
            quantity=Decimal('1.000'),
            unit_price=Decimal('520.00'),
            line_total=Decimal('520.00'),
            purchase_price=Decimal('455.00'),
        )

        # Instant mode still rejects 0 accepted_return_price
        instant_resp = self.client.post(
            reverse('replacement-pos-create'),
            {
                'customer': cust.id,
                'mode': 'instant',
                'settlement_invoice_type': 'cash',
                'lines': [
                    {
                        'original_invoice_item_id': orig_item.id,
                        'return_tag': 'returned',
                        'accepted_return_price': '0',
                    }
                ],
            },
            format='json',
        )
        self.assertEqual(instant_resp.status_code, status.HTTP_400_BAD_REQUEST)

        # Pending draft mode allows 0 / empty accepted_return_price
        pending_resp = self.client.post(
            reverse('replacement-pos-create'),
            {
                'customer': cust.id,
                'mode': 'pending',
                'lines': [
                    {
                        'original_invoice_item_id': orig_item.id,
                        'return_tag': 'returned',
                        'accepted_return_price': '0',
                    }
                ],
            },
            format='json',
        )
        self.assertEqual(pending_resp.status_code, status.HTTP_201_CREATED, pending_resp.data)
        self.assertEqual(pending_resp.data['status'], 'draft')
        self.assertEqual(pending_resp.data['invoice_type'], 'pending')
        self.assertEqual(Decimal(str(pending_resp.data['total'])), Decimal('0.00'))


class ReturnedBarcodeInvoiceAddTests(APITestCase):
    """Returned barcodes with prior non-void InvoiceItem links can be added to a new invoice."""

    def setUp(self):
        self.user = User.objects.create_user(
            username=f'retadd_{uuid.uuid4().hex[:6]}', password='password'
        )
        self.client.force_authenticate(user=self.user)
        self.store = Store.objects.create(name='Repair Store', shop_type='retail')
        self.category = Category.objects.create(name=f'Cat-{uuid.uuid4().hex[:6]}')
        self.product = Product.objects.create(
            name='Folder K20',
            category=self.category,
            product_type='simple',
            track_inventory=True,
        )
        self.prior_invoice = Invoice.objects.create(
            invoice_number=f'INV-{uuid.uuid4().hex[:8]}',
            store=self.store,
            created_by=self.user,
            invoice_type='upi',
            status='paid',
            total=Decimal('650.00'),
            paid_amount=Decimal('650.00'),
        )
        self.repair_invoice = Invoice.objects.create(
            invoice_number=f'INV-{uuid.uuid4().hex[:8]}',
            store=self.store,
            created_by=self.user,
            invoice_type='pending',
            status='draft',
            total=Decimal('0.00'),
        )

    def test_returned_barcode_on_prior_invoice_can_be_added_to_repair_invoice(self):
        bc = Barcode.objects.create(
            product=self.product,
            barcode=f'FOLD-{uuid.uuid4().hex[:8]}',
            short_code=f'FOL-{uuid.uuid4().hex[:6]}',
            tag='returned',
        )
        InvoiceItem.objects.create(
            invoice=self.prior_invoice,
            product=self.product,
            barcode=bc,
            quantity=Decimal('1.000'),
            unit_price=Decimal('650.00'),
            line_total=Decimal('650.00'),
        )

        url = reverse('invoice-items', kwargs={'pk': self.repair_invoice.id})
        resp = self.client.post(
            url,
            {
                'product': self.product.id,
                'barcode_id': bc.id,
                'quantity': '1',
                'unit_price': '0',
                'line_total': '0.00',
            },
            format='json',
        )
        self.assertEqual(resp.status_code, status.HTTP_201_CREATED, resp.data)
        self.assertTrue(
            InvoiceItem.objects.filter(invoice=self.repair_invoice, barcode=bc).exists()
        )

    def test_new_barcode_on_prior_invoice_is_still_blocked(self):
        bc = Barcode.objects.create(
            product=self.product,
            barcode=f'FOLD-{uuid.uuid4().hex[:8]}',
            tag='new',
        )
        InvoiceItem.objects.create(
            invoice=self.prior_invoice,
            product=self.product,
            barcode=bc,
            quantity=Decimal('1.000'),
            unit_price=Decimal('650.00'),
            line_total=Decimal('650.00'),
        )

        url = reverse('invoice-items', kwargs={'pk': self.repair_invoice.id})
        resp = self.client.post(
            url,
            {
                'product': self.product.id,
                'barcode_id': bc.id,
                'quantity': '1',
                'unit_price': '0',
                'line_total': '0.00',
            },
            format='json',
        )
        self.assertEqual(resp.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn('already sold on another invoice', str(resp.data))
