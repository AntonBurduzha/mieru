import { QueryClient } from '@tanstack/react-query'

import { isApiError } from '@/api/errors'

/**
 * Retries per frontend.md section 6: a network error or a 5xx twice, `stats_unavailable`
 * (ClickHouse busy) three times, a 4xx never: asking again gets the same answer.
 */
export function shouldRetry(failureCount: number, error: unknown): boolean {
  if (!isApiError(error)) return false
  if (error.code === 'stats_unavailable') return failureCount < 3
  if (error.status === 0 || error.status >= 500) return failureCount < 2
  return false
}

export function createQueryClient(): QueryClient {
  return new QueryClient({
    defaultOptions: {
      queries: { retry: shouldRetry },
      mutations: { retry: false },
    },
  })
}
