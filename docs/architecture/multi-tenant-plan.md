# Multi-Tenant Architecture and Delivery Plan

## 1. Planning baseline

This plan applies to the `deploy-multi-tenant` branch. Git branch names cannot contain spaces, so the requested branch name `deploy multi-tenant` was normalized to `deploy-multi-tenant`.

`pydeps` and Graphviz were selected as the dependency-graph tooling:

```bash
./temp_venv/bin/python -m pip install -r requirements_test.txt
./temp_venv/bin/pydeps backend \
  --noshow \
  --max-bacon 0 \
  --max-module-depth 3 \
  --only backend \
  --cluster \
  --rankdir LR \
  -o docs/architecture/backend-import-graph.svg
```

Generated artifacts:

- [backend-import-graph.svg](backend-import-graph.svg)
- [backend-import-graph.dot](backend-import-graph.dot)
- [backend-import-dependencies.txt](backend-import-dependencies.txt)

The graph includes models, views, serializers, services, management commands, tests, and cross-app imports. It is an impact map, not an authorization boundary.

## 2. Audit scope and current-state conclusion

The audit covered all current backend domain modules:

- 13 `models.py` files
- 17 view/API files, including all 3 `views_optimized.py` variants
- 11 `serializers.py` files
- Shared authentication, middleware, permissions, settings, cache, storage, URLs, signals, services, and management-command entry points
- Frontend token and local-storage behavior relevant to workspace switching

No reviewed model has a tenant key. No reviewed business endpoint establishes a shared-database tenant scope. A store or warehouse filter is currently an application filter, not a security boundary.

The main risks are:

1. Global primary-key, customer, supplier, barcode, invoice, purchase, and employee lookups.
2. Global natural-key uniqueness for codes, phone numbers, SKUs, document numbers, and names.
3. Cross-tenant relations accepted by serializers through implicit model fields or global relation querysets.
4. Reports and optimized endpoints aggregating records from every store/client.
5. Cache keys that collide by product, customer, store, barcode, report, or request filters without tenant identity.
6. Shared Azure/local media paths and hard-coded `mt-images`, `salary_book`, `waba`, and branding paths.
7. Singleton configuration (`SalaryBookSettings`) and hard-coded Manish Traders / `MTSHOP` behavior.
8. Device, vendor, WABA, MCP, background job, and management-command flows that can bypass a normal request token.
9. Global user groups and permissions that do not represent a group's tenant.

### 2.1 Review outcome

The original plan has the right security boundary and migration shape, but it is too broad to implement safely in large app-by-app batches. The revised delivery model is:

- **Tenant isolation is the first invariant, but implementation proceeds as vertical slices.**
- **Reports and financial totals are a named acceptance slice, not an end-of-project task.**
- **Every slice starts with a failing test and ends with a green, reconciled result.**
- **Existing report endpoints are extended before adding a new reporting product or data warehouse.**
- **One report-calculation service becomes the source of truth for summaries, totals, returns, date dimensions, customer-group dimensions, and detail rows.**
- **Optimized report code cannot independently reimplement the financial rules.**
- **No materialized aggregate tables, queues, or microservices are introduced until measured PostgreSQL performance proves they are needed.**

### 2.2 Functional and non-functional goals

Functional goals:

- A tenant can see only its own sales, returns, customers, groups, stores, inventory, credit, and reports.
- Manish Traders remains the first tenant and retains current behavior.
- Reports reconcile summaries, date rows, customer-group rows, and individual transactions.
- A report can show one day/range, one/all customer groups, one/all stores, and one/all tenant records.
- Returns reduce sales totals using documented rules and are visible separately.
- Platform administrators can onboard/deboard tenants and manage users, roles, groups, and permissions.

Non-goals for the first delivery:

- Database-per-tenant architecture
- A separate analytics service or data warehouse
- Physical PostgreSQL partitioning
- A rewrite of the frontend
- New accounting semantics for tax, COGS, or fiscal reporting not already represented in the models

Non-functional acceptance targets:

- Zero cross-tenant results in automated negative tests.
- Financial calculations use `Decimal`; API money values are fixed-decimal strings in new/changed report fields.
- A 90-day tenant report responds at p95 < 2 seconds before optimization-specific caches are added.
- Before production rollout, hot report queries have captured `EXPLAIN (ANALYZE, BUFFERS)`, query count, and tenant-scoped index-use evidence.
- Rollups reconcile exactly to source rows at the paisa/cent precision used by the tenant.
- Schema rollout is additive first and has a rollback rehearsal.
- Existing MT report payloads remain backward compatible while new fields are introduced.
- A failed report calculation fails explicitly and is observable; it never returns a success-shaped zero.

### 2.3 Reporting calculation contract

This contract must be approved in tests before reporting endpoints are changed.

| Metric | Required rule |
| --- | --- |
| Gross sales | Sum eligible POS and credit sale value by effective event date. For each included invoice, use the stored final `total` once. Include a `channel`/`source` breakdown so POS and credit can be shown separately or combined as `all`. |
| Discounts | Show stored invoice-level and line-level discounts as informational totals; never subtract them again from `Invoice.total`. If a line-level report is requested, use line totals and do not mix it with invoice-level gross in the same arithmetic. |
| Tax | Sum stored invoice-level tax for invoice totals. Use line-level tax only for explicitly line-level reports. |
| Return amount | Sum the authoritative return amount once: POS `ReturnItem.refund_amount`, replacement `InvoiceItem.line_total`, or `CreditReturn.total`. Credit notes, payments, ledger rows, and source invoices describe/settle the return but do not add a second negative sale amount. |
| Net sales | `gross sales - return amount`, plus only explicitly documented adjustments. |
| Invoice count | Count distinct eligible invoices, not joined rows. |
| Items sold | Sum eligible invoice-item quantities. |
| Items returned | Sum distinct return-item quantities that belong to included sale events. |
| Payments | Sum payment facts separately; payments do not replace invoice sales. |
| Outstanding/due | Sum the current eligible due amount, not cash received. |
| Profit | Report only when a source cost rule is defined. Counter, repair, replacement, and credit profit remain separate until a shared COGS contract is approved. |

Return sources must be modeled explicitly and reconciled:

1. `pos.Return` + `ReturnItem` + `CreditNote`
2. Replacement-return `Invoice` + `InvoiceItem` where `is_replacement_return=True`
3. `credit.CreditReturn` + `CreditReturnItem`
4. Refund/payment records only when a payment row is the authoritative financial event, never as a second copy of an already-counted return

Trade-in and exchange rules:

- `trade_in_credit`, exchange snapshots, and replacement-profit records are separate adjustments/profit facts.
- They reduce or offset net sales only when a corresponding authoritative return event is present and the test explicitly proves it is not duplicated.
- Legacy rows without a return event are reported as an `unreconciled_adjustment` amount and highlighted, not silently forced into returns.

Default sale eligibility:

- POS: include `paid`, `partial`, and `credit`; exclude draft, void, defective, and unresolved pending events.
- Credit POS: include open/non-void `CreditInvoice` records.
- Replacement-return invoices are excluded from gross sales and included once under returns.
- Repair invoices use the existing repair effective-date rule: delivery date for delivered jobs, with the current fallback behavior only while that behavior remains documented and tested.
- Pending wholesale invoices enter sales when finalized/cleared; use `pending_cleared_at` as the sale event date when present.
- Manual ledger payments are payment/receipt facts, not sales.

Return date rules:

- Normal POS returns: `Return.created_at` until a dedicated effective return date is introduced.
- Replacement returns: `Invoice.replacement_date`, falling back to `Invoice.created_at`.
- Credit returns: `CreditReturn.created_at`.
- Repair and other special flows declare an effective date before inclusion.

Customer-group rules:

- Assign `Ungrouped`/walk-in consistently when a customer or group is absent.
- Use sale-time and return-time group snapshots for historical reports; changing a customer's current group must not rewrite old reports.
- Add group snapshots to POS invoices, credit invoices, POS returns, and credit returns. Backfill each existing MT record from its linked customer group, with `Ungrouped` for missing/unresolvable historical data.
- A group/date row must reconcile to the same tenant-scoped source events as the overall summary.

Filters and dimensions:

- Inclusive `date_from` and `date_to` in the tenant's time zone
- `store_id`, or all stores
- `customer_group_id`, or all groups
- `group_by=date`, `group_by=customer_group`, or both
- Explicit platform-only `tenant_id`/`all_tenants`; ordinary tenant users cannot request another tenant
- Date buckets are returned for zero-activity days only when the UI explicitly requests `include_zero_days`

### 2.4 Proposed business-policy calls

These are the smallest consistent defaults derived from the existing code. They must be confirmed before Phase 1 is treated as final:

1. The combined report defaults to POS + credit sources (`all`), with `pos` and `credit` subtotals available. Existing `total_sales` remains backward compatible as the legacy POS field.
2. `gross_sales` and `net_sales` use final invoice totals, so tax and discounts are explanatory fields rather than repeated arithmetic inputs.
3. Returns use the item/return amount rules above; credit notes, ledger credits, replacement source invoices, and refund payments are not added a second time.
4. Historical customer-group reporting is immutable from the migration forward. Historical MT rows use a best-effort current-group backfill.
5. Ordinary reports use one documented event-date contract. The dashboard remains a separate operational KPI surface with its existing cash/UPI, delivery, pending-clearance, stock, and 11th–10th rules.
6. `outstanding/due` is an as-of-now balance, clearly labeled `outstanding_current`; it is not silently treated as historical period-end.
7. The hard-coded “Manish Traders Loss” exclusion becomes tenant reporting policy/configuration, with MT configured to preserve current behavior.
8. Profit remains split into counter, repair, replacement/exchange, and credit components; it is not combined into a single margin until each COGS/return basis is approved.

## 3. Target tenancy model

### 3.1 Data-partition strategy

Use a **shared PostgreSQL database with a logical row partition per tenant**:

- Every tenant-owned model receives a non-null `tenant_id`.
- Child rows receive `tenant_id` directly even when the parent also has one. This keeps common queries and indexes simple and makes accidental omissions easier to detect.
- Tenant is immutable after creation except through an explicit, audited platform migration.
- Global/reference data is restricted to a small, documented allowlist. Everything else is tenant-owned.
- Tenant-leading composite indexes are added to hot lookups and report filters.
- Natural keys that were globally unique become unique by `(tenant_id, natural_key)`.
- PostgreSQL physical partitioning is not the first migration. It can be evaluated later for genuinely large event/log tables after query-volume evidence; it would not replace application authorization or tenant FKs.
- PostgreSQL Row-Level Security is a later defense-in-depth phase after a dedicated non-superuser runtime role and connection-pooling/session-safe context are established.

This satisfies tenant isolation without introducing a separate database and connection per client.

### 3.2 New backend application: `platform_admin`

Create one Django application named `backend.platform_admin`. Avoid creating an app named `admin`, which would collide conceptually and operationally with `django.contrib.admin`.

The application owns:

- `Tenant` (the client/workspace)
- `TenantMembership` (user-to-workspace relationship)
- `TenantRole` (the tenant-scoped equivalent of a group)
- Tenant-specific role permission assignments
- Tenant-specific membership permission overrides
- Platform administration audit records
- Tenant onboarding/deboarding services and APIs
- Django admin registrations for platform operators
- Workspace switching and platform management endpoints

`Tenant` should include at least:

- Stable UUID and human-readable slug
- Legal/display name and short code
- Active/suspended state and onboarding/deboarding timestamps
- Primary contact
- Default currency/time zone
- Branding and settings references
- Configuration version for token/cache invalidation
- Migration status and optional plan/limits metadata

`TenantMembership` should include:

- User and tenant
- Active state
- Default-workspace flag
- Tenant roles and direct permission grants/denials where needed
- Joined/last-accessed timestamps
- Membership/token version used for revocation

The existing `core.User` remains global identity. A user may have memberships in more than one workspace. The existing global `user.groups` and `user.user_permissions` relationships remain only for compatibility during migration; they must not grant tenant authorization once the tenant permission service is active. Tenant users cannot be `is_staff` or `is_superuser` merely because they administer one client.

`TenantRole` is unique by `(tenant, name)`. It contains Django `auth.Permission` values or explicit platform-defined permission codenames, but the role itself and each assignment are tenant-scoped.

### 3.3 Tenant resolution

For normal JWT requests:

1. Login returns available workspaces and selects an allowed default workspace.
2. Access and refresh tokens contain `tenant_id`, `tenant_slug`, and a membership/config version.
3. Authentication verifies the tenant, membership, user, and configuration are still active.
4. Middleware derives `request.tenant` and stores it in a request-local context variable before any tenant-owned ORM access.
5. Tenant ownership never comes from a writable `tenant` request field or an ordinary `X-Tenant-ID` header.
6. A workspace switch issues a new tenant-scoped token only after membership validation.

Special authentication:

- ADMS devices resolve tenant from a unique device record before processing a punch or command.
- MCP credentials resolve to one explicit tenant; a platform-level service account uses separate, explicitly named endpoints.
- Vendor label access must use a signed, expiring, tenant-bound invitation token instead of accepting supplier and purchase IDs as the tenant boundary.
- Management commands require `--tenant=<slug>` unless the command is explicitly platform-wide and audited.

### 3.4 ORM and service-layer enforcement

Add reusable tenancy primitives:

- `TenantModel`, `TenantQuerySet`, and `TenantManager`
- Tenant-aware soft-delete managers that preserve deleted-row behavior
- A fail-closed policy for tenant-owned models used without request/job tenant context
- An explicit `all_tenants()` manager for platform administration, migrations, and audited jobs
- Helpers for tenant-scoped object lookup and relation validation
- Tenant-aware model mixins for automatic tenant binding
- A permission backend/service that resolves tenant-role and direct membership permissions

Tenant managers must cover both `objects` and soft-delete `all_objects`; bypass managers must never become the default for application request code.

### 3.5 Target architecture

```mermaid
flowchart LR
    Web["Workspace Web App"] --> API["Django / DRF"]
    Platform["Platform Admin UI"] --> PlatformAPI["platform_admin APIs"]
    Device["ADMS / Device"] --> DeviceAPI["Tenant Device Endpoints"]
    MCP["MCP / Service Client"] --> API

    API --> Auth["JWT + Tenant Resolver"]
    PlatformAPI --> Auth
    DeviceAPI --> DeviceMap["Device to Tenant Resolver"]

    Auth --> Context["Request Tenant Context"]
    DeviceMap --> Context
    Context --> Managers["Tenant Managers + Permissions"]
    Managers --> Services["Domain Services / Report Service"]
    Services --> DB[("PostgreSQL\nTenant-row isolation")]
    Services --> Cache[("Tenant-keyed Cache")]
    Services --> Storage["Tenant-keyed Files / Azure"]

    DB --> FactTests["Reconciliation + Tenant A/B Tests"]
```

### 3.6 Significant architecture decisions

| Proposed ADR | Decision | Main alternative rejected |
| --- | --- | --- |
| ADR-001 | One shared PostgreSQL database with `tenant_id` on tenant-owned rows. | Database-per-tenant: stronger accidental isolation, but much higher migration, operations, backup, and connection cost for the current scale. |
| ADR-002 | Resolve tenant from verified membership/token or registered device; never from a writable client tenant field. | Header-only tenant switching: simpler, but unsafe without repeated membership checks. |
| ADR-003 | Keep user identity global and roles/memberships tenant-scoped in `platform_admin`. | Put every user inside one tenant: blocks future shared users/platform work and duplicates identities. |
| ADR-004 | Build reports from transactional source rows through one tested service first. | Materialized aggregates/warehouse: faster later, but unnecessary complexity and reconciliation risk now. |
| ADR-005 | Keep the Django monolith modular by app/domain boundaries. | Premature microservices: increases deployment, transaction, identity, and observability complexity. |
| ADR-006 | Delay physical partitions and RLS until data volume and runtime-role constraints are proven. | Immediate partitioning/RLS: database correctness/security is valuable, but premature adoption complicates existing FKs and pooled request context. |
| ADR-007 | Containerize the application runtime on EC2 first while retaining the existing host PostgreSQL for the initial cutover. | Moving application, database files, schema, and tenancy in one release: too many failure/rollback dimensions and unnecessary connection/performance risk. |

### 3.7 Universal request and integration tenant resolution

Every request or job receives tenant context through exactly one of these resolvers. Authentication is not assumed to be middleware-only because DRF authenticates inside the view lifecycle.

| Entry surface | Tenant resolver | Compatibility and failure rule |
| --- | --- | --- |
| Normal Django/DRF API with bearer token | `TenantJWTAuthentication` | Legacy token without `tenant_id` is accepted during a feature-flagged transition only when the user has one active membership. Refresh reissues a tenant-scoped token. Ambiguous users must select a workspace. |
| Django session/admin | `TenantMembership` plus session workspace | Session workspace is validated on every request. Platform-admin routes use a separate platform context. |
| Login/register | Username/password plus tenant-invite/workspace selection | Old single-membership MT clients continue unchanged. Registration without an onboarding invite is disabled; it cannot create or attach a tenant. |
| Salary Book login/refresh | Same membership resolver with salary-book scope and password fingerprint | Existing 7-day/365-day legacy salary tokens retain the same behavior and resolve to the sole MT membership during transition. |
| MCP/service client | `ServiceCredential` mapped to exactly one tenant | One global service key cannot dynamically choose tenants. Platform-wide credentials use separate platform endpoints. |
| ADMS/ZKTeco device endpoints | Device serial/credential to tenant | Legacy `/iclock/*?SN=` resolves the MT device only when unambiguous. New tenants get a tenant-bound device credential/path; missing, unknown, suspended, or ambiguous devices cannot persist data. |
| WABA/OpenWA outbound API and scheduled tasks | WABA group/integration config to tenant | MT can use the existing environment URL/PAT only during compatibility; new tenants require tenant-owned provider configuration. Every message/log/dedupe/image query carries the tenant. |
| WABA/OpenWA inbound callback/webhook | Tenant route/credential + provider signature | The tenant slug alone is not authorization. Invalid signatures fail before object lookup; callback payload IDs are resolved only inside that tenant. |
| Vendor/purchase label endpoints | Expiring signed tenant-bound invitation | Existing `/vendor-purchases?supplier=<id>` links first use an MT-only legacy resolver only while one unambiguous supplier belongs to MT; every subsequent purchase/product lookup remains tenant-scoped. New links carry a signed tenant token. Revocation/expiry is authoritative. |
| Health/static public routes | Explicit `NoTenantData` or `AssetAccessPolicy` | Health/static assets expose no tenant records. Tenant media is served by an authorization/signature endpoint; the current shared unauthenticated `media/` route is removed from sensitive files. A legacy read fallback is read-only, tied to an MT file record, and cannot bypass the access policy. |
| Background jobs/management commands/signals | Explicit `tenant_context(tenant_id)` | Jobs require one tenant or audited `--all-tenants`. A tenant-owned manager fails closed without context. |

Enforcement is layered:

1. The resolver establishes `request.tenant` and a context variable.
2. Tenant-aware managers and services reject tenant-owned queries without context.
3. A global DRF permission or tenant mixin asserts that the resolved tenant exists for tenant-data endpoints.
4. Models, serializers, and related lookups validate `tenant_id` relationships.
5. Public/integration routes use their route-specific resolver and are explicitly allowlisted; `AllowAny` never means `TenantAny`.

This means every tenant-owned model has a tenant FK and every entry point has a resolver. Middleware is one resolver, not the only security control.

Completeness checks:

- A startup/test inventory assigns every concrete route to `JWT_TENANT`, `SESSION_TENANT`, `SERVICE_TENANT`, `DEVICE_TENANT`, `SIGNED_PUBLIC`, `PLATFORM`, or `NO_TENANT_DATA`.
- Any new URL with no classification fails a test.
- Any new concrete model with business data must inherit the tenant-owned base/mixin or be added to an explicit global/reference allowlist.
- Raw SQL, direct manager usage, signals, jobs, and management commands must show tenant context or an explicit platform bypass.

### 3.8 OpenWA/WABA application contract

The existing `waba` application continues to work after migration without retaining global MT behavior:

- Add `TenantWABAConfiguration` for provider base URL, token/secret reference, enabled events, time zone, branding, and fallback contact.
- Keep `WABAGroup`, `CustomerWABAGroup`, `CreditInvoiceSnapshot`, and `WABADispatchLog` tenant-owned.
- Replace global `INTRAFLOW_*` reads in dispatch services with `tenant.waba_config`. MT can inherit the existing environment values only during a documented compatibility window.
- Resolve all customer, employee, category, brand, stock, invoice, reminder, and group records through the tenant.
- Prefix dedupe keys with tenant identity and make uniqueness tenant-scoped.
- Dual-read/migrate existing MT dedupe keys at cutover so a completed pre-cutover send is not replayed by a tenant-prefixed key.
- Generate all stock, attendance, payment-reminder, and invoice-image content from tenant branding/data.
- Store WABA images under `tenants/<tenant_uuid>/waba/...`.
- Treat a provider response or webhook as untrusted. Validate tenant, signature/credential, event ID, dedupe, and payload relations before creating logs or side effects.
- `sync_mt_group_customers_and_employees` becomes a tenant-specific employee/group synchronization strategy; `MTSHOP` becomes MT configuration rather than a universal group.

## 4. Model and database impact

### 4.1 Classification and required model-file changes

| App | Tenant-owned/configuration models to partition | Special decisions |
| --- | --- | --- |
| `core` | `User` membership is externalized; `Setting`, `CustomNavLink`, `AuditLog` | Classify each setting/navigation link as tenant or platform. Audit records always have tenant attribution. Keep platform audit separate. |
| `locations` | `Store`, `Warehouse` | Convert `code` uniqueness to `(tenant, code)`. |
| `catalog` | `Category`, `Brand`, `Product`, `ProductVariant`, `Barcode`, `ProductComponent`, `BarcodeLabel`, `DefectiveProductMoveOut`, `DefectiveProductItem` | Decide whether `TaxRate` is shared. Convert global SKU/barcode/short-code/move-out-number rules. |
| `inventory` | `Stock`, `StockBatch`, `StockAdjustment`, `StockTransfer`, `StockTransferItem` | Add tenant-leading constraints and validate source/destination locations. Review nullable location uniqueness. |
| `parties` | `CustomerGroup`, `Customer`, `Supplier`, ledgers, reminders, personal/internal records | Convert group/name/phone/code uniqueness. Remove `MTSHOP` as a universal identity. |
| `purchasing` | `Purchase`, `PurchaseItem`, `PurchaseStockMovement` | Scope purchase numbers and supplier/location/product links. |
| `pricing` | `PriceList`, items, update logs, promotions | Scope names and all M2M product/category/brand associations. |
| `pos` | Sessions, carts/items, invoices/items, tags, repairs, payments, returns, credit notes, exchanges, expenses | Convert all document/session/repair identifiers; isolate replacement JSON IDs. Make lender default tenant data. |
| `credit` | Customers, collection events, products, carts/items, invoices/items, returns/items, payments, ledger | Convert document numbers and all linked customer/store/product references. |
| `salary_book` | Settings, employees, rules, leaves, attendance, advances, salary records/payments, holidays | Replace singleton `pk=1`; scope employee IDs, salary dates, source IDs, branding, coordinates, and photos. |
| `attendance` | Devices, mappings, events, commands | Device-to-tenant mapping is mandatory before any unauthenticated protocol response or command. |
| `waba` | Groups, customer links, snapshots, dispatch logs | Tenant-scope provider routing, JIDs, dedupe keys, images, and external dispatch. |
| `reports` | No concrete models | Every report queryset must use tenant-scoped source managers. |

### 4.2 Relationship integrity

Adding `tenant_id` alone is insufficient. The following relationships must enforce same-tenant ownership:

- Store/warehouse/product/variant in stock and purchase operations
- Supplier/store/warehouse in purchases
- Customer/customer-group and ledger/invoice/payment links
- Product/category/brand/tax references and catalog/WABA links
- Promotion, cart, invoice, invoice-item, return, and payment graphs
- Employee/customer and employee/attendance/device maps
- WABA group/customer/employee/invoice/reminder links
- User/membership/role/permission links

Enforcement occurs at all applicable layers:

1. Database composite uniqueness and tenant-leading indexes
2. Explicit relational validation in model/service helpers
3. Tenant-scoped serializer relation querysets
4. Tenant-scoped view base querysets and `select_for_update()` lookups
5. Isolation tests for deliberately supplied foreign-tenant IDs

### 4.3 Identifier and constraint migration

Convert these global uniqueness assumptions to tenant-local uniqueness:

- Store and warehouse codes
- Product and variant SKUs
- Barcode and short code
- Brand, customer-group, invoice-tag, and other configurable names
- Customer name/phone and supplier code
- Purchase, session, cart, invoice, transfer, return, exchange, credit-note, move-out, and repair numbers
- Employee IDs and salary/holiday uniqueness
- Internal-entry and salary-advance source IDs
- Settings keys and applicable singleton/config records
- Cache, dedupe, and import identifiers

The migration must first scan for duplicate values that will be valid in future separate tenants, then define a deterministic allocation/backfill strategy. Existing data is assigned to the first tenant, **Manish Traders (MT)**.

### 4.4 Tenant lifecycle

Onboarding performs a transactionally tracked workflow:

1. Create active/inactive tenant shell.
2. Create tenant configuration, default stores/warehouse only when supplied, tenant roles, and permissions.
3. Create/attach users and password state.
4. Seed categories/reference data only if the tenant policy requires copies.
5. Validate storage, device, WABA, and integration configuration.
6. Activate the tenant and emit an audit event.

Deboarding is a suspension, not immediate destructive deletion:

1. Mark tenant and all memberships inactive.
2. Revoke sessions through token/membership/config version checks.
3. Disable device commands, WABA dispatch, webhooks, jobs, and scheduled work.
4. Preserve data for retention/audit.
5. Export or legally erase data only through a separately authorized workflow.

### 4.5 Zero-recreate migration for the existing deploy branch

Existing deploy users and data must be adopted, not replaced.

Migration guarantees:

- Preserve every existing `core.User` primary key, username, password hash, email/phone, profile, `is_active`, staff/superuser flags, and password version.
- Preserve every existing `auth.Group` name and membership for MT during compatibility. Copy/translate the effective assignments into tenant-scoped roles/memberships without changing existing user passwords.
- Create one tenant named **Manish Traders (MT)** and assign every current tenant-owned row to it.
- Preserve all current business primary keys and foreign keys; add nullable `tenant_id` columns before setting non-null constraints.
- Assign every current store, warehouse, customer, product, invoice, return, employee, device, WABA group, cacheable item, file reference, and integration record to MT.
- Existing JWT access and refresh tokens continue to work only long enough for a configured compatibility window. They resolve to MT when the user has one active membership.
- The next successful login or refresh emits a token with `tenant_id`; old clients do not need a tenant header or immediate code change for the MT-only phase.
- A user with multiple active workspaces can no longer use an old token silently. The API returns a workspace-selection requirement, and the refreshed session must name a tenant.
- Existing WABA/OpenWA environment credentials are copied into MT's configuration with secret references; no provider messages are lost during cutover.
- Existing ADMS devices, serials, pending devices, logs, and commands are assigned to MT. The old `/iclock/*` URLs remain valid during migration.
- Existing vendor label links continue only under an explicit MT legacy policy and are exchanged for signed tenant links at the first safe cutover.
- Existing media paths remain readable through a compatibility resolver while new writes use the tenant path.

Staged deploy procedure:

1. Deploy additive `platform_admin` and nullable `tenant_id` schema changes while the deploy branch remains operational.
2. Run an idempotent `adopt_existing_tenant` migration/command that seeds MT, creates memberships, maps groups/roles, and backfills rows in validated batches.
3. Verify row counts, nulls, relationships, user counts, password hashes, report totals, device counts, and WABA records.
4. Deploy tenant-aware authentication/managers in shadow mode with legacy-token and MT fallback enabled.
5. Migrate WABA/provider and file configuration to MT while retaining read compatibility.
6. Deploy fail-closed tenant enforcement after the shadow log proves no unscoped request/job path.
7. Disable legacy-token, global WABA-config, legacy label-link, and global media fallbacks only after old clients refresh or reach the announced cutoff.

ADMS compatibility is constrained:

- Serial number resolves a tenant only after the device record is accepted and the request also matches an MT trusted ingress policy, such as a configured source CIDR/static address or authenticated reverse proxy.
- Auto-approved unknown devices remain disabled for multi-tenant and compatibility production traffic.
- New tenants use a tenant/device credential, tenant-specific ingress hostname/path, or authenticated gateway. Unknown/pending devices cannot write or receive commands.
- A spoofed known serial that fails the device credential/trusted-ingress check is denied even if it matches an MT device row.

Vendor compatibility is constrained:

- The old supplier-only frontend URL is supported for MT by a legacy resolver that returns the unique MT supplier.
- If a supplier ID is missing, ambiguous, disabled, or belongs to another tenant, the request fails; it is never searched across tenants.
- Existing purchase detail/label requests remain restricted to purchases of that resolved supplier and tenant.
- The frontend receives a signed vendor invitation after the authenticated admin creates/copies the link; old URLs expire on the announced cutoff.

Rollback properties:

- The additive columns and MT backfills can remain while old deploy code runs.
- Old Django code must continue ignoring the extra columns and platform tables.
- Passwords and global auth rows are never deleted by the tenant migration.
- WABA and device compatibility configuration remains available for rollback.
- Any irreversible cleanup (global unique constraint removal, old media removal, legacy token disablement) is a separate reviewed phase after the rollback window.

### 4.6 DBA review: query performance and maintainability

Current-schema baseline from Django metadata:

- 78 concrete domain models
- 56 explicit `Meta.indexes`
- 7 named `Meta.constraints`
- 37 non-primary-key unique fields/relations in addition to automatic primary-key indexes
- Extensive automatic foreign-key indexes, but several hot report paths rely on single-column or global indexes
- Many report and list queries use `created_at__date`, `updated_at__date`, or `pending_cleared_at__date`; PostgreSQL cannot use an ordinary timestamp b-tree index efficiently for a date cast/expression
- `Stock`/`StockBatch` nullable location uniqueness and many document/natural unique fields do not yet encode tenant ownership
- Soft-delete uniqueness and database constraints are inconsistent because soft-deleted rows still occupy globally unique fields in some models

#### 4.6.1 Index design rules

Use these rules for every new index:

1. Start with `tenant_id` for tenant-owned query paths.
2. Put equality dimensions next: customer, store, status, event type, supplier, or payment method.
3. Put range/order fields last: `created_at`, `paid_at`, `purchase_date`, `pending_cleared_at`, or event time.
4. Use descending order only when it matches the primary UI query; PostgreSQL can scan a simple b-tree backwards, so avoid duplicating ascending/descending indexes.
5. Add a new index only when a production-style `EXPLAIN (ANALYZE, BUFFERS)` or repeated query-count test justifies it.
6. Prefer one useful composite index to several overlapping single-column indexes.
7. Use partial indexes only for stable high-value subsets such as active/non-void records.
8. Do not index low-cardinality `status`, `tag`, or boolean columns alone after tenant scope; pair them with the date/key dimension.
9. Keep foreign-key and uniqueness indexes even if not explicitly listed in `Meta.indexes`.
10. For append-only attendance/dispatch/audit logs, consider BRIN or physical partitioning only after table-volume and ingestion-rate evidence.

#### 4.6.2 High-value query paths

The first tenant-aware indexes to validate are:

| Models | Candidate tenant-leading path | Reason |
| --- | --- | --- |
| POS `Invoice` | `(tenant, created_at)`, `(tenant, store, created_at)`, `(tenant, customer, created_at)`, `(tenant, status, created_at)` | Sales summary, invoice lists, customer summaries, reports, exports. |
| POS `Invoice` | `(tenant, pending_cleared_at)`, `(tenant, replacement_date)` partial where non-null | Wholesale clearance and replacement-return dates. |
| POS `InvoiceItem` | `(tenant, invoice)` and existing barcode/product paths only if `EXPLAIN` shows benefit; `InvoiceItem` has no `created_at` | Invoice detail/aggregation through a tenant-scoped parent. |
| POS `Payment` | `(tenant, created_at)`, `(tenant, payment_method, created_at)` | Payment date ranges and method breakdowns. |
| POS `Return` / `CreditReturn` | `(tenant, created_at)`, `(tenant, customer, created_at)`, `(tenant, status, created_at)` | Date/group return reports and customer histories. |
| Credit invoice/payment/ledger | `(tenant, customer, created_at/paid_at)`, `(tenant, status, created_at)` | Credit statements and report reconciliation. |
| Catalog `Product` / `Barcode` | `(tenant, sku)`, `(tenant, barcode)`, `(tenant, short_code)`, `(tenant, tag, product)` | Natural-key lookups and inventory status. |
| Inventory `Stock` / `StockBatch` | `(tenant, store, product)`, `(tenant, warehouse, product)` with location-specific unique constraints | Stock list, lookup, transfer, and nullable-location integrity. |
| `Purchase` | `(tenant, supplier, purchase_date)`, `(tenant, status, purchase_date)` | Supplier lists, report ranges, workflow queues. |
| Parties ledgers | `(tenant, customer, created_at)` for each ledger type | Running balance and customer detail pages. |
| Salary `Attendance` / leave / payment / advance | Tenant-leading employee/date indexes | Calendar, payroll, attendance, and report ranges. |
| Attendance device events/commands | `(tenant, device, punch_datetime)` and `(tenant, device, status, id)` | Event import and pending command polling. |
| WABA dispatch logs | `(tenant, event_type, created_at)`, tenant-scoped partial/unique dedupe key | Dispatch history, audit, retry, and dedupe. |
| Core audit log | `(tenant, created_at)`, `(tenant, action, created_at)`, `(tenant, object_reference)` | Operational audit search. |

Existing indexes are not added blindly. Compare each candidate with automatic FK/unique indexes and remove redundant explicit indexes only after checking `pg_stat_user_indexes` in a representative production-like workload.

#### 4.6.3 Make date ranges indexable

Replace:

```python
created_at__date__gte=date_from
created_at__date__lte=date_to
```

with a shared tenant-time-zone helper:

```python
created_at__gte=start_of_day
created_at__lt=start_after_end_date
```

The same rule applies to `pending_cleared_at`, `paid_at`, `voided_at`, and other timestamp filters. Real `DateField` values such as `purchase_date`, `expense_date`, and `delivery_date` remain direct range filters.

For grouped day reports, use `TruncDate` only after the range is applied to a bounded timestamp range; do not use the truncated expression as the primary range predicate.

#### 4.6.4 Database constraints and data integrity

Add constraints in validated stages, starting with checks on a migrated copy:

- Tenant-scoped natural-key uniqueness for codes, SKUs, barcodes, phones, invoice/return/document numbers, settings keys, holidays, employee IDs, event hashes, and dedupe keys.
- Same-tenant relation validation and direct `tenant_id` on every child table. Add composite foreign keys in PostgreSQL migrations for critical parent-child graphs when the parent has a unique `(tenant_id, id)` key; use application validation for the remaining relations where composite FKs would create unacceptable lock/complexity cost. Do not rely on ORM checks alone for invoice/payment/return/WABA/device paths.
- Exactly one stock location: store XOR warehouse for `Stock` and `StockBatch`.
- Conditional uniqueness for stock: one set of constraints for store rows and another for warehouse rows; this avoids PostgreSQL `NULL` equality allowing duplicate logical rows.
- Null variants require the same treatment as null locations. Use PostgreSQL 15+ `NULLS NOT DISTINCT` unique constraints when the production version supports it; otherwise create explicit partial unique indexes for null and non-null `variant_id`, combined with store/warehouse variants.
- Active-row uniqueness where soft delete is enabled, for example `(tenant, natural_key)` where `deleted_at IS NULL`; explicitly decide whether deleted rows must remain globally reserved.
- Non-negative quantity/amount checks only on models where the domain disallows negatives; adjustment/refund models must retain their explicit sign semantics.
- Valid money totals and return quantity/value checks where existing workflows can establish a deterministic invariant.
- `CustomerGroup`, customer, product, device, WABA, and report snapshots cannot reference another tenant.
- JSON snapshots must remain immutable after financial finalization; if a JSON path becomes a frequent filter, promote it to an indexed column or add a measured GIN index rather than guessing.

Constraint rollout:

1. Add nullable field or compatibility path.
2. Detect invalid/duplicate rows with a dry-run command.
3. Backfill and report exceptions.
4. Add a `NOT VALID` check/foreign key or a `CREATE UNIQUE INDEX CONCURRENTLY` for conditional/partial uniqueness, as appropriate.
5. Validate during a planned low-traffic window.
6. Remove old global constraints after rollback verification.

#### 4.6.5 Soft delete and archival behavior

- Soft-delete managers must filter both tenant and `deleted_at`.
- `all_objects` must remain an explicit bypass requiring tenant or platform context.
- Natural keys should be either conditionally unique among active rows or consistently reserved across deleted rows; document one rule and test it.
- Archive high-volume append-only attendance, audit, dispatch, and notification records only after retention requirements are approved.
- Archive by tenant and effective date so queries remain tenant-local and backup/restore stays predictable.

#### 4.6.6 Migration and maintenance operations

- Build indexes concurrently in separate non-atomic PostgreSQL migrations after large backfills; never hold a broad table lock during normal traffic.
- For partial/conditional unique indexes and tenant-scoped dedupe indexes, use `CREATE UNIQUE INDEX CONCURRENTLY` migrations. Django's `NOT VALID` syntax applies to check and foreign-key constraints, not ordinary unique constraints; do not pretend a normal unique constraint migration is lock-free.
- Add composite foreign keys in `NOT VALID` form, then `VALIDATE CONSTRAINT` after confirming cross-tenant references are absent.
- Run `ANALYZE` after each major backfill so the planner sees the new tenant cardinalities.
- Capture `EXPLAIN (ANALYZE, BUFFERS)` for representative tenant A/B report queries before adding/removing indexes.
- Enable/query `pg_stat_statements` and `pg_stat_user_indexes` in the deployment environment for the highest-cost statements and unused-index review.
- Avoid `REINDEX` or large `VACUUM FULL` during normal operation; monitor table/index bloat and schedule maintenance.
- Keep autovacuum aggressive enough for high-churn carts, logs, cache/table-backed state, and attendance events; tune only from observed table statistics.
- Set `work_mem`/maintenance configuration at the role/session or deployment layer, not globally from a request.
- Use query-count tests plus targeted index checks; response time alone does not prove an index is useful.

#### 4.6.7 Maintainable model structure

- Centralize tenant ownership in one base model/mixin and one manager/queryset implementation.
- Keep same-tenant relation validation in a shared helper, not duplicated custom `clean()` code in every app.
- Use explicit model services for invoice, return, report, stock, and WABA transitions so totals and ownership are written once.
- Avoid adding a global “utility model” for unrelated domains; the Django app boundaries remain.
- Add tenant-aware generated identifiers in one shared sequence/utility where document numbers need retry-safe allocation.
- Prefer snapshot fields for immutable report history over repeatedly resolving current customer/group names.
- Keep provider credentials and secret references out of ordinary row payloads/logs.

## 5. View and serializer conversion plan

### 5.1 Required endpoint pattern

Every tenant business endpoint must:

1. Authenticate a user/service/device or validate the explicit public/integration credential.
2. Establish a verified tenant context through the route's resolver.
3. Start all model lookups from tenant-scoped querysets.
4. Scope related IDs from request data before validation or mutation.
5. Bind tenant and actor fields server-side.
6. Perform writes in the tenant-aware service/transaction.
7. Emit audit data containing tenant identity.
8. Use tenant-qualified caches and storage paths.

The result must be a 404 or equivalent for foreign-tenant object IDs; it must not reveal existence.

An endpoint using `AllowAny` is reviewed as a public boundary, not exempted:

- Login/refresh uses account membership resolution.
- Health exposes no tenant rows.
- Device/WABA callbacks require device/provider credentials and signatures.
- Vendor/public links are signed, expiring, and tenant-bound.
- Registration requires a tenant onboarding invitation.
- Static and tenant media are not served as unscoped local paths.

### 5.2 App-by-app audit conversion matrix

| App | Current view impact | Current serializer impact |
| --- | --- | --- |
| `core` | Auth/token, user admin, settings, audit, search, navigation, emergency mask all need explicit platform-vs-tenant classification. | User privilege fields, settings, audit visibility, and navigation `user_ids`/`group_ids` require strict tenant validation. |
| `locations` | Store cache and warehouse CRUD must be tenant-scoped. User group visibility is replaced/supplemented by membership roles. | Store/warehouse uniqueness and creation must be tenant-bound. |
| `catalog` | Categories/brands/taxes may be shared only by policy; all products, barcodes, defective flows, labels, global search, and caches require tenant scope. Optimized product code must be kept behaviorally identical. | Scope all product/category/brand/WABA relation querysets; validate nested barcode/component/barcode-move-out ownership. |
| `inventory` | Stock list, batch, adjustment, and transfer reads/writes require same-tenant location and product validation. Optimized cache keys currently omit tenant. | Scope every product/variant/store/warehouse relation and bind creator. |
| `parties` | Customer/ledger/payment/internal-ledger routes, `MTSHOP` behavior, lists, and caches require tenant scope. | Customer, supplier, ledger, invoice, payment, reminder, and internal-entry relation querysets require tenant checks. |
| `purchasing` | Purchase/vendor/finalize/cancel/label/redistribution paths require tenant ownership validation for every related object; defaults cannot use global “first” rows. | Large custom create/update paths contain repeated manual ID lookups. All must use tenant context and reject foreign IDs. |
| `pricing` | Price lists, promotions, and bulk-update logs/operations require tenant scope. | Product, variant, customer-group, category, brand, and actor fields require binding and validation. |
| `pos` | The highest-impact module: carts, invoices, returns, repairs, payments, replacements, expenses, OTPs, and caches all require route-by-route conversion. | Cart, invoice, customer, payment, return, tag, repair, credit-note, and session relationships must be tenant-consistent. |
| `credit` | Customer resolution, invoices, carts, returns, payments, ledgers, images, and `select_for_update()` paths require tenant-scoped locking. | Global product/customer/store/payment relation querysets and “Credit” group `get_or_create` must be tenant-local. |
| `reports` | All summaries, dashboard KPIs, detail lists, profit reports, caches, and optimized variants require tenant predicates at every base/aggregate query. | No serializers today; future response helpers still receive tenant-scoped data. |
| `salary_book` | Login, employee files/reports, attendance, salary, holidays, advances, branding, and settings require tenant scope and password/token revocation behavior. | Settings singleton, employee creation, employee relations, attendance, salary, leave, advances, and holiday creation require tenant binding. |
| `attendance` | Unauthenticated device routes must resolve device to tenant; API device administration/commands/mappings require tenant/platform authorization. | API views currently construct payloads without serializers; request validation must use the same tenant guard. |
| `waba` | Groups, OpenWA/IntraFlow configuration, employee sync, notifications, stock/reminders, invoice media, callbacks, and external dispatch must all be tenant-bound before side effects. MT can read legacy provider environment settings only during compatibility. | Customer/group/employee/invoice/payment-reminder/log relation fields require strict same-tenant validation; provider config, dedupe keys, snapshots, and logs carry tenant. |

The optimized variants are not optional:

- `catalog/views_optimized.py`
- `inventory/views_optimized.py`
- `reports/views_optimized.py`

`catalog` and `inventory` each get an independent tenant-isolation and normal/optimized parity test. `reports/views_optimized.py` is the dashboard implementation and has no current normal twin, so it is guarded by golden KPI fixtures and before/after response comparison instead of a fictional parity endpoint. Shared financial-sale rules are tested separately from specialized dashboard KPIs.

### 5.3 Serializer rules

- Do not expose `tenant` as a normal writable field.
- Make `created_by`, `updated_by`, and similar actor fields read-only/server-bound.
- Replace global `PrimaryKeyRelatedField` and manual manager lookups with tenant-scoped querysets.
- Reject missing and foreign IDs rather than silently dropping them.
- Make tenant identity immutable in `update()`.
- Rebuild serializer context maps from tenant-scoped base querysets.
- Add same-tenant validation to every relation and M2M assignment.
- Keep client-provided workflow state to the minimum required; server owns financial/status transitions.

### 5.4 Reporting service boundary

Use one service boundary under `backend.reports`:

- Parse and validate tenant-scoped report filters once.
- Resolve the eligible source event/querysets once.
- Apply tenant, store, customer-group, status, and effective-date filters in one place.
- Return an internal typed result containing summary, date rows, group rows, and source counts.
- Let paired normal/optimized endpoints serialize the same result shape. Dashboard-only optimized code consumes shared tenant/filter primitives but retains its specialized KPI contract.
- Keep endpoint-specific presentation helpers, but not separate financial formulas.

Preferred first implementation:

1. Extract calculation functions from `reports/views.py` and `reports/views_optimized.py` only when a failing test demonstrates the existing shape.
2. Preserve current endpoint paths and response fields.
3. Add `gross_sales`, `return_amount`, `net_sales`, `items_returned`, `daily_breakdown`, `customer_group_breakdown`, and combined `customer_group_date_breakdown`.
4. Optimize only after query-count/timing tests identify a problem.

This is intentionally not a new BI framework.

## 6. Cross-cutting systems

### 6.1 Cache

All current keys must include tenant identity:

- Store/customer/product cache keys
- Barcode and short-code keys
- Product, stock, purchase, dashboard, stock-alert, report, and list keys
- Emergency-mask/configuration keys
- OTP, debounce, and invalidation lock keys

Invalidate only the affected tenant namespace where possible. Global cache flush remains a platform operation.

### 6.2 Files and external services

Use tenant namespaces such as:

```text
tenants/<tenant_uuid>/products/
tenants/<tenant_uuid>/salary-book/profiles/
tenants/<tenant_uuid>/salary-book/attendance/
tenants/<tenant_uuid>/waba/credit-invoices/
tenants/<tenant_uuid>/custom-nav/
```

Migrate existing Manish Traders media before removing legacy path compatibility. WABA provider configuration, Azure label generation, device integrations, and future provider credentials are tenant configuration, not global environment-only assumptions.

### 6.3 Logging and audit

Add structured tenant ID/slug to:

- Django request logs
- Database/query diagnostics that are safe to log
- Cache misses/invalidation
- Background jobs and management commands
- External WABA/device/Azure calls
- Security and permission failures

Never log access tokens, service keys, passwords, full payment/provider payloads, or personal photos.

### 6.4 Background and maintenance code

Review all management commands, signals, sync services, and helper modules shown in the dependency graph. Each operation must accept either:

- One explicit tenant, or
- An explicit `--all-tenants` mode that enumerates tenants and isolates each iteration

Platform-wide shortcuts such as `clear_data`, stock/barcode repair, employee sync, attendance repair, and payment/ledger reconciliation require confirmation and dry-run behavior before broad operation.

## 7. Platform admin product

### 7.1 Required administration operations

The `platform_admin` API and Django admin provide:

- Onboard a tenant
- Suspend/deboard a tenant
- Reactivate a tenant
- View tenant health, migration/integration state, user count, and last activity
- Enter/switch a workspace with a short-lived, audited platform-admin session
- Create, activate, deactivate, and password-reset users in an eligible tenant
- Attach/detach a user from a tenant
- Add, rename, and remove tenant roles/groups
- Assign and remove roles to/from a tenant membership
- Grant/revoke direct permissions in a tenant
- View and export tenant audit history
- Trigger a tenant export or erase workflow only with elevated confirmation

Tenant admins can manage only their active tenant. Platform admins can manage all tenants. Tenant role names and Django model permissions are displayed in a permission matrix grouped by module/action.

### 7.2 Password and session behavior

- Reset endpoints require platform/tenant-admin permission and an audit reason.
- A reset invalidates that user's tenant membership tokens and all refresh-token continuations.
- Inactive tenant or membership immediately causes authentication failure even when a JWT is otherwise valid.
- Do not permit the client to reset or raise its own global privilege flags.

### 7.3 Suggested endpoint groups

```text
/api/v1/platform/tenants/
/api/v1/platform/tenants/<uuid>/activate/
/api/v1/platform/tenants/<uuid>/deboard/
/api/v1/platform/tenants/<uuid>/workspace-session/
/api/v1/platform/tenants/<uuid>/memberships/
/api/v1/platform/tenants/<uuid>/users/<id>/password/
/api/v1/platform/tenants/<uuid>/roles/
/api/v1/platform/tenants/<uuid>/permissions/
/api/v1/platform/audit/
```

Use UUIDs in platform-admin URLs and avoid exposing sequential tenant IDs as authority.

## 8. Frontend impact

The frontend is part of the rollout, even though the first audit focused on backend surfaces:

- Include workspace metadata and tenant role/permissions in `/auth/me/`.
- Offer workspace selection after login when a user has multiple active memberships.
- Store the active tenant alongside tokens.
- Namespace token/draft/filter/cart keys by tenant and clear tenant-local data during workspace switch.
- Send no client-writable tenant field on ordinary API requests; use the signed tenant token.
- Retry token refresh with the original tenant only and reject token/response tenant mismatch.
- Hide or disable features based on tenant permissions, while the backend remains authoritative.
- Add a platform admin UI for onboarding, clients, users, password resets, roles, permissions, and audited workspace entry.
- Update branding, CORS, origin selection, local settings, export preferences, and generated documents to use tenant configuration rather than MT-specific values.

## 9. TDD phase plan

Each phase follows the same sequence:

1. Write the smallest failing unit/API/isolation test for the phase.
2. Run it and record the failure.
3. Implement the minimum code/migration/service change to make it pass.
4. Refactor duplicated logic only while tests remain green.
5. Run the phase regression suite and migration checks.
6. Merge only after the phase exit tests pass.

This avoids one large migration branch whose failures are difficult to localize.

### Phase 0 — Baseline, graph, and local test database (current deliverable)

Completed:

- Branch: `deploy-multi-tenant`
- `pydeps`/Graphviz impact graph
- Local PostgreSQL database `inventory_manager_mt_test`
- Current Django migrations applied
- Baseline Django checks and focused test execution

Remaining before product work:

- Capture current report response samples for MT.
- Run the full existing backend suite and record any pre-existing failures.
- Record query count/timing baselines for sales, dashboard, returns, and customer reports.
- Capture PostgreSQL plans/statistics for the current hot reports on a representative MT dataset.
- Add a backup/restore and migration rollback runbook.
- Build a Docker image/Compose smoke test against a restored copy before changing the EC2 runtime.

**Exit gate:** reproducible baseline, graph, local DB, and recorded MT report snapshots.

### Phase 1 — Reporting contract and golden TDD fixture

Write tests and fixtures before changing schemas or report code.

Golden dataset:

- Tenants A and B with identical-looking IDs/names where practical
- At least two stores per tenant
- Customer groups `Retail`, `Wholesale`, and one ungrouped customer
- Sales on two dates, including start/end date boundaries
- Paid, partial, credit, draft, and void invoices
- Cash, UPI, and mixed payment sales
- Separate POS and `CreditInvoice` rows with expected combined `all` totals
- Normal POS partial/full returns
- One replacement return
- One credit-sale return
- A void return where supported
- A customer moved between groups to test historical grouping
- Decimal/rounding edge cases
- A repair invoice and a pending invoice to prevent accidental inclusion

Tests:

- Exact expected Decimal totals for gross sales, returns, net sales, item counts, tax, discount, payment, and due.
- Daily, customer-group, and customer-group-by-date rows reconcile to the same summary.
- Tenant B records never enter Tenant A's result.
- `date_from == date_to` is inclusive in the tenant time zone.
- Invalid dates and date ranges fail with a 400 response.
- Current MT payload fields remain present.
- Existing dashboard KPIs remain under their specialized operational rules.

**Exit gate:** the metric contract is executable as tests and all intended ambiguities have a single documented rule.

### Phase 2 — `platform_admin` and tenant context, still backward compatible

TDD order:

1. Tenant/Membership/Role/Permission model tests.
2. MT seed/backfill tests.
3. Existing-user preservation tests: unchanged ID, password hash, username, groups, permissions, and existing JWT/refresh behavior.
4. Login/workspace token and deactivated-membership revocation tests.
5. Legacy Salary Book refresh tests: sole-membership MT upgrade, ambiguous membership rejection, inactive membership rejection, scope preservation, and password-fingerprint invalidation.
6. Tenant context/middleware/resolver tests for JWT, session, service, device, WABA, public link, and background-job paths.
7. Password/group/permission platform-admin API tests.
8. Platform audit tests.

Implementation:

- Add `backend.platform_admin`.
- Seed Manish Traders.
- Add tenant-aware roles, groups, and memberships.
- Add token claims and tenant context.
- Add the temporary single-membership legacy JWT resolver and refresh upgrade.
- Keep existing APIs using MT-compatible behavior until business tables are migrated.

**Exit gate:** existing deploy users log in without recreation/password reset, old sole-membership tokens resolve to MT, refreshed tokens contain tenant identity, inactive tenant/membership is rejected, and no business data is claimed tenant-safe yet.

### Phase 3 — Reporting-critical schema partition

Add nullable columns, backfill to MT, validate, then enforce non-null and tenant-aware constraints in small migration bands.

The compatibility command is idempotent and preserves all existing primary keys, user password hashes, business relationships, file references, device identities, and WABA/provider state. Every tenant-owned app is migrated; the reporting-critical bands are first, not the final scope.

DBA work in this phase:

- Run duplicate/null/constraint preflight queries before each backfill.
- Add tenant FK/indexes in additive, dependency-safe migrations.
- Use concurrent index builds for production-sized tables.
- Validate location, natural-key, relation, and soft-delete constraints before removing legacy global constraints.
- Run `ANALYZE` after each large backfill.

Band 3A — dimensions:

- `Store`
- `Warehouse`
- `CustomerGroup`
- `Customer`

Band 3B — product/sale sources:

- `Product`, `ProductVariant`
- POS `Invoice`, `InvoiceItem`, `Payment`
- Sale-time customer-group snapshot on POS invoices

Band 3C — return sources:

- POS `Return`, `ReturnItem`, `CreditNote`, `Exchange`
- Replacement-return invoice metadata
- Return-time customer-group snapshot on POS returns

Band 3D — credit:

- `CreditCustomer`, `CreditInvoice`, `CreditInvoiceItem`
- `CreditReturn`, `CreditReturnItem`, `CreditPayment`, ledger records
- Sale-time customer-group snapshot on credit invoices
- Return-time customer-group snapshot on credit returns

Tests at every band:

- Existing MT records are assigned once and no rows remain null.
- User IDs/password hashes and all current group/permission assignments are preserved.
- Tenant A/B can reuse tenant-local natural keys.
- Same-tenant relation creation succeeds; cross-tenant relation creation fails.
- Migration is reversible or has a documented restore point.
- Report fixture records can be queried through tenant-scoped managers only.

**Exit gate:** reporting-critical models are tenant-scoped and all relation/isolation tests pass, with MT row counts unchanged.

### Phase 4A — Tenant-safe totals and summary

Start with the smallest report slice:

1. Add failing API tests for MT-compatible `sales-summary` totals.
2. Scope base invoice/store/customer querysets.
3. Add the shared report filter parser.
4. Add gross sales, invoice count, items sold, average order, discount, tax, payment, and due fields.
5. Return `source=pos`, `source=credit`, and `source=all` totals without double counting.
6. Preserve current `total_sales` for compatibility.

**Exit gate:** summary totals match the golden fixture for tenant A/B and all breakdown totals reconcile to source rows.

### Phase 4B — Date-wise and customer-group summaries

1. Add failing tests for daily and customer-group dimensions.
2. Return `daily_breakdown`, `customer_group_breakdown`, and combined date/group rows.
3. Add an `all` mode and zero-day behavior.
4. Scope group IDs and stores before lookup.
5. Update the Reports page filters after the API contract is green.

**Exit gate:** switching date, group, store, or `all` changes only the intended dimension and never the tenant boundary.

### Phase 4C — Returns and net sales

1. Add failing fixture tests for normal, replacement, and credit returns.
2. Add a return normalizer that classifies source, effective date, group, customer, amount, quantity, and source ID.
3. Mark double-count risks in tests before combining sources.
4. Add `return_amount`, `items_returned`, `return_count`, `net_sales`, and `returns_breakdown`.
5. Add date/group return rows and reconcile `gross_sales - return_amount = net_sales`.

**Exit gate:** every return appears once, void/draft returns are excluded, and group/date net-sales rows reconcile exactly.

### Phase 4D — Report parity, dashboard regression, and performance

1. Use paired normal/optimized parity for catalog and inventory endpoints where both exist.
2. For `reports/views_optimized.py`, compare the tenant-scoped result with captured MT golden KPIs; do not invent a non-optimized twin.
3. Make ordinary report endpoints share one financial calculation service.
4. Add tenant-qualified cache-key tests and invalidation tests.
5. Replace `__date` predicates with tenant-time-zone timestamp ranges.
6. Measure p95/query count before and after optimization.
7. Capture `EXPLAIN (ANALYZE, BUFFERS)` and add tenant-leading indexes only for measured slow filters.
8. Remove redundant indexes only after production-like usage confirms they are unnecessary.
9. Keep the UI on a route only after its corresponding parity/golden test is proven.

**Exit gate:** paired outputs are equal, dashboard golden KPIs remain correct, no cache crosses tenants, and the performance target is met or a follow-up optimization is explicitly recorded.

### Phase 5 — Remaining transactional modules

Use the same vertical TDD pattern for:

- `catalog`, `pricing`, `inventory`, `purchasing`
- Remaining POS/cart/invoice workflows
- Remaining credit and party-ledger workflows

Each app gets:

- Failing tenant isolation test
- Failing cross-tenant relation test
- Migration/backfill test
- Serializer relation test
- Read/write API test
- Cache/storage test when applicable

**Exit gate:** every current API domain returns 404/denied for foreign-tenant object IDs and has no unscoped manager path.

### Phase 6 — Device, WABA, MCP, files, commands, and jobs

Add isolated tests for:

- ADMS serial-to-tenant resolution
- Spoofed known ADMS serial rejection when device credential/trusted ingress is absent
- WABA groups, credentials, images, and dispatch
- Legacy MT OpenWA/IntraFlow config continuing through the compatibility window
- Tenant-signed WABA/OpenWA callback rejection and valid processing
- Duplicate WABA dedupe requests across different tenants
- Pre-cutover MT dedupe key recognized after tenant-prefixed keys are enabled
- MCP credential-to-tenant mapping
- Tenant-prefixed blob/media paths and legacy read-only MT fallback
- Private media denied without tenant access while explicitly public assets remain available
- Existing vendor URL bridge plus signed invitation expiry, revocation, and cross-tenant denial
- Management commands with one tenant or explicit `--all-tenants`
- Scheduled/cache/signal work under a tenant context

**Exit gate:** no special flow can bypass tenant resolution or leak file/cache/service state.

### Phase 7 — Platform admin and frontend workspace switching

TDD:

- Client onboarding/deboarding/reactivation
- User activation and password reset
- Tenant group/permission CRUD
- Session revocation
- Audited workspace entry
- Multi-workspace frontend switch and tenant-scoped local storage

**Exit gate:** a platform admin can perform every requested lifecycle operation, while a tenant admin cannot cross its tenant boundary.

### Phase 8 — Production verification and rollout

- Full two-tenant regression suite.
- Existing deploy-branch user login/refresh compatibility suite.
- Existing Salary Book refresh-token compatibility suite.
- All public/open route tests: legacy login, salary login, health, ADMS, vendor links, WABA/OpenWA callbacks, MCP, and protected media.
- Canary onboarding of a non-production second tenant.
- Reconcile report totals from source rows before and after migration.
- Review `pg_stat_statements`, `pg_stat_user_indexes`, table/index bloat, and autovacuum activity for the hot tenant tables.
- Restore/rollback rehearsal.
- Observe unscoped-manager warnings, query timings, cross-tenant denials, and report reconciliation.
- Enable fail-closed tenant managers.
- Evaluate RLS only after runtime PostgreSQL role/pooling validation.
- Perform the Docker runtime cutover as the separate release described in section 12, before activating irreversible tenant cleanup.

**Exit gate:** no missing tenant FKs, no tenant manager bypass in request code, no unresolved report mismatch, and a reversible deployment runbook.

## 10. Test strategy and definition of done

### 10.1 Test pyramid

1. **Unit tests:** report arithmetic, return normalization, inclusive date boundaries, Decimal handling, grouping keys, and pure permission logic.
2. **Django model tests:** constraints, composite uniqueness, same-tenant relations, soft-delete managers, and migration state.
3. **API tests:** authentication, filters, serializers, object not-found behavior, report response contract, and admin actions.
4. **Parity tests:** paired normal/optimized endpoints using identical data and filters, plus golden fixtures for dashboard-only optimized code.
5. **Migration tests:** MT backfill, duplicate detection, null elimination, row counts, and rollback/restore.
6. **Performance checks:** `EXPLAIN`/query count and a representative 90-day report dataset.
7. **DBA checks:** duplicate/null preflight, constraint validation, tenant-leading index usage, redundant/unused index review, migration lock-duration evidence, and post-backfill `ANALYZE`.
8. **Frontend tests:** workspace switch, tenant namespacing, group/date filters, and display of reconciliation totals.

### 10.2 Required cross-tenant regression matrix

At minimum, each tenant-facing endpoint receives tests for:

- Tenant A can list/create/update/delete only A records.
- Tenant B receives not-found/forbidden for A object IDs.
- A/B can reuse the same code, SKU, barcode, phone, invoice number, or name when the model declares tenant-local uniqueness.
- Foreign-tenant relation IDs are rejected in POST/PATCH/M2M/nested operations.
- `select_for_update`, reports, exports, and bulk operations cannot cross tenant boundaries.
- Paired normal/optimized views return equivalent tenant-scoped data; dashboard-only optimized code matches its golden KPI fixture.
- Cache keys cannot collide across tenants, including barcodes and reports.
- A suspended tenant/membership invalidates active access and refresh tokens.
- Password reset revokes prior sessions.
- Device/WABA/MCP/vendor integrations cannot operate on another tenant's data.
- Storage URLs and uploaded object names contain the correct tenant namespace.
- Private tenant files and legacy media fail for anonymous/cross-tenant access; only explicitly public assets are available without tenant access.
- Existing MT vendor URLs resolve only through the time-limited MT bridge, and signed replacement links support expiry and revocation.
- A serial number alone cannot authorize ADMS writes or commands; trusted ingress/device credential tests include spoof attempts.
- Existing pre-cutover Salary Book refresh tokens upgrade only to a valid sole membership and preserve password invalidation behavior.
- Platform admin actions are audited and ordinary tenant admins cannot use them.
- Management commands fail without an explicit tenant unless intentionally platform-wide.
- Report summary, date rows, group rows, combined rows, source details, and exports all reconcile.
- A cross-tenant cache hit cannot return another tenant's report or object.

The feature is not complete while any of these remain true:

- A business model lacks tenant ownership or an approved global-data classification.
- A request path uses an unscoped default manager.
- A tenant identifier can be supplied by the client as authorization.
- A global cache/OTP/storage key can expose or mutate another tenant's state.
- An MT-specific name, brand, coordinate, account, integration, or “first row” default is still treated as universal.
- Any ordinary report total is calculated independently in more than one endpoint; specialized dashboard KPIs remain separately documented.
- A return can be counted by both its return record and its payment/credit-note representation.
- Daily or customer-group totals do not reconcile to the summary.
- A report uses floats for new financial calculations.
- A hot range query still uses a timestamp `__date` cast where an indexable half-open range is available.
- A new index has no representative `EXPLAIN`/query evidence or a new constraint has no preflight/backfill test.

## 11. Phase dependencies and review gates

```mermaid
flowchart TD
    P0["Phase 0: Baseline + DB"] --> P1["Phase 1: Golden Report Contract"]
    P1 --> P2["Phase 2: Tenant Identity + RBAC"]
    P2 --> P3["Phase 3: Reporting-Critical Tenant FKs"]
    P3 --> P4A["Phase 4A: Summary"]
    P4A --> P4B["Phase 4B: Date + Group"]
    P4B --> P4C["Phase 4C: Returns + Net Sales"]
    P4C --> P4D["Phase 4D: Parity + Dashboard Golden"]
    P4D --> P5["Phase 5: Remaining Domains"]
    P5 --> P6["Phase 6: Integrations"]
    P6 --> P7["Phase 7: Admin + UI"]
    P7 --> P8["Phase 8: Rollout"]
```

The platform admin foundation can start after Phase 1, but no tenant-isolation claim is made until Phase 3. Report UI work waits for the corresponding API phase. Production onboarding waits for all request, cache, storage, and integration paths relevant to that tenant.

Every phase deliverable includes:

- Tests written before the implementation
- A short phase result with failing/green test evidence
- Updated dependency graph
- Migration/output sample where schema changed
- Tenant A/B isolation evidence
- Report reconciliation evidence for report-affecting phases
- Explicit deferred risks and the trigger for addressing them later

## 12. EC2 Docker deployment and migration plan

### 12.1 Deployment decision

Move the complete Django runtime to Docker on EC2:

- Django behind Gunicorn
- One-shot migration/release command
- Scheduled management commands, if required
- Optional Redis service or continued external Redis

Keep the existing host Nginx/TLS service for the first Docker rollout. This preserves port 80/443, certificates, and the fastest rollback path. Nginx configuration remains versioned in the repository but runs on the host until the backend container has proven stable. Containerizing Nginx is a later, separately tested edge handoff.

Keep the existing EC2 PostgreSQL service and database in place for the first Docker rollout. Containerize the application first; do not move database files into a container in the same release. A later PostgreSQL container migration is a separate stateful-data project with its own backup, restore, storage, and failover plan.

This separates three independent risks:

1. Docker/runtime migration
2. Tenant schema/data migration
3. Multi-tenant code activation

All three are sequential, not one combined cutover.

```mermaid
flowchart LR
    Internet --> Nginx["Host Nginx on EC2\nTLS + :80/:443"]
    Nginx --> Old["Existing Gunicorn :8001\nrollback target"]
    Nginx --> New["Docker Backend :8002"]
    New --> PG[("Existing Host PostgreSQL\nsame data")]
    New --> Redis[("Existing Redis / Container Redis")]
    New --> Blob["Azure Blob / Persistent Media Volume"]
    New --> WABA["OpenWA / IntraFlow"]
```

### 12.2 Target container layout

Repository additions for the Docker phase:

```text
Dockerfile
.dockerignore
compose.yaml
deploy/
  nginx/
  docker.env.example
  ec2-deploy.sh
  ec2-rollback.sh
  healthcheck.sh
  backup-postgres.sh
```

Recommended services:

| Service | Purpose |
| --- | --- |
| `backend` | Non-root Django image running Gunicorn; no shell package managers at runtime. |
| `migrate`/release job | Same immutable image, runs `manage.py migrate` and migration preflight checks once per release. |
| `scheduler` | Optional same image for documented scheduled jobs; no interactive task starts in the web container. |
| `redis` | Optional; continue the current external Redis first to avoid unnecessary state migration. |

Host Nginx is not included in Compose for the first cutover. It continues to own 80/443 and routes between old Gunicorn `127.0.0.1:8001` and container Gunicorn `127.0.0.1:8002`. The Docker backend port is bound only to loopback and never exposed publicly.

Build one immutable image per Git commit:

- Multi-stage build for wheels/application code
- Non-root runtime user
- Pinned base-image major/minor
- No `.env`, credentials, database dumps, `temp_venv`, `node_modules`, or logs in the image
- Django settings read only from runtime environment
- Logs to stdout/stderr with Docker log rotation; the current file handlers and startup `logs/` directory are changed behind a production container setting before a read-only image is enabled
- Read-only container filesystem where practical, with explicit writable paths only for logs/temp/media

If console-only logging is not ready for the first release, mount only the `logs/` directory as writable and keep the root filesystem writable until the setting is migrated. Read-only mode is not enabled by assumption.

### 12.3 Stateful data and connectivity

Data is preserved by not rebuilding the database:

- Existing EC2 PostgreSQL remains the source of truth.
- Existing database role, database, users, password hashes, tables, indexes, and files remain unchanged.
- Docker backend connects to host PostgreSQL through the Docker host-gateway address. PostgreSQL listens on loopback plus the fixed host-gateway interface, and `pg_hba.conf` allows only the Docker bridge subnet with password/SCRAM authentication. Port 5432 is blocked by host/network firewall from the public internet.
- PostgreSQL port 5432 remains closed to the internet.
- Existing Redis remains external for the first cutover; a cold/empty cache is acceptable only if load tests prove performance remains within target.
- Local media files that are still used are mounted from a persistent EC2 directory or migrated to tenant-aware Azure/SAS storage before removal.
- Nginx certificates, Docker runtime state, and environment files are stored outside the image.

The database must not be started, migrated, reset, or dropped by the normal `docker compose up` path. Migration is an explicit release command. Production startup must fail if the configured Redis endpoint is unavailable instead of silently switching the multi-worker app to database cache and increasing PostgreSQL load.

### 12.4 Docker performance and reliability guardrails

Baseline on the existing 4 GB class EC2 guidance:

- Start with 2 Gunicorn workers; tune from measured CPU/RAM and response times rather than worker-count guesses.
- Set explicit container CPU/memory reservations and limits, leaving memory for PostgreSQL, Nginx, Redis, and the OS.
- Use one request-timeout policy for normal APIs and a separately approved policy for report/export routes.
- Use Gunicorn keep-alive, graceful timeout, preload only after validating memory behavior, and bounded request queueing.
- Do not run `collectstatic`, migrations, graph generation, tests, or package installation in the request-serving container startup command.
- Warm critical caches before/after routing only for the current MT tenant.
- Keep frontend deployment on S3/CloudFront as-is; this Docker rollout covers the backend/runtime stack and does not force frontend downtime.
- Health endpoints must distinguish liveness from readiness. Readiness checks PostgreSQL connectivity and migrations; it does not expose secrets or tenant data.

Performance acceptance:

- P95 and error rate must be no worse than the pre-Docker baseline for representative login, product, invoice, dashboard, report, WABA, and ADMS routes.
- CPU, memory, DB connections, active Gunicorn workers, and cache hit rate are recorded before cutover and for at least one observation window after.
- Connection count is bounded so Docker workers do not exhaust PostgreSQL.
- Reserve PostgreSQL connection headroom for overlap between old and new services; combined old/new/release-job connections must stay below 80% of the measured production `max_connections`.
- The production cache backend is tested from the container. Silent fallback to database cache is disabled or alarmed because it can shift load into PostgreSQL during cutover.
- A new image build or restart must not invalidate persistent user/media/database state.

### 12.5 Release A: unchanged application into Docker

Release A changes deployment packaging only. It uses the current schema and current user/data; no tenant schema or code is activated in this release:

1. Take and verify a logical PostgreSQL backup outside EC2/EBS.
2. Build and start the Docker backend on private loopback port 8002 using the existing PostgreSQL connection.
3. Run `showmigrations` and `migrate --plan`; expect no product/schema change from the Docker release itself.
4. Verify the current deploy user IDs, password hashes, groups, permissions, media, WABA, and device records against source counts/hashes.
5. Keep host Nginx traffic on the old application while the container handles health and read-only smoke tests.
6. Validate login, core CRUD, reports, WABA/OpenWA, ADMS, vendor links, files, and cache behavior from the container.
7. Measure p95/error/CPU/RAM/query/cache behavior against the pre-container baseline.
8. Switch the host Nginx upstream atomically to the container on 127.0.0.1:8002.
9. Observe while the old process remains available on 127.0.0.1:8001.
10. Disable the old Gunicorn process only after the Docker observation window succeeds.

### 12.5.1 Release B: tenant migration after Docker stability

Only after Release A is stable and rollback has been rehearsed:

1. Deploy additive tenant schema in a new immutable image.
2. Run the `adopt_existing_tenant` command and all row/password/group/media/WABA/device reconciliation checks.
3. Deploy legacy-token-compatible tenant code in shadow/compatibility mode.
4. Observe and then enable fail-closed tenant enforcement.
5. Keep host Nginx and the Docker runtime unchanged; the new release changes data/application semantics, not the proxy topology.

No tenant or Docker migration command may recreate, reset, or rotate an existing user's password. Tenant membership is added as a relation to the existing user. A Docker outage can be rolled back without any tenant data migration; a tenant migration can be rolled out while the same stable container platform remains.

### 12.6 Blue-green rollback

Before routing traffic:

- Keep the previous bare-process service and environment available.
- Tag images with immutable Git SHA and retain at least the current/previous release.
- Store the exact Compose/env version used by each release.
- Keep database migrations backward-compatible during the rollback window.

Rollback flow:

1. Switch Nginx back to the old Gunicorn port.
2. Stop or isolate the new Docker backend.
3. Restore the previous Compose/image tag only if application rollback is needed.
4. Do not restore the database unless an irreversible data/schema failure is proven and the restore runbook is approved.
5. Restore files/media/config from the external backup only when affected.
6. Re-run user login, report-total, WABA, ADMS, and DB readiness smoke tests.

Migrations are not rolled backward by `git checkout`. Every schema reversal follows a separate migration or point-in-time/backup restoration procedure.

### 12.7 Secrets, CI/CD, and release controls

- Production secrets are supplied to the EC2 runtime, not baked into the image or committed to Compose.
- Use an EC2-protected `.env`/secret source with `0600` permissions or a managed secret store.
- The workflow builds/tests once, pushes an immutable image to a registry, and deploys by SHA.
- CI rejects release images on missing `SECRET_KEY`, production database settings, unsafe `DEBUG=True`, failed checks/tests, or Docker security scan failures.
- A release pipeline performs:
  1. dependency/build verification
  2. backend tests
  3. frontend build if included in the release
  4. image build and scan
  5. push immutable tag
  6. pull on EC2
  7. migration plan/preflight
  8. migrate
  9. health/readiness
  10. Nginx switch
  11. post-deploy smoke and performance checks

### 12.8 Docker cutover TDD and exit criteria

Tests and checks:

- Docker image builds reproducibly from a clean checkout.
- `docker compose config` succeeds with production-like variables.
- Container runs as non-root and cannot access a Docker socket.
- Readiness fails before migration and passes after migration.
- Container connects to the same host PostgreSQL without opening 5432 publicly.
- Host-gateway/`pg_hba.conf` rules work from the container with SCRAM and are denied from public interfaces.
- Existing user login and password hash remain unchanged.
- Existing MT report totals, invoice counts, WABA records, ADMS devices/events, and media references match before/after.
- Full tenant isolation tests run inside the final image, not only the developer venv.
- Load test representative hot APIs before and after with no material regression.
- Backup restore and Nginx rollback are rehearsed.

**Release A exit gate:** the unchanged application image can serve the existing deploy user and data, pass readiness/report/WABA/ADMS/media smoke tests, meet the performance and connection/cache baseline, and roll traffic back to old Gunicorn without touching the schema or resetting users.

**Release B exit gate:** after Release A is stable, the tenant image completes MT adoption, legacy-token compatibility, tenant isolation, report reconciliation, and the same Nginx/Docker rollback process without restoring or recreating the deploy user.
