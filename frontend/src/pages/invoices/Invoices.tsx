import { useQuery, useMutation, useQueryClient, keepPreviousData } from '@tanstack/react-query';
import { useState, useEffect, useRef } from 'react';
import { posApi, catalogApi } from '../../lib/api';
import { auth } from '../../lib/auth';
import { toast } from '../../lib/toast';
import { addCartTab, getUsernameFromToken, setActiveTab, saveTradeInsByCart, loadTradeInsByCart } from '../../lib/cartStorage';
import {
  FileText,
  Search,
  Filter,
  Eye,
  ShoppingCart,
  CheckCircle,
  Coins,
  Clock,
  Store,
  ChevronDown,
  Loader2,
  BarChart3,
  ArrowLeftRight,
} from 'lucide-react';
import { useNavigate, useSearchParams } from 'react-router-dom';
import { DateRangePreset, formatAppDate, formatNumber, isMtShopCustomer, MT_SHOP_BADGE_CLASS, MT_SHOP_MOBILE_CARD_CLASS, MT_SHOP_TABLE_ROW_CLASS } from '../../lib/utils';
import { readPersistedListDateRange, writePersistedListDateRange } from '../../lib/listDateRangePersistence';
import PageHeader from '../../components/ui/PageHeader';
import Card from '../../components/ui/Card';
import Table, { TableRow, TableCell } from '../../components/ui/Table';
import Input from '../../components/ui/Input';
import Select from '../../components/ui/Select';
import DateRangeSelector from '../../components/ui/DateRangeSelector';
import EmojiFilterBar from '../../components/ui/EmojiFilterBar';
import LoadingState from '../../components/ui/LoadingState';
import EmptyState from '../../components/ui/EmptyState';
import ErrorState from '../../components/ui/ErrorState';
import Button from '../../components/ui/Button';
import Pagination from '../../components/ui/Pagination';
import { InvoiceCustomerWithTags } from '../../components/invoices/InvoiceTagEditor';
import InvoiceDeliveryReport from '../../components/invoices/InvoiceDeliveryReport';
import type { InvoiceTag } from '../../lib/invoiceTags';

interface ExchangeSnapshot {
  invoice_item_id?: number;
  old_product_name?: string | null;
  new_product_name?: string | null;
  old_barcode?: string | null;
  new_barcode?: string | null;
  original_sale_unit_price?: string | number | null;
  charge_unit_price?: string | number | null;
  purchase_cost?: string | number | null;
  exchange_profit?: string | number | null;
  replacement_date?: string | null;
  original_purchase_date?: string | null;
}

interface Invoice {
  id: number;
  invoice_number: string;
  store: number;
  store_name?: string;
  customer: number | null;
  customer_name: string | null;
  customer_group_name?: string | null;
  status: string;
  invoice_type: string;
  is_replacement_return?: boolean;
  exchange_snapshots?: ExchangeSnapshot[];
  replacement_date?: string | null;
  subtotal: string;
  discount_amount: string;
  tax_amount: string;
  total: string;
  display_total?: string | number;
  computed_total?: string | number;
  computed_paid?: string | number;
  sold_quantity?: string | number;
  replacement_summary?: {
    total_credit?: string | number;
    historical_total?: string | number;
    adjusted_total?: string | number;
    total_cost_credit?: string | number;
    historical_cost_total?: string | number;
    adjusted_cost_total?: string | number;
    lines_count?: number;
  } | null;
  paid_amount: string;
  due_amount: string;
  created_at: string;
  created_by: number | null;
  is_edited?: boolean;
  edited_on?: string | null;
  repair?: { id: number; [key: string]: unknown } | null;
  tags?: InvoiceTag[];
  items?: InvoiceItem[];
}

interface InvoiceItem {
  quantity?: string | number | null;
  unit_price?: string | number | null;
  manual_unit_price?: string | number | null;
  line_total?: string | number | null;
  product_purchase_price?: string | number | null;
  product_selling_price?: string | number | null;
}

const INVOICES_LIST_STATE_KEY = 'invoices:list-state:v1';

type InvoicesListState = {
  search: string;
  invoiceTypeFilter: string;
  showReplacement: boolean;
  showExchange: boolean;
  datePreset: DateRangePreset;
  dateRange: { startDate: string; endDate: string };
  selectedStoreId: number | null;
  currentPage: number;
};

const readPersistedInvoicesListState = (): InvoicesListState | null => {
  if (typeof window === 'undefined') return null;
  try {
    const raw = window.sessionStorage.getItem(INVOICES_LIST_STATE_KEY);
    if (!raw) return null;
    const parsed = JSON.parse(raw) as Partial<InvoicesListState>;
    const preset = parsed.datePreset;
    const safePreset: DateRangePreset =
      preset === 'one_day' || preset === 'last_7_days' || preset === 'last_30_days' || preset === 'custom'
        ? preset
        : 'custom';
    return {
      search: typeof parsed.search === 'string' ? parsed.search : '',
      invoiceTypeFilter: typeof parsed.invoiceTypeFilter === 'string' ? parsed.invoiceTypeFilter : '',
      showReplacement: typeof parsed.showReplacement === 'boolean' ? parsed.showReplacement : false,
      showExchange: typeof parsed.showExchange === 'boolean' ? parsed.showExchange : false,
      datePreset: safePreset,
      dateRange: {
        startDate: typeof parsed.dateRange?.startDate === 'string' ? parsed.dateRange.startDate : '',
        endDate: typeof parsed.dateRange?.endDate === 'string' ? parsed.dateRange.endDate : '',
      },
      selectedStoreId:
        typeof parsed.selectedStoreId === 'number' && Number.isFinite(parsed.selectedStoreId)
          ? parsed.selectedStoreId
          : null,
      currentPage:
        typeof parsed.currentPage === 'number' && Number.isFinite(parsed.currentPage) && parsed.currentPage > 0
          ? parsed.currentPage
          : 1,
    };
  } catch {
    return null;
  }
};

const parseAmount = (value: unknown) => {
  const parsed = parseFloat(String(value ?? '0'));
  return Number.isFinite(parsed) ? parsed : 0;
};

const formatSignedINR = (value: number) =>
  value < 0 ? `-₹${formatNumber(Math.abs(value))}` : `₹${formatNumber(value)}`;

const invoiceDisplayPaid = (invoice: Invoice) =>
  parseAmount(invoice.computed_paid);

const invoiceDisplayTotal = (invoice: Invoice) =>
  parseAmount(invoice.computed_total);

const invoiceTypeLabel: Record<string, string> = {
  cash: 'Cash',
  upi: 'UPI',
  pending: 'Pending',
  credit: 'Credit',
  defective: 'Defective',
  mixed: 'Mixed',
  repair: 'Repair',
  pos_repair: 'Repair',
};
const invoiceStatusLabel: Record<string, string> = {
  draft: 'Draft',
  paid: 'Paid',
  partial: 'Partially Paid',
  credit: 'Credit',
  void: 'Void',
};
const getInvoiceTypeLabel = (type: string) =>
  invoiceTypeLabel[String(type || '').toLowerCase()] || type || 'Cash';

const QUANTITY_TYPE_ORDER = ['cash', 'upi', 'mixed', 'credit', 'pending'];

const formatQuantity = (value: number) => formatNumber(value, 3);

/** Product quantities for the same invoices that feed a KPI, split by invoice type. */
const quantityBracketLabel = (invoices: Invoice[]) => {
  const totals = new Map<string, number>();
  let total = 0;
  for (const invoice of invoices) {
    const qty = parseAmount(invoice.sold_quantity);
    total += qty;
    if (qty === 0) continue;
    const type = String(invoice.invoice_type || '').toLowerCase() || 'other';
    totals.set(type, (totals.get(type) || 0) + qty);
  }
  const orderedTypes = [
    ...QUANTITY_TYPE_ORDER.filter((type) => totals.has(type)),
    ...[...totals.keys()].filter((type) => !QUANTITY_TYPE_ORDER.includes(type)),
  ];
  if (orderedTypes.length <= 1) {
    return `(${formatQuantity(total)})`;
  }
  const parts = orderedTypes
    .map((type) => `${getInvoiceTypeLabel(type)} ${formatQuantity(totals.get(type) || 0)}`)
    .join(', ');
  return `(${formatQuantity(total)} · ${parts})`;
};

const getInvoiceStatusLabel = (status: string) =>
  invoiceStatusLabel[String(status || '').toLowerCase()] || status || '—';

/** Type pill color (compact) */
const typePillClass: Record<string, string> = {
  cash: 'bg-blue-100 text-blue-800',
  upi: 'bg-emerald-100 text-emerald-800',
  pending: 'bg-amber-100 text-amber-800',
  credit: 'bg-amber-100 text-amber-800',
  mixed: 'bg-slate-100 text-slate-700',
  repair: 'bg-purple-100 text-purple-800',
  pos_repair: 'bg-purple-100 text-purple-800',
};
const getTypePillClass = (type: string) =>
  typePillClass[String(type || '').toLowerCase()] || 'bg-slate-100 text-slate-700';

/** Status text color only (no pill, keeps cell compact) */
const statusTextClass: Record<string, string> = {
  paid: 'text-emerald-700',
  partial: 'text-amber-700',
  credit: 'text-amber-700',
  draft: 'text-slate-500',
  void: 'text-red-600',
};
const getStatusTextClass = (status: string) =>
  statusTextClass[String(status || '').toLowerCase()] || 'text-gray-600';

export default function Invoices() {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const [reopeningInvoiceId, setReopeningInvoiceId] = useState<number | null>(null);
  const reopenInPosMutation = useMutation({
    mutationFn: (invoiceId: number) => posApi.invoices.reopenInPos(invoiceId),
    onSuccess: (res) => {
      const cartData = res.data?.cart;
      const posTradeIns = res.data?.pos_trade_ins;
      queryClient.invalidateQueries({ queryKey: ['invoices'] });
      queryClient.invalidateQueries({ queryKey: ['pos/invoices'] });
      queryClient.invalidateQueries({ queryKey: ['pos/carts'] });
      if (cartData?.id) {
        const username = getUsernameFromToken();
        if (username) {
          addCartTab(username, {
            id: cartData.id,
            cartNumber: cartData.cart_number || `CART-${cartData.id}`,
            storeId: cartData.store,
            customerId: cartData.customer || null,
            customerName: cartData.customer_name || null,
            invoiceType: (cartData.invoice_type || 'cash') as any,
            itemCount: Array.isArray(cartData.items) ? cartData.items.length : 0,
            createdAt: cartData.created_at || new Date().toISOString(),
            updatedAt: cartData.updated_at || new Date().toISOString(),
          });
          setActiveTab(username, cartData.id);
        }
        if (username && Array.isArray(posTradeIns) && posTradeIns.length > 0) {
          const allTradeIns = loadTradeInsByCart(username);
          allTradeIns[Number(cartData.id)] = posTradeIns;
          saveTradeInsByCart(username, allTradeIns);
        }
        toast('Invoice reopened in POS', 'success');
        navigate(`/pos?cartId=${cartData.id}`);
      }
    },
    onError: (err: any) => {
      toast(err?.response?.data?.error || err?.response?.data?.detail || 'Failed to reopen invoice in POS', 'error');
    },
    onSettled: () => setReopeningInvoiceId(null),
  });
  const handleReopenInPos = (invoice: any, e: React.MouseEvent) => {
    e.stopPropagation();
    if (!window.confirm(`Open invoice ${invoice.invoice_number} back in POS? This will remove it from Invoices and reactivate its cart.`)) {
      return;
    }
    setReopeningInvoiceId(invoice.id);
    reopenInPosMutation.mutate(invoice.id);
  };
  const [isMobileViewport, setIsMobileViewport] = useState<boolean>(() =>
    typeof window !== 'undefined' ? window.innerWidth < 768 : false
  );
  const [visibleRowLimit, setVisibleRowLimit] = useState<number>(100);
  const [showSalesBifurcation, setShowSalesBifurcation] = useState<boolean>(false);
  useEffect(() => {
    if (typeof window === 'undefined') return;
    const mq = window.matchMedia('(max-width: 767px)');
    const onChange = () => setIsMobileViewport(mq.matches);
    onChange();
    mq.addEventListener('change', onChange);
    return () => mq.removeEventListener('change', onChange);
  }, []);
  const [searchParams, setSearchParams] = useSearchParams();
  const persistedListStateRef = useRef<InvoicesListState | null>(readPersistedInvoicesListState());
  const [search, setSearch] = useState(() => searchParams.get('search') ?? persistedListStateRef.current?.search ?? '');
  const [invoiceTypeFilter, setInvoiceTypeFilter] = useState<string>(
    () => searchParams.get('invoice_type') ?? persistedListStateRef.current?.invoiceTypeFilter ?? ''
  );
  const [emojiFilter, setEmojiFilter] = useState<string>(
    () => searchParams.get('emoji') ?? ''
  );
  const [showReplacement, setShowReplacement] = useState<boolean>(() => {
    const v = (searchParams.get('show_replacement') ?? '').trim().toLowerCase();
    if (v === '1' || v === 'true' || v === 'yes' || v === 'y') return true;
    if (v === '0' || v === 'false' || v === 'no' || v === 'n') return false;
    return persistedListStateRef.current?.showReplacement ?? false;
  });
  const [showExchange, setShowExchange] = useState<boolean>(() => {
    const v = (searchParams.get('show_exchange') ?? '').trim().toLowerCase();
    if (v === '1' || v === 'true' || v === 'yes' || v === 'y') return true;
    if (v === '0' || v === 'false' || v === 'no' || v === 'n') return false;
    return persistedListStateRef.current?.showExchange ?? false;
  });
  const [datePreset, setDatePreset] = useState<DateRangePreset>(() => {
    const preset = searchParams.get('preset');
    if (preset === 'one_day' || preset === 'last_7_days' || preset === 'last_30_days' || preset === 'custom') {
      return preset;
    }
    const global = readPersistedListDateRange();
    return persistedListStateRef.current?.datePreset ?? global?.preset ?? 'custom';
  });
  const [dateRange, setDateRange] = useState(() => {
    const global = readPersistedListDateRange();
    return {
      startDate:
        searchParams.get('date_from') ??
        persistedListStateRef.current?.dateRange.startDate ??
        global?.startDate ??
        '',
      endDate:
        searchParams.get('date_to') ??
        persistedListStateRef.current?.dateRange.endDate ??
        global?.endDate ??
        '',
    };
  });
  const [selectedStoreId, setSelectedStoreId] = useState<number | null>(() => {
    const storeParam = searchParams.get('store');
    if (!storeParam) return null;
    const parsed = parseInt(storeParam, 10);
    return Number.isNaN(parsed) ? null : parsed;
  });
  const [user, setUser] = useState<any>(null);
  const [currentPage, setCurrentPage] = useState(() => {
    const pageParam = parseInt(searchParams.get('page') ?? String(persistedListStateRef.current?.currentPage ?? 1), 10);
    return Number.isNaN(pageParam) || pageParam < 1 ? 1 : pageParam;
  });

  // Load user on mount
  useEffect(() => {
    const loadUser = async () => {
      try {
        await auth.loadUser();
        setUser(auth.getUser());
      } catch (e) {
        // User not loaded
      }
    };
    loadUser();
  }, []);

  // Fetch stores (already filtered by backend based on user groups)
  const { data: storesResponse } = useQuery({
    queryKey: ['stores'],
    queryFn: async () => {
      const response = await catalogApi.stores.list();
      return response.data;
    },
    retry: false,
  });

  const stores = (() => {
    if (!storesResponse) return [];
    if (Array.isArray(storesResponse.results)) return storesResponse.results;
    if (Array.isArray(storesResponse.data)) return storesResponse.data;
    if (Array.isArray(storesResponse)) return storesResponse;
    return [];
  })();

  // Only if group name contains "Admin" (Admin, RetailAdmin, WholesaleAdmin) → show all stores. Else → store selector like POS.
  const groupContainsAdmin = (user?.groups || []).some((g: string) => String(g).includes('Admin'));

  const canSeeSuperMetrics = (user?.groups || []).includes('Super');
  const canSeeKPIStats = canSeeSuperMetrics;
  const canSeeTotalColumn = canSeeSuperMetrics;

  // Use selected store or null (ALL) — all users default to "All".
  const defaultStore = selectedStoreId === null ? null : stores.find((s: any) => s.id === selectedStoreId) ?? null;

  const currentStore = selectedStoreId === null ? null : stores.find((s: any) => s.id === selectedStoreId);

  const { startDate: dateFrom, endDate: dateTo } = dateRange;
  const isSearching = !!search.trim();
  const effectiveDateFrom = isSearching ? '' : dateFrom;
  const effectiveDateTo = isSearching ? '' : dateTo;
  // Default view uses date-based pagination; any active filter returns full filtered data.
  const useFilteredMode = !!invoiceTypeFilter || !!emojiFilter || !!effectiveDateFrom || !!effectiveDateTo || isSearching || !!defaultStore?.id;
  const { data, isLoading, isFetching, error } = useQuery({
    queryKey: ['invoices', invoiceTypeFilter, emojiFilter, effectiveDateFrom, effectiveDateTo, defaultStore?.id ?? 'all', useFilteredMode ? 1 : currentPage, search, showReplacement, showExchange],
    queryFn: () => posApi.invoices.list({
      invoice_type: invoiceTypeFilter || undefined,
      emoji: emojiFilter || undefined,
      date_from: effectiveDateFrom || undefined,
      date_to: effectiveDateTo || undefined,
      store: defaultStore?.id ?? undefined,
      page: useFilteredMode ? undefined : currentPage,
      search: search.trim() || undefined,
      ordering: invoiceTypeFilter ? 'created_at' : '-created_at',
      include_replacement: showReplacement ? 'true' : undefined,
      include_exchange: showExchange ? 'true' : undefined,
    }),
    enabled: true,
    placeholderData: keepPreviousData,
  });

  useEffect(() => {
    const nextParams = new URLSearchParams();
    const trimmedSearch = search.trim();
    if (trimmedSearch) nextParams.set('search', trimmedSearch);
    if (invoiceTypeFilter) nextParams.set('invoice_type', invoiceTypeFilter);
    if (emojiFilter) nextParams.set('emoji', emojiFilter);
    if (showReplacement) nextParams.set('show_replacement', '1');
    if (showExchange) nextParams.set('show_exchange', '1');
    if (datePreset && datePreset !== 'custom') nextParams.set('preset', datePreset);
    if (dateFrom) nextParams.set('date_from', dateFrom);
    if (dateTo) nextParams.set('date_to', dateTo);
    if (selectedStoreId !== null) nextParams.set('store', String(selectedStoreId));
    if (!useFilteredMode && currentPage > 1) nextParams.set('page', String(currentPage));

    if (nextParams.toString() !== searchParams.toString()) {
      setSearchParams(nextParams, { replace: true });
    }
  }, [
    search,
    invoiceTypeFilter,
    emojiFilter,
    showReplacement,
    showExchange,
    datePreset,
    dateFrom,
    dateTo,
    selectedStoreId,
    currentPage,
    useFilteredMode,
    searchParams,
    setSearchParams,
  ]);

  useEffect(() => {
    if (typeof window === 'undefined') return;
    const snapshot: InvoicesListState = {
      search,
      invoiceTypeFilter,
      showReplacement,
      showExchange,
      datePreset,
      dateRange: {
        startDate: dateFrom,
        endDate: dateTo,
      },
      selectedStoreId,
      currentPage,
    };
    window.sessionStorage.setItem(INVOICES_LIST_STATE_KEY, JSON.stringify(snapshot));
    writePersistedListDateRange(datePreset, dateFrom, dateTo);
  }, [search, invoiceTypeFilter, showReplacement, showExchange, datePreset, dateFrom, dateTo, selectedStoreId, currentPage]);

  const invoices: Invoice[] = data?.data?.results || data?.data?.results || data?.data || [];
  const rawData = data?.data && typeof data.data === 'object' ? data.data : null;
  const pageDate = rawData && 'page_date' in rawData ? (rawData.page_date as string) : null;
  const paginationInfo = rawData && 'count' in rawData ? {
    totalItems: rawData.count as number,
    totalPages: (rawData.total_pages as number) ?? 1,
    currentPage: (rawData.page as number) ?? 1,
    pageSize: (rawData.page_size as number) ?? ((rawData.count as number) || 50),
  } : null;

  // Filter out defective invoices (they should only appear in defective move-outs page)
  // Filter out repair invoices (they appear on the Repairs page only)
  // Credit status invoices (invoice_type === 'credit' or status === 'credit') are shown by default.
  // Search is applied server-side (invoice_number + customer_name)
  const filteredInvoices = invoices.filter((invoice) => {
    const invoiceType = String(invoice.invoice_type || '').toLowerCase();
    const customerGroup = String(invoice.customer_group_name || '').toUpperCase();
    const isRepairByType = invoiceType === 'repair' || invoiceType === 'pos_repair';
    const isRepairByCustomerGroup = customerGroup === 'REPAIR';
    const isRepairInvoice = Boolean(invoice.repair) || isRepairByType || isRepairByCustomerGroup;

    if (showReplacement ? !invoice.is_replacement_return : invoice.is_replacement_return) return false;
    if (showExchange && (!Array.isArray(invoice.exchange_snapshots) || invoice.exchange_snapshots.length === 0)) return false;
    if (invoice.invoice_type === 'defective') return false;
    if (isRepairInvoice) return false;
    return true;
  }).sort((a, b) => {
    const ta = new Date(a.created_at).getTime();
    const tb = new Date(b.created_at).getTime();
    return invoiceTypeFilter ? ta - tb : tb - ta;
  });

  useEffect(() => {
    setVisibleRowLimit(100);
  }, [invoices]);

  const visibleInvoices = filteredInvoices.slice(0, visibleRowLimit);
  const hasMoreRows = filteredInvoices.length > visibleRowLimit;

  const formatDate = (dateString: string) =>
    formatAppDate(dateString, { includeTime: true, empty: '' });


  // Credit = invoice_type === 'credit' OR status === 'credit' (UI shows Type / Status separately)
  const isCreditInvoice = (inv: Invoice) =>
    String(inv.invoice_type || '').toLowerCase() === 'credit' ||
    String(inv.status || '').toLowerCase() === 'credit';

  // KPI summary based on currently loaded/visible invoice results.
  // Revenue amount counts paid invoices; quantity bifurcation includes credit invoices as well.
  const revenueInvoices = filteredInvoices.filter(inv => inv.status === 'paid');
  const totalRevenue = revenueInvoices
    .reduce((sum, inv) => sum + invoiceDisplayPaid(inv), 0);
  const revenueBifurcationInvoices = filteredInvoices.filter((inv) => {
    const type = String(inv.invoice_type || '').toLowerCase();
    const status = String(inv.status || '').toLowerCase();
    if (type === 'pending' || status === 'draft' || status === 'void') return false;
    return status === 'paid' || isCreditInvoice(inv);
  });
  const revenueQuantityLabel = quantityBracketLabel(revenueBifurcationInvoices);
  const pendingInvoices = filteredInvoices.filter(inv => inv.invoice_type === 'pending');
  const totalPendingInvoiceAmount = pendingInvoices
    .reduce((sum, inv) => sum + parseAmount(inv.display_total ?? inv.total), 0);
  const pendingQuantityLabel = quantityBracketLabel(pendingInvoices);
  const overallPendingSummary = rawData?.overall_pending_summary || null;
  const overallPendingCount = Number(overallPendingSummary?.count || 0);
  const overallPendingAmount = parseAmount(overallPendingSummary?.total_amount);
  const totalInvoices = filteredInvoices.length;
  const paidInvoices = filteredInvoices.filter(inv => inv.status === 'paid').length;
  // Footer totals should exclude pending type, draft status, and replacement-return rows.
  const footerTotalsInvoices = filteredInvoices.filter((inv) => {
    const type = String(inv.invoice_type || '').toLowerCase();
    const status = String(inv.status || '').toLowerCase();
    return type !== 'pending' && status !== 'draft' && !inv.is_replacement_return;
  });
  // Profit summary for Super group footer row; bifurcate Paid vs Credit and Retail vs Wholesale
  const wholesaleStoreIds = new Set(
    stores
      .filter((s: any) => String(s.shop_type || '').toLowerCase() === 'wholesale')
      .map((s: any) => Number(s.id)),
  );
  const isWholesaleInvoice = (inv: Invoice) =>
    wholesaleStoreIds.has(Number(inv.store)) ||
    String(inv.store_name || '').toLowerCase().includes('wholesale');
  const sumQty = (list: Invoice[]) =>
    list.reduce((s, inv) => s + parseAmount(inv.sold_quantity), 0);

  const paidFooterInvoices = footerTotalsInvoices.filter((inv) => !isCreditInvoice(inv));
  const creditFooterInvoices = footerTotalsInvoices.filter((inv) => isCreditInvoice(inv));
  const retailPaidInvoices = paidFooterInvoices.filter((inv) => !isWholesaleInvoice(inv));
  const wholesalePaidInvoices = paidFooterInvoices.filter((inv) => isWholesaleInvoice(inv));
  const retailCreditInvoices = creditFooterInvoices.filter((inv) => !isWholesaleInvoice(inv));
  const wholesaleCreditInvoices = creditFooterInvoices.filter((inv) => isWholesaleInvoice(inv));

  const retailPaidSales = retailPaidInvoices.reduce((s, inv) => s + invoiceDisplayPaid(inv), 0);
  const wholesalePaidSales = wholesalePaidInvoices.reduce((s, inv) => s + invoiceDisplayPaid(inv), 0);
  const retailCreditSales = retailCreditInvoices.reduce((s, inv) => s + invoiceDisplayPaid(inv), 0);
  const wholesaleCreditSales = wholesaleCreditInvoices.reduce((s, inv) => s + invoiceDisplayPaid(inv), 0);
  const totalSales = retailPaidSales + wholesalePaidSales + retailCreditSales + wholesaleCreditSales;
  const totalSalesQty = sumQty(footerTotalsInvoices);
  const retailPaidDifference = retailPaidInvoices.reduce(
    (s, inv) => s + (invoiceDisplayPaid(inv) - invoiceDisplayTotal(inv)),
    0,
  );
  const retailPaidQty = sumQty(retailPaidInvoices);
  const wholesalePaidDifference = wholesalePaidInvoices.reduce(
    (s, inv) => s + (invoiceDisplayPaid(inv) - invoiceDisplayTotal(inv)),
    0,
  );
  const wholesalePaidQty = sumQty(wholesalePaidInvoices);
  const paidDifference = retailPaidDifference + wholesalePaidDifference;

  const retailCreditDifference = retailCreditInvoices.reduce(
    (s, inv) => s + (invoiceDisplayPaid(inv) - invoiceDisplayTotal(inv)),
    0,
  );
  const retailCreditQty = sumQty(retailCreditInvoices);
  const retailProfitDifference = retailPaidDifference + retailCreditDifference;
  const retailProfitQty = retailPaidQty + retailCreditQty;
  const wholesaleCreditDifference = wholesaleCreditInvoices.reduce(
    (s, inv) => s + (invoiceDisplayPaid(inv) - invoiceDisplayTotal(inv)),
    0,
  );
  const wholesaleCreditQty = sumQty(wholesaleCreditInvoices);
  const creditDifference = retailCreditDifference + wholesaleCreditDifference;

  const replacementProfitSummary = rawData?.replacement_profit_summary || null;
  const standaloneReplRefunded = parseAmount(replacementProfitSummary?.standalone_refunded_total);
  const standaloneReplCostRecovered = parseAmount(replacementProfitSummary?.standalone_cost_recovered_total);
  const replacementMarginImpact = parseAmount(replacementProfitSummary?.replacement_margin_impact);
  const standaloneReplItemsCount = Number(replacementProfitSummary?.items_count || 0);
  const exchangeProfitTotal = parseAmount(replacementProfitSummary?.exchange_profit_total);
  const exchangeItemsCount = Number(replacementProfitSummary?.exchange_items_count || 0);
  const repairProfitSummary = rawData?.repair_profit_summary || null;
  const repairProfit = parseAmount(repairProfitSummary?.repair_profit);
  const repairProfitCount = Number(repairProfitSummary?.count || 0);
  const replacementCostTotal = showReplacement
    ? -filteredInvoices.reduce((s, inv) => s + invoiceDisplayTotal(inv), 0)
    : 0;
  const replacementPaidTotal = showReplacement
    ? -filteredInvoices.reduce((s, inv) => s + invoiceDisplayPaid(inv), 0)
    : 0;
  const replacementMarginTotal = replacementPaidTotal - replacementCostTotal;
  const combinedProfit = paidDifference + creditDifference + replacementMarginImpact + repairProfit;

  // Exchange-only bifurcation (computed strictly from exchange_snapshots, never mixed with whole-invoice costing)
  const exchangeBifurcation = (() => {
    let itemsCount = 0;
    let costedCount = 0;
    let oldSoldTotal = 0;
    let newChargedTotal = 0;
    let newCostTotal = 0;
    let swapProfitTotal = 0;
    for (const inv of filteredInvoices) {
      if (!Array.isArray(inv.exchange_snapshots)) continue;
      for (const snap of inv.exchange_snapshots) {
        itemsCount += 1;
        const oldSold = parseAmount(snap.original_sale_unit_price);
        const charged = parseAmount(snap.charge_unit_price);
        oldSoldTotal += oldSold;
        newChargedTotal += charged;
        const hasCost = snap.purchase_cost != null && snap.purchase_cost !== '';
        const cost = hasCost ? parseAmount(snap.purchase_cost) : null;
        if (cost != null && Number.isFinite(cost)) {
          costedCount += 1;
          newCostTotal += cost;
          const rawQty = (snap as { quantity?: string | number | null }).quantity;
          const qty = rawQty != null && rawQty !== '' ? parseAmount(rawQty) : 1;
          const profit = snap.exchange_profit != null && snap.exchange_profit !== ''
            ? parseAmount(snap.exchange_profit)
            : (charged - cost) * (Number.isFinite(qty) && qty > 0 ? qty : 1);
          swapProfitTotal += profit;
        } else if (snap.exchange_profit != null && snap.exchange_profit !== '') {
          swapProfitTotal += parseAmount(snap.exchange_profit);
        }
      }
    }
    return {
      itemsCount,
      costedCount,
      oldSoldTotal,
      newChargedTotal,
      priceDiffTotal: newChargedTotal - oldSoldTotal,
      newCostTotal,
      swapProfitTotal,
    };
  })();

  const buildInvoiceDetailPath = (invoiceId: number) => {
    const params = new URLSearchParams();
    const trimmedSearch = search.trim();
    if (trimmedSearch) params.set('search', trimmedSearch);
    if (invoiceTypeFilter) params.set('invoice_type', invoiceTypeFilter);
    if (datePreset && datePreset !== 'custom') params.set('preset', datePreset);
    if (dateFrom) params.set('date_from', dateFrom);
    if (dateTo) params.set('date_to', dateTo);
    if (selectedStoreId !== null) params.set('store', String(selectedStoreId));
    if (!useFilteredMode && currentPage > 1) params.set('page', String(currentPage));
    const query = params.toString();
    return query ? `/invoices/${invoiceId}?${query}` : `/invoices/${invoiceId}`;
  };

  if (isLoading) {
    return <LoadingState message="Loading invoices..." />;
  }

  if (error) {
    return (
      <ErrorState
        message="Error loading invoices. Please try again."
        onRetry={() => window.location.reload()}
      />
    );
  }

  if (!groupContainsAdmin && stores.length === 0) {
    return (
      <div className="flex items-center justify-center h-96">
        <div className="text-center">
          <FileText className="h-16 w-16 text-gray-400 mx-auto mb-4" />
          <h2 className="text-2xl font-bold text-gray-900 mb-2">Invoices</h2>
          <p className="text-red-600 mb-4">No store available. Please create a store first.</p>
        </div>
      </div>
    );
  }

  return (
    <div className="space-y-6">
      <div className="flex flex-col sm:flex-row items-start sm:items-center justify-between gap-4">
        <PageHeader
          title="Invoices"
          subtitle={groupContainsAdmin ? 'View and manage all invoices (all stores)' : 'View and manage all invoices'}
          icon={FileText}
        />
        <div className="w-full sm:w-auto flex flex-wrap items-center gap-3">
          {/* Store selector always starts at all authorized shops. */}
          {stores.length > 0 && (
            <div className="w-full sm:w-auto">
              <div className="relative group">
                <div className="flex items-center gap-2 sm:gap-3 bg-white border-2 border-blue-200 rounded-xl px-3 sm:px-4 py-2.5 sm:py-3 shadow-sm hover:shadow-md hover:border-blue-400 transition-all duration-200 cursor-pointer">
                  <div className="flex items-center gap-2 sm:gap-3 flex-1 min-w-0">
                    <div className="flex-shrink-0 p-1.5 bg-blue-50 rounded-lg">
                      <Store className="h-4 w-4 sm:h-5 sm:w-5 text-blue-600" />
                    </div>
                    <div className="flex-1 min-w-0">
                      <span className="text-sm sm:text-base font-semibold text-gray-900 truncate block">
                        {selectedStoreId === null ? 'All Shops' : (currentStore?.name || 'Select Shop')}
                      </span>
                    </div>
                    <ChevronDown className="h-4 w-4 sm:h-5 sm:w-5 text-gray-400 group-hover:text-blue-600 transition-colors flex-shrink-0" />
                  </div>
                </div>
                <select
                  value={selectedStoreId === null ? '' : selectedStoreId.toString()}
                  onChange={(e) => {
                    const val = e.target.value;
                    setCurrentPage(1);
                    setSelectedStoreId(val === '' ? null : parseInt(val, 10));
                  }}
                  className="absolute inset-0 w-full h-full opacity-0 cursor-pointer z-10 appearance-none"
                >
                  <option value="">All Shops</option>
                  {stores.map((store: any) => (
                    <option key={store.id} value={store.id.toString()}>
                      {store.name}
                    </option>
                  ))}
                </select>
              </div>
            </div>
          )}

          {/* Replacement invoices toggle */}
          <button
            type="button"
            role="switch"
            aria-checked={showReplacement}
            onClick={() => {
              setCurrentPage(1);
              setShowReplacement((v) => {
                const next = !v;
                if (next) setShowExchange(false);
                return next;
              });
            }}
            className={`shrink-0 inline-flex items-center gap-2 rounded-xl border px-3 py-2.5 sm:py-3 shadow-sm transition-all ${
              showReplacement
                ? 'bg-emerald-50 border-emerald-200 hover:border-emerald-300'
                : 'bg-white border-gray-200 hover:border-gray-300'
            }`}
            title="Show only replacement-return invoices"
          >
            <BarChart3 className={`h-4 w-4 sm:h-5 sm:w-5 ${showReplacement ? 'text-emerald-700' : 'text-gray-500'}`} />
            <span className={`text-sm font-semibold ${showReplacement ? 'text-emerald-900' : 'text-gray-700'}`}>
              Replacement
            </span>
            <span
              className={`relative inline-flex h-5 w-9 items-center rounded-full transition-colors ${
                showReplacement ? 'bg-emerald-600' : 'bg-gray-300'
              }`}
            >
              <span
                className={`inline-block h-4 w-4 transform rounded-full bg-white transition-transform ${
                  showReplacement ? 'translate-x-4' : 'translate-x-1'
                }`}
              />
            </span>
          </button>

          {/* Product-to-product exchanges toggle (/replacement/replace-product) */}
          <button
            type="button"
            role="switch"
            aria-checked={showExchange}
            onClick={() => {
              setCurrentPage(1);
              setShowExchange((v) => {
                const next = !v;
                if (next) setShowReplacement(false);
                return next;
              });
            }}
            className={`shrink-0 inline-flex items-center gap-2 rounded-xl border px-3 py-2.5 sm:py-3 shadow-sm transition-all ${
              showExchange
                ? 'bg-indigo-50 border-indigo-200 hover:border-indigo-300'
                : 'bg-white border-gray-200 hover:border-gray-300'
            }`}
            title="Show product-to-product exchanges (Replace Product summary)"
          >
            <ArrowLeftRight className={`h-4 w-4 sm:h-5 sm:w-5 ${showExchange ? 'text-indigo-700' : 'text-gray-500'}`} />
            <span className={`text-sm font-semibold ${showExchange ? 'text-indigo-900' : 'text-gray-700'}`}>
              Exchanged
            </span>
            <span
              className={`relative inline-flex h-5 w-9 items-center rounded-full transition-colors ${
                showExchange ? 'bg-indigo-600' : 'bg-gray-300'
              }`}
            >
              <span
                className={`inline-block h-4 w-4 transform rounded-full bg-white transition-transform ${
                  showExchange ? 'translate-x-4' : 'translate-x-1'
                }`}
              />
            </span>
          </button>
        </div>
      </div>

      {/* Stats Cards - live summary of currently loaded invoices; hidden from Retail and Repair groups */}
      {canSeeKPIStats && (
        <div className="space-y-2">
          <p className="text-sm font-medium text-gray-500">Live summary</p>
          <div className="grid grid-cols-1 md:grid-cols-4 gap-6">
            <Card>
              <div className="flex items-center justify-between gap-3">
                <div className="min-w-0">
                  <p className="text-sm font-medium text-gray-600">Total Revenue</p>
                  <p className="text-2xl font-bold text-gray-900 mt-1 leading-tight">
                    ₹{formatNumber(totalRevenue)}{' '}
                    <span className="text-base font-semibold text-gray-500" title="Product quantity on paid and credit invoices, split by invoice type">
                      {revenueQuantityLabel}
                    </span>
                  </p>
                </div>
              <div className="p-3 bg-green-100 rounded-lg shrink-0">
                <Coins className="h-6 w-6 text-green-600" />
              </div>
            </div>
          </Card>
            <Card>
              <div className="flex items-center justify-between gap-3">
                <div className="min-w-0">
                  <p className="text-sm font-medium text-gray-600">Pending Invoice Amount</p>
                  <p className="text-2xl font-bold text-gray-900 mt-1 leading-tight">
                    ₹{formatNumber(totalPendingInvoiceAmount)}{' '}
                    <span className="text-base font-semibold text-gray-500" title="Product quantity on pending invoices">
                      {pendingQuantityLabel}
                    </span>
                  </p>
                  {overallPendingSummary && (
                    <div className="mt-2 pt-2 border-t border-gray-100 space-y-1">
                      <div>
                        <p className="text-xs font-medium text-gray-500">Overall Pending (All Dates · POS)</p>
                        <p className="text-lg font-bold text-amber-700 leading-tight mt-0.5">
                          {overallPendingCount}{' '}
                          <span className="text-sm font-semibold text-gray-600">
                            (₹{formatNumber(overallPendingAmount)}
                            {Number((overallPendingSummary as any).total_quantity || 0) > 0
                              ? ` · ${formatNumber(Number((overallPendingSummary as any).total_quantity), 0)} pcs`
                              : ''}
                            )
                          </span>
                        </p>
                      </div>
                      {Number((overallPendingSummary as any).rp_count || 0) > 0 && (
                        <div>
                          <p className="text-[11px] font-medium text-purple-600">Pending RP (Returns)</p>
                          <p className="text-sm font-bold text-purple-700 leading-tight">
                            {Number((overallPendingSummary as any).rp_count)}{' '}
                            <span className="text-xs font-semibold text-gray-600">
                              (₹{formatNumber(Number((overallPendingSummary as any).rp_total_amount || 0))} ·{' '}
                              {formatNumber(Number((overallPendingSummary as any).rp_total_quantity || 0), 0)} pcs)
                            </span>
                          </p>
                        </div>
                      )}
                    </div>
                  )}
                </div>
                <div className="p-3 bg-amber-100 rounded-lg shrink-0">
                  <Clock className="h-6 w-6 text-amber-600" />
                </div>
              </div>
            </Card>
          <Card>
            <div className="flex items-center justify-between">
              <div>
                <p className="text-sm font-medium text-gray-600">Total Invoices</p>
                <p className="text-2xl font-bold text-gray-900 mt-1">{totalInvoices}</p>
              </div>
              <div className="p-3 bg-blue-100 rounded-lg">
                <FileText className="h-6 w-6 text-blue-600" />
              </div>
            </div>
          </Card>
          <Card>
            <div className="flex items-center justify-between">
              <div>
                <p className="text-sm font-medium text-gray-600">Paid Invoices</p>
                <p className="text-2xl font-bold text-gray-900 mt-1">{paidInvoices}</p>
              </div>
              <div className="p-3 bg-green-100 rounded-lg">
                <CheckCircle className="h-6 w-6 text-green-600" />
              </div>
            </div>
          </Card>
          </div>
        </div>
      )}

      {/* Filters */}
      <Card>
        <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-4 gap-4 items-end">
          <div className="relative">
            <Search className="absolute left-3 top-1/2 transform -translate-y-1/2 h-4 w-4 text-gray-400" />
            <Input
              type="text"
              placeholder="Search invoices..."
              value={search}
              onChange={(e) => {
                setCurrentPage(1);
                setSearch(e.target.value);
              }}
              className="pl-10"
            />
          </div>
          <Select
            value={invoiceTypeFilter}
            onChange={(e) => {
              setCurrentPage(1);
              setInvoiceTypeFilter(e.target.value);
            }}
            icon={<Filter className="h-4 w-4" />}
          >
            <option value="">All Invoice Types</option>
            <option value="cash">Cash</option>
            <option value="upi">UPI</option>
            <option value="pending">Pending</option>
            <option value="credit">Credit</option>
          </Select>
          <div className="lg:col-span-2">
            <label className="block text-sm font-medium text-gray-700 mb-1">
              Date range
            </label>
            <DateRangeSelector
              preset={datePreset}
              value={dateRange}
              onChange={({ preset, range }) => {
                setCurrentPage(1);
                setDatePreset(preset);
                setDateRange(range);
              }}
            />
          </div>
          <div className="lg:col-span-4 pt-2 border-t border-gray-100">
            <EmojiFilterBar
              value={emojiFilter}
              onChange={(val) => {
                setCurrentPage(1);
                setEmojiFilter(val);
              }}
            />
          </div>
          {(search.trim() || invoiceTypeFilter || showReplacement || showExchange || emojiFilter || (dateFrom || dateTo)) && (
            <div className="lg:col-span-4 flex flex-wrap items-center gap-2 pt-2 border-t border-gray-100 text-xs">
              <span className="font-semibold text-gray-500 uppercase tracking-wide">Active:</span>
              {search.trim() && (
                <button
                  type="button"
                  onClick={() => { setCurrentPage(1); setSearch(''); }}
                  className="inline-flex items-center gap-1 px-2.5 py-1 rounded-full bg-blue-50 text-blue-800 border border-blue-200 hover:bg-blue-100"
                >
                  Search: {search.trim()} ×
                </button>
              )}
              {invoiceTypeFilter && (
                <button
                  type="button"
                  onClick={() => { setCurrentPage(1); setInvoiceTypeFilter(''); }}
                  className="inline-flex items-center gap-1 px-2.5 py-1 rounded-full bg-blue-50 text-blue-800 border border-blue-200 hover:bg-blue-100"
                >
                  Type: {getInvoiceTypeLabel(invoiceTypeFilter)} ×
                </button>
              )}
              {showReplacement && (
                <button
                  type="button"
                  onClick={() => { setCurrentPage(1); setShowReplacement(false); }}
                  className="inline-flex items-center gap-1 px-2.5 py-1 rounded-full bg-emerald-50 text-emerald-800 border border-emerald-200 hover:bg-emerald-100"
                >
                  Replacement Only ×
                </button>
              )}
              {showExchange && (
                <button
                  type="button"
                  onClick={() => { setCurrentPage(1); setShowExchange(false); }}
                  className="inline-flex items-center gap-1 px-2.5 py-1 rounded-full bg-indigo-50 text-indigo-800 border border-indigo-200 hover:bg-indigo-100"
                >
                  Exchanged Only ×
                </button>
              )}
              {emojiFilter && (
                <button
                  type="button"
                  onClick={() => { setCurrentPage(1); setEmojiFilter(''); }}
                  className="inline-flex items-center gap-1 px-2.5 py-1 rounded-full bg-amber-50 text-amber-800 border border-amber-200 hover:bg-amber-100"
                >
                  Tag: {emojiFilter} ×
                </button>
              )}
              <button
                type="button"
                onClick={() => {
                  setCurrentPage(1);
                  setSearch('');
                  setInvoiceTypeFilter('');
                  setShowReplacement(false);
                  setShowExchange(false);
                  setEmojiFilter('');
                  setDatePreset('custom');
                  setDateRange({ startDate: '', endDate: '' });
                }}
                className="ml-auto text-xs font-semibold text-red-600 hover:text-red-800 underline"
              >
                Clear all
              </button>
            </div>
          )}
        </div>
      </Card>

      {/* Color Legend */}
      <div className="flex flex-wrap gap-4 px-2 py-1">
        <div className="flex items-center gap-2">
          <div className="h-3 w-3 rounded-full bg-blue-100 border border-blue-200"></div>
          <span className="text-xs text-gray-600 font-medium whitespace-nowrap">Cash Sale</span>
        </div>
        <div className="flex items-center gap-2">
          <div className="h-3 w-3 rounded-full bg-emerald-100 border border-emerald-200"></div>
          <span className="text-xs text-gray-600 font-medium whitespace-nowrap">UPI Payment</span>
        </div>
        <div className="flex items-center gap-2">
          <div className="h-3 w-3 rounded-full bg-amber-100 border border-amber-200"></div>
          <span className="text-xs text-gray-600 font-medium whitespace-nowrap">Pending / Credit</span>
        </div>
        <div className="flex items-center gap-2">
          <div className="h-3 w-3 rounded-full bg-purple-100 border border-purple-200"></div>
          <span className="text-xs text-gray-600 font-medium whitespace-nowrap">Repair Service</span>
        </div>
        <div className="flex items-center gap-2">
          <span className="h-2 w-2 rounded-full bg-red-500 shrink-0"></span>
          <span className="text-xs text-gray-600 font-medium whitespace-nowrap">Edited invoice</span>
        </div>
      </div>

      {/* Page date label (date-based pagination: each page = one day; hidden when type filter is on) */}
      {paginationInfo && pageDate && !useFilteredMode && (
        <p className="text-sm text-gray-600 font-medium">
          {showExchange ? 'Exchanges on' : 'Invoices for'}{' '}
          <span className="text-gray-900">
            {formatAppDate(pageDate, { includeTime: false, empty: '' })}
          </span>
        </p>
      )}

      {/* WhatsApp Delivery Report (POS + Repair + Replacement) */}
      <InvoiceDeliveryReport
        dateFrom={dateFrom}
        dateTo={dateTo}
        pageDate={pageDate}
        storeId={selectedStoreId}
        search={search}
      />

      {/* Loader when filters are updated (refetching in background) */}
      {isFetching && !isLoading && (
        <div className="flex items-center gap-2 text-sm text-gray-600 bg-blue-50 border border-blue-200 rounded-lg px-4 py-2.5">
          <Loader2 className="h-4 w-4 animate-spin text-blue-600 flex-shrink-0" />
          <span>Updating results...</span>
        </div>
      )}

      {/* Invoices Table */}
      {filteredInvoices.length === 0 ? (
        <Card>
          <EmptyState
            icon={FileText}
            title="No invoices found"
            message="No invoices match your search criteria"
          />
        </Card>
      ) : (
        <>
          {/* Desktop Table View */}
          {!isMobileViewport && (
          <div className="hidden md:block">
            <Table headers={[
              { label: showExchange ? 'Invoice # / Exchange Details' : 'Invoice #', align: 'left' },
              { label: 'Date & time', align: 'left' },
              { label: 'Customer', align: 'left' },
              { label: 'Type / Status', align: 'left' },
              ...(canSeeTotalColumn ? [{ label: showExchange ? 'Bill Cost' : 'Total', align: 'right' as const }] : []),
              { label: showExchange ? 'Bill Paid' : 'Paid', align: 'right' },
              { label: '', align: 'right' },
            ]}>
              {visibleInvoices.map((invoice) => {
                const isMtShop = isMtShopCustomer(invoice.customer_name, invoice.customer_group_name);
                return (
                  <TableRow
                    key={invoice.id}
                    onClick={() => navigate(buildInvoiceDetailPath(invoice.id))}
                    className={`cursor-pointer transition-colors hover:opacity-80 ${isMtShop ? MT_SHOP_TABLE_ROW_CLASS : invoice.invoice_type === 'cash' ? 'bg-blue-50/50' :
                      invoice.invoice_type === 'upi' ? 'bg-emerald-50/50' :
                        invoice.invoice_type === 'pending' || invoice.invoice_type === 'credit' ? 'bg-amber-50/50' :
                          invoice.invoice_type === 'repair' || invoice.invoice_type === 'pos_repair' ? 'bg-purple-50/50' : ''
                      }`}
                  >
                    <TableCell>
                      <span className="inline-flex items-center gap-1.5">
                        {invoice.is_edited && (
                          <span
                            className="h-2 w-2 rounded-full bg-red-500 shrink-0"
                            title="Edited"
                            aria-hidden
                          />
                        )}
                        <span className="font-mono font-semibold text-gray-900">
                          {invoice.invoice_number}
                        </span>
                        {invoice.replacement_summary && (
                          <span
                            className="px-1.5 py-0.5 rounded text-[10px] font-semibold bg-indigo-100 text-indigo-800"
                            title="Has replacement returns linked"
                          >
                            Replaced
                          </span>
                        )}
                        {!showExchange && Array.isArray(invoice.exchange_snapshots) && invoice.exchange_snapshots.length > 0 && (
                          <span
                            className="px-1.5 py-0.5 rounded text-[10px] font-semibold bg-indigo-100 text-indigo-800"
                            title="Has product-to-product exchange"
                          >
                            Exchanged ({invoice.exchange_snapshots.length})
                          </span>
                        )}
                      </span>
                      {showExchange && Array.isArray(invoice.exchange_snapshots) && invoice.exchange_snapshots.length > 0 && (
                        <div className="mt-1.5 space-y-1">
                          {invoice.exchange_snapshots.map((snap, idx) => {
                            const charged = parseAmount(snap.charge_unit_price);
                            const oldSold = parseAmount(snap.original_sale_unit_price);
                            const cost = snap.purchase_cost != null ? parseAmount(snap.purchase_cost) : null;
                            const profit = snap.exchange_profit != null
                              ? parseAmount(snap.exchange_profit)
                              : (cost != null ? charged - cost : null);
                            return (
                              <div key={idx} className="text-[11px] leading-snug text-gray-700 bg-indigo-50/70 border border-indigo-100 rounded px-2 py-1">
                                <div className="flex flex-wrap items-center gap-1">
                                  <span className="font-medium text-gray-800">{snap.old_product_name || 'Old Item'}</span>
                                  <span className="text-gray-400">→</span>
                                  <span className="font-semibold text-indigo-700">{snap.new_product_name || 'New Item'}</span>
                                  {canSeeTotalColumn && profit != null && (
                                    <span className={`ml-auto px-1.5 py-0.5 rounded text-[10px] font-bold ${profit >= 0 ? 'bg-emerald-50 text-emerald-700 border border-emerald-200' : 'bg-red-50 text-red-700 border border-red-200'}`}>
                                      {profit >= 0 ? `+₹${formatNumber(profit)}` : `−₹${formatNumber(Math.abs(profit))}`}
                                    </span>
                                  )}
                                </div>
                                <div className="text-[10px] text-gray-500 mt-0.5">
                                  {snap.replacement_date ? `Replaced: ${formatAppDate(snap.replacement_date, { empty: '' })} · ` : ''}
                                  Old Sold: ₹{formatNumber(oldSold)} · New Charged: ₹{formatNumber(charged)} · Diff: {charged - oldSold >= 0 ? `+₹${formatNumber(charged - oldSold)}` : `−₹${formatNumber(Math.abs(charged - oldSold))}`}
                                  {canSeeTotalColumn && cost != null ? ` · New Cost: ₹${formatNumber(cost)}` : ''}
                                </div>
                              </div>
                            );
                          })}
                        </div>
                      )}
                    </TableCell>
                    <TableCell>
                      <span className="text-gray-600">
                        {formatDate(invoice.created_at)}
                      </span>
                    </TableCell>
                    <TableCell>
                      <InvoiceCustomerWithTags
                        invoiceId={invoice.id}
                        customerName={invoice.customer_name}
                        tags={invoice.tags}
                        showTags={false}
                        fallbackName="Walk-in Customer"
                        badge={isMtShop ? (
                          <span className={MT_SHOP_BADGE_CLASS}>
                            MT SHOP
                          </span>
                        ) : undefined}
                      />
                    </TableCell>
                    <TableCell>
                      <div className="inline-flex items-center gap-2 rounded-lg border border-gray-200 bg-white px-2.5 py-1.5 shadow-sm">
                        <span
                          className={`shrink-0 rounded px-2 py-0.5 text-xs font-semibold ${getTypePillClass(invoice.invoice_type)}`}
                        >
                          {getInvoiceTypeLabel(invoice.invoice_type)}
                        </span>
                        <span className="text-gray-400 font-medium">·</span>
                        <span className={`shrink-0 text-xs font-medium ${getStatusTextClass(invoice.status)}`}>
                          {getInvoiceStatusLabel(invoice.status)}
                        </span>
                      </div>
                    </TableCell>
                    {canSeeTotalColumn && (
                      <TableCell align="right">
                        <span className={`font-semibold ${invoice.is_replacement_return ? 'text-red-600' : 'text-gray-900'}`}>
                          {formatSignedINR(invoice.is_replacement_return ? -invoiceDisplayTotal(invoice) : invoiceDisplayTotal(invoice))}
                        </span>
                        {invoice.replacement_summary && parseAmount(invoice.replacement_summary.total_cost_credit) > 0 && (
                          <div className="text-[11px] text-indigo-700 font-normal">
                            After repl.: ₹{formatNumber(parseAmount(invoice.replacement_summary.adjusted_cost_total))}
                          </div>
                        )}
                      </TableCell>
                    )}
                    <TableCell align="right">
                      <span className={`font-medium ${invoice.is_replacement_return ? 'text-red-600' : 'text-green-600'}`}>
                        {formatSignedINR(invoice.is_replacement_return ? -invoiceDisplayPaid(invoice) : invoiceDisplayPaid(invoice))}
                      </span>
                      {invoice.replacement_summary && parseAmount(invoice.replacement_summary.total_credit) > 0 && (
                        <div className="text-[11px] text-indigo-700 font-normal">
                          After repl.: ₹{formatNumber(parseAmount(invoice.replacement_summary.adjusted_total))} (−₹{formatNumber(parseAmount(invoice.replacement_summary.total_credit))})
                        </div>
                      )}
                    </TableCell>
                    <TableCell>
                      <div className="flex items-center gap-1.5">
                        {groupContainsAdmin && invoice.status !== 'void' && invoice.invoice_type !== 'defective' && !invoice.is_replacement_return && !invoice.repair && (
                          <Button
                            variant="outline"
                            size="sm"
                            disabled={reopeningInvoiceId === invoice.id}
                            onClick={(e) => handleReopenInPos(invoice, e)}
                            className="gap-1.5 text-blue-700 border-blue-200 hover:bg-blue-50"
                            title="Remove from Invoices and reopen in POS"
                          >
                            {reopeningInvoiceId === invoice.id ? (
                              <Loader2 className="h-4 w-4 animate-spin flex-shrink-0" />
                            ) : (
                              <ShoppingCart className="h-4 w-4 flex-shrink-0" />
                            )}
                            <span>Open in POS</span>
                          </Button>
                        )}
                        <Button
                          variant="outline"
                          size="sm"
                          onClick={(e) => {
                            e.stopPropagation();
                            navigate(buildInvoiceDetailPath(invoice.id));
                          }}
                          className="gap-1.5"
                        >
                          <Eye className="h-4 w-4 flex-shrink-0" />
                          <span>View</span>
                        </Button>
                      </div>
                    </TableCell>
                  </TableRow>
                );
              })}
              {canSeeTotalColumn && filteredInvoices.length > 0 && showExchange && (
                <>
                  <TableRow className="bg-indigo-50/70 border-t-2 border-indigo-200 font-semibold">
                    <TableCell colSpan={7}>
                      <span className="text-indigo-950">
                        Exchange Bifurcation ({exchangeBifurcation.itemsCount} item{exchangeBifurcation.itemsCount === 1 ? '' : 's'})
                      </span>
                      <span className="ml-2 text-xs text-indigo-700 font-normal">
                        — Separate from whole-invoice Bill Cost / Bill Paid totals above
                      </span>
                    </TableCell>
                  </TableRow>
                  <TableRow className="bg-white border-t border-indigo-100 font-medium">
                    <TableCell colSpan={5}>
                      <span>Old Items Sold Value</span>
                      <span className="ml-2 text-xs text-gray-500 font-normal">
                        — Original sale price of returned items
                      </span>
                    </TableCell>
                    <TableCell align="right" className="text-gray-800">
                      {formatSignedINR(exchangeBifurcation.oldSoldTotal)}
                    </TableCell>
                    <TableCell>{' '}</TableCell>
                  </TableRow>
                  <TableRow className="bg-white border-t border-indigo-100 font-medium">
                    <TableCell colSpan={5}>
                      <span>New Items Charged Value</span>
                      <span className="ml-2 text-xs text-gray-500 font-normal">
                        — Replacement price charged for new items
                      </span>
                    </TableCell>
                    <TableCell align="right" className="text-indigo-800">
                      {formatSignedINR(exchangeBifurcation.newChargedTotal)}
                    </TableCell>
                    <TableCell>{' '}</TableCell>
                  </TableRow>
                  <TableRow className="bg-amber-50/60 border-t border-indigo-100 font-medium">
                    <TableCell colSpan={5}>
                      <span>Net Customer Difference (New − Old)</span>
                      <span className="ml-2 text-xs text-amber-800/80 font-normal">
                        — Extra collected (+) or refunded/credited (−)
                      </span>
                    </TableCell>
                    <TableCell align="right" className={exchangeBifurcation.priceDiffTotal < 0 ? 'text-red-600' : 'text-amber-800'}>
                      {formatSignedINR(exchangeBifurcation.priceDiffTotal)}
                    </TableCell>
                    <TableCell>{' '}</TableCell>
                  </TableRow>
                  <TableRow className="bg-gray-50 border-t border-indigo-100 font-medium">
                    <TableCell colSpan={5}>
                      <span>New Items Cost (Purchase)</span>
                      <span className="ml-2 text-xs text-gray-500 font-normal">
                        — Purchase cost of replacement items only
                        {exchangeBifurcation.costedCount < exchangeBifurcation.itemsCount
                          ? ` (cost available for ${exchangeBifurcation.costedCount} of ${exchangeBifurcation.itemsCount} items)`
                          : ''}
                      </span>
                    </TableCell>
                    <TableCell align="right" className="text-gray-700">
                      {formatSignedINR(exchangeBifurcation.newCostTotal)}
                    </TableCell>
                    <TableCell>{' '}</TableCell>
                  </TableRow>
                  <TableRow className="bg-indigo-100/70 border-t-2 border-indigo-300 font-semibold">
                    <TableCell colSpan={5}>
                      <span>Total Swap Profit (New Charged − New Cost)</span>
                      <span className="ml-2 text-xs text-indigo-800 font-normal">
                        — Margin on exchanged items only (not mixed with daily invoice profit)
                      </span>
                    </TableCell>
                    <TableCell align="right" className={exchangeBifurcation.swapProfitTotal < 0 ? 'text-red-600' : 'text-emerald-700'}>
                      {formatSignedINR(exchangeBifurcation.swapProfitTotal)}
                    </TableCell>
                    <TableCell>{' '}</TableCell>
                  </TableRow>
                </>
              )}
              {canSeeTotalColumn && filteredInvoices.length > 0 && !showExchange && (
                <>
                  <TableRow
                    className="bg-green-50/80 border-t border-gray-200 font-medium cursor-pointer hover:bg-green-100/70 transition-colors"
                    onClick={() => setShowSalesBifurcation((prev) => !prev)}
                  >
                    <TableCell colSpan={5}>
                      <span className="inline-flex items-center gap-1.5">
                        <ChevronDown className={`h-4 w-4 text-gray-500 transition-transform ${showSalesBifurcation ? 'rotate-180' : ''}`} />
                        <span>Total Sales</span>
                      </span>
                      <span className="ml-2 text-xs text-gray-500 font-normal">
                        ({formatQuantity(totalSalesQty)} qty) — Paid (Cash / UPI / Mixed) + Credit (Retail &amp; Wholesale)
                      </span>
                    </TableCell>
                    <TableCell align="right" className={totalSales < 0 ? 'text-red-600' : 'text-green-700'}>
                      {formatSignedINR(totalSales)}
                    </TableCell>
                    <TableCell>{' '}</TableCell>
                  </TableRow>
                  {showSalesBifurcation && (
                    <>
                      <TableRow className="bg-green-50/30 border-t border-green-100 text-xs">
                        <TableCell colSpan={5} className="pl-8 text-gray-600">
                          Retail Paid ({formatQuantity(retailPaidQty)} qty) — Cash / UPI / Mixed
                        </TableCell>
                        <TableCell align="right" className="text-gray-700 font-medium">
                          {formatSignedINR(retailPaidSales)}
                        </TableCell>
                        <TableCell>{' '}</TableCell>
                      </TableRow>
                      <TableRow className="bg-green-50/30 border-t border-green-100 text-xs">
                        <TableCell colSpan={5} className="pl-8 text-gray-600">
                          Retail Credit ({formatQuantity(retailCreditQty)} qty) — Credit done on day
                        </TableCell>
                        <TableCell align="right" className="text-amber-800 font-medium">
                          {formatSignedINR(retailCreditSales)}
                        </TableCell>
                        <TableCell>{' '}</TableCell>
                      </TableRow>
                      {wholesalePaidInvoices.length > 0 && (
                        <TableRow className="bg-green-50/30 border-t border-green-100 text-xs">
                          <TableCell colSpan={5} className="pl-8 text-gray-600">
                            Wholesale Paid ({formatQuantity(wholesalePaidQty)} qty) — Cash / UPI / Mixed
                          </TableCell>
                          <TableCell align="right" className="text-gray-700 font-medium">
                            {formatSignedINR(wholesalePaidSales)}
                          </TableCell>
                          <TableCell>{' '}</TableCell>
                        </TableRow>
                      )}
                      <TableRow className="bg-green-50/30 border-t border-green-100 text-xs">
                        <TableCell colSpan={5} className="pl-8 text-gray-600">
                          Wholesale Credit ({formatQuantity(wholesaleCreditQty)} qty) — Credit done on day
                        </TableCell>
                        <TableCell align="right" className="text-orange-800 font-medium">
                          {formatSignedINR(wholesaleCreditSales)}
                        </TableCell>
                        <TableCell>{' '}</TableCell>
                      </TableRow>
                    </>
                  )}
                  <TableRow className="bg-gray-50 border-t border-gray-200 font-medium">
                    <TableCell colSpan={5}>
                      <span>Retail Profit</span>
                      <span className="ml-2 text-xs text-gray-500 font-normal">
                        ({formatQuantity(retailProfitQty)} qty) — Paid − Total on Retail paid &amp; credit bills
                      </span>
                    </TableCell>
                    <TableCell align="right" className={retailProfitDifference < 0 ? 'text-red-600' : 'text-green-700'}>
                      {formatSignedINR(retailProfitDifference)}
                    </TableCell>
                    <TableCell>{' '}</TableCell>
                  </TableRow>
                  {wholesalePaidInvoices.length > 0 && (
                    <TableRow className="bg-gray-50 border-t border-gray-200 font-medium">
                      <TableCell colSpan={5}>
                        <span>Wholesale Paid Profit</span>
                        <span className="ml-2 text-xs text-gray-500 font-normal">
                          ({formatQuantity(wholesalePaidQty)} qty) — Paid − Total on Wholesale paid bills
                        </span>
                      </TableCell>
                      <TableCell align="right" className={wholesalePaidDifference < 0 ? 'text-red-600' : 'text-green-700'}>
                        {formatSignedINR(wholesalePaidDifference)}
                      </TableCell>
                      <TableCell>{' '}</TableCell>
                    </TableRow>
                  )}
                  <TableRow className="bg-orange-50/80 border-t border-gray-200 font-medium">
                    <TableCell colSpan={5}>
                      <span>Wholesale Credit Profit</span>
                      <span className="ml-2 text-xs text-orange-800/80 font-normal">
                        ({formatQuantity(wholesaleCreditQty)} qty) — Paid − Total on Wholesale credit bills
                      </span>
                    </TableCell>
                    <TableCell align="right" className={wholesaleCreditDifference < 0 ? 'text-red-600' : 'text-orange-800'}>
                      {formatSignedINR(wholesaleCreditDifference)}
                    </TableCell>
                    <TableCell>{' '}</TableCell>
                  </TableRow>
                  {showReplacement && (
                    <>
                      <TableRow className="bg-red-50/70 border-t border-red-200 font-medium">
                        <TableCell colSpan={5}>
                          <span>Total Replacement (Refunded)</span>
                          <span className="ml-2 text-xs text-red-700/80 font-normal">
                            — Total credited/refunded on replacement bills (Cost recovered: {formatSignedINR(replacementCostTotal)})
                          </span>
                        </TableCell>
                        <TableCell align="right" className={replacementPaidTotal < 0 ? 'text-red-600 font-semibold' : 'text-gray-900'}>
                          {formatSignedINR(replacementPaidTotal)}
                        </TableCell>
                        <TableCell>{' '}</TableCell>
                      </TableRow>
                      <TableRow className="bg-indigo-50/80 border-t border-indigo-200 font-medium">
                        <TableCell colSpan={5}>
                          <span>Replacement Margin Impact (Paid − Cost)</span>
                          <span className="ml-2 text-xs text-indigo-700 font-normal">
                            (Refunded {formatSignedINR(replacementPaidTotal)} − Cost {formatSignedINR(replacementCostTotal)})
                          </span>
                        </TableCell>
                        <TableCell align="right" className={`font-semibold ${replacementMarginTotal < 0 ? 'text-red-600' : 'text-indigo-800'}`}>
                          {formatSignedINR(replacementMarginTotal)}
                        </TableCell>
                        <TableCell>{' '}</TableCell>
                      </TableRow>
                    </>
                  )}
                  <TableRow className="bg-red-50/70 border-t border-gray-200 font-medium">
                    <TableCell colSpan={5}>
                      <span>Replacement Profit Less (−)</span>
                      <span className="ml-2 text-xs text-red-700/80 font-normal">
                        ({standaloneReplItemsCount} item{standaloneReplItemsCount === 1 ? '' : 's'})
                        {standaloneReplRefunded > 0
                          ? ` — Refunded -₹${formatNumber(standaloneReplRefunded)} · Cost recovered -₹${formatNumber(standaloneReplCostRecovered)}`
                          : ' — Total replacement of this date (Cost − Refunded)'}
                      </span>
                      {exchangeItemsCount > 0 && (
                        <span className="ml-2 text-xs text-indigo-700 font-normal">
                          · Swap Profit ({exchangeItemsCount}): {formatSignedINR(exchangeProfitTotal)}
                        </span>
                      )}
                    </TableCell>
                    <TableCell align="right" className={replacementMarginImpact < 0 ? 'text-red-600 font-semibold' : 'text-gray-800 font-semibold'}>
                      {formatSignedINR(replacementMarginImpact)}
                    </TableCell>
                    <TableCell>{' '}</TableCell>
                  </TableRow>
                  <TableRow className="bg-purple-50/70 border-t border-gray-200 font-medium">
                    <TableCell colSpan={5}>
                      <span>Repairing Profit</span>
                      <span className="ml-2 text-xs text-purple-800/80 font-normal">
                        ({repairProfitCount} job{repairProfitCount === 1 ? '' : 's'}) — Done &amp; Delivered repair jobs
                      </span>
                    </TableCell>
                    <TableCell align="right" className={repairProfit < 0 ? 'text-red-600' : 'text-purple-800'}>
                      {formatSignedINR(repairProfit)}
                    </TableCell>
                    <TableCell>{' '}</TableCell>
                  </TableRow>
                  <TableRow className="bg-gray-100 border-t-2 border-gray-300 font-semibold">
                    <TableCell colSpan={5}>
                      <span>Grand Total Profit</span>
                      <span className="ml-2 text-xs text-gray-600 font-normal">
                        — Retail + Wholesale Credit + Repairing − Replacement
                      </span>
                    </TableCell>
                    <TableCell align="right" className={combinedProfit < 0 ? 'text-red-600' : 'text-emerald-700'}>
                      {formatSignedINR(combinedProfit)}
                    </TableCell>
                    <TableCell>{' '}</TableCell>
                  </TableRow>
                </>
              )}
            </Table>
          </div>
          )}
          {/* Mobile Card View */}
          {isMobileViewport && (
          <div className="md:hidden space-y-3">
            {visibleInvoices.map((invoice) => {
              const isMtShop = isMtShopCustomer(invoice.customer_name, invoice.customer_group_name);
              return (
                <div
                  key={invoice.id}
                  onClick={() => navigate(buildInvoiceDetailPath(invoice.id))}
                  className={`border rounded-lg shadow-sm hover:shadow-md transition-all cursor-pointer ${isMtShop ? MT_SHOP_MOBILE_CARD_CLASS : invoice.invoice_type === 'cash' ? 'bg-blue-50/70 border-blue-100' :
                    invoice.invoice_type === 'upi' ? 'bg-emerald-50/70 border-emerald-100' :
                      invoice.invoice_type === 'pending' || invoice.invoice_type === 'credit' ? 'bg-amber-50/70 border-amber-100' :
                        invoice.invoice_type === 'repair' || invoice.invoice_type === 'pos_repair' ? 'bg-purple-50/70 border-purple-100' :
                          'bg-white border-gray-200'
                    }`}
                >
                  <div className="p-4">
                    <div className="mb-3">
                      <div className="flex items-center justify-between gap-2 mb-1">
                        <div className="flex items-center gap-2 min-w-0">
                          <FileText className="h-4 w-4 text-blue-600 flex-shrink-0" />
                          {invoice.is_edited && (
                            <span
                              className="h-2 w-2 rounded-full bg-red-500 shrink-0 mt-1.5"
                              title="Edited"
                              aria-hidden
                            />
                          )}
                          <span className="font-mono font-semibold text-gray-900 text-base truncate">
                            {invoice.invoice_number}
                          </span>
                        </div>
                        {groupContainsAdmin && invoice.status !== 'void' && invoice.invoice_type !== 'defective' && !invoice.is_replacement_return && !invoice.repair && (
                          <Button
                            variant="outline"
                            size="sm"
                            disabled={reopeningInvoiceId === invoice.id}
                            onClick={(e) => handleReopenInPos(invoice, e)}
                            className="gap-1 text-xs text-blue-700 border-blue-200 hover:bg-blue-50 shrink-0"
                          >
                            <ShoppingCart className="h-3.5 w-3.5" />
                            <span>POS</span>
                          </Button>
                        )}
                      </div>
                      <div className="text-sm text-gray-600 mb-1">
                        {formatDate(invoice.created_at)}
                      </div>
                      {showExchange && Array.isArray(invoice.exchange_snapshots) && invoice.exchange_snapshots.length > 0 && (
                        <div className="my-2 space-y-1.5">
                          {invoice.exchange_snapshots.map((snap, idx) => {
                            const charged = parseAmount(snap.charge_unit_price);
                            const oldSold = parseAmount(snap.original_sale_unit_price);
                            const cost = snap.purchase_cost != null ? parseAmount(snap.purchase_cost) : null;
                            const profit = snap.exchange_profit != null
                              ? parseAmount(snap.exchange_profit)
                              : (cost != null ? charged - cost : null);
                            return (
                              <div key={idx} className="text-xs leading-snug text-gray-700 bg-indigo-50/70 border border-indigo-100 rounded-md px-2.5 py-1.5">
                                <div className="flex flex-wrap items-center gap-1">
                                  <span className="font-medium text-gray-800">{snap.old_product_name || 'Old Item'}</span>
                                  <span className="text-gray-400">→</span>
                                  <span className="font-semibold text-indigo-700">{snap.new_product_name || 'New Item'}</span>
                                  {canSeeTotalColumn && profit != null && (
                                    <span className={`ml-auto px-1.5 py-0.5 rounded text-[10px] font-bold ${profit >= 0 ? 'bg-emerald-50 text-emerald-700 border border-emerald-200' : 'bg-red-50 text-red-700 border border-red-200'}`}>
                                      {profit >= 0 ? `+₹${formatNumber(profit)}` : `−₹${formatNumber(Math.abs(profit))}`}
                                    </span>
                                  )}
                                </div>
                                <div className="text-[11px] text-gray-500 mt-0.5">
                                  {snap.replacement_date ? `Replaced: ${formatAppDate(snap.replacement_date, { empty: '' })} · ` : ''}
                                  Old Sold: ₹{formatNumber(oldSold)} · New Charged: ₹{formatNumber(charged)} · Diff: {charged - oldSold >= 0 ? `+₹${formatNumber(charged - oldSold)}` : `−₹${formatNumber(Math.abs(charged - oldSold))}`}
                                  {canSeeTotalColumn && cost != null ? ` · New Cost: ₹${formatNumber(cost)}` : ''}
                                </div>
                              </div>
                            );
                          })}
                        </div>
                      )}
                      <InvoiceCustomerWithTags
                        invoiceId={invoice.id}
                        customerName={invoice.customer_name}
                        tags={invoice.tags}
                        showTags={false}
                        fallbackName="Walk-in Customer"
                        compact
                        badge={isMtShop ? (
                          <span className={MT_SHOP_BADGE_CLASS}>
                            MT SHOP
                          </span>
                        ) : undefined}
                      />
                      <div className="mt-1.5 inline-flex items-center gap-2 rounded-lg border border-gray-200 bg-white px-2.5 py-1.5 shadow-sm">
                        <span
                          className={`shrink-0 rounded px-2 py-0.5 text-xs font-semibold ${getTypePillClass(invoice.invoice_type)}`}
                        >
                          {getInvoiceTypeLabel(invoice.invoice_type)}
                        </span>
                        <span className="text-gray-400 font-medium">·</span>
                        <span className={`shrink-0 text-xs font-medium ${getStatusTextClass(invoice.status)}`}>
                          {getInvoiceStatusLabel(invoice.status)}
                        </span>
                      </div>
                    </div>
                    <div className="pt-3 border-t border-gray-100">
                      <div className={`grid ${canSeeTotalColumn ? 'grid-cols-2' : 'grid-cols-1'} gap-4`}>
                        {canSeeTotalColumn && (
                          <div>
                            <div className="text-xs font-medium text-gray-500 uppercase tracking-wide mb-1">{showExchange ? 'Bill Cost' : 'Total'}</div>
                            <div className="text-base font-bold text-gray-900">₹{formatNumber(invoiceDisplayTotal(invoice))}</div>
                          </div>
                        )}
                        <div>
                          <div className="text-xs font-medium text-green-600 uppercase tracking-wide mb-1">{showExchange ? 'Bill Paid' : 'Paid'}</div>
                          <div className="text-sm font-semibold text-green-600">₹{formatNumber(invoiceDisplayPaid(invoice))}</div>
                        </div>
                      </div>
                    </div>
                  </div>
                </div>
              );
            })}
            {canSeeTotalColumn && filteredInvoices.length > 0 && showExchange && (
              <div className="rounded-lg border border-indigo-200 bg-indigo-50/50 space-y-2 px-4 py-3 text-sm font-medium">
                <div className="pb-1.5 border-b border-indigo-200">
                  <span className="font-semibold text-indigo-950">
                    Exchange Bifurcation ({exchangeBifurcation.itemsCount} item{exchangeBifurcation.itemsCount === 1 ? '' : 's'})
                  </span>
                  <span className="block text-[11px] text-indigo-700 font-normal">
                    Separate from whole-invoice Bill Cost / Bill Paid
                  </span>
                </div>
                <div className="flex justify-between items-center">
                  <span className="text-gray-700">Old Items Sold Value</span>
                  <span className="text-gray-900">{formatSignedINR(exchangeBifurcation.oldSoldTotal)}</span>
                </div>
                <div className="flex justify-between items-center">
                  <span className="text-gray-700">New Items Charged Value</span>
                  <span className="text-indigo-800">{formatSignedINR(exchangeBifurcation.newChargedTotal)}</span>
                </div>
                <div className="flex justify-between items-center">
                  <span className="text-gray-700">
                    Net Difference (New − Old)
                    <span className="block text-[11px] text-amber-800/80 font-normal">Extra collected (+) or refunded (−)</span>
                  </span>
                  <span className={exchangeBifurcation.priceDiffTotal < 0 ? 'text-red-600' : 'text-amber-800'}>
                    {formatSignedINR(exchangeBifurcation.priceDiffTotal)}
                  </span>
                </div>
                <div className="flex justify-between items-center">
                  <span className="text-gray-700">
                    New Items Cost (Purchase)
                    {exchangeBifurcation.costedCount < exchangeBifurcation.itemsCount && (
                      <span className="block text-[11px] text-gray-500 font-normal">
                        Cost available for {exchangeBifurcation.costedCount} of {exchangeBifurcation.itemsCount} items
                      </span>
                    )}
                  </span>
                  <span className="text-gray-700">{formatSignedINR(exchangeBifurcation.newCostTotal)}</span>
                </div>
                <div className="flex justify-between items-center pt-2 border-t border-indigo-200 font-semibold">
                  <span className="text-indigo-950">
                    Total Swap Profit
                    <span className="block text-[11px] text-indigo-700 font-normal">New Charged − New Cost (exchanged items only)</span>
                  </span>
                  <span className={exchangeBifurcation.swapProfitTotal < 0 ? 'text-red-600' : 'text-emerald-700'}>
                    {formatSignedINR(exchangeBifurcation.swapProfitTotal)}
                  </span>
                </div>
              </div>
            )}
            {canSeeTotalColumn && filteredInvoices.length > 0 && !showExchange && (
              <div className="rounded-lg border border-gray-200 bg-gray-50 space-y-2 px-4 py-3 text-sm font-medium">
                <div>
                  <button
                    type="button"
                    onClick={() => setShowSalesBifurcation((prev) => !prev)}
                    className="w-full flex justify-between items-center text-left"
                  >
                    <span className="inline-flex items-center gap-1.5 text-gray-700">
                      <ChevronDown className={`h-4 w-4 text-gray-500 transition-transform ${showSalesBifurcation ? 'rotate-180' : ''}`} />
                      <span>Total Sales ({formatQuantity(totalSalesQty)} qty)</span>
                    </span>
                    <span className={totalSales < 0 ? 'text-red-600' : 'text-green-700'}>{formatSignedINR(totalSales)}</span>
                  </button>
                  {showSalesBifurcation && (
                    <div className="mt-1.5 pl-5 space-y-1 text-xs font-normal text-gray-600 border-l-2 border-green-200">
                      <div className="flex justify-between">
                        <span>Retail Paid ({formatQuantity(retailPaidQty)} qty)</span>
                        <span className="font-medium text-gray-800">{formatSignedINR(retailPaidSales)}</span>
                      </div>
                      <div className="flex justify-between">
                        <span>Retail Credit ({formatQuantity(retailCreditQty)} qty)</span>
                        <span className="font-medium text-amber-800">{formatSignedINR(retailCreditSales)}</span>
                      </div>
                      {wholesalePaidInvoices.length > 0 && (
                        <div className="flex justify-between">
                          <span>Wholesale Paid ({formatQuantity(wholesalePaidQty)} qty)</span>
                          <span className="font-medium text-gray-800">{formatSignedINR(wholesalePaidSales)}</span>
                        </div>
                      )}
                      <div className="flex justify-between">
                        <span>Wholesale Credit ({formatQuantity(wholesaleCreditQty)} qty)</span>
                        <span className="font-medium text-orange-800">{formatSignedINR(wholesaleCreditSales)}</span>
                      </div>
                    </div>
                  )}
                </div>
                <div className="flex justify-between items-center">
                  <span className="text-gray-700">Retail Profit ({formatQuantity(retailProfitQty)} qty)</span>
                  <span className={retailProfitDifference < 0 ? 'text-red-600' : 'text-green-700'}>{formatSignedINR(retailProfitDifference)}</span>
                </div>
                {wholesalePaidInvoices.length > 0 && (
                  <div className="flex justify-between items-center">
                    <span className="text-gray-700">Wholesale Paid Profit ({formatQuantity(wholesalePaidQty)} qty)</span>
                    <span className={wholesalePaidDifference < 0 ? 'text-red-600' : 'text-green-700'}>{formatSignedINR(wholesalePaidDifference)}</span>
                  </div>
                )}
                <div className="flex justify-between items-center">
                  <span className="text-gray-700">Wholesale Credit Profit ({formatQuantity(wholesaleCreditQty)} qty)</span>
                  <span className={wholesaleCreditDifference < 0 ? 'text-red-600' : 'text-orange-800'}>{formatSignedINR(wholesaleCreditDifference)}</span>
                </div>
                <div className="flex justify-between items-center">
                  <span className="text-gray-700">
                    Replacement Profit Less (−) ({standaloneReplItemsCount} item{standaloneReplItemsCount === 1 ? '' : 's'})
                    {standaloneReplRefunded > 0 && (
                      <span className="block text-[11px] text-red-700 font-normal">
                        Refunded -₹{formatNumber(standaloneReplRefunded)} · Cost -₹{formatNumber(standaloneReplCostRecovered)}
                      </span>
                    )}
                  </span>
                  <span className={replacementMarginImpact < 0 ? 'text-red-600 font-semibold' : 'text-gray-800'}>
                    {formatSignedINR(replacementMarginImpact)}
                  </span>
                </div>
                <div className="flex justify-between items-center">
                  <span className="text-gray-700">Repairing Profit ({repairProfitCount} job{repairProfitCount === 1 ? '' : 's'})</span>
                  <span className={repairProfit < 0 ? 'text-red-600' : 'text-purple-800'}>{formatSignedINR(repairProfit)}</span>
                </div>
                <div className="flex justify-between items-center pt-2 border-t border-gray-200 font-semibold">
                  <span className="text-gray-700">
                    Grand Total Profit
                    <span className="block text-[11px] text-gray-500 font-normal">Retail + Wholesale Credit + Repairing − Replacement</span>
                  </span>
                  <span className={combinedProfit < 0 ? 'text-red-600' : 'text-emerald-700'}>{formatSignedINR(combinedProfit)}</span>
                </div>
              </div>
            )}
          </div>
          )}
          {hasMoreRows && (
            <div className="flex flex-wrap items-center justify-between gap-3 px-4 py-3 mt-3 bg-gray-50 border border-gray-200 rounded-lg text-sm">
              <span className="text-gray-600">
                Showing {visibleInvoices.length} of {filteredInvoices.length} invoices
              </span>
              <div className="flex items-center gap-2">
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  onClick={() => setVisibleRowLimit((prev) => prev + 100)}
                >
                  Show 100 more
                </Button>
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  onClick={() => setVisibleRowLimit(filteredInvoices.length)}
                >
                  Show all ({filteredInvoices.length})
                </Button>
              </div>
            </div>
          )}
        </>
      )}
      {paginationInfo && !useFilteredMode && (
        <Card>
          <Pagination
            currentPage={paginationInfo.currentPage}
            totalPages={paginationInfo.totalPages}
            totalItems={paginationInfo.totalItems}
            pageSize={paginationInfo.pageSize}
            onPageChange={(page) => setCurrentPage(page)}
          />
        </Card>
      )}
    </div>
  );
}
