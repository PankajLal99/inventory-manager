import axios from 'axios';
import { getAuthScopeForPath, isCreditAppPath, isSalaryBookPath, type AuthScope } from './authPaths';
import { sanitizeScannedBarcode } from './scanningQueue';
import { getWorkspaceScope } from './workspaceStorage';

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

const MAIN_ACCESS = 'access_token';
const MAIN_REFRESH = 'refresh_token';
const CREDIT_ACCESS = 'credit_access_token';
const CREDIT_REFRESH = 'credit_refresh_token';
const SALARY_BOOK_ACCESS = 'salary_book_access_token';
const SALARY_BOOK_REFRESH = 'salary_book_refresh_token';

function tokenKeys(scope: AuthScope) {
  if (scope === 'credit') return { access: CREDIT_ACCESS, refresh: CREDIT_REFRESH };
  if (scope === 'salary_book') return { access: SALARY_BOOK_ACCESS, refresh: SALARY_BOOK_REFRESH };
  return { access: MAIN_ACCESS, refresh: MAIN_REFRESH };
}

const api = axios.create({
  baseURL: API_BASE_URL,
  headers: {
    'Content-Type': 'application/json',
  },
});

// Request interceptor — use main or credit tokens based on current page / request scope
api.interceptors.request.use(
  (config) => {
    if (config.data instanceof FormData && config.headers) {
      delete (config.headers as any)['Content-Type'];
    }
    const scope: AuthScope = (config as any).authScope || getAuthScopeForPath();
    (config as any).authScope = scope;
    const url = String(config.url || '');
    const isRefresh = url.includes('/auth/refresh/');
    const token = localStorage.getItem(tokenKeys(scope).access);
    if (token && !isRefresh) {
      config.headers.Authorization = `Bearer ${token}`;
    }
    (config as any).authWorkspace = getWorkspaceScope(scope);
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
    if (error?.code === 'ERR_CANCELED' || error?.name === 'CanceledError') {
      return Promise.reject(error);
    }

    const originalRequest = error.config;

    // Handle 401 Unauthorized - try to refresh token for that scope only
    const failedUrl = String(originalRequest?.url || '');
    if (failedUrl.includes('/auth/refresh/')) {
      return Promise.reject(error);
    }
    if (error.response?.status === 401 && !originalRequest._retry) {
      originalRequest._retry = true;
      const scope: AuthScope =
        originalRequest.authScope || getAuthScopeForPath();
      const keys = tokenKeys(scope);
      if (
        originalRequest.authWorkspace &&
        originalRequest.authWorkspace !== getWorkspaceScope(scope)
      ) {
        const scopeChanged = new Error(
          'The workspace changed while this request was in flight.',
        );
        (scopeChanged as any).code = 'ERR_WORKSPACE_CHANGED';
        return Promise.reject(scopeChanged);
      }
      try {
        const refreshToken = localStorage.getItem(keys.refresh);
        if (refreshToken) {
          const refreshUrl =
            scope === 'salary_book'
              ? `${API_BASE_URL}/salary-book/auth/refresh/`
              : `${API_BASE_URL}/auth/refresh/`;
          const response = await axios.post(refreshUrl, {
            refresh: refreshToken,
          });
          const { access, refresh } = response.data;
          localStorage.setItem(keys.access, access);
          if (refresh) localStorage.setItem(keys.refresh, refresh);
          originalRequest.headers.Authorization = `Bearer ${access}`;
          return api(originalRequest);
        }
      } catch (refreshError: any) {
        // Clear only this portal's tokens — leave the other login intact
        localStorage.removeItem(keys.access);
        localStorage.removeItem(keys.refresh);
        if (refreshError.response?.status === 401 || refreshError.response?.status === 500) {
          const path = window.location.pathname;
          const onAuthPage =
            path.includes('/login') ||
            path.includes('/credit-login') ||
            path.includes('/register') ||
            path.includes('/salary-book/login');
          if (!onAuthPage) {
            if (isSalaryBookPath(path) || scope === 'salary_book') {
              window.location.href = '/salary-book/login';
            } else if (isCreditAppPath(path) || scope === 'credit') {
              window.location.href = '/credit-login';
            } else {
              window.location.href = '/login';
            }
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

// Auth API
export const authApi = {
  acceptInvitation: (data: any) => api.post('/auth/accept-invitation/', data),
  login: (username: string, password: string) =>
    api.post('/auth/login/', { username, password }),
  refresh: (refresh: string) => api.post('/auth/refresh/', { refresh }),
  me: (scope?: AuthScope) =>
    api.get('/auth/me/', { authScope: scope ?? getAuthScopeForPath() } as any),
  switchWorkspace: (tenantId: string) =>
    api.post(`/workspaces/${tenantId}/switch/`),
};

export const platformApi = {
  listTenants: () => api.get('/platform/tenants/'),
  createTenant: (data: any) => api.post('/platform/tenants/', data),
  activateTenant: (tenantId: string) =>
    api.post(`/platform/tenants/${tenantId}/activate/`),
  deboardTenant: (tenantId: string) =>
    api.post(`/platform/tenants/${tenantId}/deboard/`),
  createInvitation: (tenantId: string, data: any) =>
    api.post(`/platform/tenants/${tenantId}/invitations/`, data),
};

// Products API
export const productsApi = {
  list: (params?: any, config?: { signal?: AbortSignal }) =>
    api.get('/products/', { params, signal: config?.signal }),
  get: (id: number) => api.get(`/products/${id}/`),
  create: (data: any) => {
    if (data instanceof FormData) {
      return api.post('/products/', data, {
        headers: { 'Content-Type': undefined as any },
      });
    }
    return api.post('/products/', data);
  },
  update: (id: number, data: any) => {
    if (data instanceof FormData) {
      return api.patch(`/products/${id}/`, data, {
        headers: { 'Content-Type': undefined as any },
      });
    }
    return api.patch(`/products/${id}/`, data);
  },
  delete: (id: number) => api.delete(`/products/${id}/`),
  variants: (id: number) => api.get(`/products/${id}/variants/`),
  barcodes: (id: number, params?: any) => api.get(`/products/${id}/barcodes/`, { params }),
  barcodesFull: (id: number) => api.get(`/products/${id}/barcodes-full/`),
  invoices: (id: number, params?: { limit?: number; offset?: number }) =>
    api.get(`/products/${id}/invoices/`, { params }),
  byBarcode: (barcode: string, barcodeOnly: boolean = false, noCache: boolean = false) => {
    const params: Record<string, string> = {
      // Query param so slashes (e.g. ON/-0185) are not treated as extra URL path segments
      barcode: sanitizeScannedBarcode(barcode),
    };
    if (barcodeOnly) params.barcode_only = 'true';
    if (noCache) params.no_cache = 'true';
    return api.get('/barcodes/by-barcode/', { params });
  },
  byBarcodePos: (barcode: string, noCache: boolean = true) => {
    const params: Record<string, string> = {
      barcode: sanitizeScannedBarcode(barcode),
      barcode_only: 'true',
      pos_scan: 'true',
    };
    if (noCache) params.no_cache = 'true';
    return api.get('/barcodes/by-barcode/', { params });
  },
  generateLabel: (zplCode: string) => api.post('/products/generate-label/', { zpl_code: zplCode }),
  generateLabels: (
    productId: number,
    purchaseId?: number,
    supplierId?: string,
    purchaseItemId?: number
  ) => {
    const data: Record<string, number> = {};
    if (purchaseId) data.purchase_id = purchaseId;
    if (purchaseItemId) data.purchase_item_id = purchaseItemId;
    const params = supplierId ? { supplier: supplierId } : {};
    return api.post(`/products/${productId}/generate-labels/`, data, { params });
  },
  getLabels: (
    productId: number,
    purchaseId?: number,
    supplierId?: string,
    options?: { printableOnly?: boolean; excludeTags?: string[]; purchaseItemId?: number }
  ) => {
    const params: Record<string, number | string> = {};
    if (purchaseId) params.purchase_id = purchaseId;
    if (options?.purchaseItemId) params.purchase_item_id = options.purchaseItemId;
    if (supplierId) params.supplier = supplierId;
    if (options?.printableOnly) params.printable_only = 'true';
    if (options?.excludeTags && options.excludeTags.length > 0) {
      params.exclude_tags = options.excludeTags.join(',');
    }
    return api.get(`/products/${productId}/labels/`, { params });
  },
  labelsStatus: (
    productId: number,
    purchaseId?: number,
    supplierId?: string,
    purchaseItemId?: number
  ) => {
    const params: Record<string, number | string> = {};
    if (purchaseId) params.purchase_id = purchaseId;
    if (purchaseItemId) params.purchase_item_id = purchaseItemId;
    if (supplierId) params.supplier = supplierId;
    return api.get(`/products/${productId}/labels-status/`, { params });
  },
  regenerateLabels: (productId: number, purchaseId?: number, purchaseItemId?: number) => {
    const data: Record<string, number> = {};
    if (purchaseId) data.purchase_id = purchaseId;
    if (purchaseItemId) data.purchase_item_id = purchaseItemId;
    return api.post(`/products/${productId}/regenerate-labels/`, data);
  },
};

// Inventory API
export const inventoryApi = {
  stock: {
    list: (params?: any) => api.get('/stock/', { params }),
    fastList: (params?: any) => api.get('/stock/fast/', { params }),
    fastDetail: (productId: number, params?: any) => api.get(`/stock/fast/${productId}/`, { params }),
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
    create: (data: any) => api.post('/stock-transfers/', data),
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
    delete: (id: number, otp?: string) =>
      api.delete(`/pos/carts/${id}/`, otp ? { data: { otp }, params: { otp } } : undefined),
    requestDiscardOtp: (id: number) => api.post(`/pos/carts/${id}/discard-otp/`),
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
    reopenInPos: (id: number) => api.post(`/pos/invoices/${id}/reopen-in-pos/`),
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
    replacementPos: {
      lookup: (data: { barcode: string }) => api.post('/pos/replacement-pos/lookup/', data),
      create: (data: any) => api.post('/pos/replacement-pos/create/', data),
      finalize: (
        id: number,
        data: {
          settlement_invoice_type: string;
          replacement_date?: string;
          cash_amount?: string | null;
          upi_amount?: string | null;
          lines?: Array<{
            invoice_item_id: number;
            accepted_return_price: string;
            actual_sold_unit_price?: string | null;
          }>;
        }
      ) =>
        api.post(`/pos/replacement-pos/${id}/finalize/`, data),
      listCarts: () => api.get('/pos/replacement-pos/carts/'),
      createCart: (data?: any) => api.post('/pos/replacement-pos/carts/', data || {}),
      updateCart: (cartId: number, data: any) => api.patch(`/pos/replacement-pos/carts/${cartId}/`, data),
      deleteCart: (cartId: number) => api.delete(`/pos/replacement-pos/carts/${cartId}/`),
      addCartItem: (cartId: number, data: { original_invoice_item_id: number; lookup_input?: string }) =>
        api.post(`/pos/replacement-pos/carts/${cartId}/add-item/`, data),
      updateCartItem: (
        cartId: number,
        itemId: number,
        data: { return_tag?: string | null; accepted_return_price?: string; actual_sold_unit_price?: string }
      ) => api.patch(`/pos/replacement-pos/carts/${cartId}/items/${itemId}/`, data),
      deleteCartItem: (cartId: number, itemId: number) =>
        api.delete(`/pos/replacement-pos/carts/${cartId}/items/${itemId}/`),
      clearCart: (cartId: number) => api.post(`/pos/replacement-pos/carts/${cartId}/clear/`),
    },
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
        {
          timeout: 60000,
          ...(force ? { params: { force: 'true' } } : {}),
        }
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
  invoiceTags: {
    list: (params?: { include_inactive?: string }) => api.get('/invoice-tags/', { params }),
    create: (data: { name: string; color: string }) => api.post('/invoice-tags/', data),
    update: (id: number, data: { name?: string; color?: string; is_active?: boolean }) =>
      api.patch(`/invoice-tags/${id}/`, data),
    delete: (id: number) => api.delete(`/invoice-tags/${id}/`),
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
    update: (id: number, data: any) => api.patch(`/customer-groups/${id}/`, data),
    delete: (id: number) => api.delete(`/customer-groups/${id}/`),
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
    get: (id: number) => api.get(`/categories/${id}/`),
    create: (data: any) => api.post('/categories/', data),
    update: (id: number, data: any) => api.patch(`/categories/${id}/`, data),
    delete: (id: number) => api.delete(`/categories/${id}/`),
  },
  brands: {
    list: () => api.get('/brands/'),
    get: (id: number) => api.get(`/brands/${id}/`),
    create: (data: any) => api.post('/brands/', data),
    update: (id: number, data: any) => api.patch(`/brands/${id}/`, data),
    delete: (id: number) => api.delete(`/brands/${id}/`),
  },
  taxRates: {
    list: () => api.get('/tax-rates/'),
    get: (id: number) => api.get(`/tax-rates/${id}/`),
    create: (data: any) => api.post('/tax-rates/', data),
  },
  stores: {
    list: () => api.get('/stores/'),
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
      list: (params?: any, config?: { signal?: AbortSignal }) =>
        api.get('/defective-products/move-outs/', { params, signal: config?.signal }),
      get: (id: number) => api.get(`/defective-products/move-outs/${id}/`),
      delete: (id: number) => api.delete(`/defective-products/move-outs/${id}/`),
      updateAdjustment: (id: number, data: { total_adjustment?: number; notes?: string; sent_date?: string | null }) =>
        api.patch(`/defective-products/move-outs/${id}/`, data),
      addItems: (id: number, data: any) => api.post(`/defective-products/move-outs/${id}/add-items/`, data),
    },
    selectableBarcodes: (params?: { product_ids: string; supplier?: string }, config?: { signal?: AbortSignal }) =>
      api.get('/defective-products/selectable-barcodes/', { params, signal: config?.signal }),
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
    generateLabels: (id: number) => api.post(`/purchases/${id}/generate-labels/`, {}),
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
  inventorySummary: (params?: any) => api.get('/reports/inventory-summary/', { params }),
  revenue: (params?: any) => api.get('/reports/revenue/', { params }),
  customers: (params?: any) => api.get('/reports/customers/', { params }),
  stockOrdering: (params?: any) => api.get('/reports/stock-ordering/', { params }),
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

// Credit POS API (separate from regular POS / parties ledger)
const uploadWabaPhotoPages = (
  url: string,
  pages: Blob[],
  opts: { force?: boolean; dryRun?: boolean } = {}
) => {
  const form = new FormData();
  pages.forEach((blob, i) => form.append('image', blob, `page-p${i + 1}.png`));
  if (opts.force) form.append('force', 'true');
  if (opts.dryRun) form.append('dry_run', 'true');
  return api.post(url, form, {
    headers: { 'Content-Type': 'multipart/form-data' },
  });
};

export const wabaApi = {
  /** Upload the UI "Photo" page(s) for a credit invoice; the server posts them to linked WhatsApp groups. */
  uploadInvoicePhoto: (invoiceId: number, pages: Blob[], opts: { force?: boolean; dryRun?: boolean } = {}) =>
    uploadWabaPhotoPages(`/waba/credit-invoices/${invoiceId}/photo/`, pages, opts),
  /** Upload multi-page Credit Ledger Photo PNG(s) and post them to linked WhatsApp groups. */
  uploadCreditLedgerPhoto: (customerId: number, pages: Blob[], opts: { force?: boolean; dryRun?: boolean } = {}) =>
    uploadWabaPhotoPages(`/waba/credit-ledger/${customerId}/photo/`, pages, opts),
  /** Upload multi-page POS Invoice Photo PNG(s) and post them to linked WhatsApp groups. */
  uploadPosInvoicePhoto: (invoiceId: number, pages: Blob[], opts: { force?: boolean; dryRun?: boolean } = {}) =>
    uploadWabaPhotoPages(`/waba/invoices/${invoiceId}/photo/`, pages, opts),
  /** Server-render and auto-dispatch a POS/Repair invoice (credit -> credit_invoice/mt_group, pending -> mt_group). */
  autoDispatchPosInvoice: (invoiceId: number, opts: { force?: boolean; dryRun?: boolean; auto_retry?: boolean } = {}) =>
    api.post(`/waba/invoices/${invoiceId}/auto-dispatch/`, opts),
  /** Render customer Credit Ledger PNG(s) and send to bills group with Summary + Last 5 Transactions caption. */
  sendPaymentLedgerToBillsGroup: (customerId: number) =>
    api.post('/waba/payments/send-to-bills-group/', { customer_id: customerId }),
  config: {
    get: () => api.get('/waba/config/'),
    update: (data: { is_enabled?: boolean; rules?: Record<string, any> }) => api.patch('/waba/config/', data),
  },
  invoicePhotoInfo: (invoiceId: number) => api.get(`/waba/credit-invoices/${invoiceId}/photo/`),
  groups: {
    list: (params?: { tag?: string; active_only?: boolean }) => api.get('/waba/groups/', { params }),
    create: (data: any) => api.post('/waba/groups/', data),
    update: (id: number, data: any) => api.patch(`/waba/groups/${id}/`, data),
    delete: (id: number) => api.delete(`/waba/groups/${id}/`),
    checkMembership: (id: number) => api.post(`/waba/groups/${id}/check-membership/`),
  },
  customerLinks: {
    list: (params?: { customer_id?: number; waba_group_id?: number; tag?: string }) =>
      api.get('/waba/customer-groups/', { params }),
    upsert: (data: {
      customer_id: number;
      waba_group_id: number;
      tag: string;
      notify_on_checkin?: boolean;
      notify_on_invoice?: boolean;
      notify_on_reminder?: boolean;
      is_active?: boolean;
    }) => api.post('/waba/customer-groups/', data),
    delete: (id: number) => api.delete('/waba/customer-groups/', { params: { id } }),
  },
  catalogLinks: {
    update: (data: {
      waba_group_id: number;
      category_ids?: number[];
      brand_ids?: number[];
      auto_post_stock_morning?: boolean;
      mode?: 'add' | 'replace';
    }) => api.post('/waba/catalog-links/', data),
  },
  syncMtEmployees: () => api.post('/waba/sync-mt-employees/', {}),
  notifyCheckin: (data: { employee_id: number; event_type?: 'checkin' | 'checkout'; dry_run?: boolean }) =>
    api.post('/waba/attendance/notify/', data),
  previewStock: (params?: { waba_group_id?: number; category_id?: number; brand_id?: number }) =>
    api.get('/waba/stock-updates/dispatch/', { params }),
  dispatchStock: (data: { waba_group_id?: number; category_id?: number; brand_id?: number; dry_run?: boolean }) =>
    api.post('/waba/stock-updates/dispatch/', data),
  invoiceDeliveryReport: (params?: {
    date?: string;
    date_from?: string;
    date_to?: string;
    store?: number | string;
    search?: string;
    channel?: 'all' | 'pos' | 'repair' | 'replacement';
    status?: string;
  }) => api.get('/waba/invoice-delivery-report/', { params }),
};

export const creditApi = {
  customers: {
    list: (params?: any) => api.get('/credit/customers/', { params }),
    groups: () => api.get('/credit/customers/groups/'),
    create: (data: any) => api.post('/credit/customers/', data),
    update: (id: number, data: any) => api.patch(`/credit/customers/${id}/`, data),
    search: (params?: { search?: string }) => api.get('/credit/customers/search/', { params }),
    ensure: (data: {
      credit_customer_id?: number;
      parties_customer_id?: number;
      name?: string;
      phone?: string;
    }) => api.post('/credit/customers/ensure/', data),
  },
  products: {
    list: (params?: any) => api.get('/credit/products/', { params }),
    create: (data: any) => api.post('/credit/products/', data),
    search: (params?: {
      search?: string;
      limit?: number;
      exclude_other_custom?: string | boolean;
    }) =>
      api.get('/credit/products/search/', {
        params: {
          search_mode: 'name_only',
          exclude_other_custom: 'true',
          ...params,
        },
      }),
  },
  carts: {
    create: (data: any) => api.post('/credit/carts/', data),
    get: (id: number) => api.get(`/credit/carts/${id}/`),
    getActive: (params?: { store?: number; single?: string }) =>
      api.get('/credit/carts/', { params: { active: true, single: 'true', ...params } }),
    getAllActive: (params?: { store?: number }) =>
      api.get('/credit/carts/', { params: { active: true, ...params } }),
    update: (id: number, data: any) => api.patch(`/credit/carts/${id}/`, data),
    delete: (id: number) => api.delete(`/credit/carts/${id}/`),
    addItem: (id: number, data: any) => api.post(`/credit/carts/${id}/items/`, data),
    updateItem: (cartId: number, itemId: number, data: any) =>
      api.patch(`/credit/carts/${cartId}/items/${itemId}/`, data),
    deleteItem: (cartId: number, itemId: number) =>
      api.delete(`/credit/carts/${cartId}/items/${itemId}/`),
    checkout: (id: number, data: any) => api.post(`/credit/carts/${id}/checkout/`, data),
  },
  invoices: {
    list: (params?: any) => api.get('/credit/invoices/', { params }),
    summary: (params?: any) => api.get('/credit/invoices/summary/', { params }),
    get: (id: number) => api.get(`/credit/invoices/${id}/`),
    update: (id: number, data: any) => api.post(`/credit/invoices/${id}/update/`, data),
    void: (id: number) => api.post(`/credit/invoices/${id}/void/`),
  },
  returns: {
    soldProducts: (params: {
      credit_customer_id?: number;
      parties_customer_id?: number;
      customer?: number;
      search?: string;
    }) => api.get('/credit/returns/sold-products/', { params }),
    list: (params?: any) => api.get('/credit/returns/', { params }),
    get: (id: number) => api.get(`/credit/returns/${id}/`),
    update: (id: number, data: any) => api.post(`/credit/returns/${id}/update/`, data),
    void: (id: number) => api.post(`/credit/returns/${id}/void/`),
    create: (data: {
      store: number;
      credit_customer_id?: number;
      parties_customer_id?: number;
      customer?: number;
      notes?: string;
      items: {
        invoice_item_id?: number;
        product?: number;
        product_id?: number;
        catalog_product_id?: number;
        credit_product?: number;
        credit_product_id?: number;
        product_name?: string;
        quantity: number | string;
        unit_price: number | string;
      }[];
    }) => api.post('/credit/returns/', data),
  },
  payments: {
    list: (params?: any) => api.get('/credit/payments/', { params }),
    get: (id: number) => api.get(`/credit/payments/${id}/`),
    create: (data: {
      credit_customer_id?: number;
      customer?: number;
      parties_customer_id?: number;
      payment_method: 'cash' | 'upi' | 'mixed';
      amount?: number | string;
      cash_amount?: number | string;
      upi_amount?: number | string;
      notes?: string;
      paid_at?: string;
    }) => api.post('/credit/payments/', data),
  },
  ledger: {
    list: (params?: any) => api.get('/credit/ledger/', { params }),
    createEntry: (data: {
      credit_customer_id?: number;
      customer?: number;
      parties_customer_id?: number;
      entry_type: 'credit' | 'debit';
      amount: number | string;
      description?: string;
      notes?: string;
      created_at?: string;
      paid_at?: string;
      payment_method?: 'cash' | 'upi' | 'mixed';
      cash_amount?: number | string;
      upi_amount?: number | string;
    }) => api.post('/credit/ledger/entries/', data),
    updateEntry: (
      id: number,
      data: {
        amount?: number | string;
        description?: string;
        notes?: string;
        created_at?: string;
        paid_at?: string;
      }
    ) => api.patch(`/credit/ledger/entries/${id}/`, data),
    deleteEntry: (id: number) => api.delete(`/credit/ledger/entries/${id}/`),
    statement: (params: {
      customer: number | string;
      date_from?: string;
      date_to?: string;
      txn_type?: 'sale' | 'payment' | 'return' | '';
    }) => api.get('/credit/ledger/statement/', { params }),
    byCustomer: (params?: any) => api.get('/credit/ledger/by-customer/', { params }),
    export: (params?: {
      scope?: 'accounts' | 'entries';
      search?: string;
      customer?: number | string;
      date_from?: string;
      date_to?: string;
      collection_status?: string;
      customer_group?: string | number;
      with_balance?: string;
      with_heart?: string;
    }) => api.get('/credit/ledger/export/', { params }),
    updateCollection: (
      customerId: number,
      data: { collection_reason?: string; reason?: string; next_follow_up_date?: string | null }
    ) => api.patch(`/credit/ledger/customers/${customerId}/collection/`, data),
    collectionHistory: (customerId: number, params?: { limit?: number }) =>
      api.get(`/credit/ledger/customers/${customerId}/collection-history/`, { params }),
    deleteSummary: (customerId: number) =>
      api.get(`/credit/ledger/customers/${customerId}/delete/`),
    deleteCustomer: (customerId: number) =>
      api.delete(`/credit/ledger/customers/${customerId}/delete/`),
  },
};

const sb = { authScope: 'salary_book' as AuthScope };

export const salaryBookApi = {
  login: (username: string, password: string) =>
    api.post('/salary-book/auth/login/', { username, password }, sb as any),
  refresh: (refresh: string) =>
    api.post('/salary-book/auth/refresh/', { refresh }, sb as any),
  me: () => api.get('/salary-book/auth/me/', sb as any),
  updateMe: (data: {
    first_name?: string;
    last_name?: string;
    email?: string;
    phone?: string;
  }) => api.patch('/salary-book/auth/me/', data, sb as any),
  changePassword: (data: { current_password: string; new_password: string }) =>
    api.post('/salary-book/auth/change-password/', data, sb as any),
  dashboard: (params?: { year?: number; month?: number }) =>
    api.get('/salary-book/dashboard/', { params, ...sb } as any),
  calendar: (params?: { year?: number; month?: number; employee?: number }) =>
    api.get('/salary-book/calendar/', { params, ...sb } as any),
  holidays: {
    list: (params?: { year?: number; month?: number }) =>
      api.get('/salary-book/holidays/', { params, ...sb } as any),
    create: (data: { date: string; name?: string; notes?: string }) =>
      api.post('/salary-book/holidays/', data, sb as any),
    remove: (id: number) =>
      api.delete(`/salary-book/holidays/${id}/`, sb as any),
  },
  settings: {
    get: () => api.get('/salary-book/settings/', sb as any),
    update: (data: any) => api.patch('/salary-book/settings/', data, sb as any),
  },
  employees: {
    list: (params?: any) => api.get('/salary-book/employees/', { params, ...sb } as any),
    get: (id: number) => api.get(`/salary-book/employees/${id}/`, sb as any),
    create: (data: any) => api.post('/salary-book/employees/', data, sb as any),
    update: (id: number, data: any) => api.patch(`/salary-book/employees/${id}/`, data, sb as any),
    delete: (id: number) => api.delete(`/salary-book/employees/${id}/`, sb as any),
    attendance: (id: number, params?: any) =>
      api.get(`/salary-book/employees/${id}/attendance/`, { params, ...sb } as any),
    leaves: (id: number, params?: any) =>
      api.get(`/salary-book/employees/${id}/leaves/`, { params, ...sb } as any),
    advances: (id: number, params?: any) =>
      api.get(`/salary-book/employees/${id}/advances/`, { params, ...sb } as any),
    resetOpeningAdvances: (
      id: number,
      data: { amount: string | number; remarks?: string },
    ) =>
      api.post(`/salary-book/employees/${id}/advances/reset-opening/`, data, sb as any),
    salaries: (id: number, params?: any) =>
      api.get(`/salary-book/employees/${id}/salaries/`, { params, ...sb } as any),
    settleMonth: (
      id: number,
      data: { year: number; month: number; payment_mode?: string },
    ) => api.post(`/salary-book/employees/${id}/settle/`, data, sb as any),
    attendanceRules: {
      list: (id: number) =>
        api.get(`/salary-book/employees/${id}/attendance-rules/`, sb as any),
      create: (id: number, data: any) =>
        api.post(`/salary-book/employees/${id}/attendance-rules/`, data, sb as any),
      update: (id: number, ruleId: number, data: any) =>
        api.patch(`/salary-book/employees/${id}/attendance-rules/${ruleId}/`, data, sb as any),
      remove: (id: number, ruleId: number) =>
        api.delete(`/salary-book/employees/${id}/attendance-rules/${ruleId}/`, sb as any),
    },
  },
  attendance: {
    list: (params?: any) => api.get('/salary-book/attendance/', { params, ...sb } as any),
    create: (data: FormData | Record<string, unknown>) =>
      api.post('/salary-book/attendance/', data, sb as any),
    get: (id: number) => api.get(`/salary-book/attendance/${id}/`, sb as any),
    update: (id: number, data: FormData | Record<string, unknown>) =>
      api.patch(`/salary-book/attendance/${id}/`, data, sb as any),
  },
  leaves: {
    list: (params?: any) => api.get('/salary-book/leaves/', { params, ...sb } as any),
    create: (data: any) => api.post('/salary-book/leaves/', data, sb as any),
    void: (id: number) => api.post(`/salary-book/leaves/${id}/void/`, {}, sb as any),
  },
  advances: {
    list: (params?: any) => api.get('/salary-book/advances/', { params, ...sb } as any),
    create: (data: any) => api.post('/salary-book/advances/', data, sb as any),
    void: (id: number) => api.post(`/salary-book/advances/${id}/void/`, {}, sb as any),
    unvoid: (id: number) => api.post(`/salary-book/advances/${id}/unvoid/`, {}, sb as any),
    markPaid: (id: number, data?: { amount?: string | number; remarks?: string }) =>
      api.post(`/salary-book/advances/${id}/mark-paid/`, data || {}, sb as any),
    markUnpaid: (id: number, data?: { remarks?: string }) =>
      api.post(`/salary-book/advances/${id}/mark-unpaid/`, data || {}, sb as any),
  },
  mtshopCustomers: (params?: { search?: string }) =>
    api.get('/salary-book/mtshop-customers/', { params, ...sb } as any),
  salaries: {
    list: (params?: { year?: number; month?: number }) =>
      api.get('/salary-book/salaries/', { params, ...sb } as any),
    generate: (data: { year: number; month: number }) =>
      api.post('/salary-book/salaries/generate/', data, sb as any),
    get: (id: number) => api.get(`/salary-book/salaries/${id}/`, sb as any),
    finalize: (id: number) => api.post(`/salary-book/salaries/${id}/finalize/`, {}, sb as any),
    reopen: (id: number) => api.post(`/salary-book/salaries/${id}/reopen/`, {}, sb as any),
  },
  payments: {
    list: (params?: any) => api.get('/salary-book/payments/', { params, ...sb } as any),
    create: (data: any) => api.post('/salary-book/payments/', data, sb as any),
    void: (id: number) => api.post(`/salary-book/payments/${id}/void/`, {}, sb as any),
  },
  reports: {
    attendance: (params?: any) =>
      api.get('/salary-book/reports/attendance/', { params, ...sb } as any),
    leaves: (params?: any) => api.get('/salary-book/reports/leaves/', { params, ...sb } as any),
    advances: (params?: any) => api.get('/salary-book/reports/advances/', { params, ...sb } as any),
    salaries: (params?: any) => api.get('/salary-book/reports/salaries/', { params, ...sb } as any),
  },
  devices: {
    list: () => api.get('/salary-book/devices/', sb as any),
    syncMappings: (id: number) =>
      api.post(`/salary-book/devices/${id}/sync-mappings/`, {}, sb as any),
    pushEmployees: (id: number) =>
      api.post(`/salary-book/devices/${id}/push-employees/`, {}, sb as any),
  },
  deviceMappings: {
    list: (params?: { device?: number }) =>
      api.get('/salary-book/device-mappings/', { params, ...sb } as any),
    create: (data: {
      device: number;
      device_user_id: string;
      employee_id: string;
      employee_name?: string;
      is_active?: boolean;
    }) => api.post('/salary-book/device-mappings/', data, sb as any),
    update: (id: number, data: Record<string, unknown>) =>
      api.patch(`/salary-book/device-mappings/${id}/`, data, sb as any),
    remove: (id: number) => api.delete(`/salary-book/device-mappings/${id}/`, sb as any),
    sync: (id: number) => api.post(`/salary-book/device-mappings/${id}/sync/`, {}, sb as any),
  },
  deviceCommands: {
    list: (params?: { device?: number }) =>
      api.get('/salary-book/device-commands/', { params, ...sb } as any),
  },
};

// Admin-managed custom sidebar links (open in new tab)
export const customNavLinksApi = {
  mine: () => api.get('/custom-nav-links/mine/'),
  list: () => api.get('/custom-nav-links/'),
  options: () => api.get('/custom-nav-links/options/'),
  get: (id: number) => api.get(`/custom-nav-links/${id}/`),
  create: (data: FormData) => api.post('/custom-nav-links/', data),
  update: (id: number, data: FormData) => api.patch(`/custom-nav-links/${id}/`, data),
  delete: (id: number) => api.delete(`/custom-nav-links/${id}/`),
};

export const emergencyMaskApi = {
  status: () => api.get('/emergency-mask/'),
  activate: (percent?: number) =>
    api.post(
      '/emergency-mask/activate/',
      percent != null ? { percent } : {},
    ),
};

