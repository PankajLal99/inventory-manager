#!/usr/bin/env python3
"""
Read-only comparison of Invoices page amounts vs Dashboard KPIs for a single date (or range).

Cheapest / lowest-resource usage:
  1) Remote HTTP (2 GET requests against production API, zero EC2 shell/DB load):
     MTPOS_USER=admin MTPOS_PASS=secret python3 scripts/compare_invoice_vs_dashboard.py --date 2026-12-26
     # or with an existing JWT access token:
     MTPOS_TOKEN=<jwt> python3 scripts/compare_invoice_vs_dashboard.py --date 2026-12-26

  2) Direct on EC2 (Django ORM read-only, no HTTP/JWT needed):
     python scripts/compare_invoice_vs_dashboard.py --local-django --date 2026-12-26
"""
import argparse
from decimal import Decimal
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request


DEFAULT_BASE_URL = "https://mtpos.intratechnosolutions.com/api/v1"


def _d(val) -> Decimal:
    try:
        return Decimal(str(val if val is not None and val != "" else "0"))
    except Exception:
        return Decimal("0.00")


def _http_json(url: str, method: str = "GET", body: dict | None = None, token: str | None = None) -> dict:
    headers = {"Accept": "application/json"}
    data = None
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        headers["Content-Type"] = "application/json"
    if token:
        headers["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"HTTP {exc.code} on {url}: {detail[:400]}") from exc


def _fetch_via_http(base_url: str, date_from: str, date_to: str, token: str | None, user: str | None, password: str | None):
    base = base_url.rstrip("/")
    if not token:
        if not user or not password:
            raise RuntimeError("Provide --token / MTPOS_TOKEN or --user + --password (MTPOS_USER / MTPOS_PASS).")
        auth = _http_json(f"{base}/auth/login/", method="POST", body={"username": user, "password": password})
        token = auth.get("access") or auth.get("token")
        if not token:
            raise RuntimeError(f"Login did not return an access token: {list(auth.keys())}")

    qs = urllib.parse.urlencode({"date_from": date_from, "date_to": date_to})
    invoices_payload = _http_json(f"{base}/pos/invoices/?{qs}", token=token)
    dashboard_payload = _http_json(f"{base}/reports/dashboard-kpis/?{qs}", token=token)
    stores_payload = _http_json(f"{base}/locations/stores/", token=token)
    stores = stores_payload.get("results", stores_payload) if isinstance(stores_payload, dict) else stores_payload
    return invoices_payload, dashboard_payload, stores or []


def _fetch_via_django(date_from: str, date_to: str):
    repo_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    if repo_root not in sys.path:
        sys.path.insert(0, repo_root)
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "backend.config.settings")
    import django

    django.setup()
    from django.contrib.auth import get_user_model
    from rest_framework.test import APIRequestFactory, force_authenticate
    from backend.locations.models import Store
    from backend.pos.views import invoice_list_create
    from backend.reports.views_optimized import optimized_dashboard_kpis

    User = get_user_model()
    user = User.objects.filter(is_superuser=True, is_active=True).first() or User.objects.filter(is_active=True).first()
    if not user:
        raise RuntimeError("No active user found in database.")

    factory = APIRequestFactory()
    params = {"date_from": date_from, "date_to": date_to}

    req_inv = factory.get("/api/v1/pos/invoices/", params)
    force_authenticate(req_inv, user=user)
    res_inv = invoice_list_create(req_inv)

    req_dash = factory.get("/api/v1/reports/dashboard-kpis/", params)
    force_authenticate(req_dash, user=user)
    res_dash = optimized_dashboard_kpis(req_dash)

    stores = list(Store.objects.values("id", "name", "shop_type"))
    return res_inv.data, res_dash.data, stores


def _summarize_invoices_page(invoices_payload: dict, stores: list[dict]):
    wholesale_ids = {int(s["id"]) for s in stores if str(s.get("shop_type", "")).lower() == "wholesale"}
    raw_results = invoices_payload.get("results", invoices_payload) if isinstance(invoices_payload, dict) else invoices_payload

    # Replicate frontend Invoices.tsx filtering
    filtered = []
    for inv in raw_results:
        itype = str(inv.get("invoice_type") or "").lower()
        cgroup = str(inv.get("customer_group_name") or "").upper()
        if inv.get("is_replacement_return"):
            continue
        if itype in ("defective", "repair", "pos_repair") or cgroup == "REPAIR" or inv.get("repair"):
            continue
        filtered.append(inv)

    def is_credit(inv):
        return (
            str(inv.get("invoice_type") or "").lower() == "credit"
            or str(inv.get("status") or "").lower() == "credit"
        )

    def is_wholesale(inv):
        sid = inv.get("store")
        sname = str(inv.get("store_name") or "").lower()
        return (sid is not None and int(sid) in wholesale_ids) or ("wholesale" in sname)

    total_revenue = sum((_d(inv.get("computed_paid")) for inv in filtered if inv.get("status") == "paid"), Decimal("0.00"))

    footer = [
        inv for inv in filtered
        if str(inv.get("invoice_type") or "").lower() != "pending"
        and str(inv.get("status") or "").lower() != "draft"
    ]
    paid_footer = [inv for inv in footer if not is_credit(inv)]
    credit_footer = [inv for inv in footer if is_credit(inv)]

    retail_paid = [inv for inv in paid_footer if not is_wholesale(inv)]
    wholesale_paid = [inv for inv in paid_footer if is_wholesale(inv)]
    retail_credit = [inv for inv in credit_footer if not is_wholesale(inv)]
    wholesale_credit = [inv for inv in credit_footer if is_wholesale(inv)]

    def diff_sum(rows):
        return sum((_d(r.get("computed_paid")) - _d(r.get("computed_total")) for r in rows), Decimal("0.00"))

    paid_sales = sum((_d(r.get("computed_paid")) for r in paid_footer), Decimal("0.00"))
    credit_sales = sum((_d(r.get("computed_paid")) for r in credit_footer), Decimal("0.00"))
    retail_paid_profit = diff_sum(retail_paid)
    wholesale_paid_profit = diff_sum(wholesale_paid)
    retail_credit_profit = diff_sum(retail_credit)
    wholesale_credit_profit = diff_sum(wholesale_credit)

    rps = invoices_payload.get("replacement_profit_summary") or {}
    repl_margin = _d(rps.get("replacement_margin_impact"))

    # Find invoices where Invoice.total != computed_paid (common source of cash vs invoice mismatch)
    total_vs_paid_diffs = []
    for inv in footer:
        inv_tot = _d(inv.get("total"))
        comp_paid = _d(inv.get("computed_paid"))
        if abs(inv_tot - comp_paid) >= Decimal("0.01"):
            total_vs_paid_diffs.append({
                "invoice_number": inv.get("invoice_number"),
                "type": inv.get("invoice_type"),
                "status": inv.get("status"),
                "total": str(inv_tot),
                "computed_paid": str(comp_paid),
                "diff": str(comp_paid - inv_tot),
            })

    return {
        "invoice_count": len(filtered),
        "total_revenue_paid_status": total_revenue,
        "paid_sales_footer": paid_sales,
        "credit_sales_footer": credit_sales,
        "retail_paid_profit": retail_paid_profit,
        "wholesale_paid_profit": wholesale_paid_profit,
        "retail_credit_profit": retail_credit_profit,
        "wholesale_credit_profit": wholesale_credit_profit,
        "retail_total_profit": retail_paid_profit + retail_credit_profit,
        "wholesale_total_profit": wholesale_paid_profit + wholesale_credit_profit,
        "replacement_margin_impact": repl_margin,
        "combined_profit_footer": retail_paid_profit + wholesale_paid_profit + retail_credit_profit + wholesale_credit_profit + repl_margin,
        "total_vs_computed_paid_diffs": total_vs_paid_diffs,
    }


def main():
    parser = argparse.ArgumentParser(description="Compare Invoices page amounts vs Dashboard KPIs (read-only).")
    parser.add_argument("--date", default="2026-12-26", help="Single date YYYY-MM-DD (default: 2026-12-26)")
    parser.add_argument("--date-from", help="Override start date YYYY-MM-DD")
    parser.add_argument("--date-to", help="Override end date YYYY-MM-DD")
    parser.add_argument("--base-url", default=os.environ.get("MTPOS_BASE_URL", DEFAULT_BASE_URL))
    parser.add_argument("--token", default=os.environ.get("MTPOS_TOKEN"))
    parser.add_argument("--user", default=os.environ.get("MTPOS_USER"))
    parser.add_argument("--password", default=os.environ.get("MTPOS_PASS"))
    parser.add_argument("--local-django", action="store_true", help="Run directly against local/EC2 Django ORM (no HTTP).")
    args = parser.parse_args()

    date_from = args.date_from or args.date
    date_to = args.date_to or args.date

    if args.local_django:
        invoices_payload, dashboard_payload, stores = _fetch_via_django(date_from, date_to)
    else:
        invoices_payload, dashboard_payload, stores = _fetch_via_http(
            args.base_url, date_from, date_to, args.token, args.user, args.password
        )

    inv_sum = _summarize_invoices_page(invoices_payload, stores)
    kpis = dashboard_payload.get("kpis", {})
    cb = kpis.get("cash_breakdown", {})
    ob = kpis.get("online_breakdown", {})

    dash_retail_counter_cash_upi = _d(cb.get("retail_counter")) + _d(ob.get("retail_counter")) + _d(cb.get("mix_cash")) + _d(ob.get("mix_upi"))
    dash_counter_profit = _d(kpis.get("counter_profit"))

    print(f"\n=== Invoices vs Dashboard Comparison ({date_from} to {date_to}) ===")
    print(f"Invoices (non-repair, non-replacement, non-defective): {inv_sum['invoice_count']}")
    print("\n--- Sales / Cash / Online / Credit ---")
    print(f"Invoices page Paid Sales (footer):       {inv_sum['paid_sales_footer']:,.2f}")
    print(f"Invoices page Total Revenue (paid only): {inv_sum['total_revenue_paid_status']:,.2f}")
    print(f"Dashboard total_cash:                    {_d(kpis.get('total_cash')):,.2f}")
    print(f"Dashboard total_upi:                     {_d(kpis.get('total_upi')):,.2f}")
    print(f"Dashboard cash+upi (counter+mix, net):   {dash_retail_counter_cash_upi:,.2f}")
    print(f"Invoices page Credit Sales (footer):     {inv_sum['credit_sales_footer']:,.2f}")
    print(f"Dashboard total_credit:                  {_d(kpis.get('total_credit')):,.2f}")

    print("\n--- Profit ---")
    print(f"Invoices page Retail Profit (Paid+Cred): {inv_sum['retail_total_profit']:,.2f}")
    print(f"Dashboard counter_profit (Retail):       {dash_counter_profit:,.2f}")
    print(f"  Diff (Dashboard - Invoices Retail):    {(dash_counter_profit - inv_sum['retail_total_profit']):,.2f}")
    print(f"Invoices page Wholesale Profit:          {inv_sum['wholesale_total_profit']:,.2f}")
    print(f"Invoices page Replacement Margin Impact: {inv_sum['replacement_margin_impact']:,.2f}")
    print(f"Dashboard repair_profit:                 {_d(kpis.get('repair_profit')):,.2f}")
    print(f"Dashboard overall_profit:                {_d(kpis.get('overall_profit')):,.2f}")

    diffs = inv_sum["total_vs_computed_paid_diffs"]
    if diffs:
        print(f"\n--- Invoices where Invoice.total != computed_paid ({len(diffs)}) ---")
        for row in diffs[:25]:
            print(f"  {row['invoice_number']} [{row['type']}/{row['status']}]: total={row['total']} computed_paid={row['computed_paid']} diff={row['diff']}")
    else:
        print("\nNo invoices with Invoice.total != computed_paid.")


if __name__ == "__main__":
    main()
