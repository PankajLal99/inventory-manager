import { useQuery, UseQueryOptions } from '@tanstack/react-query';

/**
 * Optimized query hook with better defaults for performance
 * - Prevents unnecessary refetches
 * - Shares cache across components
 * - Reduces API calls
 */
export function useOptimizedQuery<TData = unknown, TError = unknown>(
  options: UseQueryOptions<TData, TError>,
) {
  return useQuery({
    // Smart defaults for most queries
    staleTime: 5 * 60 * 1000, // 5 minutes
    gcTime: 10 * 60 * 1000, // 10 minutes
    refetchOnWindowFocus: false,
    retry: 1,
    ...options,
  });
}

/**
 * Config for queries that change frequently (use with refetchInterval)
 */
export const FAST_CACHE_CONFIG = {
  staleTime: 30 * 1000, // 30 seconds
  gcTime: 1 * 60 * 1000, // 1 minute
  refetchOnWindowFocus: 'stale',
};

/**
 * Config for data that rarely changes (master data, settings)
 */
export const SLOW_CACHE_CONFIG = {
  staleTime: 30 * 60 * 1000, // 30 minutes
  gcTime: 60 * 60 * 1000, // 1 hour
  refetchOnWindowFocus: false,
};

/**
 * Config for real-time data (charts, dashboards)
 */
export const REALTIME_CACHE_CONFIG = {
  staleTime: 10 * 1000, // 10 seconds
  gcTime: 30 * 1000, // 30 seconds
  refetchInterval: 30 * 1000, // 30 seconds
};
