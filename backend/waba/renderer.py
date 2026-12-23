"""Headless Chromium (Playwright) PNG renderer for POS invoices, quantity-only pending bills, and Credit Ledgers."""

from __future__ import annotations

import html
from decimal import Decimal
from typing import Iterable

from django.utils import timezone

SHOP_NAME = 'Manish Traders'
SHOP_ADDRESS = 'Shop Number 124-A Ground Floor, Chaitaniya Market Ghoda Nikkas Bhopal'
PRIMARY = '#d97706'
PRIMARY_PALE = '#fffbeb'
PRIMARY_BORDER = '#fbbf24'
SECONDARY = '#78350f'
TEXT = '#1c1917'
MUTED = '#57534e'
ROW_ALT = '#fff7ed'
TABLE_HEAD = '#fef3c7'


def _fmt_inr(val: Decimal | float | int | None) -> str:
    num = Decimal(str(val or 0))
    return f'₹{num:,.2f}'


def _fmt_qty(val: Decimal | float | int | None) -> str:
    num = Decimal(str(val or 0))
    s = f'{num:.3f}'.rstrip('0').rstrip('.')
    return s or '0'


def _fmt_num_compact(val: Decimal | float | int | None) -> str:
    num = Decimal(str(val or 0)).quantize(Decimal('0.01'))
    if num == num.to_integral_value():
        return f'{int(num):,}'
    return f'{num:,.2f}'


_ONES = [
    '', 'One', 'Two', 'Three', 'Four', 'Five', 'Six', 'Seven', 'Eight', 'Nine',
    'Ten', 'Eleven', 'Twelve', 'Thirteen', 'Fourteen', 'Fifteen', 'Sixteen',
    'Seventeen', 'Eighteen', 'Nineteen',
]
_TENS = ['', '', 'Twenty', 'Thirty', 'Forty', 'Fifty', 'Sixty', 'Seventy', 'Eighty', 'Ninety']


def _two_digits_words(n: int) -> str:
    if n < 20:
        return _ONES[n]
    t, o = divmod(n, 10)
    return f'{_TENS[t]} {_ONES[o]}'.strip()


def _three_digits_words(n: int) -> str:
    h, rem = divmod(n, 100)
    parts = []
    if h:
        parts.append(f'{_ONES[h]} Hundred')
    if rem:
        parts.append(_two_digits_words(rem))
    return ' '.join(parts)


def _indian_amount_in_words(val: Decimal | float | int | None) -> str:
    num = Decimal(str(val or 0)).quantize(Decimal('0.01'))
    if num < 0:
        num = abs(num)
    rupees = int(num)
    paise = int((num - rupees) * 100)

    if rupees == 0 and paise == 0:
        return 'Rupees Zero Only'

    parts = []
    crore, rem = divmod(rupees, 10000000)
    lakh, rem = divmod(rem, 100000)
    thousand, rem = divmod(rem, 1000)
    if crore:
        parts.append(f'{_three_digits_words(crore)} Crore')
    if lakh:
        parts.append(f'{_two_digits_words(lakh)} Lakh')
    if thousand:
        parts.append(f'{_two_digits_words(thousand)} Thousand')
    if rem:
        parts.append(_three_digits_words(rem))

    words = f'Rupees {" ".join(parts)}' if parts else 'Rupees Zero'
    if paise:
        words += f' and {_two_digits_words(paise)} Paise'
    return f'{words} Only'


def _render_pos_credit_invoice_docs(
    *,
    invoice,
    grouped: list[dict],
    invoice_no: str,
    created,
    cust_name: str,
    total_pcs: Decimal,
    total_amt: Decimal,
) -> list[str]:
    """Render a POS credit invoice using the full Credit Sale Invoice layout."""
    primary, primary_pale, primary_border = PRIMARY, PRIMARY_PALE, PRIMARY_BORDER
    secondary, text, muted, row_alt, table_head = SECONDARY, TEXT, MUTED, ROW_ALT, TABLE_HEAD
    dated_str = created.strftime('%d/%m/%Y %-I:%M %p') if created else ''
    subtotal_amt = Decimal(str(getattr(invoice, 'subtotal', None) or total_amt))
    total_lines = len(grouped)
    chunks = _chunk(grouped, 20)
    part_count = len(chunks)
    docs: list[str] = []
    line_offset = 0

    for part_idx, page_rows in enumerate(chunks, start=1):
        show_totals = part_idx == part_count
        rows_html = []
        for i, g in enumerate(page_rows):
            bg = row_alt if i % 2 == 1 else '#ffffff'
            avg_price = (g['total'] / g['qty']) if g['qty'] > 0 else g['unit_price']
            name_upper = (g['name'] or '').upper()
            name_color = '#15803d' if ('FOLDER' in name_upper or 'CROWN' in name_upper) else text
            rows_html.append(
                f'<tr style="background:{bg};">'
                f'<td style="border:1px solid {primary_border};padding:7px 8px;text-align:center;width:42px;color:{muted};font-weight:600;">{line_offset + i + 1}</td>'
                f'<td style="border:1px solid {primary_border};padding:7px 8px;text-align:left;font-weight:600;color:{name_color};">{_esc(g["name"])}</td>'
                f'<td style="border:1px solid {primary_border};padding:7px 8px;text-align:right;width:64px;font-weight:700;">{_esc(_fmt_qty(g["qty"]))}</td>'
                f'<td style="border:1px solid {primary_border};padding:7px 8px;text-align:center;width:52px;color:{muted};">Pcs.</td>'
                f'<td style="border:1px solid {primary_border};padding:7px 8px;text-align:right;width:82px;font-weight:600;">{_esc(_fmt_num_compact(avg_price))}</td>'
                f'<td style="border:1px solid {primary_border};padding:7px 8px;text-align:right;width:96px;font-weight:700;color:{secondary};">{_esc(_fmt_num_compact(g["total"]))}</td>'
                f'</tr>'
            )
        line_offset += len(page_rows)

        qty_footer_row = (
            f'<tr>'
            f'<td style="border:1px solid {secondary};padding:7px 8px;background:{table_head};"></td>'
            f'<td style="border:1px solid {secondary};padding:7px 8px;background:{table_head};font-size:12px;font-weight:700;color:{secondary};">Total Quantity</td>'
            f'<td colspan="2" style="border:1px solid {secondary};padding:7px 8px;background:{table_head};text-align:right;font-size:12px;font-weight:700;color:{secondary};">{_esc(_fmt_qty(total_pcs))} Pcs.</td>'
            f'<td style="border:1px solid {secondary};padding:7px 8px;background:{table_head};"></td>'
            f'<td style="border:1px solid {secondary};padding:7px 8px;background:{table_head};"></td>'
            f'</tr>'
            if show_totals
            else ''
        )

        part_note = (
            f'<div style="font-size:11px;margin-top:6px;color:{muted};font-weight:600;">Part {part_idx} of {part_count}</div>'
            if part_count > 1
            else ''
        )

        footer_html = (
            f'<div style="margin-top:auto;position:relative;overflow:hidden;padding:16px 24px 20px;border-top:3px solid {primary};background:{primary_pale};">'
            f'  <div style="position:absolute;bottom:-20px;right:24px;width:64px;height:64px;border-radius:50%;background:{primary_border};opacity:0.35;"></div>'
            f'  <div style="position:absolute;top:16px;left:-12px;width:40px;height:40px;border-radius:10px;background:{primary};opacity:0.12;transform:rotate(20deg);"></div>'
            f'  <table style="position:relative;width:100%;border-collapse:collapse;border:2px solid {primary};font-size:12px;background:#fff;">'
            f'    <tr><td colspan="2" style="padding:9px 14px;background:{primary};color:#fff;font-weight:700;letter-spacing:0.5px;text-transform:uppercase;">Invoice Summary</td></tr>'
            f'    <tr><td style="padding:8px 14px;color:{muted};font-weight:600;border-bottom:1px solid {primary_border};">Total Items</td><td style="padding:8px 14px;text-align:right;font-weight:700;border-bottom:1px solid {primary_border};">{total_lines} {"Line" if total_lines == 1 else "Lines"} · {_esc(_fmt_qty(total_pcs))} Pcs.</td></tr>'
            f'    <tr><td style="padding:8px 14px;color:{muted};font-weight:600;border-bottom:1px solid {primary_border};">Sub Total</td><td style="padding:8px 14px;text-align:right;font-weight:700;border-bottom:1px solid {primary_border};">₹ {_esc(_fmt_num_compact(subtotal_amt))}</td></tr>'
            f'    <tr><td style="padding:9px 14px;background:{primary};color:#fff;font-weight:700;">Total</td><td style="padding:9px 14px;background:{primary};color:#fff;font-weight:800;text-align:right;">₹ {_esc(_fmt_num_compact(total_amt))}</td></tr>'
            f'  </table>'
            f'  <div style="position:relative;margin-top:12px;padding:10px 14px;background:#fff;border:1px solid {primary_border};border-left:4px solid {primary};font-size:12px;line-height:1.5;">'
            f'    <span style="color:{secondary};font-weight:700;">Amount in Words: </span>'
            f'    <span style="color:{text};font-weight:600;">{_esc(_indian_amount_in_words(total_amt))}</span>'
            f'  </div>'
            f'  <table style="position:relative;width:100%;border-collapse:collapse;font-size:12px;margin-top:18px;">'
            f'    <tr>'
            f'      <td style="width:50%;vertical-align:bottom;padding:0 16px 0 0;">'
            f'        <div style="font-weight:700;color:{secondary};text-transform:uppercase;letter-spacing:0.4px;">Terms &amp; Conditions</div>'
            f'        <div style="color:{muted};margin-top:5px;line-height:1.45;">Credit sale — payable as per account ledger. Goods once sold will not be taken back without prior approval.</div>'
            f'      </td>'
            f'      <td style="width:50%;vertical-align:bottom;text-align:center;padding:0 0 0 16px;">'
            f'        <div style="height:32px;"></div>'
            f'        <div style="display:inline-block;border-top:2px solid {secondary};padding:5px 18px 0;font-weight:700;color:{secondary};">Receiver\'s Signature</div>'
            f'      </td>'
            f'    </tr>'
            f'  </table>'
            f'  <div style="position:relative;margin-top:14px;text-align:center;font-weight:600;color:{muted};">Thank you for your business · {_esc(SHOP_NAME.upper())}</div>'
            f'</div>'
            if show_totals
            else f'<div style="margin-top:auto;border-top:2px dashed {primary_border};padding:12px 24px;font-size:12px;text-align:right;color:{secondary};font-weight:600;background:{primary_pale};">Continued on next page…</div>'
        )

        doc = f"""<!doctype html>
<html><head><meta charset="utf-8"><style>body{{margin:0;padding:0;background:#fff;font-family:Arial,Helvetica,sans-serif;}}</style></head>
<body>
  <div id="invoice-print-root" style="width:794px;min-height:1123px;margin:0 auto;background:#fff;color:{text};font-size:12px;line-height:1.4;box-sizing:border-box;display:flex;flex-direction:column;border:3px solid {primary};">
    <div style="position:relative;overflow:hidden;background:{primary};padding:20px 28px;color:#fff;">
      <div style="position:absolute;top:-48px;left:48px;width:128px;height:128px;border-radius:50%;background:rgba(255,255,255,0.14);z-index:0;"></div>
      <div style="position:absolute;bottom:-36px;left:28%;width:72px;height:72px;border-radius:50%;background:{primary_border};opacity:0.5;z-index:0;"></div>
      <div style="position:absolute;bottom:8px;left:-18px;width:56px;height:56px;border-radius:12px;background:rgba(255,255,255,0.1);transform:rotate(-12deg);z-index:0;"></div>
      <table style="position:relative;z-index:1;width:100%;border-collapse:collapse;color:#fff;">
        <tr>
          <td style="vertical-align:middle;">
            <div style="font-size:24px;font-weight:800;letter-spacing:1px;text-transform:uppercase;">{_esc(SHOP_NAME.upper())}</div>
            <div style="font-size:11px;font-weight:600;margin-top:4px;letter-spacing:0.5px;text-transform:uppercase;">CREDIT SALE INVOICE</div>
          </td>
          <td style="vertical-align:middle;text-align:right;width:240px;">
            <div style="font-size:11px;font-weight:700;text-transform:uppercase;">Invoice No.</div>
            <div style="font-size:17px;font-weight:800;margin-top:4px;">{_esc(invoice_no)}</div>
          </td>
        </tr>
      </table>
    </div>
    <table style="width:100%;border-collapse:collapse;table-layout:fixed;background:{primary_pale};border-bottom:2px solid {primary_border};font-size:12px;">
      <tr>
        <td style="width:58%;vertical-align:top;padding:14px 20px;border-right:1px solid {primary_border};">
          <div style="font-size:11px;font-weight:700;color:{secondary};text-transform:uppercase;margin-bottom:4px;">Bill To</div>
          <div style="font-size:18px;font-weight:800;text-transform:uppercase;">{_esc(cust_name)}</div>
          {part_note}
        </td>
        <td style="width:42%;vertical-align:top;padding:14px 20px;">
          <table style="width:100%;border-collapse:collapse;font-size:12px;">
            <tr><td style="color:{muted};font-weight:600;padding:2px 0;">Invoice No.</td><td style="text-align:right;font-weight:700;padding:2px 0;">{_esc(invoice_no)}</td></tr>
            <tr><td style="color:{muted};font-weight:600;padding:2px 0;">Dated</td><td style="text-align:right;font-weight:700;padding:2px 0;">{_esc(dated_str)}</td></tr>
            <tr><td style="color:{muted};font-weight:600;padding:2px 0;">Payment</td><td style="text-align:right;font-weight:700;color:{primary};padding:2px 0;">On Credit</td></tr>
          </table>
        </td>
      </tr>
    </table>
    <div style="padding:14px 20px;flex:1;">
      <table style="width:100%;border-collapse:collapse;font-size:12px;">
        <thead>
          <tr style="background:{table_head};color:{secondary};font-weight:700;">
            <th style="border:1px solid {primary_border};padding:8px;text-align:center;width:42px;">S.N.</th>
            <th style="border:1px solid {primary_border};padding:8px;text-align:left;">Description of Goods</th>
            <th style="border:1px solid {primary_border};padding:8px;text-align:right;width:64px;">Qty.</th>
            <th style="border:1px solid {primary_border};padding:8px;text-align:center;width:52px;">Unit</th>
            <th style="border:1px solid {primary_border};padding:8px;text-align:right;width:82px;">Rate (₹)</th>
            <th style="border:1px solid {primary_border};padding:8px;text-align:right;width:96px;">Amount (₹)</th>
          </tr>
        </thead>
        <tbody>{''.join(rows_html)}{qty_footer_row}</tbody>
      </table>
    </div>
    {footer_html}
  </div>
</body></html>"""
        docs.append(doc)

    return docs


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
    primary, primary_pale, primary_border = PRIMARY, PRIMARY_PALE, PRIMARY_BORDER
    secondary, text, muted, row_alt, table_head = SECONDARY, TEXT, MUTED, ROW_ALT, TABLE_HEAD
    invoice_no = invoice.invoice_number or f'#{invoice.id}'
    created = invoice.created_at
    if created and timezone.is_aware(created):
        created = timezone.localtime(created)
    date_str = created.strftime('%d %b %Y, %I:%M %p') if created else ''
    cust_name = invoice.customer.name if invoice.customer else 'Walk-in Customer'
    total_pcs = sum((g['qty'] for g in grouped), Decimal('0'))
    total_amt = Decimal(str(invoice.total or 0))

    if not quantity_only and not is_repair and (getattr(invoice, 'invoice_type', None) or '').strip().lower() == 'credit':
        docs = _render_pos_credit_invoice_docs(
            invoice=invoice,
            grouped=grouped,
            invoice_no=invoice_no,
            created=created,
            cust_name=cust_name,
            total_pcs=total_pcs,
            total_amt=total_amt,
        )
        return _screenshot_html_pages(docs, '#invoice-print-root')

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


def render_credit_ledger_pngs(credit_customer, *, only_last_page: bool = False) -> list[bytes]:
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
        prev_running = running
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
                'prev_balance': prev_running,
                'is_opening': False,
            }
        )

    chunks = _chunk(rows, 28)
    part_count = len(chunks)
    bal = Decimal(str(getattr(credit_customer, 'balance', running) or running))

    if only_last_page and rows:
        last_chunk = chunks[-1]
        if len(last_chunk) < 3 and len(rows) > len(last_chunk):
            last_chunk = rows[-min(3, len(rows)):]
        pages_to_render = [(part_count, last_chunk, True)]
    else:
        pages_to_render = [(idx, ch, idx > 1) for idx, ch in enumerate(chunks, start=1)]

    docs: list[str] = []
    for part_idx, raw_page_rows, has_prior in pages_to_render:
        page_rows = list(raw_page_rows)
        if has_prior and page_rows and len(rows) > len(page_rows):
            page_rows.insert(
                0,
                {
                    'date': '',
                    'desc': 'Balance Brought Forward',
                    'debit': '',
                    'credit': '',
                    'balance': _fmt_inr(page_rows[0]['prev_balance']),
                    'is_opening': True,
                },
            )
        body_html = ''.join(
            f'<tr style="background:{PRIMARY_PALE if r.get("is_opening") else (ROW_ALT if i % 2 == 1 else "#fff")};{"font-weight:700;" if r.get("is_opening") else ""}">'
            f'<td style="border:1px solid {PRIMARY_BORDER};padding:6px 8px;width:96px;">{_esc(r["date"])}</td>'
            f'<td style="border:1px solid {PRIMARY_BORDER};padding:6px 8px;">{_esc(r["desc"])}</td>'
            f'<td style="border:1px solid {PRIMARY_BORDER};padding:6px 8px;text-align:right;width:105px;color:#b91c1c;font-weight:600;">{_esc(r["debit"])}</td>'
            f'<td style="border:1px solid {PRIMARY_BORDER};padding:6px 8px;text-align:right;width:105px;color:#047857;font-weight:600;">{_esc(r["credit"])}</td>'
            f'<td style="border:1px solid {PRIMARY_BORDER};padding:6px 8px;text-align:right;width:115px;font-weight:700;">{_esc(r["balance"])}</td>'
            f'</tr>'
            for i, r in enumerate(page_rows)
        )
        part_note = (
            'Latest Statement'
            if only_last_page
            else (f'Page {part_idx} of {part_count}' if part_count > 1 else '')
        )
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

    target_docs = docs[-1:] if (only_last_page and docs) else docs
    return _screenshot_html_pages(target_docs, '#ledger-print-root')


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
