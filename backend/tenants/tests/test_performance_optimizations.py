"""Tests for multi-tenant performance optimizations (auth preloading, customer filters, lightweight barcode scan, SKU cache isolation)."""

from django.test import TestCase
from django.contrib.auth import get_user_model
from rest_framework.test import APIClient
from rest_framework_simplejwt.tokens import RefreshToken

from backend.catalog.models import Barcode, Product
from backend.core.model_cache import get_product_sku_cache_key
from backend.core.test_utils import TestDataFactory
from backend.locations.models import Store
from backend.parties.models import Customer, CustomerGroup
from backend.tenants.models import Retailer

User = get_user_model()


class MultiTenantPerformanceOptimizationTests(TestCase):
    def setUp(self):
        self.retailer_a = Retailer.objects.create(code='PERF_A', name='Perf Retailer A', is_active=True)
        self.retailer_b = Retailer.objects.create(code='PERF_B', name='Perf Retailer B', is_active=True)
        self.store_a = Store.objects.create(
            retailer=self.retailer_a, name='Perf Store A', code='PERFA', shop_type='retail', is_active=True
        )
        self.user_a = User.objects.create_user(
            username='perf_a', password='x', retailer=self.retailer_a, default_store=self.store_a
        )
        self.user_b = User.objects.create_user(username='perf_b', password='x', retailer=self.retailer_b)

        self.repair_group = CustomerGroup.objects.create(retailer=self.retailer_a, name='  RePair ')
        self.vip_group = CustomerGroup.objects.create(retailer=self.retailer_a, name='VIP')

        Customer.objects.create(
            retailer=self.retailer_a, store=self.store_a, name='Active VIP', customer_group=self.vip_group, is_active=True
        )
        Customer.objects.create(
            retailer=self.retailer_a, store=self.store_a, name='Inactive VIP', customer_group=self.vip_group, is_active=False
        )
        Customer.objects.create(
            retailer=self.retailer_a, store=self.store_a, name='Repair Customer', customer_group=self.repair_group, is_active=True
        )

        cat = TestDataFactory.create_category()
        cat.retailer = self.retailer_a
        cat.save()
        brand = TestDataFactory.create_brand()
        brand.retailer = self.retailer_a
        brand.save()
        self.product = Product.objects.create(
            retailer=self.retailer_a,
            name='Perf Product',
            sku='PERF-SKU-1',
            category=cat,
            brand=brand,
        )
        self.barcode = Barcode.objects.create(
            retailer=self.retailer_a,
            product=self.product,
            barcode='PERF-BC-001',
            tag='new',
        )

    def _auth(self, user):
        client = APIClient()
        token = RefreshToken.for_user(user)
        client.credentials(HTTP_AUTHORIZATION=f'Bearer {token.access_token}')
        return client

    def test_customer_list_is_active_and_exclude_group_name_filters(self):
        client = self._auth(self.user_a)
        res = client.get('/api/v1/customers/', {'is_active': 'true', 'exclude_group_name': 'REPAIR'})
        self.assertEqual(res.status_code, 200)
        names = [row['name'] for row in res.data]
        self.assertEqual(names, ['Active VIP'])

        bad = client.get('/api/v1/customers/', {'is_active': 'maybe'})
        self.assertEqual(bad.status_code, 400)

    def test_barcode_lookup_pos_scan_lightweight(self):
        client = self._auth(self.user_a)
        res = client.get(
            f'/api/v1/barcodes/by-barcode/{self.barcode.barcode}/',
            {'barcode_only': 'true', 'pos_scan': 'true', 'no_cache': 'true'},
        )
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.data['canonical_barcode'], self.barcode.barcode)
        self.assertEqual(res.data['barcode_tag'], 'new')
        self.assertEqual(res.data['barcodes'], [])
        self.assertNotIn('variants', res.data)

    def test_product_sku_cache_key_is_tenant_scoped(self):
        key_a = get_product_sku_cache_key('SHARED-SKU', retailer_id=self.retailer_a.id)
        key_b = get_product_sku_cache_key('SHARED-SKU', retailer_id=self.retailer_b.id)
        self.assertNotEqual(key_a, key_b)
