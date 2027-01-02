# Multi-tenant test case plan

This extends [architecture §10](multi-tenant-plan.md#10-test-strategy-and-definition-of-done). These are **planned cases**, not test results. Use the [repository skill](../../.agents/skills/multi-tenant-testing/SKILL.md) when extending or running this matrix.

## Fixtures and execution

- **A = Manish Traders adoption fixture**, with two stores, a repair store, two independent books at one store and two views over one posting. Include a genuine Credit POS sale beside a mirrored main POS sale, split tenders, a Shop Boys mirror and an unrelated manual adjustment. Preserve exact source IDs, amounts and timestamps in the fixture.
- **B = independent tenant**, with matching names and tenant-local business keys where constraints allow. Give A and B distinct record IDs and distinct expected totals to detect accidental mixing. Use a different time zone, including a daylight-saving transition fixture.
- **Actors:** A operator restricted to one store/book; A read-only accountant, A book manager, A tenant admin, B-only user, shared A/B user with different grants, revoked membership, platform operator, integration principal and anonymous caller. Include Credit-only and Salary Book users. Test ordinary endpoints in both A→B and B→A directions.
- **Evidence:** freeze time for boundary cases; use exact Decimal/paisa expectations and reconcile IDs, balances, tenders, stock, dedupe intents and audit records. For denials assert zero unauthorized data in rows, counts, exports and caches, no writes, no jobs and no sends. For races use barriers and separate PostgreSQL connections; do not rely on timing sleeps or SQLite.

**Execution order:** P0 captures golden responses and known discrepancies on `deploy`. For each target phase, write the smallest failing regression first: P1–4 cover data, auth and reports; P5 covers transactions; P6–7 cover integrations and UI. P8 rehearses release and recovery. Use existing Django `manage.py test`, frontend `npm run test:run`, and MCP test suites as applicable. Test paired WABA contracts on a stubbed provider, and rehearse migration and load on isolated production-like infrastructure. These cases do not authorize production execution.

## Planned cases

### Identity, permissions and data boundaries (P2–P4, P7)

| ID | Scenario | Required result |
| --- | --- | --- |
| MT-01 | Tenant A/B with reused business keys; list, search, pagination, aggregate, detail and export | Authorized rows and their counts/totals only; unknown and foreign keys reveal no foreign metadata. |
| MT-02 | Foreign store/customer/product/book/parent in create, update, nested and bulk operations | Reject the invalid operation; no partial rows, stock, balance, cache invalidation or events. Same-tenant authorized relations work. |
| MT-03 | Old access/refresh token, sole active MT vs sole active B vs two memberships vs expired bridge | Only eligible MT token upgrades within the bridge; no remapping to B. Exercise all three portal flows separately. |
| MT-04 | Shared user switches A→B while refresh or writes are in flight; concurrent tabs | Refresh/retry stays bound to original scope or is rejected. A delayed response cannot write to B or populate B's UI state. |
| MT-05 | Suspend/revoke membership after login or job submission; global password reset | Scoped revocation does not remove other memberships; reset revokes all user sessions; stale jobs recheck current authorization before side effects. |
| MT-06 | CustomersAccess, Credit-only, Salary Book and replacement price-edit grants; direct navigation and API access | Preserve approved action matrix, including POS lookup vs directory/edit/export; menu visibility does not grant backend permissions. |
| MT-07 | Tenant admin attempts a cross-workspace assignment or shared-identity reset; platform enters/exits tenant | No escalation or global password change by tenant admin; platform entry is explicit, scoped and audited. |
| MT-08 | Tenant missing in manager/signal/job, raw SQL or context reused after exception | Missing context rejects tenant work; later A/B requests use their own context, including soft-delete managers and SQL-view joins. |
| MT-09 | Suspend/reactivate or export/deboard tenant with queued work | Suspend blocks tenant access and work without touching B; reactivation does not replay accepted sends; export/deboard respects retention and audit policy. |

### POS, ledger, stock and reporting (P1, P3–P5)

| ID | Scenario | Required result |
| --- | --- | --- |
| MT-10 | Genuine Credit POS sale, main POS mirror and Shop Boys mirror are imported twice | Keep distinct genuine sales; one posting per proven source/purpose/leg. Incomplete or ambiguous provenance goes to a review queue, not an automatic merge. |
| MT-11 | Same party in two books at one shop, another store, and private accounts; operator vs accountant vs manager | View/post/reverse/export/manage checks are independent. Statements and totals respect both store and book grants; shared views don't double-count; currencies aren't silently netted. |
| MT-12 | Two concurrent receipt submissions or duplicate legacy/canonical API retries; same key with different tender/book | Exactly one accepted financial effect; incompatible key reuse is rejected; book, amount and tender legs stay identical on retry. |
| MT-13 | Partial, full, multi-sale and permitted unlinked Credit returns; concurrent return and void | Cumulative quantity never exceeds eligible sale quantities; exactly one debt reduction per return and one reversal per void; Credit mode doesn't alter stock even with catalog product. |
| MT-14 | Backdated standalone receipt, cash/UPI split, reversal and authorized transfer | Exact opening/running/closing balances in deterministic order; no fabricated invoice. Transfer is atomic across books and doesn't create sales or receipts. |
| MT-15 | Replacement draft, finalize twice, cross-store originals and later barcode resale | Authorized same-tenant stores only; preserve source and settlement stores. Draft stock reflects existing behavior but is not a financial return. Finalize once; prohibit rollback that would corrupt a later resale. |
| MT-16 | Trade-in on exact cap and over by one paisa; multiple lines; edit vs checkout; credit vs cash/UPI | Pin per-line rules and current divergences on `deploy`. Target aggregate/negative checkout outcomes stay **blocked** until policy is approved; no silent cap or rounding change. |
| MT-17 | Last unit scanned concurrently in two carts; reservation expires, discard/OTP, forced transaction failure | No oversell or orphan reservation; stock and barcode states reconcile after rollback, with no ledger posting or send on failure. Matching keys in B are independent. |
| MT-18 | Fast stock list/detail/summary, supplier breakdown, reservations and cold/warm caches | Match approved definitions for base, reserved and available quantities, including search/filter counts, after each mutation; no foreign joins or stale values after invalidation. |
| MT-19 | Sale/return across periods, midnight/time-zone and DST transitions, grouped customer later reassigned | Each event contributes once on its effective date; historical grouping stays stable; summary, daily, group, detail and export reconcile exactly. |
| MT-20 | Repair delivery vs payment date; mixed/replacement and standalone receipt; expense without store | Preserve dashboard cash/UPI/in-hand and independent `total_payments` definitions; don't treat dashboard as sales; unassigned cash/expenses aren't duplicated across stores. |
| MT-21 | One-paisa rounding boundaries, missing values, zero activity and voids | Exact Decimal results and compatible payload shape; exclude void/draft per metric; distinguish no activity from calculation failure. |

### Integrations and client state (P6–P7)

| ID | Scenario | Required result |
| --- | --- | --- |
| MT-22 | Same event/dedupe key in A/B; MT legacy send appears during adoption; duplicate schedulers start | Independent authorized workspace receipts, no replay of accepted MT sends, and one scheduler owner per event. |
| MT-23 | Timeout after provider acceptance, crash before enqueue, partial multi-page delivery, late queued status | Stable key/receipt on retry, recover unscheduled work, retry only safe failed targets and never regress confirmed status or resend delivered pages. Uncertain outcome remains explicit. |
| MT-24 | Provider/Redis down, expired credential, chat storage off and wrong workspace/session | Checkout still commits without waiting on provider; integration failure is visible; metadata-only receipt still works with chat storage off; wrong workspace has no receipt or send access. |
| MT-25 | Group no longer eligible; approved phone fallback; template change after enqueue; repair or stale attendance event | No implicit recipient expansion; retry preserves the original payload or is explicitly cancelled. Automatic repair and stale attendance sends remain suppressed. |
| MT-26 | Inbound MCP with revoked/wrong binding, same query under different caller, employee in group, replayed draft request | Cannot see another caller's cached data/history or employee private data. Authorized quantity-only draft is idempotent; no pricing, checkout or implicit customer creation. Outbound WABA works with bridge off. |
| MT-27 | ADMS duplicate punch/offline retry, unknown or wrong-tenant device, suspended mapping | At most one valid punch/attendance effect, no unauthorized writes or command reads, no duplicate attendance notification. |
| MT-28 | File/export, vendor link, image and OTP using same-looking paths/data across tenants; expiry/revocation | Only authorized tenant/caller gets private content or consumes OTP; legacy MT bridge does not serve B; public static assets still work. |
| MT-29 | Workspace switch during scans, exports and pending carts; older browser bundle and Salary Book PWA | Clear scoped query data, discard delayed results and preserve authorized drafts; old/new client compatibility follows release matrix. A refresh failure never borrows or clears another portal's token. |
| MT-30 | Credit POS compatibility workflow and visual baseline | Verify cart, invoice/return, statements, collections, split receipts, PDF/photo and direct links across representative viewport/print layouts. No new barcode or inventory requirement. |

### Migrations, operations and recovery (P0, P3, P5, P8)

| ID | Scenario | Required result |
| --- | --- | --- |
| MT-31 | Clean install and upgrade from exact applied PostgreSQL schema; interrupted/resumed backfill | Nine deploy migrations and stock view verified; resumed backfill has no duplicates or outbound effects. Preserve users, password hashes, active carts, IDs and ledger links. |
| MT-32 | Null/orphan/duplicate keys and concurrent writes during schema validation | Report actionable exceptions, fail validation before enforcing incompatible constraints; no guessed ownership or lost rows; measure lock time. |
| MT-33 | Cutover delta arrives just before writer switch; old routes, workers and commands attempt writes after | Exactly one authoritative writer, every accepted event reconciled, stale writers cannot mutate legacy or canonical balances independently. |
| MT-34 | Docker A rollback, additive MT-only rollback, rollback after canonical writes or B data | Rehearse each stage separately: safe compatible artifacts, no single-tenant writer after boundary, no loss of accepted writes and no provider replay. |
| MT-35 | Point-in-time restore with two tenants, files and accepted external receipts | Record measured recovery time and data-loss window against approved targets; reconcile both tenants, restore file references and never resend accepted external work. |
| MT-36 | Redis outage/recovery, cold/warm cache, coexistence of old/new workers and 90-day tenant report | No silent cache fallback in cutover readiness; report p95 < 2 seconds before optimization-specific caching, combined DB connections < 80% of measured max, and no cross-tenant cache hit. |

### Additional boundary cases

| ID | Phase | Scenario | Required result |
| --- | --- | --- | --- |
| MT-37 | P3–5 | Same-tenant permission downgrade while an export is queued or a scoped cache is warm | Recheck scope before reading or serving output. Old cache entries, download URLs and counts cannot expose newly restricted data. |
| MT-38 | P5 | Failure after stock mutation or posting but before commit; separate failure after commit but before notification handoff | Rollback leaves no stock, balance or notification effects. Committed work stays durable and recoverable without reposting money or duplicating sends. |
| MT-39 | P6 | Invalid or duplicate provider event; receipt lookup for another workspace | IntraFlow rejects unverified events and applies a verified repeat once. Inventory's scoped polling cannot read foreign receipts. Test an Inventory callback only if one is implemented. |
| MT-40 | P8 | Legacy model retirement with historical Credit deep links, WABA snapshots and Salary Book references | Dependency scan shows no live legacy readers/writers. Clean install, upgrade and archive restore preserve migration graph, links, ability to audit and baseline financial totals. |

## Coverage and release rule

For each phase record `case ID -> contract/entry point -> owner -> automated test or rehearsal -> evidence/status`. Status is `planned`, `blocked`, `pass`, `fail` or `N/A` with reason. Derive additional cases whenever route, model, job, cache, integration or rollback inventories grow. Expand repeated surfaces from inventories, not just these example rows. Capture baseline differences before changing behavior; unapproved differences and unmet isolation, balance, stock, duplicate-send or recovery expectations block the affected release.
