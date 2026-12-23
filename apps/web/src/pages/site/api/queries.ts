import { infiniteQueryOptions, keepPreviousData, queryOptions } from '@tanstack/react-query';

import { api, type components, data, isApiError } from '@/shared/api';
import { todayIn } from '@/shared/lib/format';

import { type FilterParam, type Metric, METRICS, type StatsParams } from '../model/search';

export type Totals = Record<Metric, number>;
export type TimeseriesPoint = components['schemas']['TimeseriesPoint'];

// Both ask for all five metrics, so a card click needs no request
const ALL_METRICS = METRICS.join(',');
const POLL_MS = 60_000;
// After its retries, `stats_unavailable` asks again on its own, so "Retrying…" stays true
const BUSY_RETRY_MS = 10_000;

export function pollInterval(params: StatsParams, today: string): number | false {
  if (params.period === 'yesterday') return false;
  if (params.period === 'custom')
    return params.to !== undefined && params.to >= today ? POLL_MS : false;
  return POLL_MS;
}

export function isStatsBusy(error: unknown): boolean {
  return isApiError(error) && error.code === 'stats_unavailable';
}

// Today is read at each schedule, so a dashboard left open past midnight follows the site's day
function refetchInterval(params: StatsParams, timezone: string | undefined) {
  return (query: { state: { data: unknown; error: Error | null } }): number | false => {
    if (query.state.data === undefined && isStatsBusy(query.state.error)) return BUSY_RETRY_MS;
    return timezone === undefined ? false : pollInterval(params, todayIn(timezone));
  };
}

const STATS_STALE_MS = 30_000;

// What every stats query shares: fresh for 30 s, the previous view kept on screen, the polling
function statsDefaults(params: StatsParams, timezone: string | undefined) {
  return {
    staleTime: STATS_STALE_MS,
    placeholderData: keepPreviousData,
    refetchInterval: refetchInterval(params, timezone),
  };
}

export function aggregateQuery(siteId: number, params: StatsParams, timezone?: string) {
  return queryOptions({
    queryKey: ['stats', siteId, 'aggregate', params],
    queryFn: async ({ signal }): Promise<Totals> => {
      const body = await data(
        api.GET('/api/v1/sites/{site_id}/stats/aggregate', {
          params: { path: { site_id: siteId }, query: { ...params, metrics: ALL_METRICS } },
          signal,
        }),
      );
      const value = (metric: Metric) => body.results[metric]?.value ?? 0;
      return {
        visitors: value('visitors'),
        visits: value('visits'),
        pageviews: value('pageviews'),
        bounce_rate: value('bounce_rate'),
        visit_duration: value('visit_duration'),
      };
    },
    ...statsDefaults(params, timezone),
  });
}

// Current visitors poll whatever the period, yesterday included
const REALTIME_POLL_MS = 30_000;

export function realtimeQuery(siteId: number) {
  return queryOptions({
    queryKey: ['realtime', siteId],
    queryFn: async ({ signal }): Promise<number> => {
      const body = await data(
        api.GET('/api/v1/sites/{site_id}/stats/realtime', {
          params: { path: { site_id: siteId } },
          signal,
        }),
      );
      return body.visitors;
    },
    staleTime: 0,
    refetchInterval: REALTIME_POLL_MS,
  });
}

export interface BreakdownItem {
  value: string;
  count: number;
}

export interface Breakdown {
  rows: BreakdownItem[];
  nextPage: number | null;
}

const PANEL_ROWS = 10;
const DIALOG_ROWS = 100;

export function breakdownMetric(property: FilterParam): 'visitors' | 'visits' {
  return property === 'entry_page' || property === 'exit_page' ? 'visits' : 'visitors';
}

async function fetchBreakdown(
  siteId: number,
  params: StatsParams,
  property: FilterParam,
  paging: { limit: number; page?: number },
  signal: AbortSignal,
): Promise<Breakdown> {
  const body = await data(
    api.GET('/api/v1/sites/{site_id}/stats/breakdown', {
      params: { path: { site_id: siteId }, query: { ...params, property, ...paging } },
      signal,
    }),
  );
  const metric = breakdownMetric(property);
  return {
    rows: body.results.map((row) => ({ value: row[property] ?? '', count: row[metric] ?? 0 })),
    nextPage: body.next_page ?? null,
  };
}

export function breakdownQuery(
  siteId: number,
  params: StatsParams,
  property: FilterParam,
  timezone?: string,
) {
  return queryOptions({
    queryKey: ['stats', siteId, 'breakdown', params, property],
    // No `metrics`: the API answers with the one that orders the rows
    queryFn: ({ signal }) =>
      fetchBreakdown(siteId, params, property, { limit: PANEL_ROWS }, signal),
    ...statsDefaults(params, timezone),
    // Old rows stay only for the same property: a tab switch shows a skeleton, not the old tab
    placeholderData: (previous, previousQuery) =>
      previousQuery?.queryKey[4] === property ? previous : undefined,
  });
}

export function breakdownPagesQuery(siteId: number, params: StatsParams, property: FilterParam) {
  return infiniteQueryOptions({
    queryKey: ['stats', siteId, 'breakdown', params, property, 'all'],
    queryFn: ({ pageParam, signal }) =>
      fetchBreakdown(siteId, params, property, { limit: DIALOG_ROWS, page: pageParam }, signal),
    initialPageParam: 1,
    getNextPageParam: (last) => last.nextPage,
    // Never polls, since a refetch asks again for every page loaded; it only retries while busy
    ...statsDefaults(params, undefined),
  });
}

export function timeseriesQuery(siteId: number, params: StatsParams, timezone?: string) {
  return queryOptions({
    queryKey: ['stats', siteId, 'timeseries', params],
    queryFn: async ({ signal }): Promise<TimeseriesPoint[]> => {
      const body = await data(
        api.GET('/api/v1/sites/{site_id}/stats/timeseries', {
          params: { path: { site_id: siteId }, query: { ...params, metrics: ALL_METRICS } },
          signal,
        }),
      );
      return body.results;
    },
    ...statsDefaults(params, timezone),
  });
}
