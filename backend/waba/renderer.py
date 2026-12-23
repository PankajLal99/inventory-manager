"""Headless Chromium (Playwright) PNG renderer for POS invoices, quantity-only pending bills, and Credit Ledgers."""

from __future__ import annotations

import html
from decimal import Decimal
from typing import Iterable

from django.utils import timezone

SHOP_NAME = 'Manish Traders'
SHOP_ADDRESS = 'Shop Number 124-A Ground Floor, Chaitaniya Market Ghoda Nikkas Bhopal'
PRIMARY = '#0d9488'
PRIMARY_PALE = '#f0fdfa'
PRIMARY_BORDER = '#99f6e4'
SECONDARY = '#0f172a'
TEXT = '#0f172a'
MUTED = '#64748b'
ROW_ALT = '#f8fafc'


def _fmt_inr(val: Decimal | float | int | None) -> str:
    num = Decimal(str(val or 0))
    return f'₹{num:,.2f}'


def _fmt_qty(val: Decimal | float | int | None) -> str:
    num = Decimal(str(val or 0))
    s = f'{num:.3f}'.rstrip('0').rstrip('.')
    return s or '0'


def _esc(val: object) -> str:
    return html.escape(str(val or ''), quote=True)


def _screenshot_html_pages(html_docs: list[str], root_selector: str, width_px: int = 860) -> list[bytes]:
    if not html_docs:
        return []
    from playwright.sync_api import sync_playwright

    pages_bytes: list[bytes] = []
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True, args=['--no-sandbox', '--disable-dev-shm-usage'])
        try:
            page = browser.new_page(viewport={'width': width_px + 40, 'height': 1260}, device_scale_factor=2)
            for doc in html_docs:
                page.set_content(doc, wait_until='load')
                loc = page.locator(root_selector)
                pages_bytes.append(loc.screenshot(type='png'))
        finally:
            browser.close()
    return pages_bytes


def _chunk(items: list, size: int) -> list[list]:
    return [items[i : i + size] for i in range(0, len(items), size)] or [[]]


def render_pos_invoice_pngs(invoice, *, quantity_only: bool = False) -> list[bytes]:
    """Render a POS Invoice (full or quantity-only pending) to one or more PNG pages matching the UI Photo."""
    items = list(
        invoice.items.select_related('product', 'product__brand', 'variant').all().order_by('id')
    )
    grouped: list[dict] = []
    by_key: dict[tuple, dict] = {}
    for it in items:
        prod_name = it.product.name if it.product else 'Custom Item'
        brand_name = it.product.brand.name if (it.product and it.product.brand) else ''
        display_name = f'{prod_name} ({brand_name})' if brand_name else prod_name
        unit_price = Decimal(str(it.unit_price or 0))
        qty = Decimal(str(it.quantity or 0))
        line_total = Decimal(str(it.line_total or 0))
        key = (display_name,) if quantity_only else (display_name, unit_price)
        if key not in by_key:
            row = {'name': display_name, 'qty': Decimal('0'), 'total': Decimal('0'), 'unit_price': unit_price}
            by_key[key] = row
            grouped.append(row)
        by_key[key]['qty'] += qty
        by_key[key]['total'] += line_total

    store_name = invoice.store.name if getattr(invoice, 'store', None) else ''
    is_repair = (hasattr(invoice, 'repair') and invoice.repair is not None) or (
        str(store_name or '').strip().lower() == 'repair'
    )
    if is_repair:
        primary, primary_pale, primary_border = '#d97706', '#fffbeb', '#fbbf24'
        secondary, text, muted, row_alt, table_head = '#78350f', '#1c1917', '#57534e', '#fff7ed', '#fef3c7'
    else:
        primary, primary_pale, primary_border = PRIMARY, PRIMARY_PALE, PRIMARY_BORDER
        secondary, text, muted, row_alt, table_head = SECONDARY, TEXT, MUTED, ROW_ALT, PRIMARY_PALE
    invoice_no = invoice.invoice_number or f'#{invoice.id}'
    created = invoice.created_at
    if created and timezone.is_aware(created):
        created = timezone.localtime(created)
    date_str = created.strftime('%d %b %Y, %I:%M %p') if created else ''
    cust_name = invoice.customer.name if invoice.customer else 'Walk-in Customer'
    total_pcs = sum((g['qty'] for g in grouped), Decimal('0'))
    total_amt = Decimal(str(invoice.total or 0))

    chunks = _chunk(grouped, 22)
    part_count = len(chunks)
    docs: list[str] = []
    line_offset = 0

    for part_idx, page_rows in enumerate(chunks, start=1):
        show_totals = part_idx == part_count
        rows_html = []
        for i, g in enumerate(page_rows):
            bg = row_alt if i % 2 == 1 else '#ffffff'
            avg_price = (g['total'] / g['qty']) if g['qty'] > 0 else g['unit_price']
            rate_cells = (
                ''
                if quantity_only
                else f'<td style="border:1px solid {primary_border};padding:7px 8px;text-align:right;width:82px;">{_esc(_fmt_inr(avg_price))}</td>'
                f'<td style="border:1px solid {primary_border};padding:7px 8px;text-align:right;width:98px;font-weight:700;color:{secondary};">{_esc(_fmt_inr(g["total"]))}</td>'
            )
            rows_html.append(
                f'<tr style="background:{bg};">'
                f'<td style="border:1px solid {primary_border};padding:7px 8px;text-align:center;width:42px;color:{muted};font-weight:600;">{line_offset + i + 1}</td>'
                f'<td style="border:1px solid {primary_border};padding:7px 8px;text-align:left;font-weight:600;">{_esc(g["name"])}</td>'
                f'<td style="border:1px solid {primary_border};padding:7px 8px;text-align:right;width:68px;font-weight:700;">{_esc(_fmt_qty(g["qty"]))}</td>'
                f'<td style="border:1px solid {primary_border};padding:7px 8px;text-align:center;width:52px;color:{muted};">Pcs.</td>'
                f'{rate_cells}'
                f'</tr>'
            )
        line_offset += len(page_rows)

        rate_headers = (
            ''
            if quantity_only
            else f'<th style="border:1px solid {primary_border};padding:8px;text-align:right;width:82px;">Rate</th>'
            f'<th style="border:1px solid {primary_border};padding:8px;text-align:right;width:98px;">Amount</th>'
        )
        title_badge = 'PENDING — QUANTITY ONLY' if quantity_only else ('REPAIR INVOICE' if is_repair else 'SALE INVOICE')
        repair_banner = (
            f'<div style="text-align:center;margin-top:10px;padding-top:8px;border-top:1px solid rgba(255,255,255,0.28);font-size:18px;font-weight:800;letter-spacing:1.8px;text-transform:uppercase;">{_esc(title_badge)}</div>'
            if (is_repair or quantity_only)
            else ''
        )
        totals_block = ''
        if show_totals:
            if quantity_only:
                totals_block = (
                    f'<div style="margin-top:auto;padding:14px 20px;background:{primary_pale};border-top:2px solid {primary_border};display:flex;justify-content:space-between;align-items:center;">'
                    f'<div style="font-size:12px;font-weight:700;color:{secondary};">Total Qty: {_esc(_fmt_qty(total_pcs))} Pcs.</div>'
                    f'<div style="font-size:12px;font-weight:700;color:#b45309;">Rates Pending</div>'
                    f'</div>'
                )
            else:
                totals_block = (
                    f'<div style="margin-top:auto;padding:14px 20px;background:{primary_pale};border-top:2px solid {primary_border};display:flex;justify-content:space-between;align-items:center;">'
                    f'<div style="font-size:12px;font-weight:700;color:{secondary};">Total Qty: {_esc(_fmt_qty(total_pcs))} Pcs.</div>'
                    f'<div style="font-size:16px;font-weight:800;color:{secondary};">Grand Total: {_esc(_fmt_inr(total_amt))}</div>'
                    f'</div>'
                )

        part_note = f'<div style="font-size:11px;color:{muted};margin-top:4px;">Page {part_idx} of {part_count}</div>' if part_count > 1 else ''
        doc = f"""<!doctype html>
<html><head><meta charset="utf-8"><style>body{{margin:0;padding:0;background:#fff;font-family:Arial,Helvetica,sans-serif;}}</style></head>
<body>
  <div id="invoice-print-root" style="width:794px;min-height:1123px;margin:0 auto;background:#fff;color:{text};font-size:12px;line-height:1.4;box-sizing:border-box;display:flex;flex-direction:column;border:3px solid {primary};">
    <div style="background:{primary};padding:20px 28px;color:#fff;">
      <table style="width:100%;border-collapse:collapse;color:#fff;">
        <tr>
          <td style="vertical-align:middle;">
            <div style="font-size:24px;font-weight:800;letter-spacing:1px;text-transform:uppercase;">{_esc(SHOP_NAME)}</div>
            {'' if (is_repair or quantity_only) else f'<div style="font-size:11px;font-weight:600;margin-top:4px;letter-spacing:0.5px;text-transform:uppercase;">{_esc(title_badge)}</div>'}
            <div style="font-size:11px;margin-top:6px;color:rgba(255,255,255,0.9);">{_esc(SHOP_ADDRESS)}</div>
          </td>
          <td style="vertical-align:middle;text-align:right;width:230px;">
            <div style="font-size:11px;font-weight:700;text-transform:uppercase;">Invoice No.</div>
            <div style="font-size:15px;font-weight:800;margin-top:4px;">{_esc(invoice_no)}</div>
          </td>
        </tr>
      </table>
      {repair_banner}
    </div>
    <table style="width:100%;border-collapse:collapse;table-layout:fixed;background:{primary_pale};border-bottom:2px solid {primary_border};font-size:12px;">
      <tr>
        <td style="width:58%;vertical-align:top;padding:12px 20px;border-right:1px solid {primary_border};">
          <div style="font-size:11px;font-weight:700;color:{secondary};text-transform:uppercase;margin-bottom:4px;">Bill To</div>
          <div style="font-size:15px;font-weight:800;text-transform:uppercase;">{_esc(cust_name)}</div>
          {f'<div style="font-size:12px;color:{muted};margin-top:3px;">Store: {_esc(store_name)}</div>' if store_name else ''}
          {part_note}
        </td>
        <td style="width:42%;vertical-align:top;padding:12px 20px;">
          <div style="font-size:11px;color:{muted};font-weight:700;">Date: <span style="color:{text};">{_esc(date_str)}</span></div>
          <div style="font-size:11px;color:{muted};font-weight:700;margin-top:4px;">Type: <span style="color:{text};">{_esc(str(invoice.invoice_type or '').upper())}</span></div>
        </td>
      </tr>
    </table>
    <div style="padding:14px 20px;flex:1;">
      <table style="width:100%;border-collapse:collapse;font-size:12px;">
        <thead>
          <tr style="background:{table_head};color:{secondary};font-weight:700;">
            <th style="border:1px solid {primary_border};padding:8px;text-align:center;width:42px;">Sr</th>
            <th style="border:1px solid {primary_border};padding:8px;text-align:left;">Item Description</th>
            <th style="border:1px solid {primary_border};padding:8px;text-align:right;width:68px;">Qty</th>
            <th style="border:1px solid {primary_border};padding:8px;text-align:center;width:52px;">Unit</th>
            {rate_headers}
          </tr>
        </thead>
        <tbody>{''.join(rows_html)}</tbody>
      </table>
    </div>
    {totals_block}
  </div>
</body></html>"""
        docs.append(doc)

    return _screenshot_html_pages(docs, '#invoice-print-root')


def render_credit_ledger_pngs(credit_customer) -> list[bytes]:
    """Render a CreditCustomer's ledger statement to multi-page PNGs."""
    from backend.credit.models import CreditLedgerEntry

    entries = list(
        CreditLedgerEntry.objects.filter(customer=credit_customer)
        .select_related('invoice', 'payment')
        .order_by('created_at', 'id')
    )
    running = Decimal('0.00')
    rows: list[dict] = []
    for e in entries:
        amt = Decimal(str(e.amount or 0))
        is_debit = e.entry_type == 'debit'
        running = running + amt if is_debit else running - amt
        dt = e.created_at
        if dt and timezone.is_aware(dt):
            dt = timezone.localtime(dt)
        desc = (e.description or '').strip()
        if not desc:
            if e.invoice:
                desc = f'Invoice {e.invoice.invoice_number}'
            elif e.payment:
                desc = f'Payment ({e.payment.payment_mode})'
            else:
                desc = e.entry_type.title()
        rows.append(
            {
                'date': dt.strftime('%d %b %Y') if dt else '',
                'desc': desc,
                'debit': _fmt_inr(amt) if is_debit else '',
                'credit': _fmt_inr(amt) if not is_debit else '',
                'balance': _fmt_inr(running),
            }
        )

    chunks = _chunk(rows, 28)
    part_count = len(chunks)
    bal = Decimal(str(getattr(credit_customer, 'balance', running) or running))
    docs: list[str] = []
    for part_idx, page_rows in enumerate(chunks, start=1):
        body_html = ''.join(
            f'<tr style="background:{ROW_ALT if i % 2 == 1 else "#fff"};">'
            f'<td style="border:1px solid {PRIMARY_BORDER};padding:6px 8px;width:96px;">{_esc(r["date"])}</td>'
            f'<td style="border:1px solid {PRIMARY_BORDER};padding:6px 8px;">{_esc(r["desc"])}</td>'
            f'<td style="border:1px solid {PRIMARY_BORDER};padding:6px 8px;text-align:right;width:105px;color:#b91c1c;font-weight:600;">{_esc(r["debit"])}</td>'
            f'<td style="border:1px solid {PRIMARY_BORDER};padding:6px 8px;text-align:right;width:105px;color:#047857;font-weight:600;">{_esc(r["credit"])}</td>'
            f'<td style="border:1px solid {PRIMARY_BORDER};padding:6px 8px;text-align:right;width:115px;font-weight:700;">{_esc(r["balance"])}</td>'
            f'</tr>'
            for i, r in enumerate(page_rows)
        )
        part_note = f'Page {part_idx} of {part_count}' if part_count > 1 else ''
        doc = f"""<!doctype html>
<html><head><meta charset="utf-8"><style>body{{margin:0;padding:0;background:#fff;font-family:Arial,Helvetica,sans-serif;}}</style></head>
<body>
  <div id="ledger-print-root" style="width:794px;min-height:1123px;margin:0 auto;background:#fff;color:{TEXT};font-size:12px;line-height:1.4;box-sizing:border-box;display:flex;flex-direction:column;border:3px solid {PRIMARY};">
    <div style="background:{PRIMARY};padding:18px 24px;color:#fff;display:flex;justify-content:space-between;align-items:center;">
      <div>
        <div style="font-size:22px;font-weight:800;text-transform:uppercase;">{_esc(SHOP_NAME)}</div>
        <div style="font-size:12px;font-weight:700;letter-spacing:0.6px;margin-top:3px;">CREDIT LEDGER STATEMENT</div>
      </div>
      <div style="text-align:right;">
        <div style="font-size:11px;opacity:0.9;">Current Balance</div>
        <div style="font-size:18px;font-weight:800;">{_esc(_fmt_inr(bal))}</div>
      </div>
    </div>
    <div style="padding:10px 24px;background:{PRIMARY_PALE};border-bottom:2px solid {PRIMARY_BORDER};display:flex;justify-content:space-between;">
      <div><strong>Customer:</strong> {_esc(credit_customer.name)}</div>
      <div style="color:{MUTED};font-weight:600;">{_esc(part_note)}</div>
    </div>
    <div style="padding:14px 20px;flex:1;">
      <table style="width:100%;border-collapse:collapse;font-size:12px;">
        <thead>
          <tr style="background:{PRIMARY_PALE};color:{SECONDARY};font-weight:700;">
            <th style="border:1px solid {PRIMARY_BORDER};padding:7px 8px;text-align:left;width:96px;">Date</th>
            <th style="border:1px solid {PRIMARY_BORDER};padding:7px 8px;text-align:left;">Particulars</th>
            <th style="border:1px solid {PRIMARY_BORDER};padding:7px 8px;text-align:right;width:105px;">Debit (+)</th>
            <th style="border:1px solid {PRIMARY_BORDER};padding:7px 8px;text-align:right;width:105px;">Credit (-)</th>
            <th style="border:1px solid {PRIMARY_BORDER};padding:7px 8px;text-align:right;width:115px;">Balance</th>
          </tr>
        </thead>
        <tbody>{body_html}</tbody>
      </table>
    </div>
  </div>
</body></html>"""
        docs.append(doc)

    return _screenshot_html_pages(docs, '#ledger-print-root')


def build_payment_ledger_caption(credit_customer) -> str:
    """Build WhatsApp caption with Summary + Last 5 Transactions + Remaining Balance."""
    from backend.credit.models import CreditLedgerEntry

    entries = list(
        CreditLedgerEntry.objects.filter(customer=credit_customer).order_by('-created_at', '-id')[:5]
    )
    bal = Decimal(str(getattr(credit_customer, 'balance', 0) or 0))
    lines = [
        f'📒 *Ledger Summary — {credit_customer.name}*',
        f'💰 *Balance: {_fmt_inr(bal)}*',
        '',
        '*Last 5 Transactions:*',
    ]
    for e in entries:
        dt = e.created_at
        if dt and timezone.is_aware(dt):
            dt = timezone.localtime(dt)
        d_str = dt.strftime('%d %b') if dt else ''
        sign = '+' if e.entry_type == 'debit' else '-'
        desc = (e.description or e.entry_type or '').strip()[:36]
        lines.append(f'• {d_str}: {sign}{_fmt_inr(e.amount)} ({desc})')
    if not entries:
        lines.append('• No recent transactions')
    lines.append(f'\n*Remaining Balance: {_fmt_inr(bal)}*')
    return '\n'.join(lines)
