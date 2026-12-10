import { infiniteQueryOptions, keepPreviousData, queryOptions } from '@tanstack/react-query'

import { api } from '@/api/client'
import { isApiError } from '@/api/errors'
import { data } from '@/api/result'
import type { components } from '@/api/schema'
import { todayIn } from '@/lib/format'

import { type FilterParam, type Metric, METRICS, type StatsParams } from './search'

export type Totals = Record<Metric, number>
export type TimeseriesPoint = components['schemas']['TimeseriesPoint']

// Both ask for all five metrics, so a card click needs no request
const ALL_METRICS = METRICS.join(',')
const POLL_MS = 60_000
// After its retries, `stats_unavailable` asks again on its own, so "Retrying…" stays true
const BUSY_RETRY_MS = 10_000

/** Every 60 s while the period includes the site's `today` (`YYYY-MM-DD`); otherwise never. */
export function pollInterval(params: StatsParams, today: string): number | false {
  if (params.period === 'yesterday') return false
  if (params.period === 'custom')
    return params.to !== undefined && params.to >= today ? POLL_MS : false
  return POLL_MS
}

export function isStatsBusy(error: unknown): boolean {
  return isApiError(error) && error.code === 'stats_unavailable'
}

/**
 * The refetch interval of a stats query. Today is read at each schedule, in the site's
 * timezone, so a dashboard left open past midnight follows the site's day. Without a
 * timezone (a prefetch) it never polls.
 */
function refetchInterval(params: StatsParams, timezone: string | undefined) {
  return (query: { state: { data: unknown; error: Error | null } }): number | false => {
    if (query.state.data === undefined && isStatsBusy(query.state.error)) return BUSY_RETRY_MS
    return timezone === undefined ? false : pollInterval(params, todayIn(timezone))
  }
}

/** The five headline numbers of the view. */
export function aggregateQuery(siteId: number, params: StatsParams, timezone?: string) {
  return queryOptions({
    queryKey: ['stats', siteId, 'aggregate', params],
    queryFn: async ({ signal }): Promise<Totals> => {
      const body = await data(
        api.GET('/api/v1/sites/{site_id}/stats/aggregate', {
          params: { path: { site_id: siteId }, query: { ...params, metrics: ALL_METRICS } },
          signal,
        }),
      )
      const value = (metric: Metric) => body.results[metric]?.value ?? 0
      return {
        visitors: value('visitors'),
        visits: value('visits'),
        pageviews: value('pageviews'),
        bounce_rate: value('bounce_rate'),
        visit_duration: value('visit_duration'),
      }
    },
    staleTime: 30_000,
    placeholderData: keepPreviousData,
    refetchInterval: refetchInterval(params, timezone),
  })
}

// Current visitors are asked for whatever the period, yesterday included (D4)
const REALTIME_POLL_MS = 30_000

/**
 * The site's current visitors: those seen in the last 5 minutes. Always stale, so a mount
 * asks again, and polled every 30 s. A failed poll keeps the last number in `data`.
 */
export function realtimeQuery(siteId: number) {
  return queryOptions({
    queryKey: ['realtime', siteId],
    queryFn: async ({ signal }): Promise<number> => {
      const body = await data(
        api.GET('/api/v1/sites/{site_id}/stats/realtime', {
          params: { path: { site_id: siteId } },
          signal,
        }),
      )
      return body.visitors
    },
    staleTime: 0,
    refetchInterval: REALTIME_POLL_MS,
  })
}

/** One row of a panel: the property's value, and the count of the metric that orders it. */
export interface BreakdownItem {
  value: string
  count: number
}

export interface Breakdown {
  rows: BreakdownItem[]
  nextPage: number | null
}

const PANEL_ROWS = 10
const DIALOG_ROWS = 100

/** The metric the API orders a breakdown by, and answers with when asked for none. */
export function breakdownMetric(property: FilterParam): 'visitors' | 'visits' {
  return property === 'entry_page' || property === 'exit_page' ? 'visits' : 'visitors'
}

/** One page of `property`'s values; `page` is sent only when given. */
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
  )
  const metric = breakdownMetric(property)
  return {
    rows: body.results.map((row) => ({ value: row[property] ?? '', count: row[metric] ?? 0 })),
    nextPage: body.next_page ?? null,
  }
}

/**
 * The view's top 10 values of `property`. It sends no `metrics`, so the API answers with the
 * one that orders the rows. On a view change the previous rows stay (dimmed) only if they are
 * the same property's: a tab switch shows a skeleton, never the old tab's rows.
 */
export function breakdownQuery(
  siteId: number,
  params: StatsParams,
  property: FilterParam,
  timezone?: string,
) {
  return queryOptions({
    queryKey: ['stats', siteId, 'breakdown', params, property],
    queryFn: ({ signal }) =>
      fetchBreakdown(siteId, params, property, { limit: PANEL_ROWS }, signal),
    staleTime: 30_000,
    placeholderData: (previous, previousQuery) =>
      previousQuery?.queryKey[4] === property ? previous : undefined,
    refetchInterval: refetchInterval(params, timezone),
  })
}

/**
 * Every value of `property` for "Show more": 100 a page, from page 1, the next one from the
 * last page's `nextPage`. It never polls: a refetch would ask again for every page loaded.
 * The previous view's pages stay while a closing dialog's view changes.
 */
export function breakdownPagesQuery(siteId: number, params: StatsParams, property: FilterParam) {
  return infiniteQueryOptions({
    queryKey: ['stats', siteId, 'breakdown', params, property, 'all'],
    queryFn: ({ pageParam, signal }) =>
      fetchBreakdown(siteId, params, property, { limit: DIALOG_ROWS, page: pageParam }, signal),
    initialPageParam: 1,
    getNextPageParam: (last) => last.nextPage,
    staleTime: 30_000,
    placeholderData: keepPreviousData,
    // Without a timezone it asks again only while busy, as "Retrying…" promises
    refetchInterval: refetchInterval(params, undefined),
  })
}

/** The view's buckets, oldest first, each carrying all five metrics. */
export function timeseriesQuery(siteId: number, params: StatsParams, timezone?: string) {
  return queryOptions({
    queryKey: ['stats', siteId, 'timeseries', params],
    queryFn: async ({ signal }): Promise<TimeseriesPoint[]> => {
      const body = await data(
        api.GET('/api/v1/sites/{site_id}/stats/timeseries', {
          params: { path: { site_id: siteId }, query: { ...params, metrics: ALL_METRICS } },
          signal,
        }),
      )
      return body.results
    },
    staleTime: 30_000,
    placeholderData: keepPreviousData,
    refetchInterval: refetchInterval(params, timezone),
  })
}
