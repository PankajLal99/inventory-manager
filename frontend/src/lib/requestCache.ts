/**
 * Request Deduplication and Caching
 * Prevents duplicate API calls within a time window
 */

interface CachedRequest {
  promise: Promise<any>;
  timestamp: number;
  ttl: number;
}

const requestCache = new Map<string, CachedRequest>();

/**
 * Deduplicates API requests
 * If same request is made within TTL, returns cached promise
 */
export function dedupRequest<T>(
  key: string,
  fetcher: () => Promise<T>,
  ttl: number = 1000 // 1 second default
): Promise<T> {
  const now = Date.now();
  const cached = requestCache.get(key);

  // Return cached if still valid
  if (cached && now - cached.timestamp < cached.ttl) {
    return cached.promise;
  }

  // Create new request
  const promise = fetcher();
  requestCache.set(key, {
    promise,
    timestamp: now,
    ttl,
  });

  // Cleanup after request completes
  promise.finally(() => {
    if (requestCache.get(key)?.timestamp === now) {
      requestCache.delete(key);
    }
  });

  return promise;
}

/**
 * Clear specific cache entry
 */
export function clearRequestCache(key: string) {
  requestCache.delete(key);
}

/**
 * Clear all cached requests
 */
export function clearAllRequestCache() {
  requestCache.clear();
}
