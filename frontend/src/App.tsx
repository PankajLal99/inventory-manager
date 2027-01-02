import { BrowserRouter, Routes, Route, Navigate, useLocation } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { Suspense, lazy, useEffect, useState } from 'react';
import { ErrorBoundary } from './components/ErrorBoundary';
import { ToastProvider } from './lib/toast';
import { auth } from './lib/auth';
import { isCreditAppPath, isSalaryBookPath } from './lib/authPaths';
import { isAccountsOnlyUser } from './pages/credit/creditLedgerUtils';

// Eager load authentication pages (small, used immediately)
import Login from './pages/auth/Login';
import CreditLogin from './pages/auth/CreditLogin';
import Register from './pages/auth/Register';

// Eager load layout components (used on every page)
import Layout from './components/layout/Layout';
import CreditLayout from './components/layout/CreditLayout';
import SalaryBookLayout from './components/layout/SalaryBookLayout';

// Route-level code splitting so Main POS, Credit Ledger, and Salary Book load independently
const Dashboard = lazy(() => import('./pages/dashboard/Dashboard'));
const Products = lazy(() => import('./pages/products/Products'));
const POS = lazy(() => import('./pages/pos/POS'));
const POSRepair = lazy(() => import('./pages/pos/POSRepair'));
const Customers = lazy(() => import('./pages/customers/Customers'));
const WabaConfig = lazy(() => import('./pages/waba/WabaConfig'));
const Invoices = lazy(() => import('./pages/invoices/Invoices'));
const InvoiceDetail = lazy(() => import('./pages/invoices/InvoiceDetail'));
const Purchases = lazy(() => import('./pages/purchases/Purchases'));
const SalaryBookDashboard = lazy(() => import('./pages/salary-book/Dashboard'));
const EmployeeList = lazy(() => import('./pages/salary-book/EmployeeList'));
const Reports = lazy(() => import('./pages/reports/Reports'));
const Search = lazy(() => import('./pages/search/Search'));
const ProductDetail = lazy(() => import('./pages/products/ProductDetail'));
const RepairRegistration = lazy(() => import('./pages/pos/RepairRegistration'));
const ActiveCartsOverview = lazy(() => import('./pages/pos/ActiveCartsOverview'));
const PersonalCustomers = lazy(() => import('./pages/customers/PersonalCustomers'));
const PurchaseDetail = lazy(() => import('./pages/purchases/PurchaseDetail'));
const Pricing = lazy(() => import('./pages/pricing/Pricing'));
const History = lazy(() => import('./pages/history/History'));
const InvoiceEdit = lazy(() => import('./pages/invoices/InvoiceEdit'));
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
const PersonalLedgerLayout = lazy(() => import('./pages/ledger/PersonalLedgerLayout'));
const InternalLedger = lazy(() => import('./pages/ledger/InternalLedger'));
const InternalLedgerDetail = lazy(() => import('./pages/ledger/InternalLedgerDetail'));
const Stores = lazy(() => import('./pages/stores/Stores'));
const VendorPurchases = lazy(() => import('./pages/purchases/VendorPurchases'));
const VendorPurchaseDetail = lazy(() => import('./pages/purchases/VendorPurchaseDetail'));
const Vendors = lazy(() => import('./pages/vendors/Vendors'));
const CategoriesBrands = lazy(() => import('./pages/catalog/CategoriesBrands'));
const CustomNavLinks = lazy(() => import('./pages/admin/CustomNavLinks'));
const DefectiveMoveOuts = lazy(() => import('./pages/defective/DefectiveMoveOuts'));
const DefectiveAdjustedInvoices = lazy(() => import('./pages/defective/DefectiveAdjustedInvoices'));
const PaymentReminders = lazy(() => import('./pages/payment-reminders/PaymentReminders'));
const Expenses = lazy(() => import('./pages/expenses/Expenses'));
const Payments = lazy(() => import('./pages/payments/Payments'));
const StockOverview = lazy(() => import('./pages/stock/StockOverview'));
const StockAlerts = lazy(() => import('./pages/stock/StockAlerts'));
const OverallProfitBillingDetails = lazy(() => import('./pages/dashboard/OverallProfitBillingDetails'));
const OverallPendingInvoiceDetails = lazy(() => import('./pages/dashboard/OverallPendingInvoiceDetails'));
const WholesalePendingClearedDetails = lazy(() => import('./pages/dashboard/WholesalePendingClearedDetails'));
const DashboardMetricDetails = lazy(() => import('./pages/dashboard/DashboardMetricDetails'));
const POSCredit = lazy(() => import('./pages/credit/POSCredit'));
const POSCreditReturn = lazy(() => import('./pages/credit/POSCreditReturn'));
const CreditInvoices = lazy(() => import('./pages/credit/CreditInvoices'));
const CreditInvoiceDetail = lazy(() => import('./pages/credit/CreditInvoiceDetail'));
const CreditReturnDetail = lazy(() => import('./pages/credit/CreditReturnDetail'));
const CreditLedger = lazy(() => import('./pages/credit/CreditLedger'));
const CreditLedgerDetail = lazy(() => import('./pages/credit/CreditLedgerDetail'));
const SalaryBookLogin = lazy(() => import('./pages/salary-book/SalaryBookLogin'));
const EmployeeForm = lazy(() => import('./pages/salary-book/EmployeeForm'));
const EmployeeDetails = lazy(() => import('./pages/salary-book/EmployeeDetails'));
const AttendancePage = lazy(() => import('./pages/salary-book/AttendancePage'));
const LeaveList = lazy(() => import('./pages/salary-book/LeaveList'));
const SalaryBookPage = lazy(() => import('./pages/salary-book/SalaryBookPage'));
const SalaryDetails = lazy(() => import('./pages/salary-book/SalaryDetails'));
const SalaryPageGate = lazy(() => import('./pages/salary-book/components/SalaryPageGate'));
const ReportsPage = lazy(() => import('./pages/salary-book/ReportsPage'));
const SettingsPage = lazy(() => import('./pages/salary-book/SettingsPage'));
const CalendarPage = lazy(() => import('./pages/salary-book/CalendarPage'));
const HolidaysPage = lazy(() => import('./pages/salary-book/HolidaysPage'));
const ProfilePage = lazy(() => import('./pages/salary-book/ProfilePage'));
const DeviceMappingsPage = lazy(() => import('./pages/salary-book/DeviceMappingsPage'));
const AdvanceList = lazy(() => import('./pages/salary-book/AdvanceList'));
const PlatformTenants = lazy(() => import('./pages/admin/PlatformTenants'));
const AcceptInvitation = lazy(() => import('./pages/auth/Register'));

const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      refetchOnWindowFocus: false,
      retry: 1,
      staleTime: 0,
      gcTime: 0,
    },
  },
});

export const getCacheConfig = () => ({
  staleTime: 0,
  gcTime: 0,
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
            <Suspense
              fallback={
                <div className="min-h-screen flex items-center justify-center bg-gray-50 text-sm text-gray-500">
                  Loading…
                </div>
              }
            >
              <Routes>
              <Route path="/login" element={<Login />} />
              <Route path="/credit-login" element={<CreditLogin />} />
              <Route path="/salary-book/login" element={<SalaryBookLogin />} />
              <Route path="/register" element={<Register />} />
              <Route path="/accept-invitation" element={<AcceptInvitation />} />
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
                <Route path="salary-book" element={<SalaryBookDashboard />} />
                <Route path="salary-book/employees" element={<EmployeeList />} />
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
                <Route index element={<FullAppOnly><POS /></FullAppOnly>} />
                <Route path="dashboard" element={<FullAppOnly><Dashboard /></FullAppOnly>} />
                <Route path="dashboard/overall-profit-billing-details" element={<FullAppOnly><OverallProfitBillingDetails /></FullAppOnly>} />
                <Route path="dashboard/overall-pending-invoice-details" element={<FullAppOnly><OverallPendingInvoiceDetails /></FullAppOnly>} />
                <Route path="dashboard/wholesale-pending-cleared-details" element={<FullAppOnly><WholesalePendingClearedDetails /></FullAppOnly>} />
                <Route path="dashboard/metric-details" element={<FullAppOnly><DashboardMetricDetails /></FullAppOnly>} />
                <Route path="products" element={<FullAppOnly><Products /></FullAppOnly>} />
                <Route path="products/:id" element={<FullAppOnly><ProductDetail /></FullAppOnly>} />
                <Route path="pos" element={<FullAppOnly><POS /></FullAppOnly>} />
                <Route path="active-carts" element={<FullAppOnly><ActiveCartsOverview /></FullAppOnly>} />
                <Route path="pos-repair" element={<FullAppOnly><POSRepair /></FullAppOnly>} />
                <Route path="pos-repair-new" element={<FullAppOnly><RepairRegistration /></FullAppOnly>} />
                <Route path="customers" element={<FullAppOnly><Customers /></FullAppOnly>} />
                <Route path="waba-config" element={<FullAppOnly><WabaConfig /></FullAppOnly>} />
                <Route path="personal-customers" element={<FullAppOnly><PersonalCustomers /></FullAppOnly>} />
                <Route path="purchases" element={<FullAppOnly><Purchases /></FullAppOnly>} />
                <Route path="purchases/:id" element={<FullAppOnly><PurchaseDetail /></FullAppOnly>} />
                <Route path="pricing" element={<FullAppOnly><Pricing /></FullAppOnly>} />
                <Route path="invoices" element={<FullAppOnly><Invoices /></FullAppOnly>} />
                <Route path="invoices/:id" element={<FullAppOnly><InvoiceDetail /></FullAppOnly>} />
                <Route path="invoices/:id/edit" element={<FullAppOnly><InvoiceEdit /></FullAppOnly>} />
                <Route path="credit-notes" element={<FullAppOnly><CreditNotes /></FullAppOnly>} />
                <Route path="credit-notes/:id" element={<FullAppOnly><CreditNoteShowcase /></FullAppOnly>} />
                <Route path="history" element={<FullAppOnly><History /></FullAppOnly>} />
                <Route path="reports" element={<FullAppOnly><Reports /></FullAppOnly>} />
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
                <Route path="search" element={<FullAppOnly><Search /></FullAppOnly>} />
                <Route path="vendors" element={<FullAppOnly><Vendors /></FullAppOnly>} />
                <Route path="categories-brands" element={<FullAppOnly><CategoriesBrands /></FullAppOnly>} />
                <Route path="custom-nav-links" element={<FullAppOnly><CustomNavLinks /></FullAppOnly>} />
                <Route path="platform/tenants" element={<FullAppOnly><PlatformTenants /></FullAppOnly>} />
                <Route path="defective-move-outs" element={<FullAppOnly><DefectiveMoveOuts /></FullAppOnly>} />
                <Route path="defective-move-outs/adjusted" element={<FullAppOnly><DefectiveAdjustedInvoices /></FullAppOnly>} />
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
