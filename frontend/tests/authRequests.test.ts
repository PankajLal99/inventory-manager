import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { AxiosHeaders, type AxiosResponse } from 'axios';
import { auth } from '../src/lib/auth';
import { authApi, salaryBookApi } from '../src/lib/api';

vi.mock('../src/lib/api', () => ({
  authApi: { me: vi.fn(), login: vi.fn(), register: vi.fn() },
  salaryBookApi: { me: vi.fn(), login: vi.fn(), refresh: vi.fn() },
}));

function deferred<T>() {
  let resolve!: (value: T) => void;
  let reject!: (reason: Error) => void;
  const promise = new Promise<T>((res, rej) => { resolve = res; reject = rej; });
  return { promise, resolve, reject };
}

const user = { id: 1, username: 'test', email: '', first_name: '', last_name: '' };

function response<T>(data: T, token?: string): AxiosResponse<T> {
  return {
    data,
    status: 200,
    statusText: 'OK',
    headers: {},
    config: { headers: new AxiosHeaders(token ? { Authorization: `Bearer ${token}` } : {}) },
  };
}

beforeEach(() => {
  const values = new Map<string, string>();
  vi.stubGlobal('localStorage', {
    getItem: (key: string) => values.get(key) ?? null,
    setItem: (key: string, value: string) => values.set(key, value),
    removeItem: (key: string) => values.delete(key),
  });
  vi.clearAllMocks();
  auth.clearSessionTokens('main');
  auth.clearSessionTokens('credit');
  auth.clearSessionTokens('salary_book');
});

afterEach(() => vi.unstubAllGlobals());

describe('user profile requests', () => {
  it('shares simultaneous requests but fetches again after completion', async () => {
    localStorage.setItem('access_token', 'main-token');
    const pending = deferred<AxiosResponse<typeof user>>();
    vi.mocked(authApi.me).mockReturnValueOnce(pending.promise);

    const first = auth.loadUser('main');
    const second = auth.loadUser('main');
    await Promise.resolve();
    expect(authApi.me).toHaveBeenCalledTimes(1);
    pending.resolve(response(user, 'main-token'));
    await expect(Promise.all([first, second])).resolves.toEqual([user, user]);

    vi.mocked(authApi.me).mockResolvedValueOnce(response(user, 'main-token'));
    await auth.loadUser('main');
    expect(authApi.me).toHaveBeenCalledTimes(2);
  });

  it('keeps main and credit requests separate', async () => {
    localStorage.setItem('access_token', 'main-token');
    localStorage.setItem('credit_access_token', 'credit-token');
    vi.mocked(authApi.me).mockImplementation(async (scope) => response(user, scope === 'credit' ? 'credit-token' : 'main-token'));
    await Promise.all([auth.loadUser('main'), auth.loadUser('credit')]);
    expect(authApi.me).toHaveBeenCalledTimes(2);
    expect(authApi.me).toHaveBeenCalledWith('main');
    expect(authApi.me).toHaveBeenCalledWith('credit');
  });

  it('propagates failures and permits a retry', async () => {
    localStorage.setItem('access_token', 'main-token');
    const failure = new Error('network error');
    vi.mocked(authApi.me).mockRejectedValueOnce(failure);
    const results = await Promise.allSettled([auth.loadUser('main'), auth.loadUser('main')]);
    expect(results).toEqual([
      { status: 'rejected', reason: failure },
      { status: 'rejected', reason: failure },
    ]);
    vi.mocked(authApi.me).mockResolvedValueOnce(response(user, 'main-token'));
    await auth.loadUser('main');
    expect(authApi.me).toHaveBeenCalledTimes(2);
  });

  it('does not restore an old user after logout or a new session', async () => {
    localStorage.setItem('access_token', 'old-token');
    const oldResponse = deferred<AxiosResponse<typeof user>>();
    vi.mocked(authApi.me).mockReturnValueOnce(oldResponse.promise);
    const oldRequest = auth.loadUser('main');
    await Promise.resolve();
    auth.logout('main');
    localStorage.setItem('access_token', 'new-token');
    const newUser = { ...user, id: 2, username: 'new-user' };
    vi.mocked(authApi.me).mockResolvedValueOnce(response(newUser, 'new-token'));
    await auth.loadUser('main');
    oldResponse.resolve(response(user, 'old-token'));
    await expect(oldRequest).rejects.toThrow('Authentication session changed');
    expect(auth.getUser('main')).toEqual(newUser);
  });

  it('shares salary-book session restoration', async () => {
    localStorage.setItem('salary_book_refresh_token', 'refresh-token');
    vi.mocked(salaryBookApi.refresh).mockResolvedValueOnce(response({ access: 'salary-token', refresh: 'new-refresh-token' }));
    vi.mocked(salaryBookApi.me).mockResolvedValueOnce(response(user, 'salary-token'));
    await Promise.all([auth.loadUser('salary_book'), auth.loadUser('salary_book')]);
    expect(salaryBookApi.refresh).toHaveBeenCalledTimes(1);
    expect(salaryBookApi.me).toHaveBeenCalledTimes(1);
  });

  it('accepts a retried profile request after access-token rotation', async () => {
    localStorage.setItem('access_token', 'old-token');
    const pending = deferred<AxiosResponse<typeof user>>();
    vi.mocked(authApi.me).mockReturnValueOnce(pending.promise);
    const first = auth.loadUser('main');
    await Promise.resolve();
    localStorage.setItem('access_token', 'new-token');
    vi.mocked(authApi.me).mockResolvedValueOnce(response(user, 'new-token'));
    await auth.loadUser('main');
    pending.resolve(response(user, 'new-token'));
    await expect(first).resolves.toEqual(user);
    expect(auth.getUser('main')).toEqual(user);
  });

  it('does not restore a salary-book session after logout during refresh', async () => {
    localStorage.setItem('salary_book_refresh_token', 'refresh-token');
    const pending = deferred<AxiosResponse<{ access: string; refresh: string }>>();
    vi.mocked(salaryBookApi.refresh).mockReturnValueOnce(pending.promise);
    const request = auth.loadUser('salary_book');
    await Promise.resolve();
    auth.logout('salary_book');
    pending.resolve(response({ access: 'salary-token', refresh: 'new-refresh-token' }));
    await expect(request).rejects.toThrow('Authentication session changed');
    expect(auth.isSalaryBookAuthenticated()).toBe(false);
    expect(salaryBookApi.me).not.toHaveBeenCalled();
  });
});
