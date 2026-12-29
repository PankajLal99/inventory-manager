import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import { useState, useEffect, useMemo } from 'react';
import { posApi, catalogApi } from '../../lib/api';
import { auth } from '../../lib/auth';
import { useToast } from '../../lib/toast';
import {
  ShoppingCart,
  User,
  Lock,
  Store,
  ChevronDown,
  ChevronRight,
  Package,
  Trash2,
  Loader2,
  Search,
  Play,
  RefreshCw,
} from 'lucide-react';
import { formatAppDate, formatNumber } from '../../lib/utils';
import ProductName from '../../components/ProductName';
import { getCartLineScanSummary } from '../../components/pos/CartLineScannedTime';
import PageHeader from '../../components/ui/PageHeader';
import Card from '../../components/ui/Card';
import Table, { TableRow, TableCell } from '../../components/ui/Table';
import Select from '../../components/ui/Select';
import Modal from '../../components/ui/Modal';
import Button from '../../components/ui/Button';
import LoadingState from '../../components/ui/LoadingState';
import EmptyState from '../../components/ui/EmptyState';
import ErrorState from '../../components/ui/ErrorState';

interface CartItemOverview {
  id: number;
  product: number;
  product_name: string;
  product_sku: string;
  scanned_barcodes_display?: string[];
  scanned_times?: (string | null)[];
  scanned_at?: string | null;
  scan_entries?: { barcode_display?: string | null; scanned_at?: string | null }[];
  quantity: string;
  unit_price: string;
  manual_unit_price?: string | null;
  discount_amount?: string;
  tax_amount?: string;
}

interface CartOverview {
  id: number;
  cart_number: string;
  store: number;
  store_name: string;
  status: string;
  locked: boolean;
  created_by: number | null;
  created_by_username: string | null;
  customer: number | null;
  customer_name: string | null;
  created_at: string;
  updated_at: string;
  items: CartItemOverview[];
}

interface ReplacementCartItemOverview {
  id: number;
  original_invoice_item_id: number;
  original_invoice_id: number;
  original_invoice_number: string;
  store_id: number | null;
  store_name: string | null;
  product_id: number | null;
  product_name: string | null;
  product_sku: string | null;
  sold_barcode_value?: string;
  barcode_short?: string | null;
  barcode_full?: string | null;
  lookup_input?: string;
  return_tag?: string | null;
  sold_unit_price: string;
  accepted_return_price?: string;
  quantity: string;
}

interface ReplacementCartOverview {
  id: number;
  cart_number: string;
  customer: number | null;
  customer_name: string | null;
  customer_phone: string | null;
  created_by: number | null;
  created_by_username: string | null;
  mode: string;
  replacement_date?: string | null;
  settlement_type: string;
  status: string;
  locked: boolean;
  created_at: string;
  updated_at: string;
  items: ReplacementCartItemOverview[];
}

function formatDate(iso: string) {
  return formatAppDate(iso, { includeTime: true, empty: '' });
}

/** Show only the trailing segment after the last `-` (e.g. CART-20261112-A1B2C3D4 → A1B2C3D4). */
function shortCartNumber(cartNumber: string | null | undefined): string {
  const raw = (cartNumber || '').trim();
  if (!raw) return '—';
  return raw.split('-').pop() || raw;
}

export default function ActiveCartsOverview() {
  const queryClient = useQueryClient();
  const toast = useToast();
  const [storeId, setStoreId] = useState<number | ''>('');
  const [expandedCartId, setExpandedCartId] = useState<number | null>(null);
  const [expandedReplacementCartId, setExpandedReplacementCartId] = useState<number | null>(null);
  const [user, setUser] = useState<any>(null);
  const [barcodeSearch, setBarcodeSearch] = useState('');
  const [barcodeSearchApplied, setBarcodeSearchApplied] = useState('');

  const [otpTarget, setOtpTarget] = useState<{
    cartId: number;
    cartNumber: string;
    productIds: number[];
    itemCount: number;
    barcodeCount: number;
  } | null>(null);
  const [otpCode, setOtpCode] = useState('');
  const [otpSending, setOtpSending] = useState(false);
  const [otpMaskedPhone, setOtpMaskedPhone] = useState('+91 ••••••6161');
  const [otpError, setOtpError] = useState('');

  const openOtpDiscard = async (cart: CartOverview, productIds: number[]) => {
    const items = cart.items || [];
    const barcodeCount = items.reduce((acc, it) => acc + (Array.isArray((it as any).scanned_barcodes) ? (it as any).scanned_barcodes.length : 0), 0);
    setOtpCode('');
    setOtpError('');
    setOtpSending(true);
    setOtpTarget({
      cartId: cart.id,
      cartNumber: cart.cart_number,
      productIds,
      itemCount: items.length,
      barcodeCount,
    });
    try {
      const res = await posApi.carts.requestDiscardOtp(cart.id);
      if (res.data?.masked_phone) setOtpMaskedPhone(res.data.masked_phone);
    } catch (err: any) {
      setOtpError(err?.response?.data?.error || 'Could not send OTP to WhatsApp.');
    } finally {
      setOtpSending(false);
    }
  };

  const discardCartMutation = useMutation({
    mutationFn: ({ cartId, otp }: { cartId: number; productIds: number[]; otp?: string }) =>
      posApi.carts.delete(cartId, otp),
    onSuccess: (_data, { cartId, productIds }) => {
      productIds.forEach((productId) => {
        queryClient.invalidateQueries({ queryKey: ['product-barcodes', productId] });
      });
      queryClient.invalidateQueries({ queryKey: ['pos/carts/overview'] });
      setExpandedCartId((prev) => (prev === cartId ? null : prev));
      toast.success('Cart discarded. Items returned to inventory and barcodes set to fresh.');
    },
    onError: (err: any) => {
      const msg = err?.response?.data?.error ?? err?.response?.data?.detail ?? (err?.message || 'Failed to discard cart');
      toast.error(typeof msg === 'string' ? msg : JSON.stringify(msg));
    },
  });

  const discardReplacementCartMutation = useMutation({
    mutationFn: (cartId: number) => posApi.replacement.replacementPos.deleteCart(cartId),
    onSuccess: (_data, cartId) => {
      queryClient.invalidateQueries({ queryKey: ['pos/carts/overview'] });
      queryClient.invalidateQueries({ queryKey: ['replacement-pos/carts'] });
      setExpandedReplacementCartId((prev) => (prev === cartId ? null : prev));
      toast.success('Replacement cart discarded and locked barcodes released.');
    },
    onError: (err: any) => {
      const msg = err?.response?.data?.error ?? err?.response?.data?.detail ?? (err?.message || 'Failed to discard replacement cart');
      toast.error(typeof msg === 'string' ? msg : JSON.stringify(msg));
    },
  });

  const resumeCartMutation = useMutation({
    mutationFn: (cartId: number) => posApi.carts.resumeToMe(cartId),
    onSuccess: (response) => {
      queryClient.invalidateQueries({ queryKey: ['pos/carts/overview'] });
      queryClient.invalidateQueries({ queryKey: ['pos/carts'] });
      const num = response?.data?.cart_number ?? response?.data?.id;
      toast.success(
        num
          ? `Cart resumed under your account (${typeof num === 'string' ? num : `id ${num}`}). Open POS to continue.`
          : 'Cart resumed under your account. Open POS to continue.'
      );
    },
    onError: (err: any) => {
      const d = err?.response?.data;
      const msg = d?.error ?? d?.detail ?? err?.message ?? 'Failed to resume cart';
      toast.error(typeof msg === 'string' ? msg : JSON.stringify(msg));
    },
  });

  useEffect(() => {
    const loadUser = async () => {
      try {
        await auth.loadUser();
        setUser(auth.getUser());
      } catch {
        // ignore
      }
    };
    loadUser();
  }, []);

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

  const isAdmin =
    user?.is_admin ||
    user?.is_superuser ||
    user?.is_staff ||
    (user?.groups && user.groups.includes('Admin'));

  const isSuper = user?.groups && user.groups.includes('Super');
  const isAdminGroup = user?.groups && user.groups.includes('Admin');
  /** Admin or Super may discard invoice-edit (EDIT-*) carts from this screen; others cannot. */
  const canDiscardInvoiceEditCarts = Boolean(isSuper || isAdminGroup);

  const { data: overviewData, isLoading, isError, error, refetch } = useQuery({
    queryKey: ['pos/carts/overview', storeId || undefined],
    queryFn: async () => {
      const params = storeId ? { store: storeId } : undefined;
      const response = await posApi.carts.getOverview(params);
      return response.data as {
        carts?: CartOverview[];
        replacement_carts?: ReplacementCartOverview[];
        sold_barcode_display_values?: string[];
      } | CartOverview[];
    },
  });

  // Support both array (legacy) and { carts, replacement_carts, sold_barcode_display_values } response
  const list = useMemo(() => {
    if (Array.isArray(overviewData)) return overviewData;
    return overviewData?.carts ?? [];
  }, [overviewData]);

  const replacementList = useMemo(() => {
    if (Array.isArray(overviewData)) return [];
    return overviewData?.replacement_carts ?? [];
  }, [overviewData]);

  const soldBarcodeSet = useMemo(() => {
    const raw = Array.isArray(overviewData) ? [] : (overviewData?.sold_barcode_display_values ?? []);
    return new Set(raw.map((s) => String(s).trim().toLowerCase()).filter(Boolean));
  }, [overviewData]);

  // Barcodes to show for an item: exclude ones already on paid/credit invoices (stale cart data)
  const getVisibleBarcodes = (item: CartItemOverview): string[] => {
    const raw = (item.scanned_barcodes_display ?? []).filter(Boolean);
    if (soldBarcodeSet.size === 0) return raw;
    return raw.filter((b) => !soldBarcodeSet.has(String(b).trim().toLowerCase()));
  };

  // Find carts that contain the given barcode (in visible scanned_barcodes_display or product_sku)
  const cartsContainingBarcode = (barcode: string): CartOverview[] => {
    const term = barcode.trim().toLowerCase();
    if (!term) return [];
    return list.filter((cart) =>
      (cart.items ?? []).some((item) => {
        const visible = getVisibleBarcodes(item);
        const inScanned = visible.some((b) => String(b).trim().toLowerCase() === term);
        const inSku =
          item.product_sku && String(item.product_sku).trim().toLowerCase() === term;
        return inScanned || inSku;
      })
    );
  };

  const replacementCartsContainingBarcode = (barcode: string): ReplacementCartOverview[] => {
    const term = barcode.trim().toLowerCase();
    if (!term) return [];
    return replacementList.filter((cart) =>
      (cart.items ?? []).some((item) => {
        const candidates = [
          item.barcode_short,
          item.barcode_full,
          item.sold_barcode_value,
          item.lookup_input,
          item.product_sku,
        ];
        return candidates.some((val) => val && String(val).trim().toLowerCase() === term);
      })
    );
  };

  const matchingCarts = barcodeSearchApplied
    ? cartsContainingBarcode(barcodeSearchApplied)
    : list;
  const matchingReplacementCarts = barcodeSearchApplied
    ? replacementCartsContainingBarcode(barcodeSearchApplied)
    : replacementList;
  const hasSearch = barcodeSearchApplied.length > 0;
  const searchNotFound =
    hasSearch && matchingCarts.length === 0 && matchingReplacementCarts.length === 0;

  const applyBarcodeSearch = () => {
    setBarcodeSearchApplied(barcodeSearch.trim());
    const term = barcodeSearch.trim();
    if (term) {
      const found = cartsContainingBarcode(term);
      const foundReplacement = replacementCartsContainingBarcode(term);
      setExpandedCartId(found.length > 0 ? found[0].id : null);
      setExpandedReplacementCartId(foundReplacement.length > 0 ? foundReplacement[0].id : null);
    } else {
      setExpandedCartId(null);
      setExpandedReplacementCartId(null);
    }
  };

  const isInvoiceEditCart = (cart: CartOverview) =>
    (cart.cart_number || '').trim().toUpperCase().startsWith('EDIT-');

  // Discard all: non–invoice-edit carts for everyone; EDIT-* included only for Admin/Super (same as per-row Discard).
  const discardableCarts = matchingCarts.filter(
    (c) =>
      !c.locked &&
      user != null &&
      (c.created_by === user.id || isSuper) &&
      (!isInvoiceEditCart(c) || canDiscardInvoiceEditCarts)
  );
  const [isDiscardAllPending, setIsDiscardAllPending] = useState(false);

  const handleDiscardAll = async () => {
    if (discardableCarts.length === 0) return;
    const message =
      discardableCarts.length === 1
        ? `Discard 1 cart? Items will be returned to inventory; barcodes already on a paid/credit invoice are left unchanged.`
        : `Discard all ${discardableCarts.length} carts? Items will be returned to inventory; barcodes already on a paid/credit invoice are left unchanged.`;
    if (!window.confirm(message)) return;
    setIsDiscardAllPending(true);
    const allProductIds = new Set<number>();
    let successCount = 0;
    let failCount = 0;
    try {
      for (const cart of discardableCarts) {
        try {
          await posApi.carts.delete(cart.id);
          (cart.items || []).forEach((item) => allProductIds.add(item.product));
          successCount += 1;
        } catch {
          failCount += 1;
        }
      }
      allProductIds.forEach((productId) => {
        queryClient.invalidateQueries({ queryKey: ['product-barcodes', productId] });
      });
      queryClient.invalidateQueries({ queryKey: ['pos/carts/overview'] });
      setExpandedCartId(null);
      if (failCount === 0) {
        toast.success(
          successCount === 1 ? 'Cart discarded.' : `${successCount} carts discarded. Items returned to inventory.`
        );
      } else {
        toast.error(`Discarded ${successCount} cart(s). ${failCount} failed.`);
      }
    } finally {
      setIsDiscardAllPending(false);
    }
  };

  if (isLoading) {
    return (
      <div className="p-6">
        <PageHeader title="Active Carts Overview" />
        <LoadingState message="Loading carts…" />
      </div>
    );
  }

  if (isError) {
    return (
      <div className="p-6">
        <PageHeader title="Active Carts Overview" />
        <ErrorState
          message={(error as any)?.response?.data?.detail || (error as Error)?.message || 'Failed to load carts'}
          onRetry={() => refetch()}
        />
      </div>
    );
  }

  return (
    <div className="p-6">
      <PageHeader
        title="Active Carts Overview"
        subtitle="View which carts are active, who has them, and what’s in each. Resume (staff) copies the cart to your user: all lines move to a new cart for you and the original is cancelled—barcodes stay reserved. Locked carts can be resumed too; you’ll get an extra warning. Discard removes the cart and returns items to inventory; barcodes already on a paid/credit invoice are never reverted. Invoice-edit (EDIT-*) carts cannot be resumed here; they are excluded from Discard all unless you are Admin or Super."
      />

      {isAdmin && stores.length > 1 && (
        <Card className="mb-6">
          <div className="flex flex-wrap items-center gap-4">
            <label className="text-sm font-medium text-gray-700">Store</label>
            <Select
              value={storeId === '' ? '' : String(storeId)}
              onChange={(e) => setStoreId(e.target.value === '' ? '' : Number(e.target.value))}
              className="min-w-[200px]"
            >
              <option value="">All stores</option>
              {stores.map((s: any) => (
                <option key={s.id} value={s.id}>
                  {s.name}
                </option>
              ))}
            </Select>
          </div>
        </Card>
      )}

      <Card className="mb-6">
        <p className="mb-3 text-sm text-gray-600">
          Barcodes already on a paid/credit invoice are hidden and will not appear in cart items or in search results.
        </p>
        <div className="flex flex-wrap items-center gap-3">
          <label className="text-sm font-medium text-gray-700">Search by barcode</label>
          <div className="flex flex-1 min-w-[200px] max-w-md items-center gap-2 rounded-md border border-gray-300 bg-white shadow-sm focus-within:border-blue-500 focus-within:ring-1 focus-within:ring-blue-500">
            <Search className="ml-3 h-4 w-4 text-gray-400" />
            <input
              type="text"
              value={barcodeSearch}
              onChange={(e) => setBarcodeSearch(e.target.value)}
              onKeyDown={(e) => e.key === 'Enter' && applyBarcodeSearch()}
              placeholder="e.g. FOL-21413"
              className="flex-1 border-0 bg-transparent py-2 pl-1 pr-3 text-sm text-gray-900 placeholder-gray-400 focus:outline-none focus:ring-0"
            />
          </div>
          <button
            type="button"
            onClick={applyBarcodeSearch}
            className="inline-flex items-center gap-2 rounded-md bg-gray-800 px-3 py-2 text-sm font-medium text-white hover:bg-gray-700"
          >
            <Search className="h-4 w-4" />
            Search
          </button>
          {barcodeSearchApplied && (
            <button
              type="button"
              onClick={() => {
                setBarcodeSearch('');
                setBarcodeSearchApplied('');
                setExpandedCartId(null);
                setExpandedReplacementCartId(null);
              }}
              className="text-sm text-gray-500 hover:text-gray-700 underline"
            >
              Clear
            </button>
          )}
        </div>
        {hasSearch && (
          <p className="mt-3 text-sm text-gray-600">
            {searchNotFound ? (
              <span className="text-amber-700">
                Barcode &quot;{barcodeSearchApplied}&quot; not found in any cart.
              </span>
            ) : (
              <span className="text-green-700">
                Barcode &quot;{barcodeSearchApplied}&quot; found in:{' '}
                {[
                  ...matchingCarts.map((c) => shortCartNumber(c.cart_number)),
                  ...matchingReplacementCarts.map((c) => shortCartNumber(c.cart_number)),
                ].join(', ')}
                .
              </span>
            )}
          </p>
        )}
      </Card>

      <Card>
        {list.length === 0 && replacementList.length === 0 ? (
          <EmptyState
            icon={ShoppingCart}
            title="No active carts"
            message="There are no active or held carts right now."
          />
        ) : searchNotFound ? (
          <EmptyState
            icon={Search}
            title="No carts match this barcode"
            message={`No active cart contains barcode "${barcodeSearchApplied}". Try another barcode or clear the search.`}
          />
        ) : matchingCarts.length === 0 ? (
          <p className="text-sm text-gray-500">
            {hasSearch
              ? 'No sales carts match this barcode.'
              : 'No active or held sales carts.'}
          </p>
        ) : (
          <>
            {discardableCarts.length > 0 && (
              <div className="mb-4 flex flex-wrap items-center justify-end gap-2 border-b border-gray-200 pb-4">
                <button
                  type="button"
                  onClick={handleDiscardAll}
                  disabled={isDiscardAllPending}
                  title={
                    canDiscardInvoiceEditCarts
                      ? 'Discard all carts you can discard (including invoice-edit carts for Admin/Super). Barcodes on paid/credit invoices are never reverted.'
                      : 'Discard all carts you can discard; invoice-edit (EDIT-*) carts are skipped. Barcodes on paid/credit invoices are never reverted.'
                  }
                  className="inline-flex items-center gap-2 rounded-md bg-red-600 px-3 py-2 text-sm font-medium text-white hover:bg-red-700 disabled:cursor-not-allowed disabled:opacity-50"
                >
                  {isDiscardAllPending ? (
                    <Loader2 className="h-4 w-4 animate-spin" />
                  ) : (
                    <Trash2 className="h-4 w-4" />
                  )}
                  Discard all{discardableCarts.length > 1 ? ` (${discardableCarts.length})` : ''}
                </button>
              </div>
            )}
          <Table
            headers={[
              '',
              'Cart',
              'Customer',
              'User',
              'Locked',
              'Store',
              'Status',
              'Items',
              'Updated',
              'Actions',
            ]}
          >
            {matchingCarts.flatMap((cart) => {
              const isExpanded = expandedCartId === cart.id;
              const itemCount = cart.items?.length ?? 0;
              const productIds = cart.items?.length ? [...new Set(cart.items.map((item) => item.product))] : [];
              const canDiscard =
                !cart.locked &&
                user != null &&
                (cart.created_by === user.id || isSuper) &&
                (!isInvoiceEditCart(cart) || canDiscardInvoiceEditCarts);
              const canResume =
                user != null &&
                !isInvoiceEditCart(cart) &&
                cart.created_by != null &&
                cart.created_by !== user.id &&
                (isSuper || isAdmin) &&
                (cart.status === 'active' || cart.status === 'held');
              return [
                <TableRow
                  key={cart.id}
                  onClick={() => setExpandedCartId(isExpanded ? null : cart.id)}
                  className="cursor-pointer"
                >
                  <TableCell>
                    {isExpanded ? (
                      <ChevronDown className="h-4 w-4 text-gray-500" />
                    ) : (
                      <ChevronRight className="h-4 w-4 text-gray-500" />
                    )}
                  </TableCell>
                  <TableCell className="font-mono font-medium">
                    <span className="flex items-center gap-2" title={cart.cart_number}>
                      {shortCartNumber(cart.cart_number)}
                      {isInvoiceEditCart(cart) && (
                        <span className="inline-flex items-center rounded-full bg-blue-100 px-2 py-0.5 text-xs font-medium text-blue-800">
                          Invoice edit
                        </span>
                      )}
                    </span>
                  </TableCell>
                  <TableCell>
                    {cart.customer_name?.trim() || 'NA'}
                  </TableCell>
                  <TableCell>
                    <span className="flex items-center gap-1.5">
                      <User className="h-4 w-4 text-gray-400" />
                      {cart.created_by_username ?? '—'}
                    </span>
                  </TableCell>
                  <TableCell>
                    {cart.locked ? (
                      <span className="inline-flex items-center gap-1 rounded-full bg-amber-100 px-2 py-0.5 text-xs font-medium text-amber-800">
                        <Lock className="h-3 w-3" />
                        Locked
                      </span>
                    ) : (
                      <span className="text-gray-400">—</span>
                    )}
                  </TableCell>
                  <TableCell>
                    <span className="flex items-center gap-1.5">
                      <Store className="h-4 w-4 text-gray-400" />
                      {cart.store_name ?? '—'}
                    </span>
                  </TableCell>
                  <TableCell>
                    <span className="capitalize">{cart.status}</span>
                  </TableCell>
                  <TableCell>{itemCount}</TableCell>
                  <TableCell className="text-gray-600">
                    {formatDate(cart.updated_at)}
                  </TableCell>
                  <TableCell>
                    <div
                      onClick={(e: React.MouseEvent) => e.stopPropagation()}
                      role="presentation"
                      className="flex flex-wrap items-center gap-1"
                    >
                      <button
                        type="button"
                        onClick={(e) => {
                          e.stopPropagation();
                          if (!canResume) return;
                          const lockedWarning = cart.locked
                            ? `\n\nWARNING: This cart is LOCKED. Resuming takes it over anyway—the original cart is cancelled and items move to a new unlocked cart for you. Only continue if you intend to override that lock.\n`
                            : '';
                          const message =
                            `Resume cart ${cart.cart_number} under your account?${lockedWarning}\n` +
                            `All ${itemCount} line(s) will move to a new cart for you. ` +
                            `The original cart will be cancelled (it will disappear from this list). Barcodes stay on the sale; nothing is returned to inventory.`;
                          if (!window.confirm(message)) return;
                          resumeCartMutation.mutate(cart.id);
                        }}
                        disabled={
                          !canResume ||
                          isDiscardAllPending ||
                          (resumeCartMutation.isPending && resumeCartMutation.variables === cart.id) ||
                          (discardCartMutation.isPending && discardCartMutation.variables?.cartId === cart.id)
                        }
                        title={
                          !isSuper && !isAdmin
                            ? 'Only staff (Admin/Super) can resume another user’s cart'
                            : cart.created_by === user?.id
                              ? 'This cart is already yours'
                              : isInvoiceEditCart(cart)
                                ? 'Invoice-edit carts cannot be resumed from here'
                                : cart.locked
                                  ? 'Cart is locked—you will be warned before resuming'
                                  : 'Move all lines to a new cart for you; cancel the original'
                        }
                        className={`inline-flex items-center gap-1.5 rounded px-2 py-1.5 text-sm font-medium text-blue-700 hover:bg-blue-50 disabled:cursor-not-allowed disabled:opacity-50 ${
                          cart.locked ? 'ring-1 ring-amber-400/90 ring-offset-1' : ''
                        }`}
                      >
                        {resumeCartMutation.isPending && resumeCartMutation.variables === cart.id ? (
                          <Loader2 className="h-4 w-4 animate-spin" />
                        ) : (
                          <Play className="h-4 w-4" />
                        )}
                        Resume{cart.locked ? ' (locked)' : ''}
                      </button>
                      <button
                        type="button"
                        onClick={(e) => {
                          e.stopPropagation();
                          if (!canDiscard) return;
                          if (itemCount > 0) {
                            openOtpDiscard(cart, productIds);
                            return;
                          }
                          if (!window.confirm(`Discard cart ${cart.cart_number}?`)) return;
                          discardCartMutation.mutate({
                            cartId: cart.id,
                            productIds,
                          });
                        }}
                        disabled={!canDiscard || isDiscardAllPending || (discardCartMutation.isPending && discardCartMutation.variables?.cartId === cart.id)}
                        title={
                          isInvoiceEditCart(cart) && !canDiscardInvoiceEditCarts
                            ? 'Invoice-edit carts cannot be discarded here; finish or cancel from the invoice edit screen'
                            : isInvoiceEditCart(cart) && canDiscardInvoiceEditCarts
                              ? 'Admin/Super: discard invoice-edit cart (abandons in-progress invoice edit)'
                              : cart.locked
                                ? 'Unlock the cart before discarding'
                                : !isSuper && cart.created_by !== user?.id
                                  ? 'You can only discard your own carts'
                                  : 'Discard cart and return items to inventory'
                        }
                        className="inline-flex items-center gap-1.5 rounded px-2 py-1.5 text-sm font-medium text-red-700 hover:bg-red-50 disabled:cursor-not-allowed disabled:opacity-50"
                      >
                        {discardCartMutation.isPending && discardCartMutation.variables?.cartId === cart.id ? (
                          <Loader2 className="h-4 w-4 animate-spin" />
                        ) : (
                          <Trash2 className="h-4 w-4" />
                        )}
                        Discard
                      </button>
                    </div>
                  </TableCell>
                </TableRow>,
                isExpanded ? (
                  <TableRow key={`${cart.id}-items`}>
                    <TableCell colSpan={10} className="bg-gray-50/80 p-0">
                      <div className="border-t border-gray-200 px-6 py-4">
                        <div className="mb-2 flex items-center gap-2 text-sm font-medium text-gray-700">
                          <Package className="h-4 w-4" />
                          Items in cart
                          <span className="text-gray-500">
                            · Customer: {cart.customer_name?.trim() || 'NA'}
                          </span>
                        </div>
                        {itemCount === 0 ? (
                          <p className="text-sm text-gray-500">No items</p>
                        ) : (
                          <div className="overflow-x-auto rounded-lg border border-gray-200 bg-white">
                            <table className="min-w-full text-sm">
                              <thead>
                                <tr className="border-b border-gray-200 bg-gray-50">
                                  <th className="px-4 py-2 text-left font-medium text-gray-700">
                                    Product
                                  </th>
                                  <th className="px-4 py-2 text-left font-medium text-gray-700">
                                    Barcode
                                  </th>
                                  <th className="px-4 py-2 text-left font-medium text-gray-700">
                                    Scanned at
                                  </th>
                                  <th className="px-4 py-2 text-right font-medium text-gray-700">
                                    Qty
                                  </th>
                                  <th className="px-4 py-2 text-right font-medium text-gray-700">
                                    Unit price
                                  </th>
                                  <th className="px-4 py-2 text-right font-medium text-gray-700">
                                    Line
                                  </th>
                                </tr>
                              </thead>
                              <tbody>
                                {cart.items.map((item) => {
                                  const qty = parseFloat(item.quantity);
                                  const manual = parseFloat(String(item.manual_unit_price ?? ''));
                                  const fallback = parseFloat(item.unit_price);
                                  const unit = Number.isFinite(manual) && manual > 0 ? manual : fallback;
                                  const line = qty * unit;
                                  const scanSummary = getCartLineScanSummary(item);
                                  const visible = getVisibleBarcodes(item);
                                  return (
                                    <tr
                                      key={item.id}
                                      className="border-b border-gray-100 last:border-0"
                                    >
                                      <ProductName as="td" className="px-4 py-2"  name={item.product_name} />
                                      <td className="px-4 py-2 font-mono text-gray-600">
                                        {visible.length ? visible.join(', ') : '—'}
                                      </td>
                                      <td className="px-4 py-2 text-gray-600 text-xs whitespace-nowrap">
                                        {scanSummary.entries.length === 0 ? (
                                          '—'
                                        ) : scanSummary.entries.length === 1 ? (
                                          formatDate(scanSummary.entries[0].scanned_at!)
                                        ) : (
                                          <span title={scanSummary.entries.map((e) => `${e.barcode_display ?? '—'}: ${formatDate(e.scanned_at!)}`).join('\n')}>
                                            {scanSummary.latestTime ? formatDate(scanSummary.latestTime) : '—'}
                                            <span className="text-gray-400"> ({scanSummary.entries.length} scans)</span>
                                          </span>
                                        )}
                                      </td>
                                      <td className="px-4 py-2 text-right">
                                        {formatNumber(qty, 3)}
                                      </td>
                                      <td className="px-4 py-2 text-right">
                                        {formatNumber(unit, 2)}
                                      </td>
                                      <td className="px-4 py-2 text-right font-medium">
                                        {formatNumber(line, 2)}
                                      </td>
                                    </tr>
                                  );
                                })}
                              </tbody>
                            </table>
                          </div>
                        )}
                      </div>
                    </TableCell>
                  </TableRow>
                ) : null,
              ].filter(Boolean);
            })}
          </Table>
          </>
        )}
      </Card>

      {matchingReplacementCarts.length > 0 && (
        <Card className="mt-6">
          <div className="mb-4 flex items-center gap-2">
            <RefreshCw className="h-5 w-5 text-indigo-600" />
            <h2 className="text-base font-semibold text-gray-900">
              Replacement Carts ({matchingReplacementCarts.length})
            </h2>
          </div>
          <Table
            headers={[
              '',
              'Cart',
              'Customer',
              'User',
              'Locked',
              'Store',
              'Mode',
              'Items',
              'Updated',
              'Actions',
            ]}
          >
            {matchingReplacementCarts.flatMap((cart) => {
              const isExpanded = expandedReplacementCartId === cart.id;
              const itemCount = cart.items?.length ?? 0;
              const storeNames = Array.from(
                new Set(
                  (cart.items ?? [])
                    .map((it) => it.store_name)
                    .filter((s): s is string => Boolean(s && s.trim()))
                )
              );
              const storeDisplay = storeNames.length > 0 ? storeNames.join(', ') : '—';
              const canDiscard =
                !cart.locked &&
                user != null &&
                (cart.created_by === user.id || isSuper || isAdminGroup);
              return [
                <TableRow
                  key={`rc-${cart.id}`}
                  onClick={() => setExpandedReplacementCartId(isExpanded ? null : cart.id)}
                  className="cursor-pointer"
                >
                  <TableCell>
                    {isExpanded ? (
                      <ChevronDown className="h-4 w-4 text-gray-500" />
                    ) : (
                      <ChevronRight className="h-4 w-4 text-gray-500" />
                    )}
                  </TableCell>
                  <TableCell className="font-mono font-medium">
                    <span className="flex items-center gap-2" title={cart.cart_number}>
                      {shortCartNumber(cart.cart_number)}
                      <span className="inline-flex items-center rounded-full bg-indigo-100 px-2 py-0.5 text-xs font-medium text-indigo-800">
                        Replacement
                      </span>
                    </span>
                  </TableCell>
                  <TableCell>{cart.customer_name?.trim() || 'NA'}</TableCell>
                  <TableCell>
                    <span className="flex items-center gap-1.5">
                      <User className="h-4 w-4 text-gray-400" />
                      {cart.created_by_username ?? '—'}
                    </span>
                  </TableCell>
                  <TableCell>
                    {cart.locked ? (
                      <span className="inline-flex items-center gap-1 rounded-full bg-amber-100 px-2 py-0.5 text-xs font-medium text-amber-800">
                        <Lock className="h-3 w-3" />
                        Locked
                      </span>
                    ) : (
                      <span className="text-gray-400">—</span>
                    )}
                  </TableCell>
                  <TableCell>
                    <span className="flex items-center gap-1.5">
                      <Store className="h-4 w-4 text-gray-400" />
                      {storeDisplay}
                    </span>
                  </TableCell>
                  <TableCell>
                    <span className="capitalize">{cart.mode || '—'}</span>
                  </TableCell>
                  <TableCell>{itemCount}</TableCell>
                  <TableCell className="text-gray-600">
                    {formatDate(cart.updated_at)}
                  </TableCell>
                  <TableCell>
                    <div
                      onClick={(e: React.MouseEvent) => e.stopPropagation()}
                      role="presentation"
                      className="flex flex-wrap items-center gap-1"
                    >
                      <button
                        type="button"
                        onClick={(e) => {
                          e.stopPropagation();
                          if (!canDiscard) return;
                          if (
                            !window.confirm(
                              `Discard replacement cart ${cart.cart_number}? Locked barcodes will be released back to sold.`
                            )
                          ) {
                            return;
                          }
                          discardReplacementCartMutation.mutate(cart.id);
                        }}
                        disabled={
                          !canDiscard ||
                          (discardReplacementCartMutation.isPending &&
                            discardReplacementCartMutation.variables === cart.id)
                        }
                        title={
                          cart.locked
                            ? 'Unlock the replacement cart before discarding'
                            : !isSuper && !isAdminGroup && cart.created_by !== user?.id
                              ? 'You can only discard your own replacement carts'
                              : 'Discard replacement cart and release locked barcodes'
                        }
                        className="inline-flex items-center gap-1.5 rounded px-2 py-1.5 text-sm font-medium text-red-700 hover:bg-red-50 disabled:cursor-not-allowed disabled:opacity-50"
                      >
                        {discardReplacementCartMutation.isPending &&
                        discardReplacementCartMutation.variables === cart.id ? (
                          <Loader2 className="h-4 w-4 animate-spin" />
                        ) : (
                          <Trash2 className="h-4 w-4" />
                        )}
                        Discard
                      </button>
                    </div>
                  </TableCell>
                </TableRow>,
                isExpanded ? (
                  <TableRow key={`rc-${cart.id}-items`}>
                    <TableCell colSpan={10} className="bg-gray-50/80 p-0">
                      <div className="border-t border-gray-200 px-6 py-4">
                        <div className="mb-2 flex items-center gap-2 text-sm font-medium text-gray-700">
                          <Package className="h-4 w-4" />
                          Items in replacement cart
                          <span className="text-gray-500">
                            · Customer: {cart.customer_name?.trim() || 'NA'}
                          </span>
                        </div>
                        {itemCount === 0 ? (
                          <p className="text-sm text-gray-500">No items</p>
                        ) : (
                          <div className="overflow-x-auto rounded-lg border border-gray-200 bg-white">
                            <table className="min-w-full text-sm">
                              <thead>
                                <tr className="border-b border-gray-200 bg-gray-50">
                                  <th className="px-4 py-2 text-left font-medium text-gray-700">
                                    Product
                                  </th>
                                  <th className="px-4 py-2 text-left font-medium text-gray-700">
                                    Barcode
                                  </th>
                                  <th className="px-4 py-2 text-left font-medium text-gray-700">
                                    Original Invoice
                                  </th>
                                  <th className="px-4 py-2 text-left font-medium text-gray-700">
                                    Return Tag
                                  </th>
                                  <th className="px-4 py-2 text-right font-medium text-gray-700">
                                    Sold Price
                                  </th>
                                  <th className="px-4 py-2 text-right font-medium text-gray-700">
                                    Accepted Price
                                  </th>
                                </tr>
                              </thead>
                              <tbody>
                                {cart.items.map((item) => {
                                  const barcodeDisplay =
                                    item.barcode_short ||
                                    item.barcode_full ||
                                    item.sold_barcode_value ||
                                    item.lookup_input ||
                                    '—';
                                  const soldPrice = parseFloat(item.sold_unit_price || '0');
                                  const acceptedPrice = parseFloat(item.accepted_return_price || '');
                                  return (
                                    <tr
                                      key={item.id}
                                      className="border-b border-gray-100 last:border-0"
                                    >
                                      <ProductName
                                        as="td"
                                        className="px-4 py-2"
                                        name={item.product_name || '—'}
                                      />
                                      <td className="px-4 py-2 font-mono text-gray-600">
                                        {barcodeDisplay}
                                      </td>
                                      <td className="px-4 py-2 font-mono text-gray-600">
                                        {item.original_invoice_number || '—'}
                                      </td>
                                      <td className="px-4 py-2 capitalize text-gray-600">
                                        {item.return_tag || '—'}
                                      </td>
                                      <td className="px-4 py-2 text-right">
                                        {Number.isFinite(soldPrice) ? formatNumber(soldPrice, 2) : '—'}
                                      </td>
                                      <td className="px-4 py-2 text-right font-medium">
                                        {Number.isFinite(acceptedPrice)
                                          ? formatNumber(acceptedPrice, 2)
                                          : '—'}
                                      </td>
                                    </tr>
                                  );
                                })}
                              </tbody>
                            </table>
                          </div>
                        )}
                      </div>
                    </TableCell>
                  </TableRow>
                ) : null,
              ].filter(Boolean);
            })}
          </Table>
        </Card>
      )}

      <Modal
        isOpen={!!otpTarget}
        onClose={() => {
          if (!discardCartMutation.isPending) {
            setOtpTarget(null);
            setOtpCode('');
            setOtpError('');
          }
        }}
        title="OTP required to delete cart"
        size="sm"
      >
        <div className="space-y-4">
          <div className="rounded-lg border border-amber-200 bg-amber-50 p-3 text-sm text-amber-900 space-y-1">
            <p className="font-semibold">Cart: {otpTarget?.cartNumber}</p>
            <p className="text-xs font-medium">
              Items: {otpTarget?.itemCount ?? 0} · Barcodes: {otpTarget?.barcodeCount ?? 0}
            </p>
            <p className="text-xs text-amber-800">
              {otpSending
                ? `Sending OTP to ${otpMaskedPhone} on WhatsApp…`
                : `Enter the 6-digit OTP sent to ${otpMaskedPhone} on WhatsApp.`}
            </p>
          </div>
          <input
            type="text"
            inputMode="numeric"
            maxLength={6}
            value={otpCode}
            onChange={(e) => setOtpCode(e.target.value.replace(/\D/g, '').slice(0, 6))}
            placeholder="Enter 6-digit OTP"
            className="w-full rounded-lg border border-gray-300 px-3 py-2 text-center text-lg font-mono tracking-widest focus:border-red-500 focus:outline-none"
          />
          {otpError && <p className="text-xs font-medium text-red-600">{otpError}</p>}
          <div className="flex justify-end gap-2">
            <Button
              variant="outline"
              onClick={() => {
                setOtpTarget(null);
                setOtpCode('');
                setOtpError('');
              }}
              disabled={discardCartMutation.isPending}
            >
              Cancel
            </Button>
            <Button
              variant="primary"
              disabled={discardCartMutation.isPending || otpCode.trim().length < 6}
              className="bg-red-600 hover:bg-red-700 border-red-600"
              onClick={async () => {
                if (!otpTarget) return;
                setOtpError('');
                try {
                  await discardCartMutation.mutateAsync({
                    cartId: otpTarget.cartId,
                    productIds: otpTarget.productIds,
                    otp: otpCode.trim(),
                  });
                  setOtpTarget(null);
                  setOtpCode('');
                } catch (err: any) {
                  setOtpError(err?.response?.data?.error || err?.response?.data?.detail || 'Invalid OTP.');
                }
              }}
            >
              {discardCartMutation.isPending ? 'Verifying…' : 'Verify & Delete'}
            </Button>
          </div>
        </div>
      </Modal>
    </div>
  );
}
