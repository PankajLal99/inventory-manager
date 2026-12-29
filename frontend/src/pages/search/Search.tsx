import { useState, useEffect, useRef } from 'react';
import { useQuery, keepPreviousData } from '@tanstack/react-query';
import { useNavigate, useSearchParams, useNavigationType } from 'react-router-dom';
import { searchApi, productsApi, catalogApi } from '../../lib/api';
import {
  Search as SearchIcon,
  Package,
  Users,
  FileText,
  ShoppingCart,
  Building2,
  Tag,
  Store,
  Warehouse,
  ShoppingBag,
  Loader2,
  ExternalLink,
  Box,
  Barcode as BarcodeIcon,
  Camera,
  X,
  Image as ImageIcon,
} from 'lucide-react';
import { formatAppDate, formatNumber, sortSupplierBreakdownByDateDesc } from '../../lib/utils';
import ProductName from '../../components/ProductName';
import Input from '../../components/ui/Input';
import Badge from '../../components/ui/Badge';
import Button from '../../components/ui/Button';
import BarcodeScanner from '../../components/BarcodeScanner';
import Modal from '../../components/ui/Modal';
import SearchableSelect from '../../components/ui/SearchableSelect';

interface SearchResults {
  products: any[];
  variants: any[];
  barcodes: any[];
  customers: any[];
  invoices: any[];
  carts: any[];
  suppliers: any[];
  categories: any[];
  brands: any[];
  stores: any[];
  warehouses: any[];
  purchases: any[];
}

const SEARCH_DEBOUNCE_MS = 300;
const SEARCH_UI_STATE_KEY = 'search:ui-state:v1';

const isWrittenToSupplier = (item: any) =>
  item?.tag === 'defective' && Boolean(item?.defective_move_out_info?.moved_out);

const getBarcodeStatusLabel = (item: any) => {
  if (isWrittenToSupplier(item)) return 'Written to Supplier';
  if (item?.tag === 'in-cart' && item?.in_cart_info?.type === 'replacement') {
    return `Locked in Replacement Cart (${item.in_cart_info.cart_number})`;
  }
  if (item?.tag === 'in-cart' && item?.in_cart_info?.type === 'pos') {
    return `In Sale Cart (${item.in_cart_info.cart_number})`;
  }
  return item?.tag_display || item?.tag || 'Unknown';
};

const getBarcodeStatusBadgeClass = (item: any) => {
  if (isWrittenToSupplier(item)) {
    return 'border-purple-200 text-purple-700 bg-purple-50';
  }
  if (item?.tag === 'in-cart') return 'border-indigo-200 text-indigo-700 bg-indigo-50';
  if (item?.tag === 'sold') return 'border-amber-200 text-amber-700 bg-amber-50';
  if (item?.tag === 'defective') return 'border-red-200 text-red-700 bg-red-50';
  if (item?.tag === 'new') return 'border-green-200 text-green-700 bg-green-50';
  if (item?.tag === 'returned') return 'border-blue-200 text-blue-700 bg-blue-50';
  return 'border-gray-200 text-gray-700';
};

type SearchUiState = {
  q: string;
  type: string;
  category: string;
  brand: string;
  productLimit: number;
  showZeroRows: boolean;
  scrollY: number;
};

const normalizeSearchType = (rawType: string | null | undefined): string => {
  const t = String(rawType || '').trim();
  if (!t || t === 'brand' || t === 'category') return 'product';
  return t;
};

const readPersistedSearchUiState = (): SearchUiState | null => {
  if (typeof window === 'undefined') return null;
  try {
    const raw = window.sessionStorage.getItem(SEARCH_UI_STATE_KEY);
    if (!raw) return null;
    const parsed = JSON.parse(raw) as Partial<SearchUiState>;
    return {
      q: typeof parsed.q === 'string' ? parsed.q : '',
      type: normalizeSearchType(parsed.type),
      category: typeof parsed.category === 'string' ? parsed.category : '',
      brand: typeof parsed.brand === 'string' ? parsed.brand : '',
      productLimit:
        typeof parsed.productLimit === 'number' && Number.isFinite(parsed.productLimit)
          ? parsed.productLimit
          : 40,
      showZeroRows: typeof parsed.showZeroRows === 'boolean' ? parsed.showZeroRows : false,
      scrollY:
        typeof parsed.scrollY === 'number' && Number.isFinite(parsed.scrollY) ? parsed.scrollY : 0,
    };
  } catch {
    return null;
  }
};

const buildSearchParams = (q: string, type: string, category = '', brand = '') => {
  const params = new URLSearchParams();
  const trimmed = q.trim();
  if (trimmed) params.set('q', trimmed);
  if (type !== 'product') params.set('type', type);
  if (category) params.set('category', category);
  if (brand) params.set('brand', brand);
  return params;
};

export default function Search() {
  const navigate = useNavigate();
  const navigationType = useNavigationType();
  const [searchParams, setSearchParams] = useSearchParams();
  const persistedRef = useRef<SearchUiState | null>(readPersistedSearchUiState());
  const restoreFromSession = navigationType === 'POP';
  const initialQuery =
    searchParams.get('q') || (restoreFromSession ? persistedRef.current?.q || '' : '');
  const initialType = normalizeSearchType(
    searchParams.get('type') ||
    (restoreFromSession ? persistedRef.current?.type || 'product' : 'product')
  );
  const initialCategory =
    searchParams.get('category') || (restoreFromSession ? persistedRef.current?.category || '' : '');
  const initialBrand =
    searchParams.get('brand') || (restoreFromSession ? persistedRef.current?.brand || '' : '');
  const [inputValue, setInputValue] = useState(initialQuery);
  const [debouncedQuery, setDebouncedQuery] = useState(initialQuery);
  const [searchType, setSearchType] = useState(initialType);
  const [selectedCategory, setSelectedCategory] = useState(initialCategory);
  const [selectedBrand, setSelectedBrand] = useState(initialBrand);
  const [showZeroRows, setShowZeroRows] = useState(() => {
    const persisted = persistedRef.current;
    if (
      restoreFromSession &&
      persisted &&
      persisted.q === initialQuery &&
      persisted.type === initialType
    ) {
      return persisted.showZeroRows;
    }
    return false;
  });
  const [showScanner, setShowScanner] = useState(false);
  const [scanError, setScanError] = useState<string | null>(null);
  const [productLimit, setProductLimit] = useState(() => {
    const persisted = persistedRef.current;
    if (
      restoreFromSession &&
      persisted &&
      persisted.q === initialQuery &&
      persisted.type === initialType
    ) {
      return persisted.productLimit;
    }
    return 40;
  });
  const scrollYRef = useRef<number | null>(null);
  const restoreScrollRef = useRef<number | null>(
    restoreFromSession &&
      persistedRef.current &&
      persistedRef.current.q === initialQuery &&
      persistedRef.current.type === initialType
      ? persistedRef.current.scrollY
      : null
  );
  const [productImagePreview, setProductImagePreview] = useState<{ src: string; title: string } | null>(null);

  // Debounce input so we only search after user stops typing
  useEffect(() => {
    const handler = setTimeout(() => {
      setDebouncedQuery(inputValue);
    }, SEARCH_DEBOUNCE_MS);
    return () => clearTimeout(handler);
  }, [inputValue]);

  // Keep URL in sync so back-navigation restores the active search
  useEffect(() => {
    const next = buildSearchParams(debouncedQuery, searchType, selectedCategory, selectedBrand);
    if (next.toString() !== searchParams.toString()) {
      setSearchParams(next, { replace: true });
    }
  }, [debouncedQuery, searchType, selectedCategory, selectedBrand, searchParams, setSearchParams]);

  // Persist UI state (limit / filters / scroll) for return from result pages
  useEffect(() => {
    if (typeof window === 'undefined') return;
    const snapshot: SearchUiState = {
      q: debouncedQuery.trim(),
      type: searchType,
      category: selectedCategory,
      brand: selectedBrand,
      productLimit,
      showZeroRows,
      scrollY: window.scrollY,
    };
    window.sessionStorage.setItem(SEARCH_UI_STATE_KEY, JSON.stringify(snapshot));
  }, [debouncedQuery, searchType, selectedCategory, selectedBrand, productLimit, showZeroRows]);

  const { data: categoriesResponse, isLoading: categoriesLoading } = useQuery({
    queryKey: ['categories'],
    queryFn: async () => {
      const res = await catalogApi.categories.list();
      return res.data?.results || res.data || [];
    },
    staleTime: 5 * 60_000,
    gcTime: 10 * 60_000,
  });

  const { data: brandsResponse, isLoading: brandsLoading } = useQuery({
    queryKey: ['brands'],
    queryFn: async () => {
      const res = await catalogApi.brands.list();
      return res.data?.results || res.data || [];
    },
    staleTime: 5 * 60_000,
    gcTime: 10 * 60_000,
  });

  const categoryOptions = Array.isArray(categoriesResponse)
    ? categoriesResponse.map((c: any) => ({ id: c.id, name: c.name }))
    : [];
  const brandOptions = Array.isArray(brandsResponse)
    ? brandsResponse.map((b: any) => ({ id: b.id, name: b.name }))
    : [];

  const hasActiveSearch =
    debouncedQuery.trim().length > 0 || Boolean(selectedCategory) || Boolean(selectedBrand);

  const { data, isLoading, error, isFetching } = useQuery<SearchResults>({
    queryKey: [
      'global-search',
      debouncedQuery.trim(),
      searchType,
      selectedCategory,
      selectedBrand,
      productLimit,
      showZeroRows,
    ],
    queryFn: async () => {
      if (!hasActiveSearch) {
        return {
          products: [],
          variants: [],
          barcodes: [],
          customers: [],
          invoices: [],
          carts: [],
          suppliers: [],
          categories: [],
          brands: [],
          stores: [],
          warehouses: [],
          purchases: [],
        };
      }
      const response = await searchApi.search(debouncedQuery, searchType, {
        product_limit: productLimit,
        include_zero_shop_rows: showZeroRows ? 'true' : 'false',
        category: selectedCategory || undefined,
        brand: selectedBrand || undefined,
      } as any);
      return response.data;
    },
    enabled: hasActiveSearch,
    retry: false,
    placeholderData: keepPreviousData,
    // Global client uses gcTime: 0; keep this query cached so back navigation is instant
    staleTime: 60_000,
    gcTime: 5 * 60_000,
  });

  // Sync from URL on browser back/forward (when URL diverges from local state)
  useEffect(() => {
    const urlQuery = searchParams.get('q') || '';
    const urlType = normalizeSearchType(searchParams.get('type') || 'product');
    const urlCategory = searchParams.get('category') || '';
    const urlBrand = searchParams.get('brand') || '';
    if (urlQuery !== debouncedQuery.trim()) {
      setInputValue(urlQuery);
      setDebouncedQuery(urlQuery);
      const persisted = readPersistedSearchUiState();
      if (
        persisted &&
        persisted.q === urlQuery &&
        persisted.type === urlType &&
        persisted.category === urlCategory &&
        persisted.brand === urlBrand
      ) {
        setProductLimit(persisted.productLimit);
        setShowZeroRows(persisted.showZeroRows);
        restoreScrollRef.current = persisted.scrollY;
      } else {
        setProductLimit(40);
        setShowZeroRows(false);
      }
    }
    if (urlType !== searchType) {
      setSearchType(urlType);
    }
    if (urlCategory !== selectedCategory) {
      setSelectedCategory(urlCategory);
    }
    if (urlBrand !== selectedBrand) {
      setSelectedBrand(urlBrand);
    }
  }, [searchParams]);

  // Restore scroll position after "Load more" / "Show all" finish loading (so we restore once new data is in the DOM)
  useEffect(() => {
    if (scrollYRef.current === null || isFetching || !data) return;
    const saved = scrollYRef.current;
    scrollYRef.current = null;
    const id = requestAnimationFrame(() => {
      requestAnimationFrame(() => {
        window.scrollTo(0, saved);
      });
    });
    return () => cancelAnimationFrame(id);
  }, [data, isFetching]);

  // Restore scroll after returning from a result (once results are available)
  useEffect(() => {
    if (restoreScrollRef.current === null || isFetching || !data) return;
    const saved = restoreScrollRef.current;
    restoreScrollRef.current = null;
    const id = requestAnimationFrame(() => {
      requestAnimationFrame(() => {
        window.scrollTo(0, saved);
      });
    });
    return () => cancelAnimationFrame(id);
  }, [data, isFetching]);

  const handleSearch = (e: React.FormEvent) => {
    e.preventDefault();
    const q = inputValue.trim();
    setDebouncedQuery(q);
    setSearchParams(buildSearchParams(q, searchType, selectedCategory, selectedBrand), { replace: true });
  };

  const handleTypeChange = (type: string) => {
    setSearchType(type);
    setProductLimit(40);
    if (debouncedQuery.trim() || selectedCategory || selectedBrand) {
      setSearchParams(buildSearchParams(debouncedQuery, type, selectedCategory, selectedBrand), { replace: true });
    }
  };

  const handleCategoryChange = (categoryId: string) => {
    setSelectedCategory(categoryId);
    setProductLimit(40);
    const nextType = categoryId && searchType !== 'all' && searchType !== 'product' ? 'product' : searchType;
    if (nextType !== searchType) setSearchType(nextType);
    setSearchParams(buildSearchParams(debouncedQuery, nextType, categoryId, selectedBrand), { replace: true });
  };

  const handleBrandChange = (brandId: string) => {
    setSelectedBrand(brandId);
    setProductLimit(40);
    const nextType = brandId && searchType !== 'all' && searchType !== 'product' ? 'product' : searchType;
    if (nextType !== searchType) setSearchType(nextType);
    setSearchParams(buildSearchParams(debouncedQuery, nextType, selectedCategory, brandId), { replace: true });
  };

  const handleClearSearch = () => {
    setInputValue('');
    setDebouncedQuery('');
    setSelectedCategory('');
    setSelectedBrand('');
    setProductLimit(40);
    setShowZeroRows(false);
    setSearchParams(buildSearchParams('', searchType, '', ''), { replace: true });
    if (typeof window !== 'undefined') {
      window.sessionStorage.removeItem(SEARCH_UI_STATE_KEY);
    }
  };

  const navigateToResult = (path: string) => {
    const q = debouncedQuery.trim();
    // Ensure the search URL is current before leaving so Back lands on the same query
    setSearchParams(buildSearchParams(q, searchType, selectedCategory, selectedBrand), { replace: true });
    if (typeof window !== 'undefined') {
      const snapshot: SearchUiState = {
        q,
        type: searchType,
        category: selectedCategory,
        brand: selectedBrand,
        productLimit,
        showZeroRows,
        scrollY: window.scrollY,
      };
      window.sessionStorage.setItem(SEARCH_UI_STATE_KEY, JSON.stringify(snapshot));
    }
    navigate(path);
  };

  const handleBarcodeScan = async (barcode: string) => {
    if (!barcode || !barcode.trim()) return;

    const trimmedBarcode = barcode.trim();
    setScanError(null);

    try {
      // Use barcode_only=true to only search in Barcode table, not Product SKU
      const barcodeResponse = await productsApi.byBarcode(trimmedBarcode, true);

      if (barcodeResponse.data && barcodeResponse.data.id) {
        // Product found - navigate to product page
        navigateToResult(`/products/${barcodeResponse.data.id}`);
        setShowScanner(false);
      } else {
        // Product not found - update search query to search for the barcode
        setInputValue(trimmedBarcode);
        setDebouncedQuery(trimmedBarcode);
        setSearchParams({ q: trimmedBarcode });
        setShowScanner(false);
      }
    } catch (error: any) {
      // If barcode not found, try searching for it in the search query
      if (error?.response?.status === 404) {
        setInputValue(trimmedBarcode);
        setDebouncedQuery(trimmedBarcode);
        setSearchParams({ q: trimmedBarcode });
        setShowScanner(false);
      } else {
        const errorMsg = error?.response?.data?.message || error?.response?.data?.error || error?.message || 'Failed to process barcode scan';
        setScanError(errorMsg);
        // Clear error after 5 seconds
        setTimeout(() => {
          setScanError(null);
        }, 5000);
      }
    }
  };

  const totalResults = data
    ? Object.values(data).reduce((sum, arr) => sum + arr.length, 0)
    : 0;

  const ResultSection = ({
    title,
    icon: Icon,
    items,
    onItemClick,
    getItemLabel,
    getItemSubLabel,
    getItemBadge,
    customRender,
  }: {
    title: string;
    icon: any;
    items: any[];
    onItemClick: (item: any) => void;
    getItemLabel: (item: any) => string;
    getItemSubLabel?: (item: any) => string;
    getItemBadge?: (item: any) => string;
    customRender?: (item: any, idx: number) => React.ReactNode;
  }) => {
    if (!items || items.length === 0) return null;

    return (
      <div className="mb-8">
        <div className="flex items-center gap-2 mb-4">
          <Icon className="h-5 w-5 text-gray-600" />
          <h2 className="text-lg font-semibold text-gray-900">{title}</h2>
          <Badge variant="secondary">{items.length}</Badge>
        </div>
        <div className="grid gap-3">
          {items.map((item, idx) => {
            if (customRender) {
              return customRender(item, idx);
            }
            return (
              <div
                key={idx}
                onClick={() => onItemClick(item)}
                className="p-4 bg-white border border-gray-200 rounded-lg hover:border-blue-500 hover:shadow-md transition-all cursor-pointer group"
              >
                <div className="flex items-start justify-between">
                  <div className="flex-1">
                    <div className="flex items-center gap-2 mb-1">
                      <h3 className="font-medium text-gray-900 group-hover:text-blue-600">
                        {getItemLabel(item)}
                      </h3>
                      {getItemBadge && (
                        <Badge variant="outline" className="text-xs">
                          {getItemBadge(item)}
                        </Badge>
                      )}
                    </div>
                    {getItemSubLabel && (
                      <p className="text-sm text-gray-600 mt-1">{getItemSubLabel(item)}</p>
                    )}
                  </div>
                  <ExternalLink className="h-4 w-4 text-gray-400 group-hover:text-blue-600 transition-colors flex-shrink-0 ml-2" />
                </div>
              </div>
            );
          })}
        </div>
      </div>
    );
  };

  return (
    <div className="max-w-6xl mx-auto">
      <div className="mb-8">
        <h1 className="text-2xl font-bold text-gray-900 mb-2">Global Search</h1>
        <p className="text-gray-600">Search across all products, customers, invoices, and more</p>
      </div>

      <form onSubmit={handleSearch} className="mb-8">
        <div className="flex gap-2 mb-4">
          <div className="relative flex-1">
            <SearchIcon className="absolute left-4 top-1/2 transform -translate-y-1/2 h-5 w-5 text-gray-400" />
            <Input
              type="text"
              placeholder="Search products, customers, invoices, SKUs, barcodes..."
              value={inputValue}
              onChange={(e) => setInputValue(e.target.value)}
              className="pl-12 pr-12 py-3 text-lg"
              autoFocus
            />
            {inputValue.trim() && (
              <button
                type="button"
                onClick={handleClearSearch}
                className="absolute right-2 sm:right-3 top-1/2 -translate-y-1/2 p-2.5 sm:p-1.5 rounded-md text-gray-400 hover:text-gray-600 hover:bg-gray-100 transition-colors"
                aria-label="Clear search"
                title="Clear"
              >
                <X className="h-5 w-5 sm:h-4 sm:w-4" />
              </button>
            )}
          </div>
          <Button
            type="button"
            onClick={() => setShowScanner(true)}
            variant="outline"
            className="px-4"
            title="Scan barcode"
          >
            <Camera className="h-5 w-5" />
          </Button>
        </div>

        <div className="space-y-3 bg-gray-50 p-4 rounded-lg border border-gray-100">
          <div className="flex flex-wrap gap-4 items-center">
            <span className="text-sm font-medium text-gray-700">Search for:</span>
            <div className="flex flex-wrap gap-x-6 gap-y-2">
              {[
                { id: 'all', label: 'All' },
                { id: 'product', label: 'Product search' },
                { id: 'barcode', label: 'Barcode Search' },
                { id: 'barcode_status', label: 'Barcode Status Search' },
                { id: 'sku', label: 'SKU Search' },
                { id: 'customer', label: 'Customer Search' },
              ].map((type) => (
                <label key={type.id} className="flex items-center gap-2 cursor-pointer group">
                  <input
                    type="radio"
                    name="searchType"
                    value={type.id}
                    checked={searchType === type.id}
                    onChange={() => handleTypeChange(type.id)}
                    className="w-4 h-4 text-blue-600 border-gray-300 focus:ring-blue-500 cursor-pointer"
                  />
                  <span className={`text-sm ${searchType === type.id ? 'text-blue-600 font-semibold' : 'text-gray-600'} group-hover:text-blue-500 transition-colors`}>
                    {type.label}
                  </span>
                </label>
              ))}
            </div>
          </div>

          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 pt-2 border-t border-gray-200/70">
            <SearchableSelect
              label="Product Category"
              options={categoryOptions}
              value={selectedCategory}
              onChange={handleCategoryChange}
              placeholder="All Categories"
              searchPlaceholder="Search category..."
              loading={categoriesLoading}
            />
            <SearchableSelect
              label="Brand"
              options={brandOptions}
              value={selectedBrand}
              onChange={handleBrandChange}
              placeholder="All Brands"
              searchPlaceholder="Search brand..."
              loading={brandsLoading}
            />
          </div>
        </div>
      </form>


      {scanError && (
        <div className="mb-4 p-3 bg-red-50 border border-red-200 rounded-lg">
          <p className="text-sm text-red-600">{scanError}</p>
        </div>
      )}

      {showScanner && (
        <div className="mb-8">
          <BarcodeScanner
            isOpen={showScanner}
            continuous={true}
            onScan={handleBarcodeScan}
            onClose={() => {
              setShowScanner(false);
              setScanError(null);
            }}
          />
        </div>
      )}

      {isLoading && (
        <div className="flex items-center justify-center py-12">
          <Loader2 className="h-8 w-8 animate-spin text-blue-600" />
          <span className="ml-3 text-gray-600">Searching...</span>
        </div>
      )}

      {error && (
        <div className="p-4 bg-red-50 border border-red-200 rounded-lg">
          <p className="text-red-600">Error searching. Please try again.</p>
        </div>
      )}

      {!isLoading && !error && hasActiveSearch && (
        <>
          {totalResults === 0 ? (
            <div className="text-center py-12">
              <SearchIcon className="h-12 w-12 text-gray-300 mx-auto mb-4" />
              <p className="text-gray-600">
                {debouncedQuery.trim()
                  ? `No results found for "${debouncedQuery}"`
                  : 'No matching products found for the selected filter'}
              </p>
            </div>
          ) : (
            <div className="mb-4">
              <p className="text-sm text-gray-600">
                Found <span className="font-semibold">{totalResults}</span> result{totalResults !== 1 ? 's' : ''}
                {debouncedQuery.trim() ? ` for "${debouncedQuery}"` : ''}
              </p>
            </div>
          )}

          {data && (
            <div>
              {/* Products section - shown first and prioritized */}
              <>
                  <ResultSection
                    title="Products"
                    icon={Package}
                    items={data.products || []}
                    onItemClick={(item) => {
                      // Navigate to product detail page (same as barcode scan)
                      navigateToResult(`/products/${item.id}`);
                    }}
                    getItemLabel={(item) => item.name}
                    getItemSubLabel={(item) => {
                      const parts = [];
                      // Show Brand
                      if (item.brand_name) parts.push(`Brand: ${item.brand_name}`);
                      // Show Category
                      if (item.category_name) parts.push(`Category: ${item.category_name}`);
                      const breakdown = sortSupplierBreakdownByDateDesc(item.supplier_breakdown);
                      const totalFromTable = breakdown.reduce(
                        (sum: number, s: any) =>
                          sum + (Number(s.warehouse_available ?? s.warehouse_stock) || 0) + (Number(s.shop_barcode_count ?? s.shop_stock) || 0),
                        0
                      );
                      const total =
                        breakdown.length > 0
                          ? totalFromTable
                          : (Number(item.warehouse_stock) || 0) + (Number(item.available_quantity) || 0);
                      parts.push(`Warehouse + Available: ${formatNumber(total, 2)}`);
                      return parts.length > 0 ? parts.join(' | ') : 'No details available';
                    }}
                    getItemBadge={(item) => item.is_active ? 'Active' : 'Inactive'}
                    customRender={(item, idx) => {
                      const breakdown = sortSupplierBreakdownByDateDesc(item.supplier_breakdown);
                      const maxSellingPriceFromBreakdown = breakdown.reduce((max: number, s: any) => {
                        const val = Number(s.selling_price_value ?? 0) || 0;
                        return val > max ? val : max;
                      }, 0);
                      const maxPurchasePriceFromBreakdown = breakdown.reduce((max: number, s: any) => {
                        const raw = s.purchase_price_value ?? s.purchase_price ?? s.price;
                        const cleaned = typeof raw === 'string' ? raw.replace(/[^0-9.-]/g, '') : raw;
                        const val = Number(cleaned);
                        if (Number.isNaN(val)) return max;
                        return val > max ? val : max;
                      }, 0);
                      const parsedSellingPrice = Number(item.selling_price);
                      const parsedPurchasePrice = Number(item.purchase_price);
                      const hasSellingPrice =
                        item.selling_price !== null &&
                        item.selling_price !== undefined &&
                        item.selling_price !== '' &&
                        !Number.isNaN(parsedSellingPrice);
                      const hasPurchasePrice =
                        item.purchase_price !== null &&
                        item.purchase_price !== undefined &&
                        item.purchase_price !== '' &&
                        !Number.isNaN(parsedPurchasePrice);
                      // Top-right price should prefer max selling price from all purchase rows.
                      const price = maxSellingPriceFromBreakdown > 0
                        ? maxSellingPriceFromBreakdown
                        : (
                            hasSellingPrice
                              ? parsedSellingPrice
                              : (hasPurchasePrice ? parsedPurchasePrice : (maxPurchasePriceFromBreakdown > 0 ? maxPurchasePriceFromBreakdown : null))
                          );
                      const hasPrice = price !== null && price !== undefined;
                      const priceDisplay = hasPrice ? `₹${formatNumber(price)}` : 'N/A';

                      // Warehouse + Available = sum of (Whse + Shop Qty) from table so total matches the breakdown
                      const totalFromTable = breakdown.reduce(
                        (sum: number, s: any) =>
                          sum + (Number(s.warehouse_available ?? s.warehouse_stock) || 0) + (Number(s.shop_barcode_count ?? s.shop_stock) || 0),
                        0
                      );
                      const warehousePlusAvailable =
                        breakdown.length > 0
                          ? formatNumber(totalFromTable, 2)
                          : formatNumber(
                              (Number(item.warehouse_stock) || 0) + (Number(item.available_quantity) || 0),
                              2
                            );

                      return (
                        <div
                          key={idx}
                          onClick={() => navigateToResult(`/products/${item.id}`)}
                          className="p-3 bg-white border border-gray-200 rounded-lg hover:border-blue-500 hover:shadow-md transition-all cursor-pointer group"
                        >
                          <div className="flex items-start justify-between gap-4">
                            <div className="flex-1 min-w-0">
                              <div className="flex items-start gap-2 mb-2">
                                <div className="flex-1 min-w-0">
                                  <ProductName as="h3"
                                    className="font-medium text-gray-900 group-hover:text-blue-600 block sm:inline"
                                    
                                   name={item.name} />
                                  {(item.brand_name || item.category_name) && (
                                    <span className="hidden md:inline-flex items-center text-sm text-gray-500 ml-2 font-normal">
                                      {item.brand_name && <span>{item.brand_name}</span>}
                                      {item.brand_name && item.category_name && <span className="mx-1.5 text-gray-300">|</span>}
                                      {item.category_name && <span>{item.category_name}</span>}
                                    </span>
                                  )}
                                </div>
                                {item.is_active ? (
                                  <Badge variant="outline" className="text-xs shrink-0">
                                    Active
                                  </Badge>
                                ) : (
                                  <Badge variant="outline" className="text-xs shrink-0">
                                    Inactive
                                  </Badge>
                                )}
                              </div>

                              {/* Desktop/Tablet Details List (Mobile hidden) */}
                              <div className="md:hidden flex flex-wrap gap-x-3 gap-y-1 text-sm text-gray-600 mb-2">
                                {item.brand_name && <span>{item.brand_name}</span>}
                                {item.category_name && <span>{item.category_name}</span>}
                              </div>

                            </div>
                            <div className="flex flex-col items-end gap-1 flex-shrink-0 pt-0.5">
                              <div className="flex items-center gap-3">
                                <div className="text-right">
                                  <div className={`text-xl font-bold leading-none ${hasPrice ? 'text-green-600 group-hover:text-green-700' : 'text-gray-400 group-hover:text-gray-500'}`}>
                                    {priceDisplay}
                                  </div>
                                </div>
                                <div className="text-right">
                                  <div className="text-[10px] font-bold text-gray-400 uppercase tracking-wider leading-none">QTY</div>
                                  <div className="text-xl font-bold text-indigo-600 group-hover:text-indigo-700 leading-none">
                                    {warehousePlusAvailable}
                                  </div>
                                </div>
                              </div>
                              <div className="flex items-center gap-0.5 mt-auto">
                                {item.image ? (
                                  <button
                                    type="button"
                                    onClick={(e) => {
                                      e.stopPropagation();
                                      setProductImagePreview({ src: item.image, title: item.name });
                                    }}
                                    className="p-2 rounded-lg text-gray-500 hover:text-blue-600 hover:bg-blue-50 transition-colors"
                                    title="View product picture"
                                    aria-label="View product picture"
                                  >
                                    <ImageIcon className="h-5 w-5" />
                                  </button>
                                ) : null}
                                <ExternalLink className="h-4 w-4 text-gray-400 group-hover:text-blue-600 transition-colors" />
                              </div>
                            </div>
                          </div>

                          {/* Supplier Breakdown Table */}
                          {breakdown.length > 0 && (
                            <div className="mt-4 overflow-x-auto border border-gray-100 rounded-md">
                              <div className="flex items-center justify-between px-3 py-2 bg-gray-50 border-b border-gray-100">
                                <div className="text-[10px] font-bold text-gray-500 uppercase tracking-wider">
                                  Supplier breakdown
                                </div>
                                <label
                                  className="flex items-center gap-2 text-[11px] font-medium text-gray-700 select-none cursor-pointer"
                                  onClick={(e) => e.stopPropagation()}
                                >
                                  <input
                                    type="checkbox"
                                    checked={showZeroRows}
                                    onChange={(e) => setShowZeroRows(e.target.checked)}
                                    className="h-3.5 w-3.5 rounded border-gray-300 text-blue-600 focus:ring-blue-600"
                                  />
                                  Show zero rows
                                </label>
                              </div>
                              <table className="min-w-full divide-y divide-gray-100">
                                <thead className="bg-gray-50">
                                  <tr>
                                    <th className="px-3 py-2 text-left text-[10px] font-bold text-gray-500 uppercase tracking-wider align-middle whitespace-nowrap">Supplier</th>
                                    <th className="px-3 py-2 text-left text-[10px] font-bold text-gray-500 uppercase tracking-wider align-middle whitespace-nowrap">Purchase date</th>
                                    <th className="px-3 py-2 text-right text-[10px] font-bold text-gray-500 uppercase tracking-wider align-middle whitespace-nowrap">Whse</th>
                                    <th className="px-3 py-2 text-right text-[10px] font-bold text-gray-500 uppercase tracking-wider align-middle whitespace-nowrap">Available</th>
                                    <th className="px-3 py-2 text-left text-[10px] font-bold text-gray-500 uppercase tracking-wider align-middle whitespace-nowrap">Purchase Price</th>
                                    <th className="px-3 py-2 text-left text-[10px] font-bold text-gray-500 uppercase tracking-wider align-middle whitespace-nowrap">Selling Price</th>
                                  </tr>
                                </thead>
                                <tbody className="bg-white divide-y divide-gray-50">
                                  {breakdown.map((s: any, sIdx: number) => (
                                    <tr key={sIdx} className="hover:bg-gray-50 transition-colors">
                                      <td className="px-3 py-2 whitespace-nowrap text-xs font-medium text-gray-900 truncate max-w-[120px] align-middle">{s.supplier}</td>
                                      <td className="px-3 py-2 whitespace-nowrap text-xs text-gray-600 align-middle">{s.purchase_date ?? '—'}</td>
                                      <td className="px-3 py-2 whitespace-nowrap text-xs text-right text-gray-600 font-semibold align-middle">{formatNumber(s.warehouse_available ?? s.warehouse_stock, 2)}</td>
                                      <td className="px-3 py-2 whitespace-nowrap text-xs text-right text-blue-600 font-semibold align-middle">{formatNumber(s.shop_barcode_count ?? s.shop_stock, 2)}</td>
                                      <td className="px-3 py-2 whitespace-nowrap text-xs text-gray-700 font-medium align-middle">{s.price}</td>
                                      <td className="px-3 py-2 whitespace-nowrap text-xs text-green-600 font-medium align-middle">{s.selling_price ?? '—'}</td>
                                    </tr>
                                  ))}
                                </tbody>
                              </table>
                            </div>
                          )}

                          {/* Fallback to simple breakdown if supplier_breakdown missing */}
                          {!item.supplier_breakdown && (item.stock_bifurcation || item.price_bifurcation) && (
                            <div className="space-y-0.5 mt-2">
                              {item.stock_bifurcation && (
                                <div className="text-sm font-medium text-blue-600">
                                  Stock: {item.stock_bifurcation}
                                </div>
                              )}
                              {item.price_bifurcation && (
                                <div className="text-sm font-medium text-green-600">
                                  Price: {item.price_bifurcation}
                                </div>
                              )}
                            </div>
                          )}
                        </div>
                      );
                    }}
                  />
                  {(searchType === 'all' || searchType === 'product') &&
                    productLimit > 0 &&
                    productLimit < 500 &&
                    (data.products || []).length >= productLimit && (
                      <div className="flex flex-wrap items-center gap-2 mt-3">
                        <Button
                          variant="outline"
                          size="sm"
                          type="button"
                          onClick={() => {
                            scrollYRef.current = window.scrollY;
                            setProductLimit((prev) => Math.min(prev + 50, 500));
                          }}
                          disabled={isFetching}
                        >
                          {isFetching ? (
                            <>
                              <Loader2 className="h-4 w-4 animate-spin mr-1.5" />
                              Loading…
                            </>
                          ) : (
                            'Load 50 more'
                          )}
                        </Button>
                        <Button
                          variant="outline"
                          size="sm"
                          type="button"
                          onClick={() => {
                            scrollYRef.current = window.scrollY;
                            setProductLimit(0);
                          }}
                          disabled={isFetching}
                        >
                          Show all
                        </Button>
                      </div>
                    )}
                </>

              <ResultSection
                title="Product Variants"
                icon={Box}
                items={data.variants}
                onItemClick={(item) => navigateToResult(`/products/${item.product}`)}
                getItemLabel={(item) => item.name}
                getItemSubLabel={(item) => `SKU: ${item.sku}`}
              />

              {/* Barcodes: show all matching barcodes with current status; if sold, show invoice detail */}
              <ResultSection
                title="Barcodes"
                icon={BarcodeIcon}
                items={data.barcodes || []}
                onItemClick={(item) => {
                  if (item.invoice_id) {
                    navigateToResult(`/invoices/${item.invoice_id}`);
                  } else if (item.product) {
                    navigateToResult(`/products/${item.product}`);
                  }
                }}
                getItemLabel={(item) => item.short_code || item.barcode || 'N/A'}
                getItemSubLabel={(item) => {
                  const parts = [];
                  parts.push(`Status: ${getBarcodeStatusLabel(item)}`);
                  if (isWrittenToSupplier(item) && item.defective_move_out_info?.move_out_number) {
                    parts.push(`Move-out: ${item.defective_move_out_info.move_out_number}`);
                  }
                  if (item.invoice_number) parts.push(`Invoice: ${item.invoice_number}`);
                  if (item.product) parts.push(`Product ID: ${item.product}`);
                  return parts.join(' | ');
                }}
                getItemBadge={(item) => getBarcodeStatusLabel(item)}
                customRender={(item, idx) => (
                  <div
                    key={idx}
                    onClick={() => {
                      if (item.invoice_id) {
                        navigateToResult(`/invoices/${item.invoice_id}`);
                      } else if (item.product) {
                        navigateToResult(`/products/${item.product}`);
                      }
                    }}
                    className="p-4 bg-white border border-gray-200 rounded-lg hover:border-blue-500 hover:shadow-md transition-all cursor-pointer group"
                  >
                    <div className="flex items-start justify-between gap-4">
                      <div className="flex-1 min-w-0">
                        <div className="flex flex-wrap items-center gap-2 mb-2">
                          <h3 className="font-medium text-gray-900 group-hover:text-blue-600">
                            {item.short_code || item.barcode || 'N/A'}
                          </h3>
                          {item.short_code && item.barcode && item.short_code !== item.barcode && (
                            <span className="text-xs font-mono text-gray-400">{item.barcode}</span>
                          )}
                          <Badge
                            variant="outline"
                            className={`text-xs ${getBarcodeStatusBadgeClass(item)}`}
                          >
                            {getBarcodeStatusLabel(item)}
                          </Badge>
                          {item.replacement_summary && (
                            <Badge variant="outline" className="text-xs border-indigo-200 text-indigo-700 bg-indigo-50">
                              Replaced ({item.replacement_summary.return_tag || item.replacement_summary.replacement_mode || 'return'})
                            </Badge>
                          )}
                        </div>
                        {item.product_name && (
                          <p className="text-sm font-medium text-gray-800 mb-2">
                            <ProductName name={item.product_name} />
                            {item.product_sku ? <span className="text-xs text-gray-500 ml-2 font-mono">({item.product_sku})</span> : null}
                          </p>
                        )}

                        {/* Purchase summary (always shown if available) */}
                        {(item.purchase_date || item.supplier_name || item.purchase_price != null) && (
                          <div className="mt-2 pt-2 border-t border-gray-100 grid grid-cols-1 sm:grid-cols-3 gap-x-4 gap-y-1 text-xs">
                            <div>
                              <span className="text-gray-400 font-medium">Purchased: </span>
                              <span className="text-gray-700 font-semibold">
                                {item.purchase_date
                                  ? formatAppDate(item.purchase_date, { includeTime: false, empty: '—' })
                                  : '—'}
                              </span>
                            </div>
                            {item.supplier_name && (
                              <div className="truncate">
                                <span className="text-gray-400 font-medium">Supplier: </span>
                                <span className="text-gray-700 font-semibold">{item.supplier_name}</span>
                              </div>
                            )}
                            {item.purchase_price != null && (
                              <div>
                                <span className="text-gray-400 font-medium">Cost: </span>
                                <span className="text-gray-700 font-semibold">₹{formatNumber(item.purchase_price)}</span>
                              </div>
                            )}
                          </div>
                        )}

                        {/* Chronological history (sales + replacements merged, latest on top) */}
                        {(() => {
                          const sales: any[] =
                            Array.isArray(item.sale_history) && item.sale_history.length > 0
                              ? item.sale_history
                              : item.sale_summary
                                ? [item.sale_summary]
                                : item.tag === 'sold' && (item.invoice_number || item.invoice_id)
                                  ? [{
                                      invoice_id: item.invoice_id,
                                      invoice_number: item.invoice_number,
                                      sold_date: item.invoice_date,
                                      customer_name: item.customer_name,
                                      invoice_type_display: item.invoice_type_display,
                                      sold_price: item.sold_price,
                                    }]
                                  : [];
                          const repls: any[] =
                            Array.isArray(item.replacement_history) && item.replacement_history.length > 0
                              ? item.replacement_history
                              : item.replacement_summary
                                ? [item.replacement_summary]
                                : [];

                          const toLocalDateKey = (val: string | null | undefined): string => {
                            if (!val) return '';
                            if (/^\d{4}-\d{2}-\d{2}$/.test(val)) return val;
                            const dt = new Date(val);
                            if (Number.isNaN(dt.getTime())) return '';
                            const y = dt.getFullYear();
                            const m = String(dt.getMonth() + 1).padStart(2, '0');
                            const d = String(dt.getDate()).padStart(2, '0');
                            return `${y}-${m}-${d}`;
                          };

                          const timeline = [
                            ...sales.map((s: any) => ({
                              kind: 'sale' as const,
                              dateKey: toLocalDateKey(s.sold_date),
                              invId: Number(s.invoice_id || 0),
                              data: s,
                            })),
                            ...repls.map((r: any) => ({
                              kind: 'replacement' as const,
                              dateKey: toLocalDateKey(r.replacement_date || r.created_at),
                              invId: Number(r.invoice_id || 0),
                              data: r,
                            })),
                          ].sort((a, b) => {
                            if (a.dateKey !== b.dateKey) {
                              return b.dateKey.localeCompare(a.dateKey);
                            }
                            return b.invId - a.invId;
                          });

                          if (!timeline.length) return null;
                          return (
                            <div className="mt-2 pt-2 border-t border-gray-100 space-y-1.5">
                              {timeline.map((ev, idx) => {
                                if (ev.kind === 'sale') {
                                  const sale = ev.data;
                                  return (
                                    <div
                                      key={`sale-${sale.invoice_id || sale.invoice_number || idx}`}
                                      className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-x-4 gap-y-1 text-xs bg-amber-50/50 rounded-md px-2.5 py-2"
                                    >
                                      <div>
                                        <span className="text-gray-500 font-medium">Sold Invoice: </span>
                                        <button
                                          type="button"
                                          onClick={(e) => {
                                            e.stopPropagation();
                                            if (sale.invoice_id) navigateToResult(`/invoices/${sale.invoice_id}`);
                                          }}
                                          className="font-semibold text-blue-600 hover:underline"
                                        >
                                          {sale.invoice_number || `#${sale.invoice_id}`}
                                        </button>
                                      </div>
                                      <div>
                                        <span className="text-gray-500 font-medium">Sold Date: </span>
                                        <span className="text-gray-800 font-semibold">
                                          {sale.sold_date ? formatAppDate(sale.sold_date, { includeTime: false, empty: '—' }) : '—'}
                                        </span>
                                      </div>
                                      <div className="truncate">
                                        <span className="text-gray-500 font-medium">Sold To: </span>
                                        <span className="text-gray-800 font-semibold">{sale.customer_name || 'Walk-in'}</span>
                                      </div>
                                      <div>
                                        <span className="text-gray-500 font-medium">Sold Price: </span>
                                        <span className="text-gray-800 font-semibold">
                                          {sale.sold_price != null ? `₹${formatNumber(sale.sold_price)}` : '—'}
                                          {sale.invoice_type_display ? ` (${sale.invoice_type_display})` : ''}
                                        </span>
                                      </div>
                                    </div>
                                  );
                                }
                                const rep = ev.data;
                                return (
                                  <div
                                    key={`repl-${rep.invoice_id || rep.invoice_number || idx}`}
                                    className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-x-4 gap-y-1 text-xs bg-indigo-50/70 border border-indigo-100 rounded-md px-2.5 py-2"
                                  >
                                    <div>
                                      <span className="text-indigo-600 font-medium">Replaced Inv: </span>
                                      <button
                                        type="button"
                                        onClick={(e) => {
                                          e.stopPropagation();
                                          navigateToResult(`/invoices/${rep.invoice_id}`);
                                        }}
                                        className="font-semibold text-indigo-800 hover:underline"
                                      >
                                        {rep.invoice_number}
                                      </button>
                                    </div>
                                    <div>
                                      <span className="text-indigo-600 font-medium">Replaced Date: </span>
                                      <span className="text-indigo-950 font-semibold">
                                        {rep.replacement_date
                                          ? formatAppDate(rep.replacement_date, { includeTime: false, empty: '—' })
                                          : '—'}
                                      </span>
                                    </div>
                                    <div className="truncate">
                                      <span className="text-indigo-600 font-medium">Return By / Ledger: </span>
                                      <span className="text-indigo-950 font-semibold">
                                        {rep.customer_name || '—'}
                                      </span>
                                    </div>
                                    <div>
                                      <span className="text-indigo-600 font-medium">Accepted: </span>
                                      <span className="text-indigo-950 font-semibold">
                                        {rep.accepted_return_price != null
                                          ? `₹${formatNumber(rep.accepted_return_price)}`
                                          : '—'}
                                        {rep.return_tag ? ` · ${rep.return_tag}` : ''}
                                      </span>
                                    </div>
                                  </div>
                                );
                              })}
                            </div>
                          );
                        })()}

                        {/* In-Cart lock info */}
                        {item.tag === 'in-cart' && item.in_cart_info && (
                          <div className="mt-2 text-xs bg-blue-50 border border-blue-100 rounded-md px-2.5 py-2 text-blue-900 space-y-1">
                            <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
                              <span>
                                <span className="font-semibold">
                                  {item.in_cart_info.type === 'replacement' ? 'Locked in Replacement Cart: ' : 'Locked in Sale Cart: '}
                                </span>
                                <span className="font-mono font-semibold">{item.in_cart_info.cart_number}</span>
                                {item.in_cart_info.username ? ` (by ${item.in_cart_info.username})` : ''}
                              </span>
                              {item.in_cart_info.status && (
                                <span className="px-1.5 py-0.5 rounded bg-blue-100 text-blue-800 font-medium capitalize">
                                  {item.in_cart_info.status}
                                  {item.in_cart_info.locked ? ' · Locked' : ''}
                                </span>
                              )}
                            </div>
                            <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-blue-800">
                              {item.in_cart_info.customer_name && (
                                <span>
                                  <span className="text-blue-600 font-medium">Customer: </span>
                                  <span className="font-semibold">{item.in_cart_info.customer_name}</span>
                                </span>
                              )}
                              {item.in_cart_info.store_name && (
                                <span>
                                  <span className="text-blue-600 font-medium">Store: </span>
                                  <span className="font-medium">{item.in_cart_info.store_name}</span>
                                </span>
                              )}
                              {item.in_cart_info.items_count != null && (
                                <span>
                                  <span className="text-blue-600 font-medium">Items: </span>
                                  <span className="font-medium">{item.in_cart_info.items_count}</span>
                                </span>
                              )}
                              {item.in_cart_info.created_at && (
                                <span>
                                  <span className="text-blue-600 font-medium">Created: </span>
                                  <span className="font-medium">
                                    {formatAppDate(item.in_cart_info.created_at, { includeTime: true, empty: '—' })}
                                  </span>
                                </span>
                              )}
                              {item.in_cart_info.last_active_at && (
                                <span>
                                  <span className="text-blue-600 font-medium">Last active: </span>
                                  <span className="font-semibold">
                                    {formatAppDate(item.in_cart_info.last_active_at, { includeTime: true, empty: '—' })}
                                  </span>
                                </span>
                              )}
                            </div>
                          </div>
                        )}
                        {isWrittenToSupplier(item) && (
                          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-y-2 gap-x-4 text-sm mt-3">
                            {item.defective_move_out_info?.move_out_number && (
                              <div className="flex items-center gap-2">
                                <span className="text-gray-400 font-medium">Move-out:</span>
                                <span className="font-semibold text-purple-700">
                                  {item.defective_move_out_info.move_out_number}
                                </span>
                              </div>
                            )}
                            {item.defective_move_out_info?.sent_date && (
                              <div className="flex items-center gap-2">
                                <span className="text-gray-400 font-medium">Sent:</span>
                                <span className="text-gray-700 font-medium">
                                  {formatAppDate(item.defective_move_out_info.sent_date, { includeTime: false, empty: '' })}
                                </span>
                              </div>
                            )}
                            {item.product && (
                              <div className="flex items-center gap-2">
                                <span className="text-gray-400 font-medium whitespace-nowrap">Product ID:</span>
                                <span className="text-gray-600">{item.product}</span>
                              </div>
                            )}
                          </div>
                        )}
                        {/* Non-sold: show status only (defective, fresh/new, returned, etc.) */}
                        {item.tag !== 'sold' && !isWrittenToSupplier(item) && item.tag_display && (
                          <p className="text-sm text-gray-600 mt-1">
                            Current status: {item.tag_display}
                            {item.product && ` · Product ID: ${item.product}`}
                          </p>
                        )}
                      </div>
                      <div className="flex flex-col items-end gap-2 flex-shrink-0 pt-0.5">
                        {item.tag === 'sold' && item.sold_price != null && (
                          <div className="text-right">
                            <div className="text-[10px] font-bold text-gray-400 uppercase tracking-wider mb-0.5">Sold Price</div>
                            <div className="text-xl font-bold text-green-600 group-hover:text-green-700 leading-none">
                              ₹{formatNumber(item.sold_price)}
                            </div>
                          </div>
                        )}
                        {item.tag !== 'sold' && (item.selling_price != null || item.purchase_price != null) && (
                          <div className="text-right space-y-1">
                            {item.selling_price != null && item.selling_price > 0 && (
                              <div>
                                <div className="text-[10px] font-bold text-gray-400 uppercase tracking-wider mb-0.5">Selling Price</div>
                                <div className="text-xl font-bold text-green-600 group-hover:text-green-700 leading-none">
                                  ₹{formatNumber(item.selling_price)}
                                </div>
                              </div>
                            )}
                            {item.purchase_price != null && item.purchase_price > 0 && (
                              <div>
                                <div className="text-[10px] font-bold text-gray-400 uppercase tracking-wider mb-0.5">Purchase Price</div>
                                <div className="text-base font-semibold text-gray-600 leading-none">
                                  ₹{formatNumber(item.purchase_price)}
                                </div>
                              </div>
                            )}
                          </div>
                        )}
                        <ExternalLink className="h-4 w-4 text-gray-400 group-hover:text-blue-600 transition-colors mt-auto" />
                      </div>
                    </div>
                  </div>
                )}
              />

              <ResultSection
                title="Customers"
                icon={Users}
                items={data.customers}
                onItemClick={(item) => {
                  const params = new URLSearchParams();
                  params.set('search', debouncedQuery);
                  params.set('is_active', item.is_active ? 'true' : 'false');
                  if (item.customer_group) params.set('customer_group', item.customer_group.toString());
                  navigateToResult(`/customers?${params.toString()}`);
                }}
                getItemLabel={(item) => item.name}
                getItemSubLabel={(item) => `${item.phone || ''} ${item.email ? `| ${item.email}` : ''}`.trim()}
                getItemBadge={(item) => item.is_active ? 'Active' : 'Inactive'}
              />

              <ResultSection
                title="Invoices"
                icon={FileText}
                items={data.invoices}
                onItemClick={(item) => {
                  const params = new URLSearchParams();
                  params.set('search', debouncedQuery);
                  params.set('status', item.status);
                  navigateToResult(`/invoices?${params.toString()}`);
                }}
                getItemLabel={(item) => item.invoice_number}
                getItemSubLabel={(item) => {
                  const dateStr = formatAppDate(item.created_at, { empty: '' });
                  return `Customer: ${item.customer_name || 'N/A'} | Total: ₹${item.total || '0.00'}${dateStr ? ` | ${dateStr}` : ''}`;
                }}
                getItemBadge={(item) => item.status}
              />

              <ResultSection
                title="Carts"
                icon={ShoppingCart}
                items={data.carts}
                onItemClick={(_item) => navigateToResult('/pos')}
                getItemLabel={(item) => item.cart_number}
                getItemSubLabel={(item) => `Status: ${item.status} | Customer: ${item.customer_name || 'N/A'}`}
                getItemBadge={(item) => item.status}
              />

              <ResultSection
                title="Suppliers"
                icon={Building2}
                items={data.suppliers}
                onItemClick={(_item) => navigateToResult('/purchases')}
                getItemLabel={(item) => item.name}
                getItemSubLabel={(item) => `${item.code ? `Code: ${item.code} | ` : ''}${item.phone || ''} ${item.email ? `| ${item.email}` : ''}`.trim()}
                getItemBadge={(item) => item.is_active ? 'Active' : 'Inactive'}
              />

              <ResultSection
                title="Categories"
                icon={Tag}
                items={data.categories}
                onItemClick={(_item) => navigateToResult('/products')}
                getItemLabel={(item) => item.name}
                getItemBadge={(item) => item.is_active ? 'Active' : 'Inactive'}
              />

              <ResultSection
                title="Brands"
                icon={Tag}
                items={data.brands}
                onItemClick={(_item) => navigateToResult('/products')}
                getItemLabel={(item) => item.name}
                getItemBadge={(item) => item.is_active ? 'Active' : 'Inactive'}
              />

              <ResultSection
                title="Stores"
                icon={Store}
                items={data.stores}
                onItemClick={(item) => {
                  const params = new URLSearchParams();
                  params.set('is_active', item.is_active ? 'true' : 'false');
                  params.set('shop_type', item.shop_type || '');
                  navigateToResult(`/stores?${params.toString()}`);
                }}
                getItemLabel={(item) => item.name}
                getItemSubLabel={(item) => `Code: ${item.code} | Type: ${item.shop_type}`}
                getItemBadge={(item) => item.is_active ? 'Active' : 'Inactive'}
              />

              <ResultSection
                title="Warehouses"
                icon={Warehouse}
                items={data.warehouses}
                onItemClick={(_item) => navigateToResult('/purchases')}
                getItemLabel={(item) => item.name}
                getItemSubLabel={(item) => `Code: ${item.code}`}
                getItemBadge={(item) => item.is_active ? 'Active' : 'Inactive'}
              />

              <ResultSection
                title="Purchases"
                icon={ShoppingBag}
                items={data.purchases}
                onItemClick={(item) => {
                  const params = new URLSearchParams();
                  if (item.supplier) params.set('supplier', item.supplier.toString());
                  if (item.purchase_date) {
                    params.set('date_from', item.purchase_date);
                    params.set('date_to', item.purchase_date);
                  }
                  navigateToResult(`/purchases?${params.toString()}`);
                }}
                getItemLabel={(item) => item.purchase_number || `PUR-${item.id}`}
                getItemSubLabel={(item) => `Supplier: ${item.supplier_name || 'N/A'} | Total: ₹${item.total || '0.00'}`}
              />
            </div>
          )}
        </>
      )}

      {!isLoading && !error && !hasActiveSearch && (
        <div className="text-center py-12">
          <SearchIcon className="h-12 w-12 text-gray-300 mx-auto mb-4" />
          <p className="text-gray-600">Enter a search query to find products, customers, invoices, and more</p>
        </div>
      )}

      {productImagePreview && (
        <Modal
          isOpen={Boolean(productImagePreview)}
          onClose={() => setProductImagePreview(null)}
          title={productImagePreview.title}
          size="lg"
        >
          <div className="flex justify-center p-1">
            <img
              src={productImagePreview.src}
              alt=""
              className="max-h-[72vh] w-auto max-w-full rounded-md object-contain"
            />
          </div>
        </Modal>
      )}
    </div>
  );
}

