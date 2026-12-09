import { queryOptions } from '@tanstack/react-query'

import { api } from '@/api/client'
import { data } from '@/api/result'
import type { components } from '@/api/schema'

export type Site = components['schemas']['SiteOut']

/** The sites of every organization the user belongs to, oldest first. */
export const sitesQuery = queryOptions({
  queryKey: ['sites'],
  queryFn: ({ signal }) => data(api.GET('/api/v1/sites', { signal })),
  staleTime: 60_000,
})

export function siteQuery(siteId: number) {
  return queryOptions({
    queryKey: ['sites', siteId],
    queryFn: ({ signal }) =>
      data(api.GET('/api/v1/sites/{site_id}', { params: { path: { site_id: siteId } }, signal })),
    staleTime: 60_000,
  })
}

const VISITORS_30D = { period: '30d', metrics: 'visitors' } as const

/** Unique visitors in the last 30 days, for the sites list. */
export function siteVisitorsQuery(siteId: number) {
  return queryOptions({
    queryKey: ['stats', siteId, 'aggregate', VISITORS_30D],
    queryFn: async ({ signal }) => {
      const body = await data(
        api.GET('/api/v1/sites/{site_id}/stats/aggregate', {
          params: { path: { site_id: siteId }, query: VISITORS_30D },
          signal,
        }),
      )
      return body.results.visitors?.value ?? 0
    },
    staleTime: 30_000,
  })
}
