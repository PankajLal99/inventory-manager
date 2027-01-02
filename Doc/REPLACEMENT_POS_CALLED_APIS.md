# Replacement POS — APIs called from the UI

Baseline: `deploy` at `a13f081`. The
[Replacement POS page](../frontend/src/pages/replacement/ReplacementPOS.tsx) uses
lookup, cart and checkout APIs; the invoice detail page handles pending finalization.
See the [plan's regression rules](../docs/architecture/multi-tenant-plan.md#25-deploy-rules-and-regression-fixtures-to-carry-forward)
for the migration boundary.

---

## Base URL and auth

| Item | Detail |
|------|--------|
| **API root** | Paths below are **relative to** the axios `baseURL` (typically `…/api/v1` from `VITE_API_URL` / `window.__ENV__`; see `frontend/src/lib/api.ts`). Full URL example: `{baseURL}/customers/`. |
| **Django mount** | Project includes POS and parties under `path('api/v1/', …)` in `backend/config/urls.py`. |
| **Auth** | `Authorization: Bearer <access_token>` (interceptor in `frontend/src/lib/api.ts`). All listed endpoints use **`IsAuthenticated`**. |
| **Tenant** | The reviewed [replacement views](../backend/pos/replacement_pos.py) and [customer list](../backend/parties/views.py) do not enforce a tenant boundary. Cart list filters by creator; store inference at checkout is not tenant authorization. |

---

## Summary table (calls from `ReplacementPOS.tsx`)

| # | When | Frontend helper | HTTP | Path (under `api/v1`) | Django view |
|---|------|-----------------|------|----------------------|-------------|
| 1 | Customer typeahead (`search` ≥ 2 chars) | `customersApi.list({ search })` | **GET** | `/customers/?search=…` | `customer_list_create` (GET branch) — `backend/parties/views.py`; route `backend/parties/urls.py` |
| 2 | Barcode lookup | `posApi.replacement.replacementPos.lookup({ barcode })` | **POST** | `/pos/replacement-pos/lookup/` | `replacement_pos_lookup` |
| 3 | Submit return | `posApi.replacement.replacementPos.create(payload)` | **POST** | `/pos/replacement-pos/create/` | `replacement_pos_create` |
| 4 | Open or create cart | `listCarts`, `createCart` | **GET**, **POST** | `/pos/replacement-pos/carts/` | `replacement_pos_carts` |
| 5 | Edit/lock or delete cart | `updateCart`, `deleteCart` | **PATCH**, **DELETE** | `/pos/replacement-pos/carts/{cart_id}/` | `replacement_pos_cart_detail` |
| 6 | Add scanned sale line | `addCartItem` | **POST** | `/pos/replacement-pos/carts/{cart_id}/add-item/` | `replacement_pos_cart_add_item` |
| 7 | Edit/remove line | `updateCartItem`, `deleteCartItem` | **PATCH**, **DELETE** | `/pos/replacement-pos/carts/{cart_id}/items/{item_id}/` | `replacement_pos_cart_item_detail` |
| 8 | Clear cart | `clearCart` | **POST** | `/pos/replacement-pos/carts/{cart_id}/clear/` | `replacement_pos_cart_clear` |

Replacement handlers are in [replacement_pos.py](../backend/pos/replacement_pos.py);
see [API client](../frontend/src/lib/api.ts) and [POS URLs](../backend/pos/urls.py).

---

## 1. Customer search (autocomplete)

**Called from:** `useQuery` → `customersApi.list({ search: q })`.

| | |
|--|--|
| **Method / path** | `GET /customers/` |
| **Query params** | `search` — free text; filters `name`, `phone`, `email` (icontains). Other list filters exist (`customer_group`, etc.) but Replacement POS does **not** send them. |
| **Response** | JSON **array** of customers (up to **100** rows), serialized with `CustomerSerializer` (`backend/parties/views.py`). Frontend also tolerates paginated `{ results: [] }` if ever returned. |
| **Errors** | Non-200 if unauthenticated. The reviewed handler does not scope this list to a retailer. |

---

## 2. Replacement POS — lookup sold line

**Called from:** lookup mutation → `posApi.replacement.replacementPos.lookup({ barcode })`.

| | |
|--|--|
| **Method / path** | `POST /pos/replacement-pos/lookup/` |
| **Body (JSON)** | `barcode` (string) — **required** for the UI. Backend also accepts **`scanned`** as an alternative key (same meaning). Value is **trimmed** and uppercased server-side. |
| **Success — single match** | `200` `{ "ambiguous": false, "line": { … } }`. Line shape from `_serialize_lookup_line` (e.g. `original_invoice_item_id`, `original_invoice_id`, `original_invoice_number`, store/customer/product fields, barcode fields, `sold_unit_price`, `quantity`, `barcode_tag`). |
| **Success — ambiguous** | `200` `{ "ambiguous": true, "matches": [ … ] }` (up to **25** lines). |
| **Errors** | `400` missing barcode; `400` barcode not eligible (validation message); `404` no sold line found. Payload often includes `error` and sometimes `message`. |

**Django name:** `replacement-pos-lookup` (for `reverse()` in tests).

---

## 3. Replacement POS — create replacement-return invoice

**Called from:** create mutation → `posApi.replacement.replacementPos.create(payload)`.

| | |
|--|--|
| **Method / path** | `POST /pos/replacement-pos/create/` |
| **Body (JSON)** | See below. |

### Request body fields

| Field | Type | Notes |
|-------|------|--------|
| `mode` | string | **`pending`** \| **`instant`** (required). |
| `lines` | array | Non-empty. Each element requires **`original_invoice_item_id`** and a **`return_tag`**/`replacement_return_tag` (`returned` \| `unknown` \| `defective`). `accepted_return_price` must be positive for instant settlement; pending can omit it or use zero. `actual_sold_unit_price` override is permission-gated for pending-cleared sources. |
| `customer` | int / null | Explicit customer ID required when originals span customers. Instant settlement requires either the inferred customer or an explicit one. |
| `settlement_invoice_type` | string | Optional for create; defaults **`cash`**. Allowed: **`cash`**, **`upi`**, **`mixed`**, **`credit`**. Applied when **`mode === instant`** for checkout semantics. |
| `cash_amount` | string/number | Required when **`settlement_invoice_type === mixed`** (`instant`). |
| `upi_amount` | string/number | Required when **`settlement_invoice_type === mixed`** (`instant`). |
| `store` | int | Optional; must match the source store for a single-store return. With multiple source stores, use a selected source store or the one with the most scanned lines. |
| `replacement_cart_id`, `replacement_date` | int, date | Optional active cart to complete and effective return date. |

The handler validates source eligibility, duplicate lines, per-line price ceilings,
barcode state and mixed settlement splits. A pending draft can restore stock
before it has a financial settlement.

### Successful response

| | |
|--|--|
| **Status** | `201 Created` |
| **Body** | Serialized invoice: `InvoiceSerializer` output for the new replacement-return **`Invoice`** (includes **`id`**). The frontend navigates to `/invoices/<id>` (separate route; **invoice detail load** uses `GET /pos/invoices/<id>/` from another page—not issued inside `ReplacementPOS.tsx`). |

### Error response

Typically `400` with `{ "error": "…", "message": "…" }` fragments depending on validation path; some errors omit `message`.

**Django name:** `replacement-pos-create`.

---

## Follow-on (not called from `ReplacementPOS.tsx`)

The invoice screen loads `GET /pos/invoices/{id}/` and can settle a pending
replacement via `POST /pos/replacement-pos/{id}/finalize/`. Finalization checks
positive accepted values and is idempotent for an already-finalized invoice.

---

## Automated tests (backend)

Replacement POS behaviour is covered in **`backend/pos/tests.py`** using:

- `reverse('replacement-pos-lookup')`
- `reverse('replacement-pos-create')`

Use those tests as executable documentation for edge cases and regression expectations.
