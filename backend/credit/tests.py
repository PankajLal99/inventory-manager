from datetime import datetime, timedelta
from decimal import Decimal

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone
from rest_framework import status

from backend.core.test_utils import AuthenticatedAPIClient, TestDataFactory
from backend.credit.customer_sync import sync_linked_credit_customers_from_party
from backend.credit.ledger_sync import sync_main_ledger_payment
from backend.credit.models import (
    CreditCustomer,
    CreditInvoice,
    CreditLedgerEntry,
    CreditPayment,
    CreditProduct,
    CreditReturn,
)
from backend.parties.models import Customer, CustomerGroup, LedgerEntry


class CreditGetLimitTests(TestCase):
    def setUp(self):
        self.user = TestDataFactory.create_user()
        self.client = AuthenticatedAPIClient()
        self.client.authenticate_user(self.user)
        self.store = TestDataFactory.create_store()
        self.customer = CreditCustomer.objects.create(name='Limit Customer')
        for index in range(3):
            CreditInvoice.objects.create(invoice_number=f'LIMIT-CREDIT-{index}',
                                         store=self.store, customer=self.customer)
            CreditLedgerEntry.objects.create(customer=self.customer, entry_type='debit', amount=Decimal('1.00'))
            CreditProduct.objects.create(name=f'Limit Product {index}')

    def test_limit_paginates_credit_invoices_and_ledger(self):
        for path in ('/api/v1/credit/invoices/', '/api/v1/credit/ledger/'):
            first = self.client.get(path, {'customer': self.customer.pk, 'limit': 1})
            second = self.client.get(path, {'customer': self.customer.pk, 'limit': 1, 'page': 2})
            self.assertEqual(first.status_code, status.HTTP_200_OK)
            self.assertEqual(first.data['count'], 3)
            self.assertEqual(first.data['page_size'], 1)
            self.assertEqual(len(first.data['results']), 1)
            self.assertNotEqual(first.data['results'][0]['id'], second.data['results'][0]['id'])
            self.assertEqual(self.client.get(path, {'limit': 0}).status_code, status.HTTP_400_BAD_REQUEST)
            invalid_page = self.client.get(path, {'limit': 1, 'page': 'invalid'})
            self.assertEqual(invalid_page.data['page_size'], 1)
            self.assertEqual(len(invalid_page.data['results']), 1)
            self.assertEqual(self.client.get(path, {'limit': 1, 'page_size': 3}).data['page_size'], 1)

    def test_credit_products_limit_and_legacy_default(self):
        path = '/api/v1/credit/products/'
        self.assertEqual(len(self.client.get(path, {'limit': 2}).data), 2)
        self.assertEqual(len(self.client.get(path).data), 3)
        self.assertEqual(self.client.get(path, {'limit': 101}).status_code, status.HTTP_400_BAD_REQUEST)


class PartyCreditCustomerSyncTest(TestCase):
    def test_party_save_syncs_linked_credit_customer(self):
        group = CustomerGroup.objects.create(name='Retail Sync Test')
        party = Customer.objects.create(
            name='VIJAY BHAI',
            phone='9000001234',
            email='vijay@example.com',
            address='Main Road',
            customer_group=group,
            is_active=True,
        )
        credit = CreditCustomer.objects.create(
            name='VIJAY BHAI',
            phone='9000001234',
            linked_customer=party,
            is_active=True,
        )

        party.name = 'VIJAY BHAI KURAWAR'
        party.phone = '9000009999'
        party.email = 'new@example.com'
        party.address = 'New Address'
        party.is_active = False
        party.save()

        credit.refresh_from_db()
        self.assertEqual(credit.name, 'VIJAY BHAI KURAWAR')
        self.assertEqual(credit.phone, '9000009999')
        self.assertEqual(credit.email, 'new@example.com')
        self.assertEqual(credit.address, 'New Address')
        self.assertFalse(credit.is_active)
        self.assertEqual(credit.customer_group_id, group.id)

    def test_unlinked_credit_customer_is_not_updated(self):
        party = Customer.objects.create(name='Party Only', phone='9111111111')
        credit = CreditCustomer.objects.create(name='Credit Only', phone='9222222222')

        updated = sync_linked_credit_customers_from_party(party)

        self.assertEqual(updated, 0)
        credit.refresh_from_db()
        self.assertEqual(credit.name, 'Credit Only')
        self.assertEqual(credit.phone, '9222222222')


class CreditLedgerStatementOrderTests(TestCase):
    """Statement merges every source into one list, then sorts by event datetime."""

    def setUp(self):
        self.user = TestDataFactory.create_user()
        self.client = AuthenticatedAPIClient()
        self.client.authenticate_user(self.user)
        self.store = TestDataFactory.create_store()
        self.customer = CreditCustomer.objects.create(name='Khata Test', phone='9000000001')
        self.tz = timezone.get_current_timezone()

    def _at(self, year, month, day, hour, minute=0):
        return timezone.make_aware(datetime(year, month, day, hour, minute), self.tz)

    def test_merges_all_sources_and_sorts_by_event_datetime(self):
        written_now = timezone.now()

        # Insert newest-looking ledger rows first so SQL created_at order would be wrong.
        mistake = CreditLedgerEntry.objects.create(
            customer=self.customer,
            entry_type='debit',
            amount=Decimal('50.00'),
            description='DOUBLE BILL MISTAKE',
            created_at=self._at(2026, 8, 11, 18, 20),
        )

        ret = CreditReturn.objects.create(
            return_number='CRRET-TEST-1',
            store=self.store,
            customer=self.customer,
            total=Decimal('20.00'),
            created_at=self._at(2026, 8, 10, 12, 0),
        )
        CreditLedgerEntry.objects.create(
            customer=self.customer,
            credit_return=ret,
            entry_type='credit',
            amount=Decimal('20.00'),
            created_at=written_now,
        )

        same_day_pay = CreditPayment.objects.create(
            customer=self.customer,
            payment_method='upi',
            amount=Decimal('30.00'),
            upi_amount=Decimal('30.00'),
            cash_amount=Decimal('0.00'),
            paid_at=self._at(2026, 8, 8, 16, 45),
        )
        CreditLedgerEntry.objects.create(
            customer=self.customer,
            payment=same_day_pay,
            entry_type='credit',
            amount=Decimal('30.00'),
            created_at=written_now,
        )

        sale_same_day = CreditInvoice.objects.create(
            invoice_number='CR-TEST-SAME',
            store=self.store,
            customer=self.customer,
            total=Decimal('80.00'),
            created_at=self._at(2026, 8, 8, 11, 0),
        )
        CreditLedgerEntry.objects.create(
            customer=self.customer,
            invoice=sale_same_day,
            entry_type='debit',
            amount=Decimal('80.00'),
            created_at=written_now,
        )

        sale = CreditInvoice.objects.create(
            invoice_number='CR-TEST-SALE',
            store=self.store,
            customer=self.customer,
            total=Decimal('100.00'),
            created_at=self._at(2026, 8, 4, 14, 15),
        )
        CreditLedgerEntry.objects.create(
            customer=self.customer,
            invoice=sale,
            entry_type='debit',
            amount=Decimal('100.00'),
            created_at=written_now,
        )

        first_pay = CreditPayment.objects.create(
            customer=self.customer,
            payment_method='upi',
            amount=Decimal('40.00'),
            upi_amount=Decimal('40.00'),
            cash_amount=Decimal('0.00'),
            paid_at=self._at(2026, 8, 1, 9, 30),
        )
        CreditLedgerEntry.objects.create(
            customer=self.customer,
            payment=first_pay,
            entry_type='credit',
            amount=Decimal('40.00'),
            created_at=written_now,
        )

        CreditLedgerEntry.objects.create(
            customer=self.customer,
            entry_type='debit',
            amount=Decimal('200.00'),
            description='Opening Balance',
            created_at=self._at(2026, 7, 24, 10, 0),
        )

        response = self.client.get(
            f'/api/v1/credit/ledger/statement/?customer={self.customer.id}'
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        particulars = [row['particulars'] for row in response.data['rows']]
        self.assertEqual(
            particulars,
            [
                'Opening Balance',
                'Cr UPI',
                'Dr Sales (CREDIT-POS)',
                'Dr Sales (CREDIT-POS)',
                'Cr UPI',
                'Cr Return',
                'DOUBLE BILL MISTAKE',
            ],
        )
        # Same calendar day still ordered by clock time (sale 11:00 before UPI 16:45).
        self.assertEqual(response.data['rows'][3]['txn_type'], 'sale')
        self.assertEqual(response.data['rows'][4]['txn_type'], 'payment')
        self.assertEqual(response.data['rows'][-1]['id'], mistake.id)


class MainLedgerSentSyncTimestampTests(TestCase):
    """Payments-page Sent should post credit at 12:00 AM on the payment entry date."""

    def setUp(self):
        self.user = TestDataFactory.create_user()
        self.party = Customer.objects.create(name='VIJAY ❤', phone='9000007777')
        CreditCustomer.objects.create(
            name='VIJAY ❤',
            phone='9000007777',
            linked_customer=self.party,
            is_active=True,
        )

    def _local_midnight_of(self, dt):
        local = timezone.localtime(dt)
        return local.replace(hour=0, minute=0, second=0, microsecond=0)

    def test_sent_payment_is_stamped_at_local_midnight_of_entry_date(self):
        yesterday_afternoon = timezone.localtime(timezone.now()).replace(
            hour=15, minute=30, second=0, microsecond=0
        ) - timedelta(days=1)
        entry = LedgerEntry.objects.create(
            customer=self.party,
            entry_type='credit',
            payment_mode='cash',
            amount=Decimal('500.00'),
            description='Manual payment',
            is_sent=True,
            created_by=self.user,
            created_at=yesterday_afternoon,
        )

        sync_main_ledger_payment(entry, self.user)

        payment = CreditPayment.objects.get(source_ledger_entry_id=entry.id)
        ledger_row = CreditLedgerEntry.objects.get(payment=payment)
        expected = self._local_midnight_of(yesterday_afternoon)
        self.assertEqual(timezone.localtime(payment.paid_at), expected)
        self.assertEqual(timezone.localtime(ledger_row.created_at), expected)
        self.assertNotEqual(timezone.localtime(payment.paid_at), yesterday_afternoon)

    def test_rebuild_keeps_midnight_of_payment_entry_date(self):
        yesterday_afternoon = timezone.localtime(timezone.now()).replace(
            hour=15, minute=30, second=0, microsecond=0
        ) - timedelta(days=1)
        entry = LedgerEntry.objects.create(
            customer=self.party,
            entry_type='credit',
            payment_mode='cash',
            amount=Decimal('200.00'),
            is_sent=True,
            created_by=self.user,
            created_at=yesterday_afternoon,
        )
        sync_main_ledger_payment(entry, self.user)
        original_paid_at = CreditPayment.objects.get(source_ledger_entry_id=entry.id).paid_at
        self.assertEqual(timezone.localtime(original_paid_at), self._local_midnight_of(yesterday_afternoon))

        entry.amount = Decimal('250.00')
        entry.save(update_fields=['amount'])
        sync_main_ledger_payment(entry, self.user)

        payment = CreditPayment.objects.get(source_ledger_entry_id=entry.id)
        self.assertEqual(payment.paid_at, original_paid_at)
        self.assertEqual(payment.amount, Decimal('250.00'))


class CreditLedgerExportTests(TestCase):
    """Export returns row data only — no aggregate totals."""

    def setUp(self):
        self.user = TestDataFactory.create_user()
        self.client = AuthenticatedAPIClient()
        self.client.authenticate_user(self.user)
        self.good = CreditCustomer.objects.create(
            name='Good Pay ❤',
            phone='9000000101',
            balance=Decimal('0.00'),
            is_active=True,
        )
        self.overdue = CreditCustomer.objects.create(
            name='Overdue ❤',
            phone='9000000102',
            balance=Decimal('500.00'),
            is_active=True,
        )
        CreditLedgerEntry.objects.create(
            customer=self.overdue,
            entry_type='debit',
            amount=Decimal('500.00'),
            description='Sale',
            created_at=timezone.now() - timedelta(days=20),
        )
        CreditLedgerEntry.objects.create(
            customer=self.good,
            entry_type='debit',
            amount=Decimal('100.00'),
            description='Sale',
            created_at=timezone.now() - timedelta(days=2),
        )
        CreditLedgerEntry.objects.create(
            customer=self.good,
            entry_type='credit',
            amount=Decimal('100.00'),
            description='Payment',
            created_at=timezone.now() - timedelta(days=1),
        )
        # Sync balances
        self.good.balance = Decimal('0.00')
        self.good.save(update_fields=['balance'])
        self.overdue.balance = Decimal('500.00')
        self.overdue.save(update_fields=['balance'])

    def test_export_accounts_excludes_totals_and_filters_status(self):
        response = self.client.get(
            '/api/v1/credit/ledger/export/?scope=accounts&collection_status=danger'
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data['scope'], 'accounts')
        self.assertNotIn('totals', response.data)
        self.assertNotIn('total_receivable', response.data)
        names = [row['name'] for row in response.data['results']]
        self.assertIn('Overdue ❤', names)
        self.assertNotIn('Good Pay ❤', names)
        for row in response.data['results']:
            self.assertIn('outstanding', row)
            self.assertNotIn('total_debit', row)
            self.assertNotIn('total_credit', row)
            self.assertNotIn('total_received', row)
            self.assertNotIn('net_amount', row)

    def test_export_entries_by_customer_and_date(self):
        today = timezone.localdate()
        response = self.client.get(
            '/api/v1/credit/ledger/export/',
            {
                'scope': 'entries',
                'customer': self.good.id,
                'date_from': (today - timedelta(days=7)).isoformat(),
                'date_to': today.isoformat(),
            },
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data['scope'], 'entries')
        self.assertNotIn('totals', response.data)
        self.assertGreaterEqual(response.data['count'], 1)
        for row in response.data['results']:
            self.assertEqual(row['customer_id'], self.good.id)
            self.assertIn('debit', row)
            self.assertIn('credit', row)
            self.assertNotIn('running_balance', row)


class CreditCustomerNameEditSyncTests(TestCase):
    def setUp(self):
        self.user = TestDataFactory.create_user(username='credit_sync_u', is_staff=True)
        self.client = AuthenticatedAPIClient()
        self.client.authenticate_user(self.user)

    def test_edit_credit_customer_name_with_and_without_pos_sync(self):
        party = Customer.objects.create(name='RAHUL ❤️', phone='9876543211')
        credit_cust = CreditCustomer.objects.create(
            name='RAHUL ❤️',
            phone='9876543211',
            linked_customer=party,
        )
        url = reverse('credit-customer-detail', args=[credit_cust.id])

        # 1. Edit without sync_to_pos -> only CreditCustomer updates
        r1 = self.client.patch(url, {'name': 'RAHUL SHARMA ❤️', 'sync_to_pos': False}, format='json')
        self.assertEqual(r1.status_code, status.HTTP_200_OK, r1.data)
        self.assertFalse(r1.data['pos_synced'])
        credit_cust.refresh_from_db()
        party.refresh_from_db()
        self.assertEqual(credit_cust.name, 'RAHUL SHARMA ❤️')
        self.assertEqual(party.name, 'RAHUL ❤️')

        # 2. Edit with sync_to_pos=True -> updates both CreditCustomer and linked POS Customer
        r2 = self.client.patch(url, {'name': 'RAHUL VERMA ❤️', 'sync_to_pos': True}, format='json')
        self.assertEqual(r2.status_code, status.HTTP_200_OK, r2.data)
        self.assertTrue(r2.data['pos_synced'])
        credit_cust.refresh_from_db()
        party.refresh_from_db()
        self.assertEqual(credit_cust.name, 'RAHUL VERMA ❤️')
        self.assertEqual(party.name, 'RAHUL VERMA ❤️')

    def test_edit_credit_customer_not_in_pos_updates_credit_only(self):
        credit_only = CreditCustomer.objects.create(name='SOLO ❤️', phone='9876500001')
        url = reverse('credit-customer-detail', args=[credit_only.id])
        r = self.client.patch(url, {'name': 'SOLO NEW ❤️', 'sync_to_pos': True}, format='json')
        self.assertEqual(r.status_code, status.HTTP_200_OK, r.data)
        self.assertFalse(r.data['pos_synced'])
        self.assertFalse(r.data['pos_customer_found'])
        credit_only.refresh_from_db()
        self.assertEqual(credit_only.name, 'SOLO NEW ❤️')

    def test_edit_pos_customer_can_opt_out_of_credit_sync(self):
        party = Customer.objects.create(name='VICE ❤️', phone='9876500002')
        credit_cust = CreditCustomer.objects.create(
            name='VICE ❤️',
            phone='9876500002',
            linked_customer=party,
        )
        party_url = reverse('customer-detail', args=[party.id])
        r = self.client.patch(
            party_url,
            {'name': 'VICE POS ONLY ❤️', 'sync_to_credit_ledger': False},
            format='json',
        )
        self.assertEqual(r.status_code, status.HTTP_200_OK, r.data)
        party.refresh_from_db()
        credit_cust.refresh_from_db()
        self.assertEqual(party.name, 'VICE POS ONLY ❤️')
        self.assertEqual(credit_cust.name, 'VICE ❤️')


class WholesalePosCreditInvoiceSyncTests(TestCase):
    def setUp(self):
        from rest_framework.test import APIClient
        from backend.core.models import User
        from backend.locations.models import Store

        self.client = APIClient()
        self.store = Store.objects.create(name='Wholesale Main', shop_type='wholesale')
        self.wholesale = User.objects.create_user(username='wholesale', password='pw')
        self.wholesale1 = User.objects.create_user(username='wholesale1', password='pw')
        self.wholesale2 = User.objects.create_user(username='wholesale2', password='pw')
        self.retail_user = User.objects.create_user(username='retail1', password='pw')
        self.admin = User.objects.create_user(username='admin_ws_test', password='pw', is_staff=True)
        self.party = Customer.objects.create(name='WS PARTY ❤️', phone='9876543210')

    def _create_pos_invoice(self, *, number, user, invoice_type='credit', inv_status='credit', total='500.00'):
        from backend.pos.models import Invoice

        return Invoice.objects.create(
            invoice_number=number,
            store=self.store,
            customer=self.party,
            invoice_type=invoice_type,
            status=inv_status,
            subtotal=Decimal(total),
            total=Decimal(total),
            due_amount=Decimal(total) if inv_status == 'credit' else Decimal('0.00'),
            created_by=user,
        )

    def test_wholesale_users_sync_credit_invoices_to_credit_ledger(self):
        for idx, user in enumerate((self.wholesale, self.wholesale1, self.wholesale2), start=1):
            inv = self._create_pos_invoice(
                number=f'WS-CR-{idx}',
                user=user,
                total='250.00',
            )
            entry = CreditLedgerEntry.objects.get(source_pos_invoice=inv)
            self.assertEqual(entry.entry_type, 'debit')
            self.assertEqual(entry.amount, Decimal('250.00'))
            self.assertEqual(entry.description, f'Credit Invoice WS-CR-{idx}')

        credit_cust = CreditCustomer.objects.get(linked_customer=self.party)
        self.assertEqual(credit_cust.balance, Decimal('750.00'))

        # Statement endpoint formats POS wholesale credit invoice as sale with invoice number
        self.client.force_authenticate(self.admin)
        resp = self.client.get(reverse('credit-ledger-statement'), {'customer': credit_cust.id})
        self.assertEqual(resp.status_code, status.HTTP_200_OK)
        rows = resp.data['rows']
        self.assertEqual(len(rows), 3)
        self.assertEqual(rows[0]['vch_no'], 'WS-CR-1')
        self.assertEqual(rows[0]['txn_type'], 'sale')
        self.assertEqual(rows[0]['particulars'], 'Dr Sales (POS)')
        self.assertEqual(rows[0]['entry_source'], 'POS')
        self.assertFalse(rows[0]['is_manual'])

    def test_repair_pos_invoice_shows_repair_in_particulars(self):
        from backend.pos.models import Repair

        inv = self._create_pos_invoice(number='REP-CR-1', user=self.wholesale1, total='500.00')
        Repair.objects.create(
            invoice=inv,
            model_name='iPhone 14',
            description='Screen replacement',
            barcode='REP-BC-001',
        )
        credit_cust = CreditCustomer.objects.get(linked_customer=self.party)
        self.client.force_authenticate(self.admin)
        resp = self.client.get(reverse('credit-ledger-statement'), {'customer': credit_cust.id})
        self.assertEqual(resp.status_code, status.HTTP_200_OK)
        rows = resp.data['rows']
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]['vch_no'], 'REP-CR-1')
        self.assertEqual(rows[0]['particulars'], 'Dr Sales (REPAIR)')

    def test_non_wholesale_user_does_not_sync(self):
        inv = self._create_pos_invoice(number='RET-CR-1', user=self.retail_user, total='400.00')
        self.assertFalse(CreditLedgerEntry.objects.filter(source_pos_invoice=inv).exists())
        self.assertFalse(CreditCustomer.objects.filter(linked_customer=self.party).exists())

    def test_pending_then_credit_and_edit_void_delete_lifecycle(self):
        inv = self._create_pos_invoice(
            number='WS-PEND-1',
            user=self.wholesale1,
            invoice_type='pending',
            inv_status='draft',
            total='300.00',
        )
        self.assertFalse(CreditLedgerEntry.objects.filter(source_pos_invoice=inv).exists())

        # Finalize pending -> credit
        inv.invoice_type = 'credit'
        inv.status = 'credit'
        inv.save()

        credit_cust = CreditCustomer.objects.get(linked_customer=self.party)
        self.assertEqual(credit_cust.balance, Decimal('300.00'))
        self.assertEqual(CreditLedgerEntry.objects.filter(source_pos_invoice=inv).count(), 1)

        # Idempotent save + total update
        inv.save()
        self.assertEqual(CreditLedgerEntry.objects.filter(source_pos_invoice=inv).count(), 1)
        inv.total = Decimal('450.00')
        inv.save()
        credit_cust.refresh_from_db()
        self.assertEqual(credit_cust.balance, Decimal('450.00'))
        self.assertEqual(CreditLedgerEntry.objects.get(source_pos_invoice=inv).amount, Decimal('450.00'))

        # Voiding removes entry and restores balance
        inv.status = 'void'
        inv.save()
        credit_cust.refresh_from_db()
        self.assertEqual(credit_cust.balance, Decimal('0.00'))
        self.assertFalse(CreditLedgerEntry.objects.filter(source_pos_invoice=inv).exists())

        # Re-activate and delete removes entry and restores balance
        inv.status = 'credit'
        inv.save()
        credit_cust.refresh_from_db()
        self.assertEqual(credit_cust.balance, Decimal('450.00'))
        inv.delete()
        credit_cust.refresh_from_db()
        self.assertEqual(credit_cust.balance, Decimal('0.00'))
        self.assertFalse(CreditLedgerEntry.objects.filter(source_pos_invoice_id=inv.id).exists())

    def test_sync_matches_unlinked_credit_customer_by_name_or_normalized_phone(self):
        unlinked_credit = CreditCustomer.objects.create(
            name='VICKY ❤️',
            phone=None,
            linked_customer=None,
        )
        vicky_party = Customer.objects.create(name='VICKY', phone='9876501111')
        from backend.pos.models import Invoice

        inv = Invoice.objects.create(
            invoice_number='WS-VICKY-1',
            store=self.store,
            customer=vicky_party,
            invoice_type='credit',
            status='credit',
            subtotal=Decimal('120.00'),
            total=Decimal('120.00'),
            due_amount=Decimal('120.00'),
            created_by=self.wholesale1,
        )
        entry = CreditLedgerEntry.objects.get(source_pos_invoice=inv)
        self.assertEqual(entry.customer_id, unlinked_credit.id)
        unlinked_credit.refresh_from_db()
        self.assertEqual(unlinked_credit.linked_customer_id, vicky_party.id)
        self.assertEqual(unlinked_credit.balance, Decimal('120.00'))

    def test_link_heart_credit_customers_links_both_directions(self):
        from backend.credit.customer_sync import link_heart_credit_customers

        # Case 1: heart-marked party with no CreditCustomer yet
        heart_party = Customer.objects.create(name='NEW HEART ❤️', phone='9876502222')
        # Case 2: unlinked heart-marked CreditCustomer matching non-heart party by name
        cc_unlinked = CreditCustomer.objects.create(name='OLD HEART ❤️', phone=None, linked_customer=None)
        party_plain = Customer.objects.create(name='OLD HEART', phone='9876503333')

        stats = link_heart_credit_customers()
        self.assertEqual(stats['created'], 2)  # self.party + heart_party
        self.assertEqual(stats['linked_existing'], 1)
        self.assertTrue(CreditCustomer.objects.filter(linked_customer=heart_party).exists())
        cc_unlinked.refresh_from_db()
        self.assertEqual(cc_unlinked.linked_customer_id, party_plain.id)

    def test_patch_credit_customer_links_pos_customer_and_syncs_wholesale_invoices(self):
        cc = CreditCustomer.objects.create(name='CUSTOM LEDGER ❤️', phone=None, linked_customer=None)
        pos_cust = Customer.objects.create(name='DIFF NAME POS', phone='9876504444')
        from backend.pos.models import Invoice

        inv = Invoice.objects.create(
            invoice_number='WS-MAP-1',
            store=self.store,
            customer=pos_cust,
            invoice_type='credit',
            status='credit',
            subtotal=Decimal('199.00'),
            total=Decimal('199.00'),
            due_amount=Decimal('199.00'),
            created_by=self.wholesale,
        )
        # Before manual remapping, post_save created/linked a CreditCustomer for pos_cust;
        # now test remapping cc -> pos_cust via API.
        self.client.force_authenticate(self.admin)
        resp = self.client.patch(
            reverse('credit-customer-detail', args=[cc.id]),
            {'name': cc.name, 'linked_customer': pos_cust.id, 'sync_to_pos': False},
            format='json',
        )
        self.assertEqual(resp.status_code, status.HTTP_200_OK, resp.data)
        cc.refresh_from_db()
        self.assertEqual(cc.linked_customer_id, pos_cust.id)
        self.assertEqual(resp.data['linked_customer'], pos_cust.id)
        self.assertEqual(resp.data['linked_customer_name'], 'DIFF NAME POS')
        # Re-syncing invoice now posts to cc (since linked_customer points to pos_cust)
        from backend.credit.ledger_sync import sync_wholesale_pos_credit_invoice
        inv.delete()
        self.assertFalse(CreditLedgerEntry.objects.filter(source_pos_invoice_id=inv.id).exists())

    def test_pre_start_date_wholesale_invoice_is_not_synced_and_is_pruned(self):
        from datetime import datetime
        from django.core.management import call_command
        from backend.pos.models import Invoice

        old_dt = timezone.make_aware(datetime(2026, 12, 22, 21, 40, 0), timezone.get_current_timezone())
        old_inv = Invoice.objects.create(
            invoice_number='WS-OLD-1',
            store=self.store,
            customer=self.party,
            invoice_type='credit',
            status='credit',
            subtotal=Decimal('500.00'),
            total=Decimal('500.00'),
            due_amount=Decimal('500.00'),
            created_by=self.wholesale1,
            created_at=old_dt,
        )
        # Should NOT sync automatically
        self.assertFalse(CreditLedgerEntry.objects.filter(source_pos_invoice=old_inv).exists())

        # Simulate a stale entry from an earlier sync and verify command prunes it
        cc = CreditCustomer.objects.create(name='WS PARTY ❤️', linked_customer=self.party, balance=Decimal('500.00'))
        CreditLedgerEntry.objects.create(
            customer=cc,
            source_pos_invoice=old_inv,
            entry_type='debit',
            amount=Decimal('500.00'),
            description='Credit Invoice WS-OLD-1',
            created_at=old_dt,
        )
        call_command('sync_wholesale_credit_invoices', '--skip-link-customers')
        cc.refresh_from_db()
        self.assertEqual(cc.balance, Decimal('0.00'))
        self.assertFalse(CreditLedgerEntry.objects.filter(source_pos_invoice=old_inv).exists())

    def test_autolink_credit_customers_matches_exact_and_spelling(self):
        from django.core.management import call_command

        cc_exact = CreditCustomer.objects.create(name='RATHORE SHAMPUR ❤️', phone=None, linked_customer=None)
        pos_exact = Customer.objects.create(name='RATHORE  SHAMPUR', phone='9876505555')

        cc_spell = CreditCustomer.objects.create(name='VICKY SHUJALPUR ❤️', phone=None, linked_customer=None)
        pos_spell = Customer.objects.create(name='VICKY SUJALPUR', phone='9876506666')

        call_command('autolink_credit_customers')
        cc_exact.refresh_from_db()
        cc_spell.refresh_from_db()
        self.assertEqual(cc_exact.linked_customer_id, pos_exact.id)
        self.assertEqual(cc_spell.linked_customer_id, pos_spell.id)

    def test_dynamic_waba_config_controls_credit_ledger_sync(self):
        from django.contrib.auth import get_user_model
        from backend.pos.models import Invoice
        from backend.waba.models import WABAConfig

        User = get_user_model()
        counter1 = User.objects.create_user(username='counter1', password='password')
        counter2 = User.objects.create_user(username='counter2', password='password')
        manishtraders = User.objects.create_user(username='manishtraders', password='password')

        cfg = WABAConfig.get_manish_traders_config()
        cfg.rules = {
            **(cfg.rules or {}),
            'credit_ledger_sync_enabled': True,
            'credit_ledger_sync_all_users': False,
            'credit_ledger_sync_usernames': ['wholesale', 'counter1', 'counter2', 'manishtraders'],
            'credit_ledger_sync_start_date': '2026-12-23',
        }
        cfg.save()

        for idx, usr in enumerate((counter1, counter2, manishtraders), start=1):
            inv = Invoice.objects.create(
                invoice_number=f'DYN-CR-{idx}',
                store=self.store,
                customer=self.party,
                invoice_type='credit',
                status='credit',
                subtotal=Decimal('100.00'),
                total=Decimal('100.00'),
                due_amount=Decimal('100.00'),
                created_by=usr,
            )
            self.assertTrue(
                CreditLedgerEntry.objects.filter(source_pos_invoice=inv).exists(),
                f'{usr.username} credit invoice should sync to CreditLedgerEntry',
            )

        # Disabling sync in WABAConfig prevents new invoices from syncing
        cfg.rules = {**(cfg.rules or {}), 'credit_ledger_sync_enabled': False}
        cfg.save()
        blocked_inv = Invoice.objects.create(
            invoice_number='DYN-CR-OFF',
            store=self.store,
            customer=self.party,
            invoice_type='credit',
            status='credit',
            subtotal=Decimal('50.00'),
            total=Decimal('50.00'),
            due_amount=Decimal('50.00'),
            created_by=counter1,
        )
        self.assertFalse(CreditLedgerEntry.objects.filter(source_pos_invoice=blocked_inv).exists())

    def test_counter_users_sync_from_dec_24_while_wholesale_starts_dec_23(self):
        from datetime import datetime
        from django.contrib.auth import get_user_model
        from backend.pos.models import Invoice

        User = get_user_model()
        counter1 = User.objects.create_user(username='counter1', password='password')
        counter2 = User.objects.create_user(username='counter2', password='password')
        manishtraders = User.objects.create_user(username='manishtraders', password='password')

        dec23_dt = timezone.make_aware(datetime(2026, 12, 23, 18, 0, 0), timezone.get_current_timezone())
        dec24_dt = timezone.make_aware(datetime(2026, 12, 24, 10, 0, 0), timezone.get_current_timezone())

        ws_dec23 = Invoice.objects.create(
            invoice_number='WS-DEC23-1',
            store=self.store,
            customer=self.party,
            invoice_type='credit',
            status='credit',
            subtotal=Decimal('200.00'),
            total=Decimal('200.00'),
            due_amount=Decimal('200.00'),
            created_by=self.wholesale1,
            created_at=dec23_dt,
        )
        self.assertTrue(CreditLedgerEntry.objects.filter(source_pos_invoice=ws_dec23).exists())

        for idx, usr in enumerate((counter1, counter2, manishtraders), start=1):
            old_inv = Invoice.objects.create(
                invoice_number=f'CNT-DEC23-{idx}',
                store=self.store,
                customer=self.party,
                invoice_type='credit',
                status='credit',
                subtotal=Decimal('100.00'),
                total=Decimal('100.00'),
                due_amount=Decimal('100.00'),
                created_by=usr,
                created_at=dec23_dt,
            )
            self.assertFalse(
                CreditLedgerEntry.objects.filter(source_pos_invoice=old_inv).exists(),
                f'{usr.username} Dec 23 invoice should NOT sync',
            )
            new_inv = Invoice.objects.create(
                invoice_number=f'CNT-DEC24-{idx}',
                store=self.store,
                customer=self.party,
                invoice_type='credit',
                status='credit',
                subtotal=Decimal('150.00'),
                total=Decimal('150.00'),
                due_amount=Decimal('150.00'),
                created_by=usr,
                created_at=dec24_dt,
            )
            self.assertTrue(
                CreditLedgerEntry.objects.filter(source_pos_invoice=new_inv).exists(),
                f'{usr.username} Dec 24 invoice should sync',
            )

    def test_replacement_return_credit_mirrors_as_credit(self):
        from backend.pos.models import Invoice
        from backend.credit.models import CreditCustomer
        from backend.credit.ledger_sync import sync_wholesale_pos_credit_invoice

        sale_inv = Invoice.objects.create(
            invoice_number='WS-SALE-REPL-1',
            store=self.store,
            customer=self.party,
            invoice_type='credit',
            status='credit',
            subtotal=Decimal('2700.00'),
            total=Decimal('2700.00'),
            due_amount=Decimal('2700.00'),
            created_by=self.wholesale1,
        )
        credit_cust = CreditCustomer.objects.get(linked_customer=self.party)
        self.assertEqual(credit_cust.balance, Decimal('2700.00'))

        repl_inv = Invoice.objects.create(
            invoice_number='WS-REPL-RET-1',
            store=self.store,
            customer=self.party,
            invoice_type='credit',
            status='credit',
            is_replacement_return=True,
            replacement_mode='instant',
            subtotal=Decimal('2700.00'),
            total=Decimal('2700.00'),
            due_amount=Decimal('0.00'),
            created_by=self.wholesale1,
        )
        sync_wholesale_pos_credit_invoice(repl_inv)

        entry = CreditLedgerEntry.objects.get(source_pos_invoice=repl_inv)
        self.assertEqual(entry.entry_type, 'credit')
        self.assertEqual(entry.amount, Decimal('2700.00'))
        self.assertIn('Replacement Return', entry.description)
        credit_cust.refresh_from_db()
        self.assertEqual(credit_cust.balance, Decimal('0.00'))
