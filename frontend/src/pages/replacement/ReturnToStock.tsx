import { useState, useRef, useEffect } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useNavigate } from 'react-router-dom';
import { posApi } from '../../lib/api';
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
import { Search, Camera, AlertTriangle, Plus, Minus, FileText, ArrowLeft, Barcode, Trash2 } from 'lucide-react';
import { invoiceLineSticker } from '../../lib/invoiceLineSticker';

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

const RETURN_TO_STOCK_DRAFT_KEY = 'return_to_stock_draft_v1';

type ReturnToStockDraft = {
  invoice?: Invoice | null;
  selectedItems?: Record<number, number>;
  itemTags?: Record<number, 'returned' | 'defective' | 'unknown'>;
};

export default function ReturnToStock() {
  const navigate = useNavigate();
  const initialDraft = loadReplacementDraft<ReturnToStockDraft>(RETURN_TO_STOCK_DRAFT_KEY);
  const [searchValue, setSearchValue] = useState('');
  const [selectedItems, setSelectedItems] = useState<Record<number, number>>(
    () => (initialDraft?.selectedItems && typeof initialDraft.selectedItems === 'object' ? initialDraft.selectedItems : {})
  ); // item_id -> quantity to return
  const [itemTags, setItemTags] = useState<Record<number, 'returned' | 'defective' | 'unknown'>>(
    () => (initialDraft?.itemTags && typeof initialDraft.itemTags === 'object' ? initialDraft.itemTags : {})
  ); // item_id -> return status
  const [invoice, setInvoice] = useState<Invoice | null>(() => initialDraft?.invoice ?? null);
  const [searchError, setSearchError] = useState<string | null>(null);
  const [showScanner, setShowScanner] = useState(false);
  const [toasts, setToasts] = useState<Toast[]>([]);
  const [showInvoiceDropdown, setShowInvoiceDropdown] = useState(false);
  const searchInputRef = useRef<HTMLInputElement>(null);
  const queryClient = useQueryClient();

  useEffect(() => {
    if (!invoice && Object.keys(selectedItems).length === 0) {
      clearReplacementDraft(RETURN_TO_STOCK_DRAFT_KEY);
      return;
    }
    saveReplacementDraft<ReturnToStockDraft>(RETURN_TO_STOCK_DRAFT_KEY, {
      invoice,
      selectedItems,
      itemTags,
    });
  }, [invoice, selectedItems, itemTags]);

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

  // Toast helper function
  const showToast = (message: string, type: 'success' | 'error' | 'info' = 'success') => {
    const id = Math.random().toString(36).substring(7);
    setToasts((prev) => [...prev, { id, message, type }]);
  };

  const removeToast = (id: string) => {
    setToasts((prev) => prev.filter((t) => t.id !== id));
  };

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
    const initialSelected: Record<number, number> = {};
    contextualItems.forEach((item: InvoiceItem) => {
      const itemBarcode = item.barcode_value?.toUpperCase() || '';
      const itemBarcodeFull = item.barcode_full?.toUpperCase() || '';
      const itemSnap = item.sold_barcode_value?.toUpperCase() || '';
      const searchUpper = searchBarcode.toUpperCase();
      if (
        itemBarcode === searchUpper ||
        itemBarcodeFull === searchUpper ||
        itemSnap === searchUpper
      ) {
        initialSelected[item.id] = Math.min(1, item.available_quantity);
      } else {
        initialSelected[item.id] = 0;
      }
    });
    setSelectedItems(initialSelected);
    setItemTags({});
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

  // Process return mutation
  const processReturnMutation = useMutation({
    mutationFn: async (data: {
      invoice_item_id: number;
      quantity: number;
      store_id?: number;
      return_tag?: string;
      scanned_barcode?: string;
    }) => {
      return await posApi.replacement.return(data);
    },
    onSuccess: () => {
      // Don't navigate here since we process multiple items - navigation happens in handleProcessReturn
    },
    onError: (error: any) => {
      const errorMsg = error?.response?.data?.error || error?.response?.data?.message || 'Failed to process return';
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
      setSelectedItems((prev) => {
        const next = { ...prev };
        for (const item of matchingItems) {
          const current = next[item.id] || 0;
          next[item.id] = Math.min(current + 1, item.available_quantity);
        }
        return next;
      });
      setItemTags((prev) => ({ ...prev }));
      setSearchError(null);
      setSearchValue('');
      showToast(
        foundInvoice.id === invoice.id
          ? `Added ${matchingItems.length} item(s) to return list`
          : `Added ${matchingItems.length} item(s) (${foundInvoice.customer_name || 'N/A'} · ${foundInvoice.invoice_number})`,
        'success'
      );
      return;
    }

    applyInvoiceResult(foundInvoice, searchValue.trim());
    showToast(`Invoice ${foundInvoice.invoice_number} loaded. Scan more items or process return.`, 'success');
  };

  const handleInvoiceSelect = async (selectedInvoice: Invoice) => {
    const contextualItems = withInvoiceContext(selectedInvoice.items, selectedInvoice);
    setShowInvoiceDropdown(false);
    setInvoice({ ...selectedInvoice, items: contextualItems });
    setSearchError(null);
    setSearchValue('');

    const initialSelected: Record<number, number> = {};
    contextualItems.forEach((item: InvoiceItem) => {
      initialSelected[item.id] = 0;
    });
    setSelectedItems(initialSelected);

    setItemTags({});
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
        setSelectedItems((prev) => {
          const next = { ...prev };
          for (const item of matchingItems) {
            const current = next[item.id] || 0;
            next[item.id] = Math.min(current + 1, item.available_quantity);
          }
          return next;
        });
        setItemTags((prev) => ({ ...prev }));
        showToast(
          foundInvoice.id === invoice.id
            ? `Added ${matchingItems.length} item(s) to return list`
            : `Added ${matchingItems.length} item(s) (${foundInvoice.customer_name || 'N/A'} · ${foundInvoice.invoice_number})`,
          'success'
        );
        setSearchValue('');
        return;
      }

      setInvoice({ ...foundInvoice, items: matchingItems });
      setSearchError(null);
      setSearchValue('');
      const initialSelected: Record<number, number> = {};
      matchingItems.forEach((item: InvoiceItem) => {
        initialSelected[item.id] = Math.min(1, item.available_quantity);
      });
      setSelectedItems(initialSelected);
      setItemTags({});
      showToast(`Customer ${foundInvoice.customer_name || 'N/A'} loaded. Scan more items or process return.`, 'success');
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
    setSelectedItems(prev => {
      const current = prev[itemId] || 0;
      if (current === 0) {
        return { ...prev, [itemId]: 1 };
      } else {
        return { ...prev, [itemId]: 0 };
      }
    });

    // Do not auto-select status; user must choose it explicitly.
  };

  const handleReturnTagChange = (itemId: number, tag: 'returned' | 'defective' | 'unknown') => {
    setItemTags(prev => ({
      ...prev,
      [itemId]: tag,
    }));
  };

  const handleQuantityChange = (itemId: number, value: string, maxQuantity: number) => {
    if (value === '' || /^\d+$/.test(value)) {
      const intValue = value === '' ? 0 : parseInt(value);
      const clampedValue = Math.max(0, Math.min(intValue, maxQuantity));
      setSelectedItems((prev) => ({
        ...prev,
        [itemId]: clampedValue,
      }));
    }
  };

  const handleProcessReturn = async () => {
    if (!invoice) return;

    const itemsToReturn: Array<{
      invoice_item_id: number;
      quantity: number;
      store_id?: number;
      return_tag: string;
      scanned_barcode?: string;
    }> = [];
    const involvedInvoiceIds = new Set<number>();
    Object.entries(selectedItems).forEach(([itemIdStr, quantity]) => {
      const quantityNum = Number(quantity);
      if (quantityNum > 0) {
        const itemId = parseInt(itemIdStr);
        const sourceItem = invoice.items.find((item) => item.id === itemId);
        if (sourceItem?.source_invoice_id) {
          involvedInvoiceIds.add(sourceItem.source_invoice_id);
        }
        const selectedTag = itemTags[itemId];
        if (!selectedTag) {
          return;
        }
        const sticker = sourceItem ? invoiceLineSticker(sourceItem) : undefined;
        itemsToReturn.push({
          invoice_item_id: itemId,
          quantity: quantityNum,
          store_id: sourceItem?.source_store ?? invoice.store,
          return_tag: selectedTag,
          ...(sticker ? { scanned_barcode: sticker } : {}),
        });
      }
    });

    if (itemsToReturn.length === 0) {
      showToast('Please select at least one item to return', 'info');
      return;
    }
    const missingStatus = Object.entries(selectedItems).some(([itemIdStr, quantity]) => {
      const quantityNum = Number(quantity);
      if (quantityNum <= 0) return false;
      return !itemTags[parseInt(itemIdStr)];
    });
    if (missingStatus) {
      showToast('Please select return status for all selected items', 'error');
      return;
    }

    if (!confirm('Are you sure you want to return these items to stock? Items will be removed from invoice and added back to inventory.')) {
      return;
    }

    // Process returns one by one
    try {
      for (const item of itemsToReturn) {
        await processReturnMutation.mutateAsync(item);
      }
      // Navigate after all items are processed
      queryClient.invalidateQueries({ queryKey: ['products'] });
      queryClient.invalidateQueries({ queryKey: ['invoices'] });
      queryClient.invalidateQueries({ queryKey: ['cart'] });
      showToast('Items returned to stock successfully', 'success');
      if (involvedInvoiceIds.size === 1) {
        clearReplacementDraft(RETURN_TO_STOCK_DRAFT_KEY);
        navigate(`/invoices/${Array.from(involvedInvoiceIds)[0]}`);
      } else {
        handleReset();
      }
    } catch (error) {
      // Error handling is done in onError callback
    }
  };

  const handleRemoveItem = (itemId: number) => {
    setSelectedItems((prev) => {
      const next = { ...prev };
      delete next[itemId];
      return next;
    });
    setItemTags((prev) => {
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

  const handleReset = () => {
    clearReplacementDraft(RETURN_TO_STOCK_DRAFT_KEY);
    setSearchValue('');
    setInvoice(null);
    setSelectedItems({});
    setItemTags({});
    setSearchError(null);
    if (searchInputRef.current) {
      searchInputRef.current.focus();
    }
  };

  const hasSelectedItems = Object.values(selectedItems).some(qty => qty > 0);
  const totalItemsToReturn = Object.values(selectedItems).reduce((sum, qty) => sum + Number(qty), 0);
  const involvedInvoiceNumbers = invoice
    ? [...new Set(invoice.items
      .filter((item) => (selectedItems[item.id] || 0) > 0)
      .map((item) => item.source_invoice_number || invoice.invoice_number))]
    : [];
  const involvedCustomerNames = invoice
    ? [...new Set(invoice.items
      .map((item) => (item.source_customer_name || invoice.customer_name || '').trim())
      .filter(Boolean))]
    : [];
  const refundByCustomer = (() => {
    const map = new Map<string, number>();
    if (!invoice) return map;
    for (const [itemId, qty] of Object.entries(selectedItems)) {
      const quantityNum = Number(qty);
      if (quantityNum <= 0) continue;
      const item = invoice.items.find((i) => i.id === parseInt(itemId));
      if (!item) continue;
      const lineTotal = parseFloat(item.line_total) || 0;
      const itemQuantity = parseFloat(item.quantity) || 1;
      const pricePerUnit = itemQuantity > 0 ? lineTotal / itemQuantity : parseFloat(item.manual_unit_price || item.unit_price || '0');
      const cname = (item.source_customer_name || invoice.customer_name || 'Customer').trim();
      map.set(cname, (map.get(cname) || 0) + pricePerUnit * quantityNum);
    }
    return map;
  })();

  // Calculate estimated refund amount & original cost
  const estimatedRefundAmount = invoice ? Object.entries(selectedItems).reduce((sum, [itemId, quantity]) => {
    const quantityNum = Number(quantity);
    if (quantityNum > 0) {
      const item = invoice.items.find(i => i.id === parseInt(itemId));
      if (item) {
        const lineTotal = parseFloat(item.line_total) || 0;
        const itemQuantity = parseFloat(item.quantity) || 1;
        // Use line_total / quantity for accurate per-unit price (accounts for discounts/taxes)
        const pricePerUnit = itemQuantity > 0 ? lineTotal / itemQuantity : parseFloat(item.manual_unit_price || item.unit_price || '0');
        return sum + (pricePerUnit * quantityNum);
      }
    }
    return sum;
  }, 0) : 0;

  const totalOriginalCost = invoice ? Object.entries(selectedItems).reduce((sum, [itemId, quantity]) => {
    const quantityNum = Number(quantity);
    if (quantityNum > 0) {
      const item = invoice.items.find(i => i.id === parseInt(itemId));
      if (item) {
        const rawCost = parseFloat(String(item.product_purchase_price ?? item.purchase_price ?? '0'));
        if (Number.isFinite(rawCost) && rawCost > 0) return sum + rawCost * quantityNum;
      }
    }
    return sum;
  }, 0) : 0;

  const selectedLineCount = Object.values(selectedItems).filter((qty) => qty > 0).length;
  const allSelectedHaveReturnTag = Object.entries(selectedItems)
    .filter(([, qty]) => qty > 0)
    .every(([itemId]) => Boolean(itemTags[Number(itemId)]));

  return (
    <div className="space-y-6">
      <div className="flex flex-col sm:flex-row items-start sm:items-center justify-between gap-4">
        <div className="flex items-center gap-4">
          <Button
            variant="outline"
            size="sm"
            onClick={() => navigate('/replacement')}
            className="flex items-center gap-2"
          >
            <ArrowLeft className="h-4 w-4" />
            Back
          </Button>
          <div>
            <h1 className="text-xl sm:text-2xl font-bold text-gray-900">Return to Stock</h1>
            <p className="text-sm text-gray-600">
              Scan a sold barcode or search invoice, choose return condition &amp; quantity, and credit the customer&apos;s ledger.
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
                <div className="absolute right-2 top-1/2 transform -translate-y-1/2">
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
                <div className="grid grid-cols-2 md:grid-cols-4 gap-3 text-sm">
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
                    <span className="text-gray-600 block text-xs">Date</span>
                    <span className="font-medium">
                      {formatAppDate(invoice.created_at, { empty: '' })}
                    </span>
                  </div>
                </div>
              </div>

              {/* Invoice Items */}
              <div className="space-y-2">
                <h3 className="font-semibold text-gray-900">Select Items to Return</h3>
                <div className="border rounded-xl divide-y divide-gray-200 overflow-hidden">
                  {invoice.items.map((item) => {
                    const isSelected = (selectedItems[item.id] || 0) > 0;
                    const maxQuantity = item.available_quantity;
                    const selectedQuantity = selectedItems[item.id] || 0;
                    const effectivePrice = parseFloat(item.manual_unit_price || item.unit_price || '0');
                    const lineTotal = parseFloat(item.line_total || '0');
                    const itemQuantity = parseFloat(item.quantity) || 1;
                    const pricePerUnit = itemQuantity > 0 ? lineTotal / itemQuantity : effectivePrice;
                    const lineRefund = pricePerUnit * selectedQuantity;
                    const unitCostRaw = parseFloat(String(item.product_purchase_price ?? item.purchase_price ?? ''));
                    const hasUnitCost = Number.isFinite(unitCostRaw) && unitCostRaw > 0;
                    const soldDate = item.source_invoice_date || invoice.created_at;
                    const buyerName = item.source_customer_name || invoice.customer_name;
                    const invNum = item.source_invoice_number || invoice.invoice_number;

                    return (
                      <div
                        key={item.id}
                        className={`p-4 transition-colors ${isSelected ? 'bg-blue-50/40' : 'bg-white hover:bg-gray-50'}`}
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
                              <ProductName as="div" className="font-bold text-sm text-gray-900 leading-snug" name={item.product_name} />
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
                                  <span className="text-[11px] font-medium text-gray-600">Return Qty:</span>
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

                          <div className="flex flex-wrap items-stretch gap-2 shrink-0 pl-7 xl:pl-0">
                            <div className="rounded-lg border border-gray-200 bg-white px-3 py-1.5 text-right min-w-[82px] flex flex-col justify-center">
                              <span className="text-[10px] font-semibold uppercase tracking-wide text-gray-400">Orig. Cost</span>
                              <span className="text-sm font-bold text-gray-800">
                                {hasUnitCost ? `₹${formatNumber(unitCostRaw)}` : '—'}
                              </span>
                            </div>

                            <div className="rounded-lg border border-gray-200 bg-white px-3 py-1.5 text-right min-w-[90px] flex flex-col justify-center">
                              <span className="text-[10px] font-semibold uppercase tracking-wide text-gray-400">Sold Price</span>
                              <span className="text-sm font-bold text-gray-900">₹{formatNumber(pricePerUnit)}</span>
                              {hasUnitCost && pricePerUnit > 0 && (
                                <span className="text-[10px] font-medium text-emerald-700 leading-tight">
                                  Margin ₹{formatNumber(pricePerUnit - unitCostRaw)}
                                </span>
                              )}
                            </div>

                            {isSelected && (
                              <div
                                className={`flex flex-col items-center justify-center gap-1 rounded-lg px-2.5 py-1.5 min-w-[94px] ${
                                  !itemTags[item.id]
                                    ? 'ring-1 ring-amber-300 bg-amber-50'
                                    : itemTags[item.id] === 'defective'
                                    ? 'border border-red-200 bg-red-50/70'
                                    : itemTags[item.id] === 'returned'
                                    ? 'border border-emerald-200 bg-emerald-50/70'
                                    : 'border border-yellow-200 bg-yellow-50/70'
                                }`}
                              >
                                <div className="flex items-center gap-1.5">
                                  <button
                                    type="button"
                                    onClick={() => handleReturnTagChange(item.id, 'returned')}
                                    className={`w-5 h-5 rounded-full bg-green-500 border-2 transition-all hover:scale-110 ${
                                      itemTags[item.id] === 'returned'
                                        ? 'border-gray-900 scale-110 shadow-sm ring-1 ring-green-200'
                                        : 'border-transparent opacity-30 hover:opacity-60'
                                    }`}
                                    title="Returned (Good condition)"
                                  />
                                  <button
                                    type="button"
                                    onClick={() => handleReturnTagChange(item.id, 'defective')}
                                    className={`w-5 h-5 rounded-full bg-red-500 border-2 transition-all hover:scale-110 ${
                                      itemTags[item.id] === 'defective'
                                        ? 'border-gray-900 scale-110 shadow-sm ring-1 ring-red-200'
                                        : 'border-transparent opacity-30 hover:opacity-60'
                                    }`}
                                    title="Defective"
                                  />
                                  <button
                                    type="button"
                                    onClick={() => handleReturnTagChange(item.id, 'unknown')}
                                    className={`w-5 h-5 rounded-full bg-yellow-400 border-2 transition-all hover:scale-110 ${
                                      itemTags[item.id] === 'unknown'
                                        ? 'border-gray-900 scale-110 shadow-sm ring-1 ring-yellow-200'
                                        : 'border-transparent opacity-30 hover:opacity-60'
                                    }`}
                                    title="Unknown"
                                  />
                                </div>
                                <span
                                  className={`text-[10px] font-bold uppercase tracking-wide ${
                                    !itemTags[item.id]
                                      ? 'text-amber-800'
                                      : itemTags[item.id] === 'defective'
                                      ? 'text-red-700'
                                      : itemTags[item.id] === 'returned'
                                      ? 'text-emerald-700'
                                      : 'text-yellow-800'
                                  }`}
                                >
                                  {itemTags[item.id] || 'Select tag'}
                                </span>
                              </div>
                            )}

                            {isSelected && (
                              <div className="rounded-lg border border-emerald-200 bg-emerald-50/80 px-3 py-1.5 text-right min-w-[84px] flex flex-col justify-center">
                                <span className="text-[10px] font-semibold uppercase tracking-wide text-emerald-700">Refund</span>
                                <span className="text-sm font-bold text-emerald-800">₹{formatNumber(lineRefund)}</span>
                              </div>
                            )}

                            <button
                              type="button"
                              onClick={() => handleRemoveItem(item.id)}
                              className="px-2.5 rounded-lg text-red-600 bg-red-50 border border-red-200 hover:bg-red-100 transition-all flex items-center justify-center"
                              title="Remove item from list"
                            >
                              <Trash2 className="h-4 w-4" />
                            </button>
                          </div>
                        </div>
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

        {/* Right-hand Summary & Bifurcation Block (matches POS & Replacement POS) */}
        <div className="lg:col-span-1 space-y-4">
          <div className="bg-white rounded-2xl shadow-lg border border-gray-100 p-6 lg:sticky lg:top-4">
            <div className="flex items-center gap-2 mb-5 pb-4 border-b border-gray-200">
              <FileText className="h-5 w-5 text-blue-600" />
              <h2 className="text-xl font-bold text-gray-900">Return Summary &amp; Bifurcation</h2>
            </div>

            <div className="space-y-2.5 mb-5">
              {invoice?.store_name && (
                <div className="flex justify-between items-center py-1 border-b border-gray-100">
                  <span className="text-sm font-medium text-gray-600">Store</span>
                  <span className="text-sm font-semibold text-gray-900">{invoice.store_name}</span>
                </div>
              )}
              {involvedCustomerNames.length > 0 && (
                <div className="py-1 flex justify-between items-start gap-2">
                  <span className="text-sm font-medium text-gray-600 shrink-0">
                    {involvedCustomerNames.length > 1 ? `Customers (${involvedCustomerNames.length})` : 'Customer (Ledger)'}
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
                <span className="text-sm font-medium text-gray-600">Items / Total Qty</span>
                <span className="text-sm font-semibold text-gray-900">
                  {selectedLineCount} {selectedLineCount === 1 ? 'line' : 'lines'} · {totalItemsToReturn} Pcs
                </span>
              </div>

              <div className="border-t border-gray-200 pt-3 mt-2 space-y-2">
                <div className="flex justify-between items-center">
                  <span className="text-sm font-medium text-gray-600">Original Price (Purchase Cost)</span>
                  <span className="text-sm font-semibold text-gray-800">
                    {totalOriginalCost > 0 ? `₹${formatNumber(totalOriginalCost)}` : '—'}
                  </span>
                </div>
                <div className="flex justify-between items-center bg-emerald-50 border border-emerald-200 rounded-lg px-3 py-2.5">
                  <span className="text-xs font-semibold text-emerald-900">Refund Credit (Ledger)</span>
                  <span className="text-lg font-bold text-emerald-700">₹{formatNumber(estimatedRefundAmount)}</span>
                </div>
                {refundByCustomer.size > 1 && (
                  <div className="rounded-lg border border-indigo-100 bg-indigo-50/50 p-2.5 space-y-1 text-xs">
                    <div className="font-semibold text-indigo-900">Per-Customer Ledger Credit</div>
                    {Array.from(refundByCustomer.entries()).map(([cname, amt]) => (
                      <div key={cname} className="flex justify-between items-center">
                        <span className="text-indigo-800 truncate pr-2">{cname}</span>
                        <span className="font-bold text-emerald-700 shrink-0">₹{formatNumber(amt)}</span>
                      </div>
                    ))}
                  </div>
                )}
              </div>

              {hasSelectedItems && (
                <div className="rounded-lg bg-slate-50 border border-slate-200 p-3 text-xs text-slate-700 leading-relaxed">
                  <div className="font-semibold text-slate-900 mb-1">How this works:</div>
                  <div>
                    <strong>{totalItemsToReturn}</strong> unit(s) removed from invoice and tagged per condition (<strong>Returned</strong> adds back to stock; <strong>Defective</strong> stays out of stock).{' '}
                    <strong>₹{formatNumber(estimatedRefundAmount)}</strong> credit is posted to{' '}
                    <strong>{invoice?.customer_name || 'customer'}</strong>&apos;s ledger.
                  </div>
                </div>
              )}

              {hasSelectedItems && !allSelectedHaveReturnTag && (
                <p className="text-xs text-amber-800 bg-amber-50 border border-amber-200 rounded-lg px-3 py-2">
                  Select a return tag (green, red, or yellow) for every selected item before processing.
                </p>
              )}
            </div>

            <div className="space-y-2.5">
              <Button
                variant="primary"
                className="w-full h-11 text-sm font-semibold"
                onClick={handleProcessReturn}
                disabled={!hasSelectedItems || !allSelectedHaveReturnTag || processReturnMutation.isPending}
              >
                {processReturnMutation.isPending ? 'Processing...' : 'Return to Stock'}
              </Button>
              <Button
                variant="outline"
                className="w-full"
                onClick={handleReset}
                disabled={processReturnMutation.isPending}
              >
                Reset
              </Button>
            </div>
          </div>
        </div>
      </div>

      {/* Toast Container */}
      <ToastContainer toasts={toasts} onRemove={removeToast} />
    </div>
  );
}
