"""Tests for the Inventory Manager MCP server and HTTP transport."""

from __future__ import annotations

import os
import re
import unittest
from unittest.mock import AsyncMock, patch

from starlette.testclient import TestClient

from mcp_server import server
from mcp_server.api_catalog import API_CATALOG


class MCPServerToolTests(unittest.IsolatedAsyncioTestCase):
    async def test_expected_tools_are_registered(self) -> None:
        tools = await server.mcp.list_tools()
        names = {t.name for t in tools}
        expected = {
            "search",
            "fetch",
            "search_products",
            "list_products",
            "check_product_stock",
            "get_product",
            "list_categories",
            "list_brands",
            "list_stores",
            "list_stock",
            "list_low_stock",
            "list_out_of_stock",
            "get_mcp_tool_history",
            "list_invoices",
            "get_invoice",
            "search_credit_customers",
            "get_credit_customer",
            "search_credit_products",
            "list_credit_invoices",
            "get_credit_invoice",
            "get_credit_ledger",
            "get_credit_ledger_statement",
            "create_credit_cart",
            "get_credit_cart",
            "add_credit_cart_item",
            "update_credit_cart_item",
            "remove_credit_cart_item",
            "list_employees",
            "get_employee_attendance",
            "get_employee_advances",
            "list_waba_groups",
            "list_waba_payment_reminders",
            "list_waba_dispatch_logs",
        }
        self.assertTrue(expected.issubset(names), f"Missing tools: {expected - names}")

    async def test_chatgpt_search_and_fetch_contract(self) -> None:
        async def fake_get(path: str, params=None):
            if path == "/search/":
                return {
                    "products": [
                        {
                            "id": 12,
                            "name": "USB-C Cable",
                            "sku": "USB-12",
                            "stock_quantity": 15.0,
                            "available_quantity": 10.0,
                            "shop_stock": 10.0,
                            "warehouse_stock": 5.0,
                            "stock_bifurcation": "15 AMS",
                        }
                    ],
                    "variants": [],
                }
            if path == "/credit/customers/search/":
                return [{"credit_customer_id": 7, "name": "Acme Traders", "phone": "+919999999999"}]
            if path == "/products/12/":
                return {"id": 12, "name": "USB-C Cable", "price": "199.00"}
            raise AssertionError(f"Unexpected GET {path}")

        with patch.object(server._client, "get", side_effect=fake_get):
            search_res = await server.search("USB")
            self.assertEqual(len(search_res["results"]), 2)
            self.assertEqual(search_res["results"][0]["id"], "product:12")
            self.assertIn('"available_quantity": 10.0', search_res["results"][0]["text"])
            self.assertIn('"total_stock": 15.0', search_res["results"][0]["text"])
            self.assertEqual(search_res["results"][1]["id"], "credit_customer:7")

            fetch_res = await server.fetch("product:12")
            self.assertEqual(fetch_res["id"], "product:12")
            self.assertEqual(fetch_res["data"]["name"], "USB-C Cable")

    async def test_check_product_stock_and_stock_tools(self) -> None:
        seen_calls: list[tuple[str, dict]] = []

        async def fake_get(path: str, params=None):
            seen_calls.append((path, dict(params or {})))
            if path == "/stock/fast/":
                if (params or {}).get("summary_only") == "true":
                    return {
                        "source": "product_stock_summary_view",
                        "summary": {"total_products": 100, "in_stock_count": 80, "low_stock_count": 5, "out_of_stock_count": 20},
                    }
                return {
                    "source": "product_stock_summary_view",
                    "count": 1,
                    "page": 1,
                    "page_size": 20,
                    "next": None,
                    "results": [
                        {
                            "id": 101,
                            "product_id": 101,
                            "name": "FOLDER BKC 8A",
                            "sku": "FB-8A",
                            "category_name": "Folders",
                            "brand_name": "BKC",
                            "track_inventory": True,
                            "low_stock_threshold": 5,
                            "total_stock": 18,
                            "available_quantity": 12.0,
                            "shop_stock": 12.0,
                            "warehouse_stock": 6.0,
                            "purchase_price": 400.0,
                            "selling_price": 500.0,
                            "stock_status": "in_stock",
                        }
                    ],
                }
            if path == "/stock/fast/101/":
                return {
                    "id": 101,
                    "product_id": 101,
                    "name": "FOLDER BKC 8A",
                    "sku": "FB-8A",
                    "total_stock": 18,
                    "available_quantity": 12.0,
                    "shop_stock": 12.0,
                    "warehouse_stock": 6.0,
                    "supplier_breakdown": [{"supplier": "AMS", "shop_barcode_count": 12.0}],
                }
            if path == "/reports/stock-ordering/":
                return {
                    "low_stock": [
                        {"product__id": 201, "product__name": "Folder Low", "available_quantity": 1}
                    ],
                    "out_of_stock": [
                        {"product__id": 202, "product__name": "Folder OOS", "available_quantity": 0}
                    ],
                }
            raise AssertionError(f"Unexpected GET {path}")

        with patch.object(server._client, "get", side_effect=fake_get):
            res = await server.check_product_stock(query="FOLDER BKC 8A")
            self.assertEqual(res["source"], "product_stock_summary_view")
            self.assertEqual(res["count"], 1)
            prod = res["products"][0]
            self.assertEqual(prod["total_stock"], 18)
            self.assertEqual(prod["available_quantity"], 12.0)
            self.assertEqual(prod["shop_stock"], 12.0)
            self.assertEqual(prod["warehouse_stock"], 6.0)
            self.assertEqual(seen_calls[0][0], "/stock/fast/")
            self.assertEqual(seen_calls[0][1]["search"], "FOLDER BKC 8A")

            summary = await server.check_product_stock(summary_only=True)
            self.assertEqual(summary["summary"]["total_products"], 100)

            by_id = await server.check_product_stock(product_id=101)
            self.assertEqual(by_id["count"], 1)
            self.assertEqual(by_id["products"][0]["id"], 101)
            self.assertEqual(seen_calls[-1][0], "/stock/fast/101/")

            stock_res = await server.list_stock(search="folder", in_stock=True, page=1, page_size=15)
            self.assertEqual(seen_calls[-1][0], "/stock/fast/")
            self.assertEqual(seen_calls[-1][1]["limit"], 15)
            self.assertEqual(seen_calls[-1][1]["in_stock"], "true")
            self.assertEqual(stock_res["source"], "product_stock_summary_view")

            low_res = await server.list_low_stock(store=2, search="folder", page=1, page_size=10)
            self.assertEqual(seen_calls[-1][0], "/reports/stock-ordering/")
            self.assertEqual(seen_calls[-1][1]["store"], 2)
            self.assertEqual(low_res["count"], 1)
            self.assertEqual(low_res["results"][0]["product__id"], 201)

            oos_res = await server.list_out_of_stock(store=2, search="folder", page=1, page_size=10)
            self.assertEqual(seen_calls[-1][0], "/reports/stock-ordering/")
            self.assertEqual(oos_res["count"], 1)
            self.assertEqual(oos_res["results"][0]["product__id"], 202)

        compact_calls: list[tuple[str, dict[str, Any] | None, int | None, int | None]] = []

        async def fake_compact_get(
            path: str,
            params: dict[str, Any] | None = None,
            *,
            max_items: int | None = None,
            max_chars: int | None = None,
        ) -> dict[str, Any]:
            compact_calls.append((path, params, max_items, max_chars))
            return {
                "source": "product_stock_summary_view",
                "count": 353,
                "page": 1,
                "page_size": 500,
                "next": None,
                "results": [
                    {"id": i, "name": f"PG{i}", "sku": f"SKU{i}", "limit": 5, "total": 10, "shop": 8.0, "wh": 2.0, "status": "in_stock"}
                    for i in range(1, 354)
                ],
            }

        with patch.object(server._client, "get", side_effect=fake_compact_get):
            compact_res = await server.check_product_stock(category=39, compact=True, limit=500)
            self.assertEqual(compact_res["count"], 353)
            self.assertEqual(len(compact_res["products"]), 353)
            self.assertEqual(compact_calls[0][0], "/stock/fast/")
            self.assertEqual(compact_calls[0][1]["compact"], "true")
            self.assertEqual(compact_calls[0][1]["limit"], 500)
            self.assertEqual(compact_calls[0][2], 500)
            self.assertEqual(compact_calls[0][3], 80000)

    async def test_tool_call_history_recording_and_analytics(self) -> None:
        import tempfile
        from pathlib import Path

        with tempfile.TemporaryDirectory() as tmpdir:
            log_path = str(Path(tmpdir) / "mcp_history.jsonl")
            with patch.dict(os.environ, {"MCP_HISTORY_LOG_PATH": log_path, "MCP_HISTORY_ENABLED": "true"}):
                async def fake_get(path: str, params=None):
                    if path == "/products/":
                        return {"count": 1, "results": [{"id": 1, "name": "Cable", "stock_quantity": 5}]}
                    raise RuntimeError("boom")

                with patch.object(server._client, "get", side_effect=fake_get):
                    await server.mcp._tool_manager.call_tool(
                        "check_product_stock",
                        {"query": "Cable"},
                    )
                    with self.assertRaises(Exception):
                        await server.mcp._tool_manager.call_tool(
                            "get_product",
                            {"product_id": 999},
                        )

                history = await server.get_mcp_tool_history(limit=20)
                self.assertEqual(history["total_recorded"], 2)
                self.assertEqual(history["summary"]["error_count"], 1)
                self.assertEqual(history["entries"][0]["tool_name"], "get_product")
                self.assertFalse(history["entries"][0]["ok"])
                self.assertEqual(history["entries"][1]["tool_name"], "check_product_stock")
                self.assertTrue(history["entries"][1]["ok"])
                self.assertEqual(history["summary"]["top_queries"][0]["query"], "query=Cable")

                errors_only = await server.get_mcp_tool_history(only_errors=True)
                self.assertEqual(errors_only["matched"], 1)
                self.assertEqual(errors_only["entries"][0]["tool_name"], "get_product")

    async def test_add_credit_cart_item_enforces_quantity_only_zero_price(self) -> None:
        with self.assertRaises(ValueError):
            await server.add_credit_cart_item(cart_id=1, quantity=2)
        with self.assertRaises(ValueError):
            await server.add_credit_cart_item(
                cart_id=1, quantity=2, catalog_product_id=1, credit_product_id=2
            )
        with self.assertRaises(ValueError):
            await server.add_credit_cart_item(cart_id=1, quantity=0, catalog_product_id=1)

        with patch.object(server._client, "post", new=AsyncMock(return_value={"id": 99})) as mock_post:
            res = await server.add_credit_cart_item(cart_id=5, quantity=3, catalog_product_id=10)
            self.assertEqual(res, {"id": 99})
            mock_post.assert_awaited_once_with(
                "/credit/carts/5/items/",
                json_body={"quantity": 3, "unit_price": "0.00", "catalog_product_id": 10},
            )

    async def test_all_catalog_apis_are_registered_and_valid_names(self) -> None:
        tools = await server.mcp.list_tools()
        names = {t.name for t in tools}
        for entry in API_CATALOG:
            self.assertIn(entry["tool_name"], names)
        for name in names:
            self.assertRegex(name, r"^[a-zA-Z0-9_-]{1,64}$")
        self.assertGreaterEqual(len(names), len(API_CATALOG) + 30)

    async def test_list_apis_call_api_and_execute_api_batch(self) -> None:
        listed = await server.list_apis(module="reports", search="sales")
        self.assertGreaterEqual(listed["matched"], 1)
        self.assertTrue(all(a["module"] == "reports" for a in listed["apis"]))

        async def fake_request(method, path, params=None, json_body=None):
            return {"method": method, "path": path, "params": params, "body": json_body}

        with patch.object(server._client, "request", side_effect=fake_request):
            single = await server.call_api("product-detail", path_params={"pk": 42})
            self.assertEqual(single["method"], "GET")
            self.assertEqual(single["path"], "/products/42/")

            batch = await server.execute_api_batch(
                [
                    {"endpoint": "dashboard-kpis"},
                    {"endpoint": "api_stock_list", "query_params": {"store": 1}},
                    {"endpoint": "nonexistent-endpoint"},
                ]
            )
            self.assertEqual(batch["count"], 3)
            self.assertTrue(batch["results"][0]["ok"])
            self.assertEqual(batch["results"][0]["data"]["path"], "/reports/dashboard-kpis/")
            self.assertTrue(batch["results"][1]["ok"])
            self.assertEqual(batch["results"][1]["data"]["params"], {"store": 1})
            self.assertFalse(batch["results"][2]["ok"])

    async def test_payload_trimming_and_batch_limit(self) -> None:
        from mcp_server.client import _trim_payload

        with patch.dict(os.environ, {"MCP_MAX_LIST_ITEMS": "3", "MCP_MAX_RESPONSE_CHARS": "500"}):
            trimmed = _trim_payload([{"id": i} for i in range(10)])
            self.assertTrue(trimmed["_truncated"])
            self.assertEqual(trimmed["_total_items"], 10)
            self.assertEqual(trimmed["_returned_items"], 3)
            self.assertEqual(len(trimmed["results"]), 3)

            huge = _trim_payload({"blob": "x" * 1000})
            self.assertTrue(huge["_truncated"])
            self.assertEqual(huge["_max_chars"], 500)

        with self.assertRaises(ValueError):
            await server.execute_api_batch([{"endpoint": "dashboard-kpis"}] * 11)

    async def test_read_api_batch_is_readonly_and_blocks_writes(self) -> None:
        tools = {t.name: t for t in await server.mcp.list_tools()}
        self.assertIn("read_api_batch", tools)
        self.assertTrue(tools["read_api_batch"].annotations.readOnlyHint)

        async def fake_request(method, path, params=None, json_body=None):
            return {"method": method, "path": path}

        with patch.object(server._client, "request", side_effect=fake_request):
            res = await server.read_api_batch(
                [
                    {"endpoint": "top-products"},
                    {"endpoint": "credit-cart-list-create", "method": "POST"},
                ]
            )
            self.assertTrue(res["results"][0]["ok"])
            self.assertFalse(res["results"][1]["ok"])
            self.assertIn("only permits GET", res["results"][1]["error"])

    async def test_create_draft_purchase_forces_draft_status(self) -> None:
        with self.assertRaises(ValueError):
            await server.create_draft_purchase(purchase_date="2026-12-23", items=[])
        with self.assertRaises(ValueError):
            await server.create_draft_purchase(
                purchase_date="2026-12-23",
                items=[{"product": 1, "quantity": 0, "unit_price": "10.00"}],
            )

        with patch.object(server._client, "post", new=AsyncMock(return_value={"id": 55, "status": "draft"})) as mock_post:
            res = await server.create_draft_purchase(
                purchase_date="2026-12-23",
                supplier_id=3,
                store_id=1,
                notes="Created by AI for review",
                items=[{"product": 10, "quantity": 5, "unit_price": "120.00"}],
            )
            self.assertEqual(res["status"], "draft")
            mock_post.assert_awaited_once_with(
                "/purchases/",
                json_body={
                    "purchase_date": "2026-12-23",
                    "status": "draft",
                    "items": [{"product": 10, "quantity": 5, "unit_price": "120.00"}],
                    "supplier": 3,
                    "store": 1,
                    "notes": "Created by AI for review",
                },
            )

    async def test_add_expense_and_add_credit_payment_modes(self) -> None:
        with self.assertRaises(ValueError):
            await server.add_expense(expense_type="Tea", expense_amount=0, payment_mode="CASH")
        with self.assertRaises(ValueError):
            await server.add_expense(expense_type="Tea", expense_amount=50, payment_mode="CARD_INVALID")

        with patch.object(server._client, "post", new=AsyncMock(return_value={"id": 11})) as mock_post:
            res = await server.add_expense(
                expense_type="Tea",
                expense_amount=150.5,
                payment_mode="upi",
                expense_date="2026-12-23",
            )
            self.assertEqual(res["id"], 11)
            mock_post.assert_awaited_once_with(
                "/expenses/",
                json_body={
                    "expense_date": "2026-12-23",
                    "expense_type": "Tea",
                    "expense_amount": "150.50",
                    "payment_choices_type": "ONLINE",
                    "lender_name": "Manish Traders",
                    "borrower_name": "",
                },
            )

        with self.assertRaises(ValueError):
            await server.add_credit_payment(payment_method="cash", amount=100)
        with self.assertRaises(ValueError):
            await server.add_credit_payment(credit_customer_id=5, payment_method="mixed", cash_amount=0, upi_amount=0)

        with patch.object(server._client, "post", new=AsyncMock(return_value={"id": 22})) as mock_post:
            res = await server.add_credit_payment(
                credit_customer_id=5,
                payment_method="mixed",
                cash_amount=500,
                upi_amount=250,
                notes="Part cash part UPI",
            )
            self.assertEqual(res["id"], 22)
            mock_post.assert_awaited_once_with(
                "/credit/payments/",
                json_body={
                    "payment_method": "mixed",
                    "credit_customer_id": 5,
                    "cash_amount": "500.00",
                    "upi_amount": "250.00",
                    "amount": "750.00",
                    "notes": "Part cash part UPI",
                },
            )

    async def test_whatsapp_overview_and_send_photo(self) -> None:
        async def fake_get(path, params=None):
            if path == "/waba/groups/":
                return [{"id": 1, "name": "MT Bills"}, {"id": 2, "name": "Salary Group"}]
            if path == "/customers/":
                q = (params or {}).get("search", "").lower()
                if q == "ashirwad":
                    return [
                        {"id": 5, "name": "ASHIRWAD COLLECTION MARKET❤️"},
                        {"id": 9, "name": "AMAN ENTERPRISES❤️"},
                    ]
                if q == "ashirvad colection":
                    return []
                if q in {"ashi", "cole", "ashirvad", "colection"}:
                    return [
                        {"id": 5, "name": "ASHIRWAD COLLECTION MARKET❤️"},
                        {"id": 12, "name": "XYZ ELECTRONICS"},
                    ]
                return []
            if path == "/waba/customer-groups/":
                cid = (params or {}).get("customer_id")
                if cid == 5:
                    return {
                        "count": 1,
                        "results": [
                            {
                                "id": 10,
                                "customer": 5,
                                "customer_name": "ASHIRWAD COLLECTION MARKET❤️",
                                "waba_group": 1,
                                "waba_group_name": "MT Bills",
                                "group_primary_tag": "credit_invoice",
                                "tag": "credit_invoice",
                                "notify_on_checkin": False,
                                "notify_on_invoice": True,
                                "notify_on_reminder": True,
                                "is_active": True,
                            }
                        ],
                    }
                if cid == 9:
                    return {"count": 0, "results": []}
                return {"count": 429, "results": [{"id": 10, "customer": 5, "waba_group": 1}]}
            if path == "/waba/config/":
                return {"is_enabled": True}
            if path == "/waba/logs/":
                return [{"id": 99, "status": "sent"}]
            raise AssertionError(f"Unexpected GET {path}")

        with patch.object(server._client, "get", side_effect=fake_get):
            overview = await server.get_whatsapp_overview()
            self.assertEqual(overview["group_count"], 2)
            self.assertEqual(overview["total_bindings"], 429)
            self.assertEqual(len(overview["groups"]), 2)
            self.assertNotIn("customer_group_links", overview)
            self.assertIn("customer_lookup_hint", overview)
            self.assertIn("pos_invoice", overview["photo_dispatch_flows"])

            searched = await server.get_whatsapp_overview(search="ASHIRWAD")
            self.assertTrue(searched["verified"])
            self.assertEqual(len(searched["matched_customers"]), 1)
            self.assertEqual(searched["matched_customers"][0]["customer_id"], 5)
            self.assertTrue(searched["matched_customers"][0]["is_linked"])
            self.assertEqual(searched["matched_customers"][0]["match_type"], "exact")
            self.assertEqual(searched["matched_customers"][0]["linked_groups"][0]["waba_group_name"], "MT Bills")
            self.assertTrue(searched["matched_customers"][0]["linked_groups"][0]["notify_on_invoice"])
            self.assertTrue(searched["matched_customers"][0]["linked_groups"][0]["notify_on_reminder"])
            self.assertIn("notify_on_invoice", searched["matched_customers"][0]["linked_groups"][0]["purposes"])
            self.assertIn("credit_invoice", searched["available_tags"])
            self.assertIn("link_or_update", searched["link_management_api"])

            fuzzy = await server.get_whatsapp_overview(search="ashirvad colection")
            self.assertTrue(fuzzy["verified"])
            self.assertEqual(len(fuzzy["matched_customers"]), 1)
            self.assertEqual(fuzzy["matched_customers"][0]["customer_id"], 5)
            self.assertEqual(fuzzy["matched_customers"][0]["match_type"], "similar")
            self.assertGreater(fuzzy["matched_customers"][0]["similarity"], 0.7)
            self.assertTrue(fuzzy["matched_customers"][0]["is_linked"])

            filtered = await server.get_whatsapp_overview(customer_id=5)
            self.assertEqual(filtered["filter_applied"], {"customer_id": 5})
            self.assertEqual(filtered["customer_group_links"]["count"], 1)

        async def fake_get_for_send(path, params=None):
            if path == "/waba/groups/":
                return [{"id": 1, "name": "MT Bills"}, {"id": 2, "name": "Salary Group"}]
            if path == "/credit/customers/42/":
                return {"id": 42, "linked_customer": 5}
            if path == "/credit/customers/99/":
                return {"id": 99, "linked_customer": 99}
            if path == "/waba/customer-groups/":
                cid = (params or {}).get("customer_id")
                return {"count": 1 if cid == 5 else 0, "results": [{"id": 10}] if cid == 5 else []}
            raise AssertionError(f"Unexpected GET {path}")

        with patch.object(server._client, "get", side_effect=fake_get_for_send):
            missing_type = await server.send_whatsapp_photo(target_type="unknown", target_id=1)
            self.assertEqual(missing_type["status"], "needs_clarification")
            self.assertEqual(missing_type["reason"], "missing_type_or_target")

            no_group = await server.send_whatsapp_photo(target_type="credit_ledger", target_id=99)
            self.assertEqual(no_group["status"], "needs_clarification")
            self.assertEqual(no_group["reason"], "no_linked_group")
            self.assertEqual(len(no_group["available_groups"]), 2)

            with patch.object(server._client, "post", new=AsyncMock(return_value={"dispatched_count": 1})) as mock_post:
                res = await server.send_whatsapp_photo(target_type="credit_ledger", target_id=42, dry_run=True)
                self.assertEqual(res["dispatched_count"], 1)
                mock_post.assert_awaited_once_with(
                    "/waba/payments/send-to-bills-group/",
                    json_body={"credit_customer_id": 42, "dry_run": True},
                )

    async def test_waba_workflow_dry_run_tester(self) -> None:
        missing = await server.test_waba_workflow(workflow="")
        self.assertEqual(missing["status"], "needs_input")
        self.assertIn("intraflow_connection", missing["supported_workflows"])
        self.assertIn("group_membership", missing["supported_workflows"])

        missing_grp = await server.test_waba_workflow(workflow="group_membership")
        self.assertEqual(missing_grp["status"], "needs_input")
        self.assertEqual(missing_grp["missing"], "waba_group_id")

        with patch.object(server._client, "get", new=AsyncMock(return_value={"connected": True})) as mock_get:
            conn = await server.test_waba_workflow(workflow="intraflow_connection")
            self.assertTrue(conn["dry_run"])
            self.assertTrue(conn["result"]["connected"])
            mock_get.assert_awaited_once_with("/waba/intraflow-connection/")

        with patch.object(server._client, "post", new=AsyncMock(return_value={"ok": True})) as mock_post:
            res = await server.test_waba_workflow(workflow="stock_update", waba_group_id=3)
            self.assertTrue(res["dry_run"])
            mock_post.assert_awaited_with(
                "/waba/stock-updates/dispatch/",
                json_body={"dry_run": True, "force": True, "waba_group_id": 3},
            )

            res2 = await server.test_waba_workflow(workflow="credit_invoice", target_id=77)
            self.assertTrue(res2["dry_run"])
            mock_post.assert_awaited_with(
                "/waba/credit-invoices/77/send-to-group/",
                json_body={"dry_run": True, "force": True},
            )

            res3 = await server.test_waba_workflow(workflow="group_membership", waba_group_id=5)
            self.assertTrue(res3["dry_run"])
            mock_post.assert_awaited_with("/waba/groups/5/check-membership/", json_body={})

    async def test_point1_daily_operation_tools(self) -> None:
        with patch.object(server._client, "post", new=AsyncMock(return_value={"id": 1})) as mock_post:
            await server.add_shop_boy_ledger_entry(
                customer_id=9, entry_type="debit", amount=200, payment_mode="upi", description="Tea"
            )
            mock_post.assert_awaited_with(
                "/internal-ledger/entries/",
                json_body={
                    "customer": 9,
                    "entry_type": "debit",
                    "amount": "200.00",
                    "payment_mode": "upi",
                    "description": "Tea",
                },
            )

            await server.schedule_payment_reminder(
                customer_id=4, amount=1000, due_date="2026-12-25", send_whatsapp_now=True
            )
            mock_post.assert_awaited_with(
                "/waba/payment-reminders/",
                json_body={
                    "customer_id": 4,
                    "amount": "1000.00",
                    "due_date": "2026-12-25",
                    "notes": "",
                    "send_now": True,
                },
            )

            await server.mark_employee_attendance(employee_id=3, status="present", attendance_date="2026-12-23")
            mock_post.assert_awaited_with(
                "/salary-book/attendance/",
                json_body={"employee": 3, "date": "2026-12-23", "status": "PRESENT", "notes": ""},
            )

            await server.add_customer_or_supplier(kind="supplier", name="ABC Distributors", phone="9999999999")
            mock_post.assert_awaited_with(
                "/suppliers/",
                json_body={"name": "ABC Distributors", "phone": "9999999999"},
            )

        with patch.object(server._client, "patch", new=AsyncMock(return_value={"ok": True})) as mock_patch:
            await server.update_repair_status(invoice_id=12, repair_status="ready")
            mock_patch.assert_awaited_with(
                "/pos/invoices/12/update-repair-status/",
                json_body={"repair_status": "ready"},
            )

            await server.update_collection_note(
                credit_customer_id=7, collection_reason="Promised Friday", next_follow_up_date="2026-12-26"
            )
            mock_patch.assert_awaited_with(
                "/credit/ledger/customers/7/collection/",
                json_body={"collection_reason": "Promised Friday", "next_follow_up_date": "2026-12-26"},
            )


class MCPServerHTTPTests(unittest.TestCase):
    def test_health_and_bearer_auth_and_streamable_http_initialize(self) -> None:
        init_payload = {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {
                "protocolVersion": "2025-03-26",
                "capabilities": {},
                "clientInfo": {"name": "test-client", "version": "1.0.0"},
            },
        }
        headers = {
            "Accept": "application/json, text/event-stream",
            "Content-Type": "application/json",
        }

        with patch.dict(os.environ, {"MCP_SERVER_TOKEN": "secret-test-token"}):
            server.mcp._session_manager = None
            app = server.build_http_app("streamable-http")
            with TestClient(app) as client:
                health = client.get("/health")
                self.assertEqual(health.status_code, 200)
                self.assertEqual(health.json()["status"], "ok")

                unauth = client.post("/mcp", json=init_payload, headers=headers)
                self.assertEqual(unauth.status_code, 401)

                auth = client.post(
                    "/mcp",
                    json=init_payload,
                    headers={**headers, "Authorization": "Bearer secret-test-token"},
                )
                self.assertEqual(auth.status_code, 200)
                body = auth.json()
                self.assertEqual(body["result"]["serverInfo"]["name"], "inventory-manager")

                unauth_hist = client.get("/history")
                self.assertEqual(unauth_hist.status_code, 401)

                auth_hist = client.get(
                    "/history",
                    headers={"Authorization": "Bearer secret-test-token"},
                )
                self.assertEqual(auth_hist.status_code, 200)
                self.assertIn("entries", auth_hist.json())
                self.assertIn("summary", auth_hist.json())

    def test_oauth_discovery_and_pkce_flow_for_gemini_and_chatgpt(self) -> None:
        import base64
        import hashlib
        from urllib.parse import parse_qs, urlparse

        redirect_uri = "https://oauth-redirect.googleusercontent.com/r/user_bound_custom-mcp-test"
        verifier = "test-verifier-12345678901234567890"
        challenge = base64.urlsafe_b64encode(
            hashlib.sha256(verifier.encode("ascii")).digest()
        ).rstrip(b"=").decode("ascii")

        env = {
            "MCP_OAUTH_ENABLED": "true",
            "MCP_OAUTH_CLIENT_ID": "gemini-client-id",
            "MCP_OAUTH_CLIENT_SECRET": "gemini-client-secret",
            "MCP_SERVER_TOKEN": "static-fallback-token",
            "INVENTORY_MCP_SERVICE_KEY": "shared-service-key",
        }
        with patch.dict(os.environ, env):
            server.mcp._session_manager = None
            app = server.build_http_app("streamable-http")
            with TestClient(app) as client:
                unauth = client.post(
                    "/mcp",
                    json={"jsonrpc": "2.0", "id": 1, "method": "initialize"},
                    headers={"Accept": "application/json, text/event-stream"},
                )
                self.assertEqual(unauth.status_code, 401)
                self.assertIn("resource_metadata=", unauth.headers.get("www-authenticate", ""))

                pr = client.get("/.well-known/oauth-protected-resource")
                self.assertEqual(pr.status_code, 200)
                self.assertTrue(pr.json()["resource"].endswith("/mcp"))

                as_meta = client.get("/.well-known/oauth-authorization-server")
                self.assertEqual(as_meta.status_code, 200)
                self.assertTrue(as_meta.json()["token_endpoint"].endswith("/oauth/token"))

                as_meta_mcp = client.get("/.well-known/oauth-authorization-server/mcp")
                self.assertEqual(as_meta_mcp.status_code, 200)
                self.assertTrue(as_meta_mcp.json()["token_endpoint"].endswith("/oauth/token"))

                oidc_meta_mcp = client.get("/.well-known/openid-configuration/mcp")
                self.assertEqual(oidc_meta_mcp.status_code, 200)

                preflight = client.options(
                    "/mcp",
                    headers={
                        "Origin": "https://chatgpt.com",
                        "Access-Control-Request-Method": "POST",
                        "Access-Control-Request-Headers": "authorization,content-type,mcp-protocol-version,last-event-id",
                    },
                )
                self.assertEqual(preflight.status_code, 200)

                with patch(
                    "mcp_server.oauth._authenticate_inventory_user",
                    new=AsyncMock(return_value={"access": "user-django-jwt", "refresh": "user-django-refresh"}),
                ) as mock_login:
                    resp = client.post(
                        "/oauth/authorize",
                        data={
                            "client_id": "gemini-client-id",
                            "redirect_uri": redirect_uri,
                            "state": "xyz",
                            "scope": "mcp:tools",
                            "code_challenge": challenge,
                            "code_challenge_method": "S256",
                            "username": "alice",
                            "password": "alice-password",
                        },
                        follow_redirects=False,
                    )
                mock_login.assert_awaited_once()
                self.assertEqual(resp.status_code, 302)
                qs = parse_qs(urlparse(resp.headers["location"]).query)
                code = qs["code"][0]
                self.assertEqual(qs["state"][0], "xyz")

                tok = client.post(
                    "/oauth/token",
                    data={
                        "grant_type": "authorization_code",
                        "code": code,
                        "redirect_uri": redirect_uri,
                        "client_id": "gemini-client-id",
                        "client_secret": "gemini-client-secret",
                        "code_verifier": verifier,
                    },
                )
                self.assertEqual(tok.status_code, 200)
                access_token = tok.json()["access_token"]

                seen_headers = {}

                async def fake_http_request(method, url, params=None, json=None, headers=None):
                    seen_headers.update(headers or {})
                    class _Resp:
                        status_code = 200
                        content = b'[{"id": 1, "name": "Store A"}]'
                        def json(self):
                            return [{"id": 1, "name": "Store A"}]
                    return _Resp()

                with patch.object(server._client._get_http(), "request", side_effect=fake_http_request):
                    call_res = client.post(
                        "/mcp",
                        json={
                            "jsonrpc": "2.0",
                            "id": 2,
                            "method": "tools/call",
                            "params": {"name": "call_api", "arguments": {"endpoint": "store-list-create"}},
                        },
                        headers={
                            "Accept": "application/json, text/event-stream",
                            "Content-Type": "application/json",
                            "Authorization": f"Bearer {access_token}",
                        },
                    )
                self.assertEqual(call_res.status_code, 200)
                self.assertEqual(seen_headers.get("Authorization"), "Bearer user-django-jwt")

    def test_dynamic_client_registration_is_stateless_across_restarts(self) -> None:
        import base64
        import hashlib
        from urllib.parse import parse_qs, urlparse

        redirect_uri = "https://chatgpt.com/connector/oauth/TCQxHO-LCABy"
        verifier = "dynamic-verifier-12345678901234567890"
        challenge = base64.urlsafe_b64encode(
            hashlib.sha256(verifier.encode("ascii")).digest()
        ).rstrip(b"=").decode("ascii")
        env = {
            "MCP_OAUTH_ENABLED": "true",
            "MCP_OAUTH_SIGNING_KEY": "persistent-signing-key-for-test",
        }

        with patch.dict(os.environ, env, clear=False):
            server.mcp._session_manager = None
            app1 = server.build_http_app("streamable-http")
            with TestClient(app1) as client1:
                reg = client1.post(
                    "/oauth/register",
                    json={
                        "redirect_uris": [redirect_uri],
                        "token_endpoint_auth_method": "client_secret_post",
                    },
                )
                self.assertEqual(reg.status_code, 201)
                reg_data = reg.json()
                client_id = reg_data["client_id"]
                client_secret = reg_data["client_secret"]
                self.assertTrue(client_id.startswith("dyn2_"))
                self.assertEqual(reg_data["token_endpoint_auth_method"], "client_secret_post")

            # Build a completely new app instance (simulates container restart / second worker)
            server.mcp._session_manager = None
            app2 = server.build_http_app("streamable-http")
            with TestClient(app2) as client2:
                tampered = client2.get(
                    "/oauth/authorize",
                    params={
                        "client_id": f"{client_id}x",
                        "redirect_uri": redirect_uri,
                        "response_type": "code",
                    },
                )
                self.assertEqual(tampered.status_code, 400)
                self.assertEqual(tampered.json()["error"], "invalid_client")

                get_auth = client2.get(
                    "/oauth/authorize",
                    params={
                        "client_id": client_id,
                        "redirect_uri": redirect_uri,
                        "response_type": "code",
                        "scope": "mcp:tools",
                        "code_challenge": challenge,
                        "code_challenge_method": "S256",
                        "state": "oauth_s_test",
                    },
                )
                self.assertEqual(get_auth.status_code, 200)
                self.assertIn("Sign in to Inventory Manager", get_auth.text)

                with patch(
                    "mcp_server.oauth._authenticate_inventory_user",
                    new=AsyncMock(return_value={"access": "dj-access", "refresh": "dj-refresh"}),
                ):
                    post_auth = client2.post(
                        "/oauth/authorize",
                        data={
                            "client_id": client_id,
                            "redirect_uri": redirect_uri,
                            "state": "oauth_s_test",
                            "scope": "mcp:tools",
                            "code_challenge": challenge,
                            "code_challenge_method": "S256",
                            "username": "bob",
                            "password": "secret",
                        },
                        follow_redirects=False,
                    )
                self.assertEqual(post_auth.status_code, 302)
                code = parse_qs(urlparse(post_auth.headers["location"]).query)["code"][0]

                tok = client2.post(
                    "/oauth/token",
                    data={
                        "grant_type": "authorization_code",
                        "code": code,
                        "redirect_uri": redirect_uri,
                        "client_id": client_id,
                        "client_secret": client_secret,
                        "code_verifier": verifier,
                    },
                )
                self.assertEqual(tok.status_code, 200)
                tok_data = tok.json()
                self.assertIn("access_token", tok_data)
                self.assertEqual(tok_data["expires_in"], 3600 * 24 * 4)

                # Replaying the same code must fail
                replay = client2.post(
                    "/oauth/token",
                    data={
                        "grant_type": "authorization_code",
                        "code": code,
                        "redirect_uri": redirect_uri,
                        "client_id": client_id,
                        "client_secret": client_secret,
                        "code_verifier": verifier,
                    },
                )
                self.assertEqual(replay.status_code, 400)
                self.assertEqual(replay.json()["error"], "invalid_grant")

            # Also test public PKCE client (token_endpoint_auth_method="none")
            server.mcp._session_manager = None
            app3 = server.build_http_app("streamable-http")
            with TestClient(app3) as client3:
                pub_reg = client3.post(
                    "/oauth/register",
                    json={
                        "redirect_uris": [redirect_uri],
                        "token_endpoint_auth_method": "none",
                    },
                )
                self.assertEqual(pub_reg.status_code, 201)
                pub_data = pub_reg.json()
                self.assertNotIn("client_secret", pub_data)
                with patch(
                    "mcp_server.oauth._authenticate_inventory_user",
                    new=AsyncMock(return_value={"access": "dj-access", "refresh": "dj-refresh"}),
                ):
                    pub_auth = client3.post(
                        "/oauth/authorize",
                        data={
                            "client_id": pub_data["client_id"],
                            "redirect_uri": redirect_uri,
                            "scope": "mcp:tools",
                            "code_challenge": challenge,
                            "code_challenge_method": "S256",
                            "username": "bob",
                            "password": "secret",
                        },
                        follow_redirects=False,
                    )
                pub_code = parse_qs(urlparse(pub_auth.headers["location"]).query)["code"][0]
                pub_tok = client3.post(
                    "/oauth/token",
                    data={
                        "grant_type": "authorization_code",
                        "code": pub_code,
                        "redirect_uri": redirect_uri,
                        "client_id": pub_data["client_id"],
                        "code_verifier": verifier,
                    },
                )
                self.assertEqual(pub_tok.status_code, 200)
                self.assertIn("access_token", pub_tok.json())


if __name__ == "__main__":
    unittest.main()
