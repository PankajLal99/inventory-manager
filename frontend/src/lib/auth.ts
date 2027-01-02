import { authApi, salaryBookApi } from './api';
import {
  getAuthScopeForPath,
  getLoginPathForScope,
  type AuthScope,
} from './authPaths';

export type { AuthScope } from './authPaths';
export {
  getAuthScopeForPath,
  isCreditAppPath,
  isSalaryBookPath,
  CREDIT_APP_PATH_PREFIXES,
} from './authPaths';

export interface User {
  id: number;
  username: string;
  email: string;
  first_name: string;
  last_name: string;
  phone?: string;
  date_joined?: string;
  role?: {
    id: number;
    name: string;
  };
  groups?: string[];
  store?: {
    id: number;
    name: string;
    shop_type: string;
  };
  can_access_dashboard?: boolean;
  can_access_reports?: boolean;
  can_access_customers?: boolean;
  can_access_ledger?: boolean;
  can_access_history?: boolean;
  is_admin?: boolean;
  is_staff?: boolean;
  is_superuser?: boolean;
  emergency_mask_active?: boolean;
  emergency_mask_percent?: number;
  emergency_mask_visibility_days?: number;
  workspace?: Workspace;
  workspaces?: Workspace[];
}

export interface Workspace {
  id: string;
  name: string;
  slug: string;
  short_code: string;
  timezone: string;
  currency: string;
  is_default: boolean;
  is_tenant_admin: boolean;
}

const KEYS: Record<AuthScope, { access: string; refresh: string }> = {
  main: { access: 'access_token', refresh: 'refresh_token' },
  credit: { access: 'credit_access_token', refresh: 'credit_refresh_token' },
  salary_book: { access: 'salary_book_access_token', refresh: 'salary_book_refresh_token' },
};

function accessKey(scope: AuthScope) {
  return KEYS[scope].access;
}

function refreshKey(scope: AuthScope) {
  return KEYS[scope].refresh;
}

let mainUser: User | null = null;
let creditUser: User | null = null;
let salaryBookUser: User | null = null;

const userLoadVersions: Record<AuthScope, number> = { main: 0, credit: 0, salary_book: 0 };
const pendingUserLoads: Partial<Record<AuthScope, {
  access: string | null;
  refresh: string | null;
  promise: Promise<User>;
}>> = {};

function invalidateUserLoad(scope: AuthScope) {
  userLoadVersions[scope] += 1;
  delete pendingUserLoads[scope];
}

function getSlot(scope: AuthScope): User | null {
  if (scope === 'credit') return creditUser;
  if (scope === 'salary_book') return salaryBookUser;
  return mainUser;
}

function setSlot(scope: AuthScope, user: User | null) {
  if (scope === 'credit') creditUser = user;
  else if (scope === 'salary_book') salaryBookUser = user;
  else mainUser = user;
}

export const auth = {
  acceptInvitation: async (data: {
    token: string;
    username: string;
    email: string;
    password: string;
  }) => {
    const response = await authApi.acceptInvitation(data);
    const { access, refresh } = response.data;
    if (access && refresh) {
      invalidateUserLoad('main');
      localStorage.setItem(KEYS.main.access, access);
      localStorage.setItem(KEYS.main.refresh, refresh);
      await auth.loadUser('main');
    }
    return response.data;
  },

  switchWorkspace: async (tenantId: string) => {
    const response = await authApi.switchWorkspace(tenantId);
    const { access, refresh } = response.data;
    invalidateUserLoad('main');
    localStorage.setItem(KEYS.main.access, access);
    localStorage.setItem(KEYS.main.refresh, refresh);
    const user = await auth.loadUser('main');
    return { ...response.data, user };
  },

  /**
   * Log into main, credit, or salary book independently.
   */
  login: async (
    username: string,
    password: string,
    options?: { creditPortal?: boolean; salaryBook?: boolean }
  ) => {
    const scope: AuthScope = options?.salaryBook
      ? 'salary_book'
      : options?.creditPortal
        ? 'credit'
        : 'main';
    const response = options?.salaryBook
      ? await salaryBookApi.login(username, password)
      : await authApi.login(username, password);
    const { access, refresh } = response.data;
    invalidateUserLoad(scope);
    localStorage.setItem(accessKey(scope), access);
    localStorage.setItem(refreshKey(scope), refresh);
    await auth.loadUser(scope);
    return response.data;
  },

  logout: (scope?: AuthScope) => {
    const active = scope ?? getAuthScopeForPath();
    invalidateUserLoad(active);
    localStorage.removeItem(accessKey(active));
    localStorage.removeItem(refreshKey(active));
    setSlot(active, null);
  },

  getAccessToken: (scope?: AuthScope) => {
    const s = scope ?? getAuthScopeForPath();
    return localStorage.getItem(accessKey(s));
  },

  getRefreshToken: (scope?: AuthScope) => {
    const s = scope ?? getAuthScopeForPath();
    return localStorage.getItem(refreshKey(s));
  },

  setAccessToken: (token: string, scope?: AuthScope) => {
    const s = scope ?? getAuthScopeForPath();
    invalidateUserLoad(s);
    localStorage.setItem(accessKey(s), token);
  },

  clearSessionTokens: (scope: AuthScope) => {
    invalidateUserLoad(scope);
    localStorage.removeItem(accessKey(scope));
    localStorage.removeItem(refreshKey(scope));
    setSlot(scope, null);
  },

  isCreditPortalSession: (pathname?: string) => getAuthScopeForPath(pathname) === 'credit',

  getLoginPath: (pathname?: string) => getLoginPathForScope(getAuthScopeForPath(pathname)),

  loadUser: async (scope?: AuthScope) => {
    const s = scope ?? getAuthScopeForPath();
    const access = localStorage.getItem(accessKey(s));
    const refresh = localStorage.getItem(refreshKey(s));
    const pending = pendingUserLoads[s];
    if (pending && pending.access === access && pending.refresh === refresh) {
      return pending.promise;
    }

    const version = userLoadVersions[s];
    const isPending = () =>
      userLoadVersions[s] === version && pendingUserLoads[s]?.promise === promise;
    const promise: Promise<User> = Promise.resolve().then(async () => {
      try {
        if (!isPending()) throw new Error('Authentication session changed during user lookup');
        let token = localStorage.getItem(accessKey(s));
        if (!token && s === 'salary_book' && localStorage.getItem(refreshKey(s))) {
          await auth.keepSalaryBookSessionAlive();
          token = localStorage.getItem(accessKey(s));
        }
        if (!token) {
          throw new Error('Not authenticated');
        }
        const response = s === 'salary_book' ? await salaryBookApi.me() : await authApi.me(s);
        const currentToken = localStorage.getItem(accessKey(s));
        if (userLoadVersions[s] !== version || !currentToken) {
          throw new Error('Authentication session changed during user lookup');
        }
        setSlot(s, response.data);
        return response.data as User;
      } catch (error) {
        if (isPending()) setSlot(s, null);
        throw error;
      }
    }).finally(() => {
      if (pendingUserLoads[s]?.promise === promise) delete pendingUserLoads[s];
    });
    pendingUserLoads[s] = { access, refresh, promise };
    return promise;
  },

  getUser: (scope?: AuthScope) => {
    const s = scope ?? getAuthScopeForPath();
    return getSlot(s);
  },

  setUser: (user: User | null, scope?: AuthScope) => {
    const s = scope ?? getAuthScopeForPath();
    setSlot(s, user);
  },

  isAuthenticated: (scope?: AuthScope) => {
    const s = scope ?? getAuthScopeForPath();
    return !!localStorage.getItem(accessKey(s));
  },

  isMainAuthenticated: () => !!localStorage.getItem(KEYS.main.access),
  isCreditAuthenticated: () => !!localStorage.getItem(KEYS.credit.access),
  isSalaryBookAuthenticated: () =>
    !!localStorage.getItem(KEYS.salary_book.access) ||
    !!localStorage.getItem(KEYS.salary_book.refresh),

  /**
   * Keep Salary Book signed in. Call while the app is open.
   * Session ends on logout or when the account password changes.
   */
  keepSalaryBookSessionAlive: async () => {
    const refresh = localStorage.getItem(KEYS.salary_book.refresh);
    if (!refresh) throw new Error('Not authenticated');
    const version = userLoadVersions.salary_book;
    const response = await salaryBookApi.refresh(refresh);
    if (userLoadVersions.salary_book !== version ||
        localStorage.getItem(KEYS.salary_book.refresh) !== refresh) {
      throw new Error('Authentication session changed during refresh');
    }
    const { access, refresh: nextRefresh } = response.data;
    localStorage.setItem(KEYS.salary_book.access, access);
    if (nextRefresh) localStorage.setItem(KEYS.salary_book.refresh, nextRefresh);
    return response.data;
  },

  promoteMainSessionToCredit: async () => {
    const access = localStorage.getItem(KEYS.main.access);
    const refresh = localStorage.getItem(KEYS.main.refresh);
    if (!access) {
      throw new Error('Not authenticated');
    }
    invalidateUserLoad('main');
    invalidateUserLoad('credit');
    localStorage.setItem(KEYS.credit.access, access);
    if (refresh) localStorage.setItem(KEYS.credit.refresh, refresh);
    localStorage.removeItem(KEYS.main.access);
    localStorage.removeItem(KEYS.main.refresh);
    mainUser = null;
    return auth.loadUser('credit');
  },
};
