import { afterEach, expect, it, vi } from 'vitest';
import api from '../src/lib/api';

afterEach(() => vi.unstubAllGlobals());

it('uses the bearer token without enabling cross-origin cookies', async () => {
  vi.stubGlobal('localStorage', {
    getItem: (key: string) => key === 'access_token' ? 'test-token' : null,
  });
  await api.get('/test/', {
    adapter: async (config) => {
      expect(config.withCredentials).not.toBe(true);
      expect(config.headers.Authorization).toBe('Bearer test-token');
      return { data: {}, status: 200, statusText: 'OK', headers: {}, config };
    },
  });
});
