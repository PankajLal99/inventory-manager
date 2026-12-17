import { Suspense, lazy } from 'react';
import { BrowserRouter, Routes, Route, Navigate } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { ErrorBoundary } from './components/ErrorBoundary';
import { ToastProvider } from './lib/toast';
import { auth } from './lib/auth';
import Login from './pages/auth/Login';
import Layout from './components/layout/Layout';

// Lazy-load pages for code splitting and faster initial load
const Dashboard = lazy(() => import('./pages/dashboard/Dashboard'));
const Products = lazy(() => import('./pages/products/Products'));
const ProductDetail = lazy(() => import('./pages/products/ProductDetail'));
const POS = lazy(() => import('./pages/pos/POS'));
const POSRepair = lazy(() => import('./pages/pos/POSRepair'));
const RepairRegistration = lazy(() => import('./pages/pos/RepairRegistration'));
const ActiveCartsOverview = lazy(() => import('./pages/pos/ActiveCartsOverview'));
const Customers = lazy(() => import('./pages/customers/Customers'));
const PersonalCustomers = lazy(() => import('./pages/customers/PersonalCustomers'));
const Purchases = lazy(() => import('./pages/purchases/Purchases'));
const PurchaseDetail = lazy(() => import('./pages/purchases/PurchaseDetail'));
const Pricing = lazy(() => import('./pages/pricing/Pricing'));
const History = lazy(() => import('./pages/history/History'));
const Invoices = lazy(() => import('./pages/invoices/Invoices'));
const InvoiceDetail = lazy(() => import('./pages/invoices/InvoiceDetail'));
const InvoiceEdit = lazy(() => import('./pages/invoices/InvoiceEdit'));
const Reports = lazy(() => import('./pages/reports/Reports'));
const StockReport = lazy(() => import('./pages/reports/StockReport'));
const Replacement = lazy(() => import('./pages/replacement/Replacement'));
const ReplacementPOS = lazy(() => import('./pages/replacement/ReplacementPOS'));
const ReplaceProduct = lazy(() => import('./pages/replacement/ReplaceProduct'));
const ReturnToStock = lazy(() => import('./pages/replacement/ReturnToStock'));
const CreditNoteReplacement = lazy(() => import('./pages/replacement/CreditNoteReplacement'));
const CreditNotes = lazy(() => import('./pages/credit-notes/CreditNotes'));
const CreditNoteShowcase = lazy(() => import('./pages/credit-notes/CreditNoteShowcase'));
const Repairs = lazy(() => import('./pages/repair/Repairs'));
const Ledger = lazy(() => import('./pages/ledger/Ledger'));
const LedgerDetail = lazy(() => import('./pages/ledger/LedgerDetail'));
const PersonalLedger = lazy(() => import('./pages/ledger/PersonalLedger'));
const PersonalLedgerDetail = lazy(() => import('./pages/ledger/PersonalLedgerDetail'));
const InternalLedger = lazy(() => import('./pages/ledger/InternalLedger'));
const InternalLedgerDetail = lazy(() => import('./pages/ledger/InternalLedgerDetail'));
const Stores = lazy(() => import('./pages/stores/Stores'));
const Search = lazy(() => import('./pages/search/Search'));
const VendorPurchases = lazy(() => import('./pages/purchases/VendorPurchases'));
const VendorPurchaseDetail = lazy(() => import('./pages/purchases/VendorPurchaseDetail'));
const Vendors = lazy(() => import('./pages/vendors/Vendors'));
const DefectiveMoveOuts = lazy(() => import('./pages/defective/DefectiveMoveOuts'));
const PaymentReminders = lazy(() => import('./pages/payment-reminders/PaymentReminders'));
const Expenses = lazy(() => import('./pages/expenses/Expenses'));
const Payments = lazy(() => import('./pages/payments/Payments'));
const StockOverview = lazy(() => import('./pages/stock/StockOverview'));
const OverallProfitBillingDetails = lazy(() => import('./pages/dashboard/OverallProfitBillingDetails'));
const OverallPendingInvoiceDetails = lazy(() => import('./pages/dashboard/OverallPendingInvoiceDetails'));
const WholesalePendingClearedDetails = lazy(() => import('./pages/dashboard/WholesalePendingClearedDetails'));
const StockTransfers = lazy(() => import('./pages/stock/StockTransfers'));
const RoleManagement = lazy(() => import('./pages/admin/RoleManagement'));
const OnboardingSetup = lazy(() => import('./pages/onboarding/OnboardingSetup'));
const SelfCheckout = lazy(() => import('./pages/checkout/SelfCheckout'));

function PageLoader() {
  return (
    <div className="flex items-center justify-center min-h-[200px]">
      <div className="animate-spin rounded-full h-8 w-8 border-b-2 border-gray-900" />
    </div>
  );
}

const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      refetchOnWindowFocus: false,
      retry: 1,
      // Always revalidate on mount, while keeping recent cache in memory for instant back/navigation
      staleTime: 0,
      gcTime: 5 * 60 * 1000,
    },
  },
});

// Helper to get cache settings for specific query types
export const getCacheConfig = () => {
  // All caching disabled per request: Always return zero stale and GC time
  return {
    staleTime: 0,
    gcTime: 0,
  };
};

function ProtectedRoute({ children }: { children: React.ReactNode }) {
  if (!auth.isAuthenticated()) {
    return <Navigate to="/login" replace />;
  }
  return <>{children}</>;
}

function PermissionRoute({
  children,
  permission,
  fallbackAllowed: _fallbackAllowed,
}: {
  children: React.ReactNode;
  permission: string;
  fallbackAllowed: (groups: string[]) => boolean;
}) {
  const user = auth.getUser();
  if (!user) {
    return <>{children}</>;
  }
  const effective = user.permissions;
  const hasAccess = Array.isArray(effective) && effective.includes(permission);
  if (!hasAccess) {
    return <Navigate to="/" replace />;
  }
  return <>{children}</>;
}

function App() {
  return (
    <ErrorBoundary>
      <QueryClientProvider client={queryClient}>
        <ToastProvider>
          <BrowserRouter>
            <Suspense fallback={<PageLoader />}>
            <Routes>
              <Route path="/login" element={<Login />} />
              <Route path="/register" element={<Navigate to="/login" replace />} />
              <Route path="/onboarding" element={<OnboardingSetup />} />
              {/* Public vendor routes (no auth required) */}
              <Route path="/vendor-purchases" element={<VendorPurchases />} />
              <Route path="/vendor-purchases/:id" element={<VendorPurchaseDetail />} />
              <Route path="/self-checkout" element={<PermissionRoute permission="nav.self_checkout" fallbackAllowed={(g) => ['Admin', 'RetailAdmin', 'Retail', 'WholesaleAdmin', 'Wholesale'].some((x) => g.includes(x))}><SelfCheckout /></PermissionRoute>} />
              <Route
                path="/"
                element={
                  <ProtectedRoute>
                    <Layout />
                  </ProtectedRoute>
                }
              >
                <Route index element={<PermissionRoute permission="nav.pos" fallbackAllowed={(g) => ['Admin', 'RetailAdmin', 'Retail', 'WholesaleAdmin', 'Wholesale'].some((x) => g.includes(x))}><POS /></PermissionRoute>} />
                <Route path="dashboard" element={<PermissionRoute permission="nav.dashboard" fallbackAllowed={(g) => ['Admin', 'RetailAdmin'].some((x) => g.includes(x))}><Dashboard /></PermissionRoute>} />
                <Route
                  path="dashboard/overall-profit-billing-details"
                  element={<PermissionRoute permission="nav.dashboard" fallbackAllowed={(g) => ['Admin', 'RetailAdmin'].some((x) => g.includes(x))}><OverallProfitBillingDetails /></PermissionRoute>}
                />
                <Route
                  path="dashboard/overall-pending-invoice-details"
                  element={<PermissionRoute permission="nav.dashboard" fallbackAllowed={(g) => ['Admin', 'RetailAdmin'].some((x) => g.includes(x))}><OverallPendingInvoiceDetails /></PermissionRoute>}
                />
                <Route
                  path="dashboard/wholesale-pending-cleared-details"
                  element={<PermissionRoute permission="nav.dashboard" fallbackAllowed={(g) => ['Admin', 'RetailAdmin'].some((x) => g.includes(x))}><WholesalePendingClearedDetails /></PermissionRoute>}
                />
                <Route path="products" element={<PermissionRoute permission="nav.products" fallbackAllowed={(g) => ['Admin', 'RetailAdmin', 'Retail', 'WholesaleAdmin', 'Wholesale', 'Repair'].some((x) => g.includes(x))}><Products /></PermissionRoute>} />
                <Route path="products/:id" element={<PermissionRoute permission="nav.products" fallbackAllowed={(g) => ['Admin', 'RetailAdmin', 'Retail', 'WholesaleAdmin', 'Wholesale', 'Repair'].some((x) => g.includes(x))}><ProductDetail /></PermissionRoute>} />
                <Route path="pos" element={<PermissionRoute permission="nav.pos" fallbackAllowed={(g) => ['Admin', 'RetailAdmin', 'Retail', 'WholesaleAdmin', 'Wholesale'].some((x) => g.includes(x))}><POS /></PermissionRoute>} />
                <Route path="active-carts" element={<PermissionRoute permission="nav.active_carts" fallbackAllowed={(g) => ['Admin', 'RetailAdmin', 'Retail', 'WholesaleAdmin', 'Wholesale'].some((x) => g.includes(x))}><ActiveCartsOverview /></PermissionRoute>} />
                <Route path="pos-repair" element={<PermissionRoute permission="nav.repairs" fallbackAllowed={(g) => ['Admin', 'RetailAdmin', 'WholesaleAdmin', 'Repair', 'Retail', 'Wholesale'].some((x) => g.includes(x))}><POSRepair /></PermissionRoute>} />
                <Route path="pos-repair-new" element={<PermissionRoute permission="nav.repair_register" fallbackAllowed={(g) => ['Admin', 'RetailAdmin', 'WholesaleAdmin', 'Repair', 'Retail', 'Wholesale'].some((x) => g.includes(x))}><RepairRegistration /></PermissionRoute>} />
                <Route path="customers" element={<PermissionRoute permission="nav.customers" fallbackAllowed={(g) => ['Admin', 'RetailAdmin', 'WholesaleAdmin'].some((x) => g.includes(x))}><Customers /></PermissionRoute>} />
                <Route path="personal-customers" element={<PersonalCustomers />} />
                <Route path="purchases" element={<PermissionRoute permission="nav.purchases" fallbackAllowed={(g) => ['Admin', 'RetailAdmin', 'Retail', 'WholesaleAdmin', 'Wholesale'].some((x) => g.includes(x))}><Purchases /></PermissionRoute>} />
                <Route path="purchases/:id" element={<PermissionRoute permission="nav.purchases" fallbackAllowed={(g) => ['Admin', 'RetailAdmin', 'Retail', 'WholesaleAdmin', 'Wholesale'].some((x) => g.includes(x))}><PurchaseDetail /></PermissionRoute>} />
                <Route path="pricing" element={<Pricing />} />
                <Route path="invoices" element={<PermissionRoute permission="nav.invoices" fallbackAllowed={(g) => ['Admin', 'RetailAdmin', 'Retail', 'WholesaleAdmin', 'Wholesale'].some((x) => g.includes(x))}><Invoices /></PermissionRoute>} />
                <Route path="invoices/:id" element={<PermissionRoute permission="nav.invoices" fallbackAllowed={(g) => ['Admin', 'RetailAdmin', 'Retail', 'WholesaleAdmin', 'Wholesale'].some((x) => g.includes(x))}><InvoiceDetail /></PermissionRoute>} />
                <Route path="invoices/:id/edit" element={<PermissionRoute permission="nav.invoices" fallbackAllowed={(g) => ['Admin', 'RetailAdmin', 'Retail', 'WholesaleAdmin', 'Wholesale'].some((x) => g.includes(x))}><InvoiceEdit /></PermissionRoute>} />
                <Route path="credit-notes" element={<PermissionRoute permission="nav.credit_notes" fallbackAllowed={(g) => ['Admin', 'RetailAdmin', 'Retail'].some((x) => g.includes(x))}><CreditNotes /></PermissionRoute>} />
                <Route path="credit-notes/:id" element={<PermissionRoute permission="nav.credit_notes" fallbackAllowed={(g) => ['Admin', 'RetailAdmin', 'Retail'].some((x) => g.includes(x))}><CreditNoteShowcase /></PermissionRoute>} />
                <Route path="history" element={<PermissionRoute permission="nav.history" fallbackAllowed={(g) => ['Admin', 'RetailAdmin', 'WholesaleAdmin'].some((x) => g.includes(x))}><History /></PermissionRoute>} />
                <Route path="reports" element={<PermissionRoute permission="nav.reports" fallbackAllowed={(g) => ['Admin', 'RetailAdmin', 'WholesaleAdmin'].some((x) => g.includes(x))}><Reports /></PermissionRoute>} />
                <Route path="stock-report" element={<PermissionRoute permission="nav.reports" fallbackAllowed={(g) => ['Admin', 'RetailAdmin', 'WholesaleAdmin'].some((x) => g.includes(x))}><StockReport /></PermissionRoute>} />
                <Route path="replacement" element={<PermissionRoute permission="nav.replacement" fallbackAllowed={(g) => ['Admin', 'Retail', 'RetailAdmin', 'WholesaleAdmin', 'Wholesale'].some((x) => g.includes(x))}><Replacement /></PermissionRoute>} />
                <Route path="replacement/pos" element={<PermissionRoute permission="nav.replacement" fallbackAllowed={(g) => ['Admin', 'Retail', 'RetailAdmin', 'WholesaleAdmin', 'Wholesale'].some((x) => g.includes(x))}><ReplacementPOS /></PermissionRoute>} />
                <Route path="replacement/replace-product" element={<PermissionRoute permission="nav.replacement" fallbackAllowed={(g) => ['Admin', 'Retail', 'RetailAdmin', 'WholesaleAdmin', 'Wholesale'].some((x) => g.includes(x))}><ReplaceProduct /></PermissionRoute>} />
                <Route path="replacement/return-to-stock" element={<PermissionRoute permission="nav.replacement" fallbackAllowed={(g) => ['Admin', 'Retail', 'RetailAdmin', 'WholesaleAdmin', 'Wholesale'].some((x) => g.includes(x))}><ReturnToStock /></PermissionRoute>} />
                <Route path="replacement/credit-note" element={<PermissionRoute permission="nav.replacement" fallbackAllowed={(g) => ['Admin', 'Retail', 'RetailAdmin', 'WholesaleAdmin', 'Wholesale'].some((x) => g.includes(x))}><CreditNoteReplacement /></PermissionRoute>} />
                <Route path="repairs" element={<PermissionRoute permission="nav.repairs" fallbackAllowed={(g) => ['Admin', 'RetailAdmin', 'WholesaleAdmin', 'Repair', 'Retail', 'Wholesale'].some((x) => g.includes(x))}><Repairs /></PermissionRoute>} />
                <Route path="ledger" element={<PermissionRoute permission="nav.ledger" fallbackAllowed={(g) => ['Admin', 'RetailAdmin', 'Retail'].some((x) => g.includes(x))}><Ledger /></PermissionRoute>} />
                <Route path="ledger/:customerId" element={<PermissionRoute permission="nav.ledger" fallbackAllowed={(g) => ['Admin', 'RetailAdmin', 'Retail'].some((x) => g.includes(x))}><LedgerDetail /></PermissionRoute>} />
                <Route path="personal-ledger" element={<PermissionRoute permission="nav.personal_ledger" fallbackAllowed={(g) => ['Admin', 'RetailAdmin', 'WholesaleAdmin'].some((x) => g.includes(x))}><PersonalLedger /></PermissionRoute>} />
                <Route path="personal-ledger/:customerId" element={<PersonalLedgerDetail />} />
                <Route path="internal-ledger" element={<PermissionRoute permission="nav.internal_ledger" fallbackAllowed={(g) => ['Admin', 'RetailAdmin', 'Retail', 'Repair'].some((x) => g.includes(x))}><InternalLedger /></PermissionRoute>} />
                <Route path="internal-ledger/:customerId" element={<PermissionRoute permission="nav.internal_ledger" fallbackAllowed={(g) => ['Admin', 'RetailAdmin', 'Retail', 'Repair'].some((x) => g.includes(x))}><InternalLedgerDetail /></PermissionRoute>} />
                <Route path="payment-reminders" element={<PermissionRoute permission="nav.payment_reminders" fallbackAllowed={(g) => ['Admin', 'RetailAdmin', 'WholesaleAdmin'].some((x) => g.includes(x))}><PaymentReminders /></PermissionRoute>} />
                <Route path="expenses" element={<PermissionRoute permission="nav.expenses" fallbackAllowed={(g) => ['Admin', 'RetailAdmin', 'WholesaleAdmin', 'Temp', 'Retail', 'Wholesale'].some((x) => g.includes(x))}><Expenses /></PermissionRoute>} />
                <Route path="payments" element={<PermissionRoute permission="nav.payments" fallbackAllowed={(g) => ['Admin', 'RetailAdmin', 'Retail'].some((x) => g.includes(x))}><Payments /></PermissionRoute>} />
                <Route path="stock" element={<PermissionRoute permission="nav.stock_overview" fallbackAllowed={(g) => ['Admin', 'RetailAdmin', 'Retail', 'WholesaleAdmin', 'Wholesale'].some((x) => g.includes(x))}><StockOverview /></PermissionRoute>} />
                <Route path="stock-transfers" element={<PermissionRoute permission="nav.stock_transfers" fallbackAllowed={(g) => ['Admin', 'RetailAdmin', 'Retail', 'WholesaleAdmin', 'Wholesale'].some((x) => g.includes(x))}><StockTransfers /></PermissionRoute>} />
                <Route path="stores" element={<PermissionRoute permission="nav.stores" fallbackAllowed={(g) => ['Admin', 'RetailAdmin', 'WholesaleAdmin'].some((x) => g.includes(x))}><Stores /></PermissionRoute>} />
                <Route path="search" element={<PermissionRoute permission="nav.search" fallbackAllowed={(g) => ['Admin', 'RetailAdmin', 'Retail', 'WholesaleAdmin', 'Wholesale', 'Repair', 'Temp'].some((x) => g.includes(x))}><Search /></PermissionRoute>} />
                <Route path="vendors" element={<PermissionRoute permission="nav.vendors" fallbackAllowed={(g) => ['Admin', 'RetailAdmin', 'WholesaleAdmin'].some((x) => g.includes(x))}><Vendors /></PermissionRoute>} />
                <Route path="defective-move-outs" element={<PermissionRoute permission="nav.defective_move_outs" fallbackAllowed={(g) => ['Admin', 'RetailAdmin', 'WholesaleAdmin'].some((x) => g.includes(x))}><DefectiveMoveOuts /></PermissionRoute>} />
                <Route path="role-management" element={<PermissionRoute permission="nav.role_management" fallbackAllowed={(g) => ['Admin', 'RetailAdmin', 'WholesaleAdmin'].some((x) => g.includes(x))}><RoleManagement /></PermissionRoute>} />
              </Route>
            </Routes>
            </Suspense>
          </BrowserRouter>
        </ToastProvider>
      </QueryClientProvider>
    </ErrorBoundary>
  );
}

export default App;
