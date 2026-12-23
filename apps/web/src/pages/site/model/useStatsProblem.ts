import type { UseQueryResult } from '@tanstack/react-query';
import { useState } from 'react';

import { isStatsBusy } from '../api/queries';

export type Problem = 'busy' | 'error';

// Placeholder data is the previous view's numbers: it never hides a problem
export function problemOf(query: UseQueryResult): Problem | null {
  if (query.data !== undefined && !query.isPlaceholderData) return null;
  if (isStatsBusy(query.error ?? query.failureReason)) return 'busy';
  return query.isError ? 'error' : null;
}

// Stays `busy` through the next request, which would flash the previous view's numbers; tied
// to its failure's `errorUpdatedAt`, so another view's first load never inherits the hold
export function useStatsProblem(query: UseQueryResult): Problem | null {
  const problem = problemOf(query);
  const [busySince, setBusySince] = useState(0);
  const settled = query.data !== undefined && !query.isPlaceholderData;
  // State set while rendering, React's pattern for information from previous renders
  if (problem === 'busy' && query.errorUpdatedAt > busySince) setBusySince(query.errorUpdatedAt);
  const held = busySince > 0 && query.errorUpdatedAt === busySince && !settled && query.isFetching;
  return problem ?? (held ? 'busy' : null);
}
