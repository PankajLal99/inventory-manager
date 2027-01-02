# IntraFlow Client MCP & Integration Spec

Status: **proposed inbound customer/employee contract, not production evidence**.
The `deploy` baseline (`a13f081`) has an [Inventory MCP server](../mcp_server/server.py),
[service authentication](../backend/core/mcp_authentication.py) and
[WABA customer-to-group links](../backend/waba/models.py). These do not establish
verified chat user ownership or implement this spec's restricted tool policy.
The [multi-tenant plan](../docs/architecture/multi-tenant-plan.md#394-separate-inbound-client-mcp-approval)
keeps this bridge separate from outbound WABA. Examples are illustrative, not
captured production responses. Do not send live customer, employee or financial
data to an untrusted MCP host.

Scope requested: fetch products, bills, invoices, ledgers, and an employee's own
attendance and advances; the only allowed business writes are creation and editing of a
quantity-based **credit cart**. No barcode scanning, invoice creation, checkout, or
other business writes.

## 1. Project overview and authentication

- Django 5.2.8, Django REST Framework 3.16.1, Simple JWT 5.5.1, PostgreSQL, React 19,
  TypeScript, Vite, Axios. See [requirements](../requirements.txt),
  [frontend package](../frontend/package.json), and [settings](../backend/config/settings.py).
- API prefix is `/api/v1/`; routes use trailing slashes.
  [URL configuration](../backend/config/urls.py).
- Frontend fallback is `http://localhost:8765/api/v1`; runtime `window.__ENV__.VITE_API_URL`
  overrides build-time `VITE_API_URL`, which overrides that fallback. This is a
  **client default**, not proof of the deployed server URL or listening port.
  [API client](../frontend/src/lib/api.ts). The README's `python manage.py runserver`
  uses Django's default port 8000 unless configured otherwise. Confirm the deployment's
  actual HTTPS origin with its operator; do not infer it from allowed hosts.
- Default authentication is `Authorization: Bearer <access JWT>`, usually with
  `Content-Type: application/json`. Default permission is authenticated user. See
  [settings](../backend/config/settings.py) and
  [JWT authentication](../backend/salary_book/authentication.py).
  `POST /api/v1/auth/login/` with `{"username":"...","password":"..."}` returns
  `{"refresh":"<JWT>","access":"<JWT>"}`; `POST /api/v1/auth/refresh/` accepts
  `{"refresh":"<JWT>"}` and returns an access token and, with configured rotation,
  a refresh token. Normal access lifetime is one hour and refresh lifetime seven days.
  [Token views](../backend/core/views.py).
- Salary-book login `POST /api/v1/salary-book/auth/login/` takes the same credentials
  and returns `{"refresh":"<JWT>","access":"<JWT>"}`. Salary-book access lasts seven
  days, refresh 365 days; tokens carry `scope` and a password fingerprint and are
  rejected after password changes. `/salary-book/auth/refresh/` takes a refresh token.
  Salary endpoints also require an active superuser or the `SalaryBook`/`Admin` group.
  [Auth](../backend/salary_book/authentication.py),
  [views](../backend/salary_book/views.py),
  [permissions](../backend/salary_book/permissions.py).
- Django also supports an optional `Authorization: MCP <service-key>`
  configuration. Its route/method allowlist includes operations outside this bot's
  scope, and the optional administrative mode is not suitable for the bot.
  Neither the key nor user groups or `CustomerGroup` establishes tenant or
  chat-user ownership. Do not trust an arbitrary header or MCP argument.
- Normal API errors vary: `{"detail":"..."}`, `{"error":"..."}`, and DRF
  field-error objects all occur. Preserve HTTP status and surface failures.
  An empty result, permission denial, expired token, ambiguous identity, or upstream
  failure must not be conflated.

## 2. Customer, employee, and WhatsApp verification

### Existing identity data

| Model / table | Identity and limitations |
|---|---|
| `parties.Customer` / `customers` | Integer `id`; indexed, non-unique `name`; nullable, blank, unique `phone` up to 20 characters; `is_active`; `customer_group`. [Model](../backend/parties/models.py) |
| `credit.CreditCustomer` / `credit_customers` | Integer `id`; nullable `phone` up to 20, **not unique**; `is_active`; optional `linked_customer` FK to `customers`; `customer_group`. [Model](../backend/credit/models.py) |
| `salary_book.Employee` / `salary_book_employees` | Integer `id`, unique string `employee_id`, `name`, `mobile` (not unique in the model), `status`; optional `mtshop_customer` relation. No user/WhatsApp account FK. [Model](../backend/salary_book/models.py) |
| `attendance.DeviceUserMapping` | Biometric/device-user mapping, not a WhatsApp identity mapping. [Model](../backend/attendance/models.py) |

`GET /api/v1/credit/customers/search/?search=...` performs substring name/phone
search over active credit and party customers and returns a merged picker array,
not an exact phone verifier. It limits each source to 30 and the merged result to
40, deduplicates linked parties and raw trimmed phones, and excludes certain names.
Each returned object has `id`, `name`, `phone`, `email`, `source` (`credit` or
`parties`), `credit_customer_id`, `parties_customer_id`, `balance`,
`customer_group_id`, `customer_group_name`. IDs from the two domains can overlap.
See [handler](../backend/credit/views.py) and
[serializer](../backend/credit/serializers.py).
`GET /api/v1/salary-book/employees/?q=...` is also a substring search, not an
employee verifier, and exposes sensitive employee fields.

[WABA group links](../backend/waba/models.py) record outbound group routing.
They do not prove that an inbound sender is authorized for a customer or an
employee. Use verified transport context and an explicit, revocable binding for
that purpose. The proposed `bill` and `mt` authorization categories still need
an explicit mapping; do not infer it from routing tags, `CustomerGroup`,
invoice type or the MT SHOP UI label.

### Proposed minimum additions

Implement a tenant-bound, server-side integration registry, with:

1. A verified WhatsApp principal mapping: `tenant_id`, canonical E.164 `phone`,
   active/revoked state and proof-of-control/verification timestamp. Associate it
   explicitly with zero or more party customer IDs, credit customer IDs and employee
   IDs; enforce uniqueness or reject multiple matches. Do not silently link records
   merely because numbers look similar. Cross-record `linked_customer` can assist
   an operator but is not verification.
2. A group binding: `tenant_id`, exact provider `group_id`, authorized customer
   binding, `category` (`bill`, `mt`, or a configured string), active/revoked state,
   unique tenant/group binding and an auditable registration process. A verified
   phone alone is insufficient: require group membership/sender authenticity from
   the trusted WhatsApp provider and an active binding for the sender's customer.
   An employee must be bound separately and receive payroll data only in verified
   private chat, not a group.
3. Server-side tenant-to-upstream configuration, credential storage, and an explicit
   store/record authorization policy. Integrate with the provider's authenticated
   webhook, signature verification, deduplication and sender/group metadata.
   Existing upstream list/detail endpoints generally check authentication, not
   ownership. **Gateway must enforce authorization on every result and detail**, not
   just accept model IDs or a filter supplied by the model.
4. An atomic, idempotent cart-creation adapter with a unique
   `(tenant_id, provider_message_id or idempotency_key)` and an authorization mapping
   from conversation/principal to upstream cart. Either reject party-only customers
   or provision/link them separately through an explicitly approved administrative
   workflow: passing `parties_customer_id` to the existing cart API can create a
   credit customer. Do not invoke that write implicitly under a cart-only policy.

### Proposed verification contract

MCP input, with `phone` and `group_id` taken **only** from verified transport context,
not user-written message text:

```json
{"phone":"+919876543210","group_id":"provider-group-id"}
```

Authorized example, **proposed response, not an existing API**:

```json
{"is_customer":true,"customer_id":"123","name":"Example Customer","category":"bill","allowed_groups":["provider-group-id"]}
```

For an unknown, inactive, ambiguous or unauthorized binding, fail closed. To retain
the requested output types without inventing a customer, a definitive no-match
returns:

```json
{"is_customer":false,"customer_id":"","name":"","category":"","allowed_groups":[]}
```

An upstream outage, unverified sender, duplicate/ambiguous match or invalid group
must instead be an explicit error, not `is_customer:false`. Expose only group IDs
the authenticated requester is allowed to see. `customer_id` above is an opaque
gateway identifier, **not** automatically a party or credit integer PK; the
registry must resolve both explicitly. No proposed endpoint or table currently exists.

## 3. Modules: existing APIs and exact contract references

All paths below are relative to `/api/v1/`. GET query objects show parameter names;
they are URL query parameters, not GET bodies. IDs in these APIs are integers.
Serializer field lists below describe existing JSON keys; actual nullable/omitted
fields depend on the object and serializer. Do not use partial sample objects as a
complete response schema.

### 3.1 Products, prices and stock — read

| Method/path | Query JSON | Response JSON |
|---|---|---|
| `GET /credit/products/search/` | `{"search":"charger","limit":40,"exclude_other_custom":true}` | Array of objects with exactly `id,name,sku,source,catalog_product_id,credit_product_id`. `source` is `credit` or `catalog`; one source-specific ID is null. `search` must be nonempty; `limit` is clamped 1–100, default 40. Identity only; no price or stock. [Handler](../backend/credit/views.py), [serializer](../backend/credit/serializers.py). |
| `GET /credit/products/` | `{"search":"charger"}` | Array, at most 50: `id,name,sku,unit_price,is_active,created_at,updated_at`. Credit-only product master. |
| `GET /products/` | `{"search":"charger","search_mode":"name_only","page":1,"limit":50,"lite":true}`; also `category,brand,supplier,stock_status,tag,in_stock,low_stock,out_of_stock,exclude_other_custom,warehouse_qty_gt_zero,include_barcodes,include_prices` | `{"results":[ProductList],"count":0,"next":null,"previous":null,"page":1,"page_size":50}`; `count` is explicitly estimated. `ProductList` keys: `id,name,sku,category_name,brand_name,low_stock_threshold,is_active,image,barcodes,stock_quantity,shop_stock,warehouse_stock,available_quantity,sold_quantity,track_inventory,purchase_price,selling_price,stock_bifurcation,price_bifurcation,supplier_breakdown`. Nested data and values depend on options. [Handler](../backend/catalog/views_optimized.py), [serializer](../backend/catalog/serializers.py). |
| `GET /products/{id}/` | `{}` | `ProductSerializer`: `id,name,sku,product_type,category,category_id,category_name,brand,brand_id,brand_name,description,can_go_below_purchase_price,tax_rate,track_inventory,track_batches,low_stock_threshold,image,is_active,variants,barcodes,components,created_at,updated_at,stock_quantity,available_quantity,shop_stock,warehouse_stock,stock_bifurcation,price_bifurcation,supplier_breakdown`. [Serializer](../backend/catalog/serializers.py), [view](../backend/catalog/views.py). |
| `GET /stock/` | `{"product_id":1,"store_id":1,"warehouse_id":1,"page":1,"limit":20}` | `{"results":[Stock],"count":0,"next":null,"previous":null,"page":1,"page_size":20,"total_pages":1}`. Stock keys: `id,product,product_id,variant,store,store_name,warehouse,warehouse_name,quantity,reserved_quantity,updated_at`. `X-Cache` can be `HIT`/`MISS`; cache TTL 180 seconds. [View](../backend/inventory/views_optimized.py), [serializer](../backend/inventory/serializers.py). |
| `GET /categories/`, `/brands/`, `/stores/` | Endpoint-specific filters | Reference data; [catalog routes](../backend/catalog/urls.py), [locations routes](../backend/locations/urls.py). Expose only fields and records authorized for the principal. |

Raw product and invoice serializers may expose purchase costs, internal stock
breakdowns, barcode values and other sensitive metadata. The MCP gateway must
return an explicit customer-safe projection; no barcode is required for cart items.
Do not treat an omitted price as zero or invent selling prices.

### 3.2 POS sales invoices (possible MT) — read

The existing model is `pos.Invoice`, table `invoices`; invoice items are
`invoice_items`. Statuses: `draft,paid,partial,credit,void`; types:
`cash,upi,pending,defective,credit,mixed`.
[Model](../backend/pos/models.py).

| Method/path | Query/body | Exact response shape and notes |
|---|---|---|
| `GET /pos/invoices/` | `{"date":"YYYY-MM-DD","date_from":"YYYY-MM-DD","date_to":"YYYY-MM-DD","store":1,"customer":1,"status":"paid","invoice_type":"cash","search":"invoice number or customer name","include_replacement":"true","ordering":"-created_at","page":1}` | `{"results":[InvoiceList],"count":0,"next":null,"previous":null,"page":1,"page_size":null,"total_pages":1,"page_date":null}`. Filters return all matching rows ordered ascending, not true pagination; default pages are one day each. Replacements, defective and repair invoices are excluded by default as specified in [view](../backend/pos/views.py). `InvoiceList` exact keys: `id,invoice_number,store,store_name,customer,customer_name,customer_group_name,status,invoice_type,subtotal,discount_amount,tax_amount,total,display_total,computed_total,computed_paid,sold_quantity,paid_amount,due_amount,is_replacement_return,replacement_summary,tags,created_by,created_at,updated_at,is_edited,edited_on`. [Serializer](../backend/pos/serializers.py). |
| `GET /pos/invoices/{id}/` | `{}` | `InvoiceDetail`, whose keys are `id,invoice_number,cart,store,store_name,customer,customer_name,customer_group_name,status,invoice_type,subtotal,discount_amount,tax_amount,total,display_total,computed_total,computed_paid,paid_amount,due_amount,trade_in_credit,pos_trade_ins,exchange_snapshots,is_replacement_return,replacement_mode,replacement_customer_warning,replacement_source_customers,replacement_date,replacement_summary,notes,repair,tags,created_by,created_at,updated_at,pending_cleared_at,is_edited,edited_on,items,payments`. `tag_ids` is write-only. Nested item/payment schemas and conditional fields are defined in [serializers](../backend/pos/serializers.py); some source-derived fields can be omitted for null relationships. |
| `GET /pos/replacement/search-invoices/` | `{"search":"123"}` | `{"invoices":[InvoiceDetail]}`; empty search returns `{"invoices":[]}`, max 10, excludes void/defective. It is not owner-scoped; gateway must filter/authorize. [Handler](../backend/pos/views.py). Prefer the normal list endpoint for bot searches. |

Customer names are only a search convenience, not authorization. Check each
invoice's `customer` against the verified party binding even after filtering.
Records without a customer must not be sent to a customer without a separately
verified authorization policy.

### 3.3 Credit bills/invoices and ledger — read

The separate `credit.CreditInvoice` model uses `credit_invoices` and
`credit_invoice_items`; statuses are `open,void`. This may or may not be the
business's intended meaning of `bill`; confirm the mapping.

| Method/path | Query JSON | Exact response shape |
|---|---|---|
| `GET /credit/invoices/` | `{"search":"number, customer name or phone","store":1,"status":"open","customer":1,"customer_group":1,"date_from":"YYYY-MM-DD","date_to":"YYYY-MM-DD","page":1,"page_size":25}` | `{"count":0,"page":1,"page_size":25,"results":[CreditInvoice]}`; page size 1–100. Search is substring. [View](../backend/credit/views.py). |
| `GET /credit/invoices/{id}/` | `{}` | `CreditInvoice` keys: `id,invoice_number,cart,store,store_name,customer,customer_name,customer_phone,customer_group_id,customer_group_name,status,subtotal,discount_amount,tax_amount,total,customer_balance,previous_balance,notes,created_by,created_by_name,created_at,updated_at,voided_at,voided_by,items`. Each item: `id,invoice,product,credit_product,product_name,quantity,unit_price,line_total,returned_quantity,returnable_quantity`. Amounts generally use DRF decimal string representation; quantity is converted to integer for whole values, float otherwise. [Serializer](../backend/credit/serializers.py). |
| `GET /credit/invoices/summary/` | Same invoice filters; return filters differ as implemented | `{"total_sales":"0","sales_count":0,"void_count":0,"total_returns":"0","returns_count":0,"invoice_count":0}`. Aggregation across customers is not appropriate for a customer bot unless customer-scoped. |
| `GET /credit/ledger/` | `{"customer":1,"entry_type":"debit","txn_type":"sale","search":"...","date_from":"YYYY-MM-DD","date_to":"YYYY-MM-DD","page":1,"page_size":50}` | `{"count":0,"page":1,"page_size":50,"results":[CreditLedgerEntry]}`; max page size 200. Entry keys: `id,customer,customer_name,invoice,invoice_number,credit_return,return_number,payment,payment_method,entry_type,amount,description,txn_type,vch_no,particulars,narration,is_manual,created_by,created_by_name,created_at`. [View](../backend/credit/views.py), [serializer](../backend/credit/serializers.py). |
| `GET /credit/ledger/statement/` | `{"customer":1,"date_from":"YYYY-MM-DD","date_to":"YYYY-MM-DD","txn_type":"sale"}`; `credit_customer_id` is an alternative to `customer` | `{"customer":CreditCustomer,"date_from":null,"date_to":null,"opening_balance":0,"opening_side":"Dr","closing_balance":0,"closing_side":"Dr","total_debit":0,"total_credit":0,"rows":[StatementRow]}`. Row is a ledger entry plus `event_at,event_at_ms,debit,credit,running_balance,balance_side`; `created_at` is replaced by source event time. No pagination in this handler. Decimal rendering follows the configured renderer, not necessarily DRF serializer decimal strings. [Handler](../backend/credit/views.py). |
| `GET /ledger/customers/{customer_id}/` | See [handler](../backend/parties/views.py) | Separate party ledger, not the credit ledger. Use only if an explicit party binding and policy authorize it. |

Examples above with `count:0` are empty examples; they do not assert that a real
database is empty. Source handlers and serializers define the exact nested contract.
Both invoice lists apply an emergency date visibility clamp when the mask is active;
do not bypass it by direct database reads.

### 3.4 Existing invoice writes and rendering — **not bot tools**

These are documented for integration awareness, **not authorized by the requested
bot scope**, even after confirmation:

| Existing endpoint | Request / response / effects |
|---|---|
| `POST /pos/invoices/` | `InvoiceSerializer` writable fields; returns `InvoiceDetail`, HTTP 201; exact validation follows [serializer](../backend/pos/serializers.py) and [view](../backend/pos/views.py). |
| `PUT`/`PATCH /pos/invoices/{id}/` | Serializer update; PUT requires a draft pending invoice. PATCH permits `invoice_type`, `store`, `customer` and `tag_ids` on other invoices; date changes require Admin, and other fields require draft pending status. `DELETE` is also routed. See [handler](../backend/pos/views.py); do not expose any of these. |
| `POST /pos/invoices/{id}/edit/` | Empty body; returns `{"cart_id":123}` and **creates an edit cart**. `POST /pos/invoices/{id}/update/` takes `{"cart_id":123}`, replaces lines/recalculates and returns the handler's invoice response; see [handler](../backend/pos/views.py). This is not the authorized credit cart. |
| `POST /credit/carts/{id}/checkout/` | Accepts optional `credit_customer_id`, `parties_customer_id`, `name`, `phone`, `notes`, `created_at`; returns `CreditInvoice`, HTTP 201. Requires nonempty cart, whole positive quantities and positive prices. Creates invoice and ledger debit, increments balance and completes cart. **Blocked.** [Handler](../backend/credit/views.py). |
| `POST /credit/invoices/{id}/update/` | `{"items":[{"id":1,"catalog_product_id":2,"credit_product_id":null,"product_name":"...","quantity":1,"unit_price":"100.00"}],"notes":"...","created_at":"ISO datetime"}`; line `id` and product identifiers are conditional, `items` nonempty. Returns `CreditInvoice` plus `ledger_delta`; changes ledger/balance and requires extra edit permission. **Blocked.** [Handler](../backend/credit/views.py). |
| `POST /credit/invoices/{id}/void/`, POS checkout/void/mark-credit/return/exchange, and ledger/payment mutations | State-changing, often financially consequential. **Blocked.** [Credit routes](../backend/credit/urls.py), [POS routes](../backend/pos/urls.py). |

POS and Credit document routes do not provide a dedicated PDF download API.
The [WABA photo routes](../backend/waba/urls.py) render POS/Credit invoice images
for delivery workflows; they are not owner-checked bot tools.
Credit invoice PDF and image are generated in the browser with `html2canvas` and
`jsPDF`; POS invoice image uses `html2canvas`/clipboard.
[Credit UI](../frontend/src/pages/credit/CreditInvoiceDetail.tsx),
[POS UI](../frontend/src/pages/invoices/InvoiceDetail.tsx).
An authorized gateway renderer or headless rendering service is a **new feature**:
fetch an owner-checked detail and render it without exposing upstream credentials,
use short-lived authorized delivery, and report rendering failures. A read-only
MCP render tool must not claim to exist until implemented and tested.

### 3.5 Quantity-only credit cart — the only permitted write

Existing API is not atomic across creation and multiple item requests, and its
detail/item endpoints do not check `created_by` or customer ownership. A
multi-tenant MCP server must add authorization, durable idempotency, concurrency
control, recovery for partial failures, and server-side validation **before**
exposing these calls. List is restricted to `created_by=request.user`, but a
shared service account would mix conversations; never rely on that restriction.

| Method/path | Request JSON | Response |
|---|---|---|
| `GET /credit/carts/?store=1&single=true` | Query: `store` optional; `single=true` optional | Array of `CreditCart`; with `single=true`, one `CreditCart` or 404 `{"detail":"No active cart"}`. This list is scoped to the upstream user, not WhatsApp sender. |
| `POST /credit/carts/` | `{"store":1,"credit_customer_id":2}` | HTTP 201 `CreditCart`. `store` required; a customer is optional upstream but must be a pre-existing, verified credit customer for this bot. `customer` aliases credit ID. `parties_customer_id` is forbidden by this bot because it may create a credit customer. |
| `GET /credit/carts/{id}/` | `{}` | `CreditCart` if active; otherwise 404. Gateway must verify conversation ownership. |
| `POST /credit/carts/{id}/items/` | `{"catalog_product_id":1,"quantity":2,"unit_price":"0.00"}` OR `{"credit_product_id":1,"quantity":2,"unit_price":"0.00"}` | HTTP 201 `CreditCartItem`; exactly one product source should be provided by the wrapper. `product` and `credit_product` are upstream aliases; optional `product_name`. No barcode. Upstream allows draft quantity 0 and defaults price/quantity to 0; gateway should require positive whole quantity and accept no untrusted price. |
| `PATCH /credit/carts/{id}/items/{item_id}/` | `{"quantity":3}` | `CreditCartItem`; requires active, unlocked cart. |
| `DELETE /credit/carts/{id}/items/{item_id}/` | no body | HTTP 204, no JSON; requires active, unlocked cart. |
| `PATCH /credit/carts/{id}/` and `DELETE /credit/carts/{id}/` | PATCH supports `locked` and/or customer identifiers; DELETE cancels an unlocked cart | Existing behavior only. Customer reassignment, lock changes and cart cancellation are not exposed in the initial bot tool list. |

`CreditCart` exact keys: `id,cart_number,store,store_name,customer,customer_name,
status,locked,created_by,created_at,updated_at,items,total`.
`CreditCartItem` exact keys: `id,cart,product,credit_product,product_name,
product_display_name,quantity,unit_price,line_total,created_at,updated_at`.
Quantities are represented as integers when whole; `line_total` and `unit_price`
are decimal serializer values; `total` is computed by a serializer method and
renderer treatment can differ. See [handlers](../backend/credit/views.py),
[serializers](../backend/credit/serializers.py).

**Important price limitation:** cart items require a price field internally and the
search endpoint does not supply a selling price. The existing default is `0`, so
this is an unpriced draft, not a priced sale or ledger entry. Do not assert a zero
total is the real amount. The user's quantity-only flow can use this draft, but an
authorized human must supply prices and decide on checkout outside the bot.
`credit_cart_items` converts malformed numbers using fallback defaults; a gateway
must reject invalid/negative quantities itself. No stock reservation or inventory
decrement is promised by this credit-cart flow.

### 3.6 Attendance and advances — self only

| Method/path | Query JSON | Response |
|---|---|---|
| `GET /salary-book/employees/{id}/attendance/` | `{"year":2026,"month":12,"status":"PRESENT","page":1,"page_size":25}` | `{"count":0,"page":1,"page_size":25,"results":[Attendance]}`. Both year and month are needed to apply the employee's **paid salary-cycle** filter; absent or invalid values leave it unfiltered. Status is uppercased. Limit is 100. |
| `GET /salary-book/employees/{id}/advances/` | `{"year":2026,"month":12,"page":1,"page_size":25}` | Same page keys plus `employee_id,employee_name,employee_code,salary_cycle_start_day,period_start,period_end,period_end_marker,total_active,total_paid`; totals are strings. Results sorted date/id ascending. Note: filtering uses `paid_cycle_range`, while period metadata uses `cycle_range`; do not assume these ranges are interchangeable. |

`Attendance` keys: `id,employee,employee_name,employee_code,date,status,
check_in_time,check_out_time,photo_url,check_out_photo_url,latitude,longitude,
location_accuracy,location_captured_at,check_out_latitude,check_out_longitude,
check_out_accuracy,check_out_captured_at,attendance_method,remarks,minutes_late,
is_late,worked_minutes,payable_minutes,worked_hours,payable_hours,
rule_penalty_applied,rule_remarks,expected_check_in,expected_check_out,leave,
created_at,updated_at`.

`SalaryAdvance` keys: `id,employee,employee_name,employee_code,date,amount,reason,
remarks,payment_mode,status,source,source_invoice_number,source_invoice_id,
created_at,updated_at`. See [history handlers](../backend/salary_book/views.py)
and [serializers](../backend/salary_book/serializers.py). Dates and times follow
the configured `Asia/Kolkata` timezone; use the actual serialized timestamps.

These endpoints authorize membership in SalaryBook/Admin, **not employee
self-ownership**. `Employee.mobile` is not unique. The gateway must bind an
independently verified sender to exactly one authorized employee ID, force that
ID server-side, validate year/month, and strip GPS, photo URLs, and unrelated
employee/financial details. Do not return payroll in group chat. Never send
employee directory search results to a WhatsApp user.

## 4. Proposed MCP tools and input schemas

These are adapter contracts, **not existing MCP tools**. Every input schema is a
JSON Schema object; `additionalProperties:false` prohibits the model from injecting
tenant IDs, phone numbers, customer IDs, employee IDs, or arbitrary upstream paths.
Tenant, verified phone, group, employee/customer binding, store authorization,
and provider message ID are server-controlled request context. `verify_customer`
is the exception below: it has the user's requested input shape, but its values
must be supplied/validated by trusted transport, never trusted solely from the LLM.
Successful read responses are authorized projections of the source objects above;
do not label a proposed projection as raw upstream JSON.

| Tool | Description | JSON input schema |
|---|---|---|
| `verify_customer` | Verify trusted sender and authorized group; return the proposed §2 contract. | `{"type":"object","properties":{"phone":{"type":"string","minLength":1},"group_id":{"type":"string","minLength":1}},"required":["phone","group_id"],"additionalProperties":false}` |
| `search_products` | Search customer-visible catalog and credit products by name. | `{"type":"object","properties":{"search":{"type":"string","minLength":1,"maxLength":200},"limit":{"type":"integer","minimum":1,"maximum":100}},"required":["search"],"additionalProperties":false}` |
| `get_product` | Get a customer-visible catalog product, including authorized stock/price projection. | `{"type":"object","properties":{"product_id":{"type":"integer","minimum":1}},"required":["product_id"],"additionalProperties":false}` |
| `get_product_stock` | Read allowed stock for a catalog product; location is resolved from trusted policy. | `{"type":"object","properties":{"product_id":{"type":"integer","minimum":1},"page":{"type":"integer","minimum":1}},"required":["product_id"],"additionalProperties":false}` |
| `list_pos_invoices` | List/search only the verified customer's POS invoices; do not assume this is the `mt` group until configured. | `{"type":"object","properties":{"search":{"type":"string","maxLength":200},"date":{"type":"string","format":"date"},"date_from":{"type":"string","format":"date"},"date_to":{"type":"string","format":"date"},"status":{"type":"string","enum":["draft","paid","partial","credit","void"]},"page":{"type":"integer","minimum":1}},"additionalProperties":false}` |
| `get_pos_invoice` | Read an owned POS invoice and its authorized line/payment projection. | `{"type":"object","properties":{"invoice_id":{"type":"integer","minimum":1}},"required":["invoice_id"],"additionalProperties":false}` |
| `list_credit_invoices` | List/search only the verified customer's credit invoices. | `{"type":"object","properties":{"search":{"type":"string","maxLength":200},"date_from":{"type":"string","format":"date"},"date_to":{"type":"string","format":"date"},"status":{"type":"string","enum":["open","void"]},"page":{"type":"integer","minimum":1},"page_size":{"type":"integer","minimum":1,"maximum":100}},"additionalProperties":false}` |
| `get_credit_invoice` | Read an owned credit invoice and line items. | `{"type":"object","properties":{"invoice_id":{"type":"integer","minimum":1}},"required":["invoice_id"],"additionalProperties":false}` |
| `get_credit_ledger` | Read only the verified customer's credit ledger entries. | `{"type":"object","properties":{"date_from":{"type":"string","format":"date"},"date_to":{"type":"string","format":"date"},"txn_type":{"type":"string","enum":["sale","return","payment"]},"page":{"type":"integer","minimum":1},"page_size":{"type":"integer","minimum":1,"maximum":200}},"additionalProperties":false}` |
| `get_credit_statement` | Read an owned credit ledger statement. | `{"type":"object","properties":{"date_from":{"type":"string","format":"date"},"date_to":{"type":"string","format":"date"},"txn_type":{"type":"string","enum":["sale","return","payment"]}},"additionalProperties":false}` |
| `render_invoice` | **Future only:** render an authorized existing invoice as PDF or PNG, no upstream render API exists. | `{"type":"object","properties":{"kind":{"type":"string","enum":["pos","credit"]},"invoice_id":{"type":"integer","minimum":1},"format":{"type":"string","enum":["pdf","png"]}},"required":["kind","invoice_id","format"],"additionalProperties":false}` |
| `get_my_attendance` | Read the verified employee's own attendance in private chat. | `{"type":"object","properties":{"year":{"type":"integer","minimum":1900,"maximum":9999},"month":{"type":"integer","minimum":1,"maximum":12},"page":{"type":"integer","minimum":1},"page_size":{"type":"integer","minimum":1,"maximum":100}},"required":["year","month"],"additionalProperties":false}` |
| `get_my_advances` | Read the verified employee's own advance history in private chat. | `{"type":"object","properties":{"year":{"type":"integer","minimum":1900,"maximum":9999},"month":{"type":"integer","minimum":1,"maximum":12},"page":{"type":"integer","minimum":1},"page_size":{"type":"integer","minimum":1,"maximum":100}},"required":["year","month"],"additionalProperties":false}` |
| `create_credit_cart` | Create one unpriced cart containing quantity-only product lines, after confirmation; requires the new atomic/idempotent gateway described above. | `{"type":"object","properties":{"items":{"type":"array","minItems":1,"maxItems":100,"items":{"type":"object","properties":{"source":{"type":"string","enum":["catalog","credit"]},"product_id":{"type":"integer","minimum":1},"quantity":{"type":"integer","minimum":1}},"required":["source","product_id","quantity"],"additionalProperties":false}}},"required":["items"],"additionalProperties":false}` |
| `get_credit_cart` | Read a cart belonging to the current verified conversation. | `{"type":"object","properties":{"cart_id":{"type":"integer","minimum":1}},"required":["cart_id"],"additionalProperties":false}` |
| `add_credit_cart_item` | Add one product and positive whole quantity to an owned active cart, after confirmation. | `{"type":"object","properties":{"cart_id":{"type":"integer","minimum":1},"source":{"type":"string","enum":["catalog","credit"]},"product_id":{"type":"integer","minimum":1},"quantity":{"type":"integer","minimum":1}},"required":["cart_id","source","product_id","quantity"],"additionalProperties":false}` |
| `update_credit_cart_quantity` | Set a positive whole quantity on an owned active cart line, after confirmation. | `{"type":"object","properties":{"cart_id":{"type":"integer","minimum":1},"item_id":{"type":"integer","minimum":1},"quantity":{"type":"integer","minimum":1}},"required":["cart_id","item_id","quantity"],"additionalProperties":false}` |
| `remove_credit_cart_item` | Remove an owned active cart line, after confirmation. | `{"type":"object","properties":{"cart_id":{"type":"integer","minimum":1},"item_id":{"type":"integer","minimum":1}},"required":["cart_id","item_id"],"additionalProperties":false}` |

Resolve `source=catalog` to `catalog_product_id`; `source=credit` to
`credit_product_id`. Validate source and product again server-side, map the
confirmed draft to the correct store and existing credit customer, and never
accept barcode, price, checkout, customer reassignment, or arbitrary request URL
as tool input. For each write, confirmation must be a separate trusted
conversation event bound to the exact operation, item/quantity and cart state;
do not rely on an LLM-supplied boolean `confirmed`. Repeat confirmation after
changes or expiry. Use provider message IDs for retries/deduplication and surface
partial failure without presenting a failed write as success.

## 5. Business rules, security and rollout

1. **Read only:** product/stock, owner-scoped invoice detail/list, owner-scoped
   ledger and statement, employee's own attendance/advances. Document rendering
   is read-only with respect to business records but can create temporary files;
   apply storage, retention and access controls.
2. **Confirmation-required writes:** create a draft credit cart, add/update/remove
   cart lines. Show the customer, items and whole quantities, explicitly label
   the cart unpriced and not an invoice, then obtain confirmation. No checkout.
3. **Block:** creating/updating/deleting products, customers, POS carts, invoices,
   ledger entries, payments, stock, employee records, attendance, advances, leaves,
   salary, settings or devices; checkout, sale, refund, exchange, void or financial
   adjustment; barcode scanning or stock movement; impersonation, other customers'
   documents, other employees' attendance/advance, broad employee directories,
   admin data, raw SQL, arbitrary API calls or external URLs, unrelated questions
   outside the configured product/billing/cart/self-service scope. Refer to a human.
4. Verify provider webhook signatures, trusted sender and group context; reject
   revoked, ambiguous, expired and cross-tenant bindings. Do not send salary data
   in groups. Enforce object ownership on **every** result, including after
   pagination and at detail/render time. Lists using an upstream privileged account
   can include other customers; filter prior to serialization and pagination where
   possible. Never issue an unscoped ledger or salary request.
5. Limit fields, avoid cost/GPS/photos in bot responses, encrypt credentials and
   sensitive logs, use least privilege and short-lived links. A privileged shared
   JWT cannot itself provide customer or employee isolation. Guard against prompt
   injection in product names, invoice notes, documents and WhatsApp messages.
6. Preserve upstream HTTP errors, do not fabricate prices/totals/attendance, enforce
   range and integer validation, and respect emergency mask behavior and the
   product count estimate. Cap date windows/result sizes at the gateway; note
   POS filtered results and credit statements are not paginated upstream.
7. **Release gates:** decide the `bill`/`mt` mapping; build verified tenant/customer,
   group and employee mappings; implement ownership-enforcing gateway and atomic
   idempotent cart adapter; verify every endpoint's real JSON including conditional
   nested fields against an isolated test deployment; test cross-tenant, cross-group,
   cross-customer, employee-group, retries, expired credentials and partial writes.
   Confirm production base URL and operator-approved data projection. Until these
   gates are met, the proposed tools are not safe to expose.

### Inspection limitations

The exact field names and routes above come from source, not a live API/database
probe. JSON amounts, nullable source fields, dynamic nested structures, custom
renderers and all error branches should be contract-tested in a representative
deployment. Complete create/update payloads for all existing POS invoice variants
are not enumerated here: those writes are expressly blocked for this bot and the
source handlers/serializers are the authoritative specification. Similarly, no
invented JSON schema is supplied for an upstream PDF/image endpoint that does not
exist. This document is a design/inspection deliverable, not an implementation or
an assertion that the missing integrations already work.
