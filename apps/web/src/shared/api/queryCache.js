import { QueryClient, isCancelledError } from "@tanstack/react-query";

export const queryClient = new QueryClient({
  defaultOptions: {
    queries: { retry: false, refetchOnWindowFocus: false, refetchOnReconnect: false, staleTime: 0, gcTime: 600_000 },
    mutations: { retry: false },
  },
});

let cacheEpoch = 0;

/** Account-scoped GET cache. Query functions may accept TanStack's AbortSignal. */
export async function queryCache(key, queryFn, { staleTime = 0, gcTime = 600_000, force = false } = {}) {
  const startedIn = cacheEpoch;
  if (force) {
    await queryClient.cancelQueries({ queryKey: key, exact: true });
    if (startedIn !== cacheEpoch) throw new DOMException("Cache cleared", "AbortError");
    queryClient.removeQueries({ queryKey: key, exact: true });
  }
  try {
    return await queryClient.fetchQuery({ queryKey: key, queryFn: async ({ signal }) => {
      signal.throwIfAborted();
      if (startedIn !== cacheEpoch) throw new DOMException("Cache cleared", "AbortError");
      const value = await queryFn(signal);
      signal.throwIfAborted();
      if (startedIn !== cacheEpoch) throw new DOMException("Cache cleared", "AbortError");
      return value;
    }, staleTime: force ? 0 : staleTime, gcTime });
  } catch (error) {
    // Cancellation must not restart a loader carrying an old account/document closure.
    if (isCancelledError(error)) throw new DOMException("Query cancelled", "AbortError");
    throw error;
  }
}

export function invalidateQueries(prefix) {
  return queryClient.invalidateQueries({ queryKey: prefix });
}

export function clearQueryCache() {
  cacheEpoch += 1;
  queryClient.clear();
  if (typeof window !== "undefined") window.dispatchEvent(new Event("sourcelens:cache-cleared"));
}

export function queryCacheSize() {
  return queryClient.getQueryCache().getAll().length;
}
