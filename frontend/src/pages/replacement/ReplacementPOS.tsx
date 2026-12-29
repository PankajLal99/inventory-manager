import { useMemo, useState, useRef, useCallback, useEffect } from 'react';
import { useMutation, useQuery } from '@tanstack/react-query';
import { useNavigate } from 'react-router-dom';
import { posApi, customersApi, wabaApi } from '../../lib/api';
import { auth } from '../../lib/auth';
import {
  clearReplacementDraft,
} from '../../lib/replacementDraftStorage';
import { formatAppDate, formatNumber } from '../../lib/utils';
import ProductName from '../../components/ProductName';
import Button from '../../components/ui/Button';
import Input from '../../components/ui/Input';
import Select from '../../components/ui/Select';
import BarcodeScanner from '../../components/BarcodeScanner';
import ToastContainer from '../../components/ui/Toast';
import type { Toast } from '../../components/ui/Toast';
import ShortcutsHelpModal from '../../components/ShortcutsHelpModal';
import usePosKeyboardShortcuts from '../pos/hooks/usePosKeyboardShortcuts';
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
  Plus,
  Lock,
  LockOpen,
  Trash,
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
  store_shop_type?: string | null;
  customer_id: number | null;
  customer_name: string | null;
  product_name: string | null;
  product_sku?: string | null;
  sold_barcode_value?: string | null;
  barcode_short?: string | null;
  barcode_full?: string | null;
  sold_unit_price: string;
  quantity: string;
  is_pending_cleared?: boolean;
};

type ReturnTagChoice = 'returned' | 'unknown' | 'defective';

function isValidReturnTag(t: ReturnTagChoice | null | undefined): t is ReturnTagChoice {
  return t === 'returned' || t === 'unknown' || t === 'defective';
}

type BasketRow = LookupLine & {
  /** Backend ReplacementCartItem id when persisted in a replacement cart. */
  id?: number;
  /** Normalized value used for the successful lookup (typed or scanned), e.g. short code `FOL-29713`. */
  lookup_input?: string | null;
  /** `null` until the user picks a traffic-light tag (never auto-filled). */
  return_tag: ReturnTagChoice | null;
  /** Per-line accepted credit; server requires &gt; 0 for every line (draft and instant); must not exceed max(sold, actual). */
  accepted_return_price: string;
  /** Owner/Admin-only real sale price on pending_cleared_at bills; defaults to sold_unit_price if blank. */
  actual_sold_unit_price?: string;
  sort_order?: number;
};

type SelectedCustomer = { id: number; name: string; phone?: string | null };

type ReplacementCartData = {
  id: number;
  cart_number: string;
  customer: number | null;
  customer_name: string | null;
  customer_phone?: string | null;
  mode: 'instant' | 'pending';
  replacement_date: string;
  settlement_type: 'cash' | 'upi' | 'mixed' | 'credit';
  cash_amount: string;
  upi_amount: string;
  status: string;
  locked: boolean;
  created_at?: string | null;
  updated_at?: string | null;
  items: BasketRow[];
};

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

function effectiveRealSoldUnitForLine(row: BasketRow, isOwnerAdmin: boolean): number {
  if (row.is_pending_cleared) {
    if (isOwnerAdmin) {
      const act = parseFloat(String(row.actual_sold_unit_price ?? '').trim());
      if (Number.isFinite(act) && act > 0) return act;
    }
    return 0;
  }
  return parseFloat(row.sold_unit_price || '0') || 0;
}

function effectiveMaxUnitForLine(row: BasketRow, isOwnerAdmin: boolean): number {
  const sysSold = parseFloat(row.sold_unit_price || '0') || 0;
  if (isOwnerAdmin && row.is_pending_cleared) {
    const act = parseFloat(String(row.actual_sold_unit_price ?? '').trim());
    if (Number.isFinite(act) && act > 0) return Math.max(sysSold, act);
  }
  return sysSold;
}

const REPLACEMENT_POS_DRAFT_KEY = 'replacement_pos_draft_v1';

type ReplacementPOSProps = {
  embedded?: boolean;
  isActive?: boolean;
  onCartCountChange?: (count: number) => void;
};

export default function ReplacementPOS({ embedded = false, isActive = true, onCartCountChange }: ReplacementPOSProps = {}) {
  const navigate = useNavigate();
  const user = auth.getUser();
  const userGroups = user?.groups || [];
  const isOwnerAdmin = Boolean(user?.is_superuser || userGroups.includes('Admin'));
  const [carts, setCarts] = useState<ReplacementCartData[]>([]);
  const [activeCartId, setActiveCartId] = useState<number | null>(null);
  const [cartsLoading, setCartsLoading] = useState(true);
  const [isCreatingCart, setIsCreatingCart] = useState(false);
  const [isDeletingCart, setIsDeletingCart] = useState(false);
  const [isLockingCart, setIsLockingCart] = useState(false);

  const [selectedCustomer, setSelectedCustomer] = useState<SelectedCustomer | null>(null);
  const [customerSearch, setCustomerSearch] = useState('');
  const [customerSearchSelectedIndex, setCustomerSearchSelectedIndex] = useState(-1);
  const [mode, setMode] = useState<'instant' | 'pending'>('pending');
  const [replacementDate, setReplacementDate] = useState<string>(() => todayYmd());
  const [settlementType, setSettlementType] = useState<'cash' | 'upi' | 'mixed' | 'credit'>('cash');
  const [cashAmount, setCashAmount] = useState('');
  const [upiAmount, setUpiAmount] = useState('');
  const [barcodeInput, setBarcodeInput] = useState('');
  const [barcodeStatus, setBarcodeStatus] = useState<'idle' | 'success' | 'error'>('idle');
  const [barcodeMessage, setBarcodeMessage] = useState('');
  const [strictStickerMode, setStrictStickerMode] = useState(true);
  const [showScanner, setShowScanner] = useState(false);
  const [showShortcutsHelp, setShowShortcutsHelp] = useState(false);
  const [basket, setBasket] = useState<BasketRow[]>([]);
  const [ambiguousMatches, setAmbiguousMatches] = useState<LookupLine[] | null>(null);
  const [toasts, setToasts] = useState<Toast[]>([]);
  const [now, setNow] = useState(() => new Date());
  const barcodeInputRef = useRef<HTMLInputElement>(null);
  const customerInputRef = useRef<HTMLInputElement>(null);
  const customerManuallyChosenRef = useRef(false);
  /** Last barcode / short code sent to lookup (used when resolving ambiguous matches). */
  const lastLookupInputRef = useRef<string>('');
  const priceTimersRef = useRef<Record<number, ReturnType<typeof setTimeout>>>({});
  const amountTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const hydratingRef = useRef(false);

  const activeCart = useMemo(
    () => carts.find((c) => c.id === activeCartId) ?? null,
    [carts, activeCartId]
  );
  const isCartLocked = Boolean(activeCart?.locked);

  const applyCartToState = useCallback((cart: ReplacementCartData | null) => {
    hydratingRef.current = true;
    if (!cart) {
      setSelectedCustomer(null);
      setMode('pending');
      setReplacementDate(todayYmd());
      setSettlementType('cash');
      setCashAmount('');
      setUpiAmount('');
      setBasket([]);
    } else {
      setSelectedCustomer(
        cart.customer
          ? { id: cart.customer, name: cart.customer_name || `Customer #${cart.customer}`, phone: cart.customer_phone }
          : null
      );
      setMode(cart.mode === 'instant' ? 'instant' : 'pending');
      setReplacementDate(cart.replacement_date || todayYmd());
      setSettlementType(
        ['cash', 'upi', 'mixed', 'credit'].includes(cart.settlement_type) ? cart.settlement_type : 'cash'
      );
      setCashAmount(cart.cash_amount || '');
      setUpiAmount(cart.upi_amount || '');
      setBasket(Array.isArray(cart.items) ? cart.items : []);
    }
    setAmbiguousMatches(null);
    setBarcodeStatus('idle');
    setBarcodeMessage('');
    setTimeout(() => {
      hydratingRef.current = false;
    }, 0);
  }, []);

  const upsertCartInList = useCallback((updated: ReplacementCartData) => {
    setCarts((prev) => {
      const exists = prev.some((c) => c.id === updated.id);
      return exists ? prev.map((c) => (c.id === updated.id ? updated : c)) : [...prev, updated];
    });
  }, []);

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

  const loadReplacementCarts = useCallback(async (preferredCartId?: number | null) => {
    setCartsLoading(true);
    try {
      const res = await posApi.replacement.replacementPos.listCarts();
      let list: ReplacementCartData[] = Array.isArray(res.data) ? res.data : [];
      if (list.length === 0) {
        const created = (await posApi.replacement.replacementPos.createCart({})).data as ReplacementCartData;
        list = [created];
      }
      setCarts(list);
      const target =
        (preferredCartId ? list.find((c) => c.id === preferredCartId) : null) ||
        list[0];
      setActiveCartId(target.id);
      applyCartToState(target);
      clearReplacementDraft(REPLACEMENT_POS_DRAFT_KEY);
    } catch (err: any) {
      showToast(err?.response?.data?.error || 'Failed to load replacement carts', 'error');
    } finally {
      setCartsLoading(false);
    }
  }, [applyCartToState, showToast]);

  useEffect(() => {
    loadReplacementCarts();
  }, [loadReplacementCarts]);

  useEffect(() => {
    onCartCountChange?.(carts.length);
  }, [carts.length, onCartCountChange]);

  const cartsRef = useRef<ReplacementCartData[]>([]);
  useEffect(() => {
    cartsRef.current = carts;
  }, [carts]);

  const syncCartMeta = useCallback(
    (patch: Record<string, any>) => {
      if (!activeCartId || hydratingRef.current) return;
      const cur = cartsRef.current.find((c) => c.id === activeCartId);
      if (cur) {
        const unchanged = Object.entries(patch).every(([k, v]) => {
          const curVal = (cur as any)[k];
          return (curVal ?? null) === (v ?? null) || String(curVal ?? '') === String(v ?? '');
        });
        if (unchanged) return;
      }
      posApi.replacement.replacementPos
        .updateCart(activeCartId, patch)
        .then((res) => {
          upsertCartInList(res.data);
        })
        .catch((err: any) => {
          const msg = err?.response?.data?.error;
          if (msg) {
            showToast(String(msg), 'error');
            if ('customer' in patch) {
              const prevCart = cartsRef.current.find((c) => c.id === activeCartId);
              hydratingRef.current = true;
              setSelectedCustomer(
                prevCart?.customer
                  ? { id: prevCart.customer, name: prevCart.customer_name || `Customer #${prevCart.customer}`, phone: prevCart.customer_phone }
                  : null
              );
              setTimeout(() => {
                hydratingRef.current = false;
              }, 0);
            }
          }
        });
    },
    [activeCartId, showToast, upsertCartInList]
  );

  useEffect(() => {
    if (!activeCartId || hydratingRef.current) return;
    syncCartMeta({ customer: selectedCustomer?.id ?? null });
  }, [selectedCustomer, activeCartId, syncCartMeta]);

  useEffect(() => {
    if (!activeCartId || hydratingRef.current) return;
    syncCartMeta({ mode });
  }, [mode, activeCartId, syncCartMeta]);

  useEffect(() => {
    if (!activeCartId || hydratingRef.current) return;
    syncCartMeta({ replacement_date: replacementDate });
  }, [replacementDate, activeCartId, syncCartMeta]);

  useEffect(() => {
    if (!activeCartId || hydratingRef.current) return;
    syncCartMeta({ settlement_type: settlementType });
  }, [settlementType, activeCartId, syncCartMeta]);

  useEffect(() => {
    if (!activeCartId || hydratingRef.current) return;
    if (amountTimerRef.current) clearTimeout(amountTimerRef.current);
    amountTimerRef.current = setTimeout(() => {
      syncCartMeta({ cash_amount: cashAmount, upi_amount: upiAmount });
    }, 350);
    return () => {
      if (amountTimerRef.current) clearTimeout(amountTimerRef.current);
    };
  }, [cashAmount, upiAmount, activeCartId, syncCartMeta]);

  const handleSelectCart = (cartId: number) => {
    if (cartId === activeCartId) return;
    const target = carts.find((c) => c.id === cartId) || null;
    setActiveCartId(cartId);
    applyCartToState(target);
    setTimeout(() => barcodeInputRef.current?.focus(), 0);
  };

  const handleNewCart = async () => {
    setIsCreatingCart(true);
    try {
      const created = (await posApi.replacement.replacementPos.createCart({})).data as ReplacementCartData;
      upsertCartInList(created);
      setActiveCartId(created.id);
      applyCartToState(created);
      setTimeout(() => barcodeInputRef.current?.focus(), 0);
    } catch (err: any) {
      showToast(err?.response?.data?.error || 'Failed to create replacement cart', 'error');
    } finally {
      setIsCreatingCart(false);
    }
  };

  const handleDeleteCart = async (targetId?: number) => {
    const idToDelete = targetId ?? activeCartId;
    if (!idToDelete) return;
    const target = carts.find((c) => c.id === idToDelete);
    if (target?.locked) {
      showToast('Unlock the cart before deleting it.', 'info');
      return;
    }
    if (carts.length <= 1) {
      showToast('At least one replacement cart must remain open.', 'info');
      return;
    }
    if (
      target &&
      target.items.length > 0 &&
      !window.confirm(`Delete ${target.cart_number} and unlock its ${target.items.length} barcode(s) back to sold?`)
    ) {
      return;
    }
    setIsDeletingCart(true);
    try {
      await posApi.replacement.replacementPos.deleteCart(idToDelete);
      const remaining = carts.filter((c) => c.id !== idToDelete);
      setCarts(remaining);
      if (idToDelete === activeCartId) {
        const next = remaining[0] ?? null;
        setActiveCartId(next?.id ?? null);
        applyCartToState(next);
      }
      showToast('Replacement cart deleted & barcodes unlocked', 'info');
    } catch (err: any) {
      showToast(err?.response?.data?.error || 'Failed to delete replacement cart', 'error');
    } finally {
      setIsDeletingCart(false);
    }
  };

  const handleToggleLock = async (targetCartId?: number) => {
    const id = targetCartId ?? activeCartId;
    if (!id || isLockingCart) return;
    const targetCart = carts.find((c) => c.id === id);
    const currentlyLocked = Boolean(targetCart?.locked);
    setIsLockingCart(true);
    try {
      const updated = (
        await posApi.replacement.replacementPos.updateCart(id, { locked: !currentlyLocked })
      ).data as ReplacementCartData;
      upsertCartInList(updated);
      showToast(
        updated.locked ? 'Cart locked. Open a new cart to add items.' : 'Cart unlocked',
        'success'
      );
    } catch (err: any) {
      showToast(err?.response?.data?.error || 'Failed to update cart lock', 'error');
    } finally {
      setIsLockingCart(false);
    }
  };

  const [customerDropdownOpen, setCustomerDropdownOpen] = useState(false);
  const [debouncedCustomerSearch, setDebouncedCustomerSearch] = useState('');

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

  const { data: customersResults } = useQuery({
    queryKey: ['customers-search', debouncedCustomerSearch],
    queryFn: async () => {
      const res = await customersApi.list(debouncedCustomerSearch ? { search: debouncedCustomerSearch } : undefined);
      const d = res.data;
      return Array.isArray(d) ? d : d?.results || [];
    },
    enabled: customerDropdownOpen || debouncedCustomerSearch.length >= 1,
    staleTime: 30_000,
  });

  const customersList = useMemo(() => (Array.isArray(customersResults) ? customersResults : []), [customersResults]);

  const customerWarning = useMemo(() => {
    const ids = new Set(basket.map((r) => r.customer_id).filter((x) => x != null));
    return ids.size > 1;
  }, [basket]);

  const storeGroups = useMemo(() => {
    const map = new Map<
      number,
      { storeId: number; storeName: string; shopType: string | null; barcodes: string[] }
    >();
    for (const r of basket) {
      if (r.store_id == null) continue;
      const existing = map.get(r.store_id);
      const bc =
        r.lookup_input || r.sold_barcode_value || r.barcode_short || r.barcode_full || r.original_invoice_number;
      if (existing) {
        existing.barcodes.push(bc);
      } else {
        map.set(r.store_id, {
          storeId: r.store_id,
          storeName: r.store_name || `Store #${r.store_id}`,
          shopType: r.store_shop_type || null,
          barcodes: [bc],
        });
      }
    }
    return Array.from(map.values()).sort((a, b) => b.barcodes.length - a.barcodes.length);
  }, [basket]);

  const primaryStoreId = storeGroups.length > 0 ? storeGroups[0].storeId : null;

  const hasMultipleStores = storeGroups.length > 1;
  const storeWarning = false;

  const derivedStoreLabel = useMemo(() => {
    if (!storeGroups.length) return null;
    if (storeGroups.length === 1) return storeGroups[0].storeName;
    return storeGroups.map((g) => g.storeName).join(' + ');
  }, [storeGroups]);

  const allLinesHaveReturnTag = useMemo(
    () => basket.length > 0 && basket.every((r) => isValidReturnTag(r.return_tag)),
    [basket]
  );

  const allLinesHaveValidAcceptedPrice = useMemo(
    () =>
      basket.length > 0 &&
      basket.every((r) => {
        const raw = String(r.accepted_return_price ?? '').trim();
        if (mode === 'pending' && raw === '') return true;
        const acc = parseFloat(raw);
        const maxAllowed = effectiveMaxUnitForLine(r, isOwnerAdmin);
        if (!Number.isFinite(acc)) return false;
        if (mode === 'instant' && acc <= 0) return false;
        if (mode === 'pending' && acc < 0) return false;
        return maxAllowed <= 0 || acc <= maxAllowed;
      }),
    [basket, isOwnerAdmin, mode]
  );

  const totalQty = useMemo(() => basket.reduce((s, r) => s + basketLineQty(r), 0), [basket]);

  const hasPendingClearedItem = useMemo(() => basket.some((r) => Boolean(r.is_pending_cleared)), [basket]);
  const allPendingClearedItems = useMemo(() => basket.length > 0 && basket.every((r) => Boolean(r.is_pending_cleared)), [basket]);

  const totalOriginalSold = useMemo(
    () =>
      basket.reduce((s, r) => {
        if (r.is_pending_cleared) return s;
        const sold = parseFloat(r.sold_unit_price || '0') || 0;
        return s + sold * basketLineQty(r);
      }, 0),
    [basket]
  );

  const totalRealSold = useMemo(
    () =>
      basket.reduce((s, r) => {
        const realSold = effectiveRealSoldUnitForLine(r, isOwnerAdmin);
        return s + realSold * basketLineQty(r);
      }, 0),
    [basket, isOwnerAdmin]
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
        const realSold = effectiveRealSoldUnitForLine(r, isOwnerAdmin);
        if (r.is_pending_cleared && realSold <= 0) return s;
        const qty = basketLineQty(r);
        const costRaw = parseFloat(r.original_purchase_cost || '0');
        const defCost = r.return_tag === 'defective' && Number.isFinite(costRaw) && costRaw > 0 ? costRaw : 0;
        return s + (realSold - defCost - acc) * qty;
      }, 0),
    [basket, isOwnerAdmin]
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

  const addLineFromLookup = useCallback(async (line: LookupLine, lookupInput?: string | null) => {
    if (!line?.original_invoice_item_id) {
      showToast('Unexpected lookup response', 'error');
      return;
    }
    if (!activeCartId) {
      showToast('No active replacement cart', 'error');
      return;
    }
    if (isCartLocked) {
      showToast('Cart is locked. Unlock the cart to add items.', 'info');
      return;
    }
    const trimmedLookup = lookupInput?.trim() || '';
    if (basket.some((b) => b.original_invoice_item_id === line.original_invoice_item_id)) {
      setBarcodeStatus('success');
      setBarcodeMessage('Item already in cart');
      setTimeout(() => {
        setBarcodeStatus('idle');
        setBarcodeMessage('');
      }, 1500);
      return;
    }
    try {
      const updated = (
        await posApi.replacement.replacementPos.addCartItem(activeCartId, {
          original_invoice_item_id: line.original_invoice_item_id,
          lookup_input: trimmedLookup,
        })
      ).data as ReplacementCartData;
      upsertCartInList(updated);
      setBasket(Array.isArray(updated.items) ? updated.items : []);
      if (!selectedCustomer && updated.customer) {
        setSelectedCustomer({
          id: updated.customer,
          name: updated.customer_name || `Customer #${updated.customer}`,
          phone: updated.customer_phone,
        });
      }
      setAmbiguousMatches(null);
      setBarcodeInput('');
      setBarcodeStatus('success');
      setBarcodeMessage('Locked & added to cart');
      setTimeout(() => {
        setBarcodeStatus('idle');
        setBarcodeMessage('');
      }, 1500);
    } catch (err: any) {
      const msg = err?.response?.data?.error || err?.message || 'Could not lock barcode in cart';
      setBarcodeStatus('error');
      setBarcodeMessage(String(msg));
      showToast(String(msg), 'error');
    }
  }, [activeCartId, basket, isCartLocked, selectedCustomer, showToast, upsertCartInList]);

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

  const handleUpdateItemTag = (row: BasketRow, nextTag: ReturnTagChoice) => {
    if (isCartLocked) {
      showToast('Unlock the cart to edit items.', 'info');
      return;
    }
    setBasket((prev) =>
      prev.map((b) =>
        b.original_invoice_item_id === row.original_invoice_item_id ? { ...b, return_tag: nextTag } : b
      )
    );
    if (activeCartId && row.id) {
      posApi.replacement.replacementPos
        .updateCartItem(activeCartId, row.id, { return_tag: nextTag })
        .then((res) => upsertCartInList(res.data))
        .catch((err: any) => showToast(err?.response?.data?.error || 'Failed to save tag', 'error'));
    }
  };

  const handleUpdateItemPrice = (row: BasketRow, nextPrice: string) => {
    if (isCartLocked) {
      showToast('Unlock the cart to edit items.', 'info');
      return;
    }
    setBasket((prev) =>
      prev.map((b) =>
        b.original_invoice_item_id === row.original_invoice_item_id
          ? { ...b, accepted_return_price: nextPrice }
          : b
      )
    );
    if (activeCartId && row.id) {
      const itemId = row.id;
      if (priceTimersRef.current[itemId]) clearTimeout(priceTimersRef.current[itemId]);
      priceTimersRef.current[itemId] = setTimeout(() => {
        posApi.replacement.replacementPos
          .updateCartItem(activeCartId, itemId, { accepted_return_price: nextPrice })
          .then((res) => upsertCartInList(res.data))
          .catch(() => {});
      }, 300);
    }
  };

  const handleUpdateItemActualPrice = (row: BasketRow, nextActualPrice: string) => {
    if (isCartLocked) {
      showToast('Unlock the cart to edit items.', 'info');
      return;
    }
    setBasket((prev) =>
      prev.map((b) =>
        b.original_invoice_item_id === row.original_invoice_item_id
          ? { ...b, actual_sold_unit_price: nextActualPrice }
          : b
      )
    );
    if (activeCartId && row.id) {
      const timerKey = row.id + 1_000_000;
      if (priceTimersRef.current[timerKey]) clearTimeout(priceTimersRef.current[timerKey]);
      priceTimersRef.current[timerKey] = setTimeout(() => {
        posApi.replacement.replacementPos
          .updateCartItem(activeCartId, row.id!, { actual_sold_unit_price: nextActualPrice })
          .then((res) => upsertCartInList(res.data))
          .catch(() => {});
      }, 300);
    }
  };

  const handleRemoveItem = async (row: BasketRow) => {
    if (isCartLocked) {
      showToast('Unlock the cart to remove items.', 'info');
      return;
    }
    if (activeCartId && row.id) {
      try {
        const updated = (
          await posApi.replacement.replacementPos.deleteCartItem(activeCartId, row.id)
        ).data as ReplacementCartData;
        upsertCartInList(updated);
        setBasket(Array.isArray(updated.items) ? updated.items : []);
        showToast('Item removed & barcode unlocked back to sold', 'info');
      } catch (err: any) {
        showToast(err?.response?.data?.error || 'Failed to remove item', 'error');
      }
    } else {
      setBasket((prev) => prev.filter((b) => b.original_invoice_item_id !== row.original_invoice_item_id));
    }
  };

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
    if (isCartLocked) {
      showToast('Cart is locked. Unlock the cart before submitting.', 'info');
      return;
    }
    if (storeWarning) {
      showToast('Cart mixes different shop types (e.g. Retail & Wholesale). Remove lines from the other shop type.', 'error');
      return;
    }
    if (!basket.length) {
      showToast('Add at least one line item', 'error');
      barcodeInputRef.current?.focus();
      return;
    }
    if (!selectedCustomer?.id) {
      showToast('Please select a customer in "Brought By / Ledger to Reduce" before continuing.', 'error');
      customerInputRef.current?.focus();
      return;
    }
    if (!replacementDate || !/^\d{4}-\d{2}-\d{2}$/.test(replacementDate)) {
      showToast('Please select a valid Replacement Date.', 'error');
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
      const raw = String(row.accepted_return_price ?? '').trim();
      const acc = parseFloat(raw);
      if (mode === 'instant') {
        if (!Number.isFinite(acc) || acc <= 0) {
          showToast(
            `Instant return: enter accepted price greater than 0 for ${row.product_name || 'item'}`,
            'error',
          );
          return;
        }
      } else if (raw !== '' && (!Number.isFinite(acc) || acc < 0)) {
        showToast(
          `Enter a valid non-negative accepted price for ${row.product_name || 'item'}`,
          'error',
        );
        return;
      }
    }
    for (const row of basket) {
      const raw = String(row.accepted_return_price ?? '').trim();
      const acc = parseFloat(raw);
      const maxAllowed = effectiveMaxUnitForLine(row, isOwnerAdmin);
      if (raw !== '' && Number.isFinite(acc) && acc > 0 && maxAllowed > 0 && acc > maxAllowed) {
        showToast(
          `Accepted price cannot exceed sold unit price (₹${formatNumber(maxAllowed)}) for ${row.product_name || 'item'}`,
          'error',
        );
        return;
      }
    }
    if (mode === 'instant' && settlementType === 'mixed') {
      const cash = parseFloat(cashAmount || '');
      const upi = parseFloat(upiAmount || '');
      if (!Number.isFinite(cash) || cash < 0 || !Number.isFinite(upi) || upi < 0) {
        showToast('Enter valid Cash and UPI split amounts for mixed settlement.', 'error');
        return;
      }
      if (Math.abs(cash + upi - totalAcceptedCredit) > 0.01) {
        showToast(
          `Cash + UPI (₹${formatNumber(cash + upi)}) must equal Accepted Credit Total (₹${formatNumber(totalAcceptedCredit)}).`,
          'error',
        );
        return;
      }
    }
    createMutation.mutate({
      replacement_cart_id: activeCartId ?? undefined,
      customer: selectedCustomer?.id,
      mode,
      replacement_date: replacementDate,
      settlement_invoice_type: settlementType,
      cash_amount: settlementType === 'mixed' ? cashAmount : undefined,
      upi_amount: settlementType === 'mixed' ? upiAmount : undefined,
      lines: basket.map((b) => {
        const raw = String(b.accepted_return_price ?? '').trim();
        const parsed = raw === '' ? 0 : parseFloat(raw);
        const actualRaw = String(b.actual_sold_unit_price ?? '').trim();
        const actualParsed = parseFloat(actualRaw);
        const linePayload: any = {
          original_invoice_item_id: b.original_invoice_item_id,
          return_tag: b.return_tag as ReturnTagChoice,
          accepted_return_price: String(Number.isFinite(parsed) ? parsed : 0),
        };
        if (isOwnerAdmin && b.is_pending_cleared && actualRaw !== '' && Number.isFinite(actualParsed) && actualParsed > 0) {
          linePayload.actual_sold_unit_price = String(actualParsed);
        }
        return linePayload;
      }),
    });
  };

  const clearBasket = async () => {
    if (!basket.length || !activeCartId) return;
    if (isCartLocked) {
      showToast('Unlock the cart before clearing items.', 'info');
      return;
    }
    if (window.confirm('Clear all return line items from this cart and unlock their barcodes?')) {
      try {
        const updated = (
          await posApi.replacement.replacementPos.clearCart(activeCartId)
        ).data as ReplacementCartData;
        upsertCartInList(updated);
        setBasket([]);
        setSelectedCustomer(null);
        showToast('Cart cleared & barcodes unlocked', 'info');
      } catch (err: any) {
        showToast(err?.response?.data?.error || 'Failed to clear cart', 'error');
      }
    }
  };

  const submitCreateRef = useRef<() => void>(() => {});
  submitCreateRef.current = submitCreate;

  const handleToggleReplacementSettlement = useCallback(() => {
    if (isCartLocked) {
      showToast('Unlock the cart to change settlement.', 'info');
      return;
    }
    if (mode === 'pending') {
      setMode('instant');
      showToast('Mode: INSTANT · Settlement: ' + settlementType.toUpperCase(), 'info');
      return;
    }
    const order: Array<'cash' | 'upi' | 'mixed' | 'credit'> = ['cash', 'upi', 'mixed', 'credit'];
    const next = order[(order.indexOf(settlementType) + 1) % order.length];
    setSettlementType(next);
    showToast(`Settlement: ${next.toUpperCase()}`, 'info');
  }, [isCartLocked, mode, settlementType, showToast]);

  usePosKeyboardShortcuts({
    onShowHelp: () => setShowShortcutsHelp((curr) => !curr),
    onFocusSearch: () => {
      if (barcodeInputRef.current) {
        barcodeInputRef.current.focus();
        barcodeInputRef.current.select();
      }
    },
    onNewSale: handleNewCart,
    onTogglePaymentMode: handleToggleReplacementSettlement,
    onCheckout: () => {
      if (!createMutation.isPending) submitCreateRef.current();
    },
    onCompleteSale: () => {
      if (!createMutation.isPending) submitCreateRef.current();
    },
    onDeleteCart: () => handleDeleteCart(),
    onCancel: () => {
      if (document.activeElement === barcodeInputRef.current && barcodeInput) {
        setBarcodeInput('');
        return;
      }
      if (showScanner) setShowScanner(false);
      if (ambiguousMatches) setAmbiguousMatches(null);
      if (showShortcutsHelp) setShowShortcutsHelp(false);
    },
    onToggleStrictBarcode: () => {
      setStrictStickerMode((prev) => {
        showToast(`Strict Sticker Mode: ${!prev ? 'ON' : 'OFF'}`, 'info');
        return !prev;
      });
    },
    isEnabled: isActive && !showScanner,
  });

  return (
    <div className="space-y-6">
      <ToastContainer toasts={toasts} onRemove={removeToast} />
      <ShortcutsHelpModal
        isOpen={showShortcutsHelp}
        onClose={() => setShowShortcutsHelp(false)}
      />

      {!embedded ? (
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
                  line. Instant returns require an accepted unit price greater than 0 per line (not above sold unit
                  price); pending drafts can be saved without pricing.
                </p>
              </div>
            </div>
          </div>
          <div className="flex flex-wrap items-center gap-2 w-full sm:w-auto justify-end">
            <span
              className="text-sm text-gray-600 tabular-nums whitespace-nowrap"
              title={formatAppDate(now, { includeTime: true, withSeconds: true, empty: '' })}
            >
              {formatAppDate(now, { includeTime: true, withSeconds: true, empty: '' })}
            </span>
            <div className="inline-flex items-center rounded-lg border border-gray-200 bg-gray-100 p-0.5 shrink-0" role="group" aria-label="POS mode switcher">
              <button
                type="button"
                onClick={() => navigate('/pos')}
                className="inline-flex items-center gap-1.5 px-2.5 py-1.5 rounded-md text-xs sm:text-sm font-semibold text-gray-700 hover:text-blue-700 hover:bg-white transition-colors"
                title="Switch to Sale POS (replacement carts stay locked & saved)"
              >
                <ShoppingCart className="h-3.5 w-3.5" />
                <span>Sale POS</span>
              </button>
              <button
                type="button"
                className="inline-flex items-center gap-1.5 px-2.5 py-1.5 rounded-md text-xs sm:text-sm font-semibold bg-indigo-600 text-white shadow-sm"
                title="Replacement POS (current)"
              >
                <ScanLine className="h-3.5 w-3.5" />
                <span>Replacement POS</span>
              </button>
            </div>
            {activeCartId && (
              <Button
                variant="outline"
                size="sm"
                onClick={() => handleToggleLock()}
                disabled={isLockingCart}
                className={`flex items-center gap-1.5 text-xs sm:text-sm ${
                  isCartLocked ? 'border-amber-400 bg-amber-50 text-amber-800' : ''
                }`}
                title={isCartLocked ? 'Unlock replacement cart' : 'Lock replacement cart'}
              >
                {isCartLocked ? <Lock className="h-3.5 w-3.5 sm:h-4 sm:w-4" /> : <LockOpen className="h-3.5 w-3.5 sm:h-4 sm:w-4" />}
                <span className="hidden sm:inline">{isCartLocked ? 'Unlock' : 'Lock'}</span>
              </Button>
            )}
            {activeCartId && (
              <Button
                variant="outline"
                size="sm"
                onClick={() => handleDeleteCart()}
                disabled={isDeletingCart || carts.length <= 1 || isCartLocked}
                className="flex items-center gap-1.5 text-red-600 border-red-300 hover:bg-red-50 text-xs sm:text-sm"
                title={
                  isCartLocked
                    ? 'Unlock the cart to delete it.'
                    : carts.length <= 1
                    ? 'At least one replacement cart must remain.'
                    : 'Delete current replacement cart'
                }
              >
                <Trash className="h-3.5 w-3.5 sm:h-4 sm:w-4" />
                <span className="hidden sm:inline">Delete Cart</span>
              </Button>
            )}
            <Button
              variant="outline"
              size="sm"
              onClick={() => setShowShortcutsHelp(true)}
              className="flex items-center gap-1.5 text-xs sm:text-sm"
              title="Keyboard Shortcuts (F1)"
            >
              <span>? F1</span>
            </Button>
            <Button
              variant="primary"
              size="sm"
              onClick={handleNewCart}
              disabled={isCreatingCart || cartsLoading}
              className="flex items-center gap-1.5 text-xs sm:text-sm"
            >
              <Plus className="h-3.5 w-3.5 sm:h-4 sm:w-4" />
              <span>New Cart</span>
            </Button>
          </div>
        </div>
      ) : (
        <div className="flex flex-wrap items-center justify-between gap-2 bg-indigo-50/70 border border-indigo-200 rounded-xl px-3 py-2">
          <p className="text-xs text-indigo-900">
            <strong>Replacement POS:</strong> Scan sold barcodes to lock them into this return cart. Sale POS carts stay untouched.
          </p>
          <div className="flex items-center gap-2 shrink-0">
            {activeCartId && (
              <Button
                variant="outline"
                size="sm"
                onClick={() => handleToggleLock()}
                disabled={isLockingCart}
                className={`flex items-center gap-1.5 text-xs ${
                  isCartLocked ? 'border-amber-400 bg-amber-50 text-amber-800' : 'bg-white'
                }`}
                title={isCartLocked ? 'Unlock replacement cart' : 'Lock replacement cart'}
              >
                {isCartLocked ? <Lock className="h-3.5 w-3.5" /> : <LockOpen className="h-3.5 w-3.5" />}
                <span>{isCartLocked ? 'Unlock' : 'Lock'}</span>
              </Button>
            )}
            {activeCartId && (
              <Button
                variant="outline"
                size="sm"
                onClick={() => handleDeleteCart()}
                disabled={isDeletingCart || carts.length <= 1 || isCartLocked}
                className="flex items-center gap-1.5 text-red-600 border-red-300 bg-white hover:bg-red-50 text-xs"
              >
                <Trash className="h-3.5 w-3.5" />
                <span>Delete Cart</span>
              </Button>
            )}
            <Button
              variant="outline"
              size="sm"
              onClick={() => setShowShortcutsHelp(true)}
              className="flex items-center gap-1.5 text-xs bg-white"
              title="Keyboard Shortcuts (F1)"
            >
              <span>? F1</span>
            </Button>
            <Button
              variant="primary"
              size="sm"
              onClick={handleNewCart}
              disabled={isCreatingCart || cartsLoading}
              className="flex items-center gap-1.5 text-xs"
            >
              <Plus className="h-3.5 w-3.5" />
              <span>New Return Cart</span>
            </Button>
          </div>
        </div>
      )}

      {/* Multi-cart tabs for Replacement POS */}
      {carts.length > 0 && (
        <div className="bg-white rounded-lg shadow border border-gray-200 flex items-start gap-2 p-2">
          <div className="grid grid-cols-2 sm:grid-cols-4 md:grid-cols-6 gap-1.5 flex-1">
            {carts.map((c, idx) => {
              const isActive = c.id === activeCartId;
              const itemCount = isActive ? basket.length : c.items?.length || 0;
              const label = c.customer_name?.trim()
                ? c.customer_name.trim()
                : `Return ${idx + 1}`;
              return (
                <div
                  key={c.id}
                  onClick={() => handleSelectCart(c.id)}
                  className={`flex items-center gap-1.5 px-2.5 py-2 rounded-md cursor-pointer transition-all w-full min-w-0 h-10 ${
                    isActive
                      ? 'bg-blue-600 text-white shadow-md ring-2 ring-blue-400'
                      : 'bg-gray-100 text-gray-800 hover:bg-gray-200'
                  }`}
                  title={`${c.cart_number}${c.customer_name ? ` · ${c.customer_name}` : ''} (${itemCount} item${itemCount === 1 ? '' : 's'})`}
                >
                  {c.locked && <Lock className="h-3.5 w-3.5 shrink-0" />}
                  <span className="truncate text-xs font-semibold flex-1">{label}</span>
                  <span
                    className={`px-1.5 py-0.5 rounded text-[10px] font-bold shrink-0 ${
                      isActive ? 'bg-blue-500 text-white' : 'bg-gray-200 text-gray-700'
                    }`}
                  >
                    {itemCount}
                  </span>
                  {carts.length > 1 && !c.locked && (
                    <button
                      type="button"
                      onClick={(e) => {
                        e.stopPropagation();
                        handleDeleteCart(c.id);
                      }}
                      className={`p-0.5 rounded hover:bg-black/10 shrink-0 ${
                        isActive ? 'text-white/90 hover:text-white' : 'text-gray-500 hover:text-red-600'
                      }`}
                      title="Close cart & unlock barcodes"
                    >
                      <X className="h-3.5 w-3.5" />
                    </button>
                  )}
                </div>
              );
            })}
          </div>
        </div>
      )}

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
          <div className="space-y-1">
            <div>
              Cart mixes lines from different shop types. Remove items until every line belongs to the same shop type:
            </div>
            <div className="flex flex-col gap-1 text-xs">
              {storeGroups.map((g) => (
                <div key={g.storeId}>
                  <strong>{g.storeName}</strong>
                  {g.shopType ? ` (${g.shopType})` : ''} — {g.barcodes.length} item{g.barcodes.length === 1 ? '' : 's'}:{' '}
                  <span className="font-mono">{g.barcodes.join(', ')}</span>
                </div>
              ))}
            </div>
          </div>
        </div>
      )}

      {!storeWarning && hasMultipleStores && (
        <div className="flex items-start gap-2 rounded-xl border border-blue-200 bg-blue-50 p-3.5 text-blue-900 text-xs shadow-sm">
          <AlertTriangle className="h-4 w-4 shrink-0 mt-0.5 text-blue-600" />
          <div className="space-y-1">
            <div className="font-semibold">
              Multi-store return ({storeGroups.map((g) => `${g.storeName}: ${g.barcodes.length}`).join(' · ')}) — allowed
            </div>
            <div className="text-blue-800">
              {storeGroups.map((g) => (
                <div key={g.storeId}>
                  <strong>{g.storeName}</strong>: <span className="font-mono">{g.barcodes.join(', ')}</span>
                </div>
              ))}
            </div>
          </div>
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
                      disabled={isCartLocked}
                      onClick={() => {
                        if (isCartLocked) return;
                        customerManuallyChosenRef.current = true;
                        setSelectedCustomer(null);
                        setCustomerSearch('');
                        setTimeout(() => customerInputRef.current?.focus(), 0);
                      }}
                      className="text-xs font-semibold text-indigo-700 hover:text-indigo-900 bg-indigo-50 hover:bg-indigo-100 border border-indigo-200 px-2 py-0.5 rounded-md transition-colors shrink-0 disabled:opacity-50 disabled:cursor-not-allowed"
                    >
                      Change
                    </button>
                  ) : basket.length > 0 && basket[0]?.customer_id && !customerWarning ? (
                    <button
                      type="button"
                      disabled={isCartLocked}
                      onClick={() => {
                        if (isCartLocked) return;
                        customerManuallyChosenRef.current = true;
                        setSelectedCustomer({
                          id: basket[0].customer_id!,
                          name: basket[0].customer_name || `Customer #${basket[0].customer_id}`,
                        });
                        setCustomerSearch('');
                      }}
                      className="text-xs font-semibold text-blue-700 hover:text-blue-900 bg-blue-50 hover:bg-blue-100 border border-blue-200 px-2 py-0.5 rounded-md transition-colors shrink-0 disabled:opacity-50 disabled:cursor-not-allowed"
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
                          disabled={isCartLocked}
                          onClick={(e) => {
                            e.stopPropagation();
                            e.preventDefault();
                            if (isCartLocked) return;
                            customerManuallyChosenRef.current = true;
                            setSelectedCustomer(null);
                            setTimeout(() => customerInputRef.current?.focus(), 0);
                          }}
                          className="ml-1 p-0.5 rounded hover:bg-blue-200 text-blue-700 hover:text-blue-900 transition-colors flex-shrink-0 disabled:opacity-50 disabled:cursor-not-allowed"
                          title="Change customer whose ledger to reduce"
                        >
                          <X className="h-4 w-4" />
                        </button>
                      </div>
                    </div>
                  )}
                  <Input
                    ref={customerInputRef}
                    disabled={isCartLocked}
                    placeholder={
                      selectedCustomer && !customerSearch
                        ? ''
                        : 'Type customer name (e.g. PANKAJ) whose ledger to reduce...'
                    }
                    value={customerSearch}
                    onFocus={() => {
                      if (!isCartLocked) setCustomerDropdownOpen(true);
                    }}
                    onBlur={() => setTimeout(() => setCustomerDropdownOpen(false), 180)}
                    onChange={(e) => {
                      if (isCartLocked) return;
                      setCustomerDropdownOpen(true);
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
                  {(customerDropdownOpen || customerSearch.trim().length >= 1) && customersList.length > 0 && (
                    <div className="absolute z-20 w-full mt-1 bg-white border border-gray-200 rounded-lg shadow-lg max-h-48 overflow-y-auto">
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
                  Replacement Date (When is replacement of?) <span className="text-red-500">*</span>
                </label>
                <Input
                  type="date"
                  value={replacementDate}
                  disabled={isCartLocked}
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
                  disabled={isCartLocked}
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
                      disabled={isCartLocked}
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
                              disabled={isCartLocked}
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
                              disabled={isCartLocked}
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
            {isCartLocked && (
              <div className="mb-3 flex items-center gap-2 rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-xs font-medium text-amber-800">
                <Lock className="h-4 w-4 shrink-0" />
                <span>Cart is locked. Open a new cart from the tabs above to add items.</span>
              </div>
            )}
            <div className="relative">
              <input
                ref={barcodeInputRef}
                type="text"
                disabled={isCartLocked}
                placeholder={isCartLocked ? 'Cart locked — open a new cart to add items' : 'Scan or type sold barcode / sticker…'}
                value={barcodeInput}
                autoComplete="off"
                onChange={(e) => {
                  if (isCartLocked) return;
                  setBarcodeInput(e.target.value);
                  if (showScanner) setShowScanner(false);
                  if (barcodeMessage) {
                    setBarcodeStatus('idle');
                    setBarcodeMessage('');
                  }
                }}
                onInput={(e) => {
                  if (isCartLocked) return;
                  const target = e.target as HTMLInputElement;
                  if (target.value !== barcodeInput) {
                    setBarcodeInput(target.value);
                  }
                }}
                onKeyDown={(e) => {
                  if (e.key === 'Enter') {
                    e.preventDefault();
                    e.stopPropagation();
                    if (!isCartLocked) runLookup();
                  }
                }}
                className={`block w-full pl-10 pr-28 py-2.5 border rounded-lg shadow-sm focus:outline-none focus:ring-2 focus:ring-blue-500 focus:border-blue-500 transition-colors text-base sm:text-sm ${
                  isCartLocked ? 'opacity-60 cursor-not-allowed bg-gray-50' : ''
                } ${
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
                  disabled={!activeCartId || isCartLocked}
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
                  disabled={!activeCartId || isCartLocked}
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
                        {m.store_name ? ` · ${m.store_name}` : ''}
                        {!m.is_pending_cleared ? ` (sold ₹${formatNumber(parseFloat(m.sold_unit_price || '0'))})` : ''}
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
              <div className="flex items-center gap-2 flex-wrap">
                <h2 className="text-xl sm:text-2xl font-bold text-gray-900">Cart Items</h2>
                {isCartLocked && (
                  <span className="text-xs font-medium text-amber-700 bg-amber-50 px-2 py-1 rounded border border-amber-200">
                    Locked
                  </span>
                )}
              </div>
              <div className="flex items-center gap-2">
                {activeCartId && (
                  isCartLocked ? (
                    <Button
                      variant="outline"
                      size="sm"
                      onClick={() => handleToggleLock()}
                      disabled={isLockingCart}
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
                      onClick={() => handleToggleLock()}
                      disabled={isLockingCart}
                      className="flex items-center gap-1.5 text-gray-600 border-gray-300 hover:bg-gray-50"
                      title="Lock cart (freeze edits; you can open a new cart)"
                    >
                      <Lock className="h-4 w-4" />
                      <span className="hidden sm:inline">Lock</span>
                    </Button>
                  )
                )}
                {!isCartLocked && basket.length > 0 && (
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
                  const realSold = effectiveRealSoldUnitForLine(row, isOwnerAdmin);
                  const maxAllowedUnit = effectiveMaxUnitForLine(row, isOwnerAdmin);
                  const acceptedRaw = String(row.accepted_return_price ?? '').trim();
                  const acceptedParsed = parseFloat(acceptedRaw);
                  const acceptedTooHigh =
                    acceptedRaw !== '' &&
                    Number.isFinite(acceptedParsed) &&
                    acceptedParsed > 0 &&
                    maxAllowedUnit > 0 &&
                    acceptedParsed > maxAllowedUnit;
                  const actualEntered = String(row.actual_sold_unit_price ?? '').trim() !== '';
                  const extraLine =
                    Number.isFinite(acceptedParsed) && acceptedParsed > 0 && (!row.is_pending_cleared || actualEntered)
                      ? (realSold - (row.return_tag === 'defective' && hasUnitCost ? unitCostRaw : 0) - acceptedParsed) * qty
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
                            {row.store_name && (
                              <span
                                className={`inline-flex items-center gap-1 px-2 py-0.5 rounded-md border ${
                                  hasMultipleStores && row.store_id !== primaryStoreId
                                    ? 'bg-amber-50 text-amber-800 border-amber-200 font-semibold'
                                    : 'bg-slate-100 text-slate-700 border-slate-200'
                                }`}
                              >
                                <span className={hasMultipleStores && row.store_id !== primaryStoreId ? 'text-amber-600' : 'text-slate-500'}>
                                  Store
                                </span>
                                <strong className="font-semibold">{row.store_name}</strong>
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

                          {!row.is_pending_cleared && (
                            <div className="rounded-lg border border-gray-200 bg-white px-3 py-1.5 text-right min-w-[90px] flex flex-col justify-center">
                              <span className="text-[10px] font-semibold uppercase tracking-wide text-gray-400">Sold Price</span>
                              <span className="text-sm font-bold text-gray-900">₹{formatNumber(unitSold)}</span>
                              {hasUnitCost && unitSold > 0 && (
                                <span className="text-[10px] font-medium text-emerald-700 leading-tight">
                                  Margin ₹{formatNumber(unitSold - unitCostRaw)}
                                </span>
                              )}
                            </div>
                          )}

                          {isOwnerAdmin && row.is_pending_cleared && (
                            <div className="rounded-lg border border-indigo-200 bg-indigo-50/40 px-2.5 py-1.5 w-[132px] flex flex-col justify-center">
                              <span className="text-[10px] font-semibold uppercase tracking-wide text-indigo-700 mb-0.5 text-right">
                                Actual Sold (₹)
                              </span>
                              <div className="relative">
                                <span className="absolute left-2 top-1/2 -translate-y-1/2 text-indigo-500 text-xs font-semibold">₹</span>
                                <Input
                                  type="number"
                                  step="0.01"
                                  min="0"
                                  placeholder="0"
                                  readOnly={isCartLocked}
                                  disabled={isCartLocked}
                                  title="Owner/Admin only: real price charged on bulk-settled bill"
                                  className={`w-full pl-5 pr-2 py-1 text-sm font-bold border border-indigo-300 rounded-md h-8 text-right ${isCartLocked ? 'bg-gray-50 cursor-not-allowed' : 'bg-white'}`}
                                  value={row.actual_sold_unit_price ?? ''}
                                  onChange={(e) => handleUpdateItemActualPrice(row, e.target.value)}
                                />
                              </div>
                            </div>
                          )}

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
                                disabled={isCartLocked}
                                onClick={() => handleUpdateItemTag(row, 'returned')}
                                className={`w-5 h-5 rounded-full bg-green-500 border-2 transition-all ${
                                  isCartLocked ? 'cursor-not-allowed opacity-60' : 'hover:scale-110'
                                } ${
                                  row.return_tag === 'returned'
                                    ? 'border-gray-900 scale-110 shadow-sm ring-1 ring-green-200'
                                    : 'border-transparent opacity-30 hover:opacity-60'
                                }`}
                                title="Returned (good condition)"
                              />
                              <button
                                type="button"
                                disabled={isCartLocked}
                                onClick={() => handleUpdateItemTag(row, 'defective')}
                                className={`w-5 h-5 rounded-full bg-red-500 border-2 transition-all ${
                                  isCartLocked ? 'cursor-not-allowed opacity-60' : 'hover:scale-110'
                                } ${
                                  row.return_tag === 'defective'
                                    ? 'border-gray-900 scale-110 shadow-sm ring-1 ring-red-200'
                                    : 'border-transparent opacity-30 hover:opacity-60'
                                }`}
                                title="Defective"
                              />
                              <button
                                type="button"
                                disabled={isCartLocked}
                                onClick={() => handleUpdateItemTag(row, 'unknown')}
                                className={`w-5 h-5 rounded-full bg-yellow-400 border-2 transition-all ${
                                  isCartLocked ? 'cursor-not-allowed opacity-60' : 'hover:scale-110'
                                } ${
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
                                readOnly={isCartLocked}
                                disabled={isCartLocked}
                                title={`Required per line: greater than 0, not above ₹${formatNumber(maxAllowedUnit)}`}
                                className={`w-full pl-5 pr-2 py-1 text-sm font-bold border rounded-md h-8 text-right ${
                                  isCartLocked
                                    ? 'bg-gray-50 border-gray-300 cursor-not-allowed'
                                    : acceptedTooHigh
                                      ? 'bg-red-50 border-red-400 ring-1 ring-red-200'
                                      : mode === 'pending'
                                        ? 'bg-white border-gray-300'
                                        : 'bg-amber-50/40 border-amber-300'
                                }`}
                                value={row.accepted_return_price}
                                onChange={(e) => handleUpdateItemPrice(row, e.target.value)}
                              />
                            </div>
                            {acceptedTooHigh ? (
                              <span className="text-[10px] text-red-600 font-semibold mt-0.5 text-right">
                                {row.is_pending_cleared && !actualEntered ? 'Exceeds limit' : `Max ₹${formatNumber(maxAllowedUnit)}`}
                              </span>
                            ) : extraLine !== null ? (
                              <span className={`text-[10px] font-semibold mt-0.5 text-right ${extraLine >= 0 ? 'text-emerald-700' : 'text-red-600'}`}>
                                {extraLine >= 0 ? `Extra: +₹${formatNumber(extraLine)}` : `Loss: -₹${formatNumber(Math.abs(extraLine))}`}
                              </span>
                            ) : !row.is_pending_cleared || actualEntered ? (
                              <span className="text-[10px] text-gray-400 mt-0.5 text-right">
                                ≤ ₹{formatNumber(maxAllowedUnit)}
                              </span>
                            ) : null}
                          </div>

                          <button
                            type="button"
                            disabled={isCartLocked}
                            onClick={() => handleRemoveItem(row)}
                            className="px-2.5 rounded-lg text-red-600 bg-red-50 border border-red-200 hover:bg-red-100 transition-all flex items-center justify-center disabled:opacity-50 disabled:cursor-not-allowed"
                            title={isCartLocked ? 'Unlock cart to remove line' : 'Remove line'}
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
            <div className="flex items-center gap-2 mb-4 pb-3 border-b border-gray-200">
              <FileText className="h-5 w-5 text-blue-600" />
              <h2 className="text-xl font-bold text-gray-900">Return Summary &amp; Bifurcation</h2>
            </div>
            {basket.length > 0 && (() => {
              let returnedQty = 0;
              let defectiveQty = 0;
              let unknownQty = 0;
              let untaggedQty = 0;
              for (const row of basket) {
                const q = basketLineQty(row);
                if (row.return_tag === 'returned') returnedQty += q;
                else if (row.return_tag === 'defective') defectiveQty += q;
                else if (row.return_tag === 'unknown') unknownQty += q;
                else untaggedQty += q;
              }
              return (
                <div className="flex flex-wrap items-center gap-1.5 mb-4">
                  <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-xs font-semibold bg-emerald-50 text-emerald-700 border border-emerald-200">
                    🟢 {formatNumber(returnedQty, 0)}
                  </span>
                  <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-xs font-semibold bg-red-50 text-red-700 border border-red-200">
                    🔴 {formatNumber(defectiveQty, 0)}
                  </span>
                  <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-xs font-semibold bg-amber-50 text-amber-700 border border-amber-200">
                    🟡 {formatNumber(unknownQty, 0)}
                  </span>
                  {untaggedQty > 0 && (
                    <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-xs font-semibold bg-gray-100 text-gray-600 border border-gray-300">
                      ⚪ {formatNumber(untaggedQty, 0)}
                    </span>
                  )}
                </div>
              );
            })()}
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
                {!allPendingClearedItems && (
                  <div className="flex justify-between items-center">
                    <span className="text-sm font-medium text-gray-600">Sold Price Total</span>
                    <span className="text-sm font-semibold text-gray-900">₹{formatNumber(totalOriginalSold)}</span>
                  </div>
                )}
                {isOwnerAdmin && hasPendingClearedItem && (
                  <div className="flex justify-between items-center">
                    <span className="text-sm font-medium text-indigo-700">Actual Sold Total (Private)</span>
                    <span className="text-sm font-semibold text-indigo-900">₹{formatNumber(totalRealSold)}</span>
                  </div>
                )}
                <div className="flex justify-between items-center">
                  <span className="text-sm font-medium text-gray-600">Accepted Credit (Ledger)</span>
                  <span className="text-lg font-bold text-blue-700">₹{formatNumber(totalAcceptedCredit)}</span>
                </div>
                <div className={`flex justify-between items-center border rounded-lg px-3 py-2 ${totalExtraMargin >= 0 ? 'bg-emerald-50 border-emerald-200' : 'bg-red-50 border-red-200'}`}>
                  <span className={`text-xs font-semibold ${totalExtraMargin >= 0 ? 'text-emerald-900' : 'text-red-900'}`}>
                    Extra Kept (Replacement Profit)
                  </span>
                  <span className={`text-base font-bold ${totalExtraMargin >= 0 ? 'text-emerald-700' : 'text-red-700'}`}>
                    {totalExtraMargin >= 0 ? `+₹${formatNumber(totalExtraMargin)}` : `-₹${formatNumber(Math.abs(totalExtraMargin))}`}
                  </span>
                </div>
              </div>

              {basket.length > 0 && totalAcceptedCredit > 0 && (
                <div className="rounded-lg bg-slate-50 border border-slate-200 p-3 text-xs text-slate-700 leading-relaxed">
                  <div className="font-semibold text-slate-900 mb-1">How this is calculated:</div>
                  <div>
                    {isOwnerAdmin && totalRealSold !== totalOriginalSold ? 'Actual Sold' : 'Sold'}{' '}
                    <strong>₹{formatNumber(isOwnerAdmin ? totalRealSold : totalOriginalSold)}</strong> &minus; Accepted{' '}
                    <strong>₹{formatNumber(totalAcceptedCredit)}</strong> ={' '}
                    <strong className={totalExtraMargin >= 0 ? 'text-emerald-700' : 'text-red-700'}>
                      {totalExtraMargin >= 0 ? `₹${formatNumber(totalExtraMargin)} extra` : `-₹${formatNumber(Math.abs(totalExtraMargin))} loss`}
                    </strong>{' '}
                    goes to Invoices &amp; Dashboard Replacement Profit.{' '}
                    {selectedCustomer
                      ? settlementType === 'credit'
                        ? `₹${formatNumber(totalAcceptedCredit)} is reduced in ${selectedCustomer.name}'s ledger.`
                        : `₹${formatNumber(totalAcceptedCredit)} is refunded via ${settlementType.toUpperCase()} (customer ledger unchanged).`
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

              {basket.length > 0 && allLinesHaveReturnTag && !allLinesHaveValidAcceptedPrice && (
                <p className="text-xs text-amber-800 bg-amber-50 border border-amber-200 rounded-lg px-3 py-2">
                  {mode === 'instant'
                    ? 'Enter an accepted price (> ₹0 and ≤ sold price) for every line before submitting.'
                    : 'Accepted price cannot be negative or exceed sold price.'}
                </p>
              )}
            </div>
            <Button
              variant="primary"
              className="w-full h-11 text-sm font-semibold"
              onClick={submitCreate}
              title={isCartLocked ? 'Unlock cart to complete return' : undefined}
              disabled={
                createMutation.isPending ||
                isCartLocked ||
                !basket.length ||
                !selectedCustomer ||
                !replacementDate ||
                storeWarning ||
                !allLinesHaveReturnTag ||
                !allLinesHaveValidAcceptedPrice
              }
            >
              {createMutation.isPending ? 'Working…' : mode === 'instant' ? 'Create & finalize (F9)' : 'Create draft (F9)'}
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
