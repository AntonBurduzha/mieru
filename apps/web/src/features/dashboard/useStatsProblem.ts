import type { UseQueryResult } from '@tanstack/react-query'
import { useState } from 'react'

import { isStatsBusy } from './queries'

export type Problem = 'busy' | 'error'

/**
 * Why a stats panel has nothing to show: `busy` while ClickHouse is busy (the query asks again
 * by itself), `error` for any other failure, or null while it has data or is still loading.
 * The previous view's numbers, kept while the next load (placeholder data), are not this
 * view's data: they never hide a problem.
 */
export function problemOf(query: UseQueryResult): Problem | null {
  if (query.data !== undefined && !query.isPlaceholderData) return null
  if (isStatsBusy(query.error ?? query.failureReason)) return 'busy'
  return query.isError ? 'error' : null
}

/**
 * problemOf, which stays `busy` through the next round's request: that request clears the
 * query's error, and would otherwise bring the previous view's numbers back for a moment. The
 * hold belongs to the failure it was seen with (`errorUpdatedAt`, which a request keeps), so
 * another view's first load never inherits it.
 */
export function useStatsProblem(query: UseQueryResult): Problem | null {
  const problem = problemOf(query)
  const [busySince, setBusySince] = useState(0)
  const settled = query.data !== undefined && !query.isPlaceholderData
  // Adjusting state while rendering (react.dev, "Storing information from previous renders")
  if (problem === 'busy' && query.errorUpdatedAt > busySince) setBusySince(query.errorUpdatedAt)
  const held = busySince > 0 && query.errorUpdatedAt === busySince && !settled && query.isFetching
  return problem ?? (held ? 'busy' : null)
}
