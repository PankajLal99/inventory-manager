from decimal import Decimal
from django.contrib.auth import get_user_model
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from backend.catalog.models import Barcode, Product
from backend.locations.models import Store
from backend.parties.models import Supplier
from backend.pos.models import Cart, CartItem
from backend.purchasing.models import Purchase, PurchaseItem


class FastStockSummaryViewTests(TestCase):
    def setUp(self):
        User = get_user_model()
        self.user = User.objects.create_user(username="faststocktester", password="secret", is_staff=True)
        self.client = APIClient()
        self.client.force_authenticate(user=self.user)

        self.store = Store.objects.create(name="Main Shop", code="MAIN", shop_type="retail")
        self.supplier = Supplier.objects.create(name="AMS Supplier", code="AMS")

        self.product_in_stock = Product.objects.create(
            name="Folder BKC 8A",
            sku="FB-8A",
            track_inventory=True,
            low_stock_threshold=2,
            is_active=True,
        )
        self.product_low = Product.objects.create(
            name="Tempered Glass Pro",
            sku="TG-PRO",
            track_inventory=True,
            low_stock_threshold=3,
            is_active=True,
        )
        self.product_oos = Product.objects.create(
            name="Charger Cable Out",
            sku="CC-OOS",
            track_inventory=True,
            low_stock_threshold=2,
            is_active=True,
        )

        finalized = Purchase.objects.create(
            purchase_number="PUR-FAST-1",
            purchase_date=timezone.now().date(),
            supplier=self.supplier,
            store=self.store,
            status="finalized",
            created_by=self.user,
        )
        draft = Purchase.objects.create(
            purchase_number="PUR-FAST-DRF",
            purchase_date=timezone.now().date(),
            supplier=self.supplier,
            store=self.store,
            status="draft",
            created_by=self.user,
        )

        pi_in = PurchaseItem.objects.create(
            purchase=finalized,
            product=self.product_in_stock,
            quantity=Decimal("5.000"),
            shop_quantity=Decimal("3.000"),
            warehouse_quantity=Decimal("2.000"),
            unit_price=Decimal("400.00"),
            selling_price=Decimal("500.00"),
        )
        for idx in range(4):
            Barcode.objects.create(
                product=self.product_in_stock,
                barcode=f"FAST-NEW-{idx}",
                tag="new",
                purchase=finalized,
                purchase_item=pi_in,
            )
        Barcode.objects.create(
            product=self.product_in_stock,
            barcode="FAST-RET-1",
            tag="returned",
            purchase=finalized,
            purchase_item=pi_in,
        )
        Barcode.objects.create(
            product=self.product_in_stock,
            barcode="FAST-DRAFT-1",
            tag="new",
            purchase=draft,
        )

        cart = Cart.objects.create(
            cart_number="CART-FAST-1",
            store=self.store,
            status="active",
            created_by=self.user,
        )
        CartItem.objects.create(
            cart=cart,
            product=self.product_in_stock,
            quantity=Decimal("1.000"),
            unit_price=Decimal("500.00"),
            scanned_barcodes=["FAST-NEW-0"],
        )

        pi_low = PurchaseItem.objects.create(
            purchase=finalized,
            product=self.product_low,
            quantity=Decimal("1.000"),
            shop_quantity=Decimal("1.000"),
            warehouse_quantity=Decimal("0.000"),
            unit_price=Decimal("100.00"),
        )
        Barcode.objects.create(
            product=self.product_low,
            barcode="FAST-LOW-1",
            tag="new",
            purchase=finalized,
            purchase_item=pi_low,
        )

    def test_fast_stock_view_list_search_summary_and_detail(self):
        resp = self.client.get("/api/v1/stock/fast/", {"search": "Folder BKC", "refresh": "1"})
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertEqual(data["source"], "product_stock_summary_view")
        self.assertEqual(data["count"], 1)
        row = data["results"][0]
        self.assertEqual(row["product_id"], self.product_in_stock.id)
        # 5 finalized (4 new + 1 returned) - 1 active cart = 4; draft excluded
        self.assertEqual(row["total_stock"], 4)
        self.assertEqual(row["reserved_quantity"], 1)
        # available_quantity = max(0, 4 - 2 warehouse_allocated) = 2.0
        self.assertEqual(row["available_quantity"], 2.0)
        self.assertEqual(row["warehouse_stock"], 2.0)

        # Summary mode (1 aggregate SQL query)
        summary_resp = self.client.get("/api/v1/stock/fast/", {"summary_only": "true", "refresh": "1"})
        self.assertEqual(summary_resp.status_code, 200)
        summary = summary_resp.json()["summary"]
        self.assertEqual(summary["total_products"], 3)
        self.assertEqual(summary["in_stock_count"], 2)
        self.assertEqual(summary["low_stock_count"], 1)
        self.assertEqual(summary["out_of_stock_count"], 1)

        # Warehouse Qty > 0 filter (used by StockOverview page)
        wh_resp = self.client.get("/api/v1/stock/fast/", {"warehouse_qty_gt_zero": "true", "refresh": "1"})
        self.assertEqual(wh_resp.status_code, 200)
        wh_ids = [r["product_id"] for r in wh_resp.json()["results"]]
        self.assertEqual(wh_ids, [self.product_in_stock.id])

        # Compact mode (lightweight keys + limit up to 500 for bulk category comparison)
        compact_resp = self.client.get("/api/v1/stock/fast/", {"compact": "true", "limit": "500", "refresh": "1"})
        self.assertEqual(compact_resp.status_code, 200)
        compact_data = compact_resp.json()
        self.assertEqual(compact_data["page_size"], 500)
        self.assertEqual(compact_data["count"], 3)
        self.assertEqual(
            set(compact_data["results"][0].keys()),
            {"id", "name", "sku", "limit", "total", "shop", "wh", "status"},
        )

        # Single-product detail endpoint with supplier_breakdown
        detail_resp = self.client.get(f"/api/v1/stock/fast/{self.product_in_stock.id}/")
        self.assertEqual(detail_resp.status_code, 200)
        detail = detail_resp.json()
        self.assertEqual(detail["total_stock"], 4)
        self.assertEqual(len(detail["supplier_breakdown"]), 1)

    def test_bulk_prefetch_matches_single_product_breakdown_and_barcode_endpoints_exact(self):
        from backend.catalog.serializers import (
            _get_supplier_breakdown_for_product,
            prefetch_supplier_breakdowns_for_products,
        )

        # Compare single-product calculation vs bulk-prefetched calculation on every product
        products = list(
            Product.objects.filter(
                id__in=[self.product_in_stock.id, self.product_low.id, self.product_oos.id]
            ).order_by("id")
        )
        expected_full = {
            p.id: _get_supplier_breakdown_for_product(p, exclude_fully_zero_rows=False)
            for p in products
        }
        expected_nonzero = {
            p.id: _get_supplier_breakdown_for_product(p, exclude_fully_zero_rows=True)
            for p in products
        }

        prefetch_supplier_breakdowns_for_products(products)
        for p in products:
            self.assertEqual(
                _get_supplier_breakdown_for_product(p, exclude_fully_zero_rows=False),
                expected_full[p.id],
            )
            self.assertEqual(
                _get_supplier_breakdown_for_product(p, exclude_fully_zero_rows=True),
                expected_nonzero[p.id],
            )

        # Verify /products/<id>/barcodes/ and /barcodes-full/ return accurate prices, supplier, and counts
        bc_resp = self.client.get(f"/api/v1/products/{self.product_in_stock.id}/barcodes/", {"tag": "new"})
        self.assertEqual(bc_resp.status_code, 200)
        bc_rows = bc_resp.json()
        self.assertEqual(len(bc_rows), 5)  # 4 finalized + 1 draft (all tag='new')
        finalized_row = next(r for r in bc_rows if r["barcode"] == "FAST-NEW-0")
        self.assertEqual(finalized_row["purchase_price"], 400.0)
        self.assertEqual(finalized_row["selling_price"], 500.0)
        self.assertEqual(finalized_row["supplier_name"], "AMS Supplier")

        full_resp = self.client.get(f"/api/v1/products/{self.product_in_stock.id}/barcodes-full/")
        self.assertEqual(full_resp.status_code, 200)
        full_data = full_resp.json()
        self.assertEqual(full_data["total"], 6)
        self.assertEqual(len(full_data["by_tag"]["new"]), 5)
        self.assertEqual(len(full_data["by_tag"]["returned"]), 1)

        # Verify /search/?type=product returns exact same supplier_breakdown & stock fields
        search_resp = self.client.get("/api/v1/search/", {"type": "product", "q": "Folder BKC"})
        self.assertEqual(search_resp.status_code, 200)
        found = search_resp.json()["products"]
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0]["supplier_breakdown"], expected_nonzero[self.product_in_stock.id])
