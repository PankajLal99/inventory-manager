---
name: multi-tenant-testing
description: >-
  Plan, implement, or review Inventory Manager multi-tenant tests. Use for
  tenant isolation, membership and book permissions, POS and ledger parity,
  migrations, IntraFlow/WhatsApp, and cutover or rollback verification.
---

# Multi-tenant testing

1. Read the [architecture plan](../../../docs/architecture/multi-tenant-plan.md) and [case matrix](../../../docs/architecture/multi-tenant-test-plan.md). Record the branch/SHA and classify the request as planning, baseline verification, or target implementation. In planning mode, change docs only.
2. Identify touched routes, models, side effects, entry points and existing tests. For each touched surface, select applicable case IDs and add rows for discovered gaps. Record non-applicable cases with a reason; mark missing implementation or policy as blocked, never passed.
3. Use the matrix fixtures. Combine authorized, same-tenant unauthorized and foreign-tenant cases. Assert response shape, exact persisted state, and external side-effect counts; a status code alone is insufficient. For races, coordinate independent transactions/workers and assert the final invariant.
4. Reuse Django, Vitest and existing MCP tests. Run the smallest applicable suite first. Use isolated PostgreSQL for constraints, migrations, locking and SQL views, and isolated Redis where shared cache behavior matters. Use synthetic data by default, fake transports and no production traffic, migrations, credentials or messages. A production-like restore rehearsal requires an approved, access-controlled copy and blocked outbound integrations.
5. Report case IDs, runner, SHA, expected/actual evidence, and remaining failures or blockers. Compare `deploy` golden behavior separately from target-only assertions. Never silently change financial semantics to make a test green or waive an isolation, reconciliation or duplicate-send failure.
