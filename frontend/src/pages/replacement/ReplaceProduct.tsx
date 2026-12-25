import { useState, useRef, useEffect } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useNavigate } from 'react-router-dom';
import { posApi, productsApi } from '../../lib/api';
import {
  clearReplacementDraft,
  loadReplacementDraft,
  saveReplacementDraft,
} from '../../lib/replacementDraftStorage';
import { formatAppDate, formatNumber } from '../../lib/utils';
import ProductName from '../../components/ProductName';
import Button from '../../components/ui/Button';
import Input from '../../components/ui/Input';
import BarcodeScanner from '../../components/BarcodeScanner';
import Card from '../../components/ui/Card';
import ToastContainer from '../../components/ui/Toast';
import type { Toast } from '../../components/ui/Toast';
import { Search, Camera, AlertTriangle, Package, Plus, Minus, FileText, ArrowLeft, Barcode, Trash2 } from 'lucide-react';
import { invoiceLineSticker } from '../../lib/invoiceLineSticker';
import { looksLikeBarcode } from '../../lib/scanningQueue';

interface InvoiceItem {
  id: number;
  product: number;
  product_name: string;
  product_sku: string;
  product_track_inventory: boolean;
  quantity: string;
  available_quantity: number;
  unit_price: string;
  manual_unit_price?: string | null;
  purchase_price?: string | number | null;
  product_purchase_price?: string | number | null;
  product_purchase_date?: string | null;
  line_total: string;
  barcode_id?: number;
  barcode_value?: string;
  barcode_full?: string;
  sold_barcode_value?: string;
  source_invoice_id?: number;
  source_invoice_number?: string;
  source_invoice_date?: string;
  source_store?: number;
  source_customer?: number | null;
  source_customer_name?: string;
}

interface Invoice {
  id: number;
  invoice_number: string;
  customer?: number | null;
  customer_name?: string;
  store_name?: string;
  created_at: string;
  items: InvoiceItem[];
  total: string;
  store?: number;
}

interface ReplacementItem {
  item_id: number;
  new_product_id: number | null;
  new_product_name: string;
  selected_short_code?: string | null;
  reserved_barcode_id?: number | null;
  reserved_restore_tag?: 'new' | 'returned';
  quantity: number;
  new_unit_price?: number | null;
  manual_unit_price?: number | null;
  /** Purchase/cost for the scanned new piece (read-only in UI; from barcode/product API) */
  reference_purchase_cost?: number | null;
  scanned_barcode?: string | null; // Exact barcode scanned or searched for the new piece
  return_tag?: 'returned' | 'defective' | 'unknown';
}

const pickAutoReplacementPrice = (product: any): number | null => {
  // Never auto-fill purchase/cost price as the customer charge price; let the caller fall back to old sold price.
  const candidates = [product?.selling_price, product?.unit_price]
    .map((value) => Number(value))
    .filter((value) => Number.isFinite(value) && value > 0);
  return candidates.length > 0 ? candidates[0] : null;
};

const REPLACE_PRODUCT_DRAFT_KEY = 'replace_product_draft_v1';

type ReplaceProductDraft = {
  invoice?: Invoice | null;
  replacements?: Record<number, ReplacementItem>;
  replacementDate?: string;
};

export default function ReplaceProduct() {
  const navigate = useNavigate();
  const initialDraft = loadReplacementDraft<ReplaceProductDraft>(REPLACE_PRODUCT_DRAFT_KEY);
  const [searchValue, setSearchValue] = useState('');
  const [invoice, setInvoice] = useState<Invoice | null>(() => initialDraft?.invoice ?? null);
  const [searchError, setSearchError] = useState<string | null>(null);
  const [showScanner, setShowScanner] = useState(false);
  const [toasts, setToasts] = useState<Toast[]>([]);
  const [showInvoiceDropdown, setShowInvoiceDropdown] = useState(false);
  const [replacements, setReplacements] = useState<Record<number, ReplacementItem>>(
    () => (initialDraft?.replacements && typeof initialDraft.replacements === 'object' ? initialDraft.replacements : {})
  );
  const [productSearch, setProductSearch] = useState<Record<number, string>>({});
  const [showProductDropdown, setShowProductDropdown] = useState<Record<number, boolean>>({});
  const [debouncedProductSearches, setDebouncedProductSearches] = useState<Record<number, string>>({});
  const [showProductScanner, setShowProductScanner] = useState<Record<number, boolean>>({});
  const [productSearchSelectedIndex, setProductSearchSelectedIndex] = useState<Record<number, number>>({});
  const [strictBarcodeMode, setStrictBarcodeMode] = useState(true); // Default to strict mode like POS
  const [replacementDate, setReplacementDate] = useState<string>(
    () => initialDraft?.replacementDate || new Date().toISOString().slice(0, 10)
  );
  const [extraSettlementMode, setExtraSettlementMode] = useState<'' | 'cash' | 'upi' | 'credit'>('');
  const searchInputRef = useRef<HTMLInputElement>(null);
  const queryClient = useQueryClient();
  const withInvoiceContext = (items: InvoiceItem[], sourceInvoice: Invoice): InvoiceItem[] =>
    items.map((item) => ({
      ...item,
      source_invoice_id: sourceInvoice.id,
      source_invoice_number: sourceInvoice.invoice_number,
      source_invoice_date: sourceInvoice.created_at,
      source_store: sourceInvoice.store,
      source_customer: sourceInvoice.customer ?? null,
      source_customer_name: sourceInvoice.customer_name,
    }));

  // Persist draft across page refreshes / network errors
  useEffect(() => {
    if (!invoice && Object.keys(replacements).length === 0) {
      clearReplacementDraft(REPLACE_PRODUCT_DRAFT_KEY);
      return;
    }
    saveReplacementDraft<ReplaceProductDraft>(REPLACE_PRODUCT_DRAFT_KEY, {
      invoice,
      replacements,
      replacementDate,
    });
  }, [invoice, replacements, replacementDate]);

  // Debounce product searches
  useEffect(() => {
    const timers: Record<number, ReturnType<typeof setTimeout>> = {};
    Object.entries(productSearch).forEach(([itemId, value]) => {
      if (timers[parseInt(itemId)]) {
        clearTimeout(timers[parseInt(itemId)]);
      }
      timers[parseInt(itemId)] = setTimeout(() => {
        setDebouncedProductSearches(prev => ({ ...prev, [itemId]: value }));
      }, 300);
    });
    return () => {
      Object.values(timers).forEach(timer => clearTimeout(timer));
    };
  }, [productSearch]);

  // Toast helper function
  const showToast = (message: string, type: 'success' | 'error' | 'info' = 'success') => {
    const id = Math.random().toString(36).substring(7);
    setToasts((prev) => [...prev, { id, message, type }]);
  };

  const removeToast = (id: string) => {
    setToasts((prev) => prev.filter((t) => t.id !== id));
  };

  const releaseReservedBarcode = async (replacement?: ReplacementItem) => {
    if (!replacement?.reserved_barcode_id) return;
    try {
      await posApi.replacement.reserveBarcode({
        barcode_id: replacement.reserved_barcode_id,
        action: 'release',
        restore_tag: replacement.reserved_restore_tag || 'new',
      });
    } catch (_error) {
      // Ignore release failures here; backend tag checks still protect final processing.
    }
  };

  const releaseAllReservedBarcodes = async () => {
    const releaseJobs = Object.values(replacements)
      .filter((replacement) => replacement.reserved_barcode_id)
      .map((replacement) => releaseReservedBarcode(replacement));
    if (releaseJobs.length > 0) {
      await Promise.allSettled(releaseJobs);
    }
  };

  useEffect(() => {
    return () => {
      // Best-effort cleanup when user leaves this screen.
      void releaseAllReservedBarcodes();
    };
  }, [replacements]);

  // Search invoices by partial invoice number
  const searchInvoicesQuery = useQuery({
    queryKey: ['search-invoices', searchValue],
    queryFn: async () => {
      if (!searchValue.trim() || searchValue.trim().length < 2) return { invoices: [] };
      try {
        const response = await posApi.replacement.searchInvoices(searchValue.trim());
        return response.data;
      } catch (error) {
        return { invoices: [] };
      }
    },
    enabled: searchValue.trim().length >= 2,
    retry: false,
  });

  const applyInvoiceResult = (foundInvoice: Invoice, searchBarcode: string) => {
    const contextualItems = withInvoiceContext(foundInvoice.items, foundInvoice);
    setInvoice({ ...foundInvoice, items: contextualItems });
    setSearchError(null);
    setSearchValue('');
    const initialReplacements: Record<number, ReplacementItem> = {};
    const initialProductSearch: Record<number, string> = {};
    const searchUpper = searchBarcode.toUpperCase();

    contextualItems.forEach((item: InvoiceItem) => {
      const itemBarcode = item.barcode_value?.toUpperCase() || '';
      const itemBarcodeFull = item.barcode_full?.toUpperCase() || '';
      const itemSnap = item.sold_barcode_value?.toUpperCase() || '';
      if (
        itemBarcode === searchUpper ||
        itemBarcodeFull === searchUpper ||
        itemSnap === searchUpper
      ) {
        initialReplacements[item.id] = {
          item_id: item.id,
          new_product_id: null,
          new_product_name: '',
          quantity: Math.min(1, item.available_quantity),
        };
      }
    });

    setReplacements(initialReplacements);
    setProductSearch(initialProductSearch);
  };

  // Find invoice by barcode/SKU or invoice number (no side effects)
  const findInvoiceQuery = useQuery({
    queryKey: ['find-invoice', searchValue],
    queryFn: async () => {
      if (!searchValue.trim()) return null;
      try {
        const isInvoiceNumber = /^[A-Z0-9-]+$/i.test(searchValue.trim()) && searchValue.trim().length >= 3;

        const response = await posApi.replacement.findInvoiceByBarcode({
          barcode: isInvoiceNumber ? undefined : searchValue.trim(),
          sku: isInvoiceNumber ? undefined : searchValue.trim(),
          invoice_number: isInvoiceNumber ? searchValue.trim() : undefined,
        });
        if (response.data?.invoice) {
          return response.data;
        }
        return null;
      } catch (error: any) {
        const status = error?.response?.status;
        const serverMsg = error?.response?.data?.message || error?.response?.data?.error;
        const errorMsg = status === 404 || serverMsg?.toLowerCase().includes('no invoice')
          ? 'Barcode not sold or not in this invoice'
          : serverMsg || 'Failed to find invoice';
        setSearchError(errorMsg);
        setSearchValue('');
        return null;
      }
    },
    enabled: false,
    retry: false,
  });

  // Product search - use a single query that updates based on active search
  const [activeProductSearchItemId, setActiveProductSearchItemId] = useState<number | null>(null);
  const activeSearchTerm = activeProductSearchItemId ? debouncedProductSearches[activeProductSearchItemId] : '';
  const trimmedActiveSearch = activeSearchTerm?.trim() || '';

  // Barcode check query for replacement product search
  const barcodeCheckQuery = useQuery({
    queryKey: ['barcode-check-replacement', activeProductSearchItemId, trimmedActiveSearch],
    queryFn: async () => {
      if (!trimmedActiveSearch || trimmedActiveSearch.length < 3) return null;
      if (!looksLikeBarcode(trimmedActiveSearch)) return null;

      try {
        const response = await productsApi.byBarcode(trimmedActiveSearch, strictBarcodeMode);
        if (response.data) {
          return { product: response.data, isUnavailable: !response.data.barcode_available };
        }
      } catch (error) {
        return null;
      }
      return null;
    },
    enabled: Boolean(trimmedActiveSearch.length >= 3 && looksLikeBarcode(trimmedActiveSearch) && activeProductSearchItemId !== null),
    retry: false,
  });

  const productSearchQuery = useQuery({
    queryKey: ['products-replacement', activeProductSearchItemId, activeSearchTerm],
    queryFn: async () => {
      if (!activeSearchTerm || activeSearchTerm.trim().length < 1) return { results: [] };
      try {
        const response = await productsApi.list({ search: activeSearchTerm.trim(), tag: 'new' }); // Only show available inventory
        return response.data;
      } catch (error) {
        return { results: [] };
      }
    },
    enabled: Boolean(activeSearchTerm && activeSearchTerm.trim().length >= 1 && activeProductSearchItemId !== null && !strictBarcodeMode && !(looksLikeBarcode(trimmedActiveSearch) && barcodeCheckQuery.data?.product && !barcodeCheckQuery.data?.isUnavailable)),
    retry: false,
  });

  // Process replacement mutation
  const processReplacementMutation = useMutation({
    mutationFn: async (data: {
      invoiceIds: number[];
      replacements: Array<{
        invoice_item_id: number;
        new_product_id: number;
        store_id?: number;
        new_unit_price?: number;
        manual_unit_price?: number;
        scanned_barcode?: string;
        scanned_original_barcode?: string;
        return_tag?: string;
        replacement_date?: string;
        extra_settlement_mode?: 'cash' | 'upi' | 'credit';
      }>;
    }) => {
      const results = [];
      for (const replacement of data.replacements) {
        console.log('Calling API with:', replacement);
        const result = await posApi.replacement.replace({
          invoice_item_id: replacement.invoice_item_id,
          new_product_id: replacement.new_product_id,
          store_id: replacement.store_id,
          new_unit_price: replacement.new_unit_price,
          manual_unit_price: replacement.manual_unit_price,
          scanned_barcode: replacement.scanned_barcode,
          scanned_original_barcode: replacement.scanned_original_barcode,
          return_tag: replacement.return_tag,
          replacement_date: replacement.replacement_date,
          extra_settlement_mode: replacement.extra_settlement_mode,
        });
        results.push(result.data);
      }
      return { results, invoiceIds: data.invoiceIds };
    },
    onSuccess: (data) => {
      clearReplacementDraft(REPLACE_PRODUCT_DRAFT_KEY);
      queryClient.invalidateQueries({ queryKey: ['products'] });
      queryClient.invalidateQueries({ queryKey: ['invoices'] });
      queryClient.invalidateQueries({ queryKey: ['cart'] });
      showToast('Product replacement processed successfully', 'success');
      if (data.invoiceIds.length === 1) {
        navigate(`/invoices/${data.invoiceIds[0]}`);
      } else {
        setInvoice(null);
        setReplacements({});
        setProductSearch({});
      }
    },
    onError: (error: any) => {
      const errorMsg = error?.response?.data?.error || error?.response?.data?.message || 'Failed to process replacement';
      showToast(errorMsg, 'error');
    },
  });

  const handleSearch = async () => {
    if (!searchValue.trim()) {
      setSearchError('Please enter a barcode / short code, SKU, or invoice number');
      return;
    }
    setShowInvoiceDropdown(false);
    const { data } = await findInvoiceQuery.refetch();
    if (!data?.invoice) return;

    const foundInvoice = data.invoice as Invoice;
    const matchingItems = withInvoiceContext(foundInvoice.items as InvoiceItem[], foundInvoice);

    if (invoice) {
      setInvoice((prev) => {
        if (!prev) return prev;
        const existingIds = new Set(prev.items.map((i) => i.id));
        const newItems = matchingItems.filter((item) => !existingIds.has(item.id));
        return { ...prev, items: newItems.length > 0 ? [...prev.items, ...newItems] : prev.items };
      });
      setReplacements((prev) => {
        const next = { ...prev };
        for (const item of matchingItems) {
          if (!next[item.id]) {
            next[item.id] = {
              item_id: item.id,
              new_product_id: null,
              new_product_name: '',
              quantity: Math.min(1, item.available_quantity),
            };
          }
        }
        return next;
      });
      setSearchError(null);
      setSearchValue('');
      showToast(
        foundInvoice.id === invoice.id
          ? `Added ${matchingItems.length} item(s) to replacement list`
          : `Added ${matchingItems.length} item(s) (${foundInvoice.customer_name || 'N/A'} · ${foundInvoice.invoice_number})`,
        'success'
      );
      return;
    }

    applyInvoiceResult(foundInvoice, searchValue.trim());
    showToast(`Customer ${foundInvoice.customer_name || 'N/A'} loaded. Scan more items or process replacement.`, 'success');
  };

  const handleInvoiceSelect = async (selectedInvoice: Invoice) => {
    await releaseAllReservedBarcodes();
    const contextualItems = withInvoiceContext(selectedInvoice.items, selectedInvoice);
    setShowInvoiceDropdown(false);
    setInvoice({ ...selectedInvoice, items: contextualItems });
    setSearchError(null);
    setSearchValue('');
    setReplacements({});
    setProductSearch({});
  };

  const handleBarcodeScan = async (barcode: string) => {
    if (!barcode.trim()) return;

    try {
      const isInvoiceNumber = /^[A-Z0-9-]+$/i.test(barcode.trim()) && barcode.trim().length >= 3;
      const response = await posApi.replacement.findInvoiceByBarcode({
        barcode: isInvoiceNumber ? undefined : barcode.trim(),
        sku: isInvoiceNumber ? undefined : barcode.trim(),
        invoice_number: isInvoiceNumber ? barcode.trim() : undefined,
      });

      const data = response.data;
      if (!data?.invoice) return;

      const foundInvoice = data.invoice as Invoice;
      const matchingItems = withInvoiceContext(foundInvoice.items as InvoiceItem[], foundInvoice);

      if (invoice) {
        setInvoice((prev) => {
          if (!prev) return prev;
          const existingIds = new Set(prev.items.map((i) => i.id));
          const newItems = matchingItems.filter((item) => !existingIds.has(item.id));
          return { ...prev, items: newItems.length > 0 ? [...prev.items, ...newItems] : prev.items };
        });
        setReplacements((prev) => {
          const next = { ...prev };
          for (const item of matchingItems) {
            if (!next[item.id]) {
              next[item.id] = {
                item_id: item.id,
                new_product_id: null,
                new_product_name: '',
                quantity: Math.min(1, item.available_quantity),
              };
            }
          }
          return next;
        });
        showToast(
          foundInvoice.id === invoice.id
            ? `Added ${matchingItems.length} item(s) to replacement list`
            : `Added ${matchingItems.length} item(s) (${foundInvoice.customer_name || 'N/A'} · ${foundInvoice.invoice_number})`,
          'success'
        );
        setSearchValue('');
        return;
      }

      setInvoice({ ...foundInvoice, items: matchingItems });
      setSearchError(null);
      setSearchValue('');
      const initialReplacements: Record<number, ReplacementItem> = {};
      matchingItems.forEach((item: InvoiceItem) => {
        initialReplacements[item.id] = {
          item_id: item.id,
          new_product_id: null,
          new_product_name: '',
          quantity: Math.min(1, item.available_quantity),
        };
      });
      setReplacements(initialReplacements);
      setProductSearch({});
      showToast(`Customer ${foundInvoice.customer_name || 'N/A'} loaded. Scan more items or process replacement.`, 'success');
    } catch (error: any) {
      const status = error?.response?.status;
      const serverMsg = error?.response?.data?.message || error?.response?.data?.error;
      const message = status === 404 || serverMsg?.toLowerCase().includes('no invoice')
        ? 'Barcode not sold or not in this invoice'
        : serverMsg || 'Barcode not sold or not in this invoice';
      showToast(message, 'error');
      setSearchValue('');
    }
  };

  const handleItemToggle = (itemId: number) => {
    const existingReplacement = replacements[itemId];
    if (existingReplacement) {
      void releaseReservedBarcode(existingReplacement);
    }

    setReplacements(prev => {
      if (prev[itemId]) {
        const newReplacements = { ...prev };
        delete newReplacements[itemId];
        return newReplacements;
      } else {
        return {
          ...prev,
          [itemId]: {
            item_id: itemId,
            new_product_id: null,
            new_product_name: '',
            quantity: 1,
          }
        };
      }
    });
  };

  const handleQuantityChange = (itemId: number, value: string, maxQuantity: number) => {
    if (value === '' || /^\d+$/.test(value)) {
      const intValue = value === '' ? 0 : parseInt(value);
      const clampedValue = Math.max(1, Math.min(intValue, maxQuantity));
      setReplacements(prev => ({
        ...prev,
        [itemId]: {
          ...prev[itemId],
          quantity: clampedValue,
        }
      }));
    }
  };

  const handleProductSelect = async (itemId: number, product: any, searchedValue?: string) => {
    // Auto charge for new line: only accept positive catalog prices; otherwise fallback later to old sale.
    const productPrice = pickAutoReplacementPrice(product);
    const purchaseCost =
      product.purchase_price != null && product.purchase_price !== ''
        ? Number(product.purchase_price)
        : null;

    // Get the barcode to use for replacement
    // Priority: searchedValue (what user typed) > matched_barcode (from API) > product.barcode
    // We want the EXACT barcode the user searched for, not what the API matched
    const barcodeToUse = searchedValue || product.matched_barcode || product.barcode || null;
    const normalizedSelectedCode = (barcodeToUse || '').trim().toUpperCase();

    if (normalizedSelectedCode) {
      const alreadyUsed = Object.entries(replacements).some(([existingItemId, existingReplacement]) => {
        if (Number(existingItemId) === itemId) return false;
        const existingCode = (existingReplacement.scanned_barcode || '').trim().toUpperCase();
        return Boolean(existingReplacement.new_product_id) && existingCode === normalizedSelectedCode;
      });

      if (alreadyUsed) {
        showToast(
          `Barcode/short code ${barcodeToUse} is already selected for another item. Please scan a different piece.`,
          'error'
        );
        return;
      }
    }

    const barcodeIdToReserve = product.barcode_id;
    if (!barcodeIdToReserve) {
      showToast('Could not reserve this barcode. Please scan/select a specific available barcode.', 'error');
      return;
    }

    const existingReplacement = replacements[itemId];
    let reserveResponse: any = null;

    if (existingReplacement?.reserved_barcode_id && existingReplacement.reserved_barcode_id !== barcodeIdToReserve) {
      await releaseReservedBarcode(existingReplacement);
    }

    if (existingReplacement?.reserved_barcode_id !== barcodeIdToReserve) {
      try {
        reserveResponse = await posApi.replacement.reserveBarcode({
          barcode_id: barcodeIdToReserve,
          action: 'reserve',
        });
      } catch (error: any) {
        const errorMsg = error?.response?.data?.error || 'Failed to reserve barcode for replacement';
        showToast(errorMsg, 'error');
        return;
      }
    }

    const restoreTag = (reserveResponse?.data?.previous_tag || product.barcode_tag || 'new') as 'new' | 'returned';

    console.log('handleProductSelect:', { itemId, searchedValue, matched_barcode: product.matched_barcode, barcodeToUse });

    setReplacements(prev => ({
      ...prev,
      [itemId]: {
        ...prev[itemId],
        new_product_id: product.id,
        new_product_name: product.name,
        selected_short_code: product.matched_barcode || searchedValue || null,
        reserved_barcode_id: barcodeIdToReserve,
        reserved_restore_tag: restoreTag === 'returned' ? 'returned' : 'new',
        new_unit_price: productPrice,
        manual_unit_price: null, // Effective charge uses new_unit_price until user edits
        reference_purchase_cost: purchaseCost,
        scanned_barcode: barcodeToUse, // Store the exact barcode that was searched
      }
    }));
    setProductSearch(prev => ({ ...prev, [itemId]: product.name }));
    setShowProductDropdown(prev => ({ ...prev, [itemId]: false }));
  };

  const handlePriceChange = (itemId: number, value: string) => {
    // Allow empty string, 0, or positive numbers
    if (value === '' || value === null || value === undefined) {
      // Clear manual price, use default from product
      setReplacements(prev => ({
        ...prev,
        [itemId]: {
          ...prev[itemId],
          manual_unit_price: undefined, // Will use new_unit_price
        }
      }));
    } else {
      // Only parse if there's actual content
      const trimmedValue = value.trim();
      if (trimmedValue === '' || trimmedValue === '-') {
        // Allow empty or just minus sign while typing
        setReplacements(prev => ({
          ...prev,
          [itemId]: {
            ...prev[itemId],
            manual_unit_price: undefined,
          }
        }));
      } else {
        const priceValue = parseFloat(trimmedValue);
        if (!isNaN(priceValue) && priceValue >= 0) {
          setReplacements(prev => ({
            ...prev,
            [itemId]: {
              ...prev[itemId],
              manual_unit_price: priceValue,
            }
          }));
        }
      }
    }
  };

  const handleReturnTagChange = (itemId: number, tag: 'returned' | 'defective' | 'unknown') => {
    setReplacements(prev => ({
      ...prev,
      [itemId]: {
        ...prev[itemId],
        return_tag: tag,
      }
    }));
  };

  const handleProductSearchChange = (itemId: number, value: string) => {
    setProductSearch(prev => ({ ...prev, [itemId]: value }));
    setShowProductDropdown(prev => ({ ...prev, [itemId]: value.trim().length > 0 }));
    setActiveProductSearchItemId(itemId);
    setProductSearchSelectedIndex(prev => ({ ...prev, [itemId]: -1 }));
  };

  const handleProductSearchKeyDown = async (itemId: number, e: React.KeyboardEvent<HTMLInputElement>) => {
    const products = getProductsForItem(itemId);
    const searchValue = productSearch[itemId] || '';

    if (e.key === 'Enter') {
      e.preventDefault();
      if (productSearchSelectedIndex[itemId] >= 0 && products.length > 0) {
        const product = products[productSearchSelectedIndex[itemId]];
        if (product) {
          await handleProductSelect(itemId, product);
          return;
        }
      }

      // If barcode check found a product, select it
      if (barcodeCheckQuery.data?.product && !barcodeCheckQuery.data.isUnavailable && activeProductSearchItemId === itemId) {
        await handleProductSelect(itemId, barcodeCheckQuery.data.product, searchValue.trim());
        return;
      }

      // Try barcode lookup
      if (searchValue.trim().length >= 3 && looksLikeBarcode(searchValue.trim())) {
        try {
          const barcodeCheck = await productsApi.byBarcode(searchValue.trim(), strictBarcodeMode);
          if (barcodeCheck.data && barcodeCheck.data.barcode_available) {
            await handleProductSelect(itemId, barcodeCheck.data, searchValue.trim());
            setProductSearch(prev => ({ ...prev, [itemId]: '' }));
            return;
          }
        } catch (error) {
          // Barcode not found, continue with normal search
        }
      }
    } else if (e.key === 'ArrowDown') {
      e.preventDefault();
      if (products.length > 0) {
        setProductSearchSelectedIndex(prev => ({ ...prev, [itemId]: 0 }));
      }
    } else if (e.key === 'ArrowUp') {
      e.preventDefault();
      const currentIndex = productSearchSelectedIndex[itemId] || -1;
      if (currentIndex > 0) {
        setProductSearchSelectedIndex(prev => ({ ...prev, [itemId]: currentIndex - 1 }));
      }
    } else if (e.key === 'Escape') {
      setShowProductDropdown(prev => ({ ...prev, [itemId]: false }));
    }
  };

  const handleProcessReplacement = () => {
    if (!invoice) return;

    console.log('=== handleProcessReplacement START ===');
    console.log('All replacements:', replacements);

    const replacementsToProcess: Array<{
      invoice_item_id: number;
      new_product_id: number;
      store_id?: number;
      new_unit_price?: number;
      manual_unit_price?: number;
      scanned_barcode?: string;
      scanned_original_barcode?: string;
      return_tag?: string;
    }> = [];
    const involvedInvoiceIds = new Set<number>();

    Object.values(replacements).forEach(replacement => {
      console.log('Processing replacement:', replacement);

      if (replacement.new_product_id && replacement.quantity > 0) {
        const sourceItem = invoice.items.find((item) => item.id === replacement.item_id);
        if (!sourceItem) {
          return;
        }
        if (sourceItem.source_invoice_id) {
          involvedInvoiceIds.add(sourceItem.source_invoice_id);
        }
        const replacementData: any = {
          invoice_item_id: replacement.item_id,
          new_product_id: replacement.new_product_id,
          store_id: sourceItem.source_store ?? invoice.store,
          return_tag: replacement.return_tag,
          replacement_date: replacementDate,
          extra_settlement_mode: extraSettlementMode || undefined,
        };

        // Include the scanned barcode if available
        if (replacement.scanned_barcode) {
          replacementData.scanned_barcode = replacement.scanned_barcode;
          console.log('✅ Adding scanned_barcode:', replacement.scanned_barcode);
        } else {
          console.log('❌ NO scanned_barcode in replacement!', replacement);
        }

        const origSticker = invoiceLineSticker(sourceItem);
        if (origSticker) {
          replacementData.scanned_original_barcode = origSticker;
        }

        const oldSale = parseFloat(sourceItem.manual_unit_price || sourceItem.unit_price || '0');
        const chargePrice =
          replacement.manual_unit_price !== null && replacement.manual_unit_price !== undefined
            ? replacement.manual_unit_price
            : (
              replacement.new_unit_price !== null &&
              replacement.new_unit_price !== undefined &&
              replacement.new_unit_price > 0
                ? replacement.new_unit_price
                : oldSale
            );
        replacementData.manual_unit_price = chargePrice;

        console.log('Final replacementData:', replacementData);
        replacementsToProcess.push(replacementData);
      }
    });

    console.log('=== Sending to backend:', replacementsToProcess);
    console.log('=== handleProcessReplacement END ===');

    if (replacementsToProcess.length === 0) {
      showToast('Please select at least one item with a replacement product', 'info');
      return;
    }
    const missingStatus = replacementsToProcess.some((replacement) => !replacement.return_tag);
    if (missingStatus) {
      showToast('Please select return status for all selected items', 'error');
      return;
    }

    const barcodeUsage = new Map<string, number>();
    for (const replacement of replacementsToProcess) {
      const key = (replacement.scanned_barcode || '').trim().toUpperCase();
      if (!key) continue;
      barcodeUsage.set(key, (barcodeUsage.get(key) || 0) + 1);
    }
    const duplicateCodes = [...barcodeUsage.entries()]
      .filter(([, count]) => count > 1)
      .map(([code]) => code);
    if (duplicateCodes.length > 0) {
      showToast(
        `Duplicate replacement barcode/short code selected: ${duplicateCodes.join(', ')}. Use a unique code per item.`,
        'error'
      );
      return;
    }

    const totalExtraCharge = replacementsToProcess.reduce((sum, rep) => {
      const src = invoice.items.find((i) => i.id === rep.invoice_item_id);
      if (!src) return sum;
      const oldP = parseFloat(src.manual_unit_price || src.unit_price || '0') || 0;
      const newP = rep.manual_unit_price ?? oldP;
      const qty = replacements[rep.invoice_item_id]?.quantity || 1;
      return sum + (newP - oldP) * qty;
    }, 0);

    if (totalExtraCharge > 0 && !extraSettlementMode) {
      showToast(
        `Please choose how the extra ₹${formatNumber(totalExtraCharge)} is settled (Cash, UPI, or Credit Ledger) before processing.`,
        'error'
      );
      return;
    }

    if (!confirm('Are you sure you want to process this replacement? Old items will be returned to stock and new items will be added to the invoice.')) {
      return;
    }

    // Process replacements one by one
    processReplacementMutation.mutate({
      invoiceIds: Array.from(involvedInvoiceIds),
      replacements: replacementsToProcess,
    });
  };

  const handleRemoveItem = async (itemId: number) => {
    const rep = replacements[itemId];
    if (rep) {
      await releaseReservedBarcode(rep);
    }
    setReplacements((prev) => {
      const next = { ...prev };
      delete next[itemId];
      return next;
    });
    setProductSearch((prev) => {
      const next = { ...prev };
      delete next[itemId];
      return next;
    });
    setInvoice((prev) => {
      if (!prev) return null;
      const remaining = prev.items.filter((i) => i.id !== itemId);
      return remaining.length > 0 ? { ...prev, items: remaining } : null;
    });
  };

  const handleReset = async () => {
    await releaseAllReservedBarcodes();
    clearReplacementDraft(REPLACE_PRODUCT_DRAFT_KEY);
    setSearchValue('');
    setInvoice(null);
    setReplacements({});
    setProductSearch({});
    setSearchError(null);
    if (searchInputRef.current) {
      searchInputRef.current.focus();
    }
  };

  const selectedReplacementRows = Object.values(replacements).filter((r) => r.quantity > 0);
  const hasReplacements = selectedReplacementRows.length > 0;
  const allSelectedHaveReplacementProduct = selectedReplacementRows.every((r) => r.new_product_id !== null);
  const allSelectedHaveReturnStatus = selectedReplacementRows.every((r) => Boolean(r.return_tag));
  const selectedReplacementItemIds = new Set(Object.keys(replacements).map((id) => Number(id)));
  const involvedInvoiceNumbers = invoice
    ? [...new Set(invoice.items
      .filter((item) => selectedReplacementItemIds.has(item.id))
      .map((item) => item.source_invoice_number || invoice.invoice_number))]
    : [];
  const involvedCustomerNames = invoice
    ? [...new Set(invoice.items
      .map((item) => (item.source_customer_name || invoice.customer_name || '').trim())
      .filter(Boolean))]
    : [];

  // Get products for each item
  const getProductsForItem = (itemId: number) => {
    if (activeProductSearchItemId !== itemId) return [];

    const productList: any[] = [];

    // Add barcode-check product if available (highest priority)
    if (barcodeCheckQuery.data?.product && !barcodeCheckQuery.data.isUnavailable) {
      productList.push(barcodeCheckQuery.data.product);
    }

    // Add products from search results
    if (productSearchQuery?.data) {
      const data = productSearchQuery.data;
      const existingIds = new Set(productList.map(p => p.id));

      if (Array.isArray(data?.results)) {
        productList.push(...data.results.filter((p: any) => !existingIds.has(p.id)));
      } else if (Array.isArray(data?.data)) {
        productList.push(...data.data.filter((p: any) => !existingIds.has(p.id)));
      } else if (Array.isArray(data)) {
        productList.push(...data.filter((p: any) => !existingIds.has(p.id)));
      }
    }

    return productList;
  };

  const handleProductBarcodeScan = (itemId: number, barcode: string) => {
    setProductSearch(prev => ({ ...prev, [itemId]: barcode }));
    setShowProductScanner(prev => ({ ...prev, [itemId]: false }));
    setActiveProductSearchItemId(itemId);
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-col sm:flex-row items-start sm:items-center justify-between gap-4">
        <div className="flex items-center gap-4">
          <Button
            variant="outline"
            size="sm"
            onClick={async () => {
              await handleReset();
              navigate('/replacement');
            }}
            className="flex items-center gap-2"
          >
            <ArrowLeft className="h-4 w-4" />
            Back
          </Button>
          <div>
            <h1 className="text-xl sm:text-2xl font-bold text-gray-900">Change-to-Change Replacement</h1>
            <p className="text-sm text-gray-600">
              Swap sold items with new products, track Purchase &amp; Replacement Date, and see live profit &amp; ledger bifurcation.
            </p>
          </div>
        </div>
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
        <div className="lg:col-span-2 space-y-4">
          <Card>
            <div className="space-y-4">
          {/* Search Section */}
          <div className="space-y-2">
            <label className="block text-sm font-medium text-gray-700">
              Search by Barcode or SKU
            </label>
            <div className="flex gap-2">
              <div className="relative flex-1">
                <Search className="absolute left-3 top-1/2 transform -translate-y-1/2 h-5 w-5 text-gray-400" />
                <Input
                  ref={searchInputRef}
                  type="text"
                  value={searchValue}
                  onChange={(e) => {
                    setSearchValue(e.target.value);
                    setShowInvoiceDropdown(e.target.value.trim().length >= 2);
                    setSearchError(null);
                  }}
                  onFocus={() => {
                    if (searchValue.trim().length >= 2) {
                      setShowInvoiceDropdown(true);
                    }
                  }}
                  onBlur={() => {
                    setTimeout(() => setShowInvoiceDropdown(false), 200);
                  }}
                  onKeyDown={(e) => {
                    if (e.key === 'Enter') {
                      handleSearch();
                    } else if (e.key === 'Escape') {
                      setShowInvoiceDropdown(false);
                    }
                  }}
                  placeholder="Enter barcode / short code, SKU, or invoice number"
                  className="pl-10 pr-24"
                />
                {/* Invoice Search Dropdown */}
                {showInvoiceDropdown && searchInvoicesQuery.data?.invoices && searchInvoicesQuery.data.invoices.length > 0 && (
                  <div className="absolute z-50 w-full mt-1 bg-white border border-gray-200 rounded-lg shadow-lg max-h-60 overflow-y-auto">
                    {searchInvoicesQuery.data.invoices.map((inv: Invoice) => (
                      <button
                        key={inv.id}
                        type="button"
                        onClick={() => handleInvoiceSelect(inv)}
                        className="w-full text-left px-4 py-3 hover:bg-blue-50 border-b last:border-b-0 transition-colors"
                      >
                        <div className="font-medium text-gray-900">{inv.invoice_number}</div>
                        <div className="text-sm text-gray-600 mt-1">
                          {inv.customer_name || 'N/A'} • {inv.store_name || 'N/A'} • {formatAppDate(inv.created_at, { empty: '' })}
                        </div>
                      </button>
                    ))}
                  </div>
                )}
                <div className="absolute right-2 top-1/2 transform -translate-y-1/2 flex gap-1">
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
                </div>
              </div>
              <Button
                onClick={handleSearch}
                disabled={findInvoiceQuery.isFetching}
                variant="primary"
              >
                <Search className="h-4 w-4 mr-2" />
                Search
              </Button>
            </div>
            {searchError && (
              <div className="text-sm text-red-600 flex items-center gap-1">
                <AlertTriangle className="h-4 w-4" />
                {searchError}
              </div>
            )}
          </div>

          {/* QR Code Scanner */}
          {showScanner && (
            <div className="border rounded-lg p-4 bg-gray-50 flex justify-center">
              <div className="w-full max-w-sm">
                <BarcodeScanner
                  isOpen={showScanner}
                  continuous={true}
                  onScan={handleBarcodeScan}
                  onClose={() => setShowScanner(false)}
                />
              </div>
            </div>
          )}

          {/* Invoice Details */}
          {invoice && (
            <div className="space-y-4 border-t pt-4">
              <div className="bg-gray-50 p-4 rounded-lg">
                <div className="flex items-center gap-2 mb-3">
                  <FileText className="h-5 w-5 text-gray-600" />
                  <h3 className="font-semibold text-lg">Customer Context</h3>
                </div>
                <div className="grid grid-cols-2 md:grid-cols-5 gap-3 text-sm items-end">
                  <div>
                    <span className="text-gray-600 block text-xs">
                      {involvedCustomerNames.length > 1 ? `Customers (${involvedCustomerNames.length})` : 'Customer'}
                    </span>
                    <span className="font-medium">
                      {involvedCustomerNames.length > 0 ? involvedCustomerNames.join(', ') : (invoice.customer_name || 'N/A')}
                    </span>
                  </div>
                  <div>
                    <span className="text-gray-600 block text-xs">Invoices in Selection</span>
                    <span className="font-medium">
                      {involvedInvoiceNumbers.length > 0 ? involvedInvoiceNumbers.join(', ') : invoice.invoice_number}
                    </span>
                  </div>
                  <div>
                    <span className="text-gray-600 block text-xs">Store</span>
                    <span className="font-medium">{invoice.store_name || 'N/A'}</span>
                  </div>
                  <div>
                    <span className="text-gray-600 block text-xs">Sold Date</span>
                    <span className="font-medium">
                      {formatAppDate(invoice.created_at, { includeTime: false, empty: '' })}
                    </span>
                  </div>
                  <div>
                    <label className="text-gray-600 block text-xs mb-1">Replacement Date</label>
                    <Input
                      type="date"
                      value={replacementDate}
                      onChange={(e) => setReplacementDate(e.target.value)}
                      className="h-9 text-xs font-semibold"
                    />
                  </div>
                </div>
              </div>

              {/* Invoice Items - backend returns only matching barcode/SKU items when search was by barcode/SKU */}
              <div className="space-y-2">
                <h3 className="font-semibold text-gray-900">Select Items to Replace</h3>
                <div className="border rounded-xl divide-y divide-gray-200 overflow-hidden">
                  {invoice.items.map((item) => {
                    const replacement = replacements[item.id];
                    const isSelected = Boolean(replacement);
                    const maxQuantity = item.available_quantity;
                    const selectedQuantity = replacement?.quantity || 0;
                    const products = getProductsForItem(item.id);
                    const showDropdown = showProductDropdown[item.id] && products.length > 0;
                    const unitSold = parseFloat(item.manual_unit_price || item.unit_price || '0') || 0;
                    const unitCostRaw = parseFloat(String(item.product_purchase_price ?? item.purchase_price ?? ''));
                    const hasUnitCost = Number.isFinite(unitCostRaw) && unitCostRaw > 0;
                    const soldDate = item.source_invoice_date || invoice.created_at;
                    const buyerName = item.source_customer_name || invoice.customer_name;
                    const invNum = item.source_invoice_number || invoice.invoice_number;

                    return (
                      <div
                        key={item.id}
                        className={`p-4 transition-colors ${isSelected ? 'bg-blue-50/40' : 'hover:bg-gray-50'}`}
                      >
                        <div className="flex flex-col xl:flex-row xl:items-start justify-between gap-3">
                          <div className="flex-1 min-w-0 flex items-start gap-3">
                            <input
                              type="checkbox"
                              checked={isSelected}
                              onChange={() => handleItemToggle(item.id)}
                              className="w-4 h-4 text-blue-600 rounded mt-1 cursor-pointer shrink-0"
                            />
                            <div className="flex-1 min-w-0">
                              <div className="flex flex-wrap items-center gap-2">
                                <span className="px-1.5 py-0.5 rounded text-[10px] font-bold uppercase tracking-wider bg-slate-200/80 text-slate-700">
                                  Old Item
                                </span>
                                <ProductName as="div" className="font-bold text-sm text-gray-900 leading-snug" name={item.product_name} />
                              </div>

                              <div className="mt-2 flex flex-wrap items-center gap-1.5 text-[11px]">
                                <span className="inline-flex items-center gap-1 font-mono font-semibold bg-white text-gray-800 border border-gray-200 px-2 py-0.5 rounded-md shadow-2xs">
                                  <Barcode className="h-3 w-3 text-gray-400" />
                                  {item.barcode_value || item.barcode_full || item.sold_barcode_value || '—'}
                                </span>
                                {invNum && (
                                  <span className="font-mono text-gray-600 bg-white border border-gray-200 px-2 py-0.5 rounded-md">
                                    {invNum}
                                  </span>
                                )}
                                {item.product_purchase_date && (
                                  <span className="inline-flex items-center gap-1 bg-slate-100 text-slate-700 px-2 py-0.5 rounded-md">
                                    <span className="text-slate-500">Purchased</span>
                                    <strong className="font-semibold text-slate-900">
                                      {formatAppDate(item.product_purchase_date, { includeTime: false, empty: '' })}
                                    </strong>
                                  </span>
                                )}
                                {soldDate && (
                                  <span className="inline-flex items-center gap-1 bg-slate-100 text-slate-700 px-2 py-0.5 rounded-md">
                                    <span className="text-slate-500">Sold</span>
                                    <strong className="font-semibold text-slate-900">
                                      {formatAppDate(soldDate, { includeTime: false, empty: '' })}
                                    </strong>
                                  </span>
                                )}
                                {buyerName && (
                                  <span className="inline-flex items-center gap-1 bg-indigo-50 text-indigo-800 border border-indigo-100 px-2 py-0.5 rounded-md">
                                    <span className="text-indigo-500">Buyer</span>
                                    <strong className="font-semibold">{buyerName}</strong>
                                  </span>
                                )}
                              </div>

                              {isSelected && maxQuantity > 1 && (
                                <div className="mt-2 inline-flex items-center gap-1.5 bg-white border border-gray-200 rounded-md px-2 py-1">
                                  <span className="text-[11px] font-medium text-gray-600">Qty:</span>
                                  <Button
                                    variant="outline"
                                    size="sm"
                                    onClick={() => {
                                      if (selectedQuantity > 1) {
                                        handleQuantityChange(item.id, String(selectedQuantity - 1), maxQuantity);
                                      }
                                    }}
                                    disabled={selectedQuantity <= 1}
                                  >
                                    <Minus className="h-3 w-3" />
                                  </Button>
                                  <span className="text-xs font-bold text-gray-900 min-w-[1.5rem] text-center">
                                    {selectedQuantity} / {maxQuantity}
                                  </span>
                                  <Button
                                    variant="outline"
                                    size="sm"
                                    onClick={() => {
                                      if (selectedQuantity < maxQuantity) {
                                        handleQuantityChange(item.id, String(selectedQuantity + 1), maxQuantity);
                                      }
                                    }}
                                    disabled={selectedQuantity >= maxQuantity}
                                  >
                                    <Plus className="h-3 w-3" />
                                  </Button>
                                </div>
                              )}
                            </div>
                          </div>

                          <div className="flex items-stretch gap-2 shrink-0 pl-7 xl:pl-0">
                            <div className="rounded-lg border border-gray-200 bg-white px-3 py-1.5 text-right min-w-[84px] flex flex-col justify-center">
                              <span className="text-[10px] font-semibold uppercase tracking-wide text-gray-400">Orig. Cost</span>
                              <span className="text-sm font-bold text-gray-800">
                                {hasUnitCost ? `₹${formatNumber(unitCostRaw)}` : '—'}
                              </span>
                            </div>
                            <div className="rounded-lg border border-gray-200 bg-white px-3 py-1.5 text-right min-w-[92px] flex flex-col justify-center">
                              <span className="text-[10px] font-semibold uppercase tracking-wide text-gray-400">Sold Price</span>
                              <span className="text-sm font-bold text-gray-900">₹{formatNumber(unitSold)}</span>
                              {hasUnitCost && unitSold > 0 && (
                                <span className="text-[10px] font-medium text-emerald-700 leading-tight">
                                  Margin ₹{formatNumber(unitSold - unitCostRaw)}
                                </span>
                              )}
                            </div>
                            {isSelected && (
                              <div
                                className={`flex flex-col items-center justify-center gap-1 rounded-lg px-2.5 py-1.5 min-w-[94px] ${
                                  !replacement.return_tag
                                    ? 'ring-1 ring-amber-300 bg-amber-50'
                                    : replacement.return_tag === 'defective'
                                    ? 'border border-red-200 bg-red-50/70'
                                    : replacement.return_tag === 'returned'
                                    ? 'border border-emerald-200 bg-emerald-50/70'
                                    : 'border border-yellow-200 bg-yellow-50/70'
                                }`}
                              >
                                <div className="flex items-center gap-1.5">
                                  <button
                                    type="button"
                                    onClick={() => handleReturnTagChange(item.id, 'returned')}
                                    className={`w-5 h-5 rounded-full bg-green-500 border-2 transition-all hover:scale-110 ${replacement.return_tag === 'returned'
                                      ? 'border-gray-900 scale-110 shadow-sm ring-1 ring-green-200'
                                      : 'border-transparent opacity-30 hover:opacity-60'
                                      }`}
                                    title="Returned (Good condition)"
                                  />
                                  <button
                                    type="button"
                                    onClick={() => handleReturnTagChange(item.id, 'defective')}
                                    className={`w-5 h-5 rounded-full bg-red-500 border-2 transition-all hover:scale-110 ${replacement.return_tag === 'defective'
                                      ? 'border-gray-900 scale-110 shadow-sm ring-1 ring-red-200'
                                      : 'border-transparent opacity-30 hover:opacity-60'
                                      }`}
                                    title="Defective"
                                  />
                                  <button
                                    type="button"
                                    onClick={() => handleReturnTagChange(item.id, 'unknown')}
                                    className={`w-5 h-5 rounded-full bg-yellow-400 border-2 transition-all hover:scale-110 ${replacement.return_tag === 'unknown'
                                      ? 'border-gray-900 scale-110 shadow-sm ring-1 ring-yellow-200'
                                      : 'border-transparent opacity-30 hover:opacity-60'
                                      }`}
                                    title="Unknown"
                                  />
                                </div>
                                <span
                                  className={`text-[10px] font-bold uppercase tracking-wide ${
                                    !replacement.return_tag
                                      ? 'text-amber-800'
                                      : replacement.return_tag === 'defective'
                                      ? 'text-red-700'
                                      : replacement.return_tag === 'returned'
                                      ? 'text-emerald-700'
                                      : 'text-yellow-800'
                                  }`}
                                >
                                  {replacement.return_tag || 'Select tag'}
                                </span>
                              </div>
                            )}
                            <button
                              type="button"
                              onClick={() => { void handleRemoveItem(item.id); }}
                              className="px-2.5 rounded-lg text-red-600 bg-red-50 border border-red-200 hover:bg-red-100 transition-all flex items-center justify-center"
                              title="Remove item from list"
                            >
                              <Trash2 className="h-4 w-4" />
                            </button>
                          </div>
                        </div>

                        {isSelected && (
                          <div className="mt-3.5 pt-3 border-t border-dashed border-gray-200 ml-7 space-y-3">
                            {/* Product Search */}
                            <div className="relative">
                              <label className="block text-[11px] font-bold uppercase tracking-wider text-indigo-700 mb-1.5">
                                Step 2 · Scan or Select Replacement Product (New Item)
                              </label>
                              <div className="relative">
                                <Input
                                  type="text"
                                  value={productSearch[item.id] || ''}
                                  onChange={(e) => handleProductSearchChange(item.id, e.target.value)}
                                  onKeyDown={(e) => handleProductSearchKeyDown(item.id, e)}
                                  placeholder="Search by name, SKU, or scan barcode / short code..."
                                  className="w-full pr-32"
                                />
                                <div className="absolute right-2 top-1/2 transform -translate-y-1/2 flex gap-1">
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
                                    onClick={() => setShowProductScanner(prev => ({ ...prev, [item.id]: true }))}
                                    variant="outline"
                                    size="sm"
                                    className="whitespace-nowrap"
                                    title="Open camera scanner"
                                  >
                                    <Camera className="h-4 w-4" />
                                  </Button>
                                </div>
                              </div>

                              {/* Barcode Scanner for Product Search */}
                              {showProductScanner[item.id] && (
                                <div className="mt-2 border rounded-lg p-4 bg-gray-50 flex justify-center">
                                  <div className="w-full max-w-sm">
                                    <BarcodeScanner
                                      isOpen={showProductScanner[item.id]}
                                      continuous={true}
                                      onScan={(barcode) => handleProductBarcodeScan(item.id, barcode)}
                                      onClose={() => setShowProductScanner(prev => ({ ...prev, [item.id]: false }))}
                                    />
                                  </div>
                                </div>
                              )}

                              {showDropdown && (
                                <div className="absolute z-50 w-full mt-1 bg-white border border-gray-200 rounded-lg shadow-lg max-h-60 overflow-y-auto">
                                  {products.length === 0 ? (
                                    <div className="px-4 py-6 text-center text-sm text-gray-500">
                                      No products found
                                    </div>
                                  ) : (
                                    products.map((product: any, index: number) => {
                                      const isSelected = (productSearchSelectedIndex[item.id] || -1) === index;
                                      return (
                                        <button
                                          key={product.id}
                                          type="button"
                                          onClick={() => { void handleProductSelect(item.id, product, productSearch[item.id]); }}
                                          className={`w-full text-left px-4 py-3 hover:bg-blue-50 border-b last:border-b-0 transition-colors ${isSelected ? 'bg-blue-50' : ''
                                            }`}
                                        >
                                          <ProductName as="div"
                                            className="font-medium text-gray-900"
                                            
                                           name={product.name} />
                                          <div className="text-sm text-gray-600 mt-1 space-y-0.5">
                                            {product.matched_barcode && (
                                              <div>Short Code: {product.matched_barcode}</div>
                                            )}
                                            {product.barcode && product.barcode !== product.matched_barcode && (
                                              <div>Barcode: {product.barcode}</div>
                                            )}
                                            {!product.matched_barcode && !product.barcode && product.sku && (
                                              <div>SKU: {product.sku}</div>
                                            )}
                                          </div>
                                        </button>
                                      );
                                    })
                                  )}
                                </div>
                              )}

                              {/* Barcode status message */}
                              {activeProductSearchItemId === item.id && barcodeCheckQuery.data?.isUnavailable && (
                                <div className="mt-2 text-sm text-red-600 flex items-center gap-1">
                                  <AlertTriangle className="h-4 w-4" />
                                  {barcodeCheckQuery.data.product?.barcode_status_message || 'This barcode is not available'}
                                </div>
                              )}

                              {replacement?.new_product_name && (() => {
                                const originalPrice = parseFloat(item.manual_unit_price || item.unit_price || '0') || 0;
                                const currentPrice =
                                  replacement.manual_unit_price !== null && replacement.manual_unit_price !== undefined
                                    ? replacement.manual_unit_price
                                    : replacement.new_unit_price !== null &&
                                      replacement.new_unit_price !== undefined &&
                                      replacement.new_unit_price > 0
                                    ? replacement.new_unit_price
                                    : originalPrice;
                                const diff = (currentPrice - originalPrice) * selectedQuantity;
                                const newCost =
                                  replacement.reference_purchase_cost != null &&
                                  Number.isFinite(Number(replacement.reference_purchase_cost))
                                    ? Number(replacement.reference_purchase_cost)
                                    : null;
                                const swapProfit = newCost != null ? (currentPrice - newCost) * selectedQuantity : null;

                                return (
                                  <div className="mt-3 rounded-xl border border-indigo-200 bg-white p-3.5 space-y-3 shadow-sm">
                                    <div className="flex flex-wrap items-center justify-between gap-2 pb-2 border-b border-gray-100">
                                      <div className="flex items-center gap-1.5 text-sm font-semibold text-gray-900">
                                        <Package className="h-4 w-4 text-emerald-600 shrink-0" />
                                        <span>New Item:</span>
                                        <ProductName as="span" name={replacement.new_product_name} />
                                      </div>
                                      {replacement.selected_short_code && (
                                        <span className="font-mono text-xs font-semibold px-2 py-0.5 rounded bg-indigo-50 text-indigo-800 border border-indigo-200">
                                          {replacement.selected_short_code}
                                        </span>
                                      )}
                                    </div>

                                    <div className="grid grid-cols-1 sm:grid-cols-3 gap-3 items-start">
                                      <div>
                                        <span className="block text-[11px] font-semibold uppercase tracking-wide text-gray-500 mb-1">
                                          New Piece Cost
                                        </span>
                                        <div className="h-10 flex items-center px-3 rounded-lg border border-gray-200 bg-gray-50 text-sm font-bold text-gray-900">
                                          {newCost != null ? `₹${formatNumber(newCost)}` : '—'}
                                        </div>
                                        <span className="text-[10px] text-gray-400 mt-0.5 block">Purchase cost from barcode</span>
                                      </div>

                                      <div>
                                        <label className="block text-[11px] font-semibold uppercase tracking-wide text-gray-500 mb-1">
                                          Charge for New Item (₹)
                                        </label>
                                        <div className="relative">
                                          <span className="absolute left-3 top-1/2 -translate-y-1/2 text-gray-500 text-sm font-semibold">₹</span>
                                          <Input
                                            type="number"
                                            step="0.01"
                                            min="0"
                                            value={
                                              replacement.manual_unit_price !== null && replacement.manual_unit_price !== undefined
                                                ? replacement.manual_unit_price.toString()
                                                : replacement.new_unit_price !== null && replacement.new_unit_price !== undefined
                                                ? replacement.new_unit_price.toString()
                                                : ''
                                            }
                                            onChange={(e) => handlePriceChange(item.id, e.target.value)}
                                            placeholder={formatNumber(originalPrice)}
                                            className="w-full h-10 pl-7 pr-3 text-sm font-bold border-2 rounded-lg"
                                          />
                                        </div>
                                        <span className="text-[10px] text-gray-400 mt-0.5 block">Editable selling price</span>
                                      </div>

                                      <div>
                                        <span className="block text-[11px] font-semibold uppercase tracking-wide text-gray-500 mb-1">
                                          Customer Diff &amp; Profit
                                        </span>
                                        <div className="h-10 flex items-center justify-between gap-2 px-3 rounded-lg border border-gray-200 bg-slate-50 text-xs">
                                          <span className="text-gray-600 font-medium">
                                            {diff > 0 ? 'Pays extra' : diff < 0 ? 'Refund' : 'Even swap'}
                                          </span>
                                          <span className={`font-bold text-sm ${diff > 0 ? 'text-blue-700' : diff < 0 ? 'text-red-600' : 'text-gray-800'}`}>
                                            {diff >= 0 ? `+₹${formatNumber(diff)}` : `−₹${formatNumber(Math.abs(diff))}`}
                                          </span>
                                        </div>
                                        {swapProfit != null && (
                                          <span className={`text-[11px] font-semibold mt-0.5 block ${swapProfit >= 0 ? 'text-emerald-700' : 'text-red-600'}`}>
                                            Swap profit: {swapProfit >= 0 ? `+₹${formatNumber(swapProfit)}` : `−₹${formatNumber(Math.abs(swapProfit))}`}
                                          </span>
                                        )}
                                      </div>
                                    </div>
                                  </div>
                                );
                              })()}
                            </div>
                          </div>
                        )}
                      </div>
                    );
                  })}
                </div>
              </div>

            </div>
          )}

          {!invoice && !findInvoiceQuery.isFetching && !searchError && (
            <div className="text-center py-12 text-gray-500 border-t pt-8">
              <Search className="h-12 w-12 mx-auto mb-4 text-gray-300" />
              <p className="text-gray-600">Enter a barcode / short code, SKU, or invoice number to find the invoice</p>
              <p className="text-sm text-gray-500 mt-2">Or use the camera icon to scan a QR code</p>
            </div>
          )}
        </div>
      </Card>
    </div>

    {/* Right-hand Summary & Bifurcation Block (matches POS) */}
    <div className="lg:col-span-1 space-y-4">
      <div className="bg-white rounded-2xl shadow-lg border border-gray-100 p-6 lg:sticky lg:top-4">
        <div className="flex items-center gap-2 mb-5 pb-4 border-b border-gray-200">
          <FileText className="h-5 w-5 text-blue-600" />
          <h2 className="text-xl font-bold text-gray-900">Exchange Summary &amp; Bifurcation</h2>
        </div>

        {(() => {
          const activeReplacements = Object.values(replacements).filter((r) => r.new_product_id && r.quantity > 0);
          let oldSoldTotal = 0;
          let newChargedTotal = 0;
          let newCostTotal = 0;
          let hasKnownNewCost = false;
          let totalSwapQty = 0;

          const customerDiffByCustomer = new Map<string, number>();

          activeReplacements.forEach((replacement) => {
            const item = invoice?.items.find((i) => i.id === replacement.item_id);
            if (!item) return;
            const qty = replacement.quantity || 1;
            totalSwapQty += qty;
            const oldPrice = parseFloat(item.manual_unit_price || item.unit_price || '0') || 0;
            const newPrice =
              replacement.manual_unit_price !== null && replacement.manual_unit_price !== undefined
                ? replacement.manual_unit_price
                : replacement.new_unit_price !== null &&
                  replacement.new_unit_price !== undefined &&
                  replacement.new_unit_price > 0
                ? replacement.new_unit_price
                : oldPrice;
            oldSoldTotal += oldPrice * qty;
            newChargedTotal += newPrice * qty;
            const cname = (item.source_customer_name || invoice?.customer_name || 'Customer').trim();
            customerDiffByCustomer.set(cname, (customerDiffByCustomer.get(cname) || 0) + (newPrice - oldPrice) * qty);
            if (replacement.reference_purchase_cost != null && Number.isFinite(Number(replacement.reference_purchase_cost))) {
              hasKnownNewCost = true;
              newCostTotal += Number(replacement.reference_purchase_cost) * qty;
            }
          });

          const customerDiff = newChargedTotal - oldSoldTotal;
          const netExchangeProfit = hasKnownNewCost ? newChargedTotal - newCostTotal : null;

          return (
            <>
              <div className="space-y-2.5 mb-5">
                {invoice?.store_name && (
                  <div className="flex justify-between items-center py-1 border-b border-gray-100">
                    <span className="text-sm font-medium text-gray-600">Store</span>
                    <span className="text-sm font-semibold text-gray-900">{invoice.store_name}</span>
                  </div>
                )}
                {involvedCustomerNames.length > 0 && (
                  <div className="py-1 space-y-1">
                    <div className="flex justify-between items-start gap-2">
                      <span className="text-sm font-medium text-gray-600 shrink-0">
                        {involvedCustomerNames.length > 1 ? `Customers (${involvedCustomerNames.length})` : 'Customer'}
                      </span>
                      <div className="flex flex-wrap justify-end gap-1">
                        {involvedCustomerNames.map((name) => (
                          <span
                            key={name}
                            className="inline-flex items-center px-2 py-0.5 rounded-md text-xs font-semibold bg-indigo-50 text-indigo-800 border border-indigo-100"
                          >
                            {name}
                          </span>
                        ))}
                      </div>
                    </div>
                  </div>
                )}
                {invoice?.created_at && (
                  <div className="flex justify-between items-center py-1">
                    <span className="text-sm font-medium text-gray-600">Sold Date</span>
                    <span className="text-sm font-semibold text-gray-900">
                      {formatAppDate(invoice.created_at, { includeTime: false, empty: '—' })}
                    </span>
                  </div>
                )}
                <div className="flex justify-between items-center py-1">
                  <span className="text-sm font-medium text-gray-600">Replacement Date</span>
                  <span className="text-sm font-semibold text-gray-900">
                    {replacementDate ? formatAppDate(replacementDate, { empty: replacementDate }) : '—'}
                  </span>
                </div>
                <div className="flex justify-between items-center py-1">
                  <span className="text-sm font-medium text-gray-600">Items to Swap</span>
                  <span className="text-sm font-semibold text-gray-900">
                    {activeReplacements.length} {activeReplacements.length === 1 ? 'line' : 'lines'} · {totalSwapQty} Pcs
                  </span>
                </div>

                <div className="border-t border-gray-200 pt-3 mt-2 space-y-2">
                  <div className="flex justify-between items-center">
                    <span className="text-sm font-medium text-gray-600">Old Sold Value</span>
                    <span className="text-sm font-semibold text-gray-900">₹{formatNumber(oldSoldTotal)}</span>
                  </div>
                  {hasKnownNewCost && (
                    <div className="flex justify-between items-center">
                      <span className="text-sm font-medium text-gray-600">New Piece Cost</span>
                      <span className="text-sm font-semibold text-gray-800">₹{formatNumber(newCostTotal)}</span>
                    </div>
                  )}
                  <div className="flex justify-between items-center">
                    <span className="text-sm font-medium text-gray-600">New Charged Value</span>
                    <span className="text-sm font-semibold text-gray-900">₹{formatNumber(newChargedTotal)}</span>
                  </div>
                  <div className="flex justify-between items-center">
                    <span className="text-sm font-medium text-gray-600">Customer Ledger Diff</span>
                    <span className={`text-base font-bold ${customerDiff > 0 ? 'text-blue-700' : customerDiff < 0 ? 'text-red-600' : 'text-gray-800'}`}>
                      {customerDiff >= 0 ? `+₹${formatNumber(customerDiff)}` : `−₹${formatNumber(Math.abs(customerDiff))}`}
                    </span>
                  </div>
                  {customerDiffByCustomer.size > 1 && (
                    <div className="rounded-lg border border-indigo-100 bg-indigo-50/50 p-2.5 space-y-1 text-xs">
                      <div className="font-semibold text-indigo-900">Per-Customer Ledger Diff</div>
                      {Array.from(customerDiffByCustomer.entries()).map(([cname, cdiff]) => (
                        <div key={cname} className="flex justify-between items-center">
                          <span className="text-indigo-800 truncate pr-2">{cname}</span>
                          <span className={`font-bold shrink-0 ${cdiff > 0 ? 'text-blue-700' : cdiff < 0 ? 'text-red-600' : 'text-gray-700'}`}>
                            {cdiff >= 0 ? `+₹${formatNumber(cdiff)}` : `−₹${formatNumber(Math.abs(cdiff))}`}
                          </span>
                        </div>
                      ))}
                    </div>
                  )}
                  {netExchangeProfit !== null && (
                    <div className="flex justify-between items-center bg-emerald-50 border border-emerald-200 rounded-lg px-3 py-2">
                      <span className="text-xs font-semibold text-emerald-900">Net Swap Profit (Invoice)</span>
                      <span className={`text-base font-bold ${netExchangeProfit >= 0 ? 'text-emerald-700' : 'text-red-600'}`}>
                        {netExchangeProfit >= 0 ? `+₹${formatNumber(netExchangeProfit)}` : `−₹${formatNumber(Math.abs(netExchangeProfit))}`}
                      </span>
                    </div>
                  )}
                </div>

                {activeReplacements.length > 0 && (() => {
                  const tags = Array.from(new Set(activeReplacements.map((r) => r.return_tag).filter(Boolean)));
                  const tagText =
                    tags.length === 1 && tags[0] === 'defective'
                      ? 'marked DEFECTIVE (not added to stock)'
                      : tags.length === 1 && tags[0] === 'unknown'
                      ? 'marked UNKNOWN'
                      : tags.length === 1 && tags[0] === 'returned'
                      ? 'returned to stock'
                      : 'tagged per item condition';
                  return (
                    <div className="rounded-lg bg-slate-50 border border-slate-200 p-3 text-xs text-slate-700 leading-relaxed">
                      <div className="font-semibold text-slate-900 mb-1">How this is calculated:</div>
                      <div>
                        Old item (<strong>₹{formatNumber(oldSoldTotal)}</strong>) {tagText}.{' '}
                        {netExchangeProfit !== null ? (
                          <>
                            New item charged <strong>₹{formatNumber(newChargedTotal)}</strong> &minus; Cost{' '}
                            <strong>₹{formatNumber(newCostTotal)}</strong> ={' '}
                            <strong className="text-emerald-700">₹{formatNumber(netExchangeProfit)} profit</strong> on Invoice &amp; Dashboard.{' '}
                          </>
                        ) : null}
                        {customerDiff > 0
                          ? `Customer pays ₹${formatNumber(customerDiff)} extra.`
                          : customerDiff < 0
                          ? `Customer gets ₹${formatNumber(Math.abs(customerDiff))} credit.`
                          : 'No extra payment from customer.'}
                      </div>
                    </div>
                  );
                })()}
                {customerDiff > 0 && (
                  <div className="rounded-xl border-2 border-amber-300 bg-amber-50/70 p-3 space-y-2">
                    <div className="text-xs font-bold text-amber-950">
                      Settle Extra Amount (+₹{formatNumber(customerDiff)}) <span className="text-red-500">*</span>
                    </div>
                    <div className="grid grid-cols-3 gap-1.5">
                      {(
                        [
                          { key: 'cash', label: 'Cash' },
                          { key: 'upi', label: 'UPI' },
                          { key: 'credit', label: 'Credit Ledger' },
                        ] as const
                      ).map((opt) => (
                        <button
                          key={opt.key}
                          type="button"
                          onClick={() => setExtraSettlementMode(opt.key)}
                          className={`px-2 py-2 rounded-lg text-xs font-bold border transition-all ${
                            extraSettlementMode === opt.key
                              ? 'bg-blue-600 text-white border-blue-600 shadow-sm'
                              : 'bg-white text-gray-700 border-gray-300 hover:border-blue-400'
                          }`}
                        >
                          {opt.label}
                        </button>
                      ))}
                    </div>
                    <p className="text-[11px] text-amber-900">
                      {!extraSettlementMode
                        ? 'Choose Cash, UPI, or Credit Ledger so the invoice settles cleanly with ₹0 Due.'
                        : extraSettlementMode === 'credit'
                        ? `₹${formatNumber(customerDiff)} will be debited to the customer's ledger (₹0 Due on invoice).`
                        : `₹${formatNumber(customerDiff)} will be recorded as ${extraSettlementMode.toUpperCase()} payment (₹0 Due on invoice).`}
                    </p>
                  </div>
                )}
              </div>

              <div className="space-y-2.5">
                <Button
                  variant="primary"
                  className="w-full h-11 text-sm font-semibold"
                  onClick={handleProcessReplacement}
                  disabled={
                    !hasReplacements ||
                    !allSelectedHaveReplacementProduct ||
                    !allSelectedHaveReturnStatus ||
                    (customerDiff > 0 && !extraSettlementMode) ||
                    processReplacementMutation.isPending
                  }
                >
                  {processReplacementMutation.isPending ? 'Processing...' : 'Process Replacement'}
                </Button>
                <Button
                  variant="outline"
                  className="w-full"
                  onClick={handleReset}
                  disabled={processReplacementMutation.isPending}
                >
                  Reset
                </Button>
              </div>
            </>
          );
        })()}
      </div>
    </div>
  </div>

      {/* Toast Container */}
      <ToastContainer toasts={toasts} onRemove={removeToast} />
    </div>
  );
}
