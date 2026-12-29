import { useQuery } from '@tanstack/react-query';
import { Link, Navigate } from 'react-router-dom';
import { useEffect, useRef, useState, type ReactNode } from 'react';
import { reportsApi } from '../../lib/api';
import { formatDateDDMMYYYY, formatNumber } from '../../lib/utils';
import { usePersistedListDateRange } from '../../lib/listDateRangePersistence';
import { auth } from '../../lib/auth';
import { ArrowRight, BarChart3, Calendar, ClipboardList, Clock, Coins, CreditCard, DollarSign, Lock, Package, RefreshCw, Store, TrendingDown, TrendingUp, Truck, Wallet, Wrench } from 'lucide-react';
import DateRangeSelector from '../../components/ui/DateRangeSelector';

const PIN_LENGTH = 6;
const DASHBOARD_PIN = (import.meta.env.VITE_DASHBOARD_PIN as string) || '908070';

/** When false, the “Manual / POS payments” KPI block is hidden (code kept for later). */
const SHOW_MANUAL_POS_PAYMENTS_SECTION = false;

type StoreAmountRow = {
  store_id: number;
  store_name: string;
  shop_type: string;
  amount: number;
};

type CashStoreRow = StoreAmountRow & {
  from_invoice_cash?: number;
  from_mixed_cash?: number;
};

type UpiStoreRow = StoreAmountRow & {
  from_invoice_upi?: number;
  from_mixed_upi?: number;
};

type PendingPurchaseItemStatsRow = StoreAmountRow & {
  pending_qty: number;
  distinct_product_count: number;
};

function counterInvoiceTypeLabel(invoiceType: string) {
  const labels: Record<string, string> = {
    cash: 'Cash',
    upi: 'UPI',
    mixed: 'Mixed',
    credit: 'Credit',
  };
  return labels[invoiceType] || invoiceType || '—';
}

function shopTypeLabel(shopType: string) {
  const labels: Record<string, string> = {
    retail: 'Retail',
    wholesale: 'Wholesale',
    repair: 'Repair',
    warehouse: 'Warehouse',
    other: 'Other',
  };
  return labels[shopType] || shopType || '—';
}

/** Roll up per-store dashboard rows into retail / wholesale / repair / other buckets. */
const PENDING_ROLLUP_SHOP_TYPES = ['retail', 'wholesale', 'repair'] as const;

function sumAmountsByShopType(rows: StoreAmountRow[]): Record<string, number> {
  const acc: Record<string, number> = { retail: 0, wholesale: 0, repair: 0, other: 0 };
  for (const r of rows) {
    const t = String(r.shop_type || '').toLowerCase();
    const key =
      t === 'retail' || t === 'wholesale' || t === 'repair' ? t : 'other';
    acc[key] = (acc[key] ?? 0) + Number(r.amount ?? 0);
  }
  return acc;
}

function formatMonthLabelFromPeriodStart(isoDate: string) {
  const d = new Date(`${isoDate}T12:00:00`);
  if (Number.isNaN(d.getTime())) return isoDate;
  return d.toLocaleString('en-IN', { month: 'short', year: 'numeric' });
}

/** Wholesale pending cleared: API sends billing window 11th → 10th (period_start / period_end). */
function formatWholesaleBillingPeriodLabel(row: { period_start: string; period_end?: string }) {
  if (row.period_end) {
    return `${formatDateDDMMYYYY(row.period_start)} – ${formatDateDDMMYYYY(row.period_end)}`;
  }
  return formatMonthLabelFromPeriodStart(row.period_start);
}

function paymentMethodLabel(method: string) {
  const labels: Record<string, string> = {
    cash: 'Cash',
    upi: 'UPI',
    card: 'Card',
    bank_transfer: 'Bank transfer',
    credit: 'Credit',
    refund: 'Refund',
    other: 'Other',
  };
  return labels[method] || method || 'Other';
}

function expensePaymentModeLabel(mode: string) {
  const labels: Record<string, string> = {
    CASH: 'Cash',
    ONLINE: 'Online',
  };
  return labels[mode] || mode || 'Other';
}

type BreakdownRow = { label: string; amount: number };

type MetricDetailState = {
  title: string;
  subtitle?: string;
  totalFormatted: string;
  breakdownRows: BreakdownRow[];
  periodLabel?: string;
  valueType?: 'currency' | 'number';
};

/** String path, or path + router state (state must be a separate Link prop, not inside `to`). */
type DetailLink = string | { path: string; state?: MetricDetailState };

function DashboardMetricCard({
  title,
  subtitle,
  icon,
  totalFormatted,
  breakdownRows,
  gradientClass,
  borderClass,
  iconClass,
  detailLink,
}: {
  title: string;
  subtitle?: string;
  icon: ReactNode;
  totalFormatted: string;
  breakdownRows: BreakdownRow[];
  gradientClass: string;
  borderClass: string;
  iconClass: string;
  detailLink?: DetailLink;
}) {
  const detailPath = typeof detailLink === 'string' ? detailLink : detailLink?.path;
  const detailState = typeof detailLink === 'object' ? detailLink?.state : undefined;

  return (
    <div className={`rounded-xl border p-5 ${gradientClass} ${borderClass}`}>
      <div className="flex items-center justify-between mb-2">
        <p className="text-sm font-medium text-gray-700">{title}</p>
        <div className="flex items-center gap-1.5">
          {detailPath ? (
            <Link
              to={detailPath}
              state={detailState}
              className="inline-flex items-center justify-center h-7 w-7 rounded-md hover:bg-white/70 text-gray-600 hover:text-gray-800"
              title="View details"
              aria-label={`View details for ${title}`}
            >
              <ArrowRight className="h-4 w-4" />
            </Link>
          ) : null}
          <span className={iconClass}>{icon}</span>
        </div>
      </div>
      {subtitle ? <p className="text-xs text-gray-600 mb-2 leading-snug">{subtitle}</p> : null}
      <p className="text-2xl sm:text-3xl font-bold text-gray-900 tabular-nums">{totalFormatted}</p>
      <div className="mt-4 pt-3 border-t border-gray-900/10 space-y-1.5 text-xs">
        {breakdownRows.length === 0 ? (
          <p className="text-gray-500">No breakdown rows.</p>
        ) : (
          breakdownRows.map((row) => (
            <div key={row.label} className="flex justify-between gap-2 text-gray-700">
              <span className="text-gray-600 shrink min-w-0">{row.label}</span>
              <span className="font-semibold text-gray-900 tabular-nums shrink-0">₹{formatNumber(row.amount, 2)}</span>
            </div>
          ))
        )}
      </div>
    </div>
  );
}

function StoreAmountList({
  title,
  rows,
  emptyMessage = 'No rows in this period.',
}: {
  title: string;
  rows: StoreAmountRow[];
  emptyMessage?: string;
}) {
  return (
    <div className="bg-white rounded-xl border border-gray-200 overflow-hidden">
      <div className="px-4 py-3 border-b border-gray-100 bg-gray-50">
        <p className="text-sm font-medium text-gray-700">{title}</p>
      </div>
      {rows.length === 0 ? (
        <p className="text-sm text-gray-500 p-4">{emptyMessage}</p>
      ) : (
        <ul className="divide-y divide-gray-100 max-h-[min(320px,45vh)] overflow-y-auto">
          {rows.map((row) => (
            <li key={row.store_id} className="flex items-center justify-between gap-3 px-4 py-2.5 text-sm">
              <div className="min-w-0">
                <p className="font-medium text-gray-900 truncate">{row.store_name}</p>
                <p className="text-gray-500 text-xs mt-0.5">{shopTypeLabel(row.shop_type)}</p>
              </div>
              <p className="font-semibold text-gray-900 tabular-nums shrink-0">₹{formatNumber(row.amount, 2)}</p>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

function CashStoreList({ title, rows }: { title: string; rows: CashStoreRow[] }) {
  return (
    <div className="bg-white rounded-xl border border-gray-200 overflow-hidden">
      <div className="px-4 py-3 border-b border-gray-100 bg-gray-50">
        <p className="text-sm font-medium text-gray-700">{title}</p>
      </div>
      {rows.length === 0 ? (
        <p className="text-sm text-gray-500 p-4">No cash in this period.</p>
      ) : (
        <ul className="divide-y divide-gray-100 max-h-[min(320px,45vh)] overflow-y-auto">
          {rows.map((row) => (
            <li key={row.store_id} className="px-4 py-2.5 text-sm">
              <div className="flex items-start justify-between gap-3">
                <div className="min-w-0">
                  <p className="font-medium text-gray-900 truncate">{row.store_name}</p>
                  <p className="text-gray-500 text-xs mt-0.5">{shopTypeLabel(row.shop_type)}</p>
                </div>
                <p className="font-semibold text-gray-900 tabular-nums shrink-0">₹{formatNumber(row.amount, 2)}</p>
              </div>
              <p className="text-xs text-gray-500 mt-1.5 leading-relaxed">
                Cash invoices ₹{formatNumber(row.from_invoice_cash ?? 0, 2)}
                <span className="mx-1">·</span>
                From mixed (cash leg) ₹{formatNumber(row.from_mixed_cash ?? 0, 2)}
              </p>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

function UpiStoreList({ title, rows }: { title: string; rows: UpiStoreRow[] }) {
  return (
    <div className="bg-white rounded-xl border border-gray-200 overflow-hidden">
      <div className="px-4 py-3 border-b border-gray-100 bg-gray-50">
        <p className="text-sm font-medium text-gray-700">{title}</p>
      </div>
      {rows.length === 0 ? (
        <p className="text-sm text-gray-500 p-4">No UPI in this period.</p>
      ) : (
        <ul className="divide-y divide-gray-100 max-h-[min(320px,45vh)] overflow-y-auto">
          {rows.map((row) => (
            <li key={row.store_id} className="px-4 py-2.5 text-sm">
              <div className="flex items-start justify-between gap-3">
                <div className="min-w-0">
                  <p className="font-medium text-gray-900 truncate">{row.store_name}</p>
                  <p className="text-gray-500 text-xs mt-0.5">{shopTypeLabel(row.shop_type)}</p>
                </div>
                <p className="font-semibold text-gray-900 tabular-nums shrink-0">₹{formatNumber(row.amount, 2)}</p>
              </div>
              <p className="text-xs text-gray-500 mt-1.5 leading-relaxed">
                UPI invoices ₹{formatNumber(row.from_invoice_upi ?? 0, 2)}
                <span className="mx-1">·</span>
                From mixed (UPI leg) ₹{formatNumber(row.from_mixed_upi ?? 0, 2)}
              </p>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

function PendingPurchaseItemStatsTable({
  rows,
}: {
  rows: PendingPurchaseItemStatsRow[];
}) {
  return (
    <div className="bg-white rounded-xl border border-gray-200 overflow-hidden max-w-4xl">
      <div className="px-4 py-3 border-b border-gray-100 bg-gray-50">
        <p className="text-sm font-medium text-gray-700">
          Pending item stats by store (all-time)
        </p>
      </div>
      {rows.length === 0 ? (
        <p className="text-sm text-gray-500 p-4">No pending invoice lines.</p>
      ) : (
        <div className="overflow-x-auto">
          <table className="w-full text-sm text-left">
            <thead>
              <tr className="border-b border-gray-100 bg-gray-50/80">
                <th className="px-4 py-2.5 font-medium text-gray-700">Store</th>
                <th className="px-4 py-2.5 font-medium text-gray-700">Shop</th>
                <th className="px-4 py-2.5 font-medium text-gray-700 text-right">Pending qty</th>
                <th className="px-4 py-2.5 font-medium text-gray-700 text-right">Product IDs</th>
                <th className="px-4 py-2.5 font-medium text-gray-700 text-right">Amount</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-gray-100">
              {rows.map((row) => (
                <tr key={row.store_id} className="hover:bg-gray-50/80">
                  <td className="px-4 py-2.5 font-medium text-gray-900">{row.store_name}</td>
                  <td className="px-4 py-2.5 text-gray-600">{shopTypeLabel(row.shop_type)}</td>
                  <td className="px-4 py-2.5 text-right tabular-nums">{formatNumber(row.pending_qty, 2)}</td>
                  <td className="px-4 py-2.5 text-right tabular-nums">{row.distinct_product_count}</td>
                  <td className="px-4 py-2.5 text-right tabular-nums font-semibold">₹{formatNumber(row.amount, 2)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}

export default function Dashboard() {
  const [user, setUser] = useState(auth.getUser());
  const { datePreset, dateFrom, dateTo, setListDateRange } = usePersistedListDateRange();
  const dateRange = { startDate: dateFrom, endDate: dateTo };

  const [unlocked, setUnlocked] = useState(false);
  const [pinDigits, setPinDigits] = useState<string[]>(() => Array(PIN_LENGTH).fill(''));
  const [pinError, setPinError] = useState('');
  const pinInputRefs = useRef<(HTMLInputElement | null)[]>([]);

  useEffect(() => {
    if (!user) {
      auth.loadUser().then((loadedUser) => setUser(loadedUser));
    }
  }, [user]);

  useEffect(() => {
    if (!unlocked) {
      const t = setTimeout(() => pinInputRefs.current[0]?.focus(), 0);
      return () => clearTimeout(t);
    }
  }, [unlocked]);

  const { data: dashboardData, isLoading } = useQuery({
    queryKey: ['dashboard-kpis-v18', dateFrom, dateTo],
    queryFn: async () => {
      const response = await reportsApi.dashboardKpis({
        date_from: dateFrom,
        date_to: dateTo,
      });
      return response.data as {
        period?: { from: string; to: string };
        wholesale_pending_cleared_billing_window?: { from: string; to: string };
        overall_profit_billing_period_window?: { from: string; to: string };
        kpis?: {
          total_cash?: number;
          total_upi?: number;
          total_credit?: number;
          cash_from_invoice_type_cash?: number;
          cash_from_mixed?: number;
          upi_from_invoice_type_upi?: number;
          upi_from_mixed?: number;
          manual_cash_total?: number;
          manual_upi_total?: number;
          cash_breakdown?: {
            retail_counter?: number;
            repair?: number;
            mix_cash?: number;
            manual_cash?: number;
            replacement_returns?: number;
          };
          online_breakdown?: {
            retail_counter?: number;
            repair?: number;
            mix_upi?: number;
            manual_upi?: number;
            replacement_returns?: number;
          };
          total_pending?: number;
          total_pending_yet_to_finalize_purchase?: number;
          pending_invoice_purchase_yet_to_finalize_total?: number;
          pending_invoice_purchase_yet_to_finalize_retail?: number;
          pending_invoice_purchase_yet_to_finalize_wholesale?: number;
          total_expenses?: number;
          total_inhand?: number;
          total_payments?: number;
          pending_invoice_purchase_total?: number;
          pending_invoice_purchase_retail?: number;
          pending_invoice_purchase_wholesale?: number;
          counter_profit?: number;
          wholesale_profit?: number;
          repair_profit?: number;
          overall_profit?: number;
          overall_profit_billing_period?: number;
          counter_profit_billing_period?: number;
          wholesale_profit_billing_period?: number;
          repair_profit_billing_period?: number;
          replacement_returns_total?: number;
          replacement_extra_profit?: number;
          replacement_items_count?: number;
          exchange_profit_total?: number;
          exchange_items_count?: number;
          stock_value?: number;
          defective_product_count?: number;
          defective_barcode_count?: number;
          defective_purchase_value?: number;
          defective_move_out_net_loss?: number;
          defective_move_out_net_period?: number;
          wholesale_pending_cleared_invoice_count?: number;
          wholesale_pending_cleared_selling_total?: number;
          wholesale_pending_cleared_purchase_cost_total?: number;
        };
        cash_by_store?: CashStoreRow[];
        upi_by_store?: UpiStoreRow[];
        credit_by_store?: StoreAmountRow[];
        total_pending_by_store?: StoreAmountRow[];
        total_pending_yet_to_finalize_by_store?: StoreAmountRow[];
        payments_by_method?: { payment_method: string; amount: number }[];
        expenses_by_payment_mode?: { payment_mode: string; amount: number }[];
        expenses_by_type?: { expense_type: string; amount: number }[];
        pending_purchase_by_store?: StoreAmountRow[];
        pending_purchase_item_stats_by_store?: PendingPurchaseItemStatsRow[];
        pending_purchase_yet_to_finalize_by_store?: StoreAmountRow[];
        counter_profit_by_store?: StoreAmountRow[];
        counter_profit_by_invoice_type?: { invoice_type: string; profit: number }[];
        repair_profit_by_invoice_type?: { invoice_type: string; profit: number }[];
        repair_profit_by_store?: StoreAmountRow[];
        manual_payments?: { name: string; cash_amount: number; upi_amount: number; note: string }[];
        wholesale_pending_cleared_by_month?: {
          period_start: string;
          period_end?: string;
          invoice_count: number;
          selling_total: number;
          purchase_cost_total: number;
        }[];
      };
    },
    enabled: unlocked,
    retry: false,
  });

  const clearPin = () => {
    setPinDigits(Array(PIN_LENGTH).fill(''));
    setPinError('');
    pinInputRefs.current[0]?.focus();
  };

  const handlePinChange = (index: number, value: string) => {
    const digit = value.replace(/\D/g, '').slice(-1);
    const next = [...pinDigits];
    next[index] = digit;
    setPinDigits(next);
    setPinError('');
    if (digit && index < PIN_LENGTH - 1) pinInputRefs.current[index + 1]?.focus();
    if (next.every(Boolean)) {
      const pin = next.join('');
      if (pin === DASHBOARD_PIN) {
        setUnlocked(true);
      } else {
        setPinError('Wrong PIN');
        clearPin();
      }
    }
  };

  const handlePinKeyDown = (e: React.KeyboardEvent<HTMLInputElement>) => {
    if (e.key === 'Backspace') {
      e.preventDefault();
      clearPin();
    }
  };

  const canAccessDashboard = user?.can_access_dashboard !== false;
  if (user && !canAccessDashboard) return <Navigate to="/" replace />;

  if (!unlocked) {
    return (
      <div className="min-h-screen bg-gray-100 flex items-center justify-center p-4">
        <div className="w-full max-w-sm bg-white rounded-2xl shadow-xl border border-gray-200 p-8">
          <div className="flex flex-col items-center">
            <div className="w-14 h-14 rounded-full bg-gray-100 flex items-center justify-center mb-6">
              <Lock className="h-7 w-7 text-gray-600" />
            </div>
            <h2 className="text-xl font-semibold text-gray-900 mb-1">Dashboard locked</h2>
            <p className="text-sm text-gray-500 mb-6">Enter 6-digit PIN</p>
            <div className="flex gap-2 justify-center mb-2">
              {Array.from({ length: PIN_LENGTH }, (_, i) => (
                <input
                  key={i}
                  ref={(el) => {
                    pinInputRefs.current[i] = el;
                  }}
                  type="password"
                  inputMode="numeric"
                  maxLength={1}
                  autoFocus={i === 0}
                  value={pinDigits[i]}
                  onChange={(e) => handlePinChange(i, e.target.value)}
                  onKeyDown={handlePinKeyDown}
                  className="w-14 h-14 text-center text-lg font-semibold border-2 rounded-xl focus:outline-none focus:ring-2 focus:ring-blue-500 focus:border-blue-500 border-gray-300"
                />
              ))}
            </div>
            {pinError ? <p className="text-sm text-red-600 font-medium mt-2">{pinError}</p> : null}
          </div>
        </div>
      </div>
    );
  }

  const kpis = dashboardData?.kpis ?? {};
  const totalCash = Number(kpis.total_cash ?? 0);
  const totalUpi = Number(kpis.total_upi ?? 0);
  const totalCredit = Number(kpis.total_credit ?? 0);
  const totalPending = Number(kpis.total_pending ?? 0);
  const totalExpenses = Number(kpis.total_expenses ?? 0);
  const totalInhand = Number(kpis.total_inhand ?? 0);
  const totalPosPayments = Number(kpis.total_payments ?? 0);
  const paymentsByMethod: { payment_method: string; amount: number }[] = Array.isArray(
    dashboardData?.payments_by_method,
  )
    ? dashboardData.payments_by_method
    : [];
  const expensesByPaymentMode: { payment_mode: string; amount: number }[] = Array.isArray(
    dashboardData?.expenses_by_payment_mode,
  )
    ? dashboardData.expenses_by_payment_mode
    : [];
  const expensesByType: { expense_type: string; amount: number }[] = Array.isArray(dashboardData?.expenses_by_type)
    ? dashboardData.expenses_by_type
    : [];
  const pendingPurchaseTotal = Number(kpis.pending_invoice_purchase_total ?? 0);
  const pendingPurchaseByStore: StoreAmountRow[] = Array.isArray(dashboardData?.pending_purchase_by_store)
    ? dashboardData.pending_purchase_by_store
    : [];
  const pendingPurchaseItemStatsByStore: PendingPurchaseItemStatsRow[] = Array.isArray(
    dashboardData?.pending_purchase_item_stats_by_store,
  )
    ? dashboardData.pending_purchase_item_stats_by_store
    : [];
  const counterProfit = Number(kpis.counter_profit ?? 0);
  const wholesaleProfit = Number(kpis.wholesale_profit ?? 0);
  const repairProfit = Number(kpis.repair_profit ?? 0);
  const overallProfit = Number(kpis.overall_profit ?? 0);
  const stockValue = Number(kpis.stock_value ?? 0);
  const defectiveProductCount = Number(kpis.defective_product_count ?? 0);
  const defectiveBarcodeCount = Number(kpis.defective_barcode_count ?? 0);
  const defectivePurchaseValue = Number(kpis.defective_purchase_value ?? 0);
  const defectiveMoveOutNetLoss = Number(kpis.defective_move_out_net_loss ?? 0);
  const defectiveMoveOutNetPeriod = Number(kpis.defective_move_out_net_period ?? 0);
  const cashByStore: CashStoreRow[] = Array.isArray(dashboardData?.cash_by_store)
    ? dashboardData.cash_by_store
    : [];
  const upiByStore: UpiStoreRow[] = Array.isArray(dashboardData?.upi_by_store)
    ? dashboardData.upi_by_store
    : [];
  const creditByStore: StoreAmountRow[] = Array.isArray(dashboardData?.credit_by_store)
    ? dashboardData.credit_by_store
    : [];
  const totalPendingByStore: StoreAmountRow[] = Array.isArray(dashboardData?.total_pending_by_store)
    ? dashboardData.total_pending_by_store
    : [];
  const totalPendingYtfByStore: StoreAmountRow[] = Array.isArray(
    dashboardData?.total_pending_yet_to_finalize_by_store,
  )
    ? dashboardData.total_pending_yet_to_finalize_by_store
    : [];
  const pendingPurchaseYtfByStore: StoreAmountRow[] = Array.isArray(
    dashboardData?.pending_purchase_yet_to_finalize_by_store,
  )
    ? dashboardData.pending_purchase_yet_to_finalize_by_store
    : [];
  const counterProfitByStore: StoreAmountRow[] = Array.isArray(dashboardData?.counter_profit_by_store)
    ? dashboardData.counter_profit_by_store
    : [];
  const repairProfitByStore: StoreAmountRow[] = Array.isArray(dashboardData?.repair_profit_by_store)
    ? dashboardData.repair_profit_by_store
    : [];
  const counterProfitByInvoiceType: { invoice_type: string; profit: number }[] = Array.isArray(
    dashboardData?.counter_profit_by_invoice_type,
  )
    ? dashboardData.counter_profit_by_invoice_type
    : [];
  const repairProfitByInvoiceType: { invoice_type: string; profit: number }[] = Array.isArray(
    dashboardData?.repair_profit_by_invoice_type,
  )
    ? dashboardData.repair_profit_by_invoice_type
    : [];
  const manualPayments: { name: string; cash_amount: number; upi_amount: number; note: string }[] = Array.isArray(
    dashboardData?.manual_payments,
  )
    ? dashboardData.manual_payments
    : [];
  const manualCashTotalKpi = Number(kpis.manual_cash_total ?? 0);
  const manualUpiTotalKpi = Number(kpis.manual_upi_total ?? 0);

  const cashBreakdown = kpis.cash_breakdown ?? {};
  const onlineBreakdown = kpis.online_breakdown ?? {};
  const pendingRetail = Number(kpis.pending_invoice_purchase_retail ?? 0);
  const pendingWholesale = Number(kpis.pending_invoice_purchase_wholesale ?? 0);
  const totalPendingYtfPurchase = Number(kpis.total_pending_yet_to_finalize_purchase ?? 0);
  const wholesaleClearedCount = Number(kpis.wholesale_pending_cleared_invoice_count ?? 0);
  const wholesaleClearedSelling = Number(kpis.wholesale_pending_cleared_selling_total ?? 0);
  const wholesaleClearedPurchase = Number(kpis.wholesale_pending_cleared_purchase_cost_total ?? 0);
  const wholesaleClearedProfit = wholesaleClearedSelling - wholesaleClearedPurchase;
  const wholesaleClearedByMonth = Array.isArray(dashboardData?.wholesale_pending_cleared_by_month)
    ? dashboardData.wholesale_pending_cleared_by_month
    : [];
  const overallProfitBilling = Number(kpis.overall_profit_billing_period ?? 0);
  const counterProfitBilling = Number(kpis.counter_profit_billing_period ?? 0);
  const wholesaleProfitBilling = Number(kpis.wholesale_profit_billing_period ?? 0);
  const repairProfitBilling = Number(kpis.repair_profit_billing_period ?? 0);
  const replacementExtraProfit = Number(kpis.replacement_extra_profit ?? 0);
  const replacementReturnsTotal = Number(kpis.replacement_returns_total ?? 0);
  const replacementItemsCount = Number(kpis.replacement_items_count ?? 0);
  const exchangeProfitTotal = Number(kpis.exchange_profit_total ?? 0);
  const exchangeItemsCount = Number(kpis.exchange_items_count ?? 0);
  const totalReplacementAndExchangeProfit = replacementExtraProfit + exchangeProfitTotal;
  const billingWindow = dashboardData?.overall_profit_billing_period_window;
  const wholesaleClearedBillingWindow = dashboardData?.wholesale_pending_cleared_billing_window;

  const counterProfitByTypeRows: BreakdownRow[] = counterProfitByInvoiceType.map((row) => ({
    label: counterInvoiceTypeLabel(row.invoice_type),
    amount: row.profit,
  }));
  const repairProfitByTypeRows: BreakdownRow[] = repairProfitByInvoiceType.map((row) => ({
    label: counterInvoiceTypeLabel(row.invoice_type),
    amount: row.profit,
  }));

  const { totalPendingCardRows, totalPendingCardHeadline } = (() => {
    const hasStrictPendingData =
      totalPending > 0 ||
      totalPendingYtfPurchase > 0 ||
      totalPendingByStore.length > 0 ||
      totalPendingYtfByStore.length > 0;
    if (!hasStrictPendingData) {
      return {
        totalPendingCardRows: [{ label: 'No draft + pending-type invoices in this period', amount: 0 }],
        totalPendingCardHeadline: 0,
      };
    }

    const useShopTypeRollup =
      totalPendingYtfByStore.length > 0 || totalPendingByStore.length > 0;

    if (useShopTypeRollup) {
      const ytfByType = sumAmountsByShopType(totalPendingYtfByStore);
      const invByType = sumAmountsByShopType(totalPendingByStore);
      const rows: BreakdownRow[] = [];
      for (const st of PENDING_ROLLUP_SHOP_TYPES) {
        rows.push({
          label: `Yet to finalize · ${shopTypeLabel(st)}`,
          amount: ytfByType[st] ?? 0,
        });
      }
      if ((ytfByType.other ?? 0) > 0) {
        rows.push({ label: 'Yet to finalize · Other', amount: ytfByType.other });
      }
      for (const st of PENDING_ROLLUP_SHOP_TYPES) {
        rows.push({
          label: `Invoice total · ${shopTypeLabel(st)}`,
          amount: invByType[st] ?? 0,
        });
      }
      if ((invByType.other ?? 0) > 0) {
        rows.push({ label: 'Invoice total · Other', amount: invByType.other });
      }
      const headline = rows.reduce((s, r) => s + Number(r.amount ?? 0), 0);
      return { totalPendingCardRows: rows, totalPendingCardHeadline: headline };
    }

    const rows: BreakdownRow[] = [];
    if (totalPendingYtfPurchase > 0) {
      rows.push({
        label: 'Yet to finalize (purchase unit × qty, paid = 0)',
        amount: totalPendingYtfPurchase,
      });
    }
    if (totalPending > 0) {
      rows.push({ label: 'Invoice total (all stores)', amount: totalPending });
    }
    const headline = totalPendingYtfPurchase + totalPending;
    return { totalPendingCardRows: rows, totalPendingCardHeadline: headline };
  })();

  const metricDetailsPath = '/dashboard/metric-details';
  const dashboardPeriodLabel =
    dateFrom === dateTo
      ? formatDateDDMMYYYY(dateFrom)
      : `${formatDateDDMMYYYY(dateFrom)} – ${formatDateDDMMYYYY(dateTo)}`;
  const metricDetailLink = (
    title: string,
    totalFormatted: string,
    breakdownRows: BreakdownRow[],
    subtitle?: string,
    valueType: 'currency' | 'number' = 'currency',
  ): DetailLink => ({
    path: metricDetailsPath,
    state: { title, totalFormatted, breakdownRows, subtitle, periodLabel: dashboardPeriodLabel, valueType },
  });

  const cashReplacementReturns = Number(cashBreakdown.replacement_returns ?? 0);
  const onlineReplacementReturns = Number(onlineBreakdown.replacement_returns ?? 0);
  const totalCashRows: BreakdownRow[] = [
    { label: 'Retail (counter) — cash invoices', amount: Number(cashBreakdown.retail_counter ?? 0) },
    {
      label: 'Repair — cash (status delivered, delivery date in range)',
      amount: Number(cashBreakdown.repair ?? 0),
    },
    { label: 'Mix cash (mixed-payment cash legs)', amount: Number(cashBreakdown.mix_cash ?? 0) },
    { label: 'Manual cash (ledger, no invoice)', amount: Number(cashBreakdown.manual_cash ?? 0) },
    ...(cashReplacementReturns !== 0
      ? [{ label: 'Replacement returns (cash refunds)', amount: cashReplacementReturns }]
      : []),
  ];
  const totalOnlineRows: BreakdownRow[] = [
    { label: 'Retail (counter) — UPI invoices', amount: Number(onlineBreakdown.retail_counter ?? 0) },
    {
      label: 'Repair — UPI (status delivered, delivery date in range)',
      amount: Number(onlineBreakdown.repair ?? 0),
    },
    { label: 'Mix UPI (mixed-payment UPI legs)', amount: Number(onlineBreakdown.mix_upi ?? 0) },
    { label: 'Manual UPI (ledger, no invoice)', amount: Number(onlineBreakdown.manual_upi ?? 0) },
    ...(onlineReplacementReturns !== 0
      ? [{ label: 'Replacement returns (UPI refunds)', amount: onlineReplacementReturns }]
      : []),
  ];
  const totalCreditRows: BreakdownRow[] =
    creditByStore.length > 0
      ? creditByStore.map((r) => ({
          label: `${r.store_name} (${shopTypeLabel(r.shop_type)})`,
          amount: r.amount,
        }))
      : [{ label: 'Σ credit invoices (by shop)', amount: totalCredit }];
  const totalExpenseRows: BreakdownRow[] = (() => {
    // Keep one grouping dimension at a time so row-total equals KPI total.
    if (expensesByPaymentMode.length > 0) {
      return expensesByPaymentMode.map((r) => ({
        label: `Payment mode · ${expensePaymentModeLabel(String(r.payment_mode || '').toUpperCase())}`,
        amount: Number(r.amount ?? 0),
      }));
    }
    if (expensesByType.length > 0) {
      return expensesByType.map((r) => ({
        label: `Expense type · ${r.expense_type || 'Other'}`,
        amount: Number(r.amount ?? 0),
      }));
    }
    return [{ label: 'Σ Expenses model (expense_date in range)', amount: totalExpenses }];
  })();
  const totalInHandRows: BreakdownRow[] = [
    { label: 'Total cash (this dashboard)', amount: totalCash },
    { label: 'Less: total expense', amount: -totalExpenses },
  ];
  const overallProfitRows: BreakdownRow[] = [
    { label: 'Retail (counter)', amount: counterProfit },
    { label: 'Wholesale', amount: wholesaleProfit },
    { label: 'Repair', amount: repairProfit },
  ];
  const overallProfitBillingRows: BreakdownRow[] = [
    { label: 'Retail (counter)', amount: counterProfitBilling },
    { label: 'Wholesale', amount: wholesaleProfitBilling },
    { label: 'Repair', amount: repairProfitBilling },
  ];
  const manualPaymentsRows: BreakdownRow[] = [
    { label: 'Cash', amount: manualCashTotalKpi },
    { label: 'UPI', amount: manualUpiTotalKpi },
  ];
  const overallPendingInvoiceRows: BreakdownRow[] = (() => {
    const rows: BreakdownRow[] = [
      { label: 'Retail', amount: pendingRetail },
      { label: 'Wholesale', amount: pendingWholesale },
    ];
    const otherShops = pendingPurchaseTotal - pendingRetail - pendingWholesale;
    if (otherShops > 0.005) {
      rows.push({ label: 'Repair / other shop types', amount: otherShops });
    }
    return rows;
  })();
  const totalStockValueRows: BreakdownRow[] = [
    { label: 'New + returned barcodes (available)', amount: stockValue },
  ];
  const defectiveProductRows: BreakdownRow[] = [
    { label: 'Products with ≥1 defective barcode', amount: defectiveProductCount },
  ];
  const defectiveUnitsRows: BreakdownRow[] = [
    { label: 'Barcodes tagged defective', amount: defectiveBarcodeCount },
  ];
  const defectiveStockValueRows: BreakdownRow[] = [
    { label: 'Σ purchase unit price (defective barcodes)', amount: defectivePurchaseValue },
  ];
  const defectiveMoveOutLossRows: BreakdownRow[] = [
    { label: 'All time: Σ (loss − adjustment)', amount: defectiveMoveOutNetLoss },
  ];
  const defectiveMoveOutPeriodRows: BreakdownRow[] = [
    { label: 'Move-outs in dashboard date range', amount: defectiveMoveOutNetPeriod },
  ];

  return (
    <div className="min-h-screen bg-gray-50 pb-8">
      <div className="bg-white border-b border-gray-200 sticky top-0 z-10 px-4 py-4 sm:px-6">
        <div className="flex flex-col sm:flex-row items-start sm:items-center justify-between gap-4">
          <div>
            <h1 className="text-2xl sm:text-3xl font-bold text-gray-900">Dashboard</h1>
            <p className="text-sm text-gray-500 mt-1 flex items-center gap-1">
              <Calendar className="h-3 w-3" />
              {dateFrom === dateTo
                ? formatDateDDMMYYYY(dateFrom)
                : `${formatDateDDMMYYYY(dateFrom)} – ${formatDateDDMMYYYY(dateTo)}`}
            </p>
          </div>
          <DateRangeSelector
            preset={datePreset}
            value={dateRange}
            onChange={setListDateRange}
            className="w-full sm:w-[360px]"
          />
        </div>
      </div>

      <div className="px-4 sm:px-6 pt-6 space-y-8">
        {isLoading ? (
          <div className="text-center py-12">
            <RefreshCw className="h-8 w-8 animate-spin mx-auto mb-4 text-gray-400" />
            <p className="text-gray-500">Loading dashboard…</p>
          </div>
        ) : (
          <>
            <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-6 gap-4">
              <DashboardMetricCard
                title="Total cash"
                subtitle="Repair shop amounts: delivered only, by delivery date in range."
                icon={<DollarSign className="h-5 w-5 text-green-700" />}
                totalFormatted={`₹${formatNumber(totalCash, 2)}`}
                gradientClass="bg-gradient-to-br from-green-50 to-green-100"
                borderClass="border-green-200"
                iconClass=""
                detailLink={metricDetailLink(
                  'Total cash',
                  `₹${formatNumber(totalCash, 2)}`,
                  totalCashRows,
                  'Repair shop amounts: delivered only, by delivery date in range.',
                )}
                breakdownRows={totalCashRows}
              />
              <DashboardMetricCard
                title="Total online"
                subtitle="Repair shop amounts: delivered only, by delivery date in range."
                icon={<CreditCard className="h-5 w-5 text-blue-700" />}
                totalFormatted={`₹${formatNumber(totalUpi, 2)}`}
                gradientClass="bg-gradient-to-br from-blue-50 to-blue-100"
                borderClass="border-blue-200"
                iconClass=""
                detailLink={metricDetailLink(
                  'Total online',
                  `₹${formatNumber(totalUpi, 2)}`,
                  totalOnlineRows,
                  'Repair shop amounts: delivered only, by delivery date in range.',
                )}
                breakdownRows={totalOnlineRows}
              />
              <DashboardMetricCard
                title="Total pending"
                icon={<Clock className="h-5 w-5 text-orange-800" />}
                totalFormatted={`₹${formatNumber(totalPendingCardHeadline, 2)}`}
                gradientClass="bg-gradient-to-br from-orange-50 to-orange-100"
                borderClass="border-orange-200"
                iconClass=""
                detailLink={metricDetailLink(
                  'Total pending',
                  `₹${formatNumber(totalPendingCardHeadline, 2)}`,
                  totalPendingCardRows,
                )}
                breakdownRows={totalPendingCardRows}
              />
              <DashboardMetricCard
                title="Total credit"
                subtitle="Repair shops: only delivered jobs, by delivery date in range. Other shops: invoice date in range."
                icon={<CreditCard className="h-5 w-5 text-violet-700" />}
                totalFormatted={`₹${formatNumber(totalCredit, 2)}`}
                gradientClass="bg-gradient-to-br from-violet-50 to-violet-100"
                borderClass="border-violet-200"
                iconClass=""
                detailLink={metricDetailLink(
                  'Total credit',
                  `₹${formatNumber(totalCredit, 2)}`,
                  totalCreditRows,
                  'Repair shops: only delivered jobs, by delivery date in range. Other shops: invoice date in range.',
                )}
                breakdownRows={totalCreditRows}
              />
              <DashboardMetricCard
                title="Total expense"
                icon={<TrendingDown className="h-5 w-5 text-red-700" />}
                totalFormatted={`₹${formatNumber(totalExpenses, 2)}`}
                gradientClass="bg-gradient-to-br from-red-50 to-red-100"
                borderClass="border-red-200"
                iconClass=""
                detailLink={metricDetailLink('Total expense', `₹${formatNumber(totalExpenses, 2)}`, totalExpenseRows)}
                breakdownRows={totalExpenseRows}
              />
              <DashboardMetricCard
                title="Total in-hand"
                icon={<Wallet className="h-5 w-5 text-emerald-700" />}
                totalFormatted={`₹${formatNumber(totalInhand, 2)}`}
                gradientClass="bg-gradient-to-br from-emerald-50 to-emerald-100"
                borderClass="border-emerald-200"
                iconClass=""
                detailLink={metricDetailLink('Total in-hand', `₹${formatNumber(totalInhand, 2)}`, totalInHandRows)}
                breakdownRows={totalInHandRows}
              />
            </div>

            <div>
              <h2 className="text-lg font-semibold text-gray-900 mb-4 flex items-center gap-2">
                <BarChart3 className="h-5 w-5 text-gray-600" />
                Profits
              </h2>
              <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
                <DashboardMetricCard
                  title="Counter profit (retail invoice)"
                  icon={<Store className="h-5 w-5 text-indigo-700" />}
                  totalFormatted={`₹${formatNumber(counterProfit, 2)}`}
                  gradientClass="bg-gradient-to-br from-indigo-50 to-indigo-100"
                  borderClass="border-indigo-200"
                  iconClass=""
                  detailLink={metricDetailLink(
                    'Counter profit (retail invoice)',
                    `₹${formatNumber(counterProfit, 2)}`,
                    counterProfitByTypeRows.length > 0
                      ? counterProfitByTypeRows
                      : [{ label: 'No counter profit in this period', amount: 0 }],
                  )}
                  breakdownRows={
                    counterProfitByTypeRows.length > 0
                      ? counterProfitByTypeRows
                      : [{ label: 'No counter profit in this period', amount: 0 }]
                  }
                />
                <DashboardMetricCard
                  title="Repair profit"
                  subtitle="Delivered: delivery date in range. Done: invoice created or repair updated in range."
                  icon={<Wrench className="h-5 w-5 text-purple-700" />}
                  totalFormatted={`₹${formatNumber(repairProfit, 2)}`}
                  gradientClass="bg-gradient-to-br from-purple-50 to-purple-100"
                  borderClass="border-purple-200"
                  iconClass=""
                  detailLink={metricDetailLink(
                    'Repair profit',
                    `₹${formatNumber(repairProfit, 2)}`,
                    repairProfitByTypeRows.length > 0
                      ? repairProfitByTypeRows
                      : [{ label: 'No repair profit in this period', amount: 0 }],
                    'Delivered: delivery date in range. Done: invoice created or repair updated in range.',
                  )}
                  breakdownRows={
                    repairProfitByTypeRows.length > 0
                      ? repairProfitByTypeRows
                      : [{ label: 'No repair profit in this period', amount: 0 }]
                  }
                />
                <DashboardMetricCard
                  title="Overall profit (selected period)"
                  icon={<BarChart3 className="h-5 w-5 text-teal-700" />}
                  totalFormatted={`₹${formatNumber(overallProfit, 2)}`}
                  gradientClass="bg-gradient-to-br from-teal-50 to-teal-100"
                  borderClass="border-teal-200"
                  iconClass=""
                  detailLink={metricDetailLink(
                    'Overall profit (selected period)',
                    `₹${formatNumber(overallProfit, 2)}`,
                    overallProfitRows,
                  )}
                  breakdownRows={overallProfitRows}
                />
                <DashboardMetricCard
                  title="Overall profit (11th → 10th month)"
                  subtitle={
                    billingWindow
                      ? `${formatDateDDMMYYYY(billingWindow.from)} – ${formatDateDDMMYYYY(billingWindow.to)}`
                      : undefined
                  }
                  icon={<Calendar className="h-5 w-5 text-teal-800" />}
                  totalFormatted={`₹${formatNumber(overallProfitBilling, 2)}`}
                  gradientClass="bg-gradient-to-br from-sky-50 to-sky-100"
                  borderClass="border-sky-200"
                  iconClass=""
                  detailLink="/dashboard/overall-profit-billing-details"
                  breakdownRows={overallProfitBillingRows}
                />
                <DashboardMetricCard
                  title="Replacement & Exchange Profit"
                  subtitle={`${replacementItemsCount} return(s) · ${exchangeItemsCount} swap(s) · Credit: ₹${formatNumber(replacementReturnsTotal, 2)}`}
                  icon={<BarChart3 className="h-5 w-5 text-indigo-700" />}
                  totalFormatted={`₹${formatNumber(totalReplacementAndExchangeProfit, 2)}`}
                  gradientClass="bg-gradient-to-br from-indigo-50 to-purple-100"
                  borderClass="border-indigo-200"
                  iconClass=""
                  breakdownRows={[
                    { label: 'Return Extra Kept (Sold − Accepted)', amount: replacementExtraProfit },
                    { label: 'Change-to-Change Swap Profit', amount: exchangeProfitTotal },
                  ]}
                />
              </div>
              <div className="grid grid-cols-1 md:grid-cols-2 gap-4 max-w-5xl mt-4">
                <StoreAmountList
                  title="Counter profit by store"
                  rows={counterProfitByStore}
                  emptyMessage="No counter profit in this period."
                />
                <StoreAmountList
                  title="Repair profit by store"
                  rows={repairProfitByStore}
                  emptyMessage="No repair profit in this period."
                />
              </div>
            </div>

            {SHOW_MANUAL_POS_PAYMENTS_SECTION ? (
              <div>
                <h2 className="text-lg font-semibold text-gray-900 mb-4 flex items-center gap-2">
                  <Coins className="h-5 w-5 text-gray-600" />
                  Manual / POS payments
                </h2>
                <div className="grid grid-cols-1 md:grid-cols-2 gap-4 max-w-4xl">
                  <div className="bg-gradient-to-br from-amber-50 to-amber-100 border-amber-200 rounded-xl border p-5">
                    <div className="flex items-center justify-between mb-2">
                      <p className="text-sm font-medium text-gray-700">POS payments (all methods)</p>
                      <Coins className="h-5 w-5 text-amber-800" />
                    </div>
                    <p className="text-3xl font-bold text-gray-900">₹{formatNumber(totalPosPayments, 2)}</p>
                    <p className="text-xs text-gray-600 mt-2">Payment rows linked to invoices (period)</p>
                  </div>
                  <div className="bg-white rounded-xl border border-gray-200 overflow-hidden">
                    <div className="px-4 py-3 border-b border-gray-100 bg-gray-50">
                      <p className="text-sm font-medium text-gray-700">By payment method</p>
                    </div>
                    {paymentsByMethod.length === 0 ? (
                      <p className="text-sm text-gray-500 p-4">No payment rows in this period.</p>
                    ) : (
                      <ul className="divide-y divide-gray-100">
                        {paymentsByMethod.map((row) => (
                          <li
                            key={row.payment_method}
                            className="flex items-center justify-between gap-3 px-4 py-2.5 text-sm"
                          >
                            <span className="font-medium text-gray-800">
                              {paymentMethodLabel(row.payment_method)}
                            </span>
                            <span className="font-semibold text-gray-900 tabular-nums">
                              ₹{formatNumber(row.amount, 2)}
                            </span>
                          </li>
                        ))}
                      </ul>
                    )}
                  </div>
                </div>
              </div>
            ) : null}

            <div>
              <h2 className="text-lg font-semibold text-gray-900 mb-4 flex items-center gap-2">
                <Wallet className="h-5 w-5 text-gray-600" />
                Manual payments (ledger, no invoice)
              </h2>
              <DashboardMetricCard
                title="Manual payments total"
                icon={<Wallet className="h-5 w-5 text-amber-800" />}
                totalFormatted={`₹${formatNumber(manualCashTotalKpi + manualUpiTotalKpi, 2)}`}
                gradientClass="bg-gradient-to-br from-stone-50 to-stone-100"
                borderClass="border-stone-200"
                iconClass=""
                detailLink={metricDetailLink(
                  'Manual payments total',
                  `₹${formatNumber(manualCashTotalKpi + manualUpiTotalKpi, 2)}`,
                  manualPaymentsRows,
                )}
                breakdownRows={manualPaymentsRows}
              />
              <div className="mt-4 bg-white rounded-xl border border-gray-200 overflow-hidden max-w-5xl">
                <div className="px-4 py-3 border-b border-gray-100 bg-gray-50">
                  <p className="text-sm font-medium text-gray-700">Detail (name, amounts, note)</p>
                </div>
                <div className="overflow-x-auto">
                  <table className="w-full text-sm text-left">
                    <thead>
                      <tr className="border-b border-gray-100 bg-gray-50/80">
                        <th className="px-4 py-2.5 font-medium text-gray-700">Name</th>
                        <th className="px-4 py-2.5 font-medium text-gray-700 text-right">Cash</th>
                        <th className="px-4 py-2.5 font-medium text-gray-700 text-right">UPI</th>
                        <th className="px-4 py-2.5 font-medium text-gray-700">Note</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-gray-100">
                      {manualPayments.length === 0 ? (
                        <tr>
                          <td colSpan={4} className="px-4 py-6 text-gray-500 text-center">
                            No manual ledger credits in this period.
                          </td>
                        </tr>
                      ) : (
                        manualPayments.map((row, idx) => (
                          <tr key={`${row.name}-${idx}`} className="hover:bg-gray-50/80">
                            <td className="px-4 py-2.5 font-medium text-gray-900">{row.name}</td>
                            <td className="px-4 py-2.5 text-right tabular-nums">₹{formatNumber(row.cash_amount, 2)}</td>
                            <td className="px-4 py-2.5 text-right tabular-nums">₹{formatNumber(row.upi_amount, 2)}</td>
                            <td className="px-4 py-2.5 text-gray-600 max-w-md whitespace-pre-wrap break-words">
                              {row.note || '—'}
                            </td>
                          </tr>
                        ))
                      )}
                    </tbody>
                  </table>
                </div>
              </div>
            </div>

            <div>
              <h2 className="text-lg font-semibold text-gray-900 mb-4 flex items-center gap-2">
                <ClipboardList className="h-5 w-5 text-gray-600" />
                Overall pending invoice amount
              </h2>
              <div className="grid grid-cols-1 md:grid-cols-2 gap-4 max-w-4xl">
                <DashboardMetricCard
                  title="Overall pending (matches Invoices page)"
                  subtitle="All-time non-repair invoices with type pending. Uses invoice total (same basis as Invoices page pending amount)."
                  icon={<ClipboardList className="h-5 w-5 text-orange-800" />}
                  totalFormatted={`₹${formatNumber(pendingPurchaseTotal, 2)}`}
                  gradientClass="bg-gradient-to-br from-orange-50 to-orange-100"
                  borderClass="border-orange-200"
                  iconClass=""
                  detailLink="/dashboard/overall-pending-invoice-details"
                  breakdownRows={overallPendingInvoiceRows}
                />
                <div className="min-h-0 space-y-4">
                  <StoreAmountList
                    title="By store (all pending, invoice total)"
                    rows={pendingPurchaseByStore}
                    emptyMessage="No pending invoice lines."
                  />
                  <StoreAmountList
                    title="By store (fully unpaid pending, paid_amount = 0)"
                    rows={pendingPurchaseYtfByStore}
                    emptyMessage="No unpaid pending lines."
                  />
                </div>
              </div>
              <div className="mt-4">
                <PendingPurchaseItemStatsTable rows={pendingPurchaseItemStatsByStore} />
              </div>
            </div>

            <div>
              <h2 className="text-lg font-semibold text-gray-900 mb-4 flex items-center gap-2">
                <TrendingUp className="h-5 w-5 text-gray-600" />
                Wholesale: pending cleared in this period
              </h2>
              <p className="text-sm text-gray-600 max-w-3xl mb-4">
                When draft pending invoices get final prices and move to credit (or cash / UPI / mixed), we record the
                time once (not invoice creation date). Numbers below use the{' '}
                <span className="font-medium text-gray-800">billing window that contains the end date</span> of your
                range (11th → 10th next month — same rule as overall profit). Example: with range ending 5 Apr, cleared
                totals include every clearance from 11 Mar through 10 Apr.
              </p>
              {wholesaleClearedBillingWindow?.from && wholesaleClearedBillingWindow?.to ? (
                <p className="text-sm font-medium text-gray-800 mb-4">
                  Applied billing window:{' '}
                  {formatDateDDMMYYYY(wholesaleClearedBillingWindow.from)} –{' '}
                  {formatDateDDMMYYYY(wholesaleClearedBillingWindow.to)}
                </p>
              ) : null}
              <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-4 gap-4 max-w-6xl mb-6">
                <DashboardMetricCard
                  title="Invoices cleared"
                  icon={<TrendingUp className="h-5 w-5 text-emerald-800" />}
                  totalFormatted={String(wholesaleClearedCount)}
                  gradientClass="bg-gradient-to-br from-emerald-50 to-emerald-100"
                  borderClass="border-emerald-200"
                  iconClass=""
                  detailLink="/dashboard/wholesale-pending-cleared-details"
                  breakdownRows={[
                    {
                      label: 'Wholesale stores (billing window above)',
                      amount: wholesaleClearedCount,
                    },
                  ]}
                />
                <DashboardMetricCard
                  title="Selling total cleared"
                  subtitle="Σ invoice total at clearance"
                  icon={<Coins className="h-5 w-5 text-amber-800" />}
                  totalFormatted={`₹${formatNumber(wholesaleClearedSelling, 2)}`}
                  gradientClass="bg-gradient-to-br from-amber-50 to-amber-100"
                  borderClass="border-amber-200"
                  iconClass=""
                  detailLink={metricDetailLink(
                    'Selling total cleared',
                    `₹${formatNumber(wholesaleClearedSelling, 2)}`,
                    [{ label: 'Matches ledger / credit face value', amount: wholesaleClearedSelling }],
                    'Σ invoice total at clearance',
                  )}
                  breakdownRows={[{ label: 'Matches ledger / credit face value', amount: wholesaleClearedSelling }]}
                />
                <DashboardMetricCard
                  title="Purchase cost cleared"
                  subtitle="Same line basis as overall pending"
                  icon={<ClipboardList className="h-5 w-5 text-orange-800" />}
                  totalFormatted={`₹${formatNumber(wholesaleClearedPurchase, 2)}`}
                  gradientClass="bg-gradient-to-br from-orange-50 to-orange-100"
                  borderClass="border-orange-200"
                  iconClass=""
                  detailLink={metricDetailLink(
                    'Purchase cost cleared',
                    `₹${formatNumber(wholesaleClearedPurchase, 2)}`,
                    [{ label: 'Barcode / purchase_price × qty', amount: wholesaleClearedPurchase }],
                    'Same line basis as overall pending',
                  )}
                  breakdownRows={[{ label: 'Barcode / purchase_price × qty', amount: wholesaleClearedPurchase }]}
                />
                <DashboardMetricCard
                  title="Profit"
                  subtitle="Selling total cleared − purchase cost cleared (calculated in browser for this window)"
                  icon={<Wallet className="h-5 w-5 text-emerald-900" />}
                  totalFormatted={`₹${formatNumber(wholesaleClearedProfit, 2)}`}
                  gradientClass="bg-gradient-to-br from-emerald-50 to-emerald-100"
                  borderClass="border-emerald-200"
                  iconClass=""
                  detailLink={metricDetailLink(
                    'Profit',
                    `₹${formatNumber(wholesaleClearedProfit, 2)}`,
                    [
                      { label: 'Selling total cleared', amount: wholesaleClearedSelling },
                      { label: 'Less: purchase cost cleared', amount: -wholesaleClearedPurchase },
                    ],
                    'Selling total cleared − purchase cost cleared (calculated in browser for this window)',
                  )}
                  breakdownRows={[
                    { label: 'Selling total cleared', amount: wholesaleClearedSelling },
                    { label: 'Less: purchase cost cleared', amount: -wholesaleClearedPurchase },
                  ]}
                />
              </div>
              <div className="bg-white rounded-xl border border-gray-200 overflow-hidden max-w-5xl">
                <div className="px-4 py-3 border-b border-gray-100 bg-gray-50">
                  <p className="text-sm font-medium text-gray-700">By billing month (11th → 10th)</p>
                </div>
                {wholesaleClearedByMonth.length === 0 ? (
                  <p className="text-sm text-gray-500 p-4">
                    No wholesale pending clearances in this range (or historical invoices before this tracking shipped).
                  </p>
                ) : (
                  <div className="overflow-x-auto">
                    <table className="w-full text-sm text-left">
                      <thead>
                        <tr className="border-b border-gray-100 bg-gray-50/80">
                          <th className="px-4 py-2.5 font-medium text-gray-700">Billing period</th>
                          <th className="px-4 py-2.5 font-medium text-gray-700 text-right">Invoices</th>
                          <th className="px-4 py-2.5 font-medium text-gray-700 text-right">Selling total</th>
                          <th className="px-4 py-2.5 font-medium text-gray-700 text-right">Purchase cost</th>
                          <th className="px-4 py-2.5 font-medium text-gray-700 text-right">Profit</th>
                          <th
                            className="px-4 py-2.5 font-medium text-gray-700 min-w-[140px]"
                            title="Bar length compares this row’s selling total to the largest selling total in this table (purely visual; not an extra rupee amount)."
                          >
                            Selling vs max in table
                          </th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-gray-100">
                        {(() => {
                          const maxSell = Math.max(
                            ...wholesaleClearedByMonth.map((r) => Number(r.selling_total ?? 0)),
                            1,
                          );
                          return wholesaleClearedByMonth.map((row) => {
                            const sell = Number(row.selling_total ?? 0);
                            const purchase = Number(row.purchase_cost_total ?? 0);
                            const profit = sell - purchase;
                            const pct = Math.min(100, Math.round((sell / maxSell) * 100));
                            return (
                              <tr
                                key={`${row.period_start}-${row.period_end ?? ''}`}
                                className="hover:bg-gray-50/80"
                              >
                                <td className="px-4 py-2.5 font-medium text-gray-900">
                                  {formatWholesaleBillingPeriodLabel(row)}
                                </td>
                                <td className="px-4 py-2.5 text-right tabular-nums">{row.invoice_count}</td>
                                <td className="px-4 py-2.5 text-right tabular-nums">
                                  ₹{formatNumber(sell, 2)}
                                </td>
                                <td className="px-4 py-2.5 text-right tabular-nums">
                                  ₹{formatNumber(purchase, 2)}
                                </td>
                                <td
                                  className={`px-4 py-2.5 text-right tabular-nums ${
                                    profit < 0 ? 'text-red-700' : 'text-gray-900'
                                  }`}
                                >
                                  ₹{formatNumber(profit, 2)}
                                </td>
                                <td className="px-4 py-2.5">
                                  <div className="h-2 rounded-full bg-gray-100 overflow-hidden">
                                    <div
                                      className="h-full rounded-full bg-amber-500/90"
                                      style={{ width: `${pct}%` }}
                                    />
                                  </div>
                                </td>
                              </tr>
                            );
                          });
                        })()}
                      </tbody>
                      {wholesaleClearedByMonth.length > 0 ? (
                        <tfoot>
                          {(() => {
                            let inv = 0;
                            let sellSum = 0;
                            let purchaseSum = 0;
                            for (const row of wholesaleClearedByMonth) {
                              inv += Number(row.invoice_count ?? 0);
                              sellSum += Number(row.selling_total ?? 0);
                              purchaseSum += Number(row.purchase_cost_total ?? 0);
                            }
                            const profitSum = sellSum - purchaseSum;
                            return (
                              <tr className="border-t-2 border-gray-200 bg-gray-50 font-semibold text-gray-900">
                                <td className="px-4 py-2.5">Total</td>
                                <td className="px-4 py-2.5 text-right tabular-nums">{inv}</td>
                                <td className="px-4 py-2.5 text-right tabular-nums">
                                  ₹{formatNumber(sellSum, 2)}
                                </td>
                                <td className="px-4 py-2.5 text-right tabular-nums">
                                  ₹{formatNumber(purchaseSum, 2)}
                                </td>
                                <td
                                  className={`px-4 py-2.5 text-right tabular-nums ${
                                    profitSum < 0 ? 'text-red-700' : ''
                                  }`}
                                >
                                  ₹{formatNumber(profitSum, 2)}
                                </td>
                                <td className="px-4 py-2.5" aria-hidden />
                              </tr>
                            );
                          })()}
                        </tfoot>
                      ) : null}
                    </table>
                  </div>
                )}
              </div>
            </div>

            <div>
              <h2 className="text-lg font-semibold text-gray-900 mb-4 flex items-center gap-2">
                <Package className="h-5 w-5 text-gray-600" />
                Stock and defective
              </h2>
              <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-6 gap-4">
                <DashboardMetricCard
                  title="Total stock value"
                  icon={<Package className="h-5 w-5 text-slate-700" />}
                  totalFormatted={`₹${formatNumber(stockValue, 2)}`}
                  gradientClass="bg-gradient-to-br from-slate-50 to-slate-100"
                  borderClass="border-slate-200"
                  iconClass=""
                  detailLink={metricDetailLink('Total stock value', `₹${formatNumber(stockValue, 2)}`, totalStockValueRows)}
                  breakdownRows={totalStockValueRows}
                />
                <DashboardMetricCard
                  title="Defective products"
                  subtitle="Products with ≥1 defective barcode"
                  icon={<Package className="h-5 w-5 text-red-700" />}
                  totalFormatted={formatNumber(defectiveProductCount, 0)}
                  gradientClass="bg-gradient-to-br from-red-50 to-red-100"
                  borderClass="border-red-200"
                  iconClass=""
                  detailLink={metricDetailLink(
                    'Defective products',
                    formatNumber(defectiveProductCount, 0),
                    defectiveProductRows,
                    'Products with ≥1 defective barcode',
                    'number',
                  )}
                  breakdownRows={defectiveProductRows}
                />
                <DashboardMetricCard
                  title="Defective units"
                  subtitle="Barcodes tagged defective"
                  icon={<Package className="h-5 w-5 text-rose-700" />}
                  totalFormatted={formatNumber(defectiveBarcodeCount, 0)}
                  gradientClass="bg-gradient-to-br from-rose-50 to-rose-100"
                  borderClass="border-rose-200"
                  iconClass=""
                  detailLink={metricDetailLink(
                    'Defective units',
                    formatNumber(defectiveBarcodeCount, 0),
                    defectiveUnitsRows,
                    'Barcodes tagged defective',
                    'number',
                  )}
                  breakdownRows={defectiveUnitsRows}
                />
                <DashboardMetricCard
                  title="Defective stock value"
                  subtitle={`${defectiveBarcodeCount} barcode(s) tagged defective`}
                  icon={<Coins className="h-5 w-5 text-orange-800" />}
                  totalFormatted={`₹${formatNumber(defectivePurchaseValue, 2)}`}
                  gradientClass="bg-gradient-to-br from-orange-50 to-orange-100"
                  borderClass="border-orange-200"
                  iconClass=""
                  detailLink={metricDetailLink(
                    'Defective stock value',
                    `₹${formatNumber(defectivePurchaseValue, 2)}`,
                    defectiveStockValueRows,
                    `${defectiveBarcodeCount} barcode(s) tagged defective`,
                  )}
                  breakdownRows={defectiveStockValueRows}
                />
                <DashboardMetricCard
                  title="Total loss (move-outs)"
                  subtitle="All time: Σ (loss − adjustment)"
                  icon={<TrendingDown className="h-5 w-5 text-yellow-800" />}
                  totalFormatted={`₹${formatNumber(defectiveMoveOutNetLoss, 2)}`}
                  gradientClass="bg-gradient-to-br from-yellow-50 to-yellow-100"
                  borderClass="border-yellow-200"
                  iconClass=""
                  detailLink={metricDetailLink(
                    'Total loss (move-outs)',
                    `₹${formatNumber(defectiveMoveOutNetLoss, 2)}`,
                    defectiveMoveOutLossRows,
                    'All time: Σ (loss − adjustment)',
                  )}
                  breakdownRows={defectiveMoveOutLossRows}
                />
                <DashboardMetricCard
                  title="Product sent (move-out net, period)"
                  subtitle="Move-outs in dashboard date range"
                  icon={<Truck className="h-5 w-5 text-cyan-800" />}
                  totalFormatted={`₹${formatNumber(defectiveMoveOutNetPeriod, 2)}`}
                  gradientClass="bg-gradient-to-br from-cyan-50 to-cyan-100"
                  borderClass="border-cyan-200"
                  iconClass=""
                  detailLink={metricDetailLink(
                    'Product sent (move-out net, period)',
                    `₹${formatNumber(defectiveMoveOutNetPeriod, 2)}`,
                    defectiveMoveOutPeriodRows,
                    'Move-outs in dashboard date range',
                  )}
                  breakdownRows={defectiveMoveOutPeriodRows}
                />
              </div>
            </div>

            <div>
              <h2 className="text-lg font-semibold text-gray-900 mb-4 flex items-center gap-2">
                <Store className="h-5 w-5 text-gray-600" />
                By store
              </h2>
              <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
                <CashStoreList title="Cash by store (invoices + mixed legs)" rows={cashByStore} />
                <UpiStoreList title="UPI by store (invoices + mixed legs)" rows={upiByStore} />
              </div>
              <div className="mt-4 max-w-2xl">
                <StoreAmountList
                  title="Credit by store (Σ invoice total, type credit)"
                  rows={creditByStore}
                  emptyMessage="No credit invoices in this period."
                />
              </div>
            </div>
          </>
        )}
      </div>
    </div>
  );
}
