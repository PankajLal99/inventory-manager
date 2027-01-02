# Dashboard KPI Cash Flow Map

Baseline: `deploy` at `a13f081`. The [routed dashboard endpoint](../backend/reports/urls.py)
uses [the optimized KPI view](../backend/reports/views_optimized.py), not the older
payment-only calculation. The endpoint reads `date_from` and `date_to`, defaults
each to today, and applies the emergency visibility cutoff. Its store breakdowns
are not a `store` request filter or a tenant boundary.

| Contribution | Source and date rule |
| --- | --- |
| Pure cash/UPI | Sum `Invoice.total` for the relevant tender. Non-repair sales use invoice creation date. Repair sales require a delivered job in the repair delivery-date window, falling back to invoice creation or repair update when delivery date is missing. Exclude draft, void, credit-status and replacement rows from this contribution. |
| Mixed cash/UPI | Sum the corresponding `Payment` legs for eligible mixed invoices, using the same invoice/repair window as above, not payment creation date. |
| Standalone receipts | Sum cash/UPI legs of credit `LedgerEntry` rows without an invoice by ledger creation date. `other` goes to cash under the current helper, as does a mixed entry with neither leg populated. |
| Replacement settlements | Subtract finalized pure invoice totals and mixed payment legs. Select returns by `replacement_date`, or return invoice creation date when absent. The historical mixed-ledger fallback uses replacement date or ledger creation date and excludes invoices already included through payment legs. |
| Expenses | Sum `expense_amount` by `expense_date` across payment modes. |

- `total_cash` and `total_upi` (shown as online) add pure totals, mixed legs and standalone receipts, then subtract replacement settlements for that tender.
- `total_inhand = total_cash - total_expenses`.
- `total_payments` is a different KPI: sum actual `Payment` rows by payment creation date, excluding void/draft invoices.

Manual receipts and expenses are not store-scoped in this view. Preserve these
operational KPIs separately from the new sales/returns report, using date-boundary,
mixed-tender, repair and replacement fixtures. The
[multi-tenant plan](../docs/architecture/multi-tenant-plan.md#23-reporting-calculation-contract)
calls for tenant isolation and authorization without assigning those totals to
every store.
