import { BrowserRouter, Routes, Route, Navigate, useLocation } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { useEffect, useState, lazy, Suspense } from 'react';
import { ErrorBoundary } from './components/ErrorBoundary';
import { ToastProvider } from './lib/toast';
import { auth } from './lib/auth';
import { isCreditAppPath, isSalaryBookPath } from './lib/authPaths';
import { isAccountsOnlyUser } from './pages/credit/creditLedgerUtils';

// Loading fallback
const PageLoader = () => (
  <div className="min-h-screen flex items-center justify-center bg-gray-50">
    <div className="text-center">
      <div className="text-lg font-medium text-gray-700 mb-4">Loading...</div>
      <div className="w-48 h-1 bg-gray-200 rounded-full overflow-hidden">
        <div className="h-full bg-blue-600 animate-pulse" style={{ width: '100%' }} />
      </div>
    </div>
  </div>
);

// Eager load authentication pages (small, used immediately)
import Login from './pages/auth/Login';
import CreditLogin from './pages/auth/CreditLogin';
import Register from './pages/auth/Register';

// Eager load layout components (used on every page)
import Layout from './components/layout/Layout';
import CreditLayout from './components/layout/CreditLayout';
import SalaryBookLayout from './components/layout/SalaryBookLayout';

// Lazy load heavy pages (PHASE 1 OPTIMIZATION)
const Dashboard = lazy(() => import('./pages/dashboard/Dashboard'));
const Products = lazy(() => import('./pages/products/Products'));
const POS = lazy(() => import('./pages/pos/POS'));
const POSRepair = lazy(() => import('./pages/pos/POSRepair'));
const Customers = lazy(() => import('./pages/customers/Customers'));
const Invoices = lazy(() => import('./pages/invoices/Invoices'));
const InvoiceDetail = lazy(() => import('./pages/invoices/InvoiceDetail'));
const Purchases = lazy(() => import('./pages/purchases/Purchases'));

// Lazy load other pages
const SalaryBookDashboard = lazy(() => import('./pages/salary-book/Dashboard'));
const EmployeeList = lazy(() => import('./pages/salary-book/EmployeeList'));
const Reports = lazy(() => import('./pages/reports/Reports'));
const Search = lazy(() => import('./pages/search/Search'));

// Keep other components for now (can be optimized in Phase 2)
import ProductDetail from './pages/products/ProductDetail';
import RepairRegistration from './pages/pos/RepairRegistration';
import ActiveCartsOverview from './pages/pos/ActiveCartsOverview';
import PersonalCustomers from './pages/customers/PersonalCustomers';
import PurchaseDetail from './pages/purchases/PurchaseDetail';
import Pricing from './pages/pricing/Pricing';
import History from './pages/history/History';
import InvoiceEdit from './pages/invoices/InvoiceEdit';
import Replacement from './pages/replacement/Replacement';
import ReplacementPOS from './pages/replacement/ReplacementPOS';
import ReplaceProduct from './pages/replacement/ReplaceProduct';
import ReturnToStock from './pages/replacement/ReturnToStock';
import CreditNoteReplacement from './pages/replacement/CreditNoteReplacement';
import CreditNotes from './pages/credit-notes/CreditNotes';
import CreditNoteShowcase from './pages/credit-notes/CreditNoteShowcase';
import Repairs from './pages/repair/Repairs';
import Ledger from './pages/ledger/Ledger';
import LedgerDetail from './pages/ledger/LedgerDetail';
import PersonalLedger from './pages/ledger/PersonalLedger';
import PersonalLedgerDetail from './pages/ledger/PersonalLedgerDetail';
import PersonalLedgerLayout from './pages/ledger/PersonalLedgerLayout';
import InternalLedger from './pages/ledger/InternalLedger';
import InternalLedgerDetail from './pages/ledger/InternalLedgerDetail';
import Stores from './pages/stores/Stores';
import VendorPurchases from './pages/purchases/VendorPurchases';
import VendorPurchaseDetail from './pages/purchases/VendorPurchaseDetail';
import Vendors from './pages/vendors/Vendors';
import CategoriesBrands from './pages/catalog/CategoriesBrands';
import CustomNavLinks from './pages/admin/CustomNavLinks';
import DefectiveMoveOuts from './pages/defective/DefectiveMoveOuts';
import DefectiveAdjustedInvoices from './pages/defective/DefectiveAdjustedInvoices';
import PaymentReminders from './pages/payment-reminders/PaymentReminders';
import Expenses from './pages/expenses/Expenses';
import Payments from './pages/payments/Payments';
import StockOverview from './pages/stock/StockOverview';
import StockAlerts from './pages/stock/StockAlerts';
import OverallProfitBillingDetails from './pages/dashboard/OverallProfitBillingDetails';
import OverallPendingInvoiceDetails from './pages/dashboard/OverallPendingInvoiceDetails';
import WholesalePendingClearedDetails from './pages/dashboard/WholesalePendingClearedDetails';
import DashboardMetricDetails from './pages/dashboard/DashboardMetricDetails';
import POSCredit from './pages/credit/POSCredit';
import POSCreditReturn from './pages/credit/POSCreditReturn';
import CreditInvoices from './pages/credit/CreditInvoices';
import CreditInvoiceDetail from './pages/credit/CreditInvoiceDetail';
import CreditReturnDetail from './pages/credit/CreditReturnDetail';
import CreditLedger from './pages/credit/CreditLedger';
import CreditLedgerDetail from './pages/credit/CreditLedgerDetail';
import SalaryBookLogin from './pages/salary-book/SalaryBookLogin';
import EmployeeForm from './pages/salary-book/EmployeeForm';
import EmployeeDetails from './pages/salary-book/EmployeeDetails';
import AttendancePage from './pages/salary-book/AttendancePage';
import LeaveList from './pages/salary-book/LeaveList';
import SalaryBookPage from './pages/salary-book/SalaryBookPage';
import SalaryDetails from './pages/salary-book/SalaryDetails';
import SalaryPageGate from './pages/salary-book/components/SalaryPageGate';
import ReportsPage from './pages/salary-book/ReportsPage';
import SettingsPage from './pages/salary-book/SettingsPage';
import CalendarPage from './pages/salary-book/CalendarPage';
import HolidaysPage from './pages/salary-book/HolidaysPage';
import ProfilePage from './pages/salary-book/ProfilePage';
import DeviceMappingsPage from './pages/salary-book/DeviceMappingsPage';
import AdvanceList from './pages/salary-book/AdvanceList';

const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      refetchOnWindowFocus: false,
      retry: 1,
      staleTime: 5 * 60 * 1000,
      gcTime: 10 * 60 * 1000,
    },
  },
});

export const getCacheConfig = () => ({
  staleTime: 5 * 60 * 1000,
  gcTime: 10 * 60 * 1000,
});

function AppShell() {
  const location = useLocation();
  const onSalaryBook = isSalaryBookPath(location.pathname);
  const onCredit = isCreditAppPath(location.pathname);
  const [accountsRedirect, setAccountsRedirect] = useState<string | null>(null);
  const [checkingAccounts, setCheckingAccounts] = useState(
    !onCredit && (auth.isMainAuthenticated() || auth.isCreditAuthenticated())
  );

  useEffect(() => {
    let cancelled = false;

    const enforceAccountsCreditOnly = async () => {
      if (onCredit || onSalaryBook) {
        if (!cancelled) {
          setAccountsRedirect(null);
          setCheckingAccounts(false);
        }
        return;
      }

      if (!auth.isMainAuthenticated() && auth.isCreditAuthenticated()) {
        if (!cancelled) setCheckingAccounts(true);
        try {
          const user = auth.getUser('credit') || (await auth.loadUser('credit'));
          if (!cancelled && isAccountsOnlyUser(user)) {
            setAccountsRedirect('/pos-credit');
            setCheckingAccounts(false);
            return;
          }
        } catch {
          // fall through
        }
        if (!cancelled) {
          setAccountsRedirect(null);
          setCheckingAccounts(false);
        }
        return;
      }

      if (!auth.isMainAuthenticated()) {
        if (!cancelled) {
          setAccountsRedirect(null);
          setCheckingAccounts(false);
        }
        return;
      }

      if (!cancelled) setCheckingAccounts(true);
      try {
        const user = auth.getUser('main') || (await auth.loadUser('main'));
        if (cancelled) return;
        if (isAccountsOnlyUser(user)) {
          try {
            await auth.promoteMainSessionToCredit();
          } catch {
            auth.logout('main');
          }
          if (!cancelled) {
            setAccountsRedirect(auth.isCreditAuthenticated() ? '/pos-credit' : '/credit-login');
            setCheckingAccounts(false);
          }
          return;
        }
      } catch {
        // leave normal auth flow
      }
      if (!cancelled) {
        setAccountsRedirect(null);
        setCheckingAccounts(false);
      }
    };

    void enforceAccountsCreditOnly();
    return () => {
      cancelled = true;
    };
  }, [onCredit, onSalaryBook, location.pathname]);

  if (accountsRedirect) {
    return <Navigate to={accountsRedirect} replace />;
  }

  if (checkingAccounts) {
    return (
      <div className="min-h-screen flex items-center justify-center bg-gray-50 text-sm text-gray-500">
        Checking access…
      </div>
    );
  }

  if (onSalaryBook) {
    if (!auth.isSalaryBookAuthenticated()) {
      return <Navigate to="/salary-book/login" replace />;
    }
    return <SalaryBookLayout />;
  }

  if (onCredit) {
    if (!auth.isCreditAuthenticated()) {
      return <Navigate to="/credit-login" replace />;
    }
    return <CreditLayout />;
  }

  if (!auth.isMainAuthenticated()) {
    if (auth.isCreditAuthenticated()) {
      const creditUser = auth.getUser('credit');
      if (creditUser && isAccountsOnlyUser(creditUser)) {
        return <Navigate to="/pos-credit" replace />;
      }
    }
    return <Navigate to="/login" replace />;
  }
  return <Layout />;
}

function FullAppOnly({ children }: { children: React.ReactNode }) {
  if (!auth.isMainAuthenticated()) {
    return <Navigate to="/login" replace />;
  }
  if (isAccountsOnlyUser(auth.getUser('main'))) {
    return <Navigate to="/pos-credit" replace />;
  }
  return <>{children}</>;
}

function HideWhenMaskActive({ children }: { children: React.ReactNode }) {
  const user = auth.getUser('main');
  if (user?.emergency_mask_active) {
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
            <Routes>
              <Route path="/login" element={<Login />} />
              <Route path="/credit-login" element={<CreditLogin />} />
              <Route path="/salary-book/login" element={<SalaryBookLogin />} />
              <Route path="/register" element={<Register />} />
              <Route path="/vendor-purchases" element={<VendorPurchases />} />
              <Route path="/vendor-purchases/:id" element={<VendorPurchaseDetail />} />

              <Route path="/" element={<AppShell />}>
                {/* Credit apps */}
                <Route path="pos-credit" element={<POSCredit />} />
                <Route path="pos-credit-return" element={<POSCreditReturn />} />
                <Route path="credit-invoices" element={<CreditInvoices />} />
                <Route path="credit-invoices/:id" element={<CreditInvoiceDetail />} />
                <Route path="credit-returns/:id" element={<CreditReturnDetail />} />
                <Route path="credit-ledger" element={<CreditLedger />} />
                <Route path="credit-ledger/:customerId" element={<CreditLedgerDetail />} />

                {/* Salary book */}
                <Route path="salary-book" element={<Suspense fallback={<PageLoader />}><SalaryBookDashboard /></Suspense>} />
                <Route path="salary-book/employees" element={<Suspense fallback={<PageLoader />}><EmployeeList /></Suspense>} />
                <Route path="salary-book/employees/new" element={<EmployeeForm />} />
                <Route path="salary-book/employees/:id" element={<EmployeeDetails />} />
                <Route path="salary-book/employees/:id/edit" element={<EmployeeForm />} />
                <Route path="salary-book/attendance" element={<AttendancePage />} />
                <Route path="salary-book/calendar" element={<CalendarPage />} />
                <Route path="salary-book/holidays" element={<HolidaysPage />} />
                <Route path="salary-book/leaves" element={<LeaveList />} />
                <Route path="salary-book/advances" element={<AdvanceList />} />
                <Route
                  path="salary-book/salaries"
                  element={
                    <SalaryPageGate>
                      <SalaryBookPage />
                    </SalaryPageGate>
                  }
                />
                <Route
                  path="salary-book/salaries/:id"
                  element={
                    <SalaryPageGate>
                      <SalaryDetails />
                    </SalaryPageGate>
                  }
                />
                <Route path="salary-book/reports" element={<ReportsPage />} />
                <Route path="salary-book/devices" element={<DeviceMappingsPage />} />
                <Route path="salary-book/settings" element={<SettingsPage />} />
                <Route path="salary-book/profile" element={<ProfilePage />} />

                {/* Full inventory app */}
                <Route index element={<FullAppOnly><Suspense fallback={<PageLoader />}><POS /></Suspense></FullAppOnly>} />
                <Route path="dashboard" element={<FullAppOnly><Suspense fallback={<PageLoader />}><Dashboard /></Suspense></FullAppOnly>} />
                <Route path="dashboard/overall-profit-billing-details" element={<FullAppOnly><OverallProfitBillingDetails /></FullAppOnly>} />
                <Route path="dashboard/overall-pending-invoice-details" element={<FullAppOnly><OverallPendingInvoiceDetails /></FullAppOnly>} />
                <Route path="dashboard/wholesale-pending-cleared-details" element={<FullAppOnly><WholesalePendingClearedDetails /></FullAppOnly>} />
                <Route path="dashboard/metric-details" element={<FullAppOnly><DashboardMetricDetails /></FullAppOnly>} />
                <Route path="products" element={<FullAppOnly><Suspense fallback={<PageLoader />}><Products /></Suspense></FullAppOnly>} />
                <Route path="products/:id" element={<FullAppOnly><ProductDetail /></FullAppOnly>} />
                <Route path="pos" element={<FullAppOnly><Suspense fallback={<PageLoader />}><POS /></Suspense></FullAppOnly>} />
                <Route path="active-carts" element={<FullAppOnly><ActiveCartsOverview /></FullAppOnly>} />
                <Route path="pos-repair" element={<FullAppOnly><Suspense fallback={<PageLoader />}><POSRepair /></Suspense></FullAppOnly>} />
                <Route path="pos-repair-new" element={<FullAppOnly><RepairRegistration /></FullAppOnly>} />
                <Route path="customers" element={<FullAppOnly><Suspense fallback={<PageLoader />}><Customers /></Suspense></FullAppOnly>} />
                <Route path="personal-customers" element={<FullAppOnly><PersonalCustomers /></FullAppOnly>} />
                <Route path="purchases" element={<FullAppOnly><Suspense fallback={<PageLoader />}><Purchases /></Suspense></FullAppOnly>} />
                <Route path="purchases/:id" element={<FullAppOnly><PurchaseDetail /></FullAppOnly>} />
                <Route path="pricing" element={<FullAppOnly><Pricing /></FullAppOnly>} />
                <Route path="invoices" element={<FullAppOnly><Suspense fallback={<PageLoader />}><Invoices /></Suspense></FullAppOnly>} />
                <Route path="invoices/:id" element={<FullAppOnly><Suspense fallback={<PageLoader />}><InvoiceDetail /></Suspense></FullAppOnly>} />
                <Route path="invoices/:id/edit" element={<FullAppOnly><InvoiceEdit /></FullAppOnly>} />
                <Route path="credit-notes" element={<FullAppOnly><CreditNotes /></FullAppOnly>} />
                <Route path="credit-notes/:id" element={<FullAppOnly><CreditNoteShowcase /></FullAppOnly>} />
                <Route path="history" element={<FullAppOnly><History /></FullAppOnly>} />
                <Route path="reports" element={<FullAppOnly><Suspense fallback={<PageLoader />}><Reports /></Suspense></FullAppOnly>} />
                <Route path="replacement" element={<FullAppOnly><Replacement /></FullAppOnly>} />
                <Route path="replacement/pos" element={<FullAppOnly><ReplacementPOS /></FullAppOnly>} />
                <Route path="replacement/replace-product" element={<FullAppOnly><ReplaceProduct /></FullAppOnly>} />
                <Route path="replacement/return-to-stock" element={<FullAppOnly><ReturnToStock /></FullAppOnly>} />
                <Route path="replacement/credit-note" element={<FullAppOnly><CreditNoteReplacement /></FullAppOnly>} />
                <Route path="repairs" element={<FullAppOnly><Repairs /></FullAppOnly>} />
                <Route path="ledger" element={<FullAppOnly><Ledger /></FullAppOnly>} />
                <Route path="ledger/:customerId" element={<FullAppOnly><LedgerDetail /></FullAppOnly>} />
                <Route path="personal-ledger" element={<FullAppOnly><PersonalLedgerLayout /></FullAppOnly>}>
                  <Route index element={<PersonalLedger />} />
                  <Route path=":customerId" element={<PersonalLedgerDetail />} />
                </Route>
                <Route path="internal-ledger" element={<FullAppOnly><HideWhenMaskActive><InternalLedger /></HideWhenMaskActive></FullAppOnly>} />
                <Route path="internal-ledger/:customerId" element={<FullAppOnly><HideWhenMaskActive><InternalLedgerDetail /></HideWhenMaskActive></FullAppOnly>} />
                <Route path="payment-reminders" element={<FullAppOnly><HideWhenMaskActive><PaymentReminders /></HideWhenMaskActive></FullAppOnly>} />
                <Route path="expenses" element={<FullAppOnly><Expenses /></FullAppOnly>} />
                <Route path="payments" element={<FullAppOnly><Payments /></FullAppOnly>} />
                <Route path="stock" element={<FullAppOnly><StockOverview /></FullAppOnly>} />
                <Route path="stock-alerts" element={<FullAppOnly><StockAlerts /></FullAppOnly>} />
                <Route path="stores" element={<FullAppOnly><Stores /></FullAppOnly>} />
                <Route path="search" element={<FullAppOnly><Suspense fallback={<PageLoader />}><Search /></Suspense></FullAppOnly>} />
                <Route path="vendors" element={<FullAppOnly><Vendors /></FullAppOnly>} />
                <Route path="categories-brands" element={<FullAppOnly><CategoriesBrands /></FullAppOnly>} />
                <Route path="custom-nav-links" element={<FullAppOnly><CustomNavLinks /></FullAppOnly>} />
                <Route path="defective-move-outs" element={<FullAppOnly><DefectiveMoveOuts /></FullAppOnly>} />
                <Route path="defective-move-outs/adjusted" element={<FullAppOnly><DefectiveAdjustedInvoices /></FullAppOnly>} />
              </Route>
            </Routes>
          </BrowserRouter>
        </ToastProvider>
      </QueryClientProvider>
    </ErrorBoundary>
  );
}

export default App;
