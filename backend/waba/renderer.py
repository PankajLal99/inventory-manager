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


def _load_product_name_color_rules() -> list[dict]:
    try:
        import json
        from backend.core.models import Setting
        from backend.core.views import normalize_product_name_color_rules
        raw = Setting.objects.filter(key='product_name_color_rules').values_list('value', flat=True).first()
        if isinstance(raw, str):
            raw = json.loads(raw)
        if raw:
            return normalize_product_name_color_rules(raw)
    except Exception:
        pass
    return []


def _format_product_name_html(name: str | None, rules: list[dict] | None = None) -> str:
    """Apply product-name color rules matching frontend buildProductNameSegments:
    1. Custom whole_line rule -> entire name (bypasses PESTING / NON PESTING)
    2. Super rule (NON PESTING=#be1129, PESTING=#418f28) as base color
    3. Custom keyword rules -> matched spans override base color
    """
    if not name:
        return ''
    text_str = str(name)
    upper = text_str.upper()
    rules_list = rules if rules is not None else _load_product_name_color_rules()

    for rule in rules_list:
        if rule.get('scope') == 'whole_line':
            kw = str(rule.get('keyword') or '').strip()
            color = str(rule.get('color') or '').strip()
            if kw and color and kw.upper() in upper:
                return f'<span style="color:{_esc(color)};">{_esc(text_str)}</span>'

    super_color = None
    if 'NON PESTING' in upper:
        super_color = '#be1129'
    elif 'PESTING' in upper:
        super_color = '#418f28'

    kw_rules = [
        (str(r.get('keyword') or '').strip(), str(r.get('color') or '').strip())
        for r in rules_list
        if r.get('scope', 'keyword') != 'whole_line'
        and str(r.get('keyword') or '').strip()
        and str(r.get('color') or '').strip()
    ]

    matches: list[tuple[int, int, str]] = []
    for kw, color in kw_rules:
        kw_upper = kw.upper()
        idx = 0
        while True:
            found = upper.find(kw_upper, idx)
            if found == -1:
                break
            matches.append((found, found + len(kw), color))
            idx = found + len(kw)

    matches.sort(key=lambda m: (m[0], -m[1]))
    non_overlapping: list[tuple[int, int, str]] = []
    last_end = 0
    for start, end, color in matches:
        if start >= last_end:
            non_overlapping.append((start, end, color))
            last_end = end

    def _wrap(seg: str, col: str | None) -> str:
        if not seg:
            return ''
        return f'<span style="color:{_esc(col)};">{_esc(seg)}</span>' if col else _esc(seg)

    if not non_overlapping:
        return _wrap(text_str, super_color)

    out: list[str] = []
    pos = 0
    for start, end, color in non_overlapping:
        if start > pos:
            out.append(_wrap(text_str[pos:start], super_color))
        out.append(_wrap(text_str[start:end], color))
        pos = end
    if pos < len(text_str):
        out.append(_wrap(text_str[pos:], super_color))
    return ''.join(out)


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
    """Render a POS credit or replacement-return invoice using the full A4 layout."""
    is_replacement = bool(getattr(invoice, 'is_replacement_return', False))
    if is_replacement:
        primary, primary_pale, primary_border = '#4338ca', '#eef2ff', '#c7d2fe'
        secondary, text, muted, row_alt, table_head = '#312e81', '#1e1b4b', '#4f46e5', '#f5f7ff', '#e0e7ff'
        inv_type_raw = (getattr(invoice, 'invoice_type', None) or 'credit').strip().upper()
        header_subtitle = 'REPLACEMENT RETURN INVOICE'
        number_label = 'Return No.'
        summary_title = 'Return Summary'
        payment_label = f'Replacement ({inv_type_raw.title()})'
        terms_text = 'Replacement return — accepted return settled against customer account / payment.'
    else:
        primary, primary_pale, primary_border = PRIMARY, PRIMARY_PALE, PRIMARY_BORDER
        secondary, text, muted, row_alt, table_head = SECONDARY, TEXT, MUTED, ROW_ALT, TABLE_HEAD
        header_subtitle = 'CREDIT SALE INVOICE'
        number_label = 'Invoice No.'
        summary_title = 'Invoice Summary'
        payment_label = 'On Credit'
        terms_text = 'Credit sale — payable as per account ledger. Goods once sold will not be taken back without prior approval.'
    dated_str = created.strftime('%d/%m/%Y %-I:%M %p') if created else ''
    subtotal_amt = total_amt if getattr(invoice, 'pos_trade_ins', None) else Decimal(str(getattr(invoice, 'subtotal', None) or total_amt))
    total_lines = len(grouped)
    color_rules = _load_product_name_color_rules()
    chunks = _chunk(grouped, 20)
    part_count = len(chunks)
    docs: list[str] = []
    line_offset = 0

    for part_idx, page_rows in enumerate(chunks, start=1):
        show_totals = part_idx == part_count
        rows_html = []
        for i, g in enumerate(page_rows):
            bg = row_alt if i % 2 == 1 else '#ffffff'
            avg_price = (g['total'] / g['qty']) if g['qty'] != 0 else g['unit_price']
            name_html = _format_product_name_html(g['name'], color_rules)
            qty_str = f"-{_fmt_qty(abs(g['qty']))}" if (is_replacement or g['qty'] < 0) else _fmt_qty(g['qty'])
            amt_str = f"-{_fmt_num_compact(abs(g['total']))}" if (is_replacement or g['total'] < 0) else _fmt_num_compact(g['total'])
            rows_html.append(
                f'<tr style="background:{bg};">'
                f'<td style="border:1px solid {primary_border};padding:7px 8px;text-align:center;width:42px;color:{muted};font-weight:600;">{line_offset + i + 1}</td>'
                f'<td style="border:1px solid {primary_border};padding:7px 8px;text-align:left;font-weight:600;color:{text};">{name_html}</td>'
                f'<td style="border:1px solid {primary_border};padding:7px 8px;text-align:right;width:64px;font-weight:700;">{_esc(qty_str)}</td>'
                f'<td style="border:1px solid {primary_border};padding:7px 8px;text-align:center;width:52px;color:{muted};">Pcs.</td>'
                f'<td style="border:1px solid {primary_border};padding:7px 8px;text-align:right;width:82px;font-weight:600;">{_esc(_fmt_num_compact(avg_price))}</td>'
                f'<td style="border:1px solid {primary_border};padding:7px 8px;text-align:right;width:96px;font-weight:700;color:{secondary};">{_esc(amt_str)}</td>'
                f'</tr>'
            )
        line_offset += len(page_rows)

        total_pcs_str = f"-{_fmt_qty(total_pcs)}" if is_replacement else _fmt_qty(total_pcs)
        subtotal_str = f"-₹ {_fmt_num_compact(subtotal_amt)}" if is_replacement else f"₹ {_fmt_num_compact(subtotal_amt)}"
        total_str = f"-₹ {_fmt_num_compact(total_amt)}" if is_replacement else f"₹ {_fmt_num_compact(total_amt)}"
        words_str = f"Minus {_indian_amount_in_words(total_amt)}" if is_replacement else _indian_amount_in_words(total_amt)

        qty_footer_row = (
            f'<tr>'
            f'<td style="border:1px solid {secondary};padding:7px 8px;background:{table_head};"></td>'
            f'<td style="border:1px solid {secondary};padding:7px 8px;background:{table_head};font-size:12px;font-weight:700;color:{secondary};">Total Quantity</td>'
            f'<td colspan="2" style="border:1px solid {secondary};padding:7px 8px;background:{table_head};text-align:right;font-size:12px;font-weight:700;color:{secondary};">{_esc(total_pcs_str)} Pcs.</td>'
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
            f'    <tr><td colspan="2" style="padding:9px 14px;background:{primary};color:#fff;font-weight:700;letter-spacing:0.5px;text-transform:uppercase;">{_esc(summary_title)}</td></tr>'
            f'    <tr><td style="padding:8px 14px;color:{muted};font-weight:600;border-bottom:1px solid {primary_border};">Total Items</td><td style="padding:8px 14px;text-align:right;font-weight:700;border-bottom:1px solid {primary_border};">{total_lines} {"Line" if total_lines == 1 else "Lines"} · {_esc(total_pcs_str)} Pcs.</td></tr>'
            f'    <tr><td style="padding:8px 14px;color:{muted};font-weight:600;border-bottom:1px solid {primary_border};">Sub Total</td><td style="padding:8px 14px;text-align:right;font-weight:700;border-bottom:1px solid {primary_border};">{_esc(subtotal_str)}</td></tr>'
            f'    <tr><td style="padding:9px 14px;background:{primary};color:#fff;font-weight:700;">Total</td><td style="padding:9px 14px;background:{primary};color:#fff;font-weight:800;text-align:right;">{_esc(total_str)}</td></tr>'
            f'  </table>'
            f'  <div style="position:relative;margin-top:12px;padding:10px 14px;background:#fff;border:1px solid {primary_border};border-left:4px solid {primary};font-size:12px;line-height:1.5;">'
            f'    <span style="color:{secondary};font-weight:700;">Amount in Words: </span>'
            f'    <span style="color:{text};font-weight:600;">{_esc(words_str)}</span>'
            f'  </div>'
            f'  <table style="position:relative;width:100%;border-collapse:collapse;font-size:12px;margin-top:18px;">'
            f'    <tr>'
            f'      <td style="width:50%;vertical-align:bottom;padding:0 16px 0 0;">'
            f'        <div style="font-weight:700;color:{secondary};text-transform:uppercase;letter-spacing:0.4px;">Terms &amp; Conditions</div>'
            f'        <div style="color:{muted};margin-top:5px;line-height:1.45;">{_esc(terms_text)}</div>'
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
            <div style="font-size:11px;font-weight:600;margin-top:4px;letter-spacing:0.5px;text-transform:uppercase;">{_esc(header_subtitle)}</div>
          </td>
          <td style="vertical-align:middle;text-align:right;width:240px;">
            <div style="font-size:11px;font-weight:700;text-transform:uppercase;">{_esc(number_label)}</div>
            <div style="font-size:17px;font-weight:800;margin-top:4px;">{_esc(invoice_no)}</div>
          </td>
        </tr>
      </table>
    </div>
    <table style="width:100%;border-collapse:collapse;table-layout:fixed;background:{primary_pale};border-bottom:2px solid {primary_border};font-size:12px;">
      <tr>
        <td style="width:58%;vertical-align:top;padding:14px 20px;border-right:1px solid {primary_border};">
          <div style="font-size:11px;font-weight:700;color:{secondary};text-transform:uppercase;margin-bottom:4px;">Bill To</div>
          <div style="font-size:18px;font-weight:800;text-transform:uppercase;">{_esc_name(cust_name)}</div>
          {part_note}
        </td>
        <td style="width:42%;vertical-align:top;padding:14px 20px;">
          <table style="width:100%;border-collapse:collapse;font-size:12px;">
            <tr><td style="color:{muted};font-weight:600;padding:2px 0;">{_esc(number_label)}</td><td style="text-align:right;font-weight:700;padding:2px 0;">{_esc(invoice_no)}</td></tr>
            <tr><td style="color:{muted};font-weight:600;padding:2px 0;">Dated</td><td style="text-align:right;font-weight:700;padding:2px 0;">{_esc(dated_str)}</td></tr>
            <tr><td style="color:{muted};font-weight:600;padding:2px 0;">Payment</td><td style="text-align:right;font-weight:700;color:{primary};padding:2px 0;">{_esc(payment_label)}</td></tr>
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


_HEART_SVG = (
    '<svg viewBox="0 0 24 24" aria-hidden="true" '
    'style="display:inline-block;width:0.95em;height:0.95em;vertical-align:-0.12em;'
    'margin-left:2px;fill:#ef4444;stroke:#1c1917;stroke-width:1.4;">'
    '<path d="M12 21.35l-1.45-1.32C5.4 15.36 2 12.28 2 8.5 '
    '2 5.42 4.42 3 7.5 3c1.74 0 3.41.81 4.5 2.09C13.09 3.81 '
    '14.76 3 16.5 3 19.58 3 22 5.42 22 8.5c0 3.78-3.4 6.86-8.55 '
    '11.54L12 21.35z"/></svg>'
)


def _esc(val: object) -> str:
    return html.escape(str(val or ''), quote=True)


def _esc_name(val: object) -> str:
    """Escape customer name and render heart emoji as crisp inline SVG (Linux-safe)."""
    escaped = _esc(val)
    return escaped.replace('\u2764\ufe0f', _HEART_SVG).replace('\u2764', _HEART_SVG)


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

    trade_ins = getattr(invoice, 'pos_trade_ins', None)
    if isinstance(trade_ins, list) and trade_ins:
        for ti in trade_ins:
            if not isinstance(ti, dict):
                continue
            ti_name = (ti.get('product_name') or 'Replacement Item').strip()
            ti_credit = Decimal(str(ti.get('credit') or '0'))
            grouped.append({
                'name': f'{ti_name} (Replacement)',
                'qty': Decimal('-1'),
                'total': -ti_credit,
                'unit_price': ti_credit,
            })

    is_replacement = bool(getattr(invoice, 'is_replacement_return', False))
    store_name = invoice.store.name if getattr(invoice, 'store', None) else ''
    is_repair = not is_replacement and (
        (hasattr(invoice, 'repair') and invoice.repair is not None)
        or (str(store_name or '').strip().lower() == 'repair')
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

    inv_type_norm = (getattr(invoice, 'invoice_type', None) or '').strip().lower()
    if not quantity_only and (is_replacement or inv_type_norm == 'credit'):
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
    color_rules = _load_product_name_color_rules()
    part_count = len(chunks)
    docs: list[str] = []
    line_offset = 0

    for part_idx, page_rows in enumerate(chunks, start=1):
        show_totals = part_idx == part_count
        rows_html = []
        for i, g in enumerate(page_rows):
            bg = row_alt if i % 2 == 1 else '#ffffff'
            avg_price = (g['total'] / g['qty']) if g['qty'] > 0 else g['unit_price']
            name_html = _format_product_name_html(g['name'], color_rules)
            rate_cells = (
                ''
                if quantity_only
                else f'<td style="border:1px solid {primary_border};padding:7px 8px;text-align:right;width:82px;">{_esc(_fmt_inr(avg_price))}</td>'
                f'<td style="border:1px solid {primary_border};padding:7px 8px;text-align:right;width:98px;font-weight:700;color:{secondary};">{_esc(_fmt_inr(g["total"]))}</td>'
            )
            rows_html.append(
                f'<tr style="background:{bg};">'
                f'<td style="border:1px solid {primary_border};padding:7px 8px;text-align:center;width:42px;color:{muted};font-weight:600;">{line_offset + i + 1}</td>'
                f'<td style="border:1px solid {primary_border};padding:7px 8px;text-align:left;font-weight:600;">{name_html}</td>'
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
        title_badge = (
            ('PENDING REPLACEMENT — QUANTITY ONLY' if is_replacement else 'PENDING — QUANTITY ONLY')
            if quantity_only
            else ('REPAIR INVOICE' if is_repair else ('REPLACEMENT RETURN INVOICE' if is_replacement else 'SALE INVOICE'))
        )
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

        number_label = 'Return No.' if is_replacement else 'Invoice No.'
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
            <div style="font-size:11px;font-weight:700;text-transform:uppercase;">{_esc(number_label)}</div>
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
          <div style="font-size:15px;font-weight:800;text-transform:uppercase;">{_esc_name(cust_name)}</div>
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


def _fmt_indian_num(val: Decimal | float | int | None) -> str:
    """Format number with Indian grouping (e.g. 1,17,018.00)."""
    num = Decimal(str(val or 0)).quantize(Decimal('0.01'))
    neg = num < 0
    num = abs(num)
    int_part, frac_part = f'{num:.2f}'.split('.')
    if len(int_part) > 3:
        last3 = int_part[-3:]
        rest = int_part[:-3]
        groups = []
        while len(rest) > 2:
            groups.append(rest[-2:])
            rest = rest[:-2]
        if rest:
            groups.append(rest)
        int_str = ','.join(reversed(groups)) + ',' + last3
    else:
        int_str = int_part
    return f'{"-" if neg else ""}{int_str}.{frac_part}'


def _fmt_dr_cr(val: Decimal) -> str:
    side = 'Dr' if val >= 0 else 'Cr'
    return f'{_fmt_indian_num(abs(val))} {side}'


MIN_LATEST_SNAPSHOT_ROWS = 15
MAX_LATEST_SNAPSHOT_ROWS = 40


def _select_latest_ledger_rows(rows: list[dict], last_chunk: list[dict], last_sent_at=None) -> list[dict]:
    """Dynamically select rows for the latest ledger snapshot page so no entries are missed across page breaks.

    Includes at least the last MIN_LATEST_SNAPSHOT_ROWS (15) rows, and expands to include:
    - all entries from the same local day as the latest entry
    - any entries created/dated at or after the previous dispatched ledger snapshot (if known)
    Capped at MAX_LATEST_SNAPSHOT_ROWS so a huge multi-month gap never produces an unreadable/oversized PNG.
    """
    if not rows:
        return []
    start_idx = max(0, len(rows) - max(len(last_chunk), MIN_LATEST_SNAPSHOT_ROWS))

    latest_date = rows[-1]['short_date']
    if latest_date:
        day_start = len(rows) - 1
        while day_start > 0 and rows[day_start - 1]['short_date'] == latest_date:
            day_start -= 1
        start_idx = min(start_idx, day_start)

    if last_sent_at is not None:
        unsent_start = None
        for i, row in enumerate(rows):
            row_created = row.get('created_at')
            row_event = row.get('event_dt')
            if (row_created and row_created >= last_sent_at) or (row_event and row_event >= last_sent_at):
                unsent_start = i
                break
        if unsent_start is not None:
            start_idx = min(start_idx, unsent_start)

    if len(rows) - start_idx > MAX_LATEST_SNAPSHOT_ROWS:
        start_idx = len(rows) - MAX_LATEST_SNAPSHOT_ROWS

    return rows[start_idx:]


def render_internal_ledger_pngs(party_customer, *, only_last_page: bool = False) -> list[bytes]:
    """Render a Shop Boy (MTSHOP) customer's InternalLedgerEntry statement."""
    from backend.parties.models import InternalLedgerEntry

    entries = list(
        InternalLedgerEntry.objects.filter(customer=party_customer)
        .exclude(description__iregex=r'\((cash|upi|mix|mixed)\)')
        .select_related('customer', 'created_by')
        .order_by('created_at', 'id')
    )

    running = Decimal('0.00')
    total_debit_all = Decimal('0.00')
    total_credit_all = Decimal('0.00')
    rows: list[dict] = []
    for e in entries:
        prev_running = running
        amt = Decimal(str(e.amount or 0))
        is_debit = e.entry_type == 'debit'
        if is_debit:
            running += amt
            total_debit_all += amt
        else:
            running -= amt
            total_credit_all += amt
        dt = e.created_at
        if dt and timezone.is_aware(dt):
            dt = timezone.localtime(dt)
        particulars = (e.description or '').strip() or e.entry_type.title()
        rows.append(
            {
                'idx': len(rows) + 1,
                'date': dt.strftime('%d/%m/%Y %-I:%M %p') if dt else '',
                'short_date': dt.strftime('%d/%m/%Y') if dt else '',
                'desc': particulars,
                'debit': _fmt_indian_num(amt) if is_debit else '',
                'credit': _fmt_indian_num(amt) if not is_debit else '',
                'balance': _fmt_dr_cr(running),
                'bal_positive': running >= 0,
                'prev_balance': prev_running,
                'is_opening': False,
                'created_at': e.created_at,
                'event_dt': dt,
            }
        )

    last_sent_at = None
    if only_last_page and rows:
        from .models import WABADispatchLog

        last_sent_at = (
            WABADispatchLog.objects.filter(
                event_type=WABADispatchLog.EVENT_LEDGER,
                customer_id=party_customer.id,
            )
            .exclude(status__in=('failed', 'skipped', 'dry_run', 'pending'))
            .order_by('-created_at')
            .values_list('created_at', flat=True)
            .first()
        )
    return _render_ledger_statement_pngs(
        party_customer.name,
        rows,
        total_debit_all,
        total_credit_all,
        running,
        only_last_page=only_last_page,
        last_sent_at=last_sent_at,
        header_label='Shop Boys Ledger',
    )


def render_credit_ledger_pngs(credit_customer, *, only_last_page: bool = False) -> list[bytes]:
    """Render a CreditCustomer's ledger statement (or Shop Boys Ledger if MTSHOP)."""
    from django.db.models import Q
    from backend.credit.models import CreditLedgerEntry
    from backend.credit.serializers import CreditLedgerEntrySerializer
    from backend.parties.internal_ledger_utils import _customer_is_mtshop

    party_customer = getattr(credit_customer, 'linked_customer', None)
    if party_customer and _customer_is_mtshop(party_customer):
        return render_internal_ledger_pngs(party_customer, only_last_page=only_last_page)

    entries = list(
        CreditLedgerEntry.objects.filter(customer=credit_customer)
        .exclude(
            Q(invoice__isnull=False, invoice__status='void')
            | Q(source_pos_invoice__isnull=False, source_pos_invoice__status='void')
            | Q(credit_return__isnull=False, credit_return__status='void')
        )
        .select_related('invoice', 'source_pos_invoice', 'credit_return', 'payment')
        .order_by('id')
    )
    serialized = CreditLedgerEntrySerializer(entries, many=True).data

    running = Decimal('0.00')
    total_debit_all = Decimal('0.00')
    total_credit_all = Decimal('0.00')
    rows: list[dict] = []
    for e, raw in zip(entries, serialized):
        prev_running = running
        amt = Decimal(str(e.amount or 0))
        is_debit = e.entry_type == 'debit'
        if is_debit:
            running += amt
            total_debit_all += amt
        else:
            running -= amt
            total_credit_all += amt
        dt = e.created_at
        if e.payment_id and e.payment and e.payment.paid_at:
            dt = e.payment.paid_at
        elif e.credit_return_id and e.credit_return and e.credit_return.created_at:
            dt = e.credit_return.created_at
        elif e.invoice_id and e.invoice and e.invoice.created_at:
            dt = e.invoice.created_at
        elif e.source_pos_invoice_id and e.source_pos_invoice and e.source_pos_invoice.created_at:
            dt = e.source_pos_invoice.created_at
        if dt and timezone.is_aware(dt):
            dt = timezone.localtime(dt)

        particulars = (raw.get('particulars') or '').strip() or (e.description or e.entry_type.title())
        rows.append(
            {
                'idx': len(rows) + 1,
                'date': dt.strftime('%d/%m/%Y %-I:%M %p') if dt else '',
                'short_date': dt.strftime('%d/%m/%Y') if dt else '',
                'desc': particulars,
                'debit': _fmt_indian_num(amt) if is_debit else '',
                'credit': _fmt_indian_num(amt) if not is_debit else '',
                'balance': _fmt_dr_cr(running),
                'bal_positive': running >= 0,
                'prev_balance': prev_running,
                'is_opening': False,
                'created_at': e.created_at,
                'event_dt': dt,
            }
        )

    last_sent_at = None
    if only_last_page and rows:
        from .models import WABADispatchLog

        last_sent_at = (
            WABADispatchLog.objects.filter(
                event_type=WABADispatchLog.EVENT_LEDGER,
                dedupe_key__startswith=f'credledger:{credit_customer.id}:',
            )
            .exclude(status__in=('failed', 'skipped', 'dry_run', 'pending'))
            .order_by('-created_at')
            .values_list('created_at', flat=True)
            .first()
        )
    return _render_ledger_statement_pngs(
        credit_customer.name,
        rows,
        total_debit_all,
        total_credit_all,
        running,
        only_last_page=only_last_page,
        last_sent_at=last_sent_at,
        header_label='Credit Ledger',
    )


def _render_ledger_statement_pngs(
    customer_name: str,
    rows: list[dict],
    total_debit_all: Decimal,
    total_credit_all: Decimal,
    running: Decimal,
    *,
    only_last_page: bool = False,
    last_sent_at=None,
    header_label: str = 'Credit Ledger',
) -> list[bytes]:
    chunks = _chunk(rows, 15)
    part_count = len(chunks)

    if only_last_page and rows:
        last_chunk = _select_latest_ledger_rows(rows, chunks[-1], last_sent_at=last_sent_at)
        pages_to_render = [(part_count, last_chunk, len(rows) > len(last_chunk))]
    else:
        pages_to_render = [(idx, ch, idx > 1) for idx, ch in enumerate(chunks, start=1)]

    teal = '#0f766e'
    teal_head = '#e6f4f1'
    border_col = '#cbd5e1'
    debit_bg = '#fee2e2'
    debit_text = '#b91c1c'
    credit_bg = '#dcfce7'
    credit_text = '#15803d'
    now_str = timezone.localtime(timezone.now()).strftime('%d/%m/%Y %-I:%M %p')

    docs: list[str] = []
    for part_idx, raw_page_rows, has_prior in pages_to_render:
        page_rows = list(raw_page_rows)
        first_idx = page_rows[0]['idx'] if page_rows else 1
        last_idx = page_rows[-1]['idx'] if page_rows else 0
        first_date = page_rows[0]['short_date'] if page_rows else ''
        last_date = page_rows[-1]['short_date'] if page_rows else ''
        date_range_str = (
            f'({first_date})'
            if first_date and last_date and first_date == last_date
            else (f'({first_date} - {last_date})' if first_date and last_date else '')
        )

        display_rows = list(page_rows)
        if has_prior and page_rows:
            display_rows.insert(
                0,
                {
                    'date': '',
                    'desc': 'Balance Carried Forward',
                    'debit': '',
                    'credit': '',
                    'balance': _fmt_dr_cr(page_rows[0]['prev_balance']),
                    'bal_positive': page_rows[0]['prev_balance'] >= 0,
                    'is_opening': True,
                },
            )

        is_final_page = part_idx == part_count
        rows_html_parts = []
        for r in display_rows:
            is_open = r.get('is_opening')
            row_bg = '#f8fafc' if is_open else '#ffffff'
            d_bg = debit_bg if r['debit'] else row_bg
            c_bg = credit_bg if r['credit'] else row_bg
            b_color = debit_text if r.get('bal_positive', True) else credit_text
            weight = '700' if is_open else '500'
            rows_html_parts.append(
                f'<tr style="background:{row_bg};">'
                f'<td style="border:1px solid {border_col};padding:7px 8px;width:136px;white-space:nowrap;color:#334155;">{_esc(r["date"])}</td>'
                f'<td style="border:1px solid {border_col};padding:7px 8px;font-weight:{weight};color:#0f172a;">{_esc(r["desc"])}</td>'
                f'<td style="border:1px solid {border_col};padding:7px 8px;text-align:right;width:108px;background:{d_bg};color:{debit_text};font-weight:600;">{_esc(r["debit"])}</td>'
                f'<td style="border:1px solid {border_col};padding:7px 8px;text-align:right;width:108px;background:{c_bg};color:{credit_text};font-weight:600;">{_esc(r["credit"])}</td>'
                f'<td style="border:1px solid {border_col};padding:7px 8px;text-align:right;width:124px;color:{b_color};font-weight:700;">{_esc(r["balance"])}</td>'
                f'</tr>'
            )

        if is_final_page and rows:
            closing_color = debit_text if running >= 0 else credit_text
            rows_html_parts.append(
                f'<tr style="background:#f1f5f9;font-weight:700;">'
                f'<td style="border:1px solid {border_col};padding:8px;"></td>'
                f'<td style="border:1px solid {border_col};padding:8px;color:#0f172a;">Grand Total</td>'
                f'<td style="border:1px solid {border_col};padding:8px;text-align:right;background:{debit_bg};color:{debit_text};">{_esc(_fmt_indian_num(total_debit_all))}</td>'
                f'<td style="border:1px solid {border_col};padding:8px;text-align:right;background:{credit_bg};color:{credit_text};">{_esc(_fmt_indian_num(total_credit_all))}</td>'
                f'<td style="border:1px solid {border_col};padding:8px;text-align:right;color:{closing_color};">{_esc(_fmt_dr_cr(running))}</td>'
                f'</tr>'
            )

        part_line = (
            f'Part {part_idx} of {part_count} · Lines {first_idx}–{last_idx}'
            if page_rows
            else ''
        )
        continued_line = (
            f'<div style="font-size:11px;font-weight:600;color:#334155;margin-bottom:6px;">Entries continued...</div>'
            if has_prior
            else ''
        )
        doc = f"""<!doctype html>
<html><head><meta charset="utf-8"><style>body{{margin:0;padding:0;background:#fff;font-family:Arial,Helvetica,sans-serif;}}</style></head>
<body>
  <div id="ledger-print-root" style="width:794px;min-height:1123px;margin:0 auto;background:#fff;color:#0f172a;font-size:12px;line-height:1.4;box-sizing:border-box;display:flex;flex-direction:column;border:3px solid {teal};">
    <div style="background:{teal};padding:12px 20px;color:#fff;display:flex;justify-content:space-between;align-items:center;">
      <div style="font-size:18px;font-weight:800;">{_esc(SHOP_NAME)}</div>
      <div style="font-size:12px;font-weight:700;">{_esc(header_label)}</div>
    </div>
    <div style="padding:14px 20px 8px;text-align:center;">
      <div style="font-size:17px;font-weight:800;color:#0f172a;">{_esc_name(customer_name)} Statement</div>
      {f'<div style="font-size:11px;color:#475569;margin-top:2px;">{_esc(date_range_str)}</div>' if date_range_str else ''}
      {f'<div style="font-size:11px;font-weight:700;color:#334155;margin-top:3px;">{_esc(part_line)}</div>' if part_line else ''}
    </div>
    <div style="padding:6px 18px 14px;flex:1;">
      {continued_line}
      <table style="width:100%;border-collapse:collapse;font-size:12px;">
        <thead>
          <tr style="background:{teal_head};color:#0f172a;font-weight:700;">
            <th style="border:1px solid {border_col};padding:8px;text-align:left;width:136px;">Date</th>
            <th style="border:1px solid {border_col};padding:8px;text-align:left;">Particulars</th>
            <th style="border:1px solid {border_col};padding:8px;text-align:right;width:108px;background:{debit_bg};">Debit(-)</th>
            <th style="border:1px solid {border_col};padding:8px;text-align:right;width:108px;background:{credit_bg};">Credit(+)</th>
            <th style="border:1px solid {border_col};padding:8px;text-align:right;width:124px;">Balance</th>
          </tr>
        </thead>
        <tbody>{"".join(rows_html_parts)}</tbody>
      </table>
      <div style="display:flex;justify-content:space-between;font-size:10px;color:#64748b;margin-top:10px;">
        <div>Report Generated : {_esc(now_str)}</div>
        <div>Page {part_idx} of {part_count}</div>
      </div>
    </div>
    <div style="margin-top:auto;background:{teal};padding:8px 20px;color:#fff;display:flex;justify-content:space-between;align-items:center;font-size:11px;font-weight:700;">
      <div>{_esc(SHOP_NAME)}</div>
      <div>{_esc(header_label)}</div>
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
