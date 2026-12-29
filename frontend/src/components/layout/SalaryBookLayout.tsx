import { Outlet, Link, useNavigate, useLocation } from 'react-router-dom';
import { useEffect, useState } from 'react';
import { auth } from '../../lib/auth';
import { applySalaryBookPwa, initials } from '../../lib/salaryBookPwa';
import SalaryBookSplash from '../../pages/salary-book/components/SalaryBookSplash';
import { SalaryBookTutorialProvider } from '../../pages/salary-book/tutorial/SalaryBookTutorial';
import { isSalaryBookTutorialRunning } from '../../pages/salary-book/tutorial/activeFlag';
import { cx } from '../../pages/salary-book/ui/tokens';
import EmojiClipboardBar from '../ui/EmojiClipboardBar';
import {
  Home,
  Users,
  ClipboardCheck,
  MoreHorizontal,
  LogOut,
  BookOpen,
  CalendarDays,
  Umbrella,
  BarChart3,
  Settings,
  UserRound,
  X,
  Fingerprint,
  Wallet,
} from 'lucide-react';

type NavItem = {
  path: string;
  label: string;
  icon: typeof Home;
  exact?: boolean;
  tutorial?: string;
};

const PRIMARY: NavItem[] = [
  { path: '/salary-book', label: 'Home', icon: Home, exact: true, tutorial: 'nav-home' },
  { path: '/salary-book/employees', label: 'Employees', icon: Users, tutorial: 'nav-employees' },
  { path: '/salary-book/attendance', label: 'Attendance', icon: ClipboardCheck, tutorial: 'nav-attendance' },
  { path: '/salary-book/calendar', label: 'Calendar', icon: CalendarDays, tutorial: 'nav-calendar' },
];

const WORK: NavItem[] = [
  { path: '/salary-book', label: 'Home', icon: Home, exact: true, tutorial: 'nav-home' },
  { path: '/salary-book/attendance', label: 'Attendance', icon: ClipboardCheck, tutorial: 'nav-attendance' },
  { path: '/salary-book/calendar', label: 'Calendar', icon: CalendarDays, tutorial: 'nav-calendar' },
  { path: '/salary-book/holidays', label: 'Holidays', icon: CalendarDays },
  { path: '/salary-book/leaves', label: 'Leaves', icon: Umbrella, tutorial: 'nav-leaves' },
];

const PEOPLE: NavItem[] = [
  { path: '/salary-book/employees', label: 'Employees', icon: Users, tutorial: 'nav-employees' },
];

const PAY: NavItem[] = [
  { path: '/salary-book/salaries', label: 'Salary Book', icon: BookOpen, tutorial: 'nav-salaries' },
  { path: '/salary-book/advances', label: 'Advances', icon: Wallet, tutorial: 'nav-advances' },
  { path: '/salary-book/reports', label: 'Reports', icon: BarChart3, tutorial: 'nav-reports' },
];

const SYSTEM: NavItem[] = [
  { path: '/salary-book/devices', label: 'Devices', icon: Fingerprint, tutorial: 'nav-devices' },
  { path: '/salary-book/settings', label: 'Settings', icon: Settings, tutorial: 'nav-settings' },
  { path: '/salary-book/profile', label: 'Profile', icon: UserRound, tutorial: 'nav-profile' },
];

const MORE = [...WORK.slice(3), ...PAY, ...SYSTEM];

const MORE_GROUPS: Array<{ label: string; items: NavItem[] }> = [
  { label: 'Work', items: [{ path: '/salary-book/leaves', label: 'Leaves', icon: Umbrella, tutorial: 'nav-leaves' }] },
  { label: 'Pay', items: PAY },
  { label: 'System', items: SYSTEM },
];

function isActive(pathname: string, path: string, exact?: boolean) {
  if (exact) return pathname === path;
  return pathname === path || pathname.startsWith(`${path}/`);
}

function NavLink({
  path,
  label,
  icon: Icon,
  exact,
  onClick,
  sidebar,
  tutorial,
}: NavItem & { onClick?: () => void; sidebar?: boolean }) {
  const location = useLocation();
  const active = isActive(location.pathname, path, exact);
  if (sidebar) {
    return (
      <Link
        to={path}
        onClick={onClick}
        data-tutorial={tutorial}
        className={cx(
          'flex items-center gap-3 px-3 py-2 rounded-lg text-sm font-medium min-h-10',
          active ? 'bg-emerald-50 text-emerald-900' : 'text-slate-600 hover:bg-slate-50'
        )}
      >
        <Icon className="h-4.5 w-4.5 h-4 w-4 shrink-0" />
        {label}
      </Link>
    );
  }
  return (
    <Link
      to={path}
      onClick={onClick}
      data-tutorial={tutorial}
      className={cx(
        'flex flex-col items-center justify-center py-2 min-h-14 text-[11px] font-medium',
        active ? 'text-emerald-700' : 'text-slate-500'
      )}
    >
      <Icon className="h-5 w-5 mb-0.5" />
      {label}
    </Link>
  );
}

function SidebarGroup({ label, items }: { label: string; items: NavItem[] }) {
  return (
    <div className="space-y-0.5">
      <div className="px-3 pt-3 pb-1 text-[10px] font-semibold uppercase tracking-wider text-slate-400">
        {label}
      </div>
      {items.map((item) => (
        <NavLink key={item.path} {...item} sidebar />
      ))}
    </div>
  );
}

export default function SalaryBookLayout() {
  const navigate = useNavigate();
  const location = useLocation();
  const [user, setUser] = useState(auth.getUser('salary_book'));
  const [ready, setReady] = useState(Boolean(auth.getUser('salary_book')));
  const [moreOpen, setMoreOpen] = useState(false);
  const [routeLoading, setRouteLoading] = useState(false);

  useEffect(() => {
    applySalaryBookPwa();
  }, []);

  useEffect(() => {
    setRouteLoading(true);
    const t = window.setTimeout(() => setRouteLoading(false), 450);
    return () => window.clearTimeout(t);
  }, [location.pathname]);

  useEffect(() => {
    const load = async () => {
      if (!auth.isSalaryBookAuthenticated()) {
        navigate('/salary-book/login');
        return;
      }
      try {
        const loaded = await auth.loadUser('salary_book');
        setUser(loaded);
      } catch (err: any) {
        if (err?.response?.status === 401) {
          auth.logout('salary_book');
          navigate('/salary-book/login');
          return;
        }
      } finally {
        setReady(true);
      }
    };
    load();

    const keepAlive = async () => {
      try {
        await auth.keepSalaryBookSessionAlive();
      } catch (err: any) {
        if (err?.response?.status === 401) {
          auth.logout('salary_book');
          navigate('/salary-book/login');
        }
      }
    };
    void keepAlive();
    const id = window.setInterval(keepAlive, 10 * 60 * 1000);
    const onVisible = () => {
      if (document.visibilityState === 'visible') void keepAlive();
    };
    document.addEventListener('visibilitychange', onVisible);
    return () => {
      window.clearInterval(id);
      document.removeEventListener('visibilitychange', onVisible);
    };
  }, [navigate]);

  useEffect(() => {
    if (isSalaryBookTutorialRunning()) return;
    setMoreOpen(false);
  }, [location.pathname]);

  const handleLogout = () => {
    auth.logout('salary_book');
    navigate('/salary-book/login');
  };

  const moreActive = MORE.some((item) => isActive(location.pathname, item.path));

  if (!ready) {
    return <SalaryBookSplash message="Opening your workspace…" />;
  }

  return (
    <SalaryBookTutorialProvider userId={user?.id} moreOpen={moreOpen} setMoreOpen={setMoreOpen}>
      <div className="min-h-[100dvh] bg-slate-50 flex">
        {routeLoading && (
          <div className="fixed top-0 left-0 right-0 z-50 h-0.5 bg-slate-200">
            <div className="h-full w-2/3 bg-emerald-700 animate-pulse" />
          </div>
        )}

        <aside className="hidden lg:flex lg:flex-col w-60 xl:w-64 bg-white border-r border-slate-200 sticky top-0 h-screen shrink-0">
          <Link to="/salary-book/profile" className="px-5 h-16 flex items-center gap-3 border-b border-slate-200">
            <span className="h-9 w-9 rounded-full bg-emerald-700 text-white text-sm font-semibold flex items-center justify-center">
              {initials(user)}
            </span>
            <div className="min-w-0">
              <div className="font-semibold text-slate-900 truncate">
                {user?.first_name || user?.username || 'Salary Book'}
              </div>
              <div className="text-xs text-slate-500 truncate">Profile</div>
            </div>
          </Link>
          <nav className="flex-1 p-2 overflow-y-auto">
            <SidebarGroup label="Work" items={WORK} />
            <SidebarGroup label="People" items={PEOPLE} />
            <SidebarGroup label="Pay" items={PAY} />
            <SidebarGroup label="System" items={SYSTEM} />
          </nav>
          <div className="p-3 border-t border-slate-200">
            <button
              type="button"
              onClick={handleLogout}
              className="w-full inline-flex items-center gap-2 px-3 py-2.5 text-sm text-slate-600 hover:text-red-600 hover:bg-red-50 rounded-lg min-h-11"
            >
              <LogOut className="h-4 w-4" />
              Logout
            </button>
          </div>
        </aside>

        <div className="flex-1 min-w-0 flex flex-col">
          <header className="bg-white/95 backdrop-blur border-b border-slate-200 sticky top-0 z-30 lg:hidden pt-[env(safe-area-inset-top)]">
            <div className="max-w-lg mx-auto w-full px-3 sm:px-4 h-14 flex items-center justify-between gap-2">
              <div className="min-w-0">
                <div className="font-semibold text-slate-900 truncate">Salary Book</div>
                <div className="text-xs text-slate-500 truncate">{user?.username || '…'}</div>
              </div>
              <EmojiClipboardBar className="shrink-0" />
              <Link
                to="/salary-book/profile"
                className="h-10 w-10 shrink-0 rounded-full bg-emerald-700 text-white text-sm font-semibold flex items-center justify-center"
                aria-label="Open profile"
              >
                {initials(user)}
              </Link>
            </div>
          </header>

          <main className="flex-1 w-full pb-24 lg:pb-8">
            <div className="w-full max-w-2xl mx-auto lg:max-w-none px-3 py-4 sm:px-5 lg:px-6 xl:px-8 lg:py-6">
              <Outlet />
            </div>
          </main>
        </div>

        {moreOpen && (
          <div className="fixed inset-0 z-40 lg:hidden">
            <div className="absolute inset-0 bg-slate-900/40" onClick={() => setMoreOpen(false)} />
            <div className="absolute bottom-0 left-0 right-0 bg-white rounded-t-2xl p-4 pb-[max(2rem,env(safe-area-inset-bottom))] max-w-lg mx-auto shadow-xl">
              <div className="flex items-center justify-between mb-2">
                <h3 className="font-semibold text-slate-900">More</h3>
                <button type="button" className="p-2 rounded-lg hover:bg-slate-100" onClick={() => setMoreOpen(false)} aria-label="Close">
                  <X className="h-5 w-5" />
                </button>
              </div>
              <div className="space-y-3">
                {MORE_GROUPS.map((group) => (
                  <div key={group.label}>
                    <div className="px-3 pb-1 text-[10px] font-semibold uppercase tracking-wider text-slate-400">
                      {group.label}
                    </div>
                    <div className="grid grid-cols-1 gap-0.5">
                      {group.items.map((item) => (
                        <NavLink key={item.path} {...item} sidebar onClick={() => setMoreOpen(false)} />
                      ))}
                    </div>
                  </div>
                ))}
              </div>
            </div>
          </div>
        )}

        <nav className="lg:hidden fixed bottom-0 left-0 right-0 z-30 bg-white border-t border-slate-200 pb-[env(safe-area-inset-bottom)]">
          <div className="max-w-lg mx-auto grid grid-cols-5">
            {PRIMARY.map((item) => (
              <NavLink key={item.path} {...item} />
            ))}
            <button
              type="button"
              data-tutorial="nav-more"
              onClick={() => setMoreOpen(true)}
              className={cx(
                'flex flex-col items-center justify-center py-2 min-h-14 text-[11px] font-medium',
                moreActive ? 'text-emerald-700' : 'text-slate-500'
              )}
            >
              <MoreHorizontal className="h-5 w-5 mb-0.5" />
              More
            </button>
          </div>
        </nav>
      </div>
    </SalaryBookTutorialProvider>
  );
}
