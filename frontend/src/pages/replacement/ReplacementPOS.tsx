import { useMemo, useState, useRef, useCallback, useEffect } from 'react';
import { useMutation, useQuery } from '@tanstack/react-query';
import { useNavigate } from 'react-router-dom';
import { posApi, customersApi, wabaApi } from '../../lib/api';
import {
  clearReplacementDraft,
  loadReplacementDraft,
  saveReplacementDraft,
} from '../../lib/replacementDraftStorage';
import { formatAppDate, formatNumber } from '../../lib/utils';
import ProductName from '../../components/ProductName';
import Button from '../../components/ui/Button';
import Input from '../../components/ui/Input';
import Select from '../../components/ui/Select';
import BarcodeScanner from '../../components/BarcodeScanner';
import ToastContainer from '../../components/ui/Toast';
import type { Toast } from '../../components/ui/Toast';
import {
  ArrowLeft,
  Camera,
  AlertTriangle,
  Trash2,
  ScanLine,
  Search,
  Barcode,
  Store,
  User,
  FileText,
  X,
  ShoppingCart,
  CheckCircle,
  XCircle,
} from 'lucide-react';

type LookupLine = {
  original_invoice_item_id: number;
  original_invoice_number: string;
  product_purchase_date?: string | null;
  original_sold_date?: string | null;
  original_purchase_date?: string | null;
  original_purchase_cost?: string | null;
  store_id?: number | null;
  store_name?: string | null;
  customer_id: number | null;
  customer_name: string | null;
  product_name: string | null;
  product_sku?: string | null;
  sold_barcode_value?: string | null;
  barcode_short?: string | null;
  barcode_full?: string | null;
  sold_unit_price: string;
  quantity: string;
};

type ReturnTagChoice = 'returned' | 'unknown' | 'defective';

function isValidReturnTag(t: ReturnTagChoice | null | undefined): t is ReturnTagChoice {
  return t === 'returned' || t === 'unknown' || t === 'defective';
}

type BasketRow = LookupLine & {
  /** Normalized value used for the successful lookup (typed or scanned), e.g. short code `FOL-29713`. */
  lookup_input?: string | null;
  /** `null` until the user picks a traffic-light tag (never auto-filled). */
  return_tag: ReturnTagChoice | null;
  /** Per-line accepted credit; server requires &gt; 0 for every line (draft and instant); must not exceed sold unit price. */
  accepted_return_price: string;
};

type SelectedCustomer = { id: number; name: string; phone?: string | null };

function todayYmd(): string {
  return new Date().toISOString().slice(0, 10);
}

function basketLineQty(r: BasketRow) {
  const q = parseFloat(String(r.quantity));
  return Number.isFinite(q) && q > 0 ? q : 1;
}

function normalizeReplacementBarcode(raw: string, strict: boolean): string {
  let v = raw.trim().toUpperCase();
  if (!strict) {
    v = v.replace(/[\s-]/g, '');
  }
  return v;
}

function acceptedUnitForLine(row: BasketRow): number {
  const a = parseFloat(String(row.accepted_return_price ?? '').trim());
  return Number.isFinite(a) && a > 0 ? a : 0;
}

const REPLACEMENT_POS_DRAFT_KEY = 'replacement_pos_draft_v1';

type ReplacementPosDraft = {
  selectedCustomer?: SelectedCustomer | null;
  mode?: 'instant' | 'pending';
  replacementDate?: string;
  settlementType?: 'cash' | 'upi' | 'mixed' | 'credit';
  cashAmount?: string;
  upiAmount?: string;
  basket?: BasketRow[];
};

export default function ReplacementPOS() {
  const navigate = useNavigate();
  const initialDraft = useMemo(
    () => loadReplacementDraft<ReplacementPosDraft>(REPLACEMENT_POS_DRAFT_KEY),
    []
  );
  const [selectedCustomer, setSelectedCustomer] = useState<SelectedCustomer | null>(
    () => initialDraft?.selectedCustomer ?? null
  );
  const [customerSearch, setCustomerSearch] = useState('');
  const [customerSearchSelectedIndex, setCustomerSearchSelectedIndex] = useState(-1);
  const [mode, setMode] = useState<'instant' | 'pending'>(
    () => (initialDraft?.mode === 'instant' || initialDraft?.mode === 'pending' ? initialDraft.mode : 'pending')
  );
  const [replacementDate, setReplacementDate] = useState<string>(
    () => initialDraft?.replacementDate || todayYmd()
  );
  const [settlementType, setSettlementType] = useState<'cash' | 'upi' | 'mixed' | 'credit'>(
    () =>
      initialDraft?.settlementType && ['cash', 'upi', 'mixed', 'credit'].includes(initialDraft.settlementType)
        ? initialDraft.settlementType
        : 'cash'
  );
  const [cashAmount, setCashAmount] = useState(() => initialDraft?.cashAmount ?? '');
  const [upiAmount, setUpiAmount] = useState(() => initialDraft?.upiAmount ?? '');
  const [barcodeInput, setBarcodeInput] = useState('');
  const [barcodeStatus, setBarcodeStatus] = useState<'idle' | 'success' | 'error'>('idle');
  const [barcodeMessage, setBarcodeMessage] = useState('');
  const [strictStickerMode, setStrictStickerMode] = useState(true);
  const [showScanner, setShowScanner] = useState(false);
  const [basket, setBasket] = useState<BasketRow[]>(
    () => (Array.isArray(initialDraft?.basket) ? initialDraft.basket : [])
  );
  const [ambiguousMatches, setAmbiguousMatches] = useState<LookupLine[] | null>(null);
  const [toasts, setToasts] = useState<Toast[]>([]);
  const [now, setNow] = useState(() => new Date());
  const barcodeInputRef = useRef<HTMLInputElement>(null);
  const customerInputRef = useRef<HTMLInputElement>(null);
  const customerManuallyChosenRef = useRef(false);
  /** Last barcode / short code sent to lookup (used when resolving ambiguous matches). */
  const lastLookupInputRef = useRef<string>('');

  const showToast = useCallback((message: string, type: 'success' | 'error' | 'info' = 'success') => {
    const id = Math.random().toString(36).substring(7);
    setToasts((prev) => [...prev, { id, message, type }]);
  }, []);
  const removeToast = (id: string) => setToasts((prev) => prev.filter((t) => t.id !== id));

  useEffect(() => {
    const t = setInterval(() => setNow(new Date()), 1000);
    return () => clearInterval(t);
  }, []);

  useEffect(() => {
    barcodeInputRef.current?.focus();
  }, []);

  useEffect(() => {
    if (basket.length === 0 && !selectedCustomer) {
      clearReplacementDraft(REPLACEMENT_POS_DRAFT_KEY);
      return;
    }
    saveReplacementDraft<ReplacementPosDraft>(REPLACEMENT_POS_DRAFT_KEY, {
      selectedCustomer,
      mode,
      replacementDate,
      settlementType,
      cashAmount,
      upiAmount,
      basket,
    });
  }, [basket, selectedCustomer, mode, replacementDate, settlementType, cashAmount, upiAmount]);

  const { data: customersResults } = useQuery({
    queryKey: ['customers-search', customerSearch],
    queryFn: async () => {
      const q = customerSearch.trim();
      if (q.length < 2) return [];
      const res = await customersApi.list({ search: q });
      const d = res.data;
      return Array.isArray(d) ? d : d?.results || [];
    },
    enabled: customerSearch.trim().length >= 2,
  });

  const customersList = useMemo(() => (Array.isArray(customersResults) ? customersResults : []), [customersResults]);

  const customerWarning = useMemo(() => {
    const ids = new Set(basket.map((r) => r.customer_id).filter((x) => x != null));
    return ids.size > 1;
  }, [basket]);

  const storeWarning = useMemo(() => {
    const ids = new Set(basket.map((r) => r.store_id).filter((x) => x != null));
    return ids.size > 1;
  }, [basket]);

  const derivedStoreLabel = useMemo(() => {
    if (!basket.length) return null;
    const first = basket[0];
    return first.store_name || (first.store_id != null ? `Store #${first.store_id}` : null);
  }, [basket]);

  const allLinesHaveReturnTag = useMemo(
    () => basket.length > 0 && basket.every((r) => isValidReturnTag(r.return_tag)),
    [basket]
  );

  const totalQty = useMemo(() => basket.reduce((s, r) => s + basketLineQty(r), 0), [basket]);

  const totalOriginalSold = useMemo(
    () =>
      basket.reduce((s, r) => {
        const sold = parseFloat(r.sold_unit_price || '0') || 0;
        return s + sold * basketLineQty(r);
      }, 0),
    [basket]
  );

  const totalOriginalCost = useMemo(
    () =>
      basket.reduce((s, r) => {
        const cost = parseFloat(r.original_purchase_cost || '0');
        return s + (Number.isFinite(cost) && cost > 0 ? cost * basketLineQty(r) : 0);
      }, 0),
    [basket]
  );

  const hasKnownOriginalCost = useMemo(
    () => basket.some((r) => {
      const cost = parseFloat(r.original_purchase_cost || '0');
      return Number.isFinite(cost) && cost > 0;
    }),
    [basket]
  );

  const totalAcceptedCredit = useMemo(
    () => basket.reduce((s, r) => s + acceptedUnitForLine(r) * basketLineQty(r), 0),
    [basket]
  );

  const totalExtraMargin = useMemo(
    () =>
      basket.reduce((s, r) => {
        const acc = acceptedUnitForLine(r);
        if (acc <= 0) return s;
        const sold = parseFloat(r.sold_unit_price || '0') || 0;
        return s + Math.max(0, sold - acc) * basketLineQty(r);
      }, 0),
    [basket]
  );

  const originalBuyerNames = useMemo(() => {
    const names = Array.from(
      new Set(basket.map((r) => (r.customer_name || '').trim()).filter(Boolean))
    );
    return names;
  }, [basket]);

  const isCrossCustomerReturn = useMemo(() => {
    if (!selectedCustomer || basket.length === 0) return false;
    return basket.some(
      (r) => r.customer_id != null && r.customer_id !== selectedCustomer.id
    );
  }, [basket, selectedCustomer]);

  const addLineFromLookup = useCallback((line: LookupLine, lookupInput?: string | null) => {
    if (!line?.original_invoice_item_id) {
      showToast('Unexpected lookup response', 'error');
      return;
    }
    const trimmedLookup = lookupInput?.trim() || '';
    let isDuplicate = false;
    setBasket((prev) => {
      if (prev.some((b) => b.original_invoice_item_id === line.original_invoice_item_id)) {
        isDuplicate = true;
        return prev;
      }
      return [
        ...prev,
        {
          ...line,
          lookup_input: trimmedLookup || null,
          return_tag: null,
          accepted_return_price: '',
        },
      ];
    });
    if (isDuplicate) {
      setBarcodeStatus('success');
      setBarcodeMessage('Item already in cart');
      setTimeout(() => {
        setBarcodeStatus('idle');
        setBarcodeMessage('');
      }, 1500);
      return;
    }
    setAmbiguousMatches(null);
    setBarcodeInput('');
    setBarcodeStatus('success');
    setBarcodeMessage('Added to cart');
    setTimeout(() => {
      setBarcodeStatus('idle');
      setBarcodeMessage('');
    }, 1500);
  }, [showToast]);

  const lookupMutation = useMutation({
    mutationFn: async (barcode: string) => {
      const data = (await posApi.replacement.replacementPos.lookup({ barcode })).data;
      return { data, lookupInput: barcode };
    },
    onSuccess: ({ data, lookupInput }) => {
      lastLookupInputRef.current = lookupInput;
      if (data.ambiguous && Array.isArray(data.matches)) {
        setAmbiguousMatches(data.matches);
        setBarcodeStatus('idle');
        setBarcodeMessage('');
        return;
      }
      const line = data.line as LookupLine;
      addLineFromLookup(line, lookupInput);
    },
    onError: (err: any) => {
      const msg =
        err?.response?.data?.message ||
        err?.response?.data?.error ||
        err?.message ||
        'Lookup failed';
      setBarcodeStatus('error');
      setBarcodeMessage(String(msg));
      showToast(String(msg), 'error');
    },
  });

  const createMutation = useMutation({
    mutationFn: async (payload: Parameters<typeof posApi.replacement.replacementPos.create>[0]) =>
      (await posApi.replacement.replacementPos.create(payload)).data,
    onSuccess: (inv) => {
      if (inv?.id) {
        wabaApi.autoDispatchPosInvoice(Number(inv.id)).catch(() => {});
      }
      clearReplacementDraft(REPLACEMENT_POS_DRAFT_KEY);
      showToast(mode === 'instant' ? 'Return finalized' : 'Draft saved');
      navigate(`/invoices/${inv.id}`);
    },
    onError: (err: any) => {
      const msg = err?.response?.data?.error || err?.response?.data?.message || err?.message || 'Create failed';
      showToast(String(msg), 'error');
    },
  });

  const runLookup = useCallback(() => {
    const el = barcodeInputRef.current;
    const raw = (el?.value ?? barcodeInput).trim();
    if (!raw) return;
    const v = normalizeReplacementBarcode(raw, strictStickerMode);
    if (!v) return;
    setBarcodeStatus('idle');
    setBarcodeMessage('');
    lookupMutation.mutate(v);
  }, [barcodeInput, lookupMutation, strictStickerMode]);

  const pickAmbiguous = (line: LookupLine) => {
    addLineFromLookup(line, lastLookupInputRef.current || null);
  };

  const submitCreate = () => {
    if (storeWarning) {
      showToast('All lines must be from the same store. Remove lines from a different sale.', 'error');
      return;
    }
    if (!basket.length) {
      showToast('Add at least one line item', 'error');
      return;
    }
    if (!selectedCustomer?.id) {
      showToast('Please select a customer in "Brought By / Ledger to Reduce" before continuing.', 'error');
      customerInputRef.current?.focus();
      return;
    }
    for (const row of basket) {
      if (!isValidReturnTag(row.return_tag)) {
        showToast(
          'Select a return tag (green / red / yellow) for every line item. Each line needs returned, unknown, or defective.',
          'error',
        );
        return;
      }
    }
    for (const row of basket) {
      const sold = parseFloat(row.sold_unit_price || '0');
      if (!sold || sold <= 0) {
        showToast(`Missing sold unit price for ${row.product_name || 'item'}`, 'error');
        return;
      }
    }
    for (const row of basket) {
      const acc = parseFloat(String(row.accepted_return_price ?? '').trim());
      if (!Number.isFinite(acc) || acc <= 0) {
        showToast(
          mode === 'instant'
            ? `Instant return: enter accepted price greater than 0 for ${row.product_name || 'item'}`
            : `Enter accepted price greater than 0 for each line (${row.product_name || 'item'}) — drafts require the same.`,
          'error',
        );
        return;
      }
    }
    for (const row of basket) {
      const raw = String(row.accepted_return_price ?? '').trim();
      const acc = parseFloat(raw);
      const sold = parseFloat(row.sold_unit_price || '0');
      if (raw !== '' && Number.isFinite(acc) && acc > 0 && acc > sold) {
        showToast(
          `Accepted price cannot exceed sold unit price (₹${formatNumber(sold)}) for ${row.product_name || 'item'}`,
          'error',
        );
        return;
      }
    }
    createMutation.mutate({
      customer: selectedCustomer?.id,
      mode,
      replacement_date: replacementDate,
      settlement_invoice_type: settlementType,
      cash_amount: settlementType === 'mixed' ? cashAmount : undefined,
      upi_amount: settlementType === 'mixed' ? upiAmount : undefined,
      lines: basket.map((b) => {
        const raw = String(b.accepted_return_price ?? '').trim();
        const parsed = parseFloat(raw);
        return {
          original_invoice_item_id: b.original_invoice_item_id,
          return_tag: b.return_tag as ReturnTagChoice,
          accepted_return_price: String(parsed),
        };
      }),
    });
  };

  const clearBasket = () => {
    if (!basket.length) return;
    if (window.confirm('Clear all return line items from this list?')) {
      setBasket([]);
      setSelectedCustomer(null);
      clearReplacementDraft(REPLACEMENT_POS_DRAFT_KEY);
    }
  };

  return (
    <div className="space-y-6">
      <ToastContainer toasts={toasts} onRemove={removeToast} />

      <div className="flex flex-col sm:flex-row items-start sm:items-center justify-between gap-4">
        <div className="flex flex-col sm:flex-row items-start sm:items-center gap-3 sm:gap-4 flex-1 w-full sm:w-auto">
          <Button variant="outline" size="sm" onClick={() => navigate('/replacement')} className="shrink-0">
            <ArrowLeft className="h-4 w-4 mr-1" />
            Back
          </Button>
          <div className="flex items-center gap-2 min-w-0">
            <ScanLine className="h-7 w-7 sm:h-8 sm:w-8 text-blue-600 shrink-0" />
            <div>
              <h1 className="text-xl sm:text-2xl font-bold text-gray-900">Replacement POS</h1>
              <p className="text-sm text-gray-600">
                Store comes from the original sale for each scanned barcode. Choose a return tag (traffic lights) for every
                line. Draft (pending) and instant both require an accepted unit price greater than 0 per line — not above
                that line&apos;s sold unit price.
              </p>
            </div>
          </div>
        </div>
        <div className="flex items-center gap-2 w-full sm:w-auto justify-end">
          <span
            className="text-sm text-gray-600 tabular-nums whitespace-nowrap"
            title={formatAppDate(now, { includeTime: true, withSeconds: true, empty: '' })}
          >
            {formatAppDate(now, { includeTime: true, withSeconds: true, empty: '' })}
          </span>
        </div>
      </div>

      {customerWarning && (
        <div className="flex items-start gap-2 rounded-xl border border-amber-200 bg-amber-50 p-4 text-amber-900 text-sm shadow-sm">
          <AlertTriangle className="h-5 w-5 shrink-0 mt-0.5" />
          <span>
            Line items are linked to different customers. Choose the customer for this return invoice; the server records a
            warning when sources differ.
          </span>
        </div>
      )}

      {storeWarning && (
        <div className="flex items-start gap-2 rounded-xl border border-red-200 bg-red-50 p-4 text-red-900 text-sm shadow-sm">
          <AlertTriangle className="h-5 w-5 shrink-0 mt-0.5" />
          <span>
            Cart mixes lines from more than one store. You cannot create one return for this combination — remove items until
            every line is from the same store.
          </span>
        </div>
      )}

      <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
        <div className="lg:col-span-2 space-y-3 sm:space-y-4">
          <div className="bg-white rounded-2xl shadow p-4 sm:p-5">
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-4 sm:gap-5">
              <div className="space-y-3">
                {/* Field 1: Bought By (Original Customer from scanned invoice) */}
                <div>
                  <label className="block text-xs font-semibold text-gray-600 uppercase tracking-wide mb-1.5">
                    <User className="h-3.5 w-3.5 inline mr-1" />
                    Bought By (Original Customer)
                  </label>
                  <div className="w-full min-h-[42px] px-3 py-2 rounded-lg border-2 border-gray-200 bg-gray-50 flex flex-wrap items-center gap-1.5 text-sm">
                    {originalBuyerNames.length > 0 ? (
                      originalBuyerNames.map((name) => (
                        <span
                          key={name}
                          className="inline-flex items-center gap-1 px-2.5 py-0.5 rounded-md bg-white border border-gray-300 text-gray-800 font-semibold text-xs"
                        >
                          <User className="h-3.5 w-3.5 text-gray-500" />
                          {name}
                        </span>
                      ))
                    ) : (
                      <span className="text-gray-400 text-xs">Auto-filled when you scan a sold barcode</span>
                    )}
                  </div>
                </div>

                {/* Field 2: Brought By / Returning Customer (Whose Ledger to Reduce) */}
                <div>
                <div className="flex items-center justify-between gap-2 mb-1.5">
                  <label className="block text-xs font-semibold text-gray-700 uppercase tracking-wide">
                    <User className="h-3.5 w-3.5 inline mr-1 text-indigo-600" />
                    Brought By / Ledger to Reduce <span className="text-red-500">*</span>
                  </label>
                  {selectedCustomer && !customerSearch ? (
                    <button
                      type="button"
                      onClick={() => {
                        customerManuallyChosenRef.current = true;
                        setSelectedCustomer(null);
                        setCustomerSearch('');
                        setTimeout(() => customerInputRef.current?.focus(), 0);
                      }}
                      className="text-xs font-semibold text-indigo-700 hover:text-indigo-900 bg-indigo-50 hover:bg-indigo-100 border border-indigo-200 px-2 py-0.5 rounded-md transition-colors shrink-0"
                    >
                      Change
                    </button>
                  ) : basket.length > 0 && basket[0]?.customer_id && !customerWarning ? (
                    <button
                      type="button"
                      onClick={() => {
                        customerManuallyChosenRef.current = true;
                        setSelectedCustomer({
                          id: basket[0].customer_id!,
                          name: basket[0].customer_name || `Customer #${basket[0].customer_id}`,
                        });
                        setCustomerSearch('');
                      }}
                      className="text-xs font-semibold text-blue-700 hover:text-blue-900 bg-blue-50 hover:bg-blue-100 border border-blue-200 px-2 py-0.5 rounded-md transition-colors shrink-0"
                    >
                      Same as Bought By
                    </button>
                  ) : null}
                </div>
                <div className="relative">
                  {selectedCustomer && !customerSearch && (
                    <div className="absolute left-3 top-1/2 -translate-y-1/2 z-10 flex items-center pointer-events-none">
                      <div className="flex items-center gap-1.5 bg-blue-100 text-blue-800 px-2.5 py-1.5 rounded-md border border-blue-300 shadow-sm pointer-events-auto">
                        <User className="h-4 w-4 flex-shrink-0" />
                        <span className="text-sm font-semibold truncate max-w-[140px] sm:max-w-[220px]">
                          {selectedCustomer.name}
                        </span>
                        <button
                          type="button"
                          onClick={(e) => {
                            e.stopPropagation();
                            e.preventDefault();
                            customerManuallyChosenRef.current = true;
                            setSelectedCustomer(null);
                            setTimeout(() => customerInputRef.current?.focus(), 0);
                          }}
                          className="ml-1 p-0.5 rounded hover:bg-blue-200 text-blue-700 hover:text-blue-900 transition-colors flex-shrink-0"
                          title="Change customer whose ledger to reduce"
                        >
                          <X className="h-4 w-4" />
                        </button>
                      </div>
                    </div>
                  )}
                  <Input
                    ref={customerInputRef}
                    placeholder={
                      selectedCustomer && !customerSearch
                        ? ''
                        : 'Type customer name (e.g. PANKAJ) whose ledger to reduce...'
                    }
                    value={customerSearch}
                    onChange={(e) => {
                      setCustomerSearch(e.target.value);
                      setCustomerSearchSelectedIndex(-1);
                      if (e.target.value.trim() && selectedCustomer) {
                        customerManuallyChosenRef.current = true;
                        setSelectedCustomer(null);
                      }
                    }}
                    onKeyDown={(e: React.KeyboardEvent<HTMLInputElement>) => {
                      if (e.key === 'Enter' && customerSearch.trim()) {
                        e.preventDefault();
                        if (customersList.length > 0 && customerSearchSelectedIndex >= 0) {
                          const c = customersList[customerSearchSelectedIndex];
                          customerManuallyChosenRef.current = true;
                          setSelectedCustomer({
                            id: c.id,
                            name: c.name,
                            phone: c.phone,
                          });
                          setCustomerSearch('');
                          setCustomerSearchSelectedIndex(-1);
                        }
                      } else if (e.key === 'ArrowDown') {
                        e.preventDefault();
                        const max = Math.max(0, customersList.length - 1);
                        setCustomerSearchSelectedIndex((prev) => (prev < max ? prev + 1 : prev));
                      } else if (e.key === 'ArrowUp') {
                        e.preventDefault();
                        setCustomerSearchSelectedIndex((prev) => (prev > 0 ? prev - 1 : -1));
                      } else if (e.key === 'Escape') {
                        setCustomerSearchSelectedIndex(-1);
                        setCustomerSearch('');
                      }
                    }}
                    className={`w-full h-11 text-sm font-medium border-2 rounded-lg transition-all ${
                      selectedCustomer && !customerSearch ? 'pl-[185px] sm:pl-[270px]' : ''
                    }`}
                  />
                  {customerSearch && customersList.length > 0 && (
                    <div className="absolute z-10 w-full mt-1 bg-white border border-gray-200 rounded-lg shadow-lg max-h-48 overflow-y-auto">
                      {customersList.map((customer: { id: number; name: string; phone?: string; customer_group_name?: string }, index: number) => {
                        const isSelected = index === customerSearchSelectedIndex;
                        return (
                          <button
                            key={customer.id}
                            type="button"
                            onClick={() => {
                              customerManuallyChosenRef.current = true;
                              setSelectedCustomer({
                                id: customer.id,
                                name: customer.name,
                                phone: customer.phone,
                              });
                              setCustomerSearch('');
                              setCustomerSearchSelectedIndex(-1);
                            }}
                            className={`w-full text-left px-4 py-2 border-b last:border-b-0 ${
                              isSelected ? 'bg-blue-100' : 'hover:bg-blue-50'
                            }`}
                            onMouseEnter={() => setCustomerSearchSelectedIndex(index)}
                          >
                            <div className="flex items-center justify-between gap-2">
                              <div className="font-medium">{customer.name}</div>
                              {customer.customer_group_name && (
                                <span className="px-1.5 py-0.5 bg-blue-100 text-blue-700 text-[10px] uppercase tracking-wider rounded font-bold shrink-0">
                                  {customer.customer_group_name}
                                </span>
                              )}
                            </div>
                            {customer.phone && <div className="text-sm text-gray-500">{customer.phone}</div>}
                          </button>
                        );
                      })}
                    </div>
                  )}
                </div>
                <p className="mt-1.5 text-[11px] text-gray-500">
                  Required: select the customer whose ledger should be reduced (same as <strong>Bought By</strong> or another customer like PANKAJ).
                </p>
                </div>
                <div>
                <label className="block text-xs font-semibold text-gray-700 uppercase tracking-wide mb-1.5">
                  Replacement Date (When is replacement of?)
                </label>
                <Input
                  type="date"
                  value={replacementDate}
                  onChange={(e) => setReplacementDate(e.target.value)}
                  className="w-full h-11 text-sm font-semibold py-2.5 px-3 border-2 rounded-lg"
                />
                {isCrossCustomerReturn && originalBuyerNames.length > 0 && (
                  <div className="mt-2 rounded-lg border border-indigo-200 bg-indigo-50 px-3 py-2 text-xs text-indigo-900">
                    <strong>Cross-Customer Return:</strong> Bought by{' '}
                    <span className="font-semibold">{originalBuyerNames.join(', ')}</span> &rarr; Brought by / Ledger reduced for{' '}
                    <span className="font-semibold">{selectedCustomer?.name}</span>.
                  </div>
                )}
                </div>
              </div>

              <div>
                <label className="block text-sm font-semibold text-gray-700 mb-2.5">
                  <FileText className="h-4 w-4 inline mr-1.5" />
                  Return mode & settlement
                </label>
                <Select
                  value={mode}
                  onChange={(e) => setMode(e.target.value as 'instant' | 'pending')}
                  className="w-full h-11 text-sm font-semibold py-2.5 px-3 border-2 rounded-lg hover:border-gray-400 cursor-pointer transition-all"
                >
                  <option value="pending">PENDING — save draft (finalize from invoice)</option>
                  <option value="instant">INSTANT — post to ledger & stock now</option>
                </Select>
                <p className="mt-1.5 text-xs text-gray-500">
                  Pending keeps the return off the ledger until you complete it from the invoice. Instant applies stock and
                  ledger immediately.
                </p>

                {mode === 'instant' && (
                  <div className="mt-3 space-y-3">
                    <label className="block text-xs font-semibold text-gray-700 uppercase tracking-wide">
                      Settlement type
                    </label>
                    <Select
                      value={settlementType}
                      onChange={(e) => setSettlementType(e.target.value as typeof settlementType)}
                      className="w-full h-11 text-sm font-semibold py-2.5 px-3 border-2 rounded-lg hover:border-gray-400 cursor-pointer transition-all"
                    >
                      <option value="cash">CASH</option>
                      <option value="upi">UPI</option>
                      <option value="credit">CREDIT</option>
                      <option value="mixed">CASH + UPI</option>
                    </Select>
                    <p className="mt-2 text-xs text-gray-600 bg-gray-50 border border-gray-200 rounded-lg px-3 py-2">
                      <strong>CASH:</strong> Deducted from Dashboard Cash on the chosen Replacement Date (not added to Ledger).{' '}
                      <strong>UPI:</strong> Deducted from Dashboard UPI only.{' '}
                      <strong>CASH + UPI:</strong> Deducted from Dashboard Cash &amp; UPI split amounts.{' '}
                      <strong>CREDIT:</strong> Posted directly to the selected customer&apos;s Ledger Book.
                    </p>
                    {settlementType === 'mixed' && (
                      <div className="space-y-2 bg-blue-50 border border-blue-200 rounded-lg p-3">
                        <div className="flex items-center gap-2 text-xs font-semibold text-blue-900 mb-1">
                          <FileText className="h-3.5 w-3.5" />
                          Split payment amounts
                        </div>
                        <div className="grid grid-cols-2 gap-2">
                          <div>
                            <label className="block text-xs font-medium text-gray-700 mb-1">Cash (₹)</label>
                            <Input
                              type="number"
                              step="0.01"
                              min="0"
                              placeholder="0.00"
                              value={cashAmount}
                              onChange={(e) => {
                                const value = e.target.value;
                                setCashAmount(value);
                                if (value && totalAcceptedCredit > 0) {
                                  const cash = parseFloat(value) || 0;
                                  setUpiAmount(formatNumber(Math.max(0, totalAcceptedCredit - cash), 2, false));
                                }
                              }}
                              className="w-full text-xs h-10 border-2"
                            />
                          </div>
                          <div>
                            <label className="block text-xs font-medium text-gray-700 mb-1">UPI (₹)</label>
                            <Input
                              type="number"
                              step="0.01"
                              min="0"
                              placeholder="0.00"
                              value={upiAmount}
                              onChange={(e) => {
                                const value = e.target.value;
                                setUpiAmount(value);
                                if (value && totalAcceptedCredit > 0) {
                                  const upi = parseFloat(value) || 0;
                                  setCashAmount(formatNumber(Math.max(0, totalAcceptedCredit - upi), 2, false));
                                }
                              }}
                              className="w-full text-xs h-10 border-2"
                            />
                          </div>
                        </div>
                      </div>
                    )}
                  </div>
                )}
              </div>
            </div>
          </div>

          <div className="bg-white rounded-2xl shadow p-3 sm:p-4">
            <div className="relative">
              <input
                ref={barcodeInputRef}
                type="text"
                placeholder="Scan or type sold barcode / sticker…"
                value={barcodeInput}
                autoComplete="off"
                onChange={(e) => {
                  setBarcodeInput(e.target.value);
                  if (showScanner) setShowScanner(false);
                  if (barcodeMessage) {
                    setBarcodeStatus('idle');
                    setBarcodeMessage('');
                  }
                }}
                onInput={(e) => {
                  const target = e.target as HTMLInputElement;
                  if (target.value !== barcodeInput) {
                    setBarcodeInput(target.value);
                  }
                }}
                onKeyDown={(e) => {
                  if (e.key === 'Enter') {
                    e.preventDefault();
                    e.stopPropagation();
                    runLookup();
                  }
                }}
                className={`block w-full pl-10 pr-28 py-2.5 border rounded-lg shadow-sm focus:outline-none focus:ring-2 focus:ring-blue-500 focus:border-blue-500 transition-colors text-base sm:text-sm ${
                  barcodeStatus === 'error'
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
                  type="button"
                  onClick={() => setStrictStickerMode(!strictStickerMode)}
                  variant="outline"
                  size="sm"
                  className={`whitespace-nowrap transition-all ${
                    strictStickerMode
                      ? '!bg-blue-600 !text-white !border-blue-600 hover:!bg-blue-700 hover:!border-blue-700'
                      : '!bg-white !text-gray-600 !border-gray-300 hover:!bg-gray-50'
                  }`}
                  title={
                    strictStickerMode
                      ? 'Strict sticker match (ON) — spaces/hyphens preserved'
                      : 'Flexible match (OFF) — ignore spaces and hyphens'
                  }
                >
                  <Barcode className="h-4 w-4" />
                </Button>
                <Button
                  type="button"
                  onClick={() => setShowScanner(true)}
                  variant="outline"
                  size="sm"
                  className="whitespace-nowrap"
                  title="Open camera scanner"
                >
                  <Camera className="h-4 w-4" />
                </Button>
              </div>
            </div>
            {barcodeMessage && (
              <div
                className={`flex items-center space-x-2 text-sm mt-2 ${
                  barcodeStatus === 'success' ? 'text-green-600' : 'text-red-600'
                }`}
              >
                {barcodeStatus === 'success' ? <CheckCircle className="h-4 w-4" /> : <XCircle className="h-4 w-4" />}
                <span>{barcodeMessage}</span>
              </div>
            )}
          </div>

          {ambiguousMatches && ambiguousMatches.length > 0 && (
            <div className="bg-amber-50/80 border border-amber-200 rounded-2xl shadow p-4 sm:p-5">
              <h3 className="text-sm font-semibold text-amber-900 mb-3 flex items-center gap-2">
                <AlertTriangle className="h-4 w-4" />
                Multiple matches — pick the correct line
              </h3>
              <div className="space-y-2 max-h-64 overflow-y-auto">
                {ambiguousMatches.map((m) => (
                  <button
                    key={`${m.original_invoice_item_id}-${m.original_invoice_number}`}
                    type="button"
                    className="w-full text-left border border-amber-200 rounded-lg p-3 bg-white hover:bg-amber-50/80 text-sm shadow-sm transition-colors"
                    onClick={() => pickAmbiguous(m)}
                  >
                    <span className="font-medium text-gray-900">{m.product_name}</span>
                    <div className="text-gray-600 mt-0.5">
                      <span className="font-mono text-xs text-gray-800">
                        {m.sold_barcode_value || m.barcode_short || m.barcode_full || '—'}
                      </span>
                      <span>
                        {' '}
                        — {m.original_invoice_number}
                        {m.store_name ? ` · ${m.store_name}` : ''} (sold ₹{formatNumber(parseFloat(m.sold_unit_price || '0'))})
                      </span>
                    </div>
                  </button>
                ))}
              </div>
              <Button variant="outline" className="mt-3" size="sm" onClick={() => setAmbiguousMatches(null)}>
                Cancel
              </Button>
            </div>
          )}

          <div className="bg-white rounded-2xl shadow-lg border border-gray-100 p-4 sm:p-6">
            <div className="flex items-center justify-between mb-4 sm:mb-6">
              <h2 className="text-xl sm:text-2xl font-bold text-gray-900">Cart Items</h2>
              {basket.length > 0 && (
                <Button
                  variant="outline"
                  size="sm"
                  onClick={clearBasket}
                  className="flex items-center gap-1.5 text-red-600 border-red-300 hover:bg-red-50"
                >
                  <Trash2 className="h-4 w-4" />
                  <span className="hidden sm:inline">Clear all</span>
                </Button>
              )}
            </div>

            {basket.length === 0 ? (
              <div className="text-center py-16">
                <div className="inline-flex items-center justify-center w-20 h-20 rounded-full bg-gray-100 mb-4">
                  <ShoppingCart className="h-10 w-10 text-gray-400" />
                </div>
                <p className="text-lg font-semibold text-gray-600 mb-1">Cart is empty</p>
                <p className="text-sm text-gray-500">Scan sold barcodes to add return line items</p>
              </div>
            ) : (
              <div className="border rounded-xl divide-y divide-gray-200 overflow-hidden">
                {basket.map((row) => {
                  const qty = basketLineQty(row);
                  const unitSold = parseFloat(row.sold_unit_price || '0') || 0;
                  const unitCostRaw = parseFloat(row.original_purchase_cost || '');
                  const hasUnitCost = Number.isFinite(unitCostRaw) && unitCostRaw > 0;
                  const acceptedRaw = String(row.accepted_return_price ?? '').trim();
                  const acceptedParsed = parseFloat(acceptedRaw);
                  const acceptedTooHigh =
                    acceptedRaw !== '' &&
                    Number.isFinite(acceptedParsed) &&
                    acceptedParsed > 0 &&
                    unitSold > 0 &&
                    acceptedParsed > unitSold;
                  const extraLine =
                    Number.isFinite(acceptedParsed) && acceptedParsed > 0 && unitSold >= acceptedParsed
                      ? (unitSold - acceptedParsed) * qty
                      : null;

                  return (
                    <div
                      key={row.original_invoice_item_id}
                      className="p-4 bg-white hover:bg-blue-50/20 transition-colors"
                    >
                      <div className="flex flex-col xl:flex-row xl:items-start justify-between gap-3">
                        <div className="flex-1 min-w-0">
                          <div className="flex flex-wrap items-center gap-2">
                            <ProductName
                              as="div"
                              className="font-bold text-sm text-gray-900 leading-snug"
                              name={row.product_name}
                            />
                            {qty !== 1 && (
                              <span className="px-2 py-0.5 rounded-md text-[10px] font-bold bg-slate-100 text-slate-700 border border-slate-200">
                                Qty: {formatNumber(qty, 3)}
                              </span>
                            )}
                          </div>

                          <div className="mt-2 flex flex-wrap items-center gap-1.5 text-[11px]">
                            <span className="inline-flex items-center gap-1 font-mono font-semibold bg-white text-gray-800 border border-gray-200 px-2 py-0.5 rounded-md shadow-2xs">
                              <Barcode className="h-3 w-3 text-gray-400" />
                              {row.lookup_input || row.sold_barcode_value || row.barcode_short || row.barcode_full || '—'}
                            </span>
                            <span className="font-mono text-gray-600 bg-white border border-gray-200 px-2 py-0.5 rounded-md">
                              {row.original_invoice_number}
                            </span>
                            {row.product_purchase_date && (
                              <span className="inline-flex items-center gap-1 bg-slate-100 text-slate-700 px-2 py-0.5 rounded-md">
                                <span className="text-slate-500">Purchased</span>
                                <strong className="font-semibold text-slate-900">
                                  {formatAppDate(row.product_purchase_date, { includeTime: false, empty: '' })}
                                </strong>
                              </span>
                            )}
                            {(row.original_sold_date || row.original_purchase_date) && (
                              <span className="inline-flex items-center gap-1 bg-slate-100 text-slate-700 px-2 py-0.5 rounded-md">
                                <span className="text-slate-500">Sold</span>
                                <strong className="font-semibold text-slate-900">
                                  {formatAppDate(row.original_sold_date || row.original_purchase_date, { includeTime: false, empty: '' })}
                                </strong>
                              </span>
                            )}
                            {row.customer_name && (
                              <span className="inline-flex items-center gap-1 bg-indigo-50 text-indigo-800 border border-indigo-100 px-2 py-0.5 rounded-md">
                                <span className="text-indigo-500">Buyer</span>
                                <strong className="font-semibold">{row.customer_name}</strong>
                              </span>
                            )}
                          </div>
                        </div>

                        <div className="flex flex-wrap items-stretch gap-2 shrink-0">
                          <div className="rounded-lg border border-gray-200 bg-white px-3 py-1.5 text-right min-w-[82px] flex flex-col justify-center">
                            <span className="text-[10px] font-semibold uppercase tracking-wide text-gray-400">Orig. Cost</span>
                            <span className="text-sm font-bold text-gray-800">
                              {hasUnitCost ? `₹${formatNumber(unitCostRaw)}` : '—'}
                            </span>
                          </div>

                          <div className="rounded-lg border border-gray-200 bg-white px-3 py-1.5 text-right min-w-[90px] flex flex-col justify-center">
                            <span className="text-[10px] font-semibold uppercase tracking-wide text-gray-400">Sold Price</span>
                            <span className="text-sm font-bold text-gray-900">₹{formatNumber(unitSold)}</span>
                            {hasUnitCost && unitSold > 0 && (
                              <span className="text-[10px] font-medium text-emerald-700 leading-tight">
                                Margin ₹{formatNumber(unitSold - unitCostRaw)}
                              </span>
                            )}
                          </div>

                          <div
                            className={`flex flex-col items-center justify-center gap-1 rounded-lg px-2.5 py-1.5 min-w-[92px] ${
                              row.return_tag == null
                                ? 'ring-1 ring-amber-300 bg-amber-50'
                                : row.return_tag === 'defective'
                                ? 'border border-red-200 bg-red-50/70'
                                : row.return_tag === 'returned'
                                ? 'border border-emerald-200 bg-emerald-50/70'
                                : 'border border-yellow-200 bg-yellow-50/70'
                            }`}
                          >
                            <div className="flex items-center gap-1.5">
                              <button
                                type="button"
                                onClick={() =>
                                  setBasket((prev) =>
                                    prev.map((b) =>
                                      b.original_invoice_item_id === row.original_invoice_item_id
                                        ? { ...b, return_tag: 'returned' }
                                        : b
                                    )
                                  )
                                }
                                className={`w-5 h-5 rounded-full bg-green-500 border-2 transition-all hover:scale-110 ${
                                  row.return_tag === 'returned'
                                    ? 'border-gray-900 scale-110 shadow-sm ring-1 ring-green-200'
                                    : 'border-transparent opacity-30 hover:opacity-60'
                                }`}
                                title="Returned (good condition)"
                              />
                              <button
                                type="button"
                                onClick={() =>
                                  setBasket((prev) =>
                                    prev.map((b) =>
                                      b.original_invoice_item_id === row.original_invoice_item_id
                                        ? { ...b, return_tag: 'defective' }
                                        : b
                                    )
                                  )
                                }
                                className={`w-5 h-5 rounded-full bg-red-500 border-2 transition-all hover:scale-110 ${
                                  row.return_tag === 'defective'
                                    ? 'border-gray-900 scale-110 shadow-sm ring-1 ring-red-200'
                                    : 'border-transparent opacity-30 hover:opacity-60'
                                }`}
                                title="Defective"
                              />
                              <button
                                type="button"
                                onClick={() =>
                                  setBasket((prev) =>
                                    prev.map((b) =>
                                      b.original_invoice_item_id === row.original_invoice_item_id
                                        ? { ...b, return_tag: 'unknown' }
                                        : b
                                    )
                                  )
                                }
                                className={`w-5 h-5 rounded-full bg-yellow-400 border-2 transition-all hover:scale-110 ${
                                  row.return_tag === 'unknown'
                                    ? 'border-gray-900 scale-110 shadow-sm ring-1 ring-yellow-200'
                                    : 'border-transparent opacity-30 hover:opacity-60'
                                }`}
                                title="Unknown"
                              />
                            </div>
                            <span
                              className={`text-[10px] font-bold uppercase tracking-wide ${
                                row.return_tag == null
                                  ? 'text-amber-800'
                                  : row.return_tag === 'defective'
                                  ? 'text-red-700'
                                  : row.return_tag === 'returned'
                                  ? 'text-emerald-700'
                                  : 'text-yellow-800'
                              }`}
                            >
                              {row.return_tag ?? 'Select tag'}
                            </span>
                          </div>

                          <div className="rounded-lg border border-gray-200 bg-white px-2.5 py-1.5 w-[132px] flex flex-col justify-center">
                            <span className="text-[10px] font-semibold uppercase tracking-wide text-gray-400 mb-0.5 text-right">
                              Accepted (₹)
                            </span>
                            <div className="relative">
                              <span className="absolute left-2 top-1/2 -translate-y-1/2 text-gray-500 text-xs font-semibold">₹</span>
                              <Input
                                type="number"
                                step="0.01"
                                min="0"
                                placeholder="0"
                                title={`Required per line: greater than 0, not above sold ₹${formatNumber(unitSold)}`}
                                className={`w-full pl-5 pr-2 py-1 text-sm font-bold border rounded-md h-8 text-right ${
                                  acceptedTooHigh
                                    ? 'bg-red-50 border-red-400 ring-1 ring-red-200'
                                    : mode === 'pending'
                                      ? 'bg-white border-gray-300'
                                      : 'bg-amber-50/40 border-amber-300'
                                }`}
                                value={row.accepted_return_price}
                                onChange={(e) => {
                                  const v = e.target.value;
                                  setBasket((prev) =>
                                    prev.map((b) =>
                                      b.original_invoice_item_id === row.original_invoice_item_id
                                        ? { ...b, accepted_return_price: v }
                                        : b
                                    )
                                  );
                                }}
                              />
                            </div>
                            {acceptedTooHigh ? (
                              <span className="text-[10px] text-red-600 font-semibold mt-0.5 text-right">
                                Max ₹{formatNumber(unitSold)}
                              </span>
                            ) : extraLine !== null ? (
                              <span className="text-[10px] font-semibold text-emerald-700 mt-0.5 text-right">
                                Extra: +₹{formatNumber(extraLine)}
                              </span>
                            ) : (
                              <span className="text-[10px] text-gray-400 mt-0.5 text-right">
                                ≤ ₹{formatNumber(unitSold)}
                              </span>
                            )}
                          </div>

                          <button
                            type="button"
                            onClick={() =>
                              setBasket((prev) => prev.filter((b) => b.original_invoice_item_id !== row.original_invoice_item_id))
                            }
                            className="px-2.5 rounded-lg text-red-600 bg-red-50 border border-red-200 hover:bg-red-100 transition-all flex items-center justify-center"
                            title="Remove line"
                          >
                            <Trash2 className="h-4 w-4" />
                          </button>
                        </div>
                      </div>
                    </div>
                  );
                })}
              </div>
            )}
          </div>
        </div>

        <div className="lg:col-span-1 space-y-4">
          {showScanner && (
            <div className="bg-white rounded-2xl shadow-lg border border-gray-100 p-4">
              <BarcodeScanner
                isOpen={showScanner}
                continuous
                onScan={async (code) => {
                  const v = String(code).trim();
                  if (v) {
                    const normalized = normalizeReplacementBarcode(v, strictStickerMode);
                    setBarcodeInput(v);
                    setShowScanner(false);
                    lookupMutation.mutate(normalized);
                  }
                  barcodeInputRef.current?.focus();
                }}
                onClose={() => setShowScanner(false)}
              />
            </div>
          )}

          <div className="bg-white rounded-2xl shadow-lg border border-gray-100 p-6 lg:sticky lg:top-4">
            <div className="flex items-center gap-2 mb-5 pb-4 border-b border-gray-200">
              <FileText className="h-5 w-5 text-blue-600" />
              <h2 className="text-xl font-bold text-gray-900">Return Summary &amp; Bifurcation</h2>
            </div>
            <div className="space-y-2.5 mb-5">
              {derivedStoreLabel && (
                <div className="flex justify-between items-start gap-2 py-1.5 border-b border-gray-100">
                  <span className="text-sm font-medium text-gray-600 inline-flex items-center gap-1.5 shrink-0">
                    <Store className="h-4 w-4 text-blue-600" />
                    Store
                  </span>
                  <span className="text-sm font-semibold text-gray-900 text-right">{derivedStoreLabel}</span>
                </div>
              )}
              <div className="flex justify-between items-center py-1">
                <span className="text-sm font-medium text-gray-600">Line items / Total Qty</span>
                <span className="text-sm font-semibold text-gray-900">
                  {basket.length} {basket.length === 1 ? 'line' : 'lines'} · {formatNumber(totalQty, 3)} Pcs
                </span>
              </div>
              <div className="flex justify-between items-center py-1">
                <span className="text-sm font-medium text-gray-600">Replacement Date</span>
                <span className="text-sm font-semibold text-gray-900">
                  {replacementDate ? formatAppDate(replacementDate, { empty: replacementDate }) : '—'}
                </span>
              </div>
              {originalBuyerNames.length > 0 && (
                <div className="flex justify-between items-start gap-2 py-1">
                  <span className="text-sm font-medium text-gray-600 shrink-0">Original Buyer</span>
                  <span className="text-sm font-semibold text-gray-900 text-right">{originalBuyerNames.join(', ')}</span>
                </div>
              )}
              {selectedCustomer && (
                <div className="flex justify-between items-start gap-2 py-1">
                  <span className="text-sm font-medium text-gray-600 shrink-0">Ledger Reduced For</span>
                  <span className="text-sm font-semibold text-indigo-700 text-right">{selectedCustomer.name}</span>
                </div>
              )}

              <div className="border-t border-gray-200 pt-3 mt-2 space-y-2">
                <div className="flex justify-between items-center">
                  <span className="text-sm font-medium text-gray-600">Original Price (Purchase Cost)</span>
                  <span className="text-sm font-semibold text-gray-800">
                    {hasKnownOriginalCost ? `₹${formatNumber(totalOriginalCost)}` : '—'}
                  </span>
                </div>
                <div className="flex justify-between items-center">
                  <span className="text-sm font-medium text-gray-600">Sold Price Total</span>
                  <span className="text-sm font-semibold text-gray-900">₹{formatNumber(totalOriginalSold)}</span>
                </div>
                <div className="flex justify-between items-center">
                  <span className="text-sm font-medium text-gray-600">Accepted Credit (Ledger)</span>
                  <span className="text-lg font-bold text-blue-700">₹{formatNumber(totalAcceptedCredit)}</span>
                </div>
                <div className="flex justify-between items-center bg-emerald-50 border border-emerald-200 rounded-lg px-3 py-2">
                  <span className="text-xs font-semibold text-emerald-900">Extra Kept (Replacement Profit)</span>
                  <span className="text-base font-bold text-emerald-700">+₹{formatNumber(totalExtraMargin)}</span>
                </div>
              </div>

              {basket.length > 0 && totalAcceptedCredit > 0 && (
                <div className="rounded-lg bg-slate-50 border border-slate-200 p-3 text-xs text-slate-700 leading-relaxed">
                  <div className="font-semibold text-slate-900 mb-1">How this is calculated:</div>
                  <div>
                    Sold <strong>₹{formatNumber(totalOriginalSold)}</strong> &minus; Accepted{' '}
                    <strong>₹{formatNumber(totalAcceptedCredit)}</strong> ={' '}
                    <strong className="text-emerald-700">₹{formatNumber(totalExtraMargin)} extra</strong> goes to Invoices &amp; Dashboard Replacement Profit.{' '}
                    {selectedCustomer
                      ? `₹${formatNumber(totalAcceptedCredit)} is reduced in ${selectedCustomer.name}'s ledger.`
                      : ''}
                  </div>
                </div>
              )}

              {basket.length > 0 && !selectedCustomer && (
                <p className="text-xs text-amber-800 bg-amber-50 border border-amber-200 rounded-lg px-3 py-2 font-medium">
                  Select a customer in <strong>Brought By / Ledger to Reduce</strong> before finalizing.
                </p>
              )}

              {basket.length > 0 && !allLinesHaveReturnTag && (
                <p className="text-xs text-amber-800 bg-amber-50 border border-amber-200 rounded-lg px-3 py-2">
                  Choose a return tag for each line (green, red, or yellow) before you can complete this return.
                </p>
              )}
            </div>
            <Button
              variant="primary"
              className="w-full h-11 text-sm font-semibold"
              onClick={submitCreate}
              disabled={createMutation.isPending || !basket.length || !selectedCustomer || storeWarning || !allLinesHaveReturnTag}
            >
              {createMutation.isPending ? 'Working…' : mode === 'instant' ? 'Create & finalize' : 'Create draft'}
            </Button>
            {mode === 'instant' && settlementType === 'mixed' && totalAcceptedCredit > 0 && (
              <p className="mt-2 text-xs text-gray-500 text-center">
                Split should match accepted credit total (₹{formatNumber(totalAcceptedCredit)}).
              </p>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}
