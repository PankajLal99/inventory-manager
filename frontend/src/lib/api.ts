import axios from 'axios';

// Get API URL from runtime config (for production) or build-time env (for development)
// Priority: window.__ENV__ > import.meta.env.VITE_API_URL > default
const getApiBaseUrl = (): string => {
  let baseUrl: string;

  // Check for runtime config injected by server.js
  if (typeof window !== 'undefined') {
    // Check for window.__ENV__ (injected by server.js)
    const windowEnv = (window as any).__ENV__;
    if (windowEnv?.VITE_API_URL) {
      baseUrl = windowEnv.VITE_API_URL;
    } else {
      // Fall back to build-time env variable (works in dev, but hardcoded in production build)
      const buildTimeUrl = import.meta.env.VITE_API_URL;
      baseUrl = buildTimeUrl || 'http://localhost:8765/api/v1';
    }
  } else {
    // Fall back to build-time env variable
    const buildTimeUrl = import.meta.env.VITE_API_URL;
    baseUrl = buildTimeUrl || 'http://localhost:8765/api/v1';
  }

  // Normalize URL: remove trailing slash to prevent double slashes
  return baseUrl.replace(/\/+$/, '');
};

const API_BASE_URL = getApiBaseUrl();

const api = axios.create({
  baseURL: API_BASE_URL,
  headers: {
    'Content-Type': 'application/json',
  },
});

// Request interceptor to add auth token
api.interceptors.request.use(
  (config) => {
    const token = localStorage.getItem('access_token');
    if (token) {
      config.headers.Authorization = `Bearer ${token}`;
    }
    const retailerCode = localStorage.getItem('retailer_code');
    if (retailerCode) {
      (config.headers as Record<string, string>)['X-Retailer-Code'] = retailerCode;
    }
    return config;
  },
  (error) => {
    return Promise.reject(error);
  }
);

// Response interceptor to handle token refresh and errors
api.interceptors.response.use(
  (response) => response,
  async (error) => {
    const originalRequest = error.config;

    // Handle 401 Unauthorized - try to refresh token
    if (error.response?.status === 401 && !originalRequest._retry) {
      originalRequest._retry = true;
      try {
        const refreshToken = localStorage.getItem('refresh_token');
        if (refreshToken) {
          const response = await axios.post(`${API_BASE_URL}/auth/refresh/`, {
            refresh: refreshToken,
          });
          const { access } = response.data;
          localStorage.setItem('access_token', access);
          originalRequest.headers.Authorization = `Bearer ${access}`;
          return api(originalRequest);
        }
      } catch (refreshError: any) {
        // Clear invalid tokens regardless of error type (401, 500, etc.)
        localStorage.removeItem('access_token');
        localStorage.removeItem('refresh_token');
        // Silently handle invalid tokens - don't log errors or redirect unnecessarily
        if (refreshError.response?.status === 401 || refreshError.response?.status === 500) {
          // Token is invalid or user doesn't exist - clear and continue
          // Only redirect if not already on login/register page
          if (!window.location.pathname.includes('/login') && !window.location.pathname.includes('/register')) {
            window.location.href = '/login';
          }
        }
        return Promise.reject(refreshError);
      }
    }

    // Handle 403 Forbidden
    if (error.response?.status === 403) {
    }

    // Handle 404 Not Found
    if (error.response?.status === 404) {
    }

    return Promise.reject(error);
  }
);

export default api;

export type OnboardingRetailerRef = {
  id: number;
  code: string;
  name: string;
};

export type OnboardingStatusResponse = {
  completed: boolean;
  retailers: OnboardingRetailerRef[];
};

export type OnboardingStoreInput = {
  name: string;
  code: string;
  shop_type: string;
  is_primary: boolean;
};

export type OnboardingRoleInput = {
  name: string;
  description: string;
  permission_codenames: string[];
};

export type OnboardingUserInput = {
  username: string;
  password: string;
  email?: string;
  groups: string[];
  default_store_code?: string;
  assigned_store_codes: string[];
  role_name?: string;
  dashboard_only?: boolean;
};

export type OnboardingPayload = {
  password: string;
  mode: 'create_retailer' | 'extend_retailer';
  retailer?: { code: string; name: string };
  existing_retailer?: { id?: number; code?: string };
  stores: OnboardingStoreInput[];
  roles: OnboardingRoleInput[];
  users: OnboardingUserInput[];
};

// Auth API
export const authApi = {
  register: (data: any) => api.post('/auth/register/', data),
  login: (username: string, password: string) =>
    api.post('/auth/login/', { username, password }),
  refresh: (refresh: string) => api.post('/auth/refresh/', { refresh }),
  me: () => api.get('/auth/me/'),
};

// Products API
export const productsApi = {
  list: (params?: any, config?: { signal?: AbortSignal }) => api.get('/products/', { params, signal: config?.signal }),
  get: (id: number) => api.get(`/products/${id}/`),
  create: (data: any) => api.post('/products/', data),
  update: (id: number, data: any) => api.patch(`/products/${id}/`, data),
  delete: (id: number) => api.delete(`/products/${id}/`),
  barcodes: (id: number, params?: any) => api.get(`/products/${id}/barcodes/`, { params }),
  barcodesFull: (id: number) => api.get(`/products/${id}/barcodes-full/`),
  invoices: (id: number, params?: { limit?: number; offset?: number }) =>
    api.get(`/products/${id}/invoices/`, { params }),
  byBarcode: (barcode: string, barcodeOnly: boolean = false, noCache: boolean = false) => {
    const params: Record<string, string> = {};
    if (barcodeOnly) params.barcode_only = 'true';
    if (noCache) params.no_cache = 'true';
    return api.get(`/barcodes/by-barcode/${barcode}/`, { params });
  },
  byBarcodePos: (barcode: string, noCache: boolean = false) => {
    const params: Record<string, string> = {
      barcode_only: 'true',
      pos_scan: 'true',
    };
    if (noCache) params.no_cache = 'true';
    return api.get(`/barcodes/by-barcode/${barcode}/`, { params });
  },
  generateLabel: (zplCode: string) => api.post('/products/generate-label/', { zpl_code: zplCode }),
  generateLabels: (productId: number, purchaseId?: number, supplierId?: string) => {
    const data = purchaseId ? { purchase_id: purchaseId } : {};
    const params = supplierId ? { supplier: supplierId } : {};
    return api.post(`/products/${productId}/generate-labels/`, data, { params });
  },
  getLabels: (productId: number, purchaseId?: number, supplierId?: string) => {
    const params: Record<string, number | string> = {};
    if (purchaseId) params.purchase_id = purchaseId;
    if (supplierId) params.supplier = supplierId;
    return api.get(`/products/${productId}/labels/`, { params });
  },
  labelsStatus: (productId: number, purchaseId?: number, supplierId?: string) => {
    const params: Record<string, number | string> = {};
    if (purchaseId) params.purchase_id = purchaseId;
    if (supplierId) params.supplier = supplierId;
    return api.get(`/products/${productId}/labels-status/`, { params });
  },
  regenerateLabels: (productId: number, purchaseId?: number) => {
    const data = purchaseId ? { purchase_id: purchaseId } : {};
    return api.post(`/products/${productId}/regenerate-labels/`, data);
  },
};

export type PublicCheckoutStore = {
  id: number;
  name: string;
  code: string;
  shop_type: string;
};

export type PublicCheckoutProduct = {
  id: number;
  name: string;
  sku: string;
  brand_name: string;
  track_inventory: boolean;
  available_qty: string;
  selling_price: string;
};

export const publicCheckoutApi = {
  stores: (retailer: string) => api.get<{ retailer: { code: string; name: string }; stores: PublicCheckoutStore[] }>('/public/self-checkout/stores/', { params: { retailer } }),
  products: (retailer: string, storeId: number, search?: string) =>
    api.get<{ store_id: number; count: number; results: PublicCheckoutProduct[] }>('/public/self-checkout/products/', {
      params: {
        retailer,
        store_id: storeId,
        ...(search ? { search } : {}),
      },
    }),
  submit: (data: {
    retailer: string;
    store_id: number;
    customer_name: string;
    customer_phone: string;
    items: Array<{ product_id: number; quantity: number }>;
  }) => api.post<{ invoice_id: number; invoice_number: string; status: string; invoice_type: string; store_id: number }>('/public/self-checkout/submit/', data),
  discardPending: (retailer: string, invoiceId: number) =>
    api.post<{ status: string; message: string }>('/public/self-checkout/discard-pending/', { retailer, invoice_id: invoiceId }),
  discardPendingKeepalive: (retailer: string, invoiceId: number) => {
    const url = `${API_BASE_URL}/public/self-checkout/discard-pending/`;
    const payload = JSON.stringify({ retailer, invoice_id: invoiceId });

    if (typeof navigator !== 'undefined' && typeof navigator.sendBeacon === 'function') {
      try {
        const blob = new Blob([payload], { type: 'application/json' });
        if (navigator.sendBeacon(url, blob)) {
          return;
        }
      } catch (_error) {
        // Fall back to keepalive fetch below.
      }
    }

    if (typeof fetch !== 'undefined') {
      void fetch(url, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: payload,
        keepalive: true,
      });
    }
  },
};

// Inventory API
export const inventoryApi = {
  stock: {
    list: (params?: any) => api.get('/stock/', { params }),
    get: (productId: number) => api.get(`/stock/${productId}/`),
    low: () => api.get('/stock/low/'),
    outOfStock: () => api.get('/stock/out-of-stock/'),
  },
  adjustments: {
    list: () => api.get('/stock-adjustments/'),
    create: (data: any) => api.post('/stock-adjustments/', data),
  },
  transfers: {
    list: () => api.get('/stock-transfers/'),
    get: (id: number) => api.get(`/stock-transfers/${id}/`),
    create: (data: any) => api.post('/stock-transfers/', data),
    update: (id: number, data: any) => api.patch(`/stock-transfers/${id}/`, data),
    delete: (id: number) => api.delete(`/stock-transfers/${id}/`),
    complete: (id: number) => api.post(`/stock-transfers/${id}/complete/`),
    cancel: (id: number) => api.post(`/stock-transfers/${id}/cancel/`),
  },
};

// POS API
export const posApi = {
  carts: {
    create: (data: any) => api.post('/pos/carts/', data),
    get: (id: number) => api.get(`/pos/carts/${id}/`),
    getActive: () => api.get('/pos/carts/?active=true&single=true'), // Backward compatible
    getAllActive: () => api.get('/pos/carts/?active=true'), // Get all active carts
    getOverview: (params?: { store?: number }) => api.get('/pos/carts/overview/', { params }), // Active/held carts by user (read-only)
    resumeToMe: (id: number) => api.post(`/pos/carts/${id}/resume-to-me/`),
    update: (id: number, data: any) => api.patch(`/pos/carts/${id}/`, data),
    delete: (id: number) => api.delete(`/pos/carts/${id}/`),
    addItem: (id: number, data: any) => api.post(`/pos/carts/${id}/items/`, data),
    bulkBarcodesCheck: (barcodes: string[]) => api.post('/pos/carts/bulk-barcodes-check/', { barcodes }),
    updateItem: (cartId: number, itemId: number, data: any) => api.patch(`/pos/carts/${cartId}/items/${itemId}/`, data),
    deleteItem: (cartId: number, itemId: number) => api.delete(`/pos/carts/${cartId}/items/${itemId}/`),
    removeSku: (cartId: number, itemId: number, barcode: string) => api.post(`/pos/carts/${cartId}/items/${itemId}/remove-sku/`, { barcode }),
    checkout: (id: number, data: any) => api.post(`/pos/carts/${id}/checkout/`, data),
  },
  invoices: {
    list: (params?: any) => api.get('/pos/invoices/', { params }),
    get: (id: number) => api.get(`/pos/invoices/${id}/`),
    create: (data: any) => api.post('/pos/invoices/', data),
    update: (id: number, data: any) => api.patch(`/pos/invoices/${id}/`, data),
    delete: (id: number, force?: boolean, restoreStock?: boolean) => {
      const url = `/pos/invoices/${id}/`;
      const params = new URLSearchParams();
      if (force) {
        params.append('force', 'true');
      }
      if (restoreStock !== undefined) {
        params.append('restore_stock', restoreStock ? 'true' : 'false');
      }
      const queryString = params.toString();
      return api.delete(queryString ? `${url}?${queryString}` : url);
    },
    void: (id: number) => api.post(`/pos/invoices/${id}/void/`),
    checkout: (id: number, data?: any) => api.post(`/pos/invoices/${id}/checkout/`, data),
    markCredit: (id: number, data?: any) => api.post(`/pos/invoices/${id}/mark-credit/`, data),
    payments: (id: number, data: any) => api.post(`/pos/invoices/${id}/payments/`, data),
    updatePayment: (id: number, data: any) => api.patch(`/pos/invoices/${id}/payments/`, data),
    addItem: (id: number, data: any) => api.post(`/pos/invoices/${id}/items/`, data),
    updateItem: (id: number, itemId: number, data: any) => api.patch(`/pos/invoices/${id}/items/${itemId}/`, data),
    deleteItem: (id: number, itemId: number) => api.delete(`/pos/invoices/${id}/items/${itemId}/`),
    /** Re-link a line to catalog Barcode when FK was cleared (body: { scanned_barcode }). */
    restoreItemBarcode: (invoiceId: number, itemId: number, scanned_barcode: string) =>
      api.post(`/pos/invoices/${invoiceId}/items/${itemId}/restore-barcode/`, { scanned_barcode }),
    edit: (id: number) => api.post(`/pos/invoices/${id}/edit/`),
    updateFromCart: (id: number, cartId: number) => api.post(`/pos/invoices/${id}/update/`, { cart_id: cartId }),
  },
  replacement: {
    check: (data: any) => api.post('/pos/replacement/check/', data),
    create: (data: any) => api.post('/pos/replacement/create/', data),
    reserveBarcode: (data: { barcode_id: number; action?: 'reserve' | 'release'; restore_tag?: 'new' | 'returned' }) =>
      api.post('/pos/replacement/reserve-barcode/', data),
    updateTag: (barcodeId: number, data: any) => api.post(`/pos/replacement/barcode/${barcodeId}/update-tag/`, data),
    replace: (data: any) => api.post('/pos/replacement/replace/', data),
    return: (data: any) => api.post('/pos/replacement/return/', data),
    defective: (data: any) => api.post('/pos/replacement/defective/', data),
    findInvoiceByBarcode: (data: any) => api.post('/pos/replacement/find-invoice/', data),
    bulkBarcodesCheck: (barcodes: string[]) => api.post('/pos/replacement/bulk-barcodes-check/', { barcodes }),
    searchInvoices: (search: string) => api.get('/pos/replacement/search-invoices/', { params: { search } }),
    processReplacement: (invoiceId: number, data: any) => api.post(`/pos/replacement/${invoiceId}/process/`, data),
    creditNote: (invoiceId: number, data: any) => api.post(`/pos/replacement/${invoiceId}/credit-note/`, data),
    replacementPos: {
      lookup: (data: { barcode: string }) => api.post('/pos/replacement-pos/lookup/', data),
      create: (data: {
        /** Ignored for create; store is taken from the original sale lines. */
        store?: number;
        customer?: number | null;
        mode: 'instant' | 'pending';
        settlement_invoice_type?: 'cash' | 'upi' | 'mixed' | 'credit';
        cash_amount?: string | number;
        upi_amount?: string | number;
        lines: Array<{
          original_invoice_item_id: number;
          /** Required; server rejects missing/blank (no default). */
          return_tag: 'returned' | 'unknown' | 'defective';
          accepted_return_price: string | number;
        }>;
      }) => api.post('/pos/replacement-pos/create/', data),
    },
  },
  replacementPos: {
    lookup: (barcode: string) => api.post('/pos/replacement-pos/lookup/', { barcode }),
    create: (data: any) => api.post('/pos/replacement-pos/create/', data),
  },
  repair: {
    invoices: {
      list: (params?: any) => api.get('/pos/repair/invoices/', { params }),
      findByBarcode: (repairBarcode: string) => api.get('/pos/repair/invoices/find-by-barcode/', { params: { repair_barcode: repairBarcode } }),
    },
    getStatusChoices: () => api.get<{ value: string; label: string }[]>('/pos/repair/status-choices/'),
    getDeviceModels: (search?: string) => api.get<{ models: string[] }>('/pos/repair/device-models/', { params: search ? { search } : {} }),
    updateStatus: (invoiceId: number, data: { repair_status: string }) => api.patch(`/pos/invoices/${invoiceId}/update-repair-status/`, data),
    update: (invoiceId: number, data: { contact_no?: string; model_name?: string; description?: string; booking_amount?: string | null; delivery_date?: string | null }) =>
      api.patch(`/pos/invoices/${invoiceId}/update-repair/`, data),
    generateLabel: (invoiceId: number, force = false) =>
      api.post(
        `/pos/invoices/${invoiceId}/generate-repair-label/`,
        undefined,
        force ? { params: { force: 'true' } } : undefined
      ),
  },
  creditNotes: {
    list: (params?: any) => api.get('/credit-notes/', { params }),
    get: (id: number) => api.get(`/credit-notes/${id}/`),
  },
  expenses: {
    list: (params?: any) => api.get('/expenses/', { params }),
    types: (params?: any) => api.get('/expenses/types/', { params }),
    borrowers: (params?: any) => api.get('/expenses/borrowers/', { params }),
    get: (id: number) => api.get(`/expenses/${id}/`),
    create: (data: any) => api.post('/expenses/', data),
    update: (id: number, data: any) => api.patch(`/expenses/${id}/`, data),
    delete: (id: number) => api.delete(`/expenses/${id}/`),
  },
};

// Customers API
export const customersApi = {
  list: (params?: any) => api.get('/customers/', { params }),
  get: (id: number) => api.get(`/customers/${id}/`),
  create: (data: any) => api.post('/customers/', data),
  update: (id: number, data: any) => api.patch(`/customers/${id}/`, data),
  delete: (id: number) => api.delete(`/customers/${id}/`),
  groups: {
    list: () => api.get('/customer-groups/'),
    get: (id: number) => api.get(`/customer-groups/${id}/`),
    create: (data: any) => api.post('/customer-groups/', data),
  },
  ledger: {
    entries: {
      list: (params?: any) => api.get('/ledger/entries/', { params }),
      create: (data: any) => api.post('/ledger/entries/', data),
      get: (id: number) => api.get(`/ledger/entries/${id}/`),
      update: (id: number, data: any) => api.patch(`/ledger/entries/${id}/`, data),
      delete: (id: number) => api.delete(`/ledger/entries/${id}/`),
    },
    byCustomer: (params?: any) => api.get('/ledger/by-customer/', { params }),
    summary: (params?: any) => api.get('/ledger/summary/', { params }),
    customerDetail: (customerId: number, params?: any) => api.get(`/ledger/customers/${customerId}/`, { params }),
    invoiceItemsByCategory: (customerId: number, params?: { store?: number; categories?: number[]; date_from?: string; date_to?: string }) => {
      const p: any = { ...params };
      if (p.categories?.length) p.categories = p.categories.join(',');
      return api.get(`/ledger/customers/${customerId}/invoice-items-by-category/`, { params: p });
    },
  },
  personalCustomers: {
    list: (params?: any) => api.get('/personal-customers/', { params }),
    get: (id: number) => api.get(`/personal-customers/${id}/`),
    create: (data: any) => api.post('/personal-customers/', data),
    update: (id: number, data: any) => api.patch(`/personal-customers/${id}/`, data),
    delete: (id: number) => api.delete(`/personal-customers/${id}/`),
  },
  personalLedger: {
    entries: {
      list: (params?: any) => api.get('/personal-ledger/entries/', { params }),
      create: (data: any) => api.post('/personal-ledger/entries/', data),
      get: (id: number) => api.get(`/personal-ledger/entries/${id}/`),
      update: (id: number, data: any) => api.patch(`/personal-ledger/entries/${id}/`, data),
      delete: (id: number) => api.delete(`/personal-ledger/entries/${id}/`),
    },
    summary: (params?: any) => api.get('/personal-ledger/summary/', { params }),
    customerDetail: (customerId: number, params?: any) => api.get(`/personal-ledger/customers/${customerId}/`, { params }),
  },
  internalCustomers: {
    list: (params?: any) => api.get('/internal-customers/', { params }),
    get: (id: number) => api.get(`/internal-customers/${id}/`),
    create: (data: any) => api.post('/internal-customers/', data),
    update: (id: number, data: any) => api.patch(`/internal-customers/${id}/`, data),
    delete: (id: number) => api.delete(`/internal-customers/${id}/`),
  },
  internalLedger: {
    entries: {
      list: (params?: any) => api.get('/internal-ledger/entries/', { params }),
      create: (data: any) => api.post('/internal-ledger/entries/', data),
      get: (id: number) => api.get(`/internal-ledger/entries/${id}/`),
      update: (id: number, data: any) => api.patch(`/internal-ledger/entries/${id}/`, data),
      delete: (id: number) => api.delete(`/internal-ledger/entries/${id}/`),
    },
    summary: (params?: any) => api.get('/internal-ledger/summary/', { params }),
    customerDetail: (customerId: number, params?: any) => api.get(`/internal-ledger/customers/${customerId}/`, { params }),
  },
  paymentReminders: {
    list: (params?: any) => api.get('/payment-reminders/', { params }),
    get: (id: number) => api.get(`/payment-reminders/${id}/`),
    calendar: (params?: any) => api.get('/payment-reminders/calendar/', { params }),
    create: (data: any) => api.post('/payment-reminders/', data),
    update: (id: number, data: any) => api.patch(`/payment-reminders/${id}/`, data),
    delete: (id: number) => api.delete(`/payment-reminders/${id}/`),
  },
};

// Categories, Brands, etc.
export const catalogApi = {
  categories: {
    list: () => api.get('/categories/'),
    create: (data: any) => api.post('/categories/', data),
  },
  brands: {
    list: () => api.get('/brands/'),
    create: (data: any) => api.post('/brands/', data),
  },
  taxRates: {
    list: () => api.get('/tax-rates/'),
    get: (id: number) => api.get(`/tax-rates/${id}/`),
    create: (data: any) => api.post('/tax-rates/', data),
  },
  stores: {
    list: (params?: Record<string, unknown>) => api.get('/stores/', { params }),
    get: (id: number) => api.get(`/stores/${id}/`),
    create: (data: any) => api.post('/stores/', data),
    update: (id: number, data: any) => api.patch(`/stores/${id}/`, data),
    delete: (id: number) => api.delete(`/stores/${id}/`),
  },
  warehouses: {
    list: () => api.get('/warehouses/'),
  },
  barcodes: {
    updateTag: (barcodeId: number, data: any) => api.patch(`/barcodes/${barcodeId}/update-tag/`, data),
    bulkUpdateTags: (data: any) => api.post('/barcodes/bulk-update-tags/', data),
  },
  defectiveProducts: {
    moveOut: (data: any) => api.post('/defective-products/move-out/', data),
    moveOuts: {
      list: (params?: any) => api.get('/defective-products/move-outs/', { params }),
      get: (id: number) => api.get(`/defective-products/move-outs/${id}/`),
      updateAdjustment: (id: number, data: { total_adjustment: number }) => api.patch(`/defective-products/move-outs/${id}/`, data),
    },
  },
};

// Purchasing API
export const purchasingApi = {
  purchases: {
    list: (params?: any) => api.get('/purchases/', { params }),
    get: (id: number) => api.get(`/purchases/${id}/`),
    create: (data: any) => api.post('/purchases/', data),
    update: (id: number, data: any) => api.patch(`/purchases/${id}/`, data),
    delete: (id: number) => api.delete(`/purchases/${id}/`),
    finalize: (id: number, data?: any) => api.post(`/purchases/${id}/finalize/`, data || {}),
    redistributeStock: (id: number, items: any[]) => api.post(`/purchases/${id}/redistribute-stock/`, { items }),
    items: {
      list: (purchaseId: number) => api.get(`/purchases/${purchaseId}/items/`),
      create: (purchaseId: number, data: any) => api.post(`/purchases/${purchaseId}/items/`, data),
      update: (purchaseId: number, data: any) => api.put(`/purchases/${purchaseId}/items/`, data),
      delete: (purchaseId: number, itemId: number) => api.delete(`/purchases/${purchaseId}/items/?item_id=${itemId}`),
      updatePrinted: (itemId: number, printed: boolean) => api.patch(`/purchases/items/${itemId}/update-printed/`, { printed }),
    },
  },
  vendorPurchases: {
    list: (supplierId: string, params?: any) => api.get('/vendor-purchases/', { params: { supplier: supplierId, ...params } }),
    get: (supplierId: string, id: number) => api.get(`/vendor-purchases/${id}/`, { params: { supplier: supplierId } }),
    create: (supplierId: string, data: any) => api.post('/vendor-purchases/', data, { params: { supplier: supplierId } }),
    update: (supplierId: string, id: number, data: any) => api.patch(`/vendor-purchases/${id}/`, data, { params: { supplier: supplierId } }),
    cancel: (supplierId: string, id: number) => api.post(`/vendor-purchases/${id}/cancel/`, {}, { params: { supplier: supplierId } }),
  },
  suppliers: {
    list: (params?: any) => api.get('/suppliers/', { params }),
    get: (id: number) => api.get(`/suppliers/${id}/`),
    create: (data: any) => api.post('/suppliers/', data),
    update: (id: number, data: any) => api.patch(`/suppliers/${id}/`, data),
    delete: (id: number) => api.delete(`/suppliers/${id}/`),
  },
};

// Pricing API
export const pricingApi = {
  priceLists: {
    list: () => api.get('/price-lists/'),
    get: (id: number) => api.get(`/price-lists/${id}/`),
    create: (data: any) => api.post('/price-lists/', data),
    update: (id: number, data: any) => api.patch(`/price-lists/${id}/`, data),
    delete: (id: number) => api.delete(`/price-lists/${id}/`),
  },
  promotions: {
    list: () => api.get('/promotions/'),
    get: (id: number) => api.get(`/promotions/${id}/`),
    create: (data: any) => api.post('/promotions/', data),
    update: (id: number, data: any) => api.patch(`/promotions/${id}/`, data),
    delete: (id: number) => api.delete(`/promotions/${id}/`),
  },
};

// History/Audit Logs API
export const historyApi = {
  list: (params?: any) => api.get('/audit-logs/', { params }),
  get: (id: number) => api.get(`/audit-logs/${id}/`),
};

// Reports API
export const reportsApi = {
  salesSummary: (params?: any) => api.get('/reports/sales-summary/', { params }),
  topProducts: (params?: any) => api.get('/reports/top-products/', { params }),
  stockSold: (params?: any) => api.get('/reports/stock-sold/', { params }),
  inventorySummary: (params?: any) => api.get('/reports/inventory-summary/', { params }),
  revenue: (params?: any) => api.get('/reports/revenue/', { params }),
  customers: (params?: any) => api.get('/reports/customers/', { params }),
  stockOrdering: (params?: any) => api.get('/reports/stock-ordering/', { params }),
  analyticsComparison: (params?: any) => api.get('/reports/analytics-comparison/', { params }),
  categoryBrandAnalytics: (params?: any) => api.get('/reports/category-brand-analytics/', { params }),
  kpiDetail: (params?: any) => api.get('/reports/kpi-detail/', { params }),
  /** Lean paginated invoices for Sales Report Excel (avoids full POS invoice list). */
  salesExport: (params?: any) => api.get('/reports/sales-export/', { params, timeout: 60000 }),
  /** Lean paginated inventory rows for Stock Report export. */
  stockInventoryExport: (params?: any) =>
    api.get('/reports/stock-inventory-export/', { params, timeout: 60000 }),
  /** Lean paginated sold-products rows for Stock Report export. */
  stockSoldExport: (params?: any) =>
    api.get('/reports/stock-sold-export/', { params, timeout: 60000 }),

  dashboardKpis: (params?: any) => api.get('/reports/dashboard-kpis/', { params }),

  overallProfitBillingPeriodDetails: (params?: any) =>
    api.get('/reports/overall-profit-billing-period-details/', { params }),
  overallPendingInvoiceDetails: () =>
    api.get('/reports/overall-pending-invoice-details/'),
  wholesalePendingClearedDetails: (params?: any) =>
    api.get('/reports/wholesale-pending-cleared-details/', { params }),
};

// Global Search API
export const searchApi = {
  search: (query: string, type: string = 'all', params?: { product_limit?: number }) =>
    api.get('/search/', { params: { q: query, type, ...params } }),
};

export const coreApi = {
  accessPermissions: {
    list: () => api.get('/access-permissions/'),
  },
  roles: {
    list: () => api.get('/roles/'),
    create: (data: any) => api.post('/roles/', data),
    update: (id: number, data: any) => api.patch(`/roles/${id}/`, data),
    delete: (id: number) => api.delete(`/roles/${id}/`),
  },
  accessControl: {
    users: () => api.get('/access-control/users/'),
    updateUser: (id: number, data: any) => api.patch(`/access-control/users/${id}/`, data),
  },
  onboarding: {
    status: () => api.get<OnboardingStatusResponse>('/onboarding/status/'),
    complete: (data: OnboardingPayload) => api.post('/onboarding/complete/', data),
  },
};

