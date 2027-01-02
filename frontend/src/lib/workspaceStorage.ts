type AuthScope = 'main' | 'credit' | 'salary_book';

const ACCESS_KEYS: Record<AuthScope, string> = {
  main: 'access_token',
  credit: 'credit_access_token',
  salary_book: 'salary_book_access_token',
};

export function getWorkspaceScope(scope: AuthScope = 'main'): string {
  try {
    const token = localStorage.getItem(ACCESS_KEYS[scope]);
    if (!token) return 'legacy';
    const encoded = token.split('.')[1];
    if (!encoded) return 'legacy';
    const normalized = encoded.replace(/-/g, '+').replace(/_/g, '/');
    const payload = JSON.parse(atob(normalized));
    return String(payload.tenant_id || 'legacy');
  } catch {
    return 'legacy';
  }
}

export function workspaceStorageKey(
  key: string,
  scope: AuthScope = 'main',
): string {
  return `${key}:workspace:${getWorkspaceScope(scope)}`;
}
