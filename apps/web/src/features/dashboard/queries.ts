import { keepPreviousData, queryOptions } from '@tanstack/react-query'

import { api } from '@/api/client'
import { isApiError } from '@/api/errors'
import { data } from '@/api/result'
import type { components } from '@/api/schema'
import { todayIn } from '@/lib/format'

import { type Metric, METRICS, type StatsParams } from './search'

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
