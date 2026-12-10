import axios from 'axios';
import { dedupRequest } from './requestCache';

const getApiBaseUrl = (): string => {
  let baseUrl: string;
  if (typeof window !== 'undefined') {
    const windowEnv = (window as any).__ENV__;
    if (windowEnv?.VITE_API_URL) {
      baseUrl = windowEnv.VITE_API_URL;
    } else {
      const buildTimeUrl = import.meta.env.VITE_API_URL;
      baseUrl = buildTimeUrl || 'http://localhost:8765/api/v1';
    }
  } else {
    const buildTimeUrl = import.meta.env.VITE_API_URL;
    baseUrl = buildTimeUrl || 'http://localhost:8765/api/v1';
  }
  return baseUrl.replace(/\/+$/, '');
};

const API_BASE_URL = getApiBaseUrl();

const api = axios.create({
  baseURL: API_BASE_URL,
  headers: {
    'Content-Type': 'application/json',
  },
});

export function dedupGet<T>(url: string, config?: any): Promise<T> {
  const cacheKey = `GET:${url}`;
  return dedupRequest(
    cacheKey,
    () => api.get<T>(url, config),
    1000 // 1 second dedup window
  ).then((res: any) => res.data);
}

/**
 * Batch deduplication for multiple requests
 */
export async function batchRequests(
  requests: Array<{ url: string; config?: any }>
): Promise<any[]> {
  const promises = requests.map(req => dedupGet(req.url, req.config));
  return Promise.all(promises);
}

export { api, API_BASE_URL };
