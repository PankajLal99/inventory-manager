"""Shop-level isolation tests for customers, ledger entries, and cross-shop customer reporting."""

from decimal import Decimal
from django.contrib.auth import get_user_model
from django.test import TestCase
from rest_framework.test import APIClient
from rest_framework_simplejwt.tokens import RefreshToken

from backend.locations.models import Store
from backend.parties.models import Customer, LedgerEntry
from backend.pos.models import Invoice
from backend.tenants.models import Retailer

User = get_user_model()


class ShopCustomerAndLedgerIsolationTests(TestCase):
    def setUp(self):
        self.retailer = Retailer.objects.create(code='SHOP_ISO', name='Shop Iso Retailer', is_active=True)
        self.madai = Store.objects.create(
            retailer=self.retailer, name='Madai Shop', code='MADAI', shop_type='retail', is_active=True
        )
        self.pachmarhi = Store.objects.create(
            retailer=self.retailer, name='Pachmarhi Shop', code='PACH', shop_type='retail', is_active=True
        )

        self.madai_user = User.objects.create_user(
            username='madai_staff', password='x', retailer=self.retailer, default_store=self.madai
        )
        self.madai_user.assigned_stores.add(self.madai)

        self.pach_user = User.objects.create_user(
            username='pach_staff', password='x', retailer=self.retailer, default_store=self.pachmarhi
        )
        self.pach_user.assigned_stores.add(self.pachmarhi)

        self.admin_user = User.objects.create_user(
            username='shop_admin', password='x', retailer=self.retailer, is_staff=True
        )

        self.cust_madai = Customer.objects.create(
            retailer=self.retailer, store=self.madai, name='Pankaj', phone='9000000001'
        )
        self.cust_pach = Customer.objects.create(
            retailer=self.retailer, store=self.pachmarhi, name='Pankaj', phone='9000000002'
        )
        self.cust_pach_only = Customer.objects.create(
            retailer=self.retailer, store=self.pachmarhi, name='Pachmarhi Only'
        )
        self.cust_common = Customer.objects.create(
            retailer=self.retailer, store=None, is_common=True, name='Common Corp'
        )

    def _auth(self, user):
        c = APIClient()
        t = RefreshToken.for_user(user)
        c.credentials(HTTP_AUTHORIZATION=f'Bearer {t.access_token}')
        return c

    def test_shop_user_sees_only_own_shop_customers(self):
        c = self._auth(self.madai_user)
        r = c.get('/api/v1/customers/')
        self.assertEqual(r.status_code, 200)
        ids = {row['id'] for row in r.data}
        self.assertEqual(ids, {self.cust_madai.id})

        # Cannot access another shop's customer detail
        r_other = c.get(f'/api/v1/customers/{self.cust_pach_only.id}/')
        self.assertEqual(r_other.status_code, 404)

    def test_admin_can_filter_by_store_and_include_common_when_requested(self):
        c = self._auth(self.admin_user)
        r_madai = c.get('/api/v1/customers/', {'store': self.madai.id})
        self.assertEqual(r_madai.status_code, 200)
        self.assertEqual({row['id'] for row in r_madai.data}, {self.cust_madai.id})

        r_with_common = c.get('/api/v1/customers/', {'store': self.madai.id, 'include_common': 'true'})
        self.assertEqual(r_with_common.status_code, 200)
        self.assertEqual({row['id'] for row in r_with_common.data}, {self.cust_madai.id, self.cust_common.id})

    def test_create_customer_assigns_user_shop_automatically(self):
        c = self._auth(self.madai_user)
        r = c.post('/api/v1/customers/', {'name': 'Madai Walkin'}, format='json')
        self.assertEqual(r.status_code, 201)
        self.assertEqual(r.data['store'], self.madai.id)

    def test_ledger_summary_is_shop_isolated(self):
        LedgerEntry.objects.create(
            retailer=self.retailer,
            store=self.madai,
            customer=self.cust_madai,
            entry_type='credit',
            amount=Decimal('500.00'),
            is_sent=True,
        )
        LedgerEntry.objects.create(
            retailer=self.retailer,
            store=self.pachmarhi,
            customer=self.cust_pach,
            entry_type='credit',
            amount=Decimal('900.00'),
            is_sent=True,
        )

        c = self._auth(self.admin_user)
        r_madai = c.get('/api/v1/ledger/summary/', {'store': self.madai.id})
        self.assertEqual(r_madai.status_code, 200)
        self.assertEqual(Decimal(r_madai.data['total_credit']), Decimal('500.00'))

        r_pach = c.get('/api/v1/ledger/summary/', {'store': self.pachmarhi.id})
        self.assertEqual(r_pach.status_code, 200)
        self.assertEqual(Decimal(r_pach.data['total_credit']), Decimal('900.00'))

    def test_customer_summary_report_groups_same_name_across_shops(self):
        Invoice.objects.create(
            retailer=self.retailer,
            store=self.madai,
            customer=self.cust_madai,
            invoice_number='INV-M-1',
            status='paid',
            total=Decimal('300.00'),
        )
        Invoice.objects.create(
            retailer=self.retailer,
            store=self.pachmarhi,
            customer=self.cust_pach,
            invoice_number='INV-P-1',
            status='paid',
            total=Decimal('700.00'),
        )

        c = self._auth(self.admin_user)
        r = c.get('/api/v1/reports/customers/', {'group_by': 'name'})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(len(r.data['top_customers']), 1)
        row = r.data['top_customers'][0]
        self.assertEqual(row['customer__name'], 'Pankaj')
        self.assertEqual(Decimal(str(row['total_spent'])), Decimal('1000.00'))
        self.assertEqual(row['store_count'], 2)
