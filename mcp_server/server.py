"""Inventory Manager MCP Server.

Supports stdio (Gemini CLI, Antigravity, Cursor, Claude Desktop) and remote
Streamable HTTP / SSE (OpenAI ChatGPT Connectors/API, remote Gemini MCP).
"""

from __future__ import annotations

from datetime import date
from difflib import SequenceMatcher
import asyncio
import hmac
import json
import logging
import os
import re
import time
from typing import Any

from mcp.server.fastmcp import FastMCP
from mcp.server.transport_security import TransportSecuritySettings
from mcp.types import ToolAnnotations
from starlette.applications import Starlette
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.middleware.cors import CORSMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Mount, Route

from .api_catalog import API_CATALOG, APIEndpoint
from .client import (
    InventoryAPIClient,
    get_api_base_url,
    get_request_auth_context,
    reset_request_auth_context,
    set_request_auth_context,
)
from .history import query_tool_history, record_tool_call
from .oauth import decode_oauth_bearer, is_oauth_enabled, oauth_routes

READ_ONLY = ToolAnnotations(readOnlyHint=True, destructiveHint=False, idempotentHint=True)
WRITE_NON_DESTRUCTIVE = ToolAnnotations(readOnlyHint=False, destructiveHint=False, idempotentHint=False)
WRITE_DESTRUCTIVE = ToolAnnotations(readOnlyHint=False, destructiveHint=True, idempotentHint=False)

_client = InventoryAPIClient()
_logger = logging.getLogger("inventory_manager_mcp")


def _transport_security() -> TransportSecuritySettings:
    disable_rebinding = os.environ.get("MCP_DISABLE_DNS_REBINDING", "true").strip().lower() == "true"
    allowed_hosts = [
        h.strip() for h in os.environ.get("MCP_ALLOWED_HOSTS", "").split(",") if h.strip()
    ]
    allowed_origins = [
        o.strip() for o in os.environ.get("MCP_ALLOWED_ORIGINS", "").split(",") if o.strip()
    ]
    return TransportSecuritySettings(
        enable_dns_rebinding_protection=not disable_rebinding,
        allowed_hosts=allowed_hosts,
        allowed_origins=allowed_origins,
    )


mcp = FastMCP(
    name="inventory-manager",
    instructions=(
        "Inventory Manager MCP server in Code Mode. "
        "STOCK & AVAILABILITY (CRITICAL): In Inventory Manager, stock is barcode-based (`new` + `returned` "
        "barcodes excluding draft/deleted purchases, sold items, and active cart reservations), "
        "with shop vs warehouse quantities from finalized purchases. For ANY stock, available-stock, "
        "category stock comparison, limit-wise, low-stock, out-of-stock, or reorder list query, "
        "ALWAYS call `check_product_stock` (or `list_low_stock` / `list_out_of_stock`). "
        "NEVER use `read_api_batch` with legacy `/stock/`, `/stock/low/`, `/stock/out-of-stock/`, or "
        "`/products/` for stock queries (those are slow/oversized and get truncated). "
        "When fetching a full category or >20 products (e.g. comparing categories or building a "
        "limit-wise / reorder table), call `check_product_stock(..., compact=True, limit=500)` "
        "which returns all products (`id`, `name`, `sku`, `limit`, `total`, `shop`, `wh`, `status`) "
        "in one fast, non-truncated response. "
        "In `check_product_stock`, `total_stock`/`total` is total available barcodes (`new`+`returned`), "
        "`available_quantity`/`shop_stock`/`shop` is shop-available stock, `warehouse_stock`/`wh` is "
        "warehouse-available stock, and `low_stock_threshold`/`limit` is the reorder limit. "
        "For other non-stock read-only endpoints, prefer `read_api_batch` to fetch multiple GET "
        "endpoints in parallel in a single call, and use `list_apis` first if you need exact endpoint names. "
        "Use `get_mcp_tool_history` when the admin asks to inspect recent MCP tool calls, user "
        "queries, errors, or truncated responses. "
        "To create a purchase, ALWAYS use `create_draft_purchase` (creates a draft purchase for "
        "user review/approval) and NEVER finalize a purchase unless the user explicitly asks to "
        "approve/finalize it. "
        "WhatsApp photos (`send_whatsapp_photo`): ONLY send to targets/customers that have a "
        "linked WhatsApp group. If the group or invoice type (`pos_invoice`, `credit_invoice`, "
        "`credit_ledger`) is not defined, ALWAYS ask the user which WhatsApp group (from "
        "`get_whatsapp_overview`) and what type of invoice before sending. "
        "To verify whether specific customers are linked to WhatsApp groups (or to list a single "
        "group's members), ALWAYS call `get_whatsapp_overview` with `search`, `customer_id`, or "
        "`waba_group_id` instead of pulling the full unfiltered binding list. "
        "Before tagging/linking a customer to a WhatsApp group (`POST /waba/customer-groups/`), "
        "ALWAYS inspect their existing `linked_groups` and `purposes` (`tag`, `notify_on_checkin`, "
        "`notify_on_invoice`, `notify_on_reminder`) first so you avoid duplicate/wrong links. "
        "When building or verifying any WhatsApp/WABA workflow, follow this iterative loop in one go: "
        "(1) check existing groups, links, and `available_tags` with `get_whatsapp_overview`, "
        "(2) run `test_waba_workflow(..., dry_run=True)` to verify the workflow and show the user a sample/preview of the result, "
        "(3) if any check fails or is missing (connection, group membership/JID, tag, notify flag, or target link), "
        "recursively update the config/links/steps and re-run `test_waba_workflow(..., dry_run=True)` until it passes cleanly; "
        "only set `dry_run=False` to send a real WhatsApp message after the user confirms. "
        "To send direct WhatsApp messages or PDFs/documents/images to any personal phone number (e.g. 918871435300), "
        "@g.us group JID, or chat.whatsapp.com invite link via OpenWA, use `send_openwa_message`. "
        "IMPORTANT for ChatGPT-generated reports or PDFs: NEVER pass `sandbox:/` URLs in `file_url` and NEVER pass large `file_base64` strings (they fail tool-call serialization). "
        "Instead, ALWAYS pass `html_content` (clean HTML with headings, summary, and tables) and `filename` (e.g. 'Report.pdf') — the server renders it to a PDF and sends it via OpenWA. "
        "Use `call_api` or `execute_api_batch` for other writes."
    ),
    stateless_http=True,
    json_response=True,
    transport_security=_transport_security(),
)


# ---------------------------------------------------------------------------
# ChatGPT Connector compatibility tools (search & fetch)
# ---------------------------------------------------------------------------

@mcp.tool(annotations=READ_ONLY)
async def search(query: str) -> dict[str, Any]:
    """Search inventory products and credit customers.

    Returns results in the standard {results: [{id, title, url, text}]} format
    compatible with OpenAI ChatGPT Connectors as well as general MCP clients.
    """
    base = get_api_base_url()
    results: list[dict[str, str]] = []

    try:
        prod_data = await _client.get("/search/", params={"type": "product", "q": query, "limit": 10})
        if isinstance(prod_data, dict):
            products = prod_data.get("products")
            if not isinstance(products, list):
                products = prod_data.get("results", [])
        else:
            products = prod_data
        if isinstance(products, list):
            for item in products[:10]:
                pid = item.get("id")
                name = item.get("name") or item.get("title") or f"Product #{pid}"
                sku = item.get("sku") or ""
                compact_item = {
                    "id": pid,
                    "name": name,
                    "sku": sku,
                    "category_name": item.get("category_name"),
                    "brand_name": item.get("brand_name"),
                    "total_stock": item.get("stock_quantity"),
                    "available_quantity": item.get("available_quantity"),
                    "shop_stock": item.get("shop_stock"),
                    "warehouse_stock": item.get("warehouse_stock"),
                    "stock_bifurcation": item.get("stock_bifurcation"),
                    "selling_price": item.get("selling_price"),
                    "purchase_price": item.get("purchase_price"),
                }
                results.append(
                    {
                        "id": f"product:{pid}",
                        "title": f"{name}" + (f" ({sku})" if sku else ""),
                        "url": f"{base}/products/{pid}/",
                        "text": json.dumps(compact_item, default=str),
                    }
                )
    except Exception:
        pass

    try:
        cust_data = await _client.get("/credit/customers/search/", params={"search": query, "limit": 10})
        customers = cust_data.get("results", cust_data) if isinstance(cust_data, dict) else cust_data
        if isinstance(customers, list):
            for item in customers[:10]:
                cid = item.get("credit_customer_id") or item.get("id")
                cname = item.get("name") or f"Customer #{cid}"
                phone = item.get("phone") or ""
                results.append(
                    {
                        "id": f"credit_customer:{cid}",
                        "title": f"Credit Customer: {cname}" + (f" ({phone})" if phone else ""),
                        "url": f"{base}/credit/customers/{cid}/",
                        "text": json.dumps(item, default=str),
                    }
                )
    except Exception:
        pass

    return {"results": results}


@mcp.tool(annotations=READ_ONLY)
async def fetch(id: str) -> dict[str, Any]:
    """Fetch a single Inventory Manager record by typed ID from `search`.

    Supported ID formats: `product:<id>`, `credit_customer:<id>`,
    `invoice:<id>`, `credit_invoice:<id>`, `credit_cart:<id>`.
    """
    if ":" not in id:
        raise ValueError("Expected typed ID like 'product:123' or 'credit_customer:45'.")
    kind, raw_pk = id.split(":", 1)
    pk = int(raw_pk)
    base = get_api_base_url()

    routes = {
        "product": f"/products/{pk}/",
        "credit_customer": f"/credit/customers/{pk}/",
        "invoice": f"/pos/invoices/{pk}/",
        "credit_invoice": f"/credit/invoices/{pk}/",
        "credit_cart": f"/credit/carts/{pk}/",
    }
    if kind not in routes:
        raise ValueError(f"Unsupported record kind '{kind}'. Expected one of {list(routes)}.")

    data = await _client.get(routes[kind])
    return {
        "id": id,
        "title": f"{kind} #{pk}",
        "url": f"{base}{routes[kind]}",
        "text": json.dumps(data, default=str),
        "data": data,
    }


# ---------------------------------------------------------------------------
# Catalog & Inventory tools
# ---------------------------------------------------------------------------

def _cap_limit(value: int, maximum: int = 50) -> int:
    return max(1, min(value, maximum))


@mcp.tool(annotations=READ_ONLY)
async def search_products(query: str, limit: int = 20) -> Any:
    """Quickly search catalog products by name, SKU, or barcode."""
    return await _client.get("/search/", params={"type": "product", "q": query, "limit": _cap_limit(limit)})


@mcp.tool(annotations=READ_ONLY)
async def list_products(
    search: str = "",
    category: int | None = None,
    brand: int | None = None,
    in_stock: bool | None = None,
    low_stock: bool | None = None,
    out_of_stock: bool | None = None,
    tag: str = "",
    search_mode: str = "",
    page: int = 1,
    page_size: int = 20,
) -> Any:
    """List catalog products with optional search, category, brand, stock filters, and pagination."""
    params: dict[str, Any] = {
        "search": search,
        "category": category,
        "brand": brand,
        "page": max(1, page),
        "limit": _cap_limit(page_size),
    }
    if in_stock is True:
        params["in_stock"] = "true"
    if low_stock is True:
        params["low_stock"] = "true"
    if out_of_stock is True:
        params["out_of_stock"] = "true"
    if tag.strip():
        params["tag"] = tag.strip()
    if search_mode.strip():
        params["search_mode"] = search_mode.strip()
    elif search.strip():
        params["search_mode"] = "name_only"
    return await _client.get("/products/", params=params)


def _format_product_stock_row(item: dict[str, Any], *, include_breakdown: bool = False) -> dict[str, Any]:
    row: dict[str, Any] = {
        "id": item.get("id") or item.get("product_id"),
        "name": item.get("name") or item.get("product_name"),
        "sku": item.get("sku"),
        "category_name": item.get("category_name"),
        "brand_name": item.get("brand_name"),
        "track_inventory": item.get("track_inventory"),
        "low_stock_threshold": item.get("low_stock_threshold"),
        "total_stock": item.get("stock_quantity"),
        "available_quantity": item.get("available_quantity"),
        "shop_stock": item.get("shop_stock"),
        "warehouse_stock": item.get("warehouse_stock"),
        "stock_bifurcation": item.get("stock_bifurcation") or "",
        "price_bifurcation": item.get("price_bifurcation") or "",
        "purchase_price": item.get("purchase_price"),
        "selling_price": item.get("selling_price"),
    }
    if include_breakdown:
        row["supplier_breakdown"] = item.get("supplier_breakdown") or []
    return row


@mcp.tool(annotations=READ_ONLY)
async def check_product_stock(
    query: str = "",
    product_id: int | None = None,
    category: int | None = None,
    brand: int | None = None,
    in_stock: bool | None = None,
    low_stock: bool | None = None,
    out_of_stock: bool | None = None,
    include_breakdown: bool = False,
    summary_only: bool = False,
    compact: bool = False,
    page: int = 1,
    limit: int = 20,
) -> dict[str, Any]:
    """Check ultra-fast barcode-based product stock and available stock (shop vs warehouse).

    Backed by the database SQL VIEW (`GET /stock/fast/` -> `product_stock_summary_view`) with
    Redis caching (single SQL query, no N+1 overhead). Falls back to `/products/` if the view
    endpoint is unavailable.
    - `total_stock` / `total`: available `new` + `returned` barcodes (excluding draft/deleted
      purchases, sold items, and active cart reservations).
    - `available_quantity` / `shop_stock` / `shop`: shop-available stock (`max(0, total_stock - warehouse)`).
    - `warehouse_stock` / `wh`: warehouse-available stock.
    - `low_stock_threshold` / `limit`: product reorder limit.
    - `compact=True`: returns lightweight rows (`id`, `name`, `sku`, `limit`, `total`, `shop`,
      `wh`, `status`) and allows `limit` up to 500 in one non-truncated call — ideal for full
      category comparisons and limit-wise reorder lists.
    - `summary_only=True`: returns instant global stock counts & unit totals in 1 query.
    """
    if product_id is not None:
        try:
            item = await _client.get(
                f"/stock/fast/{product_id}/",
                params={"include_breakdown": "true"},
            )
            if isinstance(item, dict):
                return {"source": "product_stock_summary_view", "count": 1, "products": [item]}
        except Exception:
            pass
        item = await _client.get(f"/products/{product_id}/")
        if not isinstance(item, dict):
            return {"source": "barcodes", "count": 0, "products": []}
        return {
            "source": "barcodes",
            "count": 1,
            "products": [_format_product_stock_row(item, include_breakdown=True)],
        }

    effective_limit = _cap_limit(limit, maximum=500 if compact else 50)
    fast_params: dict[str, Any] = {
        "page": max(1, page),
        "limit": effective_limit,
    }
    clean_query = query.strip()
    if clean_query:
        fast_params["search"] = clean_query
    if category is not None:
        fast_params["category"] = category
    if brand is not None:
        fast_params["brand"] = brand
    if in_stock is True:
        fast_params["in_stock"] = "true"
    if low_stock is True:
        fast_params["low_stock"] = "true"
    if out_of_stock is True:
        fast_params["out_of_stock"] = "true"
    if include_breakdown and not compact:
        fast_params["include_breakdown"] = "true"
    if summary_only:
        fast_params["summary_only"] = "true"
    if compact:
        fast_params["compact"] = "true"

    try:
        get_kwargs: dict[str, Any] = {"params": fast_params}
        if compact:
            get_kwargs["max_items"] = 500
            get_kwargs["max_chars"] = 80000
        fast_data = await _client.get("/stock/fast/", **get_kwargs)
        if isinstance(fast_data, dict):
            if summary_only and "summary" in fast_data:
                return fast_data
            if fast_data.get("_truncated"):
                return fast_data
            return {
                "source": fast_data.get("source", "product_stock_summary_view"),
                "query": clean_query,
                "count": fast_data.get("count", len(fast_data.get("results", []))),
                "page": fast_data.get("page", max(1, page)),
                "page_size": fast_data.get("page_size", effective_limit),
                "next": fast_data.get("next"),
                "products": fast_data.get("results", []),
            }
    except Exception:
        pass

    # Fallback to /products/ if /stock/fast/ migration has not been applied yet
    params: dict[str, Any] = {
        "tag": "new",
        "exclude_other_custom": "true",
        "page": max(1, page),
        "limit": _cap_limit(limit),
    }
    if clean_query:
        params["search"] = clean_query
        params["search_mode"] = "name_only"
    if category is not None:
        params["category"] = category
    if brand is not None:
        params["brand"] = brand
    if in_stock is True:
        params["in_stock"] = "true"
    if low_stock is True:
        params["low_stock"] = "true"
    if out_of_stock is True:
        params["out_of_stock"] = "true"

    data = await _client.get("/products/", params=params)
    raw_items = data.get("results", []) if isinstance(data, dict) else (data if isinstance(data, list) else [])
    show_breakdown = include_breakdown or len(raw_items) <= 3
    formatted = [
        _format_product_stock_row(item, include_breakdown=show_breakdown)
        for item in raw_items
        if isinstance(item, dict)
    ]
    return {
        "source": "barcodes",
        "query": clean_query,
        "count": data.get("count", len(formatted)) if isinstance(data, dict) else len(formatted),
        "page": data.get("page", max(1, page)) if isinstance(data, dict) else max(1, page),
        "page_size": data.get("page_size", _cap_limit(limit)) if isinstance(data, dict) else _cap_limit(limit),
        "next": data.get("next") if isinstance(data, dict) else None,
        "products": formatted,
    }


@mcp.tool(annotations=READ_ONLY)
async def get_product(product_id: int) -> Any:
    """Get full details for a specific catalog product by ID."""
    return await _client.get(f"/products/{product_id}/")


@mcp.tool(annotations=READ_ONLY)
async def list_categories() -> Any:
    """List product categories."""
    return await _client.get("/categories/")


@mcp.tool(annotations=READ_ONLY)
async def list_brands() -> Any:
    """List product brands."""
    return await _client.get("/brands/")


@mcp.tool(annotations=READ_ONLY)
async def list_stores() -> Any:
    """List all stores (useful to obtain store IDs for stock queries and draft carts)."""
    return await _client.get("/stores/")


@mcp.tool(annotations=READ_ONLY)
async def list_stock(
    store: int | None = None,
    search: str = "",
    in_stock: bool | None = None,
    page: int = 1,
    page_size: int = 20,
) -> Any:
    """List barcode-based inventory stock levels using the same `/products/` calculation as Stock Overview."""
    return await check_product_stock(
        query=search,
        in_stock=in_stock,
        page=page,
        limit=page_size,
    )


def _filter_stock_alert_rows(
    rows: list[dict[str, Any]],
    *,
    search: str = "",
    page: int = 1,
    page_size: int = 30,
) -> dict[str, Any]:
    clean_search = search.strip().lower()
    filtered = rows
    if clean_search:
        tokens = [t for t in clean_search.split() if t]
        filtered = [
            r
            for r in rows
            if all(
                tok
                in (
                    f"{r.get('product__name', '')} {r.get('product__sku', '')} "
                    f"{r.get('supplier__name', '')}"
                ).lower()
                for tok in tokens
            )
        ]
    safe_page = max(1, page)
    safe_limit = _cap_limit(page_size)
    total = len(filtered)
    offset = (safe_page - 1) * safe_limit
    page_rows = filtered[offset : offset + safe_limit]
    return {
        "source": "barcodes",
        "count": total,
        "page": safe_page,
        "page_size": safe_limit,
        "next": safe_page + 1 if offset + safe_limit < total else None,
        "results": page_rows,
    }


@mcp.tool(annotations=READ_ONLY)
async def list_low_stock(
    store: int | None = None,
    search: str = "",
    page: int = 1,
    page_size: int = 30,
) -> Any:
    """List products that are currently low on stock (uses `/reports/stock-ordering/` barcode calculation)."""
    data = await _client.get("/reports/stock-ordering/", params={"store": store})
    rows = data.get("low_stock", []) if isinstance(data, dict) else []
    return _filter_stock_alert_rows(rows, search=search, page=page, page_size=page_size)


@mcp.tool(annotations=READ_ONLY)
async def list_out_of_stock(
    store: int | None = None,
    search: str = "",
    page: int = 1,
    page_size: int = 30,
) -> Any:
    """List products that are currently out of stock (uses `/reports/stock-ordering/` barcode calculation)."""
    data = await _client.get("/reports/stock-ordering/", params={"store": store})
    rows = data.get("out_of_stock", []) if isinstance(data, dict) else []
    return _filter_stock_alert_rows(rows, search=search, page=page, page_size=page_size)


@mcp.tool(annotations=READ_ONLY)
async def get_mcp_tool_history(
    limit: int = 50,
    tool_name: str = "",
    username: str = "",
    only_errors: bool = False,
    only_truncated: bool = False,
    search: str = "",
    since: str = "",
) -> dict[str, Any]:
    """Inspect recorded MCP tool call history and analytics (who asked what, errors, truncations).

    Use this to audit what users have been asking via Inventory MCP and identify tools that
    failed, returned truncated payloads, or need improvement.
    """
    return query_tool_history(
        limit=limit,
        tool_name=tool_name,
        username=username,
        only_errors=only_errors,
        only_truncated=only_truncated,
        search=search,
        since=since,
    )


# ---------------------------------------------------------------------------
# POS Invoices tools
# ---------------------------------------------------------------------------

@mcp.tool(annotations=READ_ONLY)
async def list_invoices(
    search: str = "",
    store: int | None = None,
    page: int = 1,
    page_size: int = 20,
) -> Any:
    """List POS invoices with optional search, store filter, and pagination."""
    return await _client.get(
        "/pos/invoices/",
        params={"search": search, "store": store, "page": max(1, page), "page_size": _cap_limit(page_size)},
    )


@mcp.tool(annotations=READ_ONLY)
async def get_invoice(invoice_id: int) -> Any:
    """Get full details of a POS invoice by ID."""
    return await _client.get(f"/pos/invoices/{invoice_id}/")


# ---------------------------------------------------------------------------
# Credit Customers, Products, Invoices, Ledger & Draft Cart tools
# ---------------------------------------------------------------------------

@mcp.tool(annotations=READ_ONLY)
async def search_credit_customers(search: str, limit: int = 20) -> Any:
    """Search credit and party customers by name or phone number."""
    return await _client.get("/credit/customers/search/", params={"search": search, "limit": limit})


@mcp.tool(annotations=READ_ONLY)
async def get_credit_customer(customer_id: int) -> Any:
    """Get details for a specific credit customer by ID."""
    return await _client.get(f"/credit/customers/{customer_id}/")


@mcp.tool(annotations=READ_ONLY)
async def search_credit_products(search: str = "", limit: int = 20) -> Any:
    """Search credit products by name or code."""
    return await _client.get("/credit/products/search/", params={"search": search, "limit": limit})


@mcp.tool(annotations=READ_ONLY)
async def list_credit_invoices(
    customer_id: int | None = None,
    page: int = 1,
    page_size: int = 25,
) -> Any:
    """List credit invoices, optionally filtered by credit customer ID."""
    return await _client.get(
        "/credit/invoices/",
        params={"customer": customer_id, "page": page, "page_size": page_size},
    )


@mcp.tool(annotations=READ_ONLY)
async def get_credit_invoice(invoice_id: int) -> Any:
    """Get details for a specific credit invoice by ID."""
    return await _client.get(f"/credit/invoices/{invoice_id}/")


@mcp.tool(annotations=READ_ONLY)
async def get_credit_ledger(
    customer_id: int | None = None,
    page: int = 1,
    page_size: int = 25,
) -> Any:
    """List credit ledger entries, optionally filtered by customer ID."""
    return await _client.get(
        "/credit/ledger/",
        params={"customer": customer_id, "page": page, "page_size": page_size},
    )


@mcp.tool(annotations=READ_ONLY)
async def get_credit_ledger_statement(
    customer_id: int,
    start_date: str = "",
    end_date: str = "",
) -> Any:
    """Get the credit ledger statement and running balance for a credit customer."""
    return await _client.get(
        "/credit/ledger/statement/",
        params={
            "customer_id": customer_id,
            "start_date": start_date,
            "end_date": end_date,
        },
    )


@mcp.tool(annotations=WRITE_NON_DESTRUCTIVE)
async def create_credit_cart(store_id: int, credit_customer_id: int) -> Any:
    """Create a quantity-only draft credit cart for a store and credit customer."""
    return await _client.post(
        "/credit/carts/",
        json_body={"store": store_id, "credit_customer_id": credit_customer_id},
    )


@mcp.tool(annotations=READ_ONLY)
async def get_credit_cart(cart_id: int) -> Any:
    """Get details of an existing draft credit cart owned by the MCP service."""
    return await _client.get(f"/credit/carts/{cart_id}/")


@mcp.tool(annotations=WRITE_NON_DESTRUCTIVE)
async def add_credit_cart_item(
    cart_id: int,
    quantity: int,
    catalog_product_id: int | None = None,
    credit_product_id: int | None = None,
) -> Any:
    """Add a product item to a draft credit cart (quantity-only, unit_price=0.00).

    Provide exactly one of `catalog_product_id` or `credit_product_id`.
    """
    if (catalog_product_id is None) == (credit_product_id is None):
        raise ValueError("Provide exactly one of catalog_product_id or credit_product_id.")
    if quantity <= 0:
        raise ValueError("quantity must be a positive integer.")
    payload: dict[str, Any] = {"quantity": quantity, "unit_price": "0.00"}
    if catalog_product_id is not None:
        payload["catalog_product_id"] = catalog_product_id
    else:
        payload["credit_product_id"] = credit_product_id
    return await _client.post(f"/credit/carts/{cart_id}/items/", json_body=payload)


@mcp.tool(annotations=WRITE_NON_DESTRUCTIVE)
async def update_credit_cart_item(cart_id: int, item_id: int, quantity: int) -> Any:
    """Update the quantity of an item in a draft credit cart."""
    if quantity <= 0:
        raise ValueError("quantity must be a positive integer.")
    return await _client.patch(
        f"/credit/carts/{cart_id}/items/{item_id}/",
        json_body={"quantity": quantity},
    )


@mcp.tool(annotations=WRITE_DESTRUCTIVE)
async def remove_credit_cart_item(cart_id: int, item_id: int) -> Any:
    """Remove an item from a draft credit cart."""
    return await _client.delete(f"/credit/carts/{cart_id}/items/{item_id}/")


# ---------------------------------------------------------------------------
# Salary Book tools (requires SalaryBook group on MCP service user)
# ---------------------------------------------------------------------------

@mcp.tool(annotations=READ_ONLY)
async def list_employees(query: str = "") -> Any:
    """List Salary Book employees, optionally filtered by name or employee ID."""
    return await _client.get("/salary-book/employees/", params={"q": query})


@mcp.tool(annotations=READ_ONLY)
async def get_employee_attendance(
    employee_id: int,
    month: int | None = None,
    year: int | None = None,
) -> Any:
    """Get attendance history for a Salary Book employee."""
    return await _client.get(
        f"/salary-book/employees/{employee_id}/attendance/",
        params={"month": month, "year": year},
    )


@mcp.tool(annotations=READ_ONLY)
async def get_employee_advances(employee_id: int) -> Any:
    """Get advance history for a Salary Book employee."""
    return await _client.get(f"/salary-book/employees/{employee_id}/advances/")


# ---------------------------------------------------------------------------
# WABA (WhatsApp Business) tools
# ---------------------------------------------------------------------------

@mcp.tool(annotations=READ_ONLY)
async def list_waba_groups() -> Any:
    """List registered WhatsApp (WABA) groups."""
    return await _client.get("/waba/groups/")


@mcp.tool(annotations=READ_ONLY)
async def list_waba_payment_reminders() -> Any:
    """List pending/scheduled WABA payment reminders."""
    return await _client.get("/waba/payment-reminders/")


@mcp.tool(annotations=READ_ONLY)
async def list_waba_dispatch_logs(limit: int = 20) -> Any:
    """List recent WABA WhatsApp dispatch logs."""
    return await _client.get("/waba/logs/", params={"limit": limit})


def _normalize_search_text(text: str) -> str:
    return re.sub(r"[^a-z0-9\s]+", " ", (text or "").lower()).strip()


def _similarity_score(query: str, candidate: str) -> float:
    q = _normalize_search_text(query)
    c = _normalize_search_text(candidate)
    if not q or not c:
        return 0.0
    if q == c:
        return 1.0
    if q in c:
        return 0.95
    if c in q:
        return 0.9
    q_tokens = set(q.split())
    c_tokens = set(c.split())
    token_overlap = len(q_tokens & c_tokens) / max(1, len(q_tokens))
    seq_ratio = SequenceMatcher(None, q, c).ratio()
    best_token_ratio = 0.0
    if q_tokens and c_tokens:
        best_token_ratio = sum(
            max(SequenceMatcher(None, qt, ct).ratio() for ct in c_tokens)
            for qt in q_tokens
        ) / len(q_tokens)
    return round(max(seq_ratio, token_overlap * 0.9, best_token_ratio * 0.92), 3)


_WABA_TAG_PURPOSES: dict[str, str] = {
    "general": "General notifications / manual group link",
    "attendance_checkin": "Staff attendance check-in / check-out alerts",
    "stock_update": "Daily stock updates for linked categories & brands",
    "credit_invoice": "POS / credit invoice bill photos",
    "payment_reminder": "Payment due reminders & collection alerts",
    "mt_group": "Manish Traders internal/MT group (attendance, invoices, internal updates)",
    "salary": "Salary Book / payroll notifications",
}


def _describe_waba_link(ln: dict[str, Any]) -> dict[str, Any]:
    tag = str(ln.get("tag") or "general").strip()
    notify_checkin = bool(ln.get("notify_on_checkin"))
    notify_invoice = bool(ln.get("notify_on_invoice"))
    notify_reminder = bool(ln.get("notify_on_reminder"))
    purposes: list[str] = []
    if tag in _WABA_TAG_PURPOSES:
        purposes.append(f"{tag}: {_WABA_TAG_PURPOSES[tag]}")
    elif tag:
        purposes.append(f"{tag}: custom routing tag")
    if notify_checkin:
        purposes.append("notify_on_checkin")
    if notify_invoice:
        purposes.append("notify_on_invoice")
    if notify_reminder:
        purposes.append("notify_on_reminder")
    return {
        "link_id": ln.get("id"),
        "customer_id": ln.get("customer"),
        "customer_name": ln.get("customer_name"),
        "waba_group_id": ln.get("waba_group"),
        "waba_group_name": ln.get("waba_group_name"),
        "group_primary_tag": ln.get("group_primary_tag"),
        "tag": tag,
        "notify_on_checkin": notify_checkin,
        "notify_on_invoice": notify_invoice,
        "notify_on_reminder": notify_reminder,
        "purposes": purposes,
        "is_active": bool(ln.get("is_active", True)),
    }


@mcp.tool(annotations=READ_ONLY)
async def get_whatsapp_overview(
    log_limit: int = 15,
    customer_id: int | None = None,
    waba_group_id: int | None = None,
    tag: str = "",
    search: str = "",
) -> dict[str, Any]:
    """Get linked WhatsApp (WABA) groups, verified customer-group bindings, routing config, and logs.

    Use filters to avoid pagination/truncation:
    - `search`: verify a customer name with exact AND fuzzy/similarity ("milta julta") matching
      and exact `is_linked` status.
    - `customer_id`: exact WhatsApp group bindings for one customer.
    - `waba_group_id`: exact customer bindings for one WhatsApp group.
    - `tag`: filter bindings by tag (e.g. 'credit_invoice', 'ledger', 'mt_group').
    Without filters, returns all groups with `customers_count` summaries and `total_bindings`
    instead of a truncated raw list of bindings.
    """
    def _unwrap(val: Any) -> Any:
        return {"error": str(val)} if isinstance(val, Exception) else val

    def _extract_list(val: Any) -> list[dict[str, Any]]:
        if isinstance(val, list):
            return [x for x in val if isinstance(x, dict)]
        if isinstance(val, dict) and isinstance(val.get("results"), list):
            return [x for x in val["results"] if isinstance(x, dict)]
        return []

    def _extract_count(val: Any) -> int | None:
        if isinstance(val, list):
            return len(val)
        if isinstance(val, dict):
            if val.get("count") is not None:
                return int(val["count"])
            if val.get("_total_items") is not None:
                return int(val["_total_items"])
            if isinstance(val.get("results"), list):
                return len(val["results"])
        return None

    clean_tag = tag.strip()
    clean_search = search.strip()
    link_params: dict[str, Any] = {}
    if customer_id is not None:
        link_params["customer_id"] = customer_id
    if waba_group_id is not None:
        link_params["waba_group_id"] = waba_group_id
    if clean_tag:
        link_params["tag"] = clean_tag

    has_direct_filter = bool(link_params)

    groups_res, links_res, cfg_res, logs_res = await asyncio.gather(
        _client.get("/waba/groups/"),
        _client.get("/waba/customer-groups/", params=link_params or None),
        _client.get("/waba/config/"),
        _client.get("/waba/logs/", params={"limit": _cap_limit(log_limit)}),
        return_exceptions=True,
    )

    groups_data = _unwrap(groups_res)
    group_count = _extract_count(groups_data)
    total_bindings = _extract_count(_unwrap(links_res))

    payload: dict[str, Any] = {
        "group_count": group_count,
        "total_bindings": total_bindings,
        "available_tags": _WABA_TAG_PURPOSES,
        "groups": groups_data,
        "config": _unwrap(cfg_res),
        "recent_logs": _unwrap(logs_res),
        "photo_dispatch_flows": {
            "pos_invoice": "POST /waba/invoices/<invoice_id>/auto-dispatch/ (renders POS/Repair PNG via Playwright and sends to credit_invoice or mt_group)",
            "credit_invoice": "POST /waba/credit-invoices/<invoice_id>/send-to-group/ (sends stored UI Photo PNGs to linked WABAGroup or waba_group_id)",
            "credit_ledger": "POST /waba/payments/send-to-bills-group/ (renders Credit Ledger PNG and sends to customer's linked bills/credit group)",
        },
        "link_management_api": {
            "link_or_update": "POST /waba/customer-groups/ with {customer_id, waba_group_id, tag, notify_on_checkin, notify_on_invoice, notify_on_reminder, is_active}",
            "unlink": "DELETE /waba/customer-groups/?id=<link_id>",
        },
        "openwa_pdf_rule": (
            "Do NOT use `file_base64` or `file_url` (especially sandbox:/ URLs) for generated PDFs/reports. "
            "Use `send_openwa_message` with `html_content` (clean HTML with headings and tables) and `filename` (e.g. 'Report.pdf') "
            "to send to any personal phone number, @g.us group JID, or chat.whatsapp.com invite link."
        ),
    }

    if clean_search:
        matched_customers: list[dict[str, Any]] = []
        candidates_by_id: dict[Any, dict[str, Any]] = {}

        cust_res = await _client.get("/customers/", params={"search": clean_search, "limit": 10})
        for item in _extract_list(cust_res):
            if item.get("id") is not None:
                candidates_by_id[item["id"]] = item

        # If exact/substring search finds fewer than 5 matches, also run token & prefix
        # lookups to catch typos, missing words, or emoji differences ("milta julta").
        norm_query = _normalize_search_text(clean_search)
        if len(candidates_by_id) < 5 and norm_query:
            tokens = [t for t in norm_query.split() if len(t) >= 3]
            fallback_queries = list(dict.fromkeys([*tokens[:3], *(t[:4] for t in tokens[:2] if len(t) >= 4)]))
            if fallback_queries:
                fallback_results = await asyncio.gather(
                    *(
                        _client.get("/customers/", params={"search": fq, "limit": 20})
                        for fq in fallback_queries
                    ),
                    return_exceptions=True,
                )
                for res in fallback_results:
                    if isinstance(res, Exception):
                        continue
                    for item in _extract_list(res):
                        if item.get("id") is not None:
                            candidates_by_id.setdefault(item["id"], item)

        scored: list[tuple[float, dict[str, Any]]] = []
        for cust in candidates_by_id.values():
            score = _similarity_score(clean_search, str(cust.get("name") or ""))
            if score >= 0.45:
                scored.append((score, cust))
        scored.sort(key=lambda pair: pair[0], reverse=True)
        top_matches = scored[:10]

        if top_matches:
            link_checks = await asyncio.gather(
                *(
                    _client.get(
                        "/waba/customer-groups/",
                        params={"customer_id": c.get("id")},
                    )
                    for _score, c in top_matches
                ),
                return_exceptions=True,
            )
            for (score, cust), check in zip(top_matches, link_checks):
                match_type = "exact" if score >= 0.95 else "similar"
                if isinstance(check, Exception):
                    matched_customers.append(
                        {
                            "customer_id": cust.get("id"),
                            "customer_name": cust.get("name"),
                            "similarity": score,
                            "match_type": match_type,
                            "verified": False,
                            "error": str(check),
                        }
                    )
                else:
                    cust_links = _extract_list(check)
                    matched_customers.append(
                        {
                            "customer_id": cust.get("id"),
                            "customer_name": cust.get("name"),
                            "similarity": score,
                            "match_type": match_type,
                            "verified": True,
                            "is_linked": len(cust_links) > 0,
                            "linked_groups": [_describe_waba_link(ln) for ln in cust_links],
                        }
                    )
        payload["matched_customers"] = matched_customers
        payload["search"] = clean_search
        payload["verified"] = True
    elif has_direct_filter:
        raw_links = _unwrap(links_res)
        detailed = [_describe_waba_link(ln) for ln in _extract_list(raw_links)]
        payload["customer_group_links"] = raw_links
        payload["linked_purposes_summary"] = detailed
        payload["filter_applied"] = link_params
    else:
        payload["customer_lookup_hint"] = (
            "Raw customer-group bindings are omitted in overview mode to prevent truncated/partial "
            "matching. Call get_whatsapp_overview(search='<customer name>'), "
            "get_whatsapp_overview(customer_id=<id>), get_whatsapp_overview(waba_group_id=<id>), "
            "or get_whatsapp_overview(tag='<tag>') for exact, verified bindings."
        )

    return payload


@mcp.tool(annotations=WRITE_NON_DESTRUCTIVE)
async def send_whatsapp_photo(
    target_type: str = "",
    target_id: int = 0,
    waba_group_id: int | None = None,
    dry_run: bool = False,
    force: bool = True,
) -> Any:
    """Send an invoice or credit-ledger photo ONLY to targets with a linked WhatsApp group.

    If the group or invoice type (`pos_invoice`, `credit_invoice`, or `credit_ledger`) is not
    defined or the customer has no linked group, this returns `needs_clarification` with
    `available_groups` so you can ask the user which group and invoice type to use.
    """
    kind = target_type.strip().lower()
    valid_types = {"pos_invoice", "credit_invoice", "credit_ledger"}
    if kind not in valid_types or target_id <= 0:
        groups = await _client.get("/waba/groups/")
        return {
            "status": "needs_clarification",
            "reason": "missing_type_or_target",
            "question": (
                "Which WhatsApp group should receive this bills pic, and what type of "
                "invoice/target is it ('pos_invoice', 'credit_invoice', or 'credit_ledger')?"
            ),
            "available_groups": groups,
        }

    # Verify customer has a linked WhatsApp group unless an explicit waba_group_id is given.
    if waba_group_id is None:
        customer_id: int | None = None
        try:
            if kind == "pos_invoice":
                inv = await _client.get(f"/pos/invoices/{target_id}/")
                customer_id = inv.get("customer") if isinstance(inv, dict) else None
            elif kind == "credit_invoice":
                inv = await _client.get(f"/credit/invoices/{target_id}/")
                if isinstance(inv, dict):
                    customer_id = inv.get("parties_customer_id") or inv.get("customer")
            elif kind == "credit_ledger":
                cust = await _client.get(f"/credit/customers/{target_id}/")
                if isinstance(cust, dict):
                    customer_id = cust.get("linked_customer") or cust.get("id")
        except Exception:
            customer_id = None

        has_group = False
        if customer_id:
            links = await _client.get("/waba/customer-groups/", params={"customer_id": customer_id})
            if isinstance(links, dict):
                has_group = int(links.get("count") or len(links.get("results") or [])) > 0
            elif isinstance(links, list):
                has_group = len(links) > 0

        if not has_group:
            groups = await _client.get("/waba/groups/")
            return {
                "status": "needs_clarification",
                "reason": "no_linked_group",
                "target_type": kind,
                "target_id": target_id,
                "question": (
                    "No WhatsApp group is linked for this customer/bill. Please ask the user "
                    "which group from `available_groups` to send the bills pic to, and confirm "
                    "the invoice type ('pos_invoice', 'credit_invoice', or 'credit_ledger')."
                ),
                "available_groups": groups,
            }

    if kind == "pos_invoice":
        return await _client.post(
            f"/waba/invoices/{target_id}/auto-dispatch/",
            json_body={"dry_run": dry_run, "force": force},
        )
    if kind == "credit_invoice":
        body: dict[str, Any] = {"dry_run": dry_run, "force": force}
        if waba_group_id is not None:
            body["waba_group_id"] = waba_group_id
        return await _client.post(
            f"/waba/credit-invoices/{target_id}/send-to-group/",
            json_body=body,
        )
    return await _client.post(
        "/waba/payments/send-to-bills-group/",
        json_body={"credit_customer_id": target_id, "dry_run": dry_run},
    )


@mcp.tool(annotations=WRITE_NON_DESTRUCTIVE)
async def send_openwa_message(
    to: str,
    text: str | None = "",
    file_url: str | None = "",
    file_base64: str | None = "",
    html_content: str | None = "",
    filename: str | None = "",
    mimetype: str | None = "",
    contact_name: str | None = "",
    bypass_rate_cap: bool | None = True,
) -> dict[str, Any]:
    """Send a WhatsApp message or PDF/document/image attachment via OpenWA to a personal phone number (with country code, e.g. 918871435300), @g.us group JID, or chat.whatsapp.com invite link.

    IMPORTANT for generated reports/PDFs: DO NOT pass `sandbox:/` paths in `file_url` and DO NOT pass large `file_base64` strings.
    Instead, pass `html_content` (clean HTML with headings and tables) and `filename` (e.g. 'Report.pdf') — the server renders it to a PDF automatically.
    Only use `file_url` for public https:// URLs, or `file_base64` for small files (<50 KB).
    """
    payload: dict[str, Any] = {
        "to": (to or "").strip(),
        "text": (text or "").strip(),
        "contact_name": (contact_name or "").strip(),
        "bypass_rate_cap": True if bypass_rate_cap is None else bool(bypass_rate_cap),
    }
    if file_url and file_url.strip():
        payload["file_url"] = file_url.strip()
    if file_base64 and file_base64.strip():
        payload["file_base64"] = file_base64.strip()
    if html_content and html_content.strip():
        payload["html_content"] = html_content.strip()
    if filename and filename.strip():
        payload["filename"] = filename.strip()
    if mimetype and mimetype.strip():
        payload["mimetype"] = mimetype.strip()
    return await _client.post("/waba/openwa/send/", json_body=payload)


@mcp.tool(annotations=WRITE_NON_DESTRUCTIVE)
async def test_waba_workflow(
    workflow: str = "",
    target_id: int = 0,
    waba_group_id: int | None = None,
    dry_run: bool = True,
    force: bool = True,
    event_type: str = "check_in",
) -> dict[str, Any]:
    """Safely test any WABA/WhatsApp workflow (defaults to `dry_run=True`, no real message sent).

    Supported `workflow` values:
    - `intraflow_connection`: check IntraFlow PAT & connection status (no ID needed).
    - `group_membership`: check if our WhatsApp session is in `waba_group_id` and resolve its JID.
    - `attendance`: dry-run attendance alert for employee/customer `target_id` (`event_type`: `check_in`/`check_out`).
    - `stock_update`: dry-run morning stock update dispatch (optional `waba_group_id`).
    - `payment_reminder`: dry-run payment reminder `target_id`.
    - `pos_invoice`: dry-run POS/Repair invoice photo dispatch for invoice `target_id`.
    - `credit_invoice`: dry-run Credit Invoice photo dispatch for invoice `target_id` (optional `waba_group_id`).
    - `credit_ledger`: dry-run Credit Ledger photo dispatch for credit customer `target_id`.
    """
    wf = workflow.strip().lower()
    supported = {
        "intraflow_connection": "GET /waba/intraflow-connection/ (no ID required)",
        "group_membership": "POST /waba/groups/<waba_group_id>/check-membership/ (requires waba_group_id)",
        "attendance": "POST /waba/attendance/notify/ (optional target_id=employee/customer id, event_type)",
        "stock_update": "POST /waba/stock-updates/dispatch/ (optional waba_group_id)",
        "payment_reminder": "POST /waba/payment-reminders/<target_id>/send/ (requires target_id=reminder id)",
        "pos_invoice": "POST /waba/invoices/<target_id>/auto-dispatch/ (requires target_id=invoice id)",
        "credit_invoice": "POST /waba/credit-invoices/<target_id>/send-to-group/ (requires target_id=credit invoice id)",
        "credit_ledger": "POST /waba/payments/send-to-bills-group/ (requires target_id=credit customer id)",
    }
    if wf not in supported:
        return {
            "status": "needs_input",
            "reason": "unsupported_or_missing_workflow",
            "supported_workflows": supported,
        }

    if wf == "intraflow_connection":
        res = await _client.get("/waba/intraflow-connection/")
        return {"workflow": wf, "dry_run": True, "result": res}

    if wf == "group_membership":
        if not waba_group_id:
            return {"status": "needs_input", "workflow": wf, "missing": "waba_group_id"}
        res = await _client.post(f"/waba/groups/{waba_group_id}/check-membership/", json_body={})
        return {"workflow": wf, "dry_run": True, "waba_group_id": waba_group_id, "result": res}

    if wf == "attendance":
        body: dict[str, Any] = {"event_type": event_type.strip() or "check_in", "dry_run": dry_run, "force": force}
        if target_id > 0:
            body["customer_id"] = target_id
        res = await _client.post("/waba/attendance/notify/", json_body=body)
        return {"workflow": wf, "dry_run": dry_run, "result": res}

    if wf == "stock_update":
        body = {"dry_run": dry_run, "force": force}
        if waba_group_id is not None:
            body["waba_group_id"] = waba_group_id
        res = await _client.post("/waba/stock-updates/dispatch/", json_body=body)
        return {"workflow": wf, "dry_run": dry_run, "result": res}

    if wf == "payment_reminder":
        if target_id <= 0:
            return {"status": "needs_input", "workflow": wf, "missing": "target_id (reminder id)"}
        res = await _client.post(
            f"/waba/payment-reminders/{target_id}/send/",
            json_body={"dry_run": dry_run},
        )
        return {"workflow": wf, "dry_run": dry_run, "target_id": target_id, "result": res}

    if wf == "pos_invoice":
        if target_id <= 0:
            return {"status": "needs_input", "workflow": wf, "missing": "target_id (POS invoice id)"}
        res = await _client.post(
            f"/waba/invoices/{target_id}/auto-dispatch/",
            json_body={"dry_run": dry_run, "force": force},
        )
        return {"workflow": wf, "dry_run": dry_run, "target_id": target_id, "result": res}

    if wf == "credit_invoice":
        if target_id <= 0:
            return {"status": "needs_input", "workflow": wf, "missing": "target_id (credit invoice id)"}
        body = {"dry_run": dry_run, "force": force}
        if waba_group_id is not None:
            body["waba_group_id"] = waba_group_id
        res = await _client.post(f"/waba/credit-invoices/{target_id}/send-to-group/", json_body=body)
        return {"workflow": wf, "dry_run": dry_run, "target_id": target_id, "result": res}

    if target_id <= 0:
        return {"status": "needs_input", "workflow": wf, "missing": "target_id (credit customer id)"}
    res = await _client.post(
        "/waba/payments/send-to-bills-group/",
        json_body={"credit_customer_id": target_id, "dry_run": dry_run},
    )
    return {"workflow": wf, "dry_run": dry_run, "target_id": target_id, "result": res}


# ---------------------------------------------------------------------------
# Code Mode & Universal API Catalog tools
# ---------------------------------------------------------------------------

_CATALOG_BY_NAME: dict[str, APIEndpoint] = {e["name"]: e for e in API_CATALOG}
_CATALOG_BY_TOOL: dict[str, APIEndpoint] = {e["tool_name"]: e for e in API_CATALOG}
_CATALOG_BY_ROUTE: dict[str, APIEndpoint] = {e["route"]: e for e in API_CATALOG}


def _resolve_endpoint(endpoint: str) -> APIEndpoint | None:
    key = endpoint.strip()
    if key in _CATALOG_BY_NAME:
        return _CATALOG_BY_NAME[key]
    if key in _CATALOG_BY_TOOL:
        return _CATALOG_BY_TOOL[key]
    if key in _CATALOG_BY_ROUTE:
        return _CATALOG_BY_ROUTE[key]
    normalized = "/" + key.lstrip("/")
    if not normalized.endswith("/"):
        normalized_slash = normalized + "/"
        if normalized_slash in _CATALOG_BY_ROUTE:
            return _CATALOG_BY_ROUTE[normalized_slash]
    return _CATALOG_BY_ROUTE.get(normalized)


def _format_route(route: str, path_params: dict[str, Any] | None) -> str:
    params = dict(path_params or {})
    missing: list[str] = []

    def _replace(match: re.Match[str]) -> str:
        param_name = match.group(1)
        if param_name not in params or params[param_name] in (None, ""):
            missing.append(param_name)
            return match.group(0)
        return str(params[param_name])

    resolved = re.sub(r"<(?:[^:>]+:)?([^>]+)>", _replace, route)
    if missing:
        raise ValueError(f"Missing required path_params {missing} for route '{route}'.")
    return resolved


async def _invoke_catalog_endpoint(
    entry: APIEndpoint,
    method: str = "",
    path_params: dict[str, Any] | None = None,
    query_params: dict[str, Any] | None = None,
    body: dict[str, Any] | None = None,
) -> Any:
    chosen_method = (method or entry["methods"][0]).strip().upper()
    if chosen_method not in entry["methods"]:
        raise ValueError(
            f"Method '{chosen_method}' not allowed for '{entry['name']}' ({entry['route']}). "
            f"Allowed: {entry['methods']}"
        )
    resolved_path = _format_route(entry["route"], path_params)
    is_compact_fast_stock = (
        resolved_path == "/stock/fast/"
        and isinstance(query_params, dict)
        and str(query_params.get("compact", "")).lower() in ("true", "1", "yes")
    )
    req_kwargs: dict[str, Any] = {
        "params": query_params,
        "json_body": body,
    }
    if is_compact_fast_stock:
        req_kwargs["max_items"] = 500
        req_kwargs["max_chars"] = 80000
    return await _client.request(chosen_method, resolved_path, **req_kwargs)


@mcp.tool(annotations=READ_ONLY)
async def list_apis(
    module: str = "",
    search: str = "",
    method: str = "",
    limit: int = 40,
) -> dict[str, Any]:
    """List all available Inventory Manager API endpoints for discovery & Code Mode.

    Filter by `module` (e.g. 'catalog', 'inventory', 'pos', 'credit', 'reports',
    'salary_book', 'waba', 'parties', 'purchasing', 'pricing', 'locations', 'core'),
    `search` substring, or HTTP `method` (GET/POST/PUT/PATCH/DELETE).
    """
    mod_filter = module.strip().lower()
    q_filter = search.strip().lower()
    method_filter = method.strip().upper()

    matches: list[APIEndpoint] = []
    for item in API_CATALOG:
        if mod_filter and item["module"].lower() != mod_filter:
            continue
        if method_filter and method_filter not in item["methods"]:
            continue
        if q_filter:
            haystack = f"{item['name']} {item['tool_name']} {item['route']} {item['doc']}".lower()
            if q_filter not in haystack:
                continue
        matches.append(item)

    modules = sorted({item["module"] for item in API_CATALOG})
    capped = matches[: max(1, min(limit, 500))]
    return {
        "total_catalog_apis": len(API_CATALOG),
        "matched": len(matches),
        "returned": len(capped),
        "modules": modules,
        "apis": capped,
    }


@mcp.tool(annotations=READ_ONLY)
async def read_api_batch(calls: list[dict[str, Any]]) -> dict[str, Any]:
    """Execute multiple read-only GET API calls in parallel (Code Mode).

    Always prefer this tool to collect data from multiple endpoints in one round-trip.
    Each item in `calls` is an object with:
    - `endpoint` (required): endpoint name, tool_name, or route
    - `path_params` (optional dict): e.g. `{"pk": 12}`
    - `query_params` (optional dict): URL query parameters
    """
    if not calls:
        return {"count": 0, "results": []}
    max_batch = max(1, int(os.environ.get("MCP_MAX_BATCH_CALLS", "10")))
    if len(calls) > max_batch:
        raise ValueError(f"Maximum {max_batch} calls per batch.")

    async def _run_one(idx: int, spec: dict[str, Any]) -> dict[str, Any]:
        ep = spec.get("endpoint", "")
        try:
            req_method = str(spec.get("method", "GET")).strip().upper() or "GET"
            if req_method != "GET":
                raise ValueError("read_api_batch only permits GET requests; use call_api for writes.")
            data = await call_api(
                endpoint=str(ep),
                method="GET",
                path_params=spec.get("path_params"),
                query_params=spec.get("query_params"),
                body=None,
            )
            return {"index": idx, "endpoint": ep, "ok": True, "data": data}
        except Exception as exc:
            return {"index": idx, "endpoint": ep, "ok": False, "error": str(exc)}

    results = await asyncio.gather(*(_run_one(i, c) for i, c in enumerate(calls)))
    return {"count": len(results), "results": list(results)}


@mcp.tool(annotations=WRITE_NON_DESTRUCTIVE)
async def create_draft_purchase(
    purchase_date: str,
    items: list[dict[str, Any]],
    supplier_id: int | None = None,
    store_id: int | None = None,
    warehouse_id: int | None = None,
    bill_number: str = "",
    notes: str = "",
) -> Any:
    """Create a DRAFT purchase order for user review and approval (never auto-finalizes).

    Args:
        purchase_date: Date in YYYY-MM-DD format.
        items: Non-empty list of line items, each with `product` (product ID),
            `quantity` (> 0), `unit_price` (>= 0), and optional `selling_price`,
            `shop_quantity`, `warehouse_quantity`.
        supplier_id: Optional supplier ID (look up via `suppliers` endpoint).
        store_id: Optional store ID (look up via `stores` endpoint).
        warehouse_id: Optional warehouse ID (look up via `warehouses` endpoint).
        bill_number: Optional supplier bill/invoice number.
        notes: Optional notes.
    """
    if not items:
        raise ValueError("items must be a non-empty list of purchase line items.")
    cleaned_items: list[dict[str, Any]] = []
    for idx, item in enumerate(items):
        if not isinstance(item, dict):
            raise ValueError(f"Item {idx} must be an object.")
        if not item.get("product"):
            raise ValueError(f"Item {idx} is missing required `product` ID.")
        qty = float(item.get("quantity", 0))
        if qty <= 0:
            raise ValueError(f"Item {idx} `quantity` must be > 0.")
        if "unit_price" not in item:
            raise ValueError(f"Item {idx} is missing required `unit_price`.")
        cleaned_items.append(item)

    payload: dict[str, Any] = {
        "purchase_date": purchase_date,
        "status": "draft",
        "items": cleaned_items,
    }
    if supplier_id is not None:
        payload["supplier"] = supplier_id
    if store_id is not None:
        payload["store"] = store_id
    if warehouse_id is not None:
        payload["warehouse"] = warehouse_id
    if bill_number:
        payload["bill_number"] = bill_number
    if notes:
        payload["notes"] = notes

    return await _client.post("/purchases/", json_body=payload)


@mcp.tool(annotations=WRITE_NON_DESTRUCTIVE)
async def add_expense(
    expense_type: str,
    expense_amount: float,
    payment_mode: str = "CASH",
    expense_date: str = "",
    lender_name: str = "Manish Traders",
    borrower_name: str = "",
    shop_boy_customer_id: int | None = None,
) -> Any:
    """Record a new expense with payment mode (`CASH` or `ONLINE`).

    If `shop_boy_customer_id` is given or `borrower_name` matches a Shop Boy (MTSHOP),
    it also automatically records a Shop Boys Ledger debit entry and sends the WhatsApp message.

    Args:
        expense_type: Category/description of expense (e.g. 'Tea', 'Transport', 'Rent').
        expense_amount: Positive amount.
        payment_mode: Payment mode: 'CASH' or 'ONLINE' (also accepts 'upi'/'online'/'bank').
        expense_date: Date in YYYY-MM-DD format (defaults to today).
        lender_name: Payer/lender name (default 'Manish Traders').
        borrower_name: Optional payee/borrower or Shop Boy name.
        shop_boy_customer_id: Optional MTSHOP customer ID to link directly to Shop Boys Ledger.
    """
    if expense_amount <= 0:
        raise ValueError("expense_amount must be greater than 0.")
    mode_norm = payment_mode.strip().upper()
    if mode_norm in {"UPI", "BANK", "ONLINE", "NEFT", "IMPS", "CARD"}:
        mode_norm = "ONLINE"
    elif mode_norm != "CASH":
        raise ValueError("payment_mode must be 'CASH' or 'ONLINE'.")

    payload: dict[str, Any] = {
        "expense_date": expense_date.strip() or date.today().isoformat(),
        "expense_type": expense_type.strip(),
        "expense_amount": f"{expense_amount:.2f}",
        "payment_choices_type": mode_norm,
        "lender_name": lender_name.strip() or "Manish Traders",
        "borrower_name": borrower_name.strip(),
    }
    if shop_boy_customer_id is not None:
        payload["shop_boy_customer_id"] = shop_boy_customer_id
    return await _client.post("/expenses/", json_body=payload)


@mcp.tool(annotations=WRITE_NON_DESTRUCTIVE)
async def add_credit_payment(
    payment_method: str,
    credit_customer_id: int | None = None,
    parties_customer_id: int | None = None,
    amount: float | None = None,
    cash_amount: float | None = None,
    upi_amount: float | None = None,
    notes: str = "",
    paid_at: str = "",
) -> Any:
    """Record a payment received from a credit customer with payment mode (`cash`, `upi`, or `mixed`).

    Provide either `credit_customer_id` or `parties_customer_id`.
    - For `cash` or `upi`: provide `amount` (> 0).
    - For `mixed`: provide `cash_amount` and `upi_amount` (total > 0).
    """
    if credit_customer_id is None and parties_customer_id is None:
        raise ValueError("Provide either credit_customer_id or parties_customer_id.")

    method = payment_method.strip().lower()
    if method == "online":
        method = "upi"
    if method not in {"cash", "upi", "mixed"}:
        raise ValueError("payment_method must be 'cash', 'upi', or 'mixed'.")

    payload: dict[str, Any] = {"payment_method": method}
    if credit_customer_id is not None:
        payload["credit_customer_id"] = credit_customer_id
    if parties_customer_id is not None:
        payload["parties_customer_id"] = parties_customer_id

    if method == "mixed":
        cash_val = float(cash_amount or 0)
        upi_val = float(upi_amount or 0)
        if cash_val < 0 or upi_val < 0 or (cash_val + upi_val) <= 0:
            raise ValueError("For mixed payment, provide non-negative cash_amount and upi_amount summing > 0.")
        payload["cash_amount"] = f"{cash_val:.2f}"
        payload["upi_amount"] = f"{upi_val:.2f}"
        payload["amount"] = f"{(cash_val + upi_val):.2f}"
    else:
        amt = float(amount if amount is not None else (cash_amount if method == "cash" else upi_amount) or 0)
        if amt <= 0:
            raise ValueError("amount must be greater than 0.")
        payload["amount"] = f"{amt:.2f}"

    if notes:
        payload["notes"] = notes
    if paid_at:
        payload["paid_at"] = paid_at

    return await _client.post("/credit/payments/", json_body=payload)


@mcp.tool(annotations=WRITE_NON_DESTRUCTIVE)
async def add_shop_boy_ledger_entry(
    customer_id: int,
    entry_type: str,
    amount: float,
    payment_mode: str = "cash",
    description: str = "",
    cash_amount: float | None = None,
    upi_amount: float | None = None,
) -> Any:
    """Add an entry to the Shop Boys Ledger (/internal-ledger) and auto-notify WhatsApp.

    Args:
        customer_id: MTSHOP customer ID.
        entry_type: 'debit' or 'credit'.
        amount: Positive amount.
        payment_mode: 'cash', 'upi', or 'mix'.
        description: Optional note/reason.
        cash_amount: Optional cash portion (used when payment_mode='mix').
        upi_amount: Optional UPI portion (used when payment_mode='mix').
    """
    etype = entry_type.strip().lower()
    if etype not in {"debit", "credit"}:
        raise ValueError("entry_type must be 'debit' or 'credit'.")
    if amount <= 0:
        raise ValueError("amount must be greater than 0.")
    mode = payment_mode.strip().lower()
    if mode not in {"cash", "upi", "mix", "mixed"}:
        raise ValueError("payment_mode must be 'cash', 'upi', or 'mix'.")

    payload: dict[str, Any] = {
        "customer": customer_id,
        "entry_type": etype,
        "amount": f"{amount:.2f}",
        "payment_mode": mode,
        "description": description.strip(),
    }
    if cash_amount is not None:
        payload["cash_amount"] = f"{cash_amount:.2f}"
    if upi_amount is not None:
        payload["upi_amount"] = f"{upi_amount:.2f}"
    return await _client.post("/internal-ledger/entries/", json_body=payload)


@mcp.tool(annotations=WRITE_NON_DESTRUCTIVE)
async def schedule_payment_reminder(
    customer_id: int,
    amount: float,
    due_date: str,
    notes: str = "",
    send_whatsapp_now: bool = False,
) -> Any:
    """Schedule a customer payment reminder (optionally dispatching on WhatsApp immediately)."""
    if amount <= 0:
        raise ValueError("amount must be greater than 0.")
    if send_whatsapp_now:
        return await _client.post(
            "/waba/payment-reminders/",
            json_body={
                "customer_id": customer_id,
                "amount": f"{amount:.2f}",
                "due_date": due_date,
                "notes": notes,
                "send_now": True,
            },
        )
    return await _client.post(
        "/payment-reminders/",
        json_body={
            "customer": customer_id,
            "amount": f"{amount:.2f}",
            "due_date": due_date,
            "notes": notes,
        },
    )


@mcp.tool(annotations=WRITE_NON_DESTRUCTIVE)
async def update_repair_status(invoice_id: int, repair_status: str) -> Any:
    """Update the status of a repair invoice (e.g. pending, in_progress, ready, delivered)."""
    return await _client.patch(
        f"/pos/invoices/{invoice_id}/update-repair-status/",
        json_body={"repair_status": repair_status.strip()},
    )


@mcp.tool(annotations=WRITE_NON_DESTRUCTIVE)
async def mark_employee_attendance(
    employee_id: int,
    status: str = "PRESENT",
    attendance_date: str = "",
    notes: str = "",
) -> Any:
    """Mark daily attendance for a Salary Book employee (PRESENT, ABSENT, HALF_DAY)."""
    return await _client.post(
        "/salary-book/attendance/",
        json_body={
            "employee": employee_id,
            "date": attendance_date.strip() or date.today().isoformat(),
            "status": status.strip().upper(),
            "notes": notes,
        },
    )


@mcp.tool(annotations=WRITE_NON_DESTRUCTIVE)
async def add_customer_or_supplier(
    kind: str,
    name: str,
    phone: str = "",
    email: str = "",
    address: str = "",
) -> Any:
    """Create a new Customer (`kind='customer'`) or Supplier (`kind='supplier'`)."""
    k = kind.strip().lower()
    if k not in {"customer", "supplier"}:
        raise ValueError("kind must be 'customer' or 'supplier'.")
    payload: dict[str, Any] = {"name": name.strip()}
    if phone:
        payload["phone"] = phone.strip()
    if email:
        payload["email"] = email.strip()
    if address:
        payload["address"] = address.strip()
    path = "/customers/" if k == "customer" else "/suppliers/"
    return await _client.post(path, json_body=payload)


@mcp.tool(annotations=WRITE_NON_DESTRUCTIVE)
async def update_collection_note(
    credit_customer_id: int,
    collection_reason: str | None = None,
    next_follow_up_date: str | None = None,
) -> Any:
    """Update collection follow-up reason and/or next follow-up date (YYYY-MM-DD) for a credit customer."""
    if collection_reason is None and next_follow_up_date is None:
        raise ValueError("Provide collection_reason and/or next_follow_up_date.")
    payload: dict[str, Any] = {}
    if collection_reason is not None:
        payload["collection_reason"] = collection_reason
    if next_follow_up_date is not None:
        payload["next_follow_up_date"] = next_follow_up_date
    return await _client.patch(
        f"/credit/ledger/customers/{credit_customer_id}/collection/",
        json_body=payload,
    )


@mcp.tool(annotations=WRITE_NON_DESTRUCTIVE)
async def call_api(
    endpoint: str,
    method: str = "",
    path_params: dict[str, Any] | None = None,
    query_params: dict[str, Any] | None = None,
    body: dict[str, Any] | None = None,
) -> Any:
    """Call any Inventory Manager API endpoint by `name`, `tool_name`, or `route`.

    Example: `endpoint="dashboard-kpis"` or `endpoint="/products/<int:pk>/"` with
    `path_params={"pk": 12}`.
    """
    entry = _resolve_endpoint(endpoint)
    if entry is not None:
        return await _invoke_catalog_endpoint(
            entry,
            method=method,
            path_params=path_params,
            query_params=query_params,
            body=body,
        )

    if endpoint.startswith("/"):
        chosen_method = (method or "GET").strip().upper()
        resolved_path = _format_route(endpoint, path_params)
        return await _client.request(
            chosen_method,
            resolved_path,
            params=query_params,
            json_body=body,
        )

    raise ValueError(
        f"Unknown API endpoint '{endpoint}'. Call `list_apis` to see valid endpoint names and routes."
    )


@mcp.tool(annotations=WRITE_NON_DESTRUCTIVE)
async def execute_api_batch(calls: list[dict[str, Any]]) -> dict[str, Any]:
    """Execute multiple API calls in parallel (Code Mode batch execution).

    Each item in `calls` is an object with:
    - `endpoint` (required): endpoint name, tool_name, or route
    - `method` (optional): HTTP method (defaults to endpoint's first method)
    - `path_params` (optional dict): e.g. `{"pk": 12}`
    - `query_params` (optional dict): URL query parameters
    - `body` (optional dict): JSON request body
    """
    if not calls:
        return {"results": []}
    max_batch = max(1, int(os.environ.get("MCP_MAX_BATCH_CALLS", "10")))
    if len(calls) > max_batch:
        raise ValueError(f"Maximum {max_batch} calls per batch.")

    async def _run_one(idx: int, spec: dict[str, Any]) -> dict[str, Any]:
        ep = spec.get("endpoint", "")
        try:
            data = await call_api(
                endpoint=str(ep),
                method=str(spec.get("method", "")),
                path_params=spec.get("path_params"),
                query_params=spec.get("query_params"),
                body=spec.get("body"),
            )
            return {"index": idx, "endpoint": ep, "ok": True, "data": data}
        except Exception as exc:
            return {"index": idx, "endpoint": ep, "ok": False, "error": str(exc)}

    results = await asyncio.gather(*(_run_one(i, c) for i, c in enumerate(calls)))
    return {"count": len(results), "results": list(results)}


def _register_catalog_tools() -> None:
    """Register every API in `API_CATALOG` as an individual MCP tool."""
    for entry in API_CATALOG:
        methods = entry["methods"]
        is_read_only = methods == ["GET"]
        has_delete = "DELETE" in methods
        annotations = (
            READ_ONLY
            if is_read_only
            else (WRITE_DESTRUCTIVE if has_delete else WRITE_NON_DESTRUCTIVE)
        )
        default_method = methods[0]
        doc_line = f"{entry['doc']} " if entry["doc"] else ""
        description = (
            f"{doc_line}[{entry['module']}] {', '.join(methods)} /api/v1{entry['route']}"
            + (f" (path_params: {', '.join(entry['path_params'])})" if entry["path_params"] else "")
        )

        def _make_handler(ep: APIEndpoint, def_method: str):
            async def _handler(
                method: str = def_method,
                path_params: dict[str, Any] | None = None,
                query_params: dict[str, Any] | None = None,
                body: dict[str, Any] | None = None,
            ) -> Any:
                return await _invoke_catalog_endpoint(
                    ep,
                    method=method,
                    path_params=path_params,
                    query_params=query_params,
                    body=body,
                )

            _handler.__name__ = ep["tool_name"]
            _handler.__doc__ = description
            return _handler

        mcp.add_tool(
            _make_handler(entry, default_method),
            name=entry["tool_name"],
            description=description,
            annotations=annotations,
        )


def _configure_tool_mode() -> None:
    mode = os.environ.get("MCP_TOOL_MODE", "all").strip().lower()
    if mode == "code":
        keep = {
            "search",
            "fetch",
            "check_product_stock",
            "list_low_stock",
            "list_out_of_stock",
            "get_mcp_tool_history",
            "list_apis",
            "read_api_batch",
            "get_whatsapp_overview",
            "send_whatsapp_photo",
            "send_openwa_message",
            "test_waba_workflow",
            "create_draft_purchase",
            "add_expense",
            "add_credit_payment",
            "add_shop_boy_ledger_entry",
            "schedule_payment_reminder",
            "update_repair_status",
            "mark_employee_attendance",
            "add_customer_or_supplier",
            "update_collection_note",
            "call_api",
            "execute_api_batch",
        }
        for name in list(mcp._tool_manager._tools.keys()):
            if name not in keep:
                mcp._tool_manager._tools.pop(name, None)
    elif mode == "all":
        _register_catalog_tools()


def _install_tool_history_hook() -> None:
    """Wrap FastMCP ToolManager.call_tool once so every MCP tool call is recorded."""
    tool_mgr = mcp._tool_manager
    if getattr(tool_mgr, "_inventory_history_wrapped", False):
        return
    original_call_tool = tool_mgr.call_tool

    async def _tracked_call_tool(
        name: str,
        arguments: dict[str, Any],
        context: Any = None,
        convert_result: bool = False,
    ) -> Any:
        started = time.monotonic()
        ctx = get_request_auth_context() or {}
        try:
            result = await original_call_tool(
                name,
                arguments,
                context=context,
                convert_result=convert_result,
            )
        except Exception as exc:
            if name != "get_mcp_tool_history":
                record_tool_call(
                    tool_name=name,
                    arguments=arguments,
                    duration_ms=(time.monotonic() - started) * 1000.0,
                    ok=False,
                    error=str(exc),
                    username=ctx.get("username", ""),
                    client_id=ctx.get("client_id", ""),
                    user_agent=ctx.get("user_agent", ""),
                    transport=ctx.get("transport", "stdio"),
                )
            raise
        if name != "get_mcp_tool_history":
            record_tool_call(
                tool_name=name,
                arguments=arguments,
                duration_ms=(time.monotonic() - started) * 1000.0,
                ok=True,
                result=result,
                username=ctx.get("username", ""),
                client_id=ctx.get("client_id", ""),
                user_agent=ctx.get("user_agent", ""),
                transport=ctx.get("transport", "stdio"),
            )
        return result

    tool_mgr.call_tool = _tracked_call_tool  # type: ignore[method-assign]
    tool_mgr._inventory_history_wrapped = True  # type: ignore[attr-defined]


_configure_tool_mode()
_install_tool_history_hook()


# ---------------------------------------------------------------------------
# HTTP App (Streamable HTTP + SSE + CORS + optional Bearer token auth)
# ---------------------------------------------------------------------------

def _resolve_auth_context(request: Request, expected_token: str) -> tuple[bool, dict[str, str] | None]:
    user_agent = request.headers.get("user-agent", "")
    auth_header = request.headers.get("authorization", "")
    if auth_header.lower().startswith("bearer "):
        token = auth_header[7:].strip()
        if expected_token and hmac.compare_digest(token, expected_token):
            return True, {
                "username": "service-token",
                "user_agent": user_agent,
                "transport": "http",
            }
        if is_oauth_enabled():
            claims = decode_oauth_bearer(token)
            if claims is not None:
                return True, {
                    "username": str(claims.get("sub", "")),
                    "client_id": str(claims.get("client_id", "")),
                    "user_agent": user_agent,
                    "transport": "http",
                    "django_access": str(claims.get("django_access", "")),
                    "django_refresh": str(claims.get("django_refresh", "")),
                    "api_url": str(claims.get("api_url", "")),
                }
    api_key = request.headers.get("x-api-key", "").strip()
    if api_key and expected_token and hmac.compare_digest(api_key, expected_token):
        return True, {
            "username": "api-key",
            "user_agent": user_agent,
            "transport": "http",
        }
    return False, None


def _www_authenticate_header(request: Request) -> str:
    override = os.environ.get("MCP_PUBLIC_URL", "").strip().rstrip("/")
    if override:
        origin = override
    else:
        proto = request.headers.get("x-forwarded-proto", request.url.scheme).split(",")[0].strip()
        host = request.headers.get("x-forwarded-host", request.headers.get("host", request.url.netloc)).split(",")[0].strip()
        origin = f"{proto}://{host}"
    return f'Bearer resource_metadata="{origin}/.well-known/oauth-protected-resource"'


def build_http_app(transport: str = "streamable-http") -> Starlette:
    """Build a Starlette ASGI app exposing /health, OAuth 2.1 endpoints, and MCP.

    When `MCP_SERVER_TOKEN` or OAuth (`MCP_OAUTH_ENABLED` / `MCP_OAUTH_CLIENT_ID`) is set,
    MCP requests must present a valid OAuth Bearer JWT or `MCP_SERVER_TOKEN`.
    """
    if transport == "sse":
        inner_app = mcp.sse_app()
    else:
        inner_app = mcp.streamable_http_app()

    async def health(_request: Request) -> JSONResponse:
        return JSONResponse({"status": "ok", "service": "inventory-manager-mcp", "transport": transport})

    async def history_endpoint(request: Request) -> JSONResponse:
        q = request.query_params
        try:
            limit_val = int(q.get("limit", "50"))
        except ValueError:
            limit_val = 50
        data = query_tool_history(
            limit=limit_val,
            tool_name=q.get("tool_name", ""),
            username=q.get("username", ""),
            only_errors=q.get("only_errors", "").lower() in ("1", "true", "yes"),
            only_truncated=q.get("only_truncated", "").lower() in ("1", "true", "yes"),
            search=q.get("search", ""),
            since=q.get("since", ""),
        )
        return JSONResponse(data)

    routes = [
        Route("/health", health, methods=["GET"]),
        Route("/history", history_endpoint, methods=["GET"]),
    ]
    if is_oauth_enabled():
        routes.extend(oauth_routes())
    routes.append(Mount("/", app=inner_app))

    app = Starlette(
        routes=routes,
        lifespan=inner_app.router.lifespan_context,
    )

    expected_token = os.environ.get("MCP_SERVER_TOKEN", "").strip()
    if expected_token or is_oauth_enabled():
        async def _bearer_dispatch(request: Request, call_next):
            path = request.url.path
            if (
                request.method == "OPTIONS"
                or path == "/health"
                or path.startswith("/.well-known/")
                or path.startswith("/oauth/")
            ):
                return await call_next(request)
            ok, user_ctx = _resolve_auth_context(request, expected_token)
            if not ok:
                headers = {"WWW-Authenticate": _www_authenticate_header(request)} if is_oauth_enabled() else {}
                return JSONResponse(
                    {"error": "Unauthorized. Provide a valid Bearer token or complete OAuth."},
                    status_code=401,
                    headers=headers,
                )
            ctx_token = set_request_auth_context(user_ctx)
            try:
                response = await call_next(request)
                if response.status_code >= 400:
                    _logger.warning(
                        "MCP HTTP %s %s %s | ua=%s proto=%s session=%s accept=%s ct=%s",
                        response.status_code,
                        request.method,
                        path,
                        request.headers.get("user-agent", "-"),
                        request.headers.get("mcp-protocol-version", "-"),
                        bool(request.headers.get("mcp-session-id")),
                        request.headers.get("accept", "-"),
                        request.headers.get("content-type", "-"),
                    )
                return response
            finally:
                reset_request_auth_context(ctx_token)

        app.add_middleware(BaseHTTPMiddleware, dispatch=_bearer_dispatch)

    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_methods=["GET", "POST", "DELETE", "OPTIONS"],
        allow_headers=[
            "Accept",
            "Authorization",
            "Content-Type",
            "Last-Event-ID",
            "Mcp-Session-Id",
            "MCP-Protocol-Version",
            "X-API-Key",
        ],
        expose_headers=["Mcp-Session-Id", "MCP-Protocol-Version"],
    )
    return app
