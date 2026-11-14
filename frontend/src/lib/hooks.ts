import { useQuery, keepPreviousData } from '@tanstack/react-query'
import { J, request } from './api'
import { useApp } from './state'

/** Fetch a scoped analysis endpoint (filters + sample size are always sent and are part of the cache key). */
export function useScoped<T = J>(path: string, body: Record<string, unknown> | null | undefined, enabled = true) {
  const { dataset, scope, scopeKey } = useApp()
  return useQuery<T>({
    queryKey: ['scoped', dataset?.id, path, scopeKey, JSON.stringify(body)],
    queryFn: () => request<T>(`/datasets/${dataset!.id}/${path}`, { ...scope, ...(body ?? {}) }),
    enabled: !!dataset && enabled && body !== undefined,
    placeholderData: keepPreviousData,
    staleTime: 5 * 60_000,
    retry: false,
  })
}

export function useMethods() {
  return useQuery<J>({ queryKey: ['methodology'], queryFn: () => request('/methodology'), staleTime: Infinity })
}

export function useBundle() {
  const { bundle } = useApp()
  return bundle as J
}
