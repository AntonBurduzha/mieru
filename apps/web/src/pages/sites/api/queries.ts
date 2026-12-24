import { queryOptions } from '@tanstack/react-query';

import { api, data } from '@/shared/api';

const SUMMARY = { period: '30d', metrics: 'visitors', compare: 'previous_period' } as const;
const TREND = { period: '30d', metrics: 'visitors' } as const;
const STALE_MS = 30_000;

export interface SiteSummary {
  visitors: number;
  /** The change against the previous 30 days, in percent; `null` with none to compare. */
  change: number | null;
}

export function siteSummaryQuery(siteId: number) {
  return queryOptions({
    queryKey: ['stats', siteId, 'aggregate', SUMMARY],
    queryFn: async ({ signal }): Promise<SiteSummary> => {
      const body = await data(
        api.GET('/api/v1/sites/{site_id}/stats/aggregate', {
          params: { path: { site_id: siteId }, query: SUMMARY },
          signal,
        }),
      );
      const visitors = body.results.visitors;
      return { visitors: visitors?.value ?? 0, change: visitors?.change ?? null };
    },
    staleTime: STALE_MS,
  });
}

// The daily visitors, oldest first: the row's sparkline
export function siteTrendQuery(siteId: number) {
  return queryOptions({
    queryKey: ['stats', siteId, 'timeseries', TREND],
    queryFn: async ({ signal }): Promise<number[]> => {
      const body = await data(
        api.GET('/api/v1/sites/{site_id}/stats/timeseries', {
          params: { path: { site_id: siteId }, query: TREND },
          signal,
        }),
      );
      return body.results.map((point) => point.visitors ?? 0);
    },
    staleTime: STALE_MS,
  });
}
