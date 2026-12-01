import { QueryClient, isCancelledError } from "@tanstack/react-query";

export const queryClient = new QueryClient({
  defaultOptions: {
    queries: { retry: false, refetchOnWindowFocus: false, refetchOnReconnect: false, staleTime: 0, gcTime: 600_000 },
    mutations: { retry: false },
  },
});

/** Account-scoped GET cache. Query functions may accept TanStack's AbortSignal. */
export async function queryCache(key, queryFn, { staleTime = 0, gcTime = 600_000, force = false } = {}) {
  if (force) {
    await queryClient.cancelQueries({ queryKey: key, exact: true });
    queryClient.removeQueries({ queryKey: key, exact: true });
  }
  try {
    return await queryClient.fetchQuery({ queryKey: key, queryFn: ({ signal }) => queryFn(signal), staleTime: force ? 0 : staleTime, gcTime });
  } catch (error) {
    if (isCancelledError(error)) {
      return queryClient.fetchQuery({ queryKey: key, queryFn: ({ signal }) => queryFn(signal), staleTime: force ? 0 : staleTime, gcTime });
    }
    throw error;
  }
}

export function invalidateQueries(prefix) {
  return queryClient.invalidateQueries({ queryKey: prefix });
}

export function clearQueryCache() {
  queryClient.clear();
}

export function queryCacheSize() {
  return queryClient.getQueryCache().getAll().length;
}
