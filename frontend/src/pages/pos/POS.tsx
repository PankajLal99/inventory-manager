import { useState, useRef, useEffect, useCallback, useMemo } from 'react';
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import { posApi, productsApi, catalogApi, customersApi, wabaApi } from '../../lib/api';
import { parseBarcodesFromInput, looksLikeBarcode, sanitizeScannedBarcode } from '../../lib/scanningQueue';
import { formatNumber, formatAmountINR, formatAppDate, getStockInfo, toLocalDateString, dateStringWithCurrentTimeISO } from '../../lib/utils';
import { getMobileNumberError, normalizeMobileNumber } from '../../lib/validation';
import ProductName from '../../components/ProductName';
import { creditAmountInWords } from '../credit/CreditInvoiceDocument';
import CartLineScannedTime, { getCartLineScanSummary } from '../../components/pos/CartLineScannedTime';
import { auth } from '../../lib/auth';
import { isEmergencyMaskActive, scaleForEmergencyMask } from '../../lib/emergencyMaskGuard';
import {
  loadUserCarts,
  saveUserCarts,
  addCartTab,
  updateCartTab,
  removeCartTab,
  setActiveTab,
  getUserTabs,
  getActiveTabId,
  getUsernameFromToken,
  loadTradeInsByCart,
  saveTradeInsByCart,
  clearStoredTradeInsForCart,
  type CartTab,
  type UserCarts
} from '../../lib/cartStorage';
import Button from '../../components/ui/Button';
import Input from '../../components/ui/Input';
import Select from '../../components/ui/Select';
import Modal from '../../components/ui/Modal';
import BarcodeScanner from '../../components/BarcodeScanner';
import ToastContainer from '../../components/ui/Toast';
import type { Toast } from '../../components/ui/Toast';
import { ShoppingCart, Search, Plus, Minus, Trash2, Barcode, CheckCircle, XCircle, Camera, AlertTriangle, User, FileText, ChevronDown, ChevronUp, Sparkles, UserPlus, X, Trash, Store, Edit, Wrench, Phone, Package, DollarSign, Lock, LockOpen, Eye, EyeOff, ListOrdered, RefreshCw } from 'lucide-react';
import html2canvas from 'html2canvas';
import ProductForm from '../products/ProductForm';
import RepairModal from './RepairModal';
import ReplacementPOS from '../replacement/ReplacementPOS';
import usePosKeyboardShortcuts from './hooks/usePosKeyboardShortcuts';
import ShortcutsHelpModal from '../../components/ShortcutsHelpModal';
import {
  posTradeInCreditTotal,
  posTradeInPayload,
  soldLineCreditFromInvoiceItem,
  type PosTradeInLine,
  type PosTradeInReturnTag,
} from './PosTradeInCartModal';
import {
  buildThermalPrintCss,
  buildThermalReceiptHeaderHtml,
  buildThermalReceiptFooterHtml,
  formatThermalItemName,
  loadThermalPrintSettings,
  printThermalHtml,
  THERMAL_ITEMS_TABLE_HEAD_HTML,
} from '../../utils/thermalPrintStyles';
import { useSubmitLock, isSubmitBlocked } from '../../hooks/useSubmitLock';
import {
  chunkInvoiceRowsForExport,
  invoiceSnapshotPageCount,
  useInvoiceExportSplit,
} from '../invoices/invoiceExportSettings';

function escapeHtml(s: unknown): string {
  return String(s ?? '')
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;');
}

const POS_SNAPSHOT_SHOP_NAME = 'MANISH TRADERS';
const POS_SNAPSHOT_WIDTH = 794;
const POS_SNAPSHOT_HEIGHT = 1123;

/** Orange / amber theme — matches credit invoice look (no ledger balance fields). */
const POS_SNAP_THEME = {
  primary: '#d97706',
  primaryPale: '#fffbeb',
  primaryBorder: '#fbbf24',
  secondary: '#78350f',
  secondaryMuted: '#92400e',
  text: '#1c1917',
  textMuted: '#57534e',
  white: '#ffffff',
  rowAlt: '#fff7ed',
  tableHead: '#fef3c7',
};

type CartSnapshotRow = {
  idx: number;
  name: string;
  qty: number;
  unitPrice: number;
  lineTotal: number;
};

function fmtSnapQty(qty: number): string {
  return Number.isInteger(qty) ? String(qty) : formatNumber(qty, 3);
}

function posSnapshotHeaderShapes(): string {
  return `
    <div style="position:absolute;top:-48px;left:48px;width:128px;height:128px;border-radius:50%;background:rgba(255,255,255,0.14);z-index:0;"></div>
    <div style="position:absolute;bottom:-36px;left:28%;width:72px;height:72px;border-radius:50%;background:rgba(251,191,36,0.5);z-index:0;"></div>
    <div style="position:absolute;bottom:8px;left:-18px;width:56px;height:56px;border-radius:12px;background:rgba(255,255,255,0.1);transform:rotate(-12deg);z-index:0;"></div>
  `;
}

function posSnapshotFooterShapes(): string {
  const T = POS_SNAP_THEME;
  return `
    <div style="position:absolute;bottom:-20px;right:24px;width:64px;height:64px;border-radius:50%;background:${T.primaryBorder};opacity:0.35;"></div>
    <div style="position:absolute;top:16px;left:-12px;width:40px;height:40px;border-radius:10px;background:${T.primary};opacity:0.12;transform:rotate(20deg);"></div>
  `;
}

/**
 * Themed A4 cart snapshot HTML (orange/amber like credit invoice).
 * No previous-balance / ledger fields — sale totals only.
 */
function buildCartSnapshotHtml(opts: {
  cartLabel: string;
  headerDate: string;
  storeName: string;
  customerName: string;
  rows: CartSnapshotRow[];
  partIndex: number;
  partCount: number;
  totalItemCount: number;
  showTotals: boolean;
  totalQty: number;
  subtotal: number;
  tradeIn: number;
  total: number;
}): string {
  const {
    cartLabel,
    headerDate,
    storeName,
    customerName,
    rows,
    partIndex,
    partCount,
    totalItemCount,
    showTotals,
    totalQty,
    subtotal,
    tradeIn,
    total,
  } = opts;
  const T = POS_SNAP_THEME;
  const shopName = POS_SNAPSHOT_SHOP_NAME;

  const partNote =
    partCount > 1
      ? `<div style="font-size:11px;margin-top:8px;color:${T.textMuted};font-weight:600;">Part ${partIndex} of ${partCount}${
          rows.length ? ` · Lines ${rows[0].idx}–${rows[rows.length - 1].idx}` : ''
        }</div>`
      : '';

  const bodyRows = rows
    .map(
      (r, i) => `<tr style="background:${i % 2 === 1 ? T.rowAlt : T.white};">
      <td style="border:1px solid ${T.primaryBorder};padding:7px 8px;text-align:center;width:42px;font-size:12px;color:${T.secondaryMuted};font-weight:600;">${r.idx}</td>
      <td style="border:1px solid ${T.primaryBorder};padding:7px 8px;text-align:left;font-size:12px;font-weight:600;color:${T.text};">${escapeHtml(r.name)}</td>
      <td style="border:1px solid ${T.primaryBorder};padding:7px 8px;text-align:right;width:64px;font-size:12px;font-weight:600;">${escapeHtml(fmtSnapQty(r.qty))}</td>
      <td style="border:1px solid ${T.primaryBorder};padding:7px 8px;text-align:center;width:52px;font-size:12px;color:${T.textMuted};">Pcs.</td>
      <td style="border:1px solid ${T.primaryBorder};padding:7px 8px;text-align:right;width:80px;font-size:12px;">${escapeHtml(formatAmountINR(r.unitPrice))}</td>
      <td style="border:1px solid ${T.primaryBorder};padding:7px 8px;text-align:right;width:96px;font-size:12px;font-weight:700;color:${T.secondary};">${escapeHtml(formatAmountINR(r.lineTotal))}</td>
    </tr>`
    )
    .join('');

  const emptyRow = `<tr>
    <td colspan="6" style="border:1px solid ${T.primaryBorder};padding:28px;text-align:center;font-size:12px;color:#a8a29e;">No line items</td>
  </tr>`;

  const qtyFooterRow = showTotals
    ? `<tr>
      <td style="border:1px solid ${T.secondaryMuted};padding:7px 8px;background:${T.tableHead};"></td>
      <td style="border:1px solid ${T.secondaryMuted};padding:7px 8px;background:${T.tableHead};font-size:12px;font-weight:700;color:${T.secondary};">Total Quantity</td>
      <td colspan="2" style="border:1px solid ${T.secondaryMuted};padding:7px 8px;background:${T.tableHead};text-align:right;font-size:12px;font-weight:700;color:${T.secondary};">${escapeHtml(fmtSnapQty(totalQty))} Pcs.</td>
      <td style="border:1px solid ${T.secondaryMuted};padding:7px 8px;background:${T.tableHead};"></td>
      <td style="border:1px solid ${T.secondaryMuted};padding:7px 8px;background:${T.tableHead};"></td>
    </tr>`
    : '';

  const summaryRow = (label: string, value: string) => `
    <tr>
      <td style="padding:8px 14px;font-size:12px;color:${T.textMuted};font-weight:600;border-bottom:1px solid ${T.primaryBorder};">${label}</td>
      <td style="padding:8px 14px;font-size:12px;text-align:right;font-weight:700;color:${T.text};border-bottom:1px solid ${T.primaryBorder};">${value}</td>
    </tr>`;

  const summaryBlock = showTotals
    ? `<table style="width:100%;border-collapse:collapse;margin-top:14px;border:2px solid ${T.primary};font-size:12px;">
        <tr>
          <td colspan="2" style="padding:9px 14px;background:${T.primary};color:${T.white};font-weight:700;font-size:11px;letter-spacing:0.5px;text-transform:uppercase;">Invoice Summary</td>
        </tr>
        ${summaryRow('Total Items', `${escapeHtml(String(totalItemCount))} ${totalItemCount === 1 ? 'Line' : 'Lines'} · ${escapeHtml(fmtSnapQty(totalQty))} Pcs.`)}
        ${summaryRow('Sub Total', `₹ ${escapeHtml(formatAmountINR(subtotal))}`)}
        ${
          tradeIn > 0
            ? summaryRow('Trade-in', `− ₹ ${escapeHtml(formatAmountINR(tradeIn))}`)
            : ''
        }
        <tr>
          <td style="padding:9px 14px;font-size:12px;color:${T.white};font-weight:700;background:${T.primary};">Total</td>
          <td style="padding:9px 14px;font-size:12px;text-align:right;font-weight:800;color:${T.white};background:${T.primary};">₹ ${escapeHtml(formatAmountINR(total))}</td>
        </tr>
      </table>
      <div style="margin-top:12px;padding:10px 14px;background:${T.white};border:1px solid ${T.primaryBorder};border-left:4px solid ${T.primary};font-size:12px;line-height:1.5;">
        <span style="color:${T.secondary};font-weight:700;">Amount in Words: </span>
        <span style="color:${T.text};font-weight:600;">${escapeHtml(creditAmountInWords(total))}</span>
      </div>`
    : '';

  const footer = showTotals
    ? `<div style="position:relative;overflow:hidden;padding:16px 24px 20px;border-top:3px solid ${T.primary};background:${T.primaryPale};">
        ${posSnapshotFooterShapes()}
        ${summaryBlock}
        <table style="position:relative;width:100%;border-collapse:collapse;font-size:12px;margin-top:18px;">
          <tr>
            <td style="width:50%;vertical-align:bottom;padding:0 16px 0 0;">
              <div style="font-weight:700;color:${T.secondary};text-transform:uppercase;letter-spacing:0.4px;font-size:11px;">Terms &amp; Conditions</div>
              <div style="font-size:12px;color:${T.textMuted};margin-top:5px;line-height:1.45;">Goods once sold will not be taken back. Please check items before leaving the counter.</div>
            </td>
            <td style="width:50%;vertical-align:bottom;text-align:center;padding:0 0 0 16px;">
              <div style="height:32px;"></div>
              <div style="display:inline-block;border-top:2px solid ${T.secondaryMuted};padding:5px 18px 0;font-size:12px;font-weight:700;color:${T.secondary};">Receiver's Signature</div>
            </td>
          </tr>
        </table>
        <div style="position:relative;margin-top:14px;text-align:center;font-size:11px;color:${T.textMuted};">Thank you for your business · ${escapeHtml(shopName)}</div>
      </div>`
    : partCount > 1
      ? `<div style="border-top:2px dashed ${T.primaryBorder};padding:12px 24px;font-size:12px;text-align:right;color:${T.secondaryMuted};font-weight:600;background:${T.primaryPale};">Continued on next page…</div>`
      : '';

  return `<!doctype html>
<html>
<head>
  <meta charset="UTF-8" />
  <title>POS Snapshot — ${escapeHtml(shopName)}</title>
</head>
<body style="margin:0;padding:0;background:#e7e5e4;font-size:12px;">
  <div id="pos-snapshot-root" style="width:${POS_SNAPSHOT_WIDTH}px;min-height:${POS_SNAPSHOT_HEIGHT}px;margin:0;background:${T.white};color:${T.text};font-family:Arial,Helvetica,sans-serif;font-size:12px;line-height:1.4;box-sizing:border-box;display:flex;flex-direction:column;border:3px solid ${T.primary};">

    <div style="position:relative;overflow:hidden;background:${T.primary};padding:20px 28px;color:${T.white};">
      ${posSnapshotHeaderShapes()}
      <table style="position:relative;z-index:1;width:100%;border-collapse:collapse;color:${T.white};">
        <tr>
          <td style="vertical-align:middle;">
            <div style="font-size:24px;font-weight:800;letter-spacing:1px;text-transform:uppercase;line-height:1.2;color:${T.white};">${escapeHtml(shopName)}</div>
            <div style="font-size:11px;font-weight:600;margin-top:5px;letter-spacing:0.5px;text-transform:uppercase;color:${T.white};">Sale Invoice · Draft</div>
          </td>
          <td style="vertical-align:middle;text-align:right;width:240px;color:${T.white};">
            <div style="font-size:11px;font-weight:700;letter-spacing:0.5px;text-transform:uppercase;color:${T.white};">Cart / Ref.</div>
            <div style="font-size:15px;font-weight:800;margin-top:4px;letter-spacing:0.3px;color:${T.white};">${escapeHtml(cartLabel)}</div>
          </td>
        </tr>
      </table>
    </div>

    <table style="width:100%;border-collapse:collapse;table-layout:fixed;background:${T.primaryPale};border-bottom:2px solid ${T.primaryBorder};font-size:12px;">
      <tr>
        <td style="width:58%;vertical-align:top;padding:14px 20px;border-right:1px solid ${T.primaryBorder};">
          <div style="font-size:11px;font-weight:700;color:${T.secondary};text-transform:uppercase;letter-spacing:0.4px;margin-bottom:6px;">Bill To</div>
          <div style="font-size:15px;font-weight:800;text-transform:uppercase;letter-spacing:0.2px;color:${T.text};line-height:1.25;">${escapeHtml(customerName || '—')}</div>
          ${storeName ? `<div style="font-size:12px;color:${T.textMuted};margin-top:4px;font-weight:600;">Store: ${escapeHtml(storeName)}</div>` : ''}
          ${partNote}
        </td>
        <td style="width:42%;vertical-align:top;padding:14px 20px;">
          <table style="width:100%;border-collapse:collapse;font-size:12px;">
            <tr>
              <td style="padding:0 0 8px 0;font-weight:600;color:${T.secondaryMuted};white-space:nowrap;">Dated</td>
              <td style="padding:0 0 8px 0;font-weight:700;text-align:right;color:${T.text};">${escapeHtml(headerDate)}</td>
            </tr>
            <tr>
              <td style="padding:0;font-weight:600;color:${T.secondaryMuted};white-space:nowrap;">Items</td>
              <td style="padding:0;text-align:right;font-weight:700;color:${T.primary};">${escapeHtml(String(totalItemCount))}</td>
            </tr>
          </table>
        </td>
      </tr>
    </table>

    <table style="width:100%;border-collapse:collapse;font-size:12px;table-layout:fixed;flex-shrink:0;">
      <thead>
        <tr style="background:${T.tableHead};">
          <th style="border:1px solid ${T.secondaryMuted};padding:8px 6px;text-align:center;font-weight:700;color:${T.secondary};width:42px;font-size:11px;">S.N.</th>
          <th style="border:1px solid ${T.secondaryMuted};padding:8px 8px;text-align:left;font-weight:700;color:${T.secondary};font-size:11px;">Description of Goods</th>
          <th style="border:1px solid ${T.secondaryMuted};padding:8px 6px;text-align:right;font-weight:700;color:${T.secondary};width:64px;font-size:11px;">Qty.</th>
          <th style="border:1px solid ${T.secondaryMuted};padding:8px 6px;text-align:center;font-weight:700;color:${T.secondary};width:52px;font-size:11px;">Unit</th>
          <th style="border:1px solid ${T.secondaryMuted};padding:8px 6px;text-align:right;font-weight:700;color:${T.secondary};width:80px;font-size:11px;">Rate (₹)</th>
          <th style="border:1px solid ${T.secondaryMuted};padding:8px 8px;text-align:right;font-weight:700;color:${T.secondary};width:96px;font-size:11px;">Amount (₹)</th>
        </tr>
      </thead>
      <tbody>
        ${bodyRows || emptyRow}
        ${qtyFooterRow}
      </tbody>
    </table>

    <div style="flex:1;min-height:20px;"></div>

    ${footer}
  </div>
</body>
</html>`;
}

async function renderSnapshotHtmlToBlob(
  iframe: HTMLIFrameElement,
  html: string
): Promise<Blob | null> {
  const doc = iframe.contentDocument;
  if (!doc) return null;

  doc.open();
  doc.write(html);
  doc.close();

  await new Promise((r) => window.setTimeout(r, 150));

  const root =
    (doc.getElementById('pos-snapshot-root') as HTMLElement | null) || doc.body;
  const w = POS_SNAPSHOT_WIDTH;
  const h = Math.max(
    POS_SNAPSHOT_HEIGHT,
    Math.ceil(root.scrollHeight || root.offsetHeight || 1)
  );
  iframe.style.height = `${h + 8}px`;

  const canvas = await html2canvas(root, {
    scale: 2,
    useCORS: true,
    logging: false,
    backgroundColor: '#ffffff',
    windowWidth: w,
    windowHeight: h,
    width: w,
    height: h,
  });

  return new Promise((resolve) => canvas.toBlob((b) => resolve(b), 'image/png', 1));
}

type LocalLockChange = { at: number; locked: boolean };

/** Once a cart is locked, keep it locked unless backend or user explicitly unlocks. */
function mergeCartLocked(...sources: (boolean | undefined | null)[]): boolean {
  return sources.some((s) => s === true);
}

/** Backend lock sync with cross-device support and protection for in-flight local changes. */
function syncCartLocked(
  backend?: boolean | null,
  stored?: boolean,
  state?: boolean,
  recentLocal?: LocalLockChange | null,
): boolean {
  const recentMs = recentLocal ? Date.now() - recentLocal.at : Infinity;
  const recentActive = recentLocal != null && recentMs < 30000;

  if (recentActive && recentLocal!.locked === false) return false;
  if (backend === true) return true;
  const localLocked = mergeCartLocked(stored, state);
  if (recentActive && recentLocal!.locked === true && localLocked) return true;
  if (backend === false) return false;
  return localLocked;
}

async function copyPngBlobToClipboard(blob: Blob): Promise<boolean> {
  const canWriteImage =
    typeof (window as any).ClipboardItem !== 'undefined' &&
    !!navigator.clipboard &&
    typeof (navigator.clipboard as any).write === 'function';
  if (!canWriteImage) return false;
  await (navigator.clipboard as any).write([
    new (window as any).ClipboardItem({ 'image/png': blob }),
  ]);
  return true;
}

export default function POS() {
  const [posMode, setPosMode] = useState<'sale' | 'replacement'>('sale');
  const [replacementCartCount, setReplacementCartCount] = useState<number>(0);
  const exportSplit = useInvoiceExportSplit();
  const snapshotRowsPerPage = exportSplit.rowsPerPage;
  const [username, setUsername] = useState<string | null>(null);
  const [cartTabs, setCartTabs] = useState<CartTab[]>([]);
  const [activeTabId, setActiveTabId] = useState<number | null>(null);
  const [cartId, setCartId] = useState<number | null>(null);
  const [barcodeInput, setBarcodeInput] = useState('');
  const [debouncedBarcodeInput, setDebouncedBarcodeInput] = useState('');
  const [barcodeStatus, setBarcodeStatus] = useState<'idle' | 'success' | 'error'>('idle');
  const [barcodeMessage, setBarcodeMessage] = useState('');
  const [showScanner, setShowScanner] = useState(false);
  const [strictBarcodeMode, setStrictBarcodeMode] = useState(true); // Default to strict mode
  const [toasts, setToasts] = useState<Toast[]>([]);
  const [invoiceType, setInvoiceType] = useState<'cash' | 'upi' | 'pending' | 'mixed' | 'credit'>('cash');
  const [invoiceDate, setInvoiceDate] = useState<string>(() => toLocalDateString(new Date()));
  const [cashAmount, setCashAmount] = useState<string>('');
  const [upiAmount, setUpiAmount] = useState<string>('');
  const [selectedCustomer, setSelectedCustomer] = useState<any>(null);
  const [customerSearch, setCustomerSearch] = useState('');
  const [debouncedCustomerSearch, setDebouncedCustomerSearch] = useState('');
  const [customerDropdownOpen, setCustomerDropdownOpen] = useState(false);

  useEffect(() => {
    const trimmed = customerSearch.trim();
    if (!trimmed) {
      setDebouncedCustomerSearch('');
      return;
    }
    const handler = setTimeout(() => {
      setDebouncedCustomerSearch(trimmed);
    }, 300);
    return () => clearTimeout(handler);
  }, [customerSearch]);
  const [isSearchTyped, setIsSearchTyped] = useState(false);
  const [showCreateCustomerModal, setShowCreateCustomerModal] = useState(false);
  const [editingPhoneCustomer, setEditingPhoneCustomer] = useState<any>(null);
  const [editingPhoneValue, setEditingPhoneValue] = useState('');
  const [newCustomerName, setNewCustomerName] = useState('');
  const [newCustomerPhone, setNewCustomerPhone] = useState('');
  const [productSearchSelectedIndex, setProductSearchSelectedIndex] = useState(-1);
  const [customerSearchSelectedIndex, setCustomerSearchSelectedIndex] = useState(-1);
  const [editingManualPrice, setEditingManualPrice] = useState<Record<number, string>>({});
  // const [showManualPriceInput] = useState<Record<number, boolean>>({});
  const [expandedBarcodes, setExpandedBarcodes] = useState<Record<number, boolean>>({});
  const [expandedReplacements, setExpandedReplacements] = useState<Record<number, boolean>>({});
  const [itemReplScan, setItemReplScan] = useState<Record<number, string>>({});
  const [itemReplLoading, setItemReplLoading] = useState<Record<number, boolean>>({});
  const [replScannerItemId, setReplScannerItemId] = useState<number | null>(null);
  const [priceErrors, setPriceErrors] = useState<Record<number, string>>({});
  const [selectedStoreId, setSelectedStoreId] = useState<number | null>(null); // For Admin users
  const [showProductForm, setShowProductForm] = useState(false);
  const [editingProductId, setEditingProductId] = useState<number | undefined>();
  const [showRepairModal, setShowRepairModal] = useState(false);
  const [repairContactNo, setRepairContactNo] = useState('');
  const [repairModelName, setRepairModelName] = useState('');
  const [repairBookingAmount, setRepairBookingAmount] = useState('');
  const [showCustomProductModal, setShowCustomProductModal] = useState(false);
  const [customProductName, setCustomProductName] = useState('');
  const [showShortcutsHelp, setShowShortcutsHelp] = useState(false);
  // Bulk add: paste barcodes, check status, add to cart
  const [showBulkModal, setShowBulkModal] = useState(false);
  const [bulkInput, setBulkInput] = useState('');
  const [bulkCheckResult, setBulkCheckResult] = useState<{
    addable: Array<{ barcode: string; barcode_full?: string | null; short_code?: string | null; product_id: number; variant_id?: number | null; product_name: string }>;
    skipped: Array<{ barcode: string; barcode_full?: string | null; short_code?: string | null; reason: string; current_tag?: string | null }>;
  } | null>(null);
  const [bulkCheckLoading, setBulkCheckLoading] = useState(false);
  const [bulkAddLoading, setBulkAddLoading] = useState(false);
  const [discardCartTarget, setDiscardCartTarget] = useState<{
    tabId: number;
    label: string;
    itemCount: number;
    totalQty?: number;
    barcodeCount?: number;
    totalAmount?: string;
  } | null>(null);
  const [discardOtp, setDiscardOtp] = useState('');
  const [discardOtpSending, setDiscardOtpSending] = useState(false);
  const [discardOtpMaskedPhone, setDiscardOtpMaskedPhone] = useState('+91 ••••••6161');
  const [discardOtpError, setDiscardOtpError] = useState('');
  const [discardOtpVerifying, setDiscardOtpVerifying] = useState(false);
  const [verifyingDiscardTabId, setVerifyingDiscardTabId] = useState<number | null>(null);
  const [tradeInLinesByCart, setTradeInLinesByCart] = useState<Record<number, PosTradeInLine[]>>({});
  const [tradeInsHydrated, setTradeInsHydrated] = useState(false);
  const tradeInLines = useMemo(
    () => (cartId != null ? tradeInLinesByCart[cartId] ?? [] : []),
    [cartId, tradeInLinesByCart]
  );
  const setTradeInLinesForCart = useCallback(
    (targetCartId: number, lines: PosTradeInLine[] | ((prev: PosTradeInLine[]) => PosTradeInLine[])) => {
      setTradeInLinesByCart((prev) => {
        const current = prev[targetCartId] ?? [];
        const next = typeof lines === 'function' ? lines(current) : lines;
        posApi.carts.update(targetCartId, { pos_trade_ins: next }).catch(() => {});
        if (next.length === 0) {
          if (!(targetCartId in prev)) return prev;
          const copy = { ...prev };
          delete copy[targetCartId];
          return copy;
        }
        return { ...prev, [targetCartId]: next };
      });
    },
    []
  );
  const clearTradeInForCart = useCallback((id: number) => {
    setTradeInLinesByCart((prev) => {
      if (!(id in prev)) return prev;
      const next = { ...prev };
      delete next[id];
      return next;
    });
    posApi.carts.update(id, { pos_trade_ins: [] }).catch(() => {});
    const uname = getUsernameFromToken();
    if (uname) clearStoredTradeInsForCart(uname, id);
  }, []);
  // Inline purchase price (cost) when item has no selling/purchase price - e.g. custom product
  const [editingPurchasePrice, setEditingPurchasePrice] = useState<Record<number, string>>({});
  // Live date/time for header (updates every second)
  const [now, setNow] = useState(() => new Date());

  // True when user has selected an invoice date different from today (custom/backdated/forward-dated)
  const isCustomInvoiceDate = useMemo(
    () => invoiceDate !== toLocalDateString(new Date()),
    [invoiceDate]
  );

  // Toggle to show/hide purchase price in cart (default on = visible, blue)
  const [showPurchasePrice, setShowPurchasePrice] = useState(true);
  // Barcode Queue Types and State
  interface QueueItem {
    id: string;
    code: string;
    status: 'pending' | 'processing' | 'success' | 'error';
    message?: string;
    timestamp: number;
  }

  const [scanQueue, setScanQueue] = useState<QueueItem[]>([]);
  const processingQueueIdsRef = useRef<Set<string>>(new Set());
  const MAX_PARALLEL_SCAN_WORKERS = 4;
  const queuedKnownBarcodesRef = useRef<Set<string>>(new Set());
  const latestCartIdRef = useRef<number | null>(null);
  const queueRefreshTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const pendingRefreshCartIdRef = useRef<number | null>(null);
  const queryClient = useQueryClient();
  const barcodeInputRef = useRef<HTMLInputElement>(null);
  const priceInputRefs = useRef<Record<number, HTMLInputElement | null>>({});
  const isTypingInPriceInput = useRef(false);
  const processingBarcodesRef = useRef<Set<string>>(new Set());
  const cartTabsRef = useRef<CartTab[]>([]);
  /** Recent local lock/unlock per cart — protects in-flight changes from stale backend sync. */
  const lockChangeAtRef = useRef<Map<number, LocalLockChange>>(new Map());
  const draftSnapshotFrameRef = useRef<HTMLIFrameElement>(null);
  /** Remaining snapshot PNG parts after the first was copied (25 lines per image). */
  const snapshotPartsQueueRef = useRef<Blob[]>([]);
  const snapshotPartsTotalRef = useRef(0);
  /** UI hint: next image index to copy when cart spans multiple snapshots. */
  const [snapshotClipboardProgress, setSnapshotClipboardProgress] = useState<{
    total: number;
    nextPart: number;
  } | null>(null);

  // Keep an in-memory set of barcodes known to be in cart (or just added by queue)
  // so queue processing doesn't need to block on cart refetch after every item.
  useEffect(() => {
    const nextSet = new Set<string>();
    const currentCartData = queryClient.getQueryData(['cart', cartId]) as any;
    const items = currentCartData?.data?.items || [];
    for (const item of items) {
      const scannedBarcodes = item.scanned_barcodes || [];
      for (const bc of scannedBarcodes) {
        const normalized = String(bc || '').trim();
        if (normalized) nextSet.add(normalized);
      }
      const itemBarcode = String(item?.barcode || '').trim();
      if (itemBarcode) nextSet.add(itemBarcode);
    }
    queuedKnownBarcodesRef.current = nextSet;
  }, [cartId, queryClient]);

  useEffect(() => {
    latestCartIdRef.current = cartId;
  }, [cartId]);

  const scheduleQueueCartRefresh = useCallback((explicitCartId?: number | null) => {
    const resolvedId = explicitCartId ?? latestCartIdRef.current ?? cartId;
    if (resolvedId) {
      pendingRefreshCartIdRef.current = resolvedId;
    }
    if (queueRefreshTimerRef.current) return;
    queueRefreshTimerRef.current = setTimeout(() => {
      const targetId = pendingRefreshCartIdRef.current ?? latestCartIdRef.current ?? cartId;
      pendingRefreshCartIdRef.current = null;
      if (targetId) {
        queryClient.invalidateQueries({ queryKey: ['cart', targetId] });
      } else {
        queryClient.invalidateQueries({ queryKey: ['cart'] });
      }
      queueRefreshTimerRef.current = null;
    }, 250);
  }, [cartId, queryClient]);

  useEffect(() => {
    return () => {
      if (queueRefreshTimerRef.current) {
        clearTimeout(queueRefreshTimerRef.current);
        queueRefreshTimerRef.current = null;
      }
    };
  }, []);

  // Helper to add item to queue
  const addToQueue = useCallback((barcodes: string[]) => {
    const newItems: QueueItem[] = barcodes
      .map(code => sanitizeScannedBarcode(code))
      .filter(code => code.length > 0)
      .map(code => ({
        id: Math.random().toString(36).substring(7),
        code,
        status: 'pending',
        timestamp: Date.now()
      }));

    setScanQueue(prev => [...prev, ...newItems]);
  }, []);

  // Clear queue items that are done (success/error) after delay
  useEffect(() => {
    const interval = setInterval(() => {
      setScanQueue(prev => {
        const now = Date.now();
        // Keep pending/processing items, and recent completed items (< 5 seconds old)
        return prev.filter(item =>
          item.status === 'pending' ||
          item.status === 'processing' ||
          (now - item.timestamp < 5000)
        );
      });
    }, 1000);
    return () => clearInterval(interval);
  }, []);

  // Live date/time tick (every second)
  useEffect(() => {
    const t = setInterval(() => setNow(new Date()), 1000);
    return () => clearInterval(t);
  }, []);

  // Debounce barcode input for search
  useEffect(() => {
    const handler = setTimeout(() => {
      setDebouncedBarcodeInput(barcodeInput);
    }, 300);

    return () => {
      clearTimeout(handler);
    };
  }, [barcodeInput]);

  // Bulk add: parse barcodes (line or space separated)
  const parseBulkBarcodes = useCallback((text: string): string[] => {
    const raw = text.replace(/\r\n/g, '\n').split(/[\n\s]+/).map((s) => s.trim()).filter(Boolean);
    return [...new Set(raw)];
  }, []);
  const formatBarcodeWithHyphens = useCallback((value: string): string => {
    const cleaned = (value || '').replace(/-/g, '');
    if (!cleaned) return value || '';
    return cleaned.replace(/(.{4})/g, '$1-').replace(/-$/, '');
  }, []);
  const formatBarcodeDisplay = useCallback((row: { barcode: string; barcode_full?: string | null; short_code?: string | null }) => {
    const full = row.barcode_full ?? row.barcode;
    const hyphenated = formatBarcodeWithHyphens(full);
    const short = row.short_code?.trim();
    if (short && short !== full && short !== row.barcode) {
      return `${hyphenated} (short: ${short})`;
    }
    return hyphenated;
  }, [formatBarcodeWithHyphens]);

  const handleBulkCheck = useCallback(async () => {
    const barcodes = parseBulkBarcodes(bulkInput);
    if (barcodes.length === 0) {
      setToasts(prev => [...prev, { id: Math.random().toString(36).slice(2), message: 'Paste at least one barcode (line or space separated)', type: 'info' }]);
      return;
    }
    setBulkCheckLoading(true);
    setBulkCheckResult(null);
    try {
      const response = await posApi.carts.bulkBarcodesCheck(barcodes);
      setBulkCheckResult(response.data);
      const addableCount = response.data.addable?.length ?? 0;
      const skippedCount = response.data.skipped?.length ?? 0;
      setToasts(prev => [...prev, {
        id: Math.random().toString(36).slice(2),
        message: addableCount > 0
          ? `${addableCount} barcode(s) can be added to cart.${skippedCount > 0 ? ` ${skippedCount} skipped.` : ''}`
          : skippedCount > 0 ? `${skippedCount} barcode(s) skipped. Only fresh or returned barcodes can be added.` : 'No barcodes could be added.',
        type: addableCount > 0 ? 'success' : 'info',
      }]);
    } catch (err: any) {
      const msg = err?.response?.data?.error || err?.message || 'Failed to check barcodes';
      setToasts(prev => [...prev, { id: Math.random().toString(36).slice(2), message: msg, type: 'error' }]);
      setBulkCheckResult(null);
    } finally {
      setBulkCheckLoading(false);
    }
  }, [bulkInput, parseBulkBarcodes]);

  const handleBulkAddToCart = useCallback(async () => {
    const addable = bulkCheckResult?.addable ?? [];
    if (!cartId || addable.length === 0) return;
    setBulkAddLoading(true);
    try {
      for (const item of addable) {
        await posApi.carts.addItem(cartId, {
          product: item.product_id,
          quantity: 1,
          unit_price: 0,
          barcode: item.barcode,
        });
      }
      queryClient.invalidateQueries({ queryKey: ['cart', cartId] });
      setToasts(prev => [...prev, { id: Math.random().toString(36).slice(2), message: `Added ${addable.length} barcode(s) to cart.`, type: 'success' }]);
      setShowBulkModal(false);
      setBulkInput('');
      setBulkCheckResult(null);
    } catch (err: any) {
      const msg = err?.response?.data?.error || err?.response?.data?.message || err?.message || 'Failed to add to cart';
      setToasts(prev => [...prev, { id: Math.random().toString(36).slice(2), message: msg, type: 'error' }]);
    } finally {
      setBulkAddLoading(false);
    }
  }, [bulkCheckResult, cartId, queryClient]);

  // Get user info to check if Admin
  const [user, setUser] = useState<any>(null);

  // Toast helper function (auto-hide in 2 sec by default)
  const showToast = (
    message: string,
    type: 'success' | 'error' | 'info' = 'success',
    duration = 2000
  ) => {
    const id = Math.random().toString(36).substring(7);
    setToasts((prev) => [...prev, { id, message, type, duration }]);
  };

  const removeToast = useCallback((id: string) => {
    setToasts((prev) => prev.filter((t) => t.id !== id));
  }, []);

  const addTradeInForItem = useCallback(
    async (cartItemId: number, code: string) => {
      const trimmed = code.trim();
      if (!trimmed || cartId == null) return;
      setItemReplLoading((prev) => ({ ...prev, [cartItemId]: true }));
      try {
        const { data } = await posApi.replacement.findInvoiceByBarcode({ barcode: trimmed });
        const inv = data?.invoice;
        if (!inv?.items?.length) {
          showToast('No matching sold item found for this barcode.', 'error');
          return;
        }
        const soldItem = inv.items[0];
        const invoiceItemId = soldItem.id;
        if (tradeInLines.some((l) => l.invoice_item_id === invoiceItemId)) {
          showToast('This item is already in the replacement list.', 'error');
          return;
        }
        const original = soldLineCreditFromInvoiceItem(soldItem);
        const line: PosTradeInLine = {
          id: `${Date.now()}-${Math.random().toString(36).slice(2, 9)}`,
          cart_item_id: cartItemId,
          invoice_item_id: invoiceItemId,
          source_invoice_id: inv.id,
          source_invoice_number: inv.invoice_number || '',
          product_name: soldItem.product_name || soldItem.product?.name || 'Item',
          barcode: soldItem.barcode_value || soldItem.barcode_full || trimmed,
          scanned_barcode: trimmed.toUpperCase(),
          original_line_credit: original,
          accepted_credit: original,
          return_tag: null,
        };
        setTradeInLinesForCart(cartId, (prev) => [...prev, line]);
        setItemReplScan((prev) => ({ ...prev, [cartItemId]: '' }));
      } catch (e: any) {
        const msg =
          e?.response?.data?.message ||
          e?.response?.data?.error ||
          e?.message ||
          'Could not look up barcode';
        showToast(typeof msg === 'string' ? msg : 'Could not look up barcode', 'error');
      } finally {
        setItemReplLoading((prev) => ({ ...prev, [cartItemId]: false }));
      }
    },
    [cartId, setTradeInLinesForCart, tradeInLines]
  );
  const setTradeInTagForLine = useCallback(
    (lineId: string, tag: PosTradeInReturnTag) => {
      if (cartId == null) return;
      setTradeInLinesForCart(cartId, (prev) =>
        prev.map((l) => (l.id === lineId ? { ...l, return_tag: tag } : l))
      );
    },
    [cartId, setTradeInLinesForCart]
  );
  const setTradeInCreditForLine = useCallback(
    (lineId: string, value: string) => {
      if (cartId == null) return;
      setTradeInLinesForCart(cartId, (prev) =>
        prev.map((l) => {
          if (l.id !== lineId) return l;
          if (value === '' || value === '.') {
            return { ...l, accepted_credit: 0 };
          }
          const n = parseFloat(value);
          if (Number.isNaN(n)) return l;
          return { ...l, accepted_credit: Math.min(Math.max(0, n), l.original_line_credit) };
        })
      );
    },
    [cartId, setTradeInLinesForCart]
  );
  const removeTradeInLine = useCallback(
    (lineId: string) => {
      if (cartId == null) return;
      setTradeInLinesForCart(cartId, (prev) => prev.filter((l) => l.id !== lineId));
    },
    [cartId, setTradeInLinesForCart]
  );

  // Get username helper
  const getCurrentUsername = useCallback((): string | null => {
    if (username) return username;
    const user = auth.getUser();
    if (user?.username) {
      setUsername(user.username);
      return user.username;
    }
    // Try to get from token as fallback
    const tokenUsername = getUsernameFromToken();
    if (tokenUsername) {
      setUsername(tokenUsername);
      return tokenUsername;
    }
    return null;
  }, [username]);

  // Load carts from localStorage
  const loadCartsFromStorage = useCallback(() => {
    const currentUsername = getCurrentUsername();
    if (!currentUsername) return;

    const userCarts = loadUserCarts(currentUsername);
    if (userCarts) {
      setCartTabs(userCarts.tabs);
      if (userCarts.activeTabId) {
        setActiveTabId(userCarts.activeTabId);
        setCartId(userCarts.activeTabId);
      }
    }
  }, [getCurrentUsername]);

  // Restore trade-in lines per cart (same lifetime as cart tabs in localStorage)
  useEffect(() => {
    if (!username) {
      setTradeInsHydrated(false);
      return;
    }
    setTradeInLinesByCart(loadTradeInsByCart(username) as Record<number, PosTradeInLine[]>);
    setTradeInsHydrated(true);
  }, [username]);

  useEffect(() => {
    if (!username || !tradeInsHydrated) return;
    saveTradeInsByCart(username, tradeInLinesByCart);
  }, [username, tradeInLinesByCart, tradeInsHydrated]);

  // Fetch stores
  const { data: storesResponse } = useQuery({
    queryKey: ['stores'],
    queryFn: async () => {
      const response = await catalogApi.stores.list();
      // axios response structure: {data: {...}, status, headers, ...}
      // We need to return response.data which contains {count, results: [...]}
      return response.data;
    },
    retry: false,
  });

  // Handle different response formats for stores
  // API returns paginated: {count, next, previous, results: [...]}
  // After queryFn returns response.data, storesResponse = {count, next, previous, results: [...]}
  const stores = (() => {
    if (!storesResponse) return [];
    if (Array.isArray(storesResponse.results)) return storesResponse.results;
    if (Array.isArray(storesResponse.data)) return storesResponse.data;
    if (Array.isArray(storesResponse)) return storesResponse;
    return [];
  })();

  // Check if user is Admin (only Admin group gets store selector)
  // RetailAdmin, WholesaleAdmin, Retail, Wholesale, Repair → auto-select based on shop_type
  const isAdmin = user?.is_admin || user?.is_superuser || user?.is_staff ||
    (user?.groups && user.groups.includes('Admin'));

  // UI-only lock: active cart is frozen (no edits); persisted per-tab in localStorage
  const activeTab = cartTabs.find((t) => t.id === cartId);
  const isCartLocked = !!activeTab?.locked;

  // Check if user is in Retail group or RetailAdmin (both get store selector)
  const isRetailGroup = user?.groups && (user.groups.includes('Retail') || user.groups.includes('RetailAdmin'));

  // Check if user is in Wholesale or WholesaleAdmin group (invoice type should be 'pending' only)
  const isWholesaleGroup = user?.groups && (user.groups.includes('Wholesale') || user.groups.includes('WholesaleAdmin'));
  const isWholesaleAdmin = user?.groups && user.groups.includes('WholesaleAdmin');

  // Filter stores based on user group
  // - Admin: All stores
  // - Retail/RetailAdmin group: Only retail and repair shop types (backend already filters, but we filter here too for consistency)
  // - Others: All stores (backend already filters)
  const filteredStores = (() => {
    // Filter to show only retail and wholesale stores, explicitly excluding repair
    const validStores = stores.filter((s: any) =>
      s.is_active &&
      (s.shop_type === 'retail' || s.shop_type === 'wholesale')
    );

    if (isRetailGroup && !isAdmin) {
      // Retail/RetailAdmin group users see only retail stores
      return validStores.filter((s: any) => s.shop_type === 'retail');
    }
    if (isWholesaleAdmin && !isAdmin) {
      // WholesaleAdmin group users see only wholesale stores
      return validStores.filter((s: any) => s.shop_type === 'wholesale');
    }
    // Admin and others see all valid stores (Retail + Wholesale)
    return validStores;
  })();

  // Determine the active store:
  // - For Admin/Retail: Use selectedStoreId if set, otherwise first active store
  // - For others: Auto-select first active store (filtered by backend)
  // Memoize to prevent unnecessary recalculations and reduce re-renders
  const defaultStore = useMemo(() => {
    if ((isAdmin || isRetailGroup || isWholesaleAdmin) && selectedStoreId) {
      // Admin/Retail/WholesaleAdmin has selected a store
      return filteredStores.find((s: any) => s.id === selectedStoreId) ||
        filteredStores.find((s: any) => s.is_active) ||
        filteredStores[0];
    }
    // Auto-select first active store (for non-admin/retail/wholesale-admin, backend already filtered)
    return filteredStores.find((s: any) => s.is_active) || filteredStores[0];
  }, [isAdmin, isRetailGroup, isWholesaleAdmin, selectedStoreId, filteredStores]);

  // Wholesale shop: selected store is wholesale → only pending or credit, default pending
  const isWholesaleShop = defaultStore?.shop_type === 'wholesale';

  // Update selectedStoreId when stores load and Admin/Retail/WholesaleAdmin hasn't selected one yet
  useEffect(() => {
    if ((isAdmin || isRetailGroup || isWholesaleAdmin) && !selectedStoreId && filteredStores.length > 0) {
      const firstActiveStore = filteredStores.find((s: any) => s.is_active) || filteredStores[0];
      if (firstActiveStore) {
        lastStoreIdRef.current = firstActiveStore.id;
        setSelectedStoreId(firstActiveStore.id);
      }
    }
  }, [isAdmin, isRetailGroup, isWholesaleAdmin, selectedStoreId, filteredStores]);


  // Track if this is the initial mount to avoid clearing carts on first load
  const isInitialMount = useRef(true);
  // Track if we're creating a cart to prevent duplicate creation
  const isCreatingCartRef = useRef(false);
  // Track the last store ID to prevent duplicate cart creation on same store
  const lastStoreIdRef = useRef<number | null>(null);

  // Track if we're deleting a cart to prevent queries during deletion
  const [isDeletingCart, setIsDeletingCart] = useState(false);

  const { data: cart } = useQuery({
    queryKey: ['cart', cartId],
    queryFn: async () => {
      try {
        return await posApi.carts.get(cartId!);
      } catch (error: any) {
        // If cart is not found (404), it might have been deleted
        // Return null to prevent error from propagating
        if (error?.response?.status === 404) {
          return null;
        }
        throw error;
      }
    },
    enabled: !!cartId && !isDeletingCart,
    retry: false,
    // Don't refetch if the query was removed (cart deleted)
    refetchOnMount: false,
    refetchOnWindowFocus: false,
  });

  // Refetch cart once if any items have product_purchase_price as 0 (might be cached old data)
  // Skip refetch while user is typing in a purchase price field so the value does not disappear
  const hasRefetchedForZeroPrice = useRef(false);
  useEffect(() => {
    if (cart?.data?.items && cartId && !hasRefetchedForZeroPrice.current) {
      const isEditingPurchase = Object.keys(editingPurchasePrice).length > 0;
      if (isEditingPurchase) return; // Don't refetch while user is typing cost
      const hasItemsWithZeroPrice = cart.data.items.some((item: any) =>
        (item.product_purchase_price === 0 || item.product_purchase_price === null || item.product_purchase_price === undefined) &&
        item.product && // Only refetch if product exists (legitimate case)
        !item.product_track_inventory // Only for non-tracked products (tracked should always have barcode)
      );
      if (hasItemsWithZeroPrice) {
        hasRefetchedForZeroPrice.current = true;
        queryClient.invalidateQueries({ queryKey: ['cart', cartId] });
      }
    }
  }, [cart?.data?.items, cartId, queryClient, editingPurchasePrice]);

  // State to track if searched barcode is unavailable
  const [searchedBarcodeStatus, setSearchedBarcodeStatus] = useState<{
    isUnavailable: boolean;
    tag?: string;
    status?: string;
    message: string;
    barcode: string;
    short_code?: string;
  } | null>(null);

  // Helper function to check if barcode is already in cart
  // Create a memoized set of all barcodes in cart for fast lookup
  const cartBarcodesSet = useMemo(() => {
    const barcodes = new Set<string>();
    if (cart?.data?.items && Array.isArray(cart.data.items)) {
      for (const item of cart.data.items) {
        const scannedBarcodes = item.scanned_barcodes || [];
        scannedBarcodes.forEach((bc: string) => {
          if (bc && typeof bc === 'string') {
            barcodes.add(bc.trim());
          }
        });
      }
    }
    return barcodes;
  }, [cart?.data?.items]);

  // Check if the search input is a barcode/SKU and if it's sold
  // Create a stable key for the cart barcodes to include in query key
  const cartBarcodesKey = useMemo(() => {
    return Array.from(cartBarcodesSet).sort().join(',');
  }, [cartBarcodesSet]);

  // Compute if query should be enabled (reactive to barcodeInput and cart changes)
  // This must check synchronously if barcode is in cart to prevent API calls
  const trimmedBarcodeInput = useMemo(() => debouncedBarcodeInput.trim(), [debouncedBarcodeInput]);
  const shouldCheckBarcode = useMemo(() => {
    // Don't run query if scanner is active (scanner handles barcode scanning directly)
    if (showScanner) return false;

    // Don't run query if barcode input is too short
    if (trimmedBarcodeInput.length < 3) return false;

    // Don't run query if cart data is not loaded yet (wait for cart to load first)
    // This prevents queries from running before we can check if barcode is in cart
    if (!cart?.data) return false;

    // UI-level check: Disable query if barcode is already in cart
    // This check happens synchronously before any API call
    if (cart.data.items && Array.isArray(cart.data.items)) {
      for (const item of cart.data.items) {
        const scannedBarcodes = item.scanned_barcodes || [];
        if (scannedBarcodes.some((bc: string) => bc && typeof bc === 'string' && bc.trim() === trimmedBarcodeInput)) {
          // Barcode found in cart - disable query completely
          return false;
        }
      }
    }

    return true;
  }, [trimmedBarcodeInput, cart?.data, showScanner]);

  // Cancel any in-flight barcode check queries when barcode is detected in cart
  // This runs whenever cart items or barcode input changes
  useEffect(() => {
    if (trimmedBarcodeInput.length >= 3 && cart?.data?.items && Array.isArray(cart.data.items)) {
      let barcodeFound = false;
      for (const item of cart.data.items) {
        const scannedBarcodes = item.scanned_barcodes || [];
        if (scannedBarcodes.some((bc: string) => bc && typeof bc === 'string' && bc.trim() === trimmedBarcodeInput)) {
          // Barcode is in cart - cancel any in-flight queries for this barcode immediately
          queryClient.cancelQueries({ queryKey: ['barcode-check', trimmedBarcodeInput] });
          // Also remove the query from cache to prevent it from running
          queryClient.removeQueries({ queryKey: ['barcode-check', trimmedBarcodeInput] });
          barcodeFound = true;
          break;
        }
      }

      // If barcode is found in cart, clear the input to prevent further queries
      if (barcodeFound && barcodeInput.trim() === trimmedBarcodeInput) {
        setBarcodeInput('');
        setBarcodeStatus('success');
        setBarcodeMessage('Item already in cart');
        setTimeout(() => {
          setBarcodeStatus('idle');
          setBarcodeMessage('');
        }, 1500);
      }
    }
  }, [trimmedBarcodeInput, cart?.data?.items, queryClient, barcodeInput]);

  const { data: _barcodeCheck } = useQuery({
    queryKey: ['barcode-check', trimmedBarcodeInput, cartBarcodesKey],
    queryFn: async () => {
      if (!trimmedBarcodeInput || trimmedBarcodeInput.length < 3) {
        return null;
      }

      // Skip barcode lookup for reserved keywords (barcode tags)
      const reservedKeywords = ['new', 'sold', 'returned', 'defective', 'unknown'];
      if (reservedKeywords.includes(trimmedBarcodeInput.toLowerCase())) {
        return null;
      }

      // Only check barcode if input looks like a barcode (not a product name)
      // This prevents unnecessary barcode checks when user is typing product names
      if (!looksLikeBarcode(trimmedBarcodeInput)) {
        return null; // Let product search handle it
      }

      // UI-LEVEL CHECK: Check if this barcode is already in the cart - skip API call if found
      // This is a synchronous check that happens BEFORE any API call
      if (cart?.data?.items && Array.isArray(cart.data.items)) {
        for (const item of cart.data.items) {
          const scannedBarcodes = item.scanned_barcodes || [];
          if (scannedBarcodes.some((bc: string) => bc && typeof bc === 'string' && bc.trim() === trimmedBarcodeInput)) {
            // Barcode already in cart - skip API call completely
            // Clear any unavailable status since it's already in cart
            setSearchedBarcodeStatus(null);
            return { isInCart: true, product: null };
          }
        }
      }

      try {
        // For typed input that looks like a barcode, check if it's an actual barcode
        // Use barcode_only=true to only search in Barcode table, not Product SKU
        const response = await productsApi.byBarcodePos(trimmedBarcodeInput, true);
        if (response.data) {
          // Check barcode tag status
          const barcodeTag = response.data.barcode_tag;
          const barcodeAvailable = response.data.barcode_available;

          if (barcodeTag && !barcodeAvailable) {
            // Barcode found but not available - show status message
            const statusMessage = response.data.barcode_status_message ||
              response.data.barcode_status ||
              'This item is not available for sale.';

            setSearchedBarcodeStatus({
              isUnavailable: true,
              tag: barcodeTag,
              status: response.data.barcode_status,
              message: statusMessage,
              barcode: response.data.matched_barcode || trimmedBarcodeInput,
              short_code: response.data.matched_barcode || undefined,
            });
            return { isUnavailable: true, tag: barcodeTag, product: response.data };
          } else if (barcodeTag && barcodeAvailable) {
            // Barcode found and available (tag='new')
            setSearchedBarcodeStatus(null);
            return { isUnavailable: false, product: response.data };
          } else {
            // No barcode tag info - product found but no specific barcode match
            setSearchedBarcodeStatus(null);
            return { isUnavailable: false, product: response.data };
          }
        }
      } catch (error: any) {
        // Not a barcode or not found - that's okay, will search by name
        setSearchedBarcodeStatus(null);
        return null;
      }
      return null;
    },
    enabled: shouldCheckBarcode,
    retry: false,
    // Prevent automatic refetches that might bypass the enabled condition
    refetchOnMount: false,
    refetchOnWindowFocus: false,
    refetchOnReconnect: false,
    // Don't cache results to prevent stale data issues
    gcTime: 0,
    staleTime: 0,
  });

  const { data: products } = useQuery({
    queryKey: ['products', debouncedBarcodeInput],
    queryFn: async () => {
      const params: any = { search: debouncedBarcodeInput };
      const response = await productsApi.list(params);
      return response.data;
    },
    // Disable product search when:
    // 1. Scanner is active
    // 2. Barcode is unavailable (sold/defective)
    // 3. Input looks like a barcode AND barcode check found a match (prioritize barcode over name search)
    // 4. Strict barcode mode is ON (only search barcodes, not product names)
    enabled: debouncedBarcodeInput.trim().length > 0
      && !searchedBarcodeStatus?.isUnavailable
      && !showScanner
      && !strictBarcodeMode // Disable product search in strict mode
      && !(looksLikeBarcode(debouncedBarcodeInput.trim()) && _barcodeCheck?.product && !_barcodeCheck?.isUnavailable),
    retry: false,
  });

  // Fetch customer groups to find 'REPAIR' group
  const { data: customerGroups } = useQuery({
    queryKey: ['customer-groups'],
    queryFn: async () => {
      const response = await customersApi.groups.list();
      return response.data;
    },
  });

  const repairGroupId = useMemo(() => {
    if (!customerGroups) return null;
    const groups = customerGroups.results || customerGroups.data || customerGroups;
    const repairGroup = Array.isArray(groups) ? groups.find((g: any) => g.name === 'REPAIR') : null;
    return repairGroup?.id;
  }, [customerGroups]);

  const { data: customersResponse } = useQuery({
    queryKey: ['customers', debouncedCustomerSearch, repairGroupId],
    queryFn: async () => {
      const params: any = {};
      if (debouncedCustomerSearch) {
        params.search = debouncedCustomerSearch;
      }
      if (repairGroupId) {
        params.exclude_group = repairGroupId;
      }
      const response = await customersApi.list(params);
      return response.data;
    },
    enabled: customerDropdownOpen || debouncedCustomerSearch.length > 0,
    staleTime: 30_000,
    retry: false,
  });

  // ------- QUEUE PROCESSING LOGIC -------

  // Create a separate mutation wrapper that returns a promise we can await
  const processItemMutation = useMutation({
    mutationFn: (data: any) => ensureCartAndAddItem(data),
    // We don't use global onSuccess/onError here because we need per-item handling
  });

  // Process the queue
  useEffect(() => {
    const startWorker = async (nextItem: QueueItem) => {
      // Mark as processing
      setScanQueue(prev => prev.map(item =>
        item.id === nextItem.id ? { ...item, status: 'processing' } : item
      ));

      const barcodeToScan = nextItem.code;
      let scannedBarcodeForAdd = barcodeToScan;

      try {
        // Fast local check from in-memory set to avoid waiting on per-item cart refetches.
        const alreadyInCart = queuedKnownBarcodesRef.current.has(barcodeToScan);

        if (alreadyInCart) {
          setScanQueue(prev => prev.map(item =>
            item.id === nextItem.id ? { ...item, status: 'success', message: 'Already in cart' } : item
          ));
          scheduleQueueCartRefresh();
          return;
        }

        // Check product existence and availability via API
        let productData = null;

        try {
          const barcodeCheck = await productsApi.byBarcodePos(barcodeToScan, true);
          if (barcodeCheck.data) {
            if (barcodeCheck.data.barcode_available === false) {
              const errorMsg = barcodeCheck.data.sold_invoice
                ? `Sold (Inv #${barcodeCheck.data.sold_invoice})`
                : 'Sold / Unavailable';

              setScanQueue(prev => prev.map(item =>
                item.id === nextItem.id ? { ...item, status: 'error', message: errorMsg } : item
              ));
              return;
            }
            productData = barcodeCheck.data;
            // Use canonical_barcode so cart stores exactly what backend uses (no scan vs stored mismatch)
            scannedBarcodeForAdd = (barcodeCheck.data as any).canonical_barcode ?? barcodeCheck.data.matched_barcode ?? barcodeToScan;
          }
        } catch (err: any) {
          const errorMsg = err?.response?.data?.message || err?.message || 'Product not found';
          setScanQueue(prev => prev.map(item =>
            item.id === nextItem.id ? { ...item, status: 'error', message: errorMsg } : item
          ));
          return;
        }

        if (!productData) {
          setScanQueue(prev => prev.map(item =>
            item.id === nextItem.id ? { ...item, status: 'error', message: 'Product not found' } : item
          ));
          return;
        }

        const result = await processItemMutation.mutateAsync({
          product: productData.id,
          quantity: 1,
          unit_price: 0,
          barcode: scannedBarcodeForAdd
        });

        const msg = result?.data?.message || 'Added';

        setScanQueue(prev => prev.map(item =>
          item.id === nextItem.id ? { ...item, status: 'success', message: msg } : item
        ));

        queuedKnownBarcodesRef.current.add(String(barcodeToScan || '').trim());
        queuedKnownBarcodesRef.current.add(String(scannedBarcodeForAdd || '').trim());
        const addedCartId = result?.data?._cart_id ?? result?.data?.cart ?? latestCartIdRef.current ?? cartId;
        if (addedCartId) {
          latestCartIdRef.current = addedCartId;
        }
        scheduleQueueCartRefresh(addedCartId);

      } catch (error: any) {
        const errorMsg = error?.response?.data?.message || error?.message || 'Failed';
        const isAlreadyInCartError =
          errorMsg?.includes('already in another cart') || errorMsg?.includes('already been scanned');
        const activeCartId = latestCartIdRef.current ?? cartId;
        if (isAlreadyInCartError && activeCartId) {
          const isAnotherCart = errorMsg?.includes('another cart');
          if (!isAnotherCart) {
            setScanQueue(prev => prev.map(item =>
              item.id === nextItem.id ? { ...item, status: 'success', message: 'Already in cart' } : item
            ));
            queuedKnownBarcodesRef.current.add(String(barcodeToScan || '').trim());
            queuedKnownBarcodesRef.current.add(String(scannedBarcodeForAdd || '').trim());
            scheduleQueueCartRefresh(activeCartId);
            return;
          }
        }
        setScanQueue(prev => prev.map(item =>
          item.id === nextItem.id ? { ...item, status: 'error', message: errorMsg } : item
        ));
      } finally {
        processingQueueIdsRef.current.delete(nextItem.id);
      }
    };

    const running = processingQueueIdsRef.current.size;
    const availableSlots = Math.max(0, MAX_PARALLEL_SCAN_WORKERS - running);
    if (availableSlots <= 0) return;

    const pendingItems = scanQueue.filter(item => item.status === 'pending');
    if (pendingItems.length === 0) return;

    const inFlightCodes = new Set(
      scanQueue
        .filter(item => item.status === 'processing')
        .map(item => item.code)
    );

    let started = 0;
    for (const nextItem of pendingItems) {
      if (started >= availableSlots) break;
      if (processingQueueIdsRef.current.has(nextItem.id)) continue;

      // Skip duplicate code when same code already succeeded/processing in this queue window.
      const isDuplicate = scanQueue.some(item =>
        item.id !== nextItem.id &&
        item.code === nextItem.code &&
        (item.status === 'success' || item.status === 'processing')
      ) || inFlightCodes.has(nextItem.code);

      if (isDuplicate) {
        setScanQueue(prev => prev.map(item =>
          item.id === nextItem.id ? { ...item, status: 'error', message: 'Duplicate scan' } : item
        ));
        continue;
      }

      processingQueueIdsRef.current.add(nextItem.id);
      inFlightCodes.add(nextItem.code);
      started += 1;
      void startWorker(nextItem);
    }
  }, [scanQueue, cartId, strictBarcodeMode, scheduleQueueCartRefresh, processItemMutation]);

  // Initialize username and load carts on mount
  useEffect(() => {
    const initUser = async () => {
      try {
        await auth.loadUser();
        const loadedUser = auth.getUser();
        setUser(loadedUser);
        if (loadedUser?.username) {
          setUsername(loadedUser.username);
        } else {
          const tokenUsername = getUsernameFromToken();
          if (tokenUsername) {
            setUsername(tokenUsername);
          }
        }
      } catch (e) {
        // User not loaded, will try again
      }
    };
    initUser();
  }, []);

  // Auto-set invoice type to 'pending' for Wholesale users (allow 'pending' or 'credit')
  useEffect(() => {
    if (isWholesaleGroup && !isWholesaleAdmin && invoiceType !== 'pending' && invoiceType !== 'credit') {
      setInvoiceType('pending');
    }
  }, [isWholesaleGroup, isWholesaleAdmin, invoiceType]);


  // Helper function to convert backend invoice type to frontend invoice type
  // Backend now supports 'cash', 'upi', 'pending', and 'mixed' directly
  const backendToFrontendInvoiceType = (backendType: string): 'cash' | 'upi' | 'pending' | 'mixed' | 'credit' => {
    if (backendType === 'pending') return 'pending';
    if (backendType === 'upi') return 'upi';
    if (backendType === 'mixed') return 'mixed';
    if (backendType === 'credit') return 'credit';
    return 'cash';
  };

  const frontendToBackendInvoiceType = (frontendType: 'cash' | 'upi' | 'pending' | 'mixed' | 'credit'): 'cash' | 'upi' | 'pending' | 'mixed' | 'credit' => {
    return frontendType;
  };

  // Sync carts with backend - this is the main sync function
  const syncCartsWithBackend = useCallback(async (preserveActiveTabId?: number) => {
    if (!username || !defaultStore) return;

    try {
      // Use provided activeTabId or current state - this preserves newly created carts
      const currentActiveTabId = preserveActiveTabId !== undefined ? preserveActiveTabId : activeTabId;

      // Determine the current store ID to filter carts by
      // Use selectedStoreId if available (for Admin/Retail/WholesaleAdmin users), otherwise use defaultStore
      const currentStoreId = (isAdmin || isRetailGroup || isWholesaleAdmin) && selectedStoreId ? selectedStoreId : defaultStore.id;

      // Fetch all active carts from backend
      const backendResponse = await posApi.carts.getAllActive();
      const backendCarts = Array.isArray(backendResponse.data)
        ? backendResponse.data
        : backendResponse.data?.results || [];

      // Get carts from localStorage
      const localCarts = loadUserCarts(username);
      const localTabs = localCarts?.tabs || [];

      // Create a map of backend carts by ID (for potential future use)
      // const backendCartMap = new Map(
      //   backendCarts.map((cart: any) => [cart.id, cart])
      // );

      // Create a map of local tabs by ID (for potential future use)
      // const localTabMap = new Map(
      //   localTabs.map((tab: CartTab) => [tab.id, tab])
      // );

      // Merge strategy: backend is source of truth
      // 1. Add/update tabs from backend - FILTER BY CURRENT STORE
      const mergedTabs: CartTab[] = [];
      const processedIds = new Set<number>();

      // First, add all backend carts (source of truth) - ONLY FOR CURRENT STORE
      // Preserve locked from localStorage OR current state (so refresh doesn't clear it)
      for (const cart of backendCarts) {
        // Only include carts that match the current store selection
        const cartStoreId = cart.store || defaultStore.id;
        if (cart.status === 'active' && cartStoreId === currentStoreId) {
          const localTab = localTabs.find((t: CartTab) => t.id === cart.id);
          const stateTab = cartTabsRef.current.find((t: CartTab) => t.id === cart.id);
          const cartTab: CartTab = {
            id: cart.id,
            cartNumber: cart.cart_number || `CART-${cart.id}`,
            storeId: cart.store || defaultStore.id,
            customerId: cart.customer || null,
            customerName: cart.customer_name || null,
            invoiceType: backendToFrontendInvoiceType(cart.invoice_type || 'cash'),
            itemCount: cart.items?.length || 0,
            createdAt: cart.created_at || new Date().toISOString(),
            updatedAt: cart.updated_at || new Date().toISOString(),
            locked: syncCartLocked(
              cart.locked,
              localTab?.locked,
              stateTab?.locked,
              lockChangeAtRef.current.get(cart.id) ?? null
            ),
          };
          mergedTabs.push(cartTab);
          processedIds.add(cart.id);
        }
      }

      // 2. Keep local tabs that don't exist in backend but verify they still exist - FILTER BY CURRENT STORE
      for (const localTab of localTabs) {
        // Only process local tabs that match the current store
        if (localTab.storeId !== currentStoreId) {
          continue; // Skip tabs from other stores
        }

        if (!processedIds.has(localTab.id)) {
          try {
            // Verify cart still exists in backend
            const cartResponse = await posApi.carts.get(localTab.id);
            if (cartResponse.data && cartResponse.data.status === 'active') {
              const cart = cartResponse.data;
              const cartStoreId = cart.store || defaultStore.id;

              // Only add if cart matches current store
              if (cartStoreId === currentStoreId) {
                const stateTab = cartTabsRef.current.find((t: CartTab) => t.id === cart.id);
                const cartTab: CartTab = {
                  id: cart.id,
                  cartNumber: cart.cart_number || `CART-${cart.id}`,
                  storeId: cart.store || defaultStore.id,
                  customerId: cart.customer || null,
                  customerName: cart.customer_name || null,
                  invoiceType: backendToFrontendInvoiceType(cart.invoice_type || 'cash'),
                  itemCount: cart.items?.length || 0,
                  createdAt: cart.created_at || new Date().toISOString(),
                  updatedAt: cart.updated_at || new Date().toISOString(),
                  locked: syncCartLocked(
                    cart.locked,
                    localTab.locked,
                    stateTab?.locked,
                    lockChangeAtRef.current.get(cart.id) ?? null
                  ),
                };
                mergedTabs.push(cartTab);
                processedIds.add(localTab.id);
              }
            }
            // If cart doesn't exist or is not active, skip it
          } catch (e: any) {
            // Cart doesn't exist in backend (404) or other error, skip it silently
            // This is expected when carts are deleted
            if (e?.response?.status !== 404) {
              console.warn(`Error checking cart ${localTab.id}:`, e);
            }
          }
        }
      }

      // 3. Sort tabs by creation order only (createdAt then id) so order doesn't change when cart is edited
      mergedTabs.sort((a, b) => {
        const aTime = new Date(a.createdAt || a.updatedAt || 0).getTime();
        const bTime = new Date(b.createdAt || b.updatedAt || 0).getTime();
        if (aTime !== bTime) return aTime - bTime;
        return a.id - b.id;
      });

      // 4. Save merged tabs to localStorage
      // Preserve current activeTabId if it exists in merged tabs, otherwise use last tab (newest)
      let activeTabIdToUse: number | null = null;

      // Priority: 1. Current activeTabId (preserve newly created cart), 2. localStorage activeTabId, 3. Last tab (newest)
      if (currentActiveTabId && mergedTabs.some(tab => tab.id === currentActiveTabId)) {
        // Preserve the currently active tab (especially important for newly created carts)
        activeTabIdToUse = currentActiveTabId;
      } else if (localCarts?.activeTabId && mergedTabs.some(tab => tab.id === localCarts.activeTabId)) {
        // Check localStorage activeTabId
        activeTabIdToUse = localCarts.activeTabId;
      } else if (mergedTabs.length > 0) {
        // Use last tab (newest) - Chrome style: newest tabs appear on the right
        activeTabIdToUse = mergedTabs[mergedTabs.length - 1].id;
      }

      const userCarts: UserCarts = {
        username,
        tabs: mergedTabs,
        activeTabId: activeTabIdToUse,
      };

      saveUserCarts(userCarts);
      setCartTabs(mergedTabs);

      // 5. Set active cart - only update if we don't already have the correct one set
      // This prevents overriding a newly created cart that's already active
      // IMPORTANT: Only set active cart if it matches the current store
      if (activeTabIdToUse) {
        const activeTab = mergedTabs.find(tab => tab.id === activeTabIdToUse);
        // Only set active cart if it matches current store
        if (activeTab && activeTab.storeId === currentStoreId) {
          // Only update if it's different from current, or if cartId is null
          if (cartId !== activeTabIdToUse || !cartId) {
            setCartId(activeTabIdToUse);
            setActiveTabId(activeTabIdToUse);
          }
        } else {
          // Active cart doesn't match current store - clear it
          // A new cart will be created by the useEffect that watches for empty carts
          setCartId(null);
          setActiveTabId(null);
        }
      } else {
        // No carts - will be handled by useEffect that watches for empty carts
        // Clear cart state if no matching carts found
        if (cartId) {
          setCartId(null);
          setActiveTabId(null);
        }
      }
    } catch (error) {
      console.error('Error syncing carts with backend:', error);
      // Fallback to localStorage only
      loadCartsFromStorage();
    }
  }, [username, defaultStore, loadCartsFromStorage, activeTabId, cartId, isAdmin, isRetailGroup, selectedStoreId]);

  // Keep ref in sync with cartTabs so sync can preserve locked on refresh
  useEffect(() => {
    cartTabsRef.current = cartTabs;
  }, [cartTabs]);

  // Load carts from localStorage when username is available
  useEffect(() => {
    if (username) {
      loadCartsFromStorage();
    }
  }, [username, loadCartsFromStorage]);

  // Sync with backend on mount and when store/username is available
  // Note: We don't include syncCartsWithBackend in dependencies to avoid recreating interval on every selectedStoreId change
  // Instead, we use the latest version via closure
  useEffect(() => {
    if (!defaultStore || !username) return;

    // Sync with backend (backend is source of truth)
    const urlCartIdRaw = typeof window !== 'undefined' ? new URLSearchParams(window.location.search).get('cartId') : null;
    const urlCartId = urlCartIdRaw ? Number(urlCartIdRaw) : undefined;
    const initialRequestedCartId = urlCartId && Number.isFinite(urlCartId) && urlCartId > 0 ? urlCartId : undefined;
    syncCartsWithBackend(initialRequestedCartId);
    if (initialRequestedCartId && typeof window !== 'undefined') {
      window.history.replaceState({}, '', window.location.pathname);
    }

    // Also sync periodically (every 30 seconds) to catch changes from other tabs/devices
    const syncInterval = setInterval(() => {
      syncCartsWithBackend();
    }, 30000);

    return () => clearInterval(syncInterval);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [defaultStore?.id, username]); // Only depend on store ID and username, not the entire defaultStore object

  const createCartMutation = useMutation({
    mutationFn: () => {
      if (!defaultStore) {
        throw new Error('No store available. Please create a store first.');
      }
      const cartData: any = { store: defaultStore.id };
      if (isWholesaleGroup && !isWholesaleAdmin) {
        cartData.invoice_type = 'pending';
      } else if (isWholesaleShop) {
        cartData.invoice_type = 'pending';
      }
      return posApi.carts.create(cartData);
    },
    onSuccess: async (data) => {
      const newCartId = data.data.id;

      // Update invoiceType state from cart (Wholesale users/shop get 'pending' from backend when we created with it)
      const cartInvoiceType = (isWholesaleGroup && !isWholesaleAdmin) || isWholesaleShop
        ? (data.data.invoice_type === 'credit' ? 'credit' : 'pending')
        : backendToFrontendInvoiceType(data.data.invoice_type || 'cash');
      setInvoiceType(cartInvoiceType);

      // Save to localStorage FIRST
      if (username && data.data) {
        const cartTab: CartTab = {
          id: data.data.id,
          cartNumber: data.data.cart_number || `CART-${data.data.id}`,
          storeId: data.data.store || defaultStore.id,
          customerId: data.data.customer || null,
          customerName: data.data.customer_name || null,
          invoiceType: cartInvoiceType,
          itemCount: data.data.items?.length || 0,
          createdAt: data.data.created_at || new Date().toISOString(),
          updatedAt: data.data.updated_at || new Date().toISOString(),
        };
        addCartTab(username, cartTab);

        // Set as active tab in localStorage BEFORE syncing
        setActiveTab(username, newCartId);

        // Reload and sort tabs by creation order (stable - doesn't change when cart is edited)
        const tabs = getUserTabs(username);
        tabs.sort((a, b) => {
          const aTime = new Date(a.createdAt || a.updatedAt || 0).getTime();
          const bTime = new Date(b.createdAt || b.updatedAt || 0).getTime();
          if (aTime !== bTime) return aTime - bTime;
          return a.id - b.id;
        });
        setCartTabs(tabs);
      }

      // Set as active cart in state (this ensures UI updates immediately)
      setCartId(newCartId);
      setActiveTabId(newCartId);

      // Sync with backend in background (don't await - let it happen async)
      // Pass the newCartId explicitly to ensure it's preserved as active
      syncCartsWithBackend(newCartId).catch(() => {
        // Silently handle sync errors - cart is already set as active
      });
    },
    onError: (_error: any) => {
      // Don't show alert for auto-creation, only for manual creation
    },
  });

  const lockCartMutation = useMutation({
    mutationFn: ({ cartId: id, locked }: { cartId: number; locked: boolean }) =>
      posApi.carts.update(id, { locked }),
    onMutate: ({ cartId: id, locked }) => {
      if (!username) return;
      const previousTabs = cartTabsRef.current;
      const previousLocal = loadUserCarts(username);
      lockChangeAtRef.current.set(id, { at: Date.now(), locked });
      updateCartTab(username, id, { locked });
      setCartTabs((prev) => prev.map((t) => (t.id === id ? { ...t, locked } : t)));
      return { previousTabs, previousLocal };
    },
    onSuccess: (_, { cartId: id, locked }) => {
      if (username) {
        updateCartTab(username, id, { locked });
        setCartTabs((prev) => prev.map((t) => (t.id === id ? { ...t, locked } : t)));
      }
      queryClient.invalidateQueries({ queryKey: ['cart', id] });
      queryClient.invalidateQueries({ queryKey: ['pos/carts'] });
      showToast(locked ? 'Cart locked. Open a new cart to add items.' : 'Cart unlocked', 'success');
    },
    onError: (err: any, { cartId: id }, context) => {
      lockChangeAtRef.current.delete(id);
      if (context?.previousTabs) {
        setCartTabs(context.previousTabs);
      }
      if (context?.previousLocal && username) {
        saveUserCarts(context.previousLocal);
      }
      const msg = err?.response?.data?.error || err?.response?.data?.detail || err?.message || 'Failed to update lock';
      showToast(typeof msg === 'string' ? msg : JSON.stringify(msg), 'error');
    },
  });

  // Sync lock from backend (cross-device); skip while a local lock/unlock mutation is in flight
  useEffect(() => {
    if (!cartId || !username || !cart?.data || typeof (cart.data as any).locked !== 'boolean') return;
    if (lockCartMutation.isPending) return;
    const backendLocked = (cart.data as any).locked;
    const currentTab = cartTabsRef.current.find((t) => t.id === cartId);
    if (currentTab?.locked === backendLocked) return;
    const recentLocalChange = lockChangeAtRef.current.get(cartId);
    if (
      recentLocalChange &&
      Date.now() - recentLocalChange.at < 8000 &&
      backendLocked !== currentTab?.locked
    ) {
      return;
    }
    updateCartTab(username, cartId, { locked: backendLocked });
    setCartTabs((prev) => prev.map((t) => (t.id === cartId ? { ...t, locked: backendLocked } : t)));
  }, [cartId, username, cart?.data, lockCartMutation.isPending]);

  // Sync carts when Admin switches stores (but not on initial mount)
  // Note: Cart clearing is handled in the onChange handler, this just triggers cart creation
  useEffect(() => {
    if (isInitialMount.current) {
      isInitialMount.current = false;
      if (lastStoreIdRef.current === null) {
        lastStoreIdRef.current = selectedStoreId;
      }
      return;
    }

    // Only create cart if:
    // 1. Store actually changed (not same store)
    // 2. No cart exists
    // 3. Not already creating a cart
    // 4. Mutation is not pending
    const storeChanged = selectedStoreId !== null && selectedStoreId !== lastStoreIdRef.current;

    if (storeChanged && (isAdmin || isRetailGroup) && selectedStoreId && defaultStore?.id && username && !cartId && !isCreatingCartRef.current && !createCartMutation.isPending) {
      lastStoreIdRef.current = selectedStoreId;
      isCreatingCartRef.current = true;
      createCartMutation.mutate(undefined, {
        onSettled: () => {
          // Reset flag after mutation completes (success or error)
          isCreatingCartRef.current = false;
        }
      });
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [selectedStoreId, isAdmin, isRetailGroup, defaultStore?.id, username, cartId]); // Only trigger when selectedStoreId changes (not on mount)

  // Helper function to ensure cart exists before adding items
  const ensureCartAndAddItem = useCallback(async (itemData: any) => {
    let currentCartId = latestCartIdRef.current ?? cartId;
    let cartWasCreated = false;

    // If no cart exists, create one first
    if (!currentCartId) {
      if (!defaultStore) {
        throw new Error('No store available. Please create a store first.');
      }
      try {
        const cartData: any = { store: defaultStore.id };
        if (isWholesaleGroup && !isWholesaleAdmin) {
          cartData.invoice_type = 'pending';
        } else if (isWholesaleShop) {
          cartData.invoice_type = 'pending';
        }
        const cartResponse = await posApi.carts.create(cartData);
        currentCartId = cartResponse.data.id;
        cartWasCreated = true;

        // Update invoiceType state from cart (Wholesale users/shop get 'pending')
        const cartInvoiceType = (isWholesaleGroup && !isWholesaleAdmin) || isWholesaleShop
          ? (cartResponse.data.invoice_type === 'credit' ? 'credit' : 'pending')
          : backendToFrontendInvoiceType(cartResponse.data.invoice_type || 'cash');
        setInvoiceType(cartInvoiceType);

        // Update state immediately
        latestCartIdRef.current = currentCartId;
        setCartId(currentCartId);
        setActiveTabId(currentCartId);

        // Save to localStorage
        if (username && cartResponse.data && currentCartId) {
          const cartTab: CartTab = {
            id: cartResponse.data.id,
            cartNumber: cartResponse.data.cart_number || `CART-${cartResponse.data.id}`,
            storeId: cartResponse.data.store || defaultStore.id,
            customerId: cartResponse.data.customer || null,
            customerName: cartResponse.data.customer_name || null,
            invoiceType: cartInvoiceType,
            itemCount: cartResponse.data.items?.length || 0,
            createdAt: cartResponse.data.created_at || new Date().toISOString(),
            updatedAt: cartResponse.data.updated_at || new Date().toISOString(),
          };
          addCartTab(username, cartTab);
          setActiveTab(username, currentCartId);
        }
      } catch (error: any) {
        const errorMsg = error?.response?.data?.error || error?.response?.data?.message || 'Failed to create cart';
        throw new Error(errorMsg);
      }
    }

    // Now add the item to the cart (currentCartId is guaranteed to be non-null here)
    if (!currentCartId) {
      throw new Error('Cart ID is required to add items');
    }

    const response = await posApi.carts.addItem(currentCartId, itemData);

    // Attach cartId to response for use in onSuccess callback
    if (cartWasCreated) {
      response.data = { ...response.data, _cart_id: currentCartId };
    }

    return response;
  }, [cartId, defaultStore, username, backendToFrontendInvoiceType, isWholesaleGroup, isWholesaleAdmin]);

  const addItemMutation = useMutation({
    mutationFn: (data: any) => {
      if (isCartLocked) {
        showToast('Cart is locked. Open a new cart to add items.', 'info');
        return Promise.reject(new Error('Cart locked'));
      }
      return ensureCartAndAddItem(data);
    },
    onSuccess: async (response: any) => {
      // Get current cartId (may have been created during mutation)
      const currentCartId = response?.data?._cart_id || cartId;
      if (currentCartId) {
        await queryClient.invalidateQueries({ queryKey: ['cart', currentCartId] });
      }
      // Invalidate and refetch products query to refresh product list and show updated availability
      await queryClient.invalidateQueries({ queryKey: ['products'] });
      await queryClient.refetchQueries({ queryKey: ['products'] });

      // Backend is already updated, localStorage will sync via useEffect hook

      const message = response?.data?.message || '';

      // Check if backend indicates quantity was updated (item already existed)
      if (message.includes('quantity updated') || message.includes('Item quantity updated')) {
        setBarcodeInput('');
        setIsSearchTyped(false);
        setBarcodeStatus('success');
        setBarcodeMessage('Quantity updated');
        // Immediately refocus after clearing input
        if (barcodeInputRef.current && Object.keys(editingManualPrice).length === 0 && !isTypingInPriceInput.current) {
          // Double-check focus
          const activeElement = document.activeElement;
          const isPriceFocused = activeElement && (
            activeElement.classList.contains('price-input') ||
            activeElement.closest('.price-input') !== null ||
            (activeElement.tagName === 'INPUT' && (activeElement as HTMLInputElement).type === 'number')
          );

          if (!isPriceFocused) {
            barcodeInputRef.current.focus({ preventScroll: true });
          }
        }

        setTimeout(() => {
          setBarcodeStatus('idle');
          setBarcodeMessage('');
        }, 1500);
      } else {
        setBarcodeInput('');
        setIsSearchTyped(false);
        setBarcodeStatus('success');
        setBarcodeMessage(message || 'Product added to cart');
        setTimeout(() => {
          setBarcodeStatus('idle');
          setBarcodeMessage('');
          // Only refocus if user is not editing a price or typing in price input
          if (barcodeInputRef.current && Object.keys(editingManualPrice).length === 0 && !isTypingInPriceInput.current) {
            // Check if any focusable element is currently focused
            const activeElement = document.activeElement;
            const isAnyInputFocused = activeElement && (
              activeElement.tagName === 'INPUT' ||
              activeElement.tagName === 'TEXTAREA' ||
              (activeElement as HTMLElement).isContentEditable ||
              activeElement.classList.contains('price-input')
            );

            if (!isAnyInputFocused) {
              barcodeInputRef.current.focus({ preventScroll: true });
            }
          }
        }, 1500);
      }
    },
    onError: async (error: any, variables: any) => {
      // Don't show generic error for UI lock (we already show a toast in mutationFn)
      if (error?.message === 'Cart locked') return;
      const errorMessage = error?.response?.data?.message || error?.response?.data?.error || 'Failed to add product to cart';

      // If backend says "already in another cart", refetch cart once - might be stale cache and item is in THIS cart
      const isAlreadyInCartError =
        errorMessage?.includes('already in another cart') || errorMessage?.includes('already been scanned');
      if (isAlreadyInCartError && cartId && variables?.barcode) {
        try {
          await queryClient.invalidateQueries({ queryKey: ['cart', cartId] });
          const freshCart = await queryClient.fetchQuery({ queryKey: ['cart', cartId] }) as any;
          const items = freshCart?.data?.items || [];
          const barcodeSent = String(variables.barcode || '').trim();
          const isInCurrentCart = items.some(
            (item: any) =>
              (item.scanned_barcodes || []).some(
                (bc: string) => bc && String(bc).trim() === barcodeSent
              )
          );
          if (isInCurrentCart) {
            setBarcodeInput('');
            setIsSearchTyped(false);
            setBarcodeStatus('success');
            setBarcodeMessage('Item already in this cart');
            setTimeout(() => {
              setBarcodeStatus('idle');
              setBarcodeMessage('');
            }, 1500);
            if (barcodeInputRef.current && Object.keys(editingManualPrice).length === 0 && !isTypingInPriceInput.current) {
              barcodeInputRef.current.focus({ preventScroll: true });
            }
            return;
          }
        } catch (_e) {
          // Refetch failed, fall through to show error
        }
      }

      setBarcodeStatus('error');
      setBarcodeMessage(errorMessage);
      // Show error longer for sold items
      const timeoutDuration = errorMessage.includes('already been sold') || errorMessage.includes('not available') ? 5000 : 2000;
      // Immediately refocus after error (unless typing elsewhere)
      if (barcodeInputRef.current && Object.keys(editingManualPrice).length === 0 && !isTypingInPriceInput.current) {
        const activeElement = document.activeElement;
        const isPriceFocused = activeElement && activeElement.classList.contains('price-input');
        if (!isPriceFocused) {
          barcodeInputRef.current.focus({ preventScroll: true });
        }
      }

      setTimeout(() => {
        setBarcodeStatus('idle');
        setBarcodeMessage('');
      }, timeoutDuration);
    },
  });

  const updateItemMutation = useMutation({
    mutationFn: ({ itemId, data }: { itemId: number; data: any }) =>
      posApi.carts.updateItem(cartId!, itemId, data),
    onSuccess: async (_response, variables) => {
      await queryClient.invalidateQueries({ queryKey: ['cart', cartId] });
      // Invalidate and refetch products query to refresh product list and show updated availability
      await queryClient.invalidateQueries({ queryKey: ['products'] });
      await queryClient.refetchQueries({ queryKey: ['products'] });

      // Backend is already updated, localStorage will sync via useEffect hook

      // Clear price error and editing state if update was successful (backend validated and accepted the price)
      if (variables.data.manual_unit_price !== undefined) {
        setPriceErrors((prev) => {
          const newErrors = { ...prev };
          delete newErrors[variables.itemId];
          return newErrors;
        });

        // Clear editing state after successful save
        setEditingManualPrice((prev) => {
          const newEditingPrices = { ...prev };
          delete newEditingPrices[variables.itemId];
          return newEditingPrices;
        });
      }
      // Clear purchase price editing state after successful save so we show refetched value
      if (variables.data.purchase_price !== undefined) {
        setEditingPurchasePrice((prev) => {
          const next = { ...prev };
          delete next[variables.itemId];
          return next;
        });
      }
    },
    onError: (error: any, variables) => {
      // Extract error message from response - check multiple possible locations
      let errorMessage = 'Unable to update item';

      // Check error response structure
      if (error?.response?.data) {
        const errorData = error.response.data;
        // Try different possible error message fields (Django REST Framework format)
        errorMessage = errorData.message ||
          errorData.error ||
          errorData.detail ||
          (typeof errorData === 'string' ? errorData : errorMessage);

        // If it's a selling price validation error, show it in-place
        // Check for price validation errors in multiple ways
        const isPriceValidationError = (
          (errorData.purchase_price && errorData.sale_price) ||
          errorMessage.toLowerCase().includes('price') ||
          errorMessage.toLowerCase().includes('purchase') ||
          errorMessage.toLowerCase().includes('selling price') ||
          errorMessage.toLowerCase().includes('cannot be less')
        ) && variables.data.manual_unit_price !== undefined;

        if (isPriceValidationError) {
          const purchasePrice = errorData.purchase_price ? parseFloat(errorData.purchase_price || '0') : 0;
          setPriceErrors((prev) => ({
            ...prev,
            [variables.itemId]: errorMessage || `Price cannot be less than purchase price (₹${formatNumber(scaleForEmergencyMask(purchasePrice))})`
          }));
          // Keep editing state so user can see the error and fix it
          // Don't clear editingManualPrice - let user see what they entered
          return; // Don't show toast for price validation errors, they're shown in-place
        }
      } else if (error?.message) {
        errorMessage = error.message;
      }

      // Show toast for other errors (not price validation)
      showToast(errorMessage, 'error');
    },
  });

  const updateCartMutation = useMutation({
    mutationFn: (data: any) => posApi.carts.update(cartId!, data),
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: ['cart', cartId] });

      // Backend is already updated, localStorage will sync via useEffect hook
    },
    onError: async (error: any) => {
      // Customer already has another active cart — switch to that cart
      const existingCartId = error?.response?.data?.existing_cart_id;
      if (error?.response?.status === 400 && existingCartId && username) {
        try {
          const cartRes = await posApi.carts.get(existingCartId);
          const cartData = cartRes?.data;
          if (!cartData) return;

          const tabExists = getUserTabs(username).some((t) => t.id === existingCartId);
          if (!tabExists) {
            const cartTab: CartTab = {
              id: cartData.id,
              cartNumber: cartData.cart_number || `CART-${cartData.id}`,
              storeId: cartData.store || defaultStore?.id || 0,
              customerId: cartData.customer || null,
              customerName: cartData.customer_name || null,
              invoiceType: backendToFrontendInvoiceType(cartData.invoice_type || 'cash'),
              itemCount: cartData.items?.length || 0,
              createdAt: cartData.created_at || new Date().toISOString(),
              updatedAt: cartData.updated_at || new Date().toISOString(),
            };
            addCartTab(username, cartTab);
          }
          setActiveTab(username, existingCartId);
          const tabs = getUserTabs(username);
          tabs.sort((a, b) => {
            const aTime = new Date(a.createdAt || a.updatedAt || 0).getTime();
            const bTime = new Date(b.createdAt || b.updatedAt || 0).getTime();
            if (aTime !== bTime) return aTime - bTime;
            return a.id - b.id;
          });
          setCartTabs(tabs);
          setCartId(existingCartId);
          setActiveTabId(existingCartId);
          if (cartData.customer) {
            setSelectedCustomer({
              id: cartData.customer,
              name: cartData.customer_name || '',
              phone: cartData.customer_phone || null,
            });
          }
          setCustomerSearch('');
          await queryClient.invalidateQueries({ queryKey: ['cart', existingCartId] });
          showToast('This customer already has an active cart. Switched to it.', 'success');
        } catch (_e) {
          showToast(error?.response?.data?.error || 'Failed to switch to existing cart', 'error');
        }
        return;
      }
      const errorMessage = error?.response?.data?.error || error?.response?.data?.detail || 'Failed to update cart';
      showToast(errorMessage, 'error');
    },
  });


  const deleteItemMutation = useMutation({
    mutationFn: (itemId: number) => posApi.carts.deleteItem(cartId!, itemId),
    onSuccess: async (_data, deletedItemId) => {
      if (cartId != null) {
        setTradeInLinesForCart(cartId, (prev) =>
          prev.filter((l) => l.cart_item_id !== deletedItemId)
        );
      }
      // Refetch cart so cache has fresh data before user can add again (avoids "already in cart" from stale cache)
      await queryClient.refetchQueries({ queryKey: ['cart', cartId] });
      await queryClient.invalidateQueries({ queryKey: ['products'] });
      // Clear barcode-check cache so re-adding same barcodes doesn't use stale "in cart" / unavailable state
      queryClient.removeQueries({ predicate: (q) => (q.queryKey as string[])?.[0] === 'barcode-check' });
    },
    onError: (_error) => {
    },
  });

  // Clear all items from cart and customer
  const clearAllItemsMutation = useMutation({
    mutationFn: async () => {
      const promises: Promise<any>[] = [];

      // Delete all items if there are any
      if (cart?.data?.items && Array.isArray(cart.data.items) && cart.data.items.length > 0) {
        const deletePromises = cart.data.items.map((item: any) =>
          posApi.carts.deleteItem(cartId!, item.id)
        );
        promises.push(...deletePromises);
      }

      // Clear customer from cart if there is one
      if (cart?.data?.customer) {
        promises.push(posApi.carts.update(cartId!, { customer: null }));
      }

      await Promise.all(promises);
    },
    onSuccess: async () => {
      setSelectedCustomer(null);
      setCustomerSearch('');
      // Refetch cart so cache is fresh and re-adding same barcodes works
      await queryClient.refetchQueries({ queryKey: ['cart', cartId] });
      await queryClient.invalidateQueries({ queryKey: ['products'] });
      // Clear any barcode-check cache so re-add doesn't use stale "in cart" state
      queryClient.removeQueries({ predicate: (q) => (q.queryKey as string[])?.[0] === 'barcode-check' });
      showToast('Cart cleared', 'success');
    },
    onError: (error: any) => {
      const errorMsg = error?.response?.data?.error || error?.response?.data?.message || 'Failed to clear cart';
      showToast(errorMsg, 'error');
    },
  });

  // Optimistic cart deletion - immediate localStorage update, background backend sync (or already deleted via OTP)
  const deleteCartOptimistic = useCallback(async (cartIdToDelete: number, showNotification: boolean = false, alreadyDeletedOnServer: boolean = false) => {
    if (!username) return;

    // Get current tabs before deletion to check if this is the last one
    const currentTabs = getUserTabs(username);
    if (currentTabs.length <= 1) {
      // This should not happen due to checks in handleTabClose/handleDeleteCurrentCart,
      // but add safety check here too
      showToast('Cannot delete the last cart. At least one cart must always exist.', 'error');
      return;
    }

    // Check if cart has items (for notification)
    const hasItems = cart?.data?.items && cart?.data.items.length > 0 && cartId === cartIdToDelete;

    // OPTIMISTIC UPDATE: Remove from localStorage immediately
    setIsDeletingCart(true);

    // Remove the cart query from cache immediately
    queryClient.removeQueries({ queryKey: ['cart', cartIdToDelete] });

    // Remove from localStorage immediately
    const newActiveTabId = removeCartTab(username, cartIdToDelete);
    clearTradeInForCart(cartIdToDelete);

    // Reload tabs from storage to get updated list
    loadCartsFromStorage();

    // Switch to next cart - there should always be at least one tab remaining
    if (newActiveTabId) {
      // Switch to the new active tab
      setCartId(newActiveTabId);
      setActiveTabId(newActiveTabId);
    } else {
      // Fallback: Get remaining tabs and switch to the first one
      const remainingTabs = getUserTabs(username);
      if (remainingTabs.length > 0) {
        const firstTab = remainingTabs[0];
        setCartId(firstTab.id);
        setActiveTabId(firstTab.id);
        setActiveTab(username, firstTab.id);
      } else {
        // This should never happen, but create a new cart as fallback
        setSelectedCustomer(null);
        setBarcodeInput('');
        if (defaultStore && username) {
          try {
            const cartData: any = { store: defaultStore.id };
            if (isWholesaleGroup && !isWholesaleAdmin) {
              cartData.invoice_type = 'pending';
            } else if (isWholesaleShop) {
              cartData.invoice_type = 'pending';
            }
            setInvoiceType((isWholesaleGroup && !isWholesaleAdmin) || isWholesaleShop ? 'pending' : 'cash');
            const data = await posApi.carts.create(cartData);
            const newCartId = data.data.id;
            if (username && data.data) {
              const cartTab: CartTab = {
                id: data.data.id,
                cartNumber: data.data.cart_number || `CART-${data.data.id}`,
                storeId: data.data.store || defaultStore.id,
                customerId: data.data.customer || null,
                customerName: data.data.customer_name || null,
                invoiceType: backendToFrontendInvoiceType(data.data.invoice_type || 'cash'),
                itemCount: data.data.items?.length || 0,
                createdAt: data.data.created_at || new Date().toISOString(),
                updatedAt: data.data.updated_at || new Date().toISOString(),
              };
              addCartTab(username, cartTab);
              setActiveTab(username, newCartId);
              setCartId(newCartId);
              setActiveTabId(newCartId);
              const tabs = getUserTabs(username);
              tabs.sort((a, b) => {
                const aTime = new Date(a.createdAt || a.updatedAt || 0).getTime();
                const bTime = new Date(b.createdAt || b.updatedAt || 0).getTime();
                if (aTime !== bTime) return aTime - bTime;
                return a.id - b.id;
              });
              setCartTabs(tabs);
            }
          } catch (error) {
            console.error('Failed to create fallback cart:', error);
            // Still continue - user can create a new cart manually
          }
        }
      }
    }

    setIsDeletingCart(false);

    // Show notification ONLY if cart has items
    if (showNotification && hasItems) {
      showToast('Cart deleted', 'success');
    }

    if (alreadyDeletedOnServer) {
      queryClient.invalidateQueries({ queryKey: ['pos/carts'] });
      queryClient.invalidateQueries({ queryKey: ['products'] });
      syncCartsWithBackend().catch(() => {});
      return;
    }

    // BACKGROUND: Delete from backend (fire and forget, no blocking)
    posApi.carts.delete(cartIdToDelete)
      .then(() => {
        // Success - sync with backend to ensure consistency
        queryClient.invalidateQueries({ queryKey: ['pos/carts'] });
        // Invalidate products query to refresh product list (SKUs are released back to inventory)
        queryClient.invalidateQueries({ queryKey: ['products'] });
        syncCartsWithBackend().catch(() => {
          // Silently handle sync errors
        });
      })
      .catch((error: any) => {
        // Handle errors silently in background
        // If 404, cart was already deleted - that's fine
        // If other error, we'll sync on next page load
        if (error?.response?.status !== 404) {
          console.warn('Background cart deletion failed:', error);
        }
        // Still sync to clean up any inconsistencies
        syncCartsWithBackend().catch(() => {
          // Silently handle sync errors
        });
      });
  }, [username, cartId, cart?.data?.items, defaultStore, queryClient, syncCartsWithBackend, loadCartsFromStorage, removeCartTab, cartTabs.length, isWholesaleGroup, isWholesaleAdmin, clearTradeInForCart]);

  const createCustomerMutation = useMutation({
    mutationFn: (data: { name: string; phone?: string }) => customersApi.create(data),
    onSuccess: (data) => {
      const newCustomer = data.data;
      setSelectedCustomer(newCustomer);
      setCustomerSearch('');
      setNewCustomerName('');
      setNewCustomerPhone('');
      setShowCreateCustomerModal(false);
      updateCartMutation.mutate({ customer: newCustomer.id });
      showToast('Customer created successfully', 'success');
      queryClient.invalidateQueries({ queryKey: ['customers'] });
    },
    onError: (error: any) => {
      const errorMsg = error?.response?.data?.error || error?.response?.data?.name?.[0] || 'Failed to create customer';
      showToast(errorMsg, 'error');
    },
  });

  const updateCustomerPhoneMutation = useMutation({
    mutationFn: ({ id, phone }: { id: number; phone: string }) =>
      customersApi.update(id, { phone: phone ? normalizeMobileNumber(phone) : null }),
    onSuccess: (res: any) => {
      const updated = res?.data;
      if (updated && selectedCustomer?.id === updated.id) {
        setSelectedCustomer((prev: any) => (prev ? { ...prev, phone: updated.phone } : prev));
      }
      setEditingPhoneCustomer(null);
      setEditingPhoneValue('');
      showToast('Customer mobile number updated', 'success');
      queryClient.invalidateQueries({ queryKey: ['customers'] });
    },
    onError: (error: any) => {
      const errorMsg =
        error?.response?.data?.phone?.[0] ||
        error?.response?.data?.error ||
        error?.response?.data?.detail ||
        'Failed to update mobile number';
      showToast(errorMsg, 'error');
    },
  });

  const checkoutSubmitLock = useSubmitLock();

  const checkoutMutation = useMutation({
    mutationFn: (data: any) => posApi.carts.checkout(cartId!, data),
    onSuccess: (response: any) => {
      const createdInv = response?.data || response;
      const createdId = createdInv?.id;
      const createdType = String(createdInv?.invoice_type || '').toLowerCase();
      const createdStatus = String(createdInv?.status || '').toLowerCase();
      if (createdId && createdType !== 'defective' && createdStatus !== 'void') {
        wabaApi.autoDispatchPosInvoice(Number(createdId)).catch(() => {});
      }
      queryClient.invalidateQueries({ queryKey: ['pos/invoices'] });

      // Close repair modal if open and reset repair fields
      setShowRepairModal(false);
      setRepairContactNo('');
      setRepairModelName('');
      setRepairBookingAmount('');
      if (cartId != null) {
        clearTradeInForCart(cartId);
      }

      // Remove cart tab after successful checkout
      if (username && cartId) {
        const newActiveTabId = removeCartTab(username, cartId);
        loadCartsFromStorage();

        if (newActiveTabId) {
          setCartId(newActiveTabId);
          setActiveTabId(newActiveTabId);
        } else {
          setCartId(null);
          setActiveTabId(null);
          setSelectedCustomer(null);
          setInvoiceType((isWholesaleGroup && !isWholesaleAdmin) || isWholesaleShop ? 'pending' : 'cash');
          setCashAmount('');
          setUpiAmount('');
          setBarcodeInput('');
          // Create new cart automatically after checkout if no other tabs
          if (defaultStore) {
            createCartMutation.mutate();
          }
        }
      } else {
        setCartId(null);
        setActiveTabId(null);
        setSelectedCustomer(null);
        setInvoiceType((isWholesaleGroup && !isWholesaleAdmin) || isWholesaleShop ? 'pending' : 'cash');
        setBarcodeInput('');
        // Create new cart automatically after checkout
        if (defaultStore) {
          createCartMutation.mutate();
        }
      }

      alert('Checkout successful!');
    },
    onError: (error: any) => {
      // Don't close repair modal on error so user can retry
      alert(error?.response?.data?.message || 'Checkout failed. Please try again.');
    },
    onSettled: () => checkoutSubmitLock.release(),
  });

  // Sync backend Cart.pos_trade_ins with local state (cross-device sync)
  useEffect(() => {
    const cData: any = cart?.data;
    if (!cData?.id || !tradeInsHydrated) return;
    const remote = Array.isArray(cData.pos_trade_ins) ? (cData.pos_trade_ins as PosTradeInLine[]) : [];
    if (remote.length > 0) {
      setTradeInLinesByCart((prev) => {
        const cur = prev[cData.id] ?? [];
        if (JSON.stringify(cur) === JSON.stringify(remote)) return prev;
        return { ...prev, [cData.id]: remote };
      });
    } else {
      const localLines = tradeInLinesByCart[cData.id] ?? [];
      if (localLines.length > 0) {
        posApi.carts.update(cData.id, { pos_trade_ins: localLines }).catch(() => {});
      }
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [cart?.data?.id, (cart?.data as any)?.pos_trade_ins, tradeInsHydrated]);

  // Auto-save cart state to localStorage whenever cart data changes
  // Backend is already updated via mutations, this just syncs localStorage
  useEffect(() => {
    if (cart?.data && username && cartId) {
      const cartTab: CartTab = {
        id: cart.data.id,
        cartNumber: cart.data.cart_number || `CART-${cart.data.id}`,
        storeId: cart.data.store || defaultStore?.id || 0,
        customerId: cart.data.customer || null,
        customerName: cart.data.customer_name || null,
        invoiceType: backendToFrontendInvoiceType(cart.data.invoice_type || 'sale'),
        itemCount: cart.data.items?.length || 0,
        createdAt: cart.data.created_at || new Date().toISOString(),
        updatedAt: cart.data.updated_at || new Date().toISOString(),
      };
      addCartTab(username, cartTab);
      const tabs = getUserTabs(username);

      // Preserve locked from current state so switching tabs doesn't clear other tabs' lock
      const currentTabs = cartTabsRef.current;
      const mergedTabs = tabs.map((t) => {
        const fromState = currentTabs.find((s) => s.id === t.id);
        const backendLocked = t.id === cartId && typeof (cart.data as any).locked === 'boolean'
          ? (cart.data as any).locked
          : undefined;
        const locked = syncCartLocked(
          backendLocked,
          t.locked,
          fromState?.locked,
          lockChangeAtRef.current.get(t.id) ?? null
        );
        return locked === t.locked ? t : { ...t, locked };
      });

      // Sort tabs by creation order only (stable - doesn't change when cart is edited)
      mergedTabs.sort((a, b) => {
        const aTime = new Date(a.createdAt || a.updatedAt || 0).getTime();
        const bTime = new Date(b.createdAt || b.updatedAt || 0).getTime();
        if (aTime !== bTime) return aTime - bTime;
        return a.id - b.id;
      });

      setCartTabs(mergedTabs);

      // Persist merged locked state so it survives refresh and sync
      const activeId = activeTabId ?? getActiveTabId(username);
      saveUserCarts({ username, tabs: mergedTabs, activeTabId: activeId });

      // Note: Backend is already updated via the mutations (addItem, updateItem, etc.)
      // This just ensures localStorage stays in sync
    }
  }, [cart?.data, username, cartId, defaultStore]);

  // Generate smart tab name - short and memorable (more space in tab = allow longer label)
  const getTabDisplayName = (tab: CartTab, _index: number, _allTabs: CartTab[]): string => {
    const maxLength = 32; // Maximum characters for tab name before trimming

    // Get invoice type abbreviation (all caps)
    const invoiceTypeAbbr: Record<string, string> = {
      'cash': 'CASH',
      'upi': 'UPI',
      'pending': 'PENDING',
      'mixed': 'MIXED',
      'credit': 'CREDIT'
    };
    const typeAbbr = invoiceTypeAbbr[tab.invoiceType] || 'CART';

    // Use customer name if available (from tab or active cart data)
    const customerName = tab.customerName || (tab.id === cartId ? cart?.data?.customer_name : null);
    if (customerName) {
      const shortName = customerName.length > 20
        ? customerName.substring(0, 20) + '...'
        : customerName;
      const name = `${shortName} (${typeAbbr})`;
      return name.length > maxLength ? name.substring(0, maxLength - 3) + '...' : name;
    }

    // Use sequential number based on position (1-indexed)
    const tabNumber = _index + 1;
    const name = `${typeAbbr} #${tabNumber}`;

    // Truncate if needed (shouldn't be needed with this format, but just in case)
    return name.length > maxLength ? name.substring(0, maxLength - 3) + '...' : name;
  };

  // Handle tab switching
  const handleTabSwitch = (tabId: number) => {
    setReplScannerItemId(null);
    setActiveTabId(tabId);
    setCartId(tabId);
    if (username) {
      setActiveTab(username, tabId);
    }
    setBarcodeInput('');
  };

  const requestDiscardCart = useCallback(async (tabId: number) => {
    if (!username) return;

    const tab = cartTabs.find((t) => t.id === tabId);
    if (tab?.locked) {
      showToast('Unlock the cart before closing it.', 'info');
      return;
    }

    if (cartTabs.length <= 1) {
      showToast('Cannot delete the last cart. At least one cart must always exist.', 'error');
      return;
    }

    const tabIndex = cartTabs.findIndex((t) => t.id === tabId);
    const isActiveCart = tabId === cartId;
    const label = tab
      ? getTabDisplayName(tab, tabIndex >= 0 ? tabIndex : 0, cartTabs)
      : `Cart #${tabId}`;

    let itemCount = isActiveCart
      ? (cart?.data?.items?.length || tab?.itemCount || 0)
      : (tab?.itemCount || 0);

    if (!isActiveCart) {
      setVerifyingDiscardTabId(tabId);
      try {
        const response = await posApi.carts.get(tabId);
        itemCount = response.data?.items?.length || 0;
      } catch {
        setDiscardCartTarget({ tabId, label, itemCount: Math.max(itemCount, tab?.itemCount || 0) });
        return;
      } finally {
        setVerifyingDiscardTabId(null);
      }
    }

    if (itemCount === 0) {
      deleteCartOptimistic(tabId, false);
      return;
    }

    const activeItems = isActiveCart ? (cart?.data?.items || []) : [];
    const activeQty = activeItems.reduce((acc: number, it: any) => acc + Number(it?.quantity || 0), 0);
    const activeBarcodes = activeItems.reduce((acc: number, it: any) => acc + (Array.isArray(it?.scanned_barcodes) ? it.scanned_barcodes.length : 0), 0);

    setDiscardOtp('');
    setDiscardOtpError('');
    setDiscardOtpSending(true);
    setDiscardCartTarget({
      tabId,
      label,
      itemCount,
      totalQty: activeQty || undefined,
      barcodeCount: activeBarcodes || undefined,
    });

    try {
      const otpRes = await posApi.carts.requestDiscardOtp(tabId);
      const d = otpRes.data || {};
      if (d.masked_phone) setDiscardOtpMaskedPhone(d.masked_phone);
      setDiscardCartTarget((prev) =>
        prev && prev.tabId === tabId
          ? {
              ...prev,
              itemCount: typeof d.item_count === 'number' ? d.item_count : prev.itemCount,
              totalQty: typeof d.total_qty === 'number' ? d.total_qty : prev.totalQty,
              barcodeCount: typeof d.barcode_count === 'number' ? d.barcode_count : prev.barcodeCount,
              totalAmount: d.total_amount ? String(d.total_amount) : prev.totalAmount,
            }
          : prev
      );
    } catch (err: any) {
      setDiscardOtpError(err?.response?.data?.error || 'Could not send OTP to WhatsApp. Click Resend OTP.');
    } finally {
      setDiscardOtpSending(false);
    }
  }, [username, cartTabs, cartId, cart?.data?.items, deleteCartOptimistic]);

  const resendDiscardOtp = useCallback(async () => {
    if (!discardCartTarget) return;
    setDiscardOtpSending(true);
    setDiscardOtpError('');
    try {
      const otpRes = await posApi.carts.requestDiscardOtp(discardCartTarget.tabId);
      const d = otpRes.data || {};
      if (d.masked_phone) setDiscardOtpMaskedPhone(d.masked_phone);
      showToast('OTP resent to WhatsApp', 'success');
    } catch (err: any) {
      setDiscardOtpError(err?.response?.data?.error || 'Could not resend OTP.');
    } finally {
      setDiscardOtpSending(false);
    }
  }, [discardCartTarget]);

  const confirmDiscardCart = useCallback(async () => {
    if (!discardCartTarget) return;
    const { tabId, itemCount } = discardCartTarget;
    const code = discardOtp.trim();
    if (!code) {
      setDiscardOtpError('Enter the 6-digit OTP sent to WhatsApp.');
      return;
    }
    setDiscardOtpVerifying(true);
    setDiscardOtpError('');
    try {
      await posApi.carts.delete(tabId, code);
      setDiscardCartTarget(null);
      setDiscardOtp('');
      deleteCartOptimistic(tabId, itemCount > 0, true);
    } catch (err: any) {
      setDiscardOtpError(
        err?.response?.data?.error || err?.response?.data?.detail || 'Invalid OTP. Please check WhatsApp and try again.'
      );
    } finally {
      setDiscardOtpVerifying(false);
    }
  }, [discardCartTarget, discardOtp, deleteCartOptimistic]);

  // Handle tab close - show confirmation before discarding
  const handleTabClose = (e: React.MouseEvent, tabId: number) => {
    e.stopPropagation();
    requestDiscardCart(tabId);
  };

  // Handle delete current cart button - show confirmation before discarding
  const handleDeleteCurrentCart = () => {
    if (!cartId || !username) return;
    requestDiscardCart(cartId);
  };

  // Handle new cart tab creation
  const handleNewSale = () => {
    if (cartId && cart?.data?.items && cart.data.items.length > 0) {
      if (!window.confirm('Start a new sale? Your current cart will be saved and you can continue it later.')) {
        return;
      }
    }
    // Create new cart automatically (will be added as new tab)
    if (defaultStore) {
      createCartMutation.mutate();
    }
  };

  const handleUpdateQuantity = (item: any, delta: number, e?: React.MouseEvent) => {
    // Prevent double-clicks and event propagation
    if (e) {
      e.preventDefault();
      e.stopPropagation();
    }

    // Prevent multiple simultaneous mutations
    if (updateItemMutation.isPending) {
      return;
    }

    if (delta > 0) {
      // Increment quantity
      updateItemMutation.mutate(
        {
          itemId: item.id,
          data: { action: 'increment' },
        },
        {
          onError: (error: any) => {
            let errorMessage = 'Unable to update item quantity';

            if (error?.response?.data) {
              const errorData = error.response.data;
              errorMessage = errorData.message ||
                errorData.error ||
                errorData.detail ||
                (typeof errorData === 'string' ? errorData : errorMessage);
            } else if (error?.message) {
              errorMessage = error.message;
            }

            showToast(errorMessage, 'error');
          },
        }
      );
    } else {
      // Decrement quantity
      updateItemMutation.mutate({
        itemId: item.id,
        data: { action: 'decrement' },
      });
    }
  };

  const handleCheckout = () => {
    if (isCheckoutSubmitting) return;

    if (!invoiceDate || !/^\d{4}-\d{2}-\d{2}$/.test(invoiceDate)) {
      alert('Please select a valid invoice date');
      return;
    }

    if (!cart?.data?.items || cart.data.items.length === 0) {
      alert('Cart is empty');
      return;
    }

    if (!selectedCustomer?.id) {
      alert('Please select a customer. Customer name is mandatory to create an invoice.');
      return;
    }

    if (tradeInLines.length > 0) {
      if (tradeInLines.some((l) => !l.return_tag)) {
        alert(
          'Choose Returned, Unknown, or Defective for every trade-in line, or remove lines from the trade-in list.'
        );
        return;
      }
      if (
        tradeInLines.some(
          (l) => l.return_tag && (!Number.isFinite(l.accepted_credit) || l.accepted_credit <= 0)
        )
      ) {
        alert(
          'Enter a credit amount greater than zero for each trade-in line (max = original line total).'
        );
        return;
      }
    }

    // Frontend safeguard: ensure all items have a valid selling price for non-pending invoices
    const isPendingInvoice = invoiceType === 'pending';
    if (!isPendingInvoice) {
      const itemsWithMissingPrice =
        cart.data.items?.filter((item: any) => {
          const rawPrice = item.manual_unit_price;
          const priceNum =
            typeof rawPrice === 'string'
              ? parseFloat(rawPrice)
              : Number(rawPrice ?? 0);
          return rawPrice === undefined || rawPrice === null || rawPrice === '' || isNaN(priceNum) || priceNum <= 0;
        }) || [];

      if (itemsWithMissingPrice.length > 0) {
        const names = itemsWithMissingPrice
          .map((item: any) => item.product_name || item.product?.name || 'Unknown product')
          .join(', ');
        alert(
          `All items must have a selling price before checkout.\n` +
          `Please enter the price for: ${names}.`
        );
        return;
      }
    }

    // Validate purchase price for custom products (must be > 0 regardless of invoice type)
    const customItemsMissingPurchasePrice = cart.data.items?.filter((item: any) => {
      if (!item.product_name?.startsWith('Other -')) return false;
      const qty = parseFloat(item.quantity) || 0;
      if (qty <= 0) return false;
      const inlineVal = editingPurchasePrice[item.id];
      const purchaseVal = inlineVal !== undefined && inlineVal !== ''
        ? parseFloat(inlineVal)
        : (item.product_purchase_price != null ? parseFloat(String(item.product_purchase_price)) : NaN);
      return Number.isNaN(purchaseVal) || purchaseVal <= 0;
    }) || [];
    if (customItemsMissingPurchasePrice.length > 0) {
      const names = customItemsMissingPurchasePrice
        .map((item: any) => item.product_name || 'Custom Product')
        .join(', ');
      alert(`Purchase price (cost) is required and must be greater than 0 for: ${names}`);
      return;
    }

    // Check if current store is a Repair shop (lowercase as per backend)
    const isRepairShop = defaultStore?.shop_type === 'repair';

    // For repair shops, validate required repair data regardless of invoice type
    if (isRepairShop) {
      if (!repairModelName.trim()) {
        // Show modal if repair data not entered
        setShowRepairModal(true);
        return;
      }
    }

    let finalInvoiceType = invoiceType;

    // Validate split payments for mixed type
    if (finalInvoiceType === 'mixed') {
      const total = calculateTotal();
      const targetTotal = Math.abs(total);
      const cash = parseFloat(cashAmount) || 0;
      const upi = parseFloat(upiAmount) || 0;

      if (!cashAmount || !upiAmount || cash <= 0 || upi <= 0) {
        alert('Please enter both cash and UPI amounts for split payment');
        return;
      }

      if (Math.abs((cash + upi) - targetTotal) > 0.01) { // Allow small floating point differences
        alert(`Split payment amounts (₹${formatNumber(cash + upi)}) do not match invoice total (₹${formatNumber(targetTotal)})`);
        return;
      }
    }

    const checkoutData: any = {
      invoice_type: frontendToBackendInvoiceType(finalInvoiceType),
      customer: selectedCustomer?.id || null,
      created_at: dateStringWithCurrentTimeISO(invoiceDate),
    };
    if (tradeInLines.length > 0) {
      checkoutData.pos_trade_ins = posTradeInPayload(tradeInLines);
    }

    // Add repair data if it's a repair shop (regardless of invoice type)
    if (isRepairShop) {
      checkoutData.repair_contact_no = repairContactNo;
      checkoutData.repair_model_name = repairModelName;
      checkoutData.repair_booking_amount = repairBookingAmount || null;
    }

    // Add split payment amounts for mixed type
    if (finalInvoiceType === 'mixed') {
      const sign = calculateTotal() < 0 ? -1 : 1;
      checkoutData.cash_amount = sign * parseFloat(cashAmount);
      checkoutData.upi_amount = sign * parseFloat(upiAmount);
    }

    if (!checkoutSubmitLock.tryAcquire()) return;
    checkoutMutation.mutate(checkoutData);
  };

  const handleRepairCheckout = (repairData: {
    repair_contact_no: string;
    repair_model_name: string;
    repair_booking_amount: string;
  }) => {
    // Store repair data in state
    setRepairContactNo(repairData.repair_contact_no);
    setRepairModelName(repairData.repair_model_name);
    setRepairBookingAmount(repairData.repair_booking_amount);
    setShowRepairModal(false);
  };


  const generateThermalInvoiceHTML = (invoice: any) => {
    const thermalSettings = loadThermalPrintSettings();

    const formatDate = (dateString: string) =>
      formatAppDate(dateString, { includeTime: true, empty: '' });

    return `
      <!DOCTYPE html>
      <html>
        <head>
          <title>Invoice ${invoice.invoice_number || invoice.id}</title>
          <meta charset="UTF-8">
          <style>${buildThermalPrintCss(thermalSettings)}</style>
        </head>
        <body>
          ${buildThermalReceiptHeaderHtml(thermalSettings, {
            invoiceNumber: invoice.invoice_number,
            invoiceId: invoice.id,
            createdAt: invoice.created_at,
            storeName: invoice.store_name,
            customerName: invoice.customer_name,
            formatDate,
          })}
          <table class="items-table">
            ${THERMAL_ITEMS_TABLE_HEAD_HTML}
            <tbody>
              ${invoice.items && Array.isArray(invoice.items) ? invoice.items.map((item: any) => `
                <tr>
                  <td class="col-item">${formatThermalItemName(item.product_name || '-', thermalSettings)}</td>
                  <td class="col-qty text-right">${item.quantity}</td>
                  <td class="col-price text-right">₹{formatNumber(item.manual_unit_price ?? '0')}</td>
                  <td class="col-total text-right">₹{formatNumber(item.line_total || '0')}</td>
                </tr>
              `).join('') : '<tr><td colspan="4">No items</td></tr>'}
            </tbody>
          </table>
          <div class="summary">
            <div class="summary-row">
              <span>Subtotal:</span>
              <span>₹{formatNumber(invoice.subtotal || '0')}</span>
            </div>
            ${parseFloat(invoice.discount_amount || '0') > 0 ? `
            <div class="summary-row">
              <span>Discount:</span>
              <span>-₹{formatNumber(invoice.discount_amount || '0')}</span>
            </div>
            ` : ''}
            ${parseFloat(invoice.tax_amount || '0') > 0 ? `
            <div class="summary-row">
              <span>Tax:</span>
              <span>₹{formatNumber(invoice.tax_amount || '0')}</span>
            </div>
            ` : ''}
            ${parseFloat(invoice.trade_in_credit || '0') > 0 ? `
            <div class="summary-row">
              <span>Trade-in:</span>
              <span>-₹{formatNumber(invoice.trade_in_credit || '0')}</span>
            </div>
            ` : ''}
            <div class="summary-row summary-total">
              <span>TOTAL:</span>
              <span>₹{formatNumber(invoice.total || '0')}</span>
            </div>
            ${parseFloat(invoice.paid_amount || '0') > 0 ? `
            <div class="summary-row">
              <span>Paid:</span>
              <span>₹{formatNumber(invoice.paid_amount || '0')}</span>
            </div>
            ` : ''}
            ${parseFloat(invoice.due_amount || '0') > 0 ? `
            <div class="summary-row">
              <span>Due:</span>
              <span>₹{formatNumber(invoice.due_amount || '0')}</span>
            </div>
            ` : ''}
          </div>
          ${buildThermalReceiptFooterHtml(thermalSettings)}
        </body>
      </html>
    `;
  };

  const checkoutAndPrintThermalMutation = useMutation({
    mutationFn: (data: any) => posApi.carts.checkout(cartId!, data),
    onSuccess: async (response: any) => {
      if (cartId != null) {
        clearTradeInForCart(cartId);
      }
      // Get invoice ID from response
      const createdInv = response?.data || response;
      const invoiceId = createdInv?.id;
      const createdType = String(createdInv?.invoice_type || '').toLowerCase();
      const createdStatus = String(createdInv?.status || '').toLowerCase();
      if (invoiceId && createdType !== 'defective' && createdStatus !== 'void') {
        wabaApi.autoDispatchPosInvoice(Number(invoiceId)).catch(() => {});
      }

      if (!invoiceId) {
        alert('Failed to get invoice ID from checkout response');
        return;
      }

      try {
        // Fetch full invoice data
        const invoiceResponse = await posApi.invoices.get(invoiceId);
        const invoiceData = invoiceResponse?.data || invoiceResponse;

        // Generate thermal print HTML
        const thermalHTML = generateThermalInvoiceHTML(invoiceData);
        printThermalHtml(thermalHTML);

        // Also handle the normal checkout success logic
        queryClient.invalidateQueries({ queryKey: ['pos/invoices'] });

        // Remove cart tab after successful checkout
        if (username && cartId) {
          const newActiveTabId = removeCartTab(username, cartId);
          loadCartsFromStorage();

          if (newActiveTabId) {
            setCartId(newActiveTabId);
            setActiveTabId(newActiveTabId);
          } else {
            setCartId(null);
            setActiveTabId(null);
            setSelectedCustomer(null);
            setInvoiceType(isWholesaleShop ? 'pending' : 'cash');
            setBarcodeInput('');
            // Create new cart automatically after checkout if no other tabs
            if (defaultStore) {
              createCartMutation.mutate();
            }
          }
        }
      } catch (error: any) {
        alert('Failed to fetch invoice for printing: ' + (error?.message || 'Unknown error'));
      }
    },
    onError: (error: any) => {
      const errorMsg = error?.response?.data?.error || error?.response?.data?.message || 'Failed to checkout invoice';
      alert(errorMsg);
    },
    onSettled: () => checkoutSubmitLock.release(),
  });

  const isCheckoutSubmitting = isSubmitBlocked(
    checkoutMutation.isPending,
    checkoutAndPrintThermalMutation.isPending,
    checkoutSubmitLock.isLocked,
  );

  const handleCheckoutAndPrintThermal = () => {
    if (isCheckoutSubmitting) return;

    if (!invoiceDate || !/^\d{4}-\d{2}-\d{2}$/.test(invoiceDate)) {
      alert('Please select a valid invoice date');
      return;
    }

    if (!cart?.data?.items || cart.data.items.length === 0) {
      alert('Cart is empty');
      return;
    }

    if (!selectedCustomer?.id) {
      alert('Please select a customer. Customer name is mandatory to create an invoice.');
      return;
    }

    if (tradeInLines.length > 0) {
      if (tradeInLines.some((l) => !l.return_tag)) {
        alert(
          'Choose Returned, Unknown, or Defective for every trade-in line, or remove lines from the trade-in list.'
        );
        return;
      }
      if (
        tradeInLines.some(
          (l) => l.return_tag && (!Number.isFinite(l.accepted_credit) || l.accepted_credit <= 0)
        )
      ) {
        alert(
          'Enter a credit amount greater than zero for each trade-in line (max = original line total).'
        );
        return;
      }
    }

    const isPendingInvoice = invoiceType === 'pending';
    if (!isPendingInvoice) {
      const itemsWithMissingPrice =
        cart.data.items?.filter((item: any) => {
          const rawPrice = item.manual_unit_price;
          const priceNum =
            typeof rawPrice === 'string'
              ? parseFloat(rawPrice)
              : Number(rawPrice ?? 0);
          return rawPrice === undefined || rawPrice === null || rawPrice === '' || isNaN(priceNum) || priceNum <= 0;
        }) || [];

      if (itemsWithMissingPrice.length > 0) {
        const names = itemsWithMissingPrice
          .map((item: any) => item.product_name || item.product?.name || 'Unknown product')
          .join(', ');
        alert(
          `All items must have a selling price before checkout.\n` +
          `Please enter the price for: ${names}.`
        );
        return;
      }
    }

    const customItemsMissingPP = cart.data.items?.filter((item: any) => {
      if (!item.product_name?.startsWith('Other -')) return false;
      const qty = parseFloat(item.quantity) || 0;
      if (qty <= 0) return false;
      const inlineVal = editingPurchasePrice[item.id];
      const purchaseVal = inlineVal !== undefined && inlineVal !== ''
        ? parseFloat(inlineVal)
        : (item.product_purchase_price != null ? parseFloat(String(item.product_purchase_price)) : NaN);
      return Number.isNaN(purchaseVal) || purchaseVal <= 0;
    }) || [];
    if (customItemsMissingPP.length > 0) {
      const names = customItemsMissingPP
        .map((item: any) => item.product_name || 'Custom Product')
        .join(', ');
      alert(`Purchase price (cost) is required and must be greater than 0 for: ${names}`);
      return;
    }

    if (invoiceType === 'mixed') {
      const total = calculateTotal();
      const targetTotal = Math.abs(total);
      const cash = parseFloat(cashAmount) || 0;
      const upi = parseFloat(upiAmount) || 0;

      if (!cashAmount || !upiAmount || cash <= 0 || upi <= 0) {
        alert('Please enter both cash and UPI amounts for split payment');
        return;
      }

      if (Math.abs((cash + upi) - targetTotal) > 0.01) {
        alert(`Split payment amounts (₹${formatNumber(cash + upi)}) do not match invoice total (₹${formatNumber(targetTotal)})`);
        return;
      }
    }

    const checkoutData: any = {
      invoice_type: frontendToBackendInvoiceType(invoiceType),
      customer: selectedCustomer?.id || null,
      created_at: dateStringWithCurrentTimeISO(invoiceDate),
    };
    if (tradeInLines.length > 0) {
      checkoutData.pos_trade_ins = posTradeInPayload(tradeInLines);
    }

    if (invoiceType === 'mixed') {
      const sign = calculateTotal() < 0 ? -1 : 1;
      checkoutData.cash_amount = sign * parseFloat(cashAmount);
      checkoutData.upi_amount = sign * parseFloat(upiAmount);
    }

    if (!checkoutSubmitLock.tryAcquire()) return;
    checkoutAndPrintThermalMutation.mutate(checkoutData);
  };

  const handleBarcodeScan = async (barcode: string) => {
    const trimmedBarcode = sanitizeScannedBarcode(barcode);
    if (!trimmedBarcode) return;

    // Check if currently processing this barcode to prevent race conditions
    if (processingBarcodesRef.current.has(trimmedBarcode)) {
      return Promise.resolve();
    }

    // FIRST: UI-level check - Check if this barcode is already in the cart BEFORE any API call
    // This must happen synchronously, before any async operations (exact string match)
    if (cart?.data?.items && Array.isArray(cart.data.items)) {
      for (const item of cart.data.items) {
        const scannedBarcodes = item.scanned_barcodes || [];
        if (scannedBarcodes.some((bc: string) => bc && typeof bc === 'string' && bc.trim() === trimmedBarcode)) {
          setBarcodeInput('');
          setIsSearchTyped(false);
          setBarcodeStatus('success');
          setBarcodeMessage('Item already in cart');
          setTimeout(() => {
            setBarcodeStatus('idle');
            setBarcodeMessage('');
          }, 1500);
          return Promise.resolve();
        }
      }
    }


    // Mark barcode as processing
    processingBarcodesRef.current.add(trimmedBarcode);

    try {
      // Barcode not found in cart - proceed with API call to get product info
      // handleBarcodeScan is ONLY called for scanned barcodes (camera or typed barcode)
      // Always use barcode_only=true to only search in Barcode table, not Product SKU
      let product = null;
      let matchedBarcode: string | null = null;
      let isActualBarcode = false;

      try {
        // Use barcode_only=true to only search in Barcode table, not Product SKU
        // This ensures we only find actual barcodes, not product SKUs
        const barcodeResponse = await productsApi.byBarcodePos(trimmedBarcode, true);
        if (barcodeResponse.data) {
          product = barcodeResponse.data;
          // Check if the API returned a matched_barcode field
          matchedBarcode = product.matched_barcode || trimmedBarcode;
          isActualBarcode = true;  // This is an actual barcode from barcode table

          // Check if the barcode is available (not sold)
          // Use trimmedBarcode (the exact scanned barcode) in error messages
          if (product.barcode_available === false) {
            const errorMsg = product.sold_invoice
              ? `This item (SKU: ${trimmedBarcode}) has already been sold and is assigned to invoice ${product.sold_invoice}. It is not available in inventory.`
              : `This item (SKU: ${trimmedBarcode}) has already been sold and is not available in inventory.`;
            throw new Error(errorMsg);
          }
        }
      } catch (barcodeError: any) {
        // Check if it's an error about sold item
        if (barcodeError?.message && (
          barcodeError.message.includes('already been sold') ||
          barcodeError.message.includes('not available in inventory')
        )) {
          // Re-throw the sold error
          throw barcodeError;
        }

        // If barcode lookup fails with 404, the barcode doesn't exist
        // Don't fall back to product name search - scanned barcodes must be actual barcodes
        if (barcodeError?.response?.status === 404) {
          throw new Error(`Barcode "${trimmedBarcode}" not found. Please ensure the barcode is correct or scan again.`);
        } else {
          // If it's not a 404, re-throw the error
          throw barcodeError;
        }
      }

      if (!product || !product.id) {
        throw new Error(`Barcode "${trimmedBarcode}" not found. Please ensure the barcode is correct or scan again.`);
      }

      // After API: also check if canonical/matched barcode is already in cart (handles short_code vs full barcode)
      const canonicalForCheck = (product as any).canonical_barcode ?? matchedBarcode;
      if (canonicalForCheck && cart?.data?.items?.length) {
        for (const item of cart.data.items) {
          const scannedBarcodes = item.scanned_barcodes || [];
          if (scannedBarcodes.some((bc: string) => bc && String(bc).trim() === String(canonicalForCheck).trim())) {
            setBarcodeInput('');
            setIsSearchTyped(false);
            setBarcodeStatus('success');
            setBarcodeMessage('Item already in cart');
            setTimeout(() => { setBarcodeStatus('idle'); setBarcodeMessage(''); }, 1500);
            return Promise.resolve();
          }
        }
      }

      // Double-check: if we have a matched barcode and it's not available, throw error
      if (isActualBarcode && matchedBarcode && product.barcode_available === false) {
        const errorMsg = product.sold_invoice
          ? `This item (SKU: ${matchedBarcode}) has already been sold and is assigned to invoice ${product.sold_invoice}. It is not available in inventory.`
          : `This item (SKU: ${matchedBarcode}) has already been sold and is not available in inventory.`;
        throw new Error(errorMsg);
      }

      // Additional validation: Check if product is in stock (custom products exempt in getStockInfo)
      const stockInfo = getStockInfo(product);
      if (stockInfo.isOutOfStock) {
        throw new Error(`Product "${product.name}" is not in stock. The purchase order may not be finalized yet, or the product has not been purchased.`);
      }

      // Do NOT auto-populate price - it must be entered manually
      // Use a promise-based approach for the mutation
      // Use canonical_barcode from API when present so cart stores the same value backend uses (no scan vs stored mismatch)
      return new Promise<void>((resolve, reject) => {
        const mutationData: any = {
          product: product.id,
          quantity: 1,
          unit_price: 0, // Price must be entered manually, start with 0
        };

        // Use canonical_barcode from API so what we send is exactly what gets stored in cart (concrete logic)
        const barcodeToSend = (product as any).canonical_barcode ?? matchedBarcode ?? trimmedBarcode;
        mutationData.barcode = barcodeToSend;

        addItemMutation.mutate(
          mutationData,
          {
            onSuccess: () => {
              resolve();
            },
            onError: (error: any) => {
              const errorMsg = error?.response?.data?.message || error?.response?.data?.error || 'Failed to add product to cart';
              // Also show error in UI
              setBarcodeStatus('error');
              setBarcodeMessage(errorMsg);
              const timeoutDuration = errorMsg.includes('already been sold') || errorMsg.includes('not available') ? 5000 : 2000;
              setTimeout(() => {
                setBarcodeStatus('idle');
                setBarcodeMessage('');
              }, timeoutDuration);
              reject(new Error(errorMsg));
            },
            onSettled: () => {
              // Remove from processing set when mutation settles (success or error)
              processingBarcodesRef.current.delete(trimmedBarcode);
            }
          }
        );
      });
    } catch (error) {
      // Ensure we clean up if something throws synchronously
      processingBarcodesRef.current.delete(trimmedBarcode);
      throw error;
    }
  };

  // Track if user is currently editing a price to prevent auto-focus
  const isEditingPrice = Object.keys(editingManualPrice).length > 0;

  // Auto-focus barcode input when cart is created (but not when editing prices or typing)
  useEffect(() => {
    if (cartId && barcodeInputRef.current && !isEditingPrice && !isTypingInPriceInput.current) {
      // Small delay to ensure DOM is ready
      const timer = setTimeout(() => {
        // Double-check that user is not typing in price input
        if (barcodeInputRef.current && !isTypingInPriceInput.current) {
          // Check if any price input is currently focused
          const activeElement = document.activeElement;
          const isPriceInputFocused = activeElement && (
            activeElement.classList.contains('price-input') ||
            (activeElement.tagName === 'INPUT' && (activeElement as HTMLInputElement).type === 'number' && activeElement.closest('[class*="price"]') !== null)
          );

          if (!isPriceInputFocused) {
            barcodeInputRef.current.focus({ preventScroll: true });
          }
        }
      }, 100);
      return () => clearTimeout(timer);
    }
  }, [cartId]);

  // Sync invoice_type and customer from cart when it loads
  useEffect(() => {
    if (cart?.data) {
      // Wholesale (non-admin) users can use 'pending' or 'credit' — default any other type to 'pending'
      if (isWholesaleGroup && !isWholesaleAdmin) {
        const cartType = cart.data.invoice_type === 'credit' ? 'credit' : 'pending';
        setInvoiceType(cartType);
        if (cart.data.invoice_type !== 'pending' && cart.data.invoice_type !== 'credit') {
          updateCartMutation.mutate({ invoice_type: 'pending' });
        }
        setCashAmount('');
        setUpiAmount('');
      } else if (cart.data.invoice_type) {
        const newType = backendToFrontendInvoiceType(cart.data.invoice_type);
        setInvoiceType(newType);
        // Clear split amounts if not mixed type
        if (newType !== 'mixed') {
          setCashAmount('');
          setUpiAmount('');
        }
      }
      if (cart.data.customer) {
        // If customer is just an ID, construct customer object from cart data
        if (typeof cart.data.customer === 'number' || typeof cart.data.customer === 'string') {
          if (cart.data.customer_name) {
            setSelectedCustomer({
              id: cart.data.customer,
              name: cart.data.customer_name,
              phone: cart.data.customer_phone || null,
            });
          } else {
            // Customer ID exists but no name - clear selection to avoid showing just ID
            setSelectedCustomer(null);
          }
        } else if (cart.data.customer && typeof cart.data.customer === 'object' && cart.data.customer.name) {
          // Customer is already an object with name
          setSelectedCustomer(cart.data.customer);
        } else if (!cart.data.customer_name) {
          // No customer name available, clear selection
          setSelectedCustomer(null);
        }
      } else {
        // No customer in cart, clear selection
        setSelectedCustomer(null);
      }

      // Update tab state when cart loads
      if (username && cart.data.id) {
        updateCartTab(username, cart.data.id, {
          customerId: cart.data.customer || null,
          customerName: cart.data.customer_name || null,
          invoiceType: backendToFrontendInvoiceType(cart.data.invoice_type || 'cash'),
        });
        loadCartsFromStorage();
      }
    }
  }, [cart?.data, username, loadCartsFromStorage, isWholesaleGroup, isWholesaleAdmin]);

  // Clear price errors when invoice type changes to pending
  useEffect(() => {
    if (invoiceType === 'pending') {
      setPriceErrors({});
    }
  }, [invoiceType]);

  // Auto-set invoice type when store is repair or wholesale; only reset to cash for retail
  useEffect(() => {
    // Wholesale shop: only pending or credit; always enforce (even if cart had cash/upi/mixed)
    if (defaultStore?.shop_type === 'wholesale') {
      if (invoiceType !== 'pending' && invoiceType !== 'credit') {
        setInvoiceType('pending');
      }
      return;
    }

    // Skip if we have a cart with invoice_type already set (cart data takes precedence for non-wholesale)
    if (cart?.data?.invoice_type) {
      return;
    }

    // Wholesale (non-admin) users can use 'pending' or 'credit' — never reset to cash
    if (isWholesaleGroup && !isWholesaleAdmin) {
      if (invoiceType !== 'pending' && invoiceType !== 'credit') {
        setInvoiceType('pending');
      }
      return;
    }

    if (defaultStore?.shop_type === 'repair') {
      // Only change if not already pending (to avoid unnecessary updates)
      if (invoiceType !== 'pending') {
        setInvoiceType('pending');
      }
    } else if (defaultStore?.shop_type !== 'repair' && defaultStore?.shop_type !== 'wholesale' && invoiceType === 'pending') {
      // If switching from repair to retail shop, reset to 'cash' if currently 'pending'
      // (Wholesale shop keeps pending/credit only; do not set cash)
      if (!cartId || !cart?.data) {
        setInvoiceType('cash');
      }
    }
  }, [defaultStore?.shop_type, invoiceType, cartId, cart?.data?.invoice_type, isWholesaleGroup, isWholesaleAdmin]);

  const tradeInCredit = useMemo(() => posTradeInCreditTotal(tradeInLines), [tradeInLines]);

  const cartGrossSubtotal = useMemo(() => {
    if (!cart?.data?.items || !Array.isArray(cart.data.items)) return 0;
    return cart.data.items.reduce((sum: number, item: any) => {
      const quantity = parseInt(item.quantity || '0') || 0;
      const editingPrice = editingManualPrice[item.id];
      const price =
        editingPrice !== undefined && editingPrice !== ''
          ? parseFloat(editingPrice) || 0
          : parseFloat(item.manual_unit_price) || 0;
      const discount = parseFloat(item.discount_amount || 0);
      return sum + (quantity * price - discount);
    }, 0);
  }, [cart?.data?.items, editingManualPrice]);

  const calculateTotal = () => cartGrossSubtotal - tradeInCredit;

  const snapshotExpectedParts = useMemo(() => {
    const itemCount = cart?.data?.items?.length ?? 0;
    return invoiceSnapshotPageCount(itemCount, snapshotRowsPerPage);
  }, [cart?.data?.items?.length, snapshotRowsPerPage]);

  useEffect(() => {
    snapshotPartsQueueRef.current = [];
    snapshotPartsTotalRef.current = 0;
    if (snapshotExpectedParts > 1) {
      setSnapshotClipboardProgress({ total: snapshotExpectedParts, nextPart: 1 });
    } else {
      setSnapshotClipboardProgress(null);
    }
  }, [cartId, cart?.data?.items?.length, snapshotExpectedParts]);

  const snapshotButtonBadge =
    snapshotClipboardProgress && snapshotClipboardProgress.total > 1
      ? `${snapshotClipboardProgress.nextPart}/${snapshotClipboardProgress.total}`
      : null;

  const snapshotButtonTitle = snapshotClipboardProgress
    ? snapshotClipboardProgress.total > 1
      ? `Copy cart snapshot — image ${snapshotClipboardProgress.nextPart} of ${snapshotClipboardProgress.total} (${snapshotRowsPerPage} lines per image)`
      : `Copy cart snapshot (${snapshotRowsPerPage} lines per image)`
    : `Copy cart snapshot (${snapshotRowsPerPage} lines per image)`;

  const copyDraftSnapshotToClipboard = useCallback(async () => {
    const cartData = cart?.data;
    const items = cartData?.items;
    if (!items || !Array.isArray(items) || items.length === 0) {
      showToast('Cart is empty', 'info');
      return;
    }

    const iframe = draftSnapshotFrameRef.current;
    if (!iframe) {
      showToast('Snapshot preview not ready. Please refresh and try again.', 'error');
      return;
    }

    try {
      const pending = snapshotPartsQueueRef.current;
      if (pending.length > 0) {
        const blob = pending.shift()!;
        const totalParts = snapshotPartsTotalRef.current;
        const partNum = totalParts - pending.length;

        if (!(await copyPngBlobToClipboard(blob))) {
          pending.unshift(blob);
          showToast('Image clipboard not supported in this browser.', 'error');
          return;
        }

        if (pending.length > 0) {
          const nextPart = partNum + 1;
          setSnapshotClipboardProgress({ total: totalParts, nextPart });
          showToast(
            `Image ${partNum} of ${totalParts} copied. Tap Cart Snapshot again for image ${nextPart} of ${totalParts}.`,
            'success',
            5000
          );
        } else {
          snapshotPartsTotalRef.current = 0;
          setSnapshotClipboardProgress(null);
          showToast(
            `Image ${partNum} of ${totalParts} copied. All ${totalParts} images are in your clipboard.`,
            'success',
            5000
          );
        }
        return;
      }

      const headerDate = formatAppDate(new Date(), { includeTime: true, empty: '' });

      const draftItems: CartSnapshotRow[] = items.map((item: any, idx: number) => {
        const editingPrice = editingManualPrice?.[item.id];
        const unitPrice =
          editingPrice !== undefined && editingPrice !== ''
            ? (parseFloat(editingPrice) || 0)
            : (parseFloat(item.manual_unit_price) || 0);
        const qty = parseFloat(String(item.quantity ?? '0')) || 0;
        const discount = parseFloat(item.discount_amount || 0) || 0;
        const lineTotal = unitPrice * qty - discount;
        const name = item.product_brand_name
          ? `${item.product_name} - ${item.product_brand_name}`
          : (item.product_name || 'Item');
        return { idx: idx + 1, name, qty, unitPrice, lineTotal };
      });

      const subtotal = cartGrossSubtotal || 0;
      const tradeIn = tradeInCredit || 0;
      const total = calculateTotal() || 0;
      const totalQty = draftItems.reduce((sum, row) => sum + row.qty, 0);
      const storeName = defaultStore?.name || cartData?.store_name || '-';
      const customerName = selectedCustomer?.name || cartData?.customer_name || 'Walk-in Customer';
      const cartLabel = cartData?.cart_number || (cartId ? `CART-${cartId}` : 'Cart');

      const rowChunks = chunkInvoiceRowsForExport(draftItems, snapshotRowsPerPage);
      const partCount = rowChunks.length;
      const blobs: Blob[] = [];

      for (let i = 0; i < rowChunks.length; i++) {
        const html = buildCartSnapshotHtml({
          cartLabel,
          headerDate,
          storeName,
          customerName,
          rows: rowChunks[i],
          partIndex: i + 1,
          partCount,
          totalItemCount: draftItems.length,
          showTotals: i === rowChunks.length - 1,
          totalQty,
          subtotal,
          tradeIn,
          total,
        });
        const blob = await renderSnapshotHtmlToBlob(iframe, html);
        if (!blob) {
          showToast(`Failed to create snapshot image (part ${i + 1}).`, 'error');
          return;
        }
        blobs.push(blob);
      }

      if (!(await copyPngBlobToClipboard(blobs[0]))) {
        showToast('Image clipboard not supported in this browser.', 'error');
        return;
      }

      if (blobs.length > 1) {
        snapshotPartsQueueRef.current = blobs.slice(1);
        snapshotPartsTotalRef.current = blobs.length;
        setSnapshotClipboardProgress({ total: blobs.length, nextPart: 2 });
        showToast(
          `Image 1 of ${blobs.length} copied. Tap Cart Snapshot again for image 2 of ${blobs.length} (${snapshotRowsPerPage} lines per image).`,
          'success',
          5000
        );
      } else {
        setSnapshotClipboardProgress(null);
        showToast('Cart snapshot copied to clipboard.', 'success');
      }
    } catch (e: any) {
      snapshotPartsQueueRef.current = [];
      snapshotPartsTotalRef.current = 0;
      if (snapshotExpectedParts > 1) {
        setSnapshotClipboardProgress({ total: snapshotExpectedParts, nextPart: 1 });
      } else {
        setSnapshotClipboardProgress(null);
      }
      showToast(e?.message || 'Failed to copy to clipboard. Please check permissions.', 'error');
    }
  }, [
    cart?.data,
    cartGrossSubtotal,
    cartId,
    calculateTotal,
    defaultStore?.name,
    editingManualPrice,
    selectedCustomer?.name,
    showToast,
    snapshotExpectedParts,
    snapshotRowsPerPage,
    tradeInCredit,
  ]);

  const calculateTotalQuantity = () => {
    if (!cart?.data?.items || !Array.isArray(cart.data.items)) return 0;
    return cart.data.items.reduce((sum: number, item: any) => {
      const quantity = parseInt(item.quantity || '0') || 0;
      return sum + quantity;
    }, 0);
  };

  // Check if all items have prices (for Cash/UPI/Mixed invoices only)
  const allItemsHavePrices = () => {
    if (invoiceType === 'pending') return true; // No price requirement for pending invoices
    if (!cart?.data?.items || !Array.isArray(cart.data.items) || cart.data.items.length === 0) return false;

    return cart.data.items.every((item: any) => {
      const editingPrice = editingManualPrice[item.id];
      // Always use manual_unit_price (user-entered); no fallback to unit_price
      const effectivePrice = editingPrice !== undefined && editingPrice !== ''
        ? (parseFloat(editingPrice) || 0)
        : (parseFloat(item.manual_unit_price) || 0);
      return effectivePrice > 0;
    });
  };

  // Check if some items have zero prices (for pending invoices warning)
  const someItemsHaveZeroPrices = () => {
    if (invoiceType !== 'pending') return false; // Only relevant for pending invoices
    if (!cart?.data?.items || !Array.isArray(cart.data.items) || cart.data.items.length === 0) return false;

    const itemsWithZeroPrice = cart.data.items.filter((item: any) => {
      const editingPrice = editingManualPrice[item.id];
      const effectivePrice = editingPrice !== undefined && editingPrice !== ''
        ? (parseFloat(editingPrice) || 0)
        : (parseFloat(item.manual_unit_price) || 0);
      return effectivePrice === 0;
    });

    const itemsWithPrice = cart.data.items.filter((item: any) => {
      const editingPrice = editingManualPrice[item.id];
      const effectivePrice = editingPrice !== undefined && editingPrice !== ''
        ? (parseFloat(editingPrice) || 0)
        : (parseFloat(item.manual_unit_price) || 0);
      return effectivePrice > 0;
    });

    return itemsWithZeroPrice.length > 0 && itemsWithPrice.length > 0;
  };

  // Check if there are any price validation errors
  const hasPriceErrors = () => {
    return Object.keys(priceErrors).length > 0;
  };

  // Keyboard Shortcuts Handler
  const handleToggleInvoiceType = useCallback(() => {
    setInvoiceType(prev => {
      if (prev === 'cash') return 'upi';
      if (prev === 'upi') return 'mixed';
      if (prev === 'mixed') return 'credit';
      if (prev === 'credit') return 'pending';
      return 'cash';
    });
  }, []);

  const handleOpenCustomProductModal = useCallback(() => {
    if (isCartLocked) return;
    setShowCustomProductModal(true);
    setBarcodeInput('');
    setProductSearchSelectedIndex(-1);
  }, [isCartLocked]);

  usePosKeyboardShortcuts({
    onShowHelp: () => setShowShortcutsHelp(curr => !curr),
    onFocusSearch: () => {
      if (barcodeInputRef.current) {
        barcodeInputRef.current.focus();
        barcodeInputRef.current.select();
      }
    },
    onNewSale: handleNewSale,
    onTogglePaymentMode: handleToggleInvoiceType,
    onOpenCustomProduct: handleOpenCustomProductModal,
    onCheckout: () => { if (!isCartLocked && !isCheckoutSubmitting) handleCheckoutAndPrintThermal(); },
    onCompleteSale: () => { if (!isCartLocked && !isCheckoutSubmitting) handleCheckout(); },
    onDeleteCart: handleDeleteCurrentCart,
    onCancel: () => {
      // Clear search if focused
      if (document.activeElement === barcodeInputRef.current) {
        setBarcodeInput('');
        return;
      }
      // Close modals if open
      if (showScanner) setShowScanner(false);
      if (showCreateCustomerModal) setShowCreateCustomerModal(false);
      if (showProductForm) setShowProductForm(false);
      if (showRepairModal) setShowRepairModal(false);
      if (showCustomProductModal) setShowCustomProductModal(false);
      if (showShortcutsHelp) setShowShortcutsHelp(false);
      if (discardCartTarget) setDiscardCartTarget(null);
    },
    onToggleStrictBarcode: () => {
      setStrictBarcodeMode(prev => {
        showToast(`Strict Barcode Mode: ${!prev ? 'ON' : 'OFF'}`, 'info');
        return !prev;
      });
    },
    isEnabled: posMode === 'sale' && !showRepairModal && !showProductForm && !showCreateCustomerModal
  });

  // Show loading while creating cart or if no store
  if (!defaultStore) {
    return (
      <div className="flex items-center justify-center h-96">
        <div className="text-center">
          <ShoppingCart className="h-16 w-16 text-gray-400 mx-auto mb-4" />
          <h2 className="text-2xl font-bold text-gray-900 mb-2">Point of Sale</h2>
          <p className="text-red-600 mb-4">No store available. Please create a store first.</p>
          <p className="text-sm text-gray-500">Stores can be created from the Stores management page.</p>
        </div>
      </div>
    );
  }

  // Show loading while cart is being created or loaded
  if (!cartId && (createCartMutation.isPending || !stores.length)) {
    return (
      <div className="flex items-center justify-center h-96">
        <div className="text-center">
          <ShoppingCart className="h-16 w-16 text-gray-400 mx-auto mb-4 animate-pulse" />
          <h2 className="text-2xl font-bold text-gray-900 mb-2">Loading...</h2>
          <p className="text-sm text-gray-500">Setting up your cart...</p>
        </div>
      </div>
    );
  }



  // Get current selected store for display
  const currentStore = filteredStores.find((s: any) => s.id === selectedStoreId);

  return (
    <div className="space-y-6">
      {/* Header with Store Selector (Admin), New Sale and Delete Cart buttons */}
      <div className="flex flex-col sm:flex-row items-start sm:items-center justify-between gap-4">
        <div className="flex flex-col sm:flex-row items-start sm:items-center gap-3 sm:gap-4 flex-1 w-full sm:w-auto">
          <div className="flex items-center gap-2">
            <h1 className="text-xl sm:text-2xl font-bold text-gray-900">Point of Sale</h1>
          </div>
          {/* Store Selector for Admin and Retail group users - Improved UI */}
          {(isAdmin || isRetailGroup) && filteredStores.length > 0 && (
            <div className="w-full sm:w-auto">
              <div className="relative group">
                <div className="flex items-center gap-2 sm:gap-3 bg-white border-2 border-blue-200 rounded-xl px-3 sm:px-4 py-2.5 sm:py-3 shadow-sm hover:shadow-md hover:border-blue-400 transition-all duration-200 cursor-pointer">
                  <div className="flex items-center gap-2 sm:gap-3 flex-1 min-w-0">
                    <div className="flex-shrink-0 p-1.5 bg-blue-50 rounded-lg">
                      <Store className="h-4 w-4 sm:h-5 sm:w-5 text-blue-600" />
                    </div>
                    <div className="flex-1 min-w-0">
                      <span className="text-sm sm:text-base font-semibold text-gray-900 truncate block uppercase">
                        {currentStore?.name || 'SELECT STORE'}
                      </span>
                    </div>
                    <ChevronDown className="h-4 w-4 sm:h-5 sm:w-5 text-gray-400 group-hover:text-blue-600 transition-colors flex-shrink-0" />
                  </div>
                </div>
                <select
                  value={selectedStoreId?.toString() || ''}
                  onChange={async (e) => {
                    const storeId = parseInt(e.target.value);

                    // Prevent switching to the same store
                    if (storeId === selectedStoreId) {
                      return;
                    }

                    // Cannot switch store while current cart is locked (switching would discard the cart)
                    if (cartId && isCartLocked) {
                      showToast('Unlock the cart before switching store.', 'info');
                      return;
                    }

                    // Find the selected store to check its shop_type
                    const selectedStore = filteredStores.find((s: any) => s.id === storeId);

                    // If repair shop is selected, automatically set invoice type to 'pending'
                    if (selectedStore && selectedStore.shop_type === 'repair') {
                      setInvoiceType('pending');
                    } else if (selectedStore && selectedStore.shop_type !== 'repair' && invoiceType === 'pending') {
                      // If switching from repair to non-repair shop, reset to 'cash' — but not for Wholesale users
                      if (!isWholesaleGroup || isWholesaleAdmin) {
                        setInvoiceType('cash');
                      }
                    }

                    // Clear current cart when switching stores (cart is tied to a specific store)
                    // This ensures the cart's store matches the selected store
                    if (cartId && username) {
                      try {
                        // Delete current cart from backend
                        await posApi.carts.delete(cartId);
                        // Invalidate cart query to clear cached data
                        queryClient.invalidateQueries({ queryKey: ['cart', cartId] });
                        queryClient.removeQueries({ queryKey: ['cart', cartId] });
                        // Remove from localStorage
                        removeCartTab(username, cartId);
                        loadCartsFromStorage();
                        // Clear cart state
                        setCartId(null);
                        setActiveTabId(null);
                        setSelectedCustomer(null);
                        setBarcodeInput('');
                      } catch (error) {
                        console.error('Failed to delete cart when switching stores:', error);
                        // Even if deletion fails, clear the cart state and queries
                        queryClient.invalidateQueries({ queryKey: ['cart', cartId] });
                        queryClient.removeQueries({ queryKey: ['cart', cartId] });
                        setCartId(null);
                        setActiveTabId(null);
                      }
                    }

                    // Update selected store - new cart will be created via useEffect
                    // The useEffect at line 746 will handle cart creation
                    // The useEffect at line 672 will handle syncing (it watches defaultStore.id which changes when selectedStoreId changes)
                    setSelectedStoreId(storeId);
                  }}
                  className="absolute inset-0 w-full h-full opacity-0 cursor-pointer z-10 appearance-none uppercase"
                >
                  {filteredStores.map((store: any) => (
                    <option key={store.id} value={store.id.toString()}>
                      {store.name.toUpperCase()} {store.shop_type ? `(${store.shop_type.toUpperCase()})` : ''}
                    </option>
                  ))}
                </select>
              </div>
            </div>
          )}
        </div>
        <div className="flex items-center gap-2 w-full sm:w-auto">
          {/* Live date/time then Delete Cart, New Sale */}
          <div className="flex items-center gap-2 flex-1 sm:flex-initial">
            <span className="text-sm text-gray-600 tabular-nums whitespace-nowrap" title={formatAppDate(now, { includeTime: true, withSeconds: true, empty: '' })}>
              {formatAppDate(now, { includeTime: true, withSeconds: true, empty: '' })}
            </span>
            <div className="inline-flex items-center rounded-lg border border-gray-200 bg-gray-100 p-0.5 shrink-0" role="group" aria-label="POS mode switcher">
              <button
                type="button"
                onClick={() => setPosMode('sale')}
                className={`inline-flex items-center gap-1.5 px-2.5 py-1.5 rounded-md text-xs sm:text-sm font-semibold transition-colors ${
                  posMode === 'sale'
                    ? 'bg-blue-600 text-white shadow-sm'
                    : 'text-gray-700 hover:text-blue-700 hover:bg-white'
                }`}
                title="Sale POS"
              >
                <ShoppingCart className="h-3.5 w-3.5" />
                <span>Sale POS</span>
                {cartTabs.length > 0 && (
                  <span className={`px-1.5 py-0.5 rounded text-[10px] font-bold ${posMode === 'sale' ? 'bg-blue-500 text-white' : 'bg-gray-200 text-gray-700'}`}>
                    {cartTabs.length}
                  </span>
                )}
              </button>
              <button
                type="button"
                onClick={() => setPosMode('replacement')}
                className={`inline-flex items-center gap-1.5 px-2.5 py-1.5 rounded-md text-xs sm:text-sm font-semibold transition-colors ${
                  posMode === 'replacement'
                    ? 'bg-indigo-600 text-white shadow-sm'
                    : 'text-gray-700 hover:text-indigo-700 hover:bg-white'
                }`}
                title="Replacement POS (Sale POS carts stay saved)"
              >
                <RefreshCw className="h-3.5 w-3.5" />
                <span>Replacement POS</span>
                {replacementCartCount > 0 && (
                  <span className={`px-1.5 py-0.5 rounded text-[10px] font-bold ${posMode === 'replacement' ? 'bg-indigo-500 text-white' : 'bg-gray-200 text-gray-700'}`}>
                    {replacementCartCount}
                  </span>
                )}
              </button>
            </div>
            {posMode === 'sale' && cartId && (
              <Button
                variant="outline"
                onClick={handleDeleteCurrentCart}
                disabled={isDeletingCart || !cartId || cartTabs.length <= 1 || isCartLocked}
                className="flex items-center gap-1.5 sm:gap-2 text-red-600 border-red-300 hover:bg-red-50 text-xs sm:text-sm"
                title={isCartLocked ? 'Unlock the cart to delete it.' : cartTabs.length <= 1 ? 'Cannot delete the last cart. At least one cart must always exist.' : 'Delete current cart'}
              >
                <Trash className="h-3.5 w-3.5 sm:h-4 sm:w-4" />
                <span className="hidden sm:inline">Delete Cart</span>
                <span className="sm:hidden">Delete</span>
              </Button>
            )}
            {posMode === 'sale' && (
              <Button
                variant="primary"
                onClick={handleNewSale}
                disabled={createCartMutation.isPending}
                className="flex items-center gap-1.5 sm:gap-2 text-xs sm:text-sm"
              >
                <Sparkles className="h-3.5 w-3.5 sm:h-4 sm:w-4" />
                <span className="hidden sm:inline">New Sale</span>
                <span className="sm:hidden">New</span>
              </Button>
            )}
          </div>
        </div>
      </div>

      {/* Replacement POS mode (kept mounted for instant 0ms switching & separate carts) */}
      <div className={posMode === 'replacement' ? '' : 'hidden'}>
        <ReplacementPOS
          embedded
          isActive={posMode === 'replacement'}
          onCartCountChange={setReplacementCartCount}
        />
      </div>

      {/* Sale POS workspace */}
      <div className={posMode === 'sale' ? 'space-y-6' : 'hidden'}>

      {/* Cart Tabs — wrap to new rows (max 6 per row) instead of horizontal scroll */}
      {cartTabs.length > 0 && (
        <div className="bg-white rounded-lg shadow border border-gray-200 flex items-start gap-2 p-2">
          <div className="grid grid-cols-3 sm:grid-cols-4 md:grid-cols-6 gap-1 flex-1">
            {cartTabs.map((tab, index) => {
              const isActive = tab.id === activeTabId;
              // Use itemCount from tab (for all tabs) or from active cart (for active tab, more accurate)
              const itemCount = isActive
                ? (cart?.data?.items?.length || tab.itemCount || 0)
                : (tab.itemCount || 0);
              const hasItems = itemCount > 0;
              const displayName = getTabDisplayName(tab, index, cartTabs);

              return (
                <div
                  key={tab.id}
                  onClick={() => handleTabSwitch(tab.id)}
                  className={`
                    flex items-center gap-0.5 sm:gap-2 px-1.5 sm:px-3 py-2 rounded-md cursor-pointer transition-all duration-200
                    w-full min-w-0 relative h-10
                    ${isActive
                      ? 'bg-blue-600 text-white shadow-md ring-2 ring-blue-400'
                      : hasItems
                        ? 'bg-gray-100 text-gray-700 hover:bg-gray-200 border-2 border-blue-300'
                        : 'bg-gray-100 text-gray-700 hover:bg-gray-200 border-2 border-gray-300'
                    }
                  `}
                  title={tab.cartNumber} // Show full cart number on hover
                >
                  <ShoppingCart className={`h-3 w-3 sm:h-4 sm:w-4 flex-shrink-0 ${hasItems && !isActive ? 'text-blue-600' : ''}`} />
                  <span className="text-[10px] sm:text-sm font-medium truncate flex-1" title={displayName}>
                    {displayName}
                  </span>
                  {hasItems && (
                    <span className={`
                      flex items-center justify-center min-w-[18px] sm:min-w-[24px] h-4 sm:h-5 px-1 sm:px-1.5 rounded-md text-[10px] sm:text-xs font-bold
                      transition-all duration-200 transform hover:scale-110 flex-shrink-0
                      ${isActive
                        ? 'bg-white text-blue-600 shadow-lg ring-2 ring-blue-300'
                        : 'bg-gradient-to-br from-blue-500 to-blue-600 text-white shadow-lg ring-2 ring-blue-300'
                      }
                    `}>
                      {itemCount}
                    </span>
                  )}
                  {!hasItems && (
                    <span className="w-4 sm:w-6 flex-shrink-0" aria-hidden="true"></span>
                  )}
                  {/* Only show close button if there's more than one tab; disable when tab is locked */}
                  {cartTabs.length > 1 && (
                    <button
                      onClick={(e) => handleTabClose(e, tab.id)}
                      disabled={tab.locked || verifyingDiscardTabId === tab.id}
                      className={`
                        ml-0.5 sm:ml-1 p-0.5 rounded transition-colors flex-shrink-0
                        ${tab.locked || verifyingDiscardTabId === tab.id ? 'opacity-50 cursor-not-allowed' : isActive ? 'hover:bg-white hover:bg-opacity-20' : 'hover:bg-gray-300'}
                      `}
                      title={tab.locked ? 'Unlock the cart to close this tab.' : verifyingDiscardTabId === tab.id ? 'Checking cart…' : 'Close tab'}
                    >
                      <X className="h-3 w-3 sm:h-3.5 sm:w-3.5" />
                    </button>
                  )}
                  {cartTabs.length === 1 && (
                    <span className="w-4 sm:w-6 flex-shrink-0" aria-hidden="true"></span>
                  )}
                </div>
              );
            })}
          </div>
          {/* + button — stays top-right when tabs wrap to multiple rows */}
          <button
            onClick={handleNewSale}
            disabled={createCartMutation.isPending}
            className="flex items-center justify-center w-7 h-7 sm:w-8 sm:h-8 rounded-md bg-blue-600 text-white hover:bg-blue-700 transition-colors shadow-md hover:shadow-lg flex-shrink-0"
            title="New Sale"
          >
            <Plus className="h-3.5 w-3.5 sm:h-4 sm:w-4" />
          </button>
        </div>
      )}

      <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
        <div className="lg:col-span-2 space-y-3 sm:space-y-4">
          {/* Customer and Invoice Type - Side by Side */}
          <div className="bg-white rounded-2xl shadow p-4 sm:p-5">
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-4 sm:gap-5">
              {/* Customer Selector */}
              <div>
                <label className="block text-sm font-semibold text-gray-700 mb-2.5">
                  <User className="h-4 w-4 inline mr-1.5" />
                  Customer
                </label>
                <div className="relative">
                  {/* Show selected customer as chip inside input when not searching */}
                  {selectedCustomer && !customerSearch && (
                    <div className="absolute left-3 top-1/2 -translate-y-1/2 z-10 flex items-center pointer-events-none">
                      <div className="flex items-center gap-1.5 bg-blue-100 text-blue-800 px-2.5 py-1.5 rounded-md border border-blue-300 shadow-sm pointer-events-auto">
                        <User className="h-4 w-4 flex-shrink-0" />
                        <span className="text-sm font-semibold truncate max-w-[140px] sm:max-w-[220px]">
                          {selectedCustomer.name || `Customer #${selectedCustomer.id}`}
                          {selectedCustomer.customer_group_name && (
                            <span className="ml-1.5 px-1.5 py-0.5 bg-blue-200 text-blue-900 text-[10px] uppercase tracking-wider rounded font-bold">
                              {selectedCustomer.customer_group_name}
                            </span>
                          )}
                        </span>
                        <button
                          onClick={(e) => {
                            e.stopPropagation();
                            e.preventDefault();
                            if (isCartLocked) return;
                            setEditingPhoneCustomer(selectedCustomer);
                            setEditingPhoneValue(selectedCustomer.phone || '');
                          }}
                          disabled={isCartLocked}
                          className="ml-1 p-0.5 rounded hover:bg-blue-200 text-blue-700 hover:text-blue-900 transition-colors flex-shrink-0 disabled:opacity-50 disabled:cursor-not-allowed"
                          title={selectedCustomer.phone ? `Edit mobile (${selectedCustomer.phone})` : 'Add mobile number'}
                          type="button"
                        >
                          <Edit className="h-3.5 w-3.5" />
                        </button>
                        <button
                          onClick={(e) => {
                            e.stopPropagation();
                            e.preventDefault();
                            if (isCartLocked) return;
                            setSelectedCustomer(null);
                            updateCartMutation.mutate({ customer: null });
                          }}
                          disabled={isCartLocked}
                          className="ml-1 p-0.5 rounded hover:bg-blue-200 text-blue-700 hover:text-blue-900 transition-colors flex-shrink-0 disabled:opacity-50 disabled:cursor-not-allowed"
                          title="Remove customer"
                          type="button"
                        >
                          <X className="h-4 w-4" />
                        </button>
                      </div>
                    </div>
                  )}
                  <Input
                    placeholder={selectedCustomer && !customerSearch ? "" : "Search customer by name or phone..."}
                    value={customerSearch}
                    disabled={isCartLocked}
                    onFocus={() => {
                      if (!isCartLocked) setCustomerDropdownOpen(true);
                    }}
                    onBlur={() => setTimeout(() => setCustomerDropdownOpen(false), 180)}
                    onChange={(e) => {
                      if (isCartLocked) return;
                      setCustomerDropdownOpen(true);
                      setCustomerSearch(e.target.value);
                      setCustomerSearchSelectedIndex(-1);
                      // Clear selected customer when user starts typing
                      if (e.target.value.trim() && selectedCustomer) {
                        setSelectedCustomer(null);
                        updateCartMutation.mutate({ customer: null });
                      }
                    }}
                    onKeyDown={(e: React.KeyboardEvent<HTMLInputElement>) => {
                      if (e.key === 'Enter' && customerSearch.trim()) {
                        e.preventDefault();
                        if (customersResponse) {
                          const customers = (() => {
                            if (Array.isArray(customersResponse.results)) return customersResponse.results;
                            if (Array.isArray(customersResponse.data)) return customersResponse.data;
                            if (Array.isArray(customersResponse)) return customersResponse;
                            return [];
                          })();
                          if (customers.length > 0 && customerSearchSelectedIndex >= 0 && customerSearchSelectedIndex < customers.length) {
                            // Select highlighted customer
                            const customer = customers[customerSearchSelectedIndex];
                            setSelectedCustomer(customer);
                            setCustomerSearch('');
                            setCustomerSearchSelectedIndex(-1);
                            updateCartMutation.mutate({ customer: customer.id });
                          } else if (customerSearchSelectedIndex === customers.length || customers.length === 0) {
                            // Create new customer
                            setNewCustomerName(customerSearch.trim());
                            setShowCreateCustomerModal(true);
                            setCustomerSearchSelectedIndex(-1);
                          }
                        }
                      } else if (e.key === 'ArrowDown') {
                        e.preventDefault();
                        if (customersResponse) {
                          const customers = (() => {
                            if (Array.isArray(customersResponse.results)) return customersResponse.results;
                            if (Array.isArray(customersResponse.data)) return customersResponse.data;
                            if (Array.isArray(customersResponse)) return customersResponse;
                            return [];
                          })();
                          const maxIndex = customerSearch.trim() ? customers.length : Math.max(0, customers.length - 1);
                          setCustomerSearchSelectedIndex(prev => prev < maxIndex ? prev + 1 : prev);
                        }
                      } else if (e.key === 'ArrowUp') {
                        e.preventDefault();
                        setCustomerSearchSelectedIndex(prev => prev > 0 ? prev - 1 : -1);
                      } else if (e.key === 'Escape') {
                        setCustomerSearchSelectedIndex(-1);
                        setCustomerSearch('');
                      }
                    }}
                    className={`w-full h-11 text-sm font-medium border-2 rounded-lg transition-all ${selectedCustomer && !customerSearch
                      ? 'pl-[185px] sm:pl-[270px]'
                      : ''
                      }`}
                  />
                  {(customerDropdownOpen || customerSearch.trim().length > 0) && customersResponse && (() => {
                    const customers = (() => {
                      if (Array.isArray(customersResponse.results)) return customersResponse.results;
                      if (Array.isArray(customersResponse.data)) return customersResponse.data;
                      if (Array.isArray(customersResponse)) return customersResponse;
                      return [];
                    })();
                    if (customers.length > 0 || customerSearch.trim().length > 0) {
                      const createIndex = customers.length;
                      const isCreateSelected = customerSearchSelectedIndex === createIndex;
                      return (
                        <div className="absolute z-10 w-full mt-1 bg-white border border-gray-200 rounded-lg shadow-lg max-h-60 overflow-y-auto">
                          {customers.map((customer: any, index: number) => {
                            const isSelected = index === customerSearchSelectedIndex;
                            return (
                              <div
                                key={customer.id}
                                onClick={() => {
                                  setSelectedCustomer(customer);
                                  setCustomerSearch('');
                                  setCustomerSearchSelectedIndex(-1);
                                  updateCartMutation.mutate({ customer: customer.id });
                                }}
                                className={`w-full text-left px-4 py-2 border-b last:border-b-0 cursor-pointer ${isSelected ? 'bg-blue-100' : 'hover:bg-blue-50'
                                  }`}
                                onMouseEnter={() => setCustomerSearchSelectedIndex(index)}
                              >
                                <div className="flex items-center justify-between gap-2">
                                  <div className="font-medium text-gray-900 truncate">{customer.name}</div>
                                  {customer.customer_group_name && (
                                    <span className="px-1.5 py-0.5 bg-blue-100 text-blue-700 text-[10px] uppercase tracking-wider rounded font-bold shrink-0">
                                      {customer.customer_group_name}
                                    </span>
                                  )}
                                </div>
                                <div className="flex items-center justify-between gap-2 mt-0.5">
                                  <span className={`text-xs font-mono ${customer.phone ? 'text-gray-700 font-semibold' : 'text-amber-700'}`}>
                                    {customer.phone ? `📞 ${customer.phone}` : 'No mobile number'}
                                  </span>
                                  <button
                                    type="button"
                                    onMouseDown={(e) => {
                                      e.preventDefault();
                                      e.stopPropagation();
                                      setEditingPhoneCustomer(customer);
                                      setEditingPhoneValue(customer.phone || '');
                                    }}
                                    onClick={(e) => e.stopPropagation()}
                                    className="inline-flex items-center gap-1 px-2 py-0.5 rounded border border-blue-200 bg-white hover:bg-blue-50 text-blue-700 text-[11px] font-semibold shrink-0"
                                  >
                                    <Edit className="h-3 w-3" />
                                    {customer.phone ? 'Edit' : '+ Add Mobile'}
                                  </button>
                                </div>
                              </div>
                            );
                          })}
                          {customerSearch.trim().length > 0 && (
                            <button
                              onClick={() => {
                                setNewCustomerName(customerSearch.trim());
                                setShowCreateCustomerModal(true);
                                setCustomerSearchSelectedIndex(-1);
                              }}
                              className={`w-full text-left px-4 py-2.5 border-t border-dashed border-blue-200 flex items-center gap-2 text-blue-600 ${isCreateSelected ? 'bg-blue-100' : 'bg-blue-50/40 hover:bg-blue-50'
                                }`}
                              onMouseEnter={() => setCustomerSearchSelectedIndex(createIndex)}
                            >
                              <UserPlus className="h-4 w-4 shrink-0" />
                              <div className="text-sm">
                                <span className="font-semibold">+ Create New Customer</span>{' '}
                                <span className="text-gray-600">"{customerSearch.trim()}"</span>
                              </div>
                            </button>
                          )}
                        </div>
                      );
                    }
                    return null;
                  })()}
                </div>
              </div>

              {/* Invoice Type Selector */}
              <div>
                <label className="block text-sm font-semibold text-gray-700 mb-2.5">
                  <FileText className="h-4 w-4 inline mr-1.5" />
                  Invoice Type
                  {defaultStore?.shop_type === 'repair' && (
                    <span className="ml-2 text-xs text-blue-600 font-normal">
                      (Repair shop - use PENDING for repair invoices)
                    </span>
                  )}
                  {isWholesaleGroup && (
                    <span className="ml-2 text-xs text-orange-600 font-normal">
                      (Wholesale - PENDING or CREDIT only)
                    </span>
                  )}
                  {isWholesaleShop && !isWholesaleGroup && (
                    <span className="ml-2 text-xs text-orange-600 font-normal">
                      (Wholesale shop - PENDING or CREDIT only)
                    </span>
                  )}
                </label>
                <Select
                  value={(isWholesaleShop || isWholesaleGroup) && !['pending', 'credit'].includes(invoiceType) ? 'pending' : invoiceType}
                  onChange={(e) => {
                    if (isCartLocked) return;
                    const newType = e.target.value as 'cash' | 'upi' | 'pending' | 'mixed' | 'credit';
                    setInvoiceType(newType);
                    // Clear split amounts when switching away from mixed
                    if (newType !== 'mixed') {
                      setCashAmount('');
                      setUpiAmount('');
                    }
                    updateCartMutation.mutate({ invoice_type: frontendToBackendInvoiceType(newType) });
                  }}
                  className="w-full h-11 text-sm font-semibold py-2.5 px-3 border-2 rounded-lg hover:border-gray-400 cursor-pointer transition-all"
                  disabled={isCartLocked}
                >
                  {!(isWholesaleShop || isWholesaleGroup) && (
                    <>
                      <option value="cash">CASH</option>
                      <option value="upi">UPI</option>
                      <option value="mixed">CASH + UPI</option>
                    </>
                  )}
                  <option value="credit">CREDIT</option>
                  <option value="pending">PENDING</option>
                </Select>

                <div className="mt-3">
                  <label className="block text-sm font-semibold text-gray-700 mb-1.5 flex items-center gap-2">
                    Invoice Date
                    {isCustomInvoiceDate && (
                      <span className="inline-flex items-center px-2 py-0.5 rounded text-xs font-medium bg-amber-100 text-amber-800 border border-amber-300">
                        Custom date
                      </span>
                    )}
                  </label>
                  <Input
                    type="date"
                    value={invoiceDate}
                    onChange={(e) => setInvoiceDate(e.target.value)}
                    className={`w-full h-11 text-sm font-medium border-2 rounded-lg ${isCustomInvoiceDate ? 'border-amber-400 bg-amber-50/50' : ''}`}
                    disabled={isCartLocked}
                  />
                  <p className="mt-1 text-xs text-gray-500">
                    {isCustomInvoiceDate
                      ? 'Invoice will be created with the selected date above.'
                      : 'Time stays current; only the invoice date changes.'}
                  </p>
                </div>

                {defaultStore?.shop_type === 'repair' && (
                  <div className="mt-3 bg-blue-50 border border-blue-200 rounded-lg p-4 space-y-3">
                    <div className="flex items-center gap-2 mb-3">
                      <Wrench className="h-4 w-4 text-blue-600" />
                      <span className="text-sm font-semibold text-blue-900">Repair Information</span>
                    </div>

                    {/* Contact Number */}
                    <div>
                      <label className="block text-xs font-semibold text-gray-700 mb-1.5">
                        <Phone className="h-3.5 w-3.5 inline mr-1" />
                        Contact Number <span className="text-red-500">*</span>
                      </label>
                      <Input
                        type="tel"
                        placeholder="Enter contact number"
                        value={repairContactNo}
                        onChange={(e) => setRepairContactNo(e.target.value)}
                        className="w-full text-sm"
                        disabled={isCartLocked}
                      />
                    </div>

                    {/* Model Name */}
                    <div>
                      <label className="block text-xs font-semibold text-gray-700 mb-1.5">
                        <Package className="h-3.5 w-3.5 inline mr-1" />
                        Model Name <span className="text-red-500">*</span>
                      </label>
                      <Input
                        type="text"
                        placeholder="Enter device model name"
                        value={repairModelName}
                        onChange={(e) => setRepairModelName(e.target.value)}
                        className="w-full text-sm"
                        disabled={isCartLocked}
                      />
                    </div>

                    {/* Booking Amount */}
                    <div>
                      <label className="block text-xs font-semibold text-gray-700 mb-1.5">
                        <DollarSign className="h-3.5 w-3.5 inline mr-1" />
                        Booking Amount
                      </label>
                      <Input
                        type="number"
                        step="0.01"
                        min="0"
                        placeholder="0.00"
                        value={repairBookingAmount}
                        onChange={(e) => setRepairBookingAmount(e.target.value)}
                        className="w-full text-sm"
                        disabled={isCartLocked}
                      />
                      <p className="text-xs text-gray-500 mt-1">Optional: Enter the booking amount received</p>
                    </div>
                  </div>
                )}
                {/* Split Payment Inputs for Mixed Type */}
                {invoiceType === 'mixed' && (
                  <div className="mt-3 space-y-2 bg-blue-50 border border-blue-200 rounded-lg p-3">
                    <div className="flex items-center gap-2 text-xs font-semibold text-blue-900 mb-2">
                      <FileText className="h-3.5 w-3.5" />
                      Split Payment Amounts
                    </div>
                    <div className="grid grid-cols-2 gap-2">
                      <div>
                        <label className="block text-xs font-medium text-gray-700 mb-1">Cash Amount (₹)</label>
                        <Input
                          type="number"
                          step="0.01"
                          min="0"
                          placeholder="0.00"
                          value={cashAmount}
                          disabled={isCartLocked}
                          onChange={(e) => {
                            const value = e.target.value;
                            setCashAmount(value);
                            // Auto-calculate UPI amount if total is known
                            if (cart?.data && value) {
                              const total = Math.abs(calculateTotal());
                              const cash = parseFloat(value) || 0;
                              const remaining = Math.max(0, total - cash);
                              // Keep number inputs valid: no comma separators in controlled value.
                              setUpiAmount(formatNumber(remaining, 2, false));
                            }
                          }}
                          className="w-full text-xs"
                        />
                      </div>
                      <div>
                        <label className="block text-xs font-medium text-gray-700 mb-1">UPI Amount (₹)</label>
                        <Input
                          type="number"
                          step="0.01"
                          min="0"
                          placeholder="0.00"
                          value={upiAmount}
                          disabled={isCartLocked}
                          onChange={(e) => {
                            const value = e.target.value;
                            setUpiAmount(value);
                            // Auto-calculate Cash amount if total is known
                            if (cart?.data && value) {
                              const total = Math.abs(calculateTotal());
                              const upi = parseFloat(value) || 0;
                              const remaining = Math.max(0, total - upi);
                              // Keep number inputs valid: no comma separators in controlled value.
                              setCashAmount(formatNumber(remaining, 2, false));
                            }
                          }}
                          className="w-full text-xs"
                        />
                      </div>
                    </div>
                    {cart?.data && (
                      <div className="flex justify-between items-center text-xs mt-2 border-t pt-2">
                        <div className="text-gray-600">
                          Total Qty: <span className="font-semibold text-gray-900">{calculateTotalQuantity()}</span>
                        </div>
                        {cashAmount && upiAmount && (
                          <div>
                            <span className="text-gray-600">Total: </span>
                            <span className={`font-semibold ${formatNumber(parseFloat(cashAmount) + parseFloat(upiAmount)) === formatNumber(calculateTotal()) ? 'text-green-600' : 'text-red-600'}`}>
                              {showPurchasePrice ? `₹${formatNumber(scaleForEmergencyMask(parseFloat(cashAmount) + parseFloat(upiAmount)))}` : '•••'}
                            </span>
                            <span className="text-gray-600"> / Invoice Total: {showPurchasePrice ? `₹${formatNumber(scaleForEmergencyMask(calculateTotal()))}` : '•••'}</span>
                          </div>
                        )}
                      </div>
                    )}
                  </div>
                )}
              </div>
            </div>
          </div>

          {/* Product Search Field */}
          <div className="bg-white rounded-2xl shadow p-3 sm:p-4">
            <div>
              {isCartLocked && (
                <div className="flex items-center space-x-2 text-xs mb-2 text-amber-600">
                  <Lock className="h-4 w-4" />
                  <span>Cart is locked. Open a new cart from the tabs above to add items.</span>
                </div>
              )}
              {isSearchTyped && !showScanner && !isCartLocked && (
                <div className="flex items-center space-x-2 text-xs mb-2 text-amber-600">
                  <AlertTriangle className="h-4 w-4" />
                  <span>KINDLY USE BARCODE OR USE CORRECT SKU</span>
                </div>
              )}
              <div className="relative">
                <input
                  ref={barcodeInputRef}
                  type="text"
                  placeholder={isCartLocked ? 'Cart locked — open a new cart to add items' : 'Search products by name, SKU, or scan QR code...'}
                  value={barcodeInput}
                  disabled={isCartLocked}
                  autoComplete="off"
                  onChange={(e) => {
                    const newValue = e.target.value;
                    const trimmedValue = newValue.trim();

                    // Don't clear input in onChange - let physical scanners finish typing
                    // We'll check and clear in onKeyDown after Enter is pressed

                    // Close camera scanner if user starts typing/searching
                    if (showScanner) {
                      setShowScanner(false);
                    }

                    setBarcodeInput(newValue);
                    setIsSearchTyped(trimmedValue.length > 0);
                    setProductSearchSelectedIndex(-1); // Reset selection when typing
                    // Clear sold status when user types
                    if (searchedBarcodeStatus) {
                      setSearchedBarcodeStatus(null);
                    }
                  }}
                  onInput={(e) => {
                    // Handle physical barcode scanner input
                    // Physical scanners often send data very fast, this ensures we capture it
                    // Always update from DOM to ensure we have the latest value
                    const target = e.target as HTMLInputElement;
                    const currentValue = target.value;
                    // Update state if different to ensure React state is in sync
                    if (currentValue !== barcodeInput) {
                      setBarcodeInput(currentValue);
                      setIsSearchTyped(currentValue.trim().length > 0);
                    }
                  }}
                  onKeyDown={async (e) => {
                    if (e.key === 'Enter') {
                      e.preventDefault();
                      e.stopPropagation();

                      // CRITICAL: Get value directly from DOM element, not from state
                      // Physical scanners type faster than React state updates, so we must read from DOM
                      const inputElement = e.currentTarget as HTMLInputElement;
                      const rawInput = inputElement.value || '';
                      const barcodeToScan = looksLikeBarcode(rawInput)
                        ? sanitizeScannedBarcode(rawInput)
                        : rawInput.trim();

                      // If barcode is empty, don't process
                      if (!barcodeToScan) {
                        return;
                      }

                      // UI-LEVEL CHECK: If the barcode is already in cart, clear and show message
                      if (cart?.data?.items && Array.isArray(cart.data.items)) {
                        for (const item of cart.data.items) {
                          const scannedBarcodes = item.scanned_barcodes || [];
                          if (scannedBarcodes.some((bc: string) => bc && typeof bc === 'string' && bc.trim() === barcodeToScan)) {
                            // Barcode already in cart - clear input and show message
                            setBarcodeInput('');
                            setIsSearchTyped(false);
                            setProductSearchSelectedIndex(-1);
                            setBarcodeStatus('success');
                            setBarcodeMessage('Item already in cart');
                            setTimeout(() => {
                              setBarcodeStatus('idle');
                              setBarcodeMessage('');
                            }, 1500);
                            return; // Don't proceed with scanning
                          }
                        }
                      }

                      // Check if custom option is selected
                      const searchLower = debouncedBarcodeInput.trim().toLowerCase();
                      const showCustomOption = searchLower === 'other' || searchLower === 'custom' || searchLower.startsWith('other ') || searchLower.startsWith('custom ');

                      if (productSearchSelectedIndex === 0 && showCustomOption) {
                        e.preventDefault();
                        handleOpenCustomProductModal();
                        return;
                      }

                      // If a product is selected in dropdown, select it instead of scanning
                      if (productSearchSelectedIndex >= 0 && products) {
                        const productList = (() => {
                          if (Array.isArray(products?.results)) return products.results;
                          if (Array.isArray(products?.data)) return products.data;
                          if (Array.isArray(products)) return products;
                          return [];
                        })();
                        // Adjust index if custom option is shown
                        const actualIndex = showCustomOption ? productSearchSelectedIndex - 1 : productSearchSelectedIndex;
                        if (productList[actualIndex]) {
                          // Select the highlighted product
                          const product = productList[actualIndex];
                          const searchValue = barcodeToScan;

                          // Handle product selection (same logic as button onClick)
                          const handleProductSelect = async () => {
                            if (getStockInfo(product).isOutOfStock) {
                              const errorMsg = `Product "${product.name}" is not in stock. The purchase order may not be finalized yet, or the product has not been purchased.`;
                              setBarcodeStatus('error');
                              setBarcodeMessage(errorMsg);
                              setTimeout(() => {
                                setBarcodeStatus('idle');
                                setBarcodeMessage('');
                              }, 5000);
                              return;
                            }

                            if (searchValue && searchValue.length >= 3) {
                              // UI-LEVEL CHECK: Check if barcode is already in cart BEFORE API call
                              if (cart?.data?.items && Array.isArray(cart.data.items)) {
                                for (const item of cart.data.items) {
                                  const scannedBarcodes = item.scanned_barcodes || [];
                                  if (scannedBarcodes.some((bc: string) => bc && typeof bc === 'string' && bc.trim() === searchValue)) {
                                    // Barcode already in cart - show message and return
                                    setBarcodeInput('');
                                    setProductSearchSelectedIndex(-1);
                                    setBarcodeStatus('success');
                                    setBarcodeMessage('Item already in cart');
                                    setTimeout(() => {
                                      setBarcodeStatus('idle');
                                      setBarcodeMessage('');
                                    }, 1500);
                                    return;
                                  }
                                }
                              }

                              try {
                                // Use barcode_only=true to only search in Barcode table, not Product SKU
                                const barcodeCheck = await productsApi.byBarcodePos(searchValue, true);
                                if (barcodeCheck.data) {
                                  if (barcodeCheck.data.barcode_available === false) {
                                    const errorMsg = barcodeCheck.data.sold_invoice
                                      ? `This item (SKU: ${barcodeCheck.data.matched_barcode || searchValue}) has already been sold and is assigned to invoice ${barcodeCheck.data.sold_invoice}. It is not available in inventory.`
                                      : `This item (SKU: ${barcodeCheck.data.matched_barcode || searchValue}) has already been sold and is not available in inventory.`;
                                    setBarcodeStatus('error');
                                    setBarcodeMessage(errorMsg);
                                    setTimeout(() => {
                                      setBarcodeStatus('idle');
                                      setBarcodeMessage('');
                                    }, 5000);
                                    return;
                                  }
                                  addItemMutation.mutate({
                                    product: product.id,
                                    quantity: 1,
                                    unit_price: 0, // Price must be entered manually
                                    barcode: barcodeCheck.data.matched_barcode || searchValue,
                                  });
                                  setBarcodeInput('');
                                  setProductSearchSelectedIndex(-1);
                                  return;
                                }
                              } catch (error: any) {
                                if (error?.response?.data?.barcode_available === false ||
                                  error?.message?.includes('already been sold')) {
                                  const errorMsg = error?.response?.data?.sold_invoice
                                    ? `This item (SKU: ${searchValue}) has already been sold and is assigned to invoice ${error.response.data.sold_invoice}. It is not available in inventory.`
                                    : `This item (SKU: ${searchValue}) has already been sold and is not available in inventory.`;
                                  setBarcodeStatus('error');
                                  setBarcodeMessage(errorMsg);
                                  setTimeout(() => {
                                    setBarcodeStatus('idle');
                                    setBarcodeMessage('');
                                  }, 5000);
                                  return;
                                }
                              }
                            }
                            // Default: add product without barcode (backend will pick available one)
                            addItemMutation.mutate({
                              product: product.id,
                              quantity: 1,
                              unit_price: 0, // Price must be entered manually
                            });
                            setBarcodeInput('');
                            setProductSearchSelectedIndex(-1);
                          };

                          handleProductSelect();
                          return; // Don't proceed with handleBarcodeScan
                        }
                      }
                      // Queue Implementation for rapid scanning
                      // Split input by newlines or pipes (common descriptors) in case multiple scans were pasted or buffered
                      const barcodes = parseBarcodesFromInput(inputElement.value || '');

                      if (barcodes.length > 0) {
                        addToQueue(barcodes);
                        setBarcodeInput('');
                        setIsSearchTyped(false);
                        setProductSearchSelectedIndex(-1);
                        // Immediately refocus after adding to queue - only if not editing a price
                        if (!isEditingPrice && !isTypingInPriceInput.current) {
                          const activeElement = document.activeElement;
                          const isPriceFocused = activeElement && activeElement.classList.contains('price-input');
                          if (!isPriceFocused) {
                            barcodeInputRef.current?.focus({ preventScroll: true });
                          }
                        }
                      }
                    } else if (e.key === 'ArrowDown') {
                      e.preventDefault();
                      const searchLower = debouncedBarcodeInput.trim().toLowerCase();
                      const showCustomOption = searchLower === 'other' || searchLower === 'custom' || searchLower.startsWith('other ') || searchLower.startsWith('custom ');

                      if (products && !searchedBarcodeStatus?.isUnavailable) {
                        const productList = (() => {
                          if (Array.isArray(products?.results)) return products.results;
                          if (Array.isArray(products?.data)) return products.data;
                          if (Array.isArray(products)) return products;
                          return [];
                        })();

                        // If custom option is shown and we're at -1, go to 0 (custom option)
                        if (showCustomOption && productSearchSelectedIndex === -1) {
                          setProductSearchSelectedIndex(0);
                          return;
                        }

                        if (productList.length > 0) {
                          // Find next available (in-stock) product
                          const findNextAvailable = (startIndex: number) => {
                            const start = showCustomOption ? Math.max(0, startIndex) : startIndex;
                            for (let i = start + 1; i < (showCustomOption ? productList.length + 1 : productList.length); i++) {
                              if (showCustomOption && i === 0) return 0; // Custom option
                              const p = productList[showCustomOption ? i - 1 : i];
                              const isAvailable = !getStockInfo(p).isOutOfStock;
                              if (isAvailable) return showCustomOption ? i : i;
                            }
                            return startIndex; // Stay on current if no available products found
                          };
                          setProductSearchSelectedIndex(prev => findNextAvailable(prev));
                        } else if (showCustomOption && productSearchSelectedIndex === -1) {
                          setProductSearchSelectedIndex(0);
                        }
                      } else if (showCustomOption && productSearchSelectedIndex === -1) {
                        setProductSearchSelectedIndex(0);
                      }
                    } else if (e.key === 'ArrowUp') {
                      e.preventDefault();
                      const searchLower = debouncedBarcodeInput.trim().toLowerCase();
                      const showCustomOption = searchLower === 'other' || searchLower === 'custom' || searchLower.startsWith('other ') || searchLower.startsWith('custom ');

                      if (products && !searchedBarcodeStatus?.isUnavailable) {
                        const productList = (() => {
                          if (Array.isArray(products?.results)) return products.results;
                          if (Array.isArray(products?.data)) return products.data;
                          if (Array.isArray(products)) return products;
                          return [];
                        })();

                        // If at custom option (index 0), go to -1
                        if (showCustomOption && productSearchSelectedIndex === 0) {
                          setProductSearchSelectedIndex(-1);
                          return;
                        }

                        // Find previous available (in-stock) product
                        const findPrevAvailable = (startIndex: number) => {
                          const start = showCustomOption ? Math.max(1, startIndex) : startIndex;
                          for (let i = start - 1; i >= (showCustomOption ? 0 : -1); i--) {
                            if (showCustomOption && i === 0) return 0; // Custom option
                            if (i < 0) return -1;
                            const p = productList[showCustomOption ? i - 1 : i];
                            const isAvailable = !getStockInfo(p).isOutOfStock;
                            if (isAvailable) return showCustomOption ? i : i;
                          }
                          return showCustomOption ? 0 : -1; // Go to custom option or -1
                        };
                        setProductSearchSelectedIndex(prev => findPrevAvailable(prev));
                      } else {
                        const searchLower = debouncedBarcodeInput.trim().toLowerCase();
                        const showCustomOption = searchLower === 'other' || searchLower === 'custom' || searchLower.startsWith('other ') || searchLower.startsWith('custom ');
                        if (showCustomOption && productSearchSelectedIndex > 0) {
                          setProductSearchSelectedIndex(prev => prev - 1);
                        } else if (showCustomOption && productSearchSelectedIndex === 0) {
                          setProductSearchSelectedIndex(-1);
                        } else {
                          setProductSearchSelectedIndex(prev => prev > 0 ? prev - 1 : -1);
                        }
                      }
                    } else if (e.key === 'Escape') {
                      setProductSearchSelectedIndex(-1);
                      setBarcodeInput('');
                    } else if (e.key === 'Enter' && productSearchSelectedIndex === 0) {
                      // Handle Enter key on custom option
                      const searchLower = debouncedBarcodeInput.trim().toLowerCase();
                      const showCustomOption = searchLower === 'other' || searchLower === 'custom' || searchLower.startsWith('other ') || searchLower.startsWith('custom ');
                      if (showCustomOption) {
                        e.preventDefault();
                        handleOpenCustomProductModal();
                      }
                    }
                  }}
                  className={`block w-full pl-10 pr-28 py-2.5 border rounded-lg shadow-sm focus:outline-none focus:ring-2 focus:ring-blue-500 focus:border-blue-500 transition-colors ${isCartLocked ? 'opacity-60 cursor-not-allowed bg-gray-50' : ''} ${barcodeStatus === 'error'
                    ? 'border-red-500 focus:border-red-500 focus:ring-red-500'
                    : barcodeStatus === 'success'
                      ? 'border-green-500 focus:border-green-500 focus:ring-green-500'
                      : 'border-gray-300'
                    }`}
                />
                <div className="absolute left-3 top-1/2 -translate-y-1/2 z-10 pointer-events-none">
                  <Search className="h-5 w-5 text-gray-400" />
                </div>
                <div className="absolute right-2 top-1/2 -translate-y-1/2 z-10 flex gap-1">
                  <Button
                    onClick={() => setStrictBarcodeMode(!strictBarcodeMode)}
                    variant="outline"
                    size="sm"
                    className={`whitespace-nowrap transition-all ${strictBarcodeMode
                      ? '!bg-blue-600 !text-white !border-blue-600 hover:!bg-blue-700 hover:!border-blue-700'
                      : '!bg-white !text-gray-600 !border-gray-300 hover:!bg-gray-50'
                      }`}
                    title={strictBarcodeMode ? "Strict barcode matching (ON)" : "Flexible search (OFF)"}
                  >
                    <Barcode className="h-4 w-4" />
                  </Button>
                  <Button
                    onClick={() => setShowScanner(true)}
                    variant="outline"
                    size="sm"
                    className="whitespace-nowrap"
                    title="Open camera scanner"
                  >
                    <Camera className="h-4 w-4" />
                  </Button>
                  <Button
                    onClick={() => {
                      setShowBulkModal(true);
                      setBulkCheckResult(null);
                      setBulkInput('');
                    }}
                    variant="outline"
                    size="sm"
                    className="whitespace-nowrap"
                    title="Bulk add barcodes to cart"
                    disabled={!cartId || isCartLocked}
                  >
                    <ListOrdered className="h-4 w-4" />
                  </Button>
                </div>
                {/* Queue Display */}
                {scanQueue.length > 0 && (
                  <div className="absolute z-50 w-full mb-1 bottom-full bg-white border border-gray-200 rounded-lg shadow-xl max-h-40 overflow-y-auto mb-2">
                    <div className="p-2 border-b border-gray-100 bg-gray-50 flex justify-between items-center sticky top-0 z-10">
                      <h4 className="text-xs font-semibold text-gray-500 uppercase tracking-wider">Scanning Queue</h4>
                      <button onClick={() => setScanQueue([])} className="text-xs text-blue-600 hover:text-blue-800">Clear</button>
                    </div>
                    <div className="divide-y divide-gray-100">
                      {[...scanQueue].reverse().map(item => (
                        <div key={item.id} className="p-2 flex items-center justify-between text-sm hover:bg-gray-50">
                          <div className="flex items-center gap-3">
                            {item.status === 'pending' && <span className="w-2 h-2 rounded-full bg-gray-400 animate-pulse"></span>}
                            {item.status === 'processing' && <Sparkles className="h-4 w-4 text-blue-500 animate-spin" />}
                            {item.status === 'success' && <CheckCircle className="h-4 w-4 text-green-500" />}
                            {item.status === 'error' && <XCircle className="h-4 w-4 text-red-500" />}
                            <div className="flex flex-col">
                              <span className={`font-mono font-medium ${item.status === 'success' ? 'text-gray-900' : 'text-gray-600'}`}>
                                {item.code}
                              </span>
                              {item.message && (
                                <span className={`text-xs ${item.status === 'error' ? 'text-red-500' :
                                  item.status === 'success' ? 'text-green-600' : 'text-gray-400'
                                  }`}>
                                  {item.message}
                                </span>
                              )}
                            </div>
                          </div>
                        </div>
                      ))}
                    </div>
                  </div>
                )}

                {/* Search Results Dropdown */}
                {(() => {
                  if (!barcodeInput.trim()) return null;

                  // Show status message if searched barcode is unavailable
                  if (searchedBarcodeStatus?.isUnavailable) {
                    const tag = searchedBarcodeStatus.tag || 'unknown';
                    // Different styling based on tag
                    const getTagStyles = (tag: string) => {
                      switch (tag) {
                        case 'sold':
                          return {
                            border: 'border-red-200',
                            bg: 'bg-red-50',
                            iconColor: 'text-red-600',
                            titleColor: 'text-red-900',
                            textColor: 'text-red-700'
                          };
                        case 'returned':
                          return {
                            border: 'border-blue-200',
                            bg: 'bg-blue-50',
                            iconColor: 'text-blue-600',
                            titleColor: 'text-blue-900',
                            textColor: 'text-blue-700'
                          };
                        case 'unknown':
                          return {
                            border: 'border-yellow-200',
                            bg: 'bg-yellow-50',
                            iconColor: 'text-yellow-600',
                            titleColor: 'text-yellow-900',
                            textColor: 'text-yellow-700'
                          };
                        case 'defective':
                          return {
                            border: 'border-orange-200',
                            bg: 'bg-orange-50',
                            iconColor: 'text-orange-600',
                            titleColor: 'text-orange-900',
                            textColor: 'text-orange-700'
                          };
                        default:
                          return {
                            border: 'border-gray-200',
                            bg: 'bg-gray-50',
                            iconColor: 'text-gray-600',
                            titleColor: 'text-gray-900',
                            textColor: 'text-gray-700'
                          };
                      }
                    };

                    const styles = getTagStyles(tag);
                    const getTagTitle = (tag: string) => {
                      switch (tag) {
                        case 'sold': return 'Item Sold';
                        case 'returned': return 'Item Returned';
                        case 'unknown': return 'Item Under Processing';
                        case 'defective': return 'Item Defective';
                        default: return 'Item Not Available';
                      }
                    };

                    return (
                      <div className={`absolute top-full left-0 mt-2 border ${styles.border} rounded-lg ${styles.bg} shadow-xl z-20 w-full`}>
                        <div className="px-4 py-4">
                          <div className="flex items-start gap-3">
                            <XCircle className={`h-5 w-5 ${styles.iconColor} flex-shrink-0 mt-0.5`} />
                            <div className="flex-1">
                              <p className={`text-sm font-medium ${styles.titleColor}`}>{getTagTitle(tag)}</p>
                              <p className={`text-xs ${styles.textColor} mt-1`}>{searchedBarcodeStatus.message}</p>
                              {(searchedBarcodeStatus.short_code || searchedBarcodeStatus.barcode) && (
                                <p className={`text-xs ${styles.textColor} mt-1 opacity-75`}>
                                  SKU: {searchedBarcodeStatus.short_code || searchedBarcodeStatus.barcode}
                                </p>
                              )}
                            </div>
                          </div>
                        </div>
                      </div>
                    );
                  }

                  // Include barcode-check product if available and not unavailable
                  const barcodeCheckProduct = _barcodeCheck?.product && !_barcodeCheck?.isUnavailable
                    ? _barcodeCheck.product
                    : null;

                  if (!products && !barcodeCheckProduct) return null;

                  const productList = (() => {
                    const list: any[] = [];

                    // First, add barcode-check product if available (highest priority)
                    if (barcodeCheckProduct) {
                      list.push(barcodeCheckProduct);
                    }

                    // Then add products from search results
                    if (products) {
                      if (Array.isArray(products?.results)) {
                        // Filter out duplicate if barcode-check product is already in results
                        const existingIds = new Set(list.map(p => p.id));
                        list.push(...products.results.filter((p: any) => !existingIds.has(p.id)));
                      } else if (Array.isArray(products?.data)) {
                        const existingIds = new Set(list.map(p => p.id));
                        list.push(...products.data.filter((p: any) => !existingIds.has(p.id)));
                      } else if (Array.isArray(products)) {
                        const existingIds = new Set(list.map(p => p.id));
                        list.push(...products.filter((p: any) => !existingIds.has(p.id)));
                      }
                    }

                    return list;
                  })();

                  // Check if search input matches "other" or "custom" to show custom product option
                  const searchLower = debouncedBarcodeInput.trim().toLowerCase();
                  const showCustomOption = searchLower === 'other' || searchLower === 'custom' || searchLower.startsWith('other ') || searchLower.startsWith('custom ');

                  if (productList.length === 0 && !showCustomOption) {
                    return (
                      <div className="absolute top-full left-0 mt-2 border border-gray-200 rounded-lg bg-white shadow-xl z-20 w-full">
                        <div className="px-4 py-6 text-center text-sm text-gray-500">
                          No products found
                        </div>
                      </div>
                    );
                  }

                  return (
                    <div className="absolute top-full left-0 mt-2 border border-gray-200 rounded-lg bg-white shadow-xl z-20 w-full overflow-hidden">
                      <div className="max-h-64 overflow-y-auto">
                        {/* Custom Product Option */}
                        {showCustomOption && (
                          <button
                            onClick={handleOpenCustomProductModal}
                            className={`w-full text-left px-4 py-3 transition-colors border-b border-gray-100 group ${productSearchSelectedIndex === 0
                              ? 'bg-blue-100 hover:bg-blue-100'
                              : 'hover:bg-blue-50 active:bg-blue-100'
                              }`}
                            onMouseEnter={() => {
                              setProductSearchSelectedIndex(0);
                            }}
                          >
                            <div className="flex items-center justify-between">
                              <div className="flex-1 min-w-0">
                                <div className="font-medium text-gray-900 group-hover:text-blue-900 flex items-center gap-2">
                                  <Package className="h-4 w-4 text-blue-600" />
                                  Add Custom Product (Other)
                                </div>
                                <div className="text-xs text-gray-500 mt-1">
                                  Enter a product name that's not in inventory
                                </div>
                              </div>
                            </div>
                          </button>
                        )}
                        {productList.map((product: any, index: number) => {
                          // Adjust index for custom option
                          const adjustedIndex = showCustomOption ? index + 1 : index;
                          const isSelected = adjustedIndex === productSearchSelectedIndex;
                          const isOutOfStock = getStockInfo(product).isOutOfStock;

                          return (
                            <button
                              key={product.id}
                              onClick={async () => {
                                // Check stock availability before adding
                                if (isOutOfStock) {
                                  const errorMsg = `Product "${product.name}" is not in stock. The purchase order may not be finalized yet, or the product has not been purchased.`;
                                  setBarcodeStatus('error');
                                  setBarcodeMessage(errorMsg);
                                  setTimeout(() => {
                                    setBarcodeStatus('idle');
                                    setBarcodeMessage('');
                                  }, 5000);
                                  return; // Don't add to cart
                                }

                                const searchValue = barcodeInput.trim();

                                // If search input looks like a barcode/SKU (not just product name), check if it's sold
                                if (searchValue && searchValue.length >= 3) {
                                  // UI-LEVEL CHECK: Check if barcode is already in cart BEFORE API call
                                  if (cart?.data?.items && Array.isArray(cart.data.items)) {
                                    for (const item of cart.data.items) {
                                      const scannedBarcodes = item.scanned_barcodes || [];
                                      if (scannedBarcodes.some((bc: string) => bc && typeof bc === 'string' && bc.trim() === searchValue)) {
                                        // Barcode already in cart - show message and return
                                        setBarcodeInput('');
                                        setProductSearchSelectedIndex(-1);
                                        setBarcodeStatus('success');
                                        setBarcodeMessage('Item already in cart');
                                        setTimeout(() => {
                                          setBarcodeStatus('idle');
                                          setBarcodeMessage('');
                                        }, 1500);
                                        return; // Don't add to cart
                                      }
                                    }
                                  }

                                  try {
                                    // Try to check if it's a barcode that's sold
                                    // Use barcode_only=true to only search in Barcode table, not Product SKU
                                    const barcodeCheck = await productsApi.byBarcodePos(searchValue, true);
                                    if (barcodeCheck.data) {
                                      // If it's a barcode and it's sold, show error and prevent adding
                                      if (barcodeCheck.data.barcode_available === false) {
                                        const errorMsg = barcodeCheck.data.sold_invoice
                                          ? `This item (SKU: ${barcodeCheck.data.matched_barcode || searchValue}) has already been sold and is assigned to invoice ${barcodeCheck.data.sold_invoice}. It is not available in inventory.`
                                          : `This item (SKU: ${barcodeCheck.data.matched_barcode || searchValue}) has already been sold and is not available in inventory.`;
                                        setBarcodeStatus('error');
                                        setBarcodeMessage(errorMsg);
                                        setTimeout(() => {
                                          setBarcodeStatus('idle');
                                          setBarcodeMessage('');
                                        }, 5000);
                                        return; // Don't add to cart
                                      }
                                      // If barcode is available, use it
                                      addItemMutation.mutate({
                                        product: product.id,
                                        quantity: 1,
                                        unit_price: 0, // Price must be entered manually
                                        barcode: barcodeCheck.data.matched_barcode || searchValue,
                                      });
                                      setBarcodeInput('');
                                      return;
                                    }
                                  } catch (error: any) {
                                    // If barcode check fails (404), it's not a barcode, proceed with name search
                                    // But if it's a sold error, show it
                                    if (error?.response?.data?.barcode_available === false ||
                                      error?.message?.includes('already been sold')) {
                                      const errorMsg = error?.response?.data?.sold_invoice
                                        ? `This item (SKU: ${searchValue}) has already been sold and is assigned to invoice ${error.response.data.sold_invoice}. It is not available in inventory.`
                                        : `This item (SKU: ${searchValue}) has already been sold and is not available in inventory.`;
                                      setBarcodeStatus('error');
                                      setBarcodeMessage(errorMsg);
                                      setTimeout(() => {
                                        setBarcodeStatus('idle');
                                        setBarcodeMessage('');
                                      }, 5000);
                                      return; // Don't add to cart
                                    }
                                    // If it's a 404, it's not a barcode, continue with name search below
                                  }
                                }

                                // When clicking from search dropdown, it's a name search
                                // Don't check for barcode - let backend pick random available SKU
                                addItemMutation.mutate({
                                  product: product.id,
                                  quantity: 1,
                                  unit_price: 0, // Price must be entered manually
                                  // Don't pass barcode - backend will find available barcode automatically
                                });
                                setBarcodeInput('');
                                setProductSearchSelectedIndex(-1);
                              }}
                              className={`w-full text-left px-4 py-3 transition-colors border-b border-gray-100 last:border-b-0 group ${isOutOfStock
                                ? 'bg-gray-50 cursor-not-allowed opacity-60'
                                : isSelected
                                  ? 'bg-blue-100 hover:bg-blue-100'
                                  : 'hover:bg-blue-50 active:bg-blue-100'
                                }`}
                              onMouseEnter={() => !isOutOfStock && setProductSearchSelectedIndex(adjustedIndex)}
                              disabled={isOutOfStock}
                              title={isOutOfStock ? 'Product is out of stock or purchase not finalized' : undefined}
                            >
                              <div className="flex items-center justify-between">
                                <div className="flex-1 min-w-0">
                                  <div className={`font-medium truncate flex items-center gap-2 ${isOutOfStock
                                    ? 'text-gray-500'
                                    : 'text-gray-900 group-hover:text-blue-900'
                                    }`}>
                                    {isOutOfStock ? (
                                      product.name
                                    ) : (
                                      <ProductName name={product.name} className="truncate" />
                                    )}
                                    {isOutOfStock && (
                                      <AlertTriangle className="h-3.5 w-3.5 text-amber-500 flex-shrink-0" />
                                    )}
                                  </div>
                                  <div className="flex items-center gap-2 mt-1">
                                    <span className={`text-xs ${isOutOfStock ? 'text-gray-400' : 'text-gray-500'
                                      }`}>
                                      {product.brand_name ? `Brand: ${product.brand_name} • ` : ''}
                                      {(() => {
                                        // If product came from barcode-check query, use the matched_barcode
                                        if (product.matched_barcode) {
                                          return `Barcode: ${product.matched_barcode}`;
                                        }

                                        // Otherwise, show barcode that matches search input, or first available barcode
                                        const searchValue = barcodeInput.trim().toUpperCase();
                                        const barcodes = product.barcodes || [];

                                        // Try to find barcode that matches search input
                                        let displayBarcode = null;
                                        if (searchValue && barcodes.length > 0) {
                                          // First try to find by short_code match
                                          const matchingShortCode = barcodes.find((b: any) =>
                                            b.short_code &&
                                            (b.short_code.toUpperCase().includes(searchValue) ||
                                              searchValue.includes(b.short_code.toUpperCase()))
                                          );
                                          if (matchingShortCode) {
                                            displayBarcode = matchingShortCode.short_code || matchingShortCode.barcode;
                                          } else {
                                            // Try to find by full barcode match
                                            const matchingBarcode = barcodes.find((b: any) =>
                                              b.barcode && b.barcode.toUpperCase().includes(searchValue)
                                            );
                                            if (matchingBarcode) {
                                              displayBarcode = matchingBarcode.short_code || matchingBarcode.barcode;
                                            }
                                          }
                                        }

                                        // If no match found, show first available barcode's short_code or barcode
                                        if (!displayBarcode && barcodes.length > 0) {
                                          const firstBarcode = barcodes[0];
                                          displayBarcode = firstBarcode.short_code || firstBarcode.barcode;
                                        }

                                        return displayBarcode ? `Barcode: ${displayBarcode}` : (product.sku ? `SKU: ${product.sku}` : '');
                                      })()}
                                    </span>
                                    {isOutOfStock && (
                                      <span className="text-xs text-amber-600 font-medium">
                                        • Out of Stock
                                      </span>
                                    )}
                                  </div>
                                </div>
                                {isOutOfStock ? (
                                  <XCircle className="h-4 w-4 text-gray-400 flex-shrink-0 ml-3" />
                                ) : (
                                  <Plus className="h-4 w-4 text-gray-400 group-hover:text-blue-600 transition-colors flex-shrink-0 ml-3" />
                                )}
                              </div>
                            </button>
                          );
                        })}
                      </div>
                    </div>
                  );
                })()}
              </div>
              {barcodeMessage && (
                <div className={`flex items-center space-x-2 text-sm mt-2 ${barcodeStatus === 'success' ? 'text-green-600' : 'text-red-600'
                  }`}>
                  {barcodeStatus === 'success' ? (
                    <CheckCircle className="h-4 w-4" />
                  ) : (
                    <XCircle className="h-4 w-4" />
                  )}
                  <span>{barcodeMessage}</span>
                </div>
              )}
            </div>

          </div>

          <div className="bg-white rounded-2xl shadow-lg border border-gray-100 p-4 sm:p-6">
            <div className="flex items-center justify-between mb-4 sm:mb-6">
              <div className="flex items-center gap-2 flex-wrap">
                <h2 className="text-xl sm:text-2xl font-bold text-gray-900">Cart Items</h2>
                {isCartLocked && (
                  <span className="text-xs font-medium text-amber-700 bg-amber-50 px-2 py-1 rounded border border-amber-200">
                    Locked
                  </span>
                )}
              </div>
              <div className="flex items-center gap-2">
                {cartId && username && (
                  isCartLocked ? (
                    <Button
                      variant="outline"
                      size="sm"
                      onClick={() => lockCartMutation.mutate({ cartId, locked: false })}
                      disabled={lockCartMutation.isPending}
                      className="flex items-center gap-1.5 text-amber-600 border-amber-300 hover:bg-amber-50"
                      title="Unlock cart to edit"
                    >
                      <LockOpen className="h-4 w-4" />
                      <span className="hidden sm:inline">Unlock</span>
                    </Button>
                  ) : (
                    <Button
                      variant="outline"
                      size="sm"
                      onClick={() => lockCartMutation.mutate({ cartId, locked: true })}
                      disabled={lockCartMutation.isPending}
                      className="flex items-center gap-1.5 text-gray-600 border-gray-300 hover:bg-gray-50"
                      title="Lock cart (freeze edits; you can open a new cart)"
                    >
                      <Lock className="h-4 w-4" />
                      <span className="hidden sm:inline">Lock</span>
                    </Button>
                  )
                )}
                {/* Toggle: show/hide purchase price in cart items (on = blue, prices visible) */}
                <button
                  type="button"
                  onClick={() => setShowPurchasePrice((p) => !p)}
                  title={showPurchasePrice ? 'Hide prices' : 'Show prices'}
                  className={`flex items-center justify-center p-2 rounded-md border transition-colors ${showPurchasePrice
                    ? 'text-blue-600 border-blue-300 bg-blue-50 hover:bg-blue-100'
                    : 'text-gray-400 border-gray-300 bg-gray-50 hover:bg-gray-100'
                    }`}
                >
                  {showPurchasePrice ? <Eye className="h-4 w-4" /> : <EyeOff className="h-4 w-4" />}
                </button>
                <Button
                  variant="outline"
                  size="sm"
                  onClick={copyDraftSnapshotToClipboard}
                  disabled={!cart?.data?.items || !Array.isArray(cart.data.items) || cart.data.items.length === 0}
                  className="relative flex items-center gap-1.5 text-gray-700 border-gray-300 hover:bg-gray-50 shrink-0"
                  title={snapshotButtonTitle}
                >
                  <Camera className="h-4 w-4" />
                  <span className="sm:hidden">Snapshot</span>
                  <span className="hidden sm:inline">Cart Snapshot</span>
                  {snapshotButtonBadge && (
                    <span
                      className="absolute -top-1.5 -right-1.5 min-w-[1.35rem] h-[1.1rem] px-1 rounded-full bg-amber-500 text-white text-[10px] font-bold leading-none flex items-center justify-center tabular-nums"
                      aria-label={`Snapshot image ${snapshotButtonBadge}`}
                    >
                      {snapshotButtonBadge}
                    </span>
                  )}
                </Button>
                {!isCartLocked && ((cart?.data?.items && Array.isArray(cart.data.items) && cart.data.items.length > 0) || selectedCustomer) && (
                <Button
                  variant="outline"
                  size="sm"
                  onClick={() => {
                    const hasItems = cart?.data?.items && Array.isArray(cart.data.items) && cart.data.items.length > 0;
                    const hasCustomer = !!selectedCustomer;
                    let confirmMessage = 'Are you sure you want to clear ';
                    if (hasItems && hasCustomer) {
                      confirmMessage += 'all items and customer from this cart?';
                    } else if (hasItems) {
                      confirmMessage += 'all items from this cart?';
                    } else if (hasCustomer) {
                      confirmMessage += 'customer from this cart?';
                    }

                    if (window.confirm(confirmMessage)) {
                      clearAllItemsMutation.mutate();
                    }
                  }}
                  disabled={clearAllItemsMutation.isPending || deleteItemMutation.isPending}
                  className="flex items-center gap-1.5 text-red-600 border-red-300 hover:bg-red-50"
                >
                  <Trash2 className="h-4 w-4" />
                  <span className="hidden sm:inline">
                    {clearAllItemsMutation.isPending ? 'Clearing...' : 'Clear All'}
                  </span>
                </Button>
                )}
              </div>
            </div>
            {cart?.data?.items && Array.isArray(cart.data.items) && cart.data.items.length > 0 ? (
              <div className="space-y-3">
                <div className="hidden sm:grid sm:grid-cols-[3rem_minmax(0,1fr)_auto] sm:gap-3 px-3 text-[10px] font-semibold uppercase tracking-wide text-gray-400">
                  <span>Sr. No</span>
                  <span>Product</span>
                  <span className="text-right pr-28">Qty · Price · Total</span>
                </div>
                {cart.data.items.map((item: any, itemIndex: number) => {
                  // Use editingManualPrice if user is typing, otherwise use saved price
                  const editingPrice = editingManualPrice[item.id];
                  // Always use manual_unit_price (user-entered); no fallback to unit_price
                  const effectivePrice = editingPrice !== undefined && editingPrice !== ''
                    ? parseFloat(editingPrice) || 0
                    : (parseFloat(item.manual_unit_price) || 0);
                  const scannedBarcodes = item.scanned_barcodes || [];
                  const scannedBarcodesDisplay = item.scanned_barcodes_display || scannedBarcodes;
                  const hasBarcodes = scannedBarcodes.length > 0;
                  const isBarcodesExpanded = expandedBarcodes[item.id] || false;
                  const isReplExpanded = expandedReplacements[item.id] || false;
                  const itemReplLines = tradeInLines.filter(
                    (l) => l.cart_item_id === item.id || (l.cart_item_id == null && itemIndex === 0)
                  );
                  const itemReplCredit = posTradeInCreditTotal(itemReplLines);
                  const scanSummary = getCartLineScanSummary(item);
                  const lineTotal = effectivePrice * (parseInt(item.quantity || '0') || 0);
                  // Emergency mask: scale money shown on the row; inputs stay editable for checkout.
                  const maskActive = isEmergencyMaskActive();
                  const displayUnitPrice = scaleForEmergencyMask(effectivePrice);
                  const displayLineTotal = scaleForEmergencyMask(lineTotal);
                  const srNo = itemIndex + 1;
                  return (
                    <div key={item.id} className="bg-white border border-gray-300 rounded-lg p-3 shadow-sm hover:shadow-md transition-all">
                      {/* Mobile: Product name on top, then 2 rows for controls */}
                      {/* Desktop: Everything in one row */}
                      <div className="flex flex-col gap-3 sm:flex-row sm:items-center">
                        <div className="flex items-start gap-3 sm:contents">
                        <div
                          className="flex-shrink-0 w-9 h-9 rounded-md bg-gray-100 border border-gray-200 flex items-center justify-center sm:order-0"
                          title={`Sr. No ${srNo}`}
                          aria-label={`Serial number ${srNo}`}
                        >
                          <span className="text-xs font-bold text-gray-700 tabular-nums">{srNo}</span>
                        </div>
                        {/* Product Name - Full width on mobile, flex-1 on desktop */}
                        <div className="flex-1 min-w-0 sm:order-1">
                          <div className="flex items-center gap-2 flex-wrap">
                            <h3
                              className="font-semibold text-sm text-gray-900 break-words"
                              title={[item.product_name, item.product_brand_name, item.product_supplier_name].filter(Boolean).join(' • ')}
                            >
                              <ProductName name={item.product_name} />
                              {item.product_brand_name ? (
                                <span className="text-gray-700 font-normal"> - {item.product_brand_name}</span>
                              ) : null}
                              {item.product_supplier_name ? (
                                <span className="text-gray-500 font-normal ml-1">({item.product_supplier_name})</span>
                              ) : null}
                            </h3>
                            {/* Edit Product Button */}
                            {!isCartLocked && (
                              <button
                                onClick={(e) => {
                                  e.stopPropagation();
                                  setEditingProductId(item.product);
                                  setShowProductForm(true);
                                }}
                                className="p-1 text-gray-400 hover:text-blue-600 rounded-full hover:bg-gray-100 transition-colors flex-shrink-0"
                                title="Edit Product"
                              >
                                <Edit className="h-3.5 w-3.5" />
                              </button>
                            )}
                            {/* Show barcode count if available - inline */}
                            {hasBarcodes && (
                              <button
                                onClick={() => setExpandedBarcodes({ ...expandedBarcodes, [item.id]: !isBarcodesExpanded })}
                                className="flex items-center gap-1 text-xs text-blue-600 hover:text-blue-700 bg-blue-50 px-2 py-0.5 rounded border border-blue-200 hover:bg-blue-100 transition-colors flex-shrink-0"
                                title={isBarcodesExpanded ? 'Hide barcodes' : 'Show barcodes'}
                              >
                                <Barcode className="h-3 w-3" />
                                <span>{scannedBarcodes.length}</span>
                                {isBarcodesExpanded ? <ChevronUp className="h-3 w-3" /> : <ChevronDown className="h-3 w-3" />}
                              </button>
                            )}
                            {/* Per-line-item Replacement toggle (collapsed by default) */}
                            <button
                              type="button"
                              onClick={() =>
                                setExpandedReplacements((prev) => ({
                                  ...prev,
                                  [item.id]: !prev[item.id],
                                }))
                              }
                              className={`flex items-center gap-1 text-xs px-2 py-0.5 rounded border transition-colors flex-shrink-0 ${
                                itemReplLines.length > 0
                                  ? 'text-amber-800 bg-amber-50 border-amber-300 hover:bg-amber-100'
                                  : 'text-gray-600 bg-gray-50 border-gray-200 hover:bg-gray-100'
                              }`}
                              title={isReplExpanded ? 'Hide replacement details' : 'Show replacement details'}
                            >
                              <RefreshCw className="h-3 w-3" />
                              <span>Replace</span>
                              {itemReplLines.length > 0 && (
                                <span className="font-semibold">
                                  ({itemReplLines.length}
                                  {itemReplCredit > 0 ? ` · -₹${formatNumber(scaleForEmergencyMask(itemReplCredit))}` : ''})
                                </span>
                              )}
                              {isReplExpanded ? <ChevronUp className="h-3 w-3" /> : <ChevronDown className="h-3 w-3" />}
                            </button>
                            <CartLineScannedTime item={item} variant="badge" />
                          </div>
                          <CartLineScannedTime item={item} variant="row" className="sm:hidden" />
                        </div>
                        </div>

                        {/* Row 1 on Mobile: Quantity Controls */}
                        {/* Desktop: In same row */}
                        <div className="flex-shrink-0 sm:order-2">
                          <div className="flex items-center gap-2">
                            {item.product_track_inventory === false ? (
                              <div className="flex items-center gap-0.5 bg-gray-50 rounded-md border border-gray-300">
                                <button
                                  onClick={(e) => handleUpdateQuantity(item, -1, e)}
                                  disabled={isCartLocked || updateItemMutation.isPending || deleteItemMutation.isPending}
                                  className="p-1.5 rounded-l-md text-gray-600 hover:bg-gray-200 hover:text-gray-900 disabled:opacity-50 disabled:cursor-not-allowed transition-colors"
                                  title="Decrease quantity"
                                  type="button"
                                >
                                  <Minus className="h-3.5 w-3.5" />
                                </button>
                                <div className="min-w-[2.5rem] px-2 py-1 text-center text-xs font-semibold text-gray-900 bg-white border-x border-gray-300">
                                  {formatNumber(item.quantity, 3)}
                                </div>
                                <button
                                  onClick={(e) => handleUpdateQuantity(item, 1, e)}
                                  disabled={isCartLocked || updateItemMutation.isPending}
                                  className="p-1.5 rounded-r-md text-gray-600 hover:bg-gray-200 hover:text-gray-900 disabled:opacity-50 disabled:cursor-not-allowed transition-colors"
                                  title="Increase quantity"
                                  type="button"
                                >
                                  <Plus className="h-3.5 w-3.5" />
                                </button>
                              </div>
                            ) : (
                              <div className="px-2 py-1 bg-gray-100 rounded-md border border-gray-300">
                                <span className="text-xs font-semibold text-gray-700">Qty: {formatNumber(item.quantity, 3)}</span>
                              </div>
                            )}
                            {/* Show selling price if available, else purchase price. If neither, show inline input for cost (e.g. custom product). */}
                            {(() => {
                              const rawSelling = item.product_selling_price != null ? parseFloat(String(item.product_selling_price)) : NaN;
                              const rawPurchaseFromApi = item.product_purchase_price != null ? parseFloat(String(item.product_purchase_price)) : NaN;
                              const hasValidSellingPrice = !Number.isNaN(rawSelling) && rawSelling > 0;
                              const hasValidPurchasePriceFromApi = !Number.isNaN(rawPurchaseFromApi) && rawPurchaseFromApi > 0;
                              const displayPriceFromApi = hasValidSellingPrice ? rawSelling : (hasValidPurchasePriceFromApi ? rawPurchaseFromApi : null);
                              const displaySelling = hasValidSellingPrice ? scaleForEmergencyMask(rawSelling) : rawSelling;
                              const displayPurchase = hasValidPurchasePriceFromApi ? scaleForEmergencyMask(rawPurchaseFromApi) : rawPurchaseFromApi;
                              // For custom products: always show the input so user can type full amount (e.g. "50") and can re-edit cost anytime
                              const isCustomProduct = item.product_name?.startsWith('Other -');
                              const showPurchaseInput = displayPriceFromApi === null || isCustomProduct;

                              if (!showPurchaseInput) {
                                if (!showPurchasePrice) {
                                  return (
                                    <div className="px-2 py-1 bg-gray-100 rounded-md border border-gray-300" title="Price hidden">
                                      <span className="text-xs font-medium text-gray-400">•••</span>
                                    </div>
                                  );
                                }
                                return (
                                  <div className="px-2 py-1 bg-blue-50 rounded-md border border-blue-200" title={hasValidSellingPrice ? (hasValidPurchasePriceFromApi ? 'Selling & cost' : 'Selling Price') : 'Purchase Price (cost)'}>
                                    <div className="flex flex-col gap-0.5">
                                      {hasValidSellingPrice && (
                                        <span className="text-xs font-medium text-blue-700">Sell: ₹{formatNumber(displaySelling)}</span>
                                      )}
                                      {hasValidPurchasePriceFromApi && (
                                        <span className="text-xs font-medium text-blue-600">Cost: ₹{formatNumber(displayPurchase)}</span>
                                      )}
                                      {!hasValidSellingPrice && !hasValidPurchasePriceFromApi && (
                                        <span className="text-xs font-medium text-blue-700">₹{formatNumber(scaleForEmergencyMask(displayPriceFromApi ?? 0))}</span>
                                      )}
                                    </div>
                                  </div>
                                );
                              }
                              if (!showPurchasePrice) {
                                return (
                                  <div className="px-2 py-1 bg-gray-100 rounded-md border border-gray-300" title="Price hidden">
                                    <span className="text-xs font-medium text-gray-400">•••</span>
                                  </div>
                                );
                              }
                              // No price set or user is editing: show inline input so user can enter/edit cost (purchase price)
                              const purchaseInputValue = editingPurchasePrice[item.id] ?? (rawPurchaseFromApi > 0 ? String(rawPurchaseFromApi) : '');
                              return (
                                <div className="px-0 py-0.5 rounded-md border border-gray-300 bg-white min-w-[72px]" title="Enter cost (purchase price)">
                                  <div className="relative">
                                    <span className="absolute left-1.5 top-1/2 -translate-y-1/2 text-gray-500 text-xs">₹</span>
                                    <Input
                                      type="number"
                                      step="0.01"
                                      min="0"
                                      placeholder="0"
                                      readOnly={isCartLocked}
                                      className="h-7 pl-5 pr-1 text-xs border-0 focus:ring-0"
                                      value={purchaseInputValue}
                                      onChange={(e) => setEditingPurchasePrice((p) => ({ ...p, [item.id]: e.target.value }))}
                                      onBlur={() => {
                                        const raw = editingPurchasePrice[item.id] ?? purchaseInputValue;
                                        const num = parseFloat(raw);
                                        if (raw === '' || raw === undefined) {
                                          setEditingPurchasePrice((p) => ({ ...p, [item.id]: '' }));
                                          return;
                                        }
                                        if (!Number.isNaN(num) && num >= 0) {
                                          updateItemMutation.mutate({
                                            itemId: item.id,
                                            data: {
                                              purchase_price: num > 0 ? num : null,
                                            },
                                          });
                                          // Clear editing state only in mutation onSuccess so value doesn't disappear if refetch is slow
                                        }
                                      }}
                                      onKeyDown={(e) => {
                                        if (e.key === 'Enter') {
                                          (e.target as HTMLInputElement).blur();
                                        }
                                      }}
                                    />
                                  </div>
                                </div>
                              );
                            })()}
                          </div>
                        </div>

                        {/* Row 2 on Mobile: Price, Total, Delete */}
                        {/* Desktop: In same row */}
                        <div className="flex items-center gap-2 sm:gap-3 flex-1 sm:flex-initial sm:order-3">
                          {/* Price Input — while masked, show scaled amount until focused for editing. */}
                          <div className="flex-shrink-0 flex-1 sm:flex-initial sm:w-28">
                            <div className="relative">
                              <div className="absolute left-2 top-1/2 -translate-y-1/2 text-gray-500 text-xs font-medium">₹</div>
                              <Input
                                ref={(el) => {
                                  priceInputRefs.current[item.id] = el;
                                }}
                                type="number"
                                step="0.01"
                                min="0"
                                placeholder="0.00"
                                readOnly={isCartLocked}
                                value={
                                  maskActive && editingManualPrice[item.id] === undefined
                                    ? (effectivePrice > 0 ? String(displayUnitPrice) : '')
                                    : (editingManualPrice[item.id] ?? (item.manual_unit_price !== undefined && item.manual_unit_price !== null && item.manual_unit_price !== '' ? parseFloat(String(item.manual_unit_price)).toString() : ''))
                                }
                                onChange={(e) => {
                                  if (isCartLocked) return;
                                  // Mark that user is typing in price input
                                  isTypingInPriceInput.current = true;

                                  const value = e.target.value;
                                  setEditingManualPrice((prev) => ({ ...prev, [item.id]: value }));

                                  // When can_go_below_purchase_price is false: manual_unit_price cannot be less than purchase_price
                                  if (value && (invoiceType === 'cash' || invoiceType === 'upi' || invoiceType === 'mixed' || invoiceType === 'credit')) {
                                    const price = parseFloat(value);
                                    if (!isNaN(price) && price > 0) {
                                      let purchasePrice = parseFloat(item.product_purchase_price || '0');
                                      if (item.product_name?.startsWith('Other -')) {
                                        const inlineCost = editingPurchasePrice[item.id];
                                        if (inlineCost !== undefined && inlineCost !== '' && !Number.isNaN(parseFloat(inlineCost))) {
                                          purchasePrice = parseFloat(inlineCost);
                                        }
                                      }
                                      const minPrice = purchasePrice;
                                      const canGoBelow = item.product_can_go_below_purchase_price || false;

                                      if (!canGoBelow && minPrice > 0 && price < minPrice) {
                                        setPriceErrors((prev) => ({
                                          ...prev,
                                          [item.id]: `Price cannot be less than purchase price (₹${formatNumber(scaleForEmergencyMask(minPrice))})`
                                        }));
                                      } else {
                                        setPriceErrors((prev) => {
                                          const newErrors = { ...prev };
                                          delete newErrors[item.id];
                                          return newErrors;
                                        });
                                      }
                                    } else {
                                      // Invalid price or 0 - clear errors
                                      setPriceErrors((prev) => {
                                        const newErrors = { ...prev };
                                        delete newErrors[item.id];
                                        return newErrors;
                                      });
                                    }
                                  } else {
                                    // Clear errors for pending invoices or empty value
                                    setPriceErrors((prev) => {
                                      const newErrors = { ...prev };
                                      delete newErrors[item.id];
                                      return newErrors;
                                    });
                                  }
                                }}
                                onBlur={() => {
                                  // Reset typing flag after a short delay to allow state updates
                                  // BUT check if focus moved to another price input
                                  setTimeout(() => {
                                    const activeElement = document.activeElement;
                                    const isPriceInputStillFocused = activeElement && activeElement.classList.contains('price-input');
                                    if (!isPriceInputStillFocused) {
                                      isTypingInPriceInput.current = false;
                                    }
                                  }, 150);

                                  const value = editingManualPrice[item.id];
                                  if (value !== undefined) {
                                    const price = parseFloat(value);
                                    if (!isNaN(price) && price > 0) {
                                      // Validate before saving (only for Cash/UPI/Mixed invoices)
                                      // Also check if there's already a price error set
                                      if (priceErrors[item.id]) {
                                        // Don't save if there's a validation error - clear editing state to revert
                                        setEditingManualPrice((prev) => {
                                          const newEditingPrices = { ...prev };
                                          delete newEditingPrices[item.id];
                                          return newEditingPrices;
                                        });
                                        return;
                                      }

                                      if (invoiceType === 'cash' || invoiceType === 'upi' || invoiceType === 'mixed' || invoiceType === 'credit') {
                                        let purchasePrice = parseFloat(item.product_purchase_price || '0');
                                        if (item.product_name?.startsWith('Other -')) {
                                          const inlineCost = editingPurchasePrice[item.id];
                                          if (inlineCost !== undefined && inlineCost !== '' && !Number.isNaN(parseFloat(inlineCost))) {
                                            purchasePrice = parseFloat(inlineCost);
                                          }
                                        }
                                        const minPrice = purchasePrice;
                                        const canGoBelow = item.product_can_go_below_purchase_price || false;

                                        if (!canGoBelow) {
                                          if (minPrice > 0 && price < minPrice) {
                                            setPriceErrors((prev) => ({
                                              ...prev,
                                              [item.id]: `Price cannot be less than purchase price (₹${formatNumber(scaleForEmergencyMask(minPrice))})`
                                            }));
                                            // Don't save if validation fails - clear editing state to revert to saved value
                                            setEditingManualPrice((prev) => {
                                              const newEditingPrices = { ...prev };
                                              delete newEditingPrices[item.id];
                                              return newEditingPrices;
                                            });
                                            return;
                                          }
                                          // If minPrice is 0, we can't validate on frontend, but backend will catch it
                                          // Proceed with save and let backend validate
                                        }
                                      }
                                      // Save price for all invoice types (including pending)
                                      // Backend will validate even if frontend couldn't (e.g., when minPrice is 0)
                                      updateItemMutation.mutate({
                                        itemId: item.id,
                                        data: { manual_unit_price: price },
                                      });
                                      // Note: Editing state will be cleared in onSuccess handler of the mutation
                                      // If mutation fails, editing state is kept so user can see the error
                                    } else if (value === '' || price === 0) {
                                      // Clear price if empty or 0
                                      updateItemMutation.mutate({
                                        itemId: item.id,
                                        data: { manual_unit_price: null },
                                      });
                                      // Clear editing state
                                      setEditingManualPrice((prev) => {
                                        const newEditingPrices = { ...prev };
                                        delete newEditingPrices[item.id];
                                        return newEditingPrices;
                                      });
                                    }
                                  }
                                }}
                                onKeyPress={(e) => {
                                  if (e.key === 'Enter') {
                                    e.currentTarget.blur();
                                  }
                                }}
                                onFocus={(e) => {
                                  // Mark that user is focusing on price input
                                  isTypingInPriceInput.current = true;
                                  // When masked, swap displayed scaled value for the real amount so edits stay correct.
                                  if (maskActive && editingManualPrice[item.id] === undefined) {
                                    const real = item.manual_unit_price !== undefined && item.manual_unit_price !== null && item.manual_unit_price !== ''
                                      ? parseFloat(String(item.manual_unit_price)).toString()
                                      : '';
                                    setEditingManualPrice((prev) => ({ ...prev, [item.id]: real }));
                                  }
                                  // Prevent auto-focus to barcode input when user clicks on price input
                                  e.stopPropagation();
                                }}
                                onKeyDown={() => {
                                  // Mark that user is typing in price input
                                  isTypingInPriceInput.current = true;
                                }}
                                className={`w-full pl-6 pr-2 py-1.5 text-xs font-semibold border rounded-md transition-all price-input ${isCartLocked ? 'bg-gray-50 cursor-not-allowed' : ''} ${priceErrors[item.id]
                                  ? 'border-red-400 focus:border-red-500 focus:ring-1 focus:ring-red-200 bg-red-50'
                                  : 'border-gray-300 focus:border-blue-500 focus:ring-1 focus:ring-blue-200 bg-white'
                                  }`}
                              />
                            </div>
                            {showPurchasePrice && priceErrors[item.id] && (
                              <div className="mt-1 text-xs text-red-600 font-medium break-words whitespace-normal" title={priceErrors[item.id]}>
                                {priceErrors[item.id]}
                              </div>
                            )}
                          </div>

                          {/* Line Total */}
                          <div className="flex-shrink-0 text-right sm:w-24">
                            {invoiceType !== 'pending' || effectivePrice > 0 ? (
                              <div className="px-2 py-1.5 bg-blue-50 border border-blue-200 rounded-md">
                                <span className="text-xs font-bold text-blue-700">
                                  ₹{formatNumber(displayLineTotal)}
                                </span>
                              </div>
                            ) : (
                              <div className="px-2 py-1.5 bg-gray-50 border border-gray-200 rounded-md">
                                <span className="text-xs font-medium text-gray-400">—</span>
                              </div>
                            )}
                          </div>

                          {/* Delete Button */}
                          <div className="flex-shrink-0">
                            <button
                              onClick={() => !isCartLocked && deleteItemMutation.mutate(item.id)}
                              disabled={isCartLocked || deleteItemMutation.isPending}
                              className="p-1.5 rounded-md text-red-600 bg-red-50 border border-red-200 hover:bg-red-100 hover:border-red-300 disabled:opacity-50 disabled:cursor-not-allowed transition-all"
                              title="Remove item"
                            >
                              <Trash2 className="h-4 w-4" />
                            </button>
                          </div>
                        </div>
                      </div>

                      {/* Scanned Barcodes Section - Expandable below the row */}
                      {hasBarcodes && isBarcodesExpanded && (
                        <div className="mt-3 pt-3 border-t border-gray-200">
                          <p className="text-xs font-medium text-gray-700 mb-2">Scanned barcodes</p>
                          <div className="flex flex-wrap gap-2">
                            {scannedBarcodes.map((barcode: string, idx: number) => {
                              const entry = scanSummary.entries[idx];
                              const displayLabel = entry?.barcode_display ?? scannedBarcodesDisplay[idx] ?? barcode;
                              return (
                              <div key={`${barcode}-${idx}`} className="flex flex-col gap-1 bg-blue-50 border border-blue-200 rounded-md px-2 py-1.5 min-w-[10rem]">
                                <div className="flex items-center justify-between gap-1">
                                  <div className="flex items-center gap-1.5 min-w-0">
                                    <Barcode className="h-3 w-3 text-blue-600 flex-shrink-0" />
                                    <span className="font-mono text-xs font-semibold text-gray-800 truncate">{displayLabel}</span>
                                  </div>
                                {!isCartLocked && (
                                  <button
                                    onClick={async () => {
                                      if (cartId) {
                                        try {
                                          await posApi.carts.removeSku(cartId, item.id, barcode);
                                          // Refetch cart so cache is fresh before user can re-add same barcode
                                          await queryClient.refetchQueries({ queryKey: ['cart', cartId] });
                                          queryClient.invalidateQueries({ queryKey: ['products'] });
                                          queryClient.refetchQueries({ queryKey: ['products'] });
                                          // Clear barcode-check cache for this barcode so re-add doesn't use stale state
                                          queryClient.removeQueries({ queryKey: ['barcode-check', barcode] });
                                          const normalized = String(barcode).trim().toUpperCase();
                                          if (normalized !== barcode) {
                                            queryClient.removeQueries({ queryKey: ['barcode-check', normalized] });
                                          }
                                        } catch (error: any) {
                                          const errorMessage = error?.response?.data?.error || error?.response?.data?.message || 'Failed to remove SKU';
                                          showToast(errorMessage, 'error');
                                        }
                                      }
                                    }}
                                    className="p-0.5 rounded hover:bg-red-100 text-red-500 hover:text-red-700 transition-colors"
                                    title="Remove SKU"
                                  >
                                    <X className="h-3 w-3" />
                                  </button>
                                )}
                                </div>
                                {entry?.scanned_at ? (
                                  <CartLineScannedTime
                                    item={{ scan_entries: [entry] }}
                                    variant="chip"
                                    className="pl-4"
                                  />
                                ) : (
                                  <span className="text-[10px] text-gray-400 pl-4">Scan time unavailable</span>
                                )}
                              </div>
                            );
                            })}
                          </div>
                        </div>
                      )}

                      {/* Per-line Replacement Section - Collapsed by default */}
                      {isReplExpanded && (
                        <div className="mt-3 pt-3 border-t border-amber-200 bg-amber-50/30 -mx-3 -mb-3 px-3 pb-3 rounded-b-lg space-y-2.5">
                          <div className="flex flex-wrap items-center justify-between gap-2">
                            <span className="text-xs font-semibold text-gray-800 flex items-center gap-1.5">
                              <RefreshCw className="h-3.5 w-3.5 text-amber-600" />
                              Replacement / Trade-in for this item
                            </span>
                            {itemReplCredit > 0 && (
                              <span className="text-xs font-semibold text-emerald-700">
                                Credit: −₹{formatNumber(scaleForEmergencyMask(itemReplCredit))} · Net: {lineTotal - itemReplCredit < 0 ? `−₹${formatNumber(scaleForEmergencyMask(Math.abs(lineTotal - itemReplCredit)))}` : `₹${formatNumber(scaleForEmergencyMask(lineTotal - itemReplCredit))}`}
                              </span>
                            )}
                          </div>

                          {!isCartLocked && (
                            <div className="flex flex-wrap items-center gap-2">
                              <div className="relative flex-1 min-w-[180px]">
                                <Search className="pointer-events-none absolute left-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-gray-400" />
                                <Input
                                  value={itemReplScan[item.id] ?? ''}
                                  onChange={(e) =>
                                    setItemReplScan((prev) => ({ ...prev, [item.id]: e.target.value }))
                                  }
                                  placeholder="Scan or type sold barcode / short code…"
                                  className="h-8 pl-8 pr-2 text-xs bg-white"
                                  onKeyDown={(e) => {
                                    if (e.key === 'Enter') {
                                      e.preventDefault();
                                      void addTradeInForItem(item.id, itemReplScan[item.id] ?? '');
                                    }
                                  }}
                                  disabled={!!itemReplLoading[item.id]}
                                  autoComplete="off"
                                />
                              </div>
                              <Button
                                type="button"
                                variant="outline"
                                size="sm"
                                className="h-8 px-2.5 text-xs bg-white"
                                onClick={() => setReplScannerItemId(item.id)}
                                disabled={!!itemReplLoading[item.id]}
                              >
                                <Camera className="h-3.5 w-3.5 mr-1" />
                                Camera
                              </Button>
                              <Button
                                type="button"
                                size="sm"
                                className="h-8 px-3 text-xs"
                                onClick={() => void addTradeInForItem(item.id, itemReplScan[item.id] ?? '')}
                                disabled={!!itemReplLoading[item.id] || !(itemReplScan[item.id] ?? '').trim()}
                              >
                                {itemReplLoading[item.id] ? '…' : 'Add'}
                              </Button>
                            </div>
                          )}

                          {itemReplLines.length === 0 ? (
                            <p className="text-xs text-gray-500">
                              No replacement attached to this item. Scan a sold barcode above to attach one.
                            </p>
                          ) : (
                            <ul className="space-y-2">
                              {itemReplLines.map((line) => (
                                <li key={line.id} className="bg-white border border-gray-200 rounded-lg p-2.5 space-y-2">
                                  <div className="flex justify-between items-start gap-2">
                                    <div className="min-w-0">
                                      <ProductName as="p" className="text-xs font-semibold text-gray-900 truncate" name={line.product_name} />
                                      <p className="text-[11px] text-gray-500 font-mono">
                                        {line.barcode || '—'} · From {line.source_invoice_number}
                                      </p>
                                    </div>
                                    {!isCartLocked && (
                                      <button
                                        type="button"
                                        onClick={() => removeTradeInLine(line.id)}
                                        className="p-1 text-red-600 hover:bg-red-50 rounded flex-shrink-0"
                                        title="Remove replacement"
                                      >
                                        <Trash2 className="h-3.5 w-3.5" />
                                      </button>
                                    )}
                                  </div>
                                  <div className="grid grid-cols-1 sm:grid-cols-2 gap-2 text-xs">
                                    <div>
                                      <span className="text-[11px] text-gray-500 block">Original sale (line)</span>
                                      <span className="font-semibold text-gray-800">₹{formatNumber(line.original_line_credit)}</span>
                                      <span className="text-[10px] text-gray-400 block">Reference only</span>
                                    </div>
                                    <div>
                                      <label className="text-[11px] text-gray-600 block mb-0.5" htmlFor={`line-ti-credit-${line.id}`}>
                                        Credit this sale
                                      </label>
                                      <Input
                                        id={`line-ti-credit-${line.id}`}
                                        type="number"
                                        min={0}
                                        max={line.original_line_credit}
                                        step="0.01"
                                        readOnly={isCartLocked}
                                        value={String(line.accepted_credit)}
                                        onChange={(e) => setTradeInCreditForLine(line.id, e.target.value)}
                                        className="h-8 text-xs font-semibold"
                                      />
                                      <span className="text-[10px] text-gray-500 block mt-0.5">
                                        Max ₹{formatNumber(line.original_line_credit)}
                                      </span>
                                    </div>
                                  </div>
                                  <div className="flex items-center gap-2 flex-wrap">
                                    <span className="text-[11px] text-gray-500">Condition:</span>
                                    <button
                                      type="button"
                                      disabled={isCartLocked}
                                      onClick={() => setTradeInTagForLine(line.id, 'returned')}
                                      className={`px-2.5 py-1 rounded-full text-[11px] font-semibold border transition-colors ${
                                        line.return_tag === 'returned'
                                          ? 'bg-emerald-700 text-white border-emerald-700'
                                          : 'bg-white text-emerald-700 border-emerald-400 hover:bg-emerald-50'
                                      }`}
                                    >
                                      Returned
                                    </button>
                                    <button
                                      type="button"
                                      disabled={isCartLocked}
                                      onClick={() => setTradeInTagForLine(line.id, 'defective')}
                                      className={`px-2.5 py-1 rounded-full text-[11px] font-semibold border transition-colors ${
                                        line.return_tag === 'defective'
                                          ? 'bg-red-600 text-white border-red-600'
                                          : 'bg-white text-red-600 border-red-400 hover:bg-red-50'
                                      }`}
                                    >
                                      Defective
                                    </button>
                                  </div>
                                </li>
                              ))}
                            </ul>
                          )}
                        </div>
                      )}

                    </div>
                  );
                })}
              </div>
            ) : (
              <div className="text-center py-16">
                <div className="inline-flex items-center justify-center w-20 h-20 rounded-full bg-gray-100 mb-4">
                  <ShoppingCart className="h-10 w-10 text-gray-400" />
                </div>
                <p className="text-lg font-semibold text-gray-600 mb-1">Cart is empty</p>
                <p className="text-sm text-gray-500">Add products to get started</p>
              </div>
            )}
          </div>
        </div>

        <div className="lg:col-span-1 space-y-4">
          {/* QR Code Scanner */}
          {showScanner && (
            <div className="bg-white rounded-2xl shadow-lg border border-gray-100 p-4">
              <BarcodeScanner
                isOpen={showScanner}
                continuous={true}
                onScan={async (barcode) => {
                  try {
                    await handleBarcodeScan(barcode);
                  } catch (error: any) {
                    // Error is already handled in handleBarcodeScan, but ensure it's displayed
                    const errorMsg = error?.message || error?.response?.data?.message || error?.response?.data?.error || 'Failed to process barcode scan';
                    setBarcodeStatus('error');
                    setBarcodeMessage(errorMsg);
                    const timeoutDuration = errorMsg.includes('already been sold') || errorMsg.includes('not available') || errorMsg.includes('not in stock') ? 5000 : 3000;
                    setTimeout(() => {
                      setBarcodeStatus('idle');
                      setBarcodeMessage('');
                    }, timeoutDuration);
                  }
                }}
                onClose={() => setShowScanner(false)}
              />
            </div>
          )}

          {/* Order Summary */}
          <div className="bg-white rounded-2xl shadow-lg border border-gray-100 p-6 sticky top-4">
            <div className="flex items-center gap-2 mb-6 pb-4 border-b border-gray-200">
              <FileText className="h-5 w-5 text-blue-600" />
              <h2 className="text-xl font-bold text-gray-900">Order Summary</h2>
            </div>

            <div className="space-y-3 mb-6">
              <div className="flex justify-between items-center py-2">
                <span className="text-sm font-medium text-gray-600">Total Quantity</span>
                <span className="text-sm font-semibold text-gray-900">{calculateTotalQuantity()}</span>
              </div>
              {invoiceType === 'pending' ? (
                // For pending invoices, show calculated total if some items have prices
                <>
                  {someItemsHaveZeroPrices() && (
                    <div className="bg-amber-50 border border-amber-200 rounded-lg p-3 mb-3">
                      <div className="flex items-start gap-2">
                        <AlertTriangle className="h-4 w-4 text-amber-600 flex-shrink-0 mt-0.5" />
                        <div className="flex-1">
                          <p className="text-xs font-medium text-amber-800">
                            Warning: Some items have zero price. Invoice will be saved with partial pricing.
                          </p>
                        </div>
                      </div>
                    </div>
                  )}
                  <div className="flex justify-between items-center py-2">
                    <span className="text-sm font-medium text-gray-600">Items subtotal</span>
                    <span className="text-sm font-semibold text-gray-900">₹{formatNumber(scaleForEmergencyMask(cartGrossSubtotal))}</span>
                  </div>
                  {tradeInCredit > 0 && (
                    <div className="flex justify-between items-center py-2 text-green-800">
                      <span className="text-sm font-medium">Trade-in credit</span>
                      <span className="text-sm font-semibold">−₹{formatNumber(scaleForEmergencyMask(tradeInCredit))}</span>
                    </div>
                  )}
                  <div className="border-t-2 border-gray-200 pt-3 mt-3 flex justify-between items-center">
                    <span className="text-base font-bold text-gray-900">
                      {calculateTotal() < 0 ? 'Net Refund / Credit' : 'Total'}
                    </span>
                    <span className={`text-xl font-bold ${calculateTotal() < 0 ? 'text-emerald-600' : 'text-blue-600'}`}>
                      {calculateTotal() < 0
                        ? `−₹${formatNumber(scaleForEmergencyMask(Math.abs(calculateTotal())))}`
                        : `₹${formatNumber(scaleForEmergencyMask(calculateTotal()))}`}
                    </span>
                  </div>
                </>
              ) : (
                // For other invoice types, show calculated totals
                <>
                  <div className="flex justify-between items-center py-2">
                    <span className="text-sm font-medium text-gray-600">Items subtotal</span>
                    <span className="text-sm font-semibold text-gray-900">₹{formatNumber(scaleForEmergencyMask(cartGrossSubtotal))}</span>
                  </div>
                  {tradeInCredit > 0 && (
                    <div className="flex justify-between items-center py-2 text-green-800">
                      <span className="text-sm font-medium">Trade-in credit</span>
                      <span className="text-sm font-semibold">−₹{formatNumber(scaleForEmergencyMask(tradeInCredit))}</span>
                    </div>
                  )}
                  <div className="flex justify-between items-center py-2">
                    <span className="text-sm font-medium text-gray-600">Tax</span>
                    <span className="text-sm font-semibold text-gray-900">₹{formatNumber(0)}</span>
                  </div>
                  <div className="border-t-2 border-gray-200 pt-3 mt-3 flex justify-between items-center">
                    <span className="text-base font-bold text-gray-900">
                      {calculateTotal() < 0 ? 'Net Refund / Credit' : 'Total'}
                    </span>
                    <span className={`text-xl font-bold ${calculateTotal() < 0 ? 'text-emerald-600' : 'text-blue-600'}`}>
                      {calculateTotal() < 0
                        ? `−₹${formatNumber(scaleForEmergencyMask(Math.abs(calculateTotal())))}`
                        : `₹${formatNumber(scaleForEmergencyMask(calculateTotal()))}`}
                    </span>
                  </div>
                </>
              )}
            </div>

            <div className="space-y-3">
              <Button
                className="w-full mb-2 shadow-md hover:shadow-lg transition-shadow"
                size="lg"
                onClick={handleCheckout}
                loading={isCheckoutSubmitting}
                disabled={
                  isCartLocked ||
                  isCheckoutSubmitting ||
                  !selectedCustomer?.id ||
                  !cart?.data?.items ||
                  cart.data.items.length === 0 ||
                  (invoiceType !== 'pending' && (!allItemsHavePrices() || hasPriceErrors())) ||
                  (invoiceType === 'mixed' && (!cashAmount || !upiAmount || parseFloat(cashAmount) <= 0 || parseFloat(upiAmount) <= 0))
                }
                title={
                  isCartLocked
                    ? 'Unlock cart to complete order'
                    : !selectedCustomer?.id
                    ? 'Please select a customer (mandatory)'
                    : invoiceType === 'mixed' && (!cashAmount || !upiAmount || parseFloat(cashAmount) <= 0 || parseFloat(upiAmount) <= 0)
                      ? 'Please enter both cash and UPI amounts'
                      : invoiceType !== 'pending' && !allItemsHavePrices()
                        ? 'Please enter prices for all items'
                        : hasPriceErrors()
                          ? 'Please fix price validation errors'
                          : undefined
                }
              >
                {isCheckoutSubmitting ? 'Processing...' : 'Complete Order (F8)'}
              </Button>
              <Button
                className="w-full shadow-md hover:shadow-lg transition-shadow"
                size="lg"
                variant="outline"
                onClick={handleCheckoutAndPrintThermal}
                loading={isCheckoutSubmitting}
                disabled={
                  isCartLocked ||
                  isCheckoutSubmitting ||
                  !selectedCustomer?.id ||
                  !cart?.data?.items ||
                  cart.data.items.length === 0 ||
                  (invoiceType !== 'pending' && (!allItemsHavePrices() || hasPriceErrors())) ||
                  (invoiceType === 'mixed' && (!cashAmount || !upiAmount || parseFloat(cashAmount) <= 0 || parseFloat(upiAmount) <= 0))
                }
                title={
                  isCartLocked
                    ? 'Unlock cart to complete order'
                    : !selectedCustomer?.id
                    ? 'Please select a customer (mandatory)'
                    : invoiceType === 'mixed' && (!cashAmount || !upiAmount || parseFloat(cashAmount) <= 0 || parseFloat(upiAmount) <= 0)
                      ? 'Please enter both cash and UPI amounts'
                      : invoiceType !== 'pending' && !allItemsHavePrices()
                        ? 'Please enter prices for all items'
                        : hasPriceErrors()
                          ? 'Please fix price validation errors'
                          : undefined
                }
              >
                {isCheckoutSubmitting ? 'Processing...' : 'Complete Order and Print Thermal (F9)'}
              </Button>
            </div>
          </div>
        </div>
      </div>

      {replScannerItemId != null && (
        <BarcodeScanner
          isOpen={true}
          onClose={() => setReplScannerItemId(null)}
          onScan={(code) => {
            const targetId = replScannerItemId;
            setReplScannerItemId(null);
            if (targetId != null) {
              void addTradeInForItem(targetId, code);
            }
          }}
        />
      )}

      {/* Bulk add barcodes modal */}
      {showBulkModal && (
        <div className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-black/50">
          <div className="bg-white rounded-xl shadow-xl max-w-2xl w-full max-h-[90vh] flex flex-col">
            <div className="flex items-center justify-between p-4 border-b gap-3">
              <h2 className="text-lg font-semibold text-gray-900">Bulk add to cart</h2>
              <button
                type="button"
                onClick={() => !bulkAddLoading && setShowBulkModal(false)}
                className="p-1 rounded hover:bg-gray-100 shrink-0"
              >
                <X className="h-5 w-5" />
              </button>
            </div>
            <div className="p-4 overflow-y-auto flex-1 space-y-4">
              <p className="text-sm text-gray-600">
                Paste barcodes or short codes below (one per line or space separated). Only <strong>fresh</strong> or <strong>returned</strong> barcodes can be added to cart.
              </p>
              <textarea
                value={bulkInput}
                onChange={(e) => setBulkInput(e.target.value)}
                placeholder="Paste barcodes or short codes here..."
                className="w-full h-40 px-3 py-2 border border-gray-300 rounded-lg font-mono text-sm"
                disabled={bulkAddLoading}
              />
              <div className="flex gap-2">
                <Button
                  variant="primary"
                  onClick={handleBulkCheck}
                  disabled={bulkCheckLoading || bulkAddLoading || parseBulkBarcodes(bulkInput).length === 0}
                >
                  {bulkCheckLoading ? 'Checking...' : 'Check status'}
                </Button>
                {bulkCheckResult && (bulkCheckResult.addable?.length ?? 0) > 0 && (
                  <Button
                    variant="primary"
                    onClick={handleBulkAddToCart}
                    disabled={bulkAddLoading}
                  >
                    {bulkAddLoading ? 'Adding...' : `Add ${bulkCheckResult.addable.length} to cart`}
                  </Button>
                )}
              </div>
              {bulkCheckResult && (
                <div className="border rounded-lg p-3 bg-gray-50 text-sm space-y-3">
                  {(bulkCheckResult.addable?.length ?? 0) > 0 && (
                    <>
                      <p className="font-medium text-green-700">
                        ✓ {bulkCheckResult.addable.length} barcode(s) can be added to cart
                      </p>
                      <ul className="list-disc list-inside text-gray-700 space-y-0.5 max-h-32 overflow-y-auto">
                        {bulkCheckResult.addable.map((a, idx) => (
                          <li key={a.barcode + String(idx)}>
                            <span className="font-mono text-sm">{formatBarcodeDisplay(a)}</span>
                            {a.product_name && (
                              <span className="ml-1">
                                · <ProductName name={a.product_name} />
                              </span>
                            )}
                          </li>
                        ))}
                      </ul>
                    </>
                  )}
                  {(bulkCheckResult.skipped?.length ?? 0) > 0 && (
                    <div>
                      <p className="font-medium text-amber-800 mb-1">
                        Skipped ({(bulkCheckResult.skipped ?? []).length}):
                      </p>
                      <ul className="list-disc list-inside text-gray-700 space-y-0.5 max-h-32 overflow-y-auto">
                        {(bulkCheckResult.skipped ?? []).map((s, idx) => {
                          const reasonText = s.reason === 'not_found' ? 'not found' : s.reason === 'not_available' ? (s.current_tag ? `not available (${s.current_tag})` : 'not available') : s.reason === 'in_other_cart' ? 'already in a cart' : s.reason === 'already_sold' ? 'already sold' : s.reason;
                          return (
                            <li key={s.barcode + String(idx)}>
                              <span className="font-mono text-sm">{formatBarcodeDisplay(s)}</span>
                              <span className="text-amber-700 ml-1">({reasonText})</span>
                            </li>
                          );
                        })}
                      </ul>
                    </div>
                  )}
                </div>
              )}
            </div>
          </div>
        </div>
      )}

      {/* Offscreen iframe used to render "draft snapshot" HTML for image capture */}
      <iframe
        ref={draftSnapshotFrameRef}
        title="draft-snapshot"
        style={{
          position: 'fixed',
          left: '-99999px',
          top: 0,
          width: '794px',
          height: '1px',
          border: 0,
          opacity: 0,
          pointerEvents: 'none',
        }}
      />

      <ToastContainer toasts={toasts} onRemove={removeToast} />

      {/* Edit Customer Mobile Modal */}
      <Modal
        isOpen={Boolean(editingPhoneCustomer)}
        onClose={() => {
          setEditingPhoneCustomer(null);
          setEditingPhoneValue('');
        }}
        title={editingPhoneCustomer ? `Mobile Number — ${editingPhoneCustomer.name}` : 'Edit Mobile Number'}
        size="sm"
      >
        {editingPhoneCustomer && (
          <div className="space-y-4">
            <Input
              label="Mobile Number"
              type="tel"
              inputMode="tel"
              placeholder="Enter 10-digit mobile number"
              value={editingPhoneValue}
              onChange={(e) => setEditingPhoneValue(e.target.value)}
              error={editingPhoneValue.trim() ? (getMobileNumberError(editingPhoneValue) || undefined) : undefined}
              autoFocus
            />
            <div className="flex justify-end gap-2">
              <Button
                variant="outline"
                onClick={() => {
                  setEditingPhoneCustomer(null);
                  setEditingPhoneValue('');
                }}
              >
                Cancel
              </Button>
              <Button
                disabled={
                  updateCustomerPhoneMutation.isPending ||
                  (editingPhoneValue.trim() !== '' && Boolean(getMobileNumberError(editingPhoneValue)))
                }
                onClick={() =>
                  updateCustomerPhoneMutation.mutate({
                    id: editingPhoneCustomer.id,
                    phone: editingPhoneValue.trim(),
                  })
                }
              >
                {updateCustomerPhoneMutation.isPending ? 'Saving...' : 'Save Mobile'}
              </Button>
            </div>
          </div>
        )}
      </Modal>

      {/* Repair Modal */}
      <RepairModal
        isOpen={showRepairModal}
        onClose={() => setShowRepairModal(false)}
        onCheckout={handleRepairCheckout}
        customerName={selectedCustomer?.name || ''}
        isLoading={checkoutMutation.isPending}
      />

      {/* Create Customer Modal */}
      <Modal
        isOpen={showCreateCustomerModal}
        onClose={() => {
          setShowCreateCustomerModal(false);
          setNewCustomerName('');
          setNewCustomerPhone('');
        }}
        title="Create New Customer"
        size="md"
      >
        <div className="space-y-4">
          <div>
            <label className="block text-sm font-medium text-gray-700 mb-1">
              Name <span className="text-red-500">*</span>
            </label>
            <Input
              type="text"
              placeholder="Enter customer name"
              value={newCustomerName}
              onChange={(e) => setNewCustomerName(e.target.value)}
              autoFocus
              onKeyPress={(e) => {
                if (e.key === 'Enter' && newCustomerName.trim()) {
                  createCustomerMutation.mutate({
                    name: newCustomerName.trim(),
                    phone: newCustomerPhone.trim() || undefined,
                  });
                }
              }}
            />
          </div>
          <div>
            <label className="block text-sm font-medium text-gray-700 mb-1">
              Phone Number
            </label>
            <Input
              type="tel"
              inputMode="tel"
              placeholder="Enter phone number (optional)"
              value={newCustomerPhone}
              onChange={(e) => setNewCustomerPhone(e.target.value)}
              error={newCustomerPhone.trim() ? (getMobileNumberError(newCustomerPhone) || undefined) : undefined}
              onKeyPress={(e) => {
                if (e.key === 'Enter' && newCustomerName.trim()) {
                  const phoneError = getMobileNumberError(newCustomerPhone);
                  if (phoneError) {
                    showToast(phoneError, 'error');
                    return;
                  }
                  createCustomerMutation.mutate({
                    name: newCustomerName.trim(),
                    phone: newCustomerPhone.trim() ? normalizeMobileNumber(newCustomerPhone) : undefined,
                  });
                }
              }}
            />
          </div>
          <div className="flex gap-3 pt-2">
            <Button
              onClick={() => {
                if (!newCustomerName.trim()) {
                  showToast('Customer name is required', 'error');
                  return;
                }
                const phoneError = getMobileNumberError(newCustomerPhone);
                if (phoneError) {
                  showToast(phoneError, 'error');
                  return;
                }
                createCustomerMutation.mutate({
                  name: newCustomerName.trim(),
                  phone: newCustomerPhone.trim() ? normalizeMobileNumber(newCustomerPhone) : undefined,
                });
              }}
              disabled={createCustomerMutation.isPending || !newCustomerName.trim()}
              className="flex-1"
            >
              {createCustomerMutation.isPending ? 'Creating...' : 'Create Customer'}
            </Button>
            <Button
              variant="outline"
              onClick={() => {
                setShowCreateCustomerModal(false);
                setNewCustomerName('');
                setNewCustomerPhone('');
              }}
              disabled={createCustomerMutation.isPending}
            >
              Cancel
            </Button>
          </div>
        </div>
      </Modal>

      {/* Custom Product Modal - only product name; purchase price is entered inline in the cart */}
      <Modal
        isOpen={showCustomProductModal}
        onClose={() => {
          setShowCustomProductModal(false);
          setCustomProductName('');
        }}
        title="Add Custom Product"
        size="md"
      >
        <div className="space-y-4">
          <div>
            <label className="block text-sm font-medium text-gray-700 mb-1">
              Product Name <span className="text-red-500">*</span>
            </label>
            <Input
              type="text"
              placeholder="Enter product name"
              value={customProductName}
              onChange={(e) => setCustomProductName(e.target.value)}
              autoFocus
              onKeyPress={(e) => {
                if (e.key === 'Enter' && customProductName.trim()) {
                  addItemMutation.mutate({
                    custom_product_name: customProductName.trim(),
                    quantity: 1,
                    unit_price: 0,
                  });
                  setShowCustomProductModal(false);
                  setCustomProductName('');
                }
              }}
            />
            <p className="mt-1 text-xs text-gray-500">
              This product will be saved as &quot;Other - {customProductName || '[name]'}&quot;. Enter cost (purchase price) in the cart row.
            </p>
          </div>
          <div className="flex gap-3 pt-2">
            <Button
              onClick={() => {
                if (!customProductName.trim()) {
                  showToast('Product name is required', 'error');
                  return;
                }
                addItemMutation.mutate({
                  custom_product_name: customProductName.trim(),
                  quantity: 1,
                  unit_price: 0,
                });
                setShowCustomProductModal(false);
                setCustomProductName('');
              }}
              disabled={addItemMutation.isPending || !customProductName.trim()}
              className="flex-1"
            >
              {addItemMutation.isPending ? 'Adding...' : 'Add to Cart'}
            </Button>
            <Button
              variant="outline"
              onClick={() => {
                setShowCustomProductModal(false);
                setCustomProductName('');
              }}
              disabled={addItemMutation.isPending}
            >
              Cancel
            </Button>
          </div>
        </div>
      </Modal>

      {/* Product Edit Modal */}
      {showProductForm && (
        <ProductForm
          productId={editingProductId}
          onClose={() => {
            setShowProductForm(false);
            setEditingProductId(undefined);
          }}
          onProductCreated={(_product) => {
            // When product is created or updated, invalidate cart query to refresh product data
            // The cart serializer reads product attributes directly from the database, so refreshing
            // the cart will ensure cart items use the latest product data
            if (cartId) {
              queryClient.invalidateQueries({ queryKey: ['cart', cartId] });
            }
            // Also invalidate products query
            queryClient.invalidateQueries({ queryKey: ['products'] });
            setShowProductForm(false);
            setEditingProductId(undefined);
          }}
        />
      )}
      <ShortcutsHelpModal
        isOpen={showShortcutsHelp}
        onClose={() => setShowShortcutsHelp(false)}
      />

      <Modal
        isOpen={!!discardCartTarget}
        onClose={() => {
          if (!discardOtpVerifying) {
            setDiscardCartTarget(null);
            setDiscardOtp('');
            setDiscardOtpError('');
          }
        }}
        title="OTP required to delete cart"
        size="sm"
        closeOnBackdropClick={!isDeletingCart && !discardOtpVerifying}
      >
        <div className="space-y-4">
          <div className="flex items-start gap-3 rounded-lg border border-amber-200 bg-amber-50 p-3">
            <AlertTriangle className="h-5 w-5 text-amber-600 flex-shrink-0 mt-0.5" />
            <div className="text-sm text-amber-900 space-y-1">
              <p className="font-semibold">Cart: {discardCartTarget?.label}</p>
              <div className="flex flex-wrap gap-2 text-xs font-medium">
                <span className="rounded bg-white/80 px-2 py-0.5">
                  Items: {discardCartTarget?.itemCount ?? 0}
                </span>
                {discardCartTarget?.totalQty !== undefined && (
                  <span className="rounded bg-white/80 px-2 py-0.5">
                    Qty: {discardCartTarget.totalQty}
                  </span>
                )}
                <span className="rounded bg-white/80 px-2 py-0.5">
                  Barcodes: {discardCartTarget?.barcodeCount ?? 0}
                </span>
                {discardCartTarget?.totalAmount && (
                  <span className="rounded bg-white/80 px-2 py-0.5">
                    Total: ₹{discardCartTarget.totalAmount}
                  </span>
                )}
              </div>
              <p className="text-xs text-amber-800 pt-0.5">
                {discardOtpSending
                  ? `Sending OTP to ${discardOtpMaskedPhone} on WhatsApp…`
                  : `Enter the 6-digit OTP sent to ${discardOtpMaskedPhone} on WhatsApp to delete this cart.`}
              </p>
            </div>
          </div>

          <div className="space-y-1.5">
            <label className="block text-xs font-semibold uppercase tracking-wide text-gray-600">
              6-Digit WhatsApp OTP
            </label>
            <input
              type="text"
              inputMode="numeric"
              maxLength={6}
              autoFocus
              value={discardOtp}
              onChange={(e) => setDiscardOtp(e.target.value.replace(/\D/g, '').slice(0, 6))}
              onKeyDown={(e) => {
                if (e.key === 'Enter' && discardOtp.length === 6 && !discardOtpVerifying) {
                  confirmDiscardCart();
                }
              }}
              placeholder="Enter 6-digit OTP"
              className="w-full rounded-lg border border-gray-300 px-3 py-2 text-center text-lg font-mono tracking-widest focus:border-red-500 focus:outline-none"
            />
            {discardOtpError && (
              <p className="text-xs font-medium text-red-600">{discardOtpError}</p>
            )}
          </div>

          <div className="flex items-center justify-between gap-2 pt-1">
            <button
              type="button"
              onClick={resendDiscardOtp}
              disabled={discardOtpSending || discardOtpVerifying}
              className="text-xs font-semibold text-blue-600 hover:underline disabled:opacity-50"
            >
              {discardOtpSending ? 'Sending…' : 'Resend OTP'}
            </button>
            <div className="flex gap-2">
              <Button
                variant="outline"
                onClick={() => {
                  setDiscardCartTarget(null);
                  setDiscardOtp('');
                  setDiscardOtpError('');
                }}
                disabled={isDeletingCart || discardOtpVerifying}
              >
                Cancel
              </Button>
              <Button
                variant="primary"
                onClick={confirmDiscardCart}
                disabled={isDeletingCart || discardOtpVerifying || discardOtp.trim().length < 6}
                className="bg-red-600 hover:bg-red-700 border-red-600"
              >
                {discardOtpVerifying ? 'Verifying…' : 'Verify & Delete Cart'}
              </Button>
            </div>
          </div>
        </div>
      </Modal>
      </div>
    </div>
  );
}