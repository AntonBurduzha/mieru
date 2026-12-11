import { queryOptions, useMutation, useQueryClient } from '@tanstack/react-query'

import { api } from '@/api/client'
import { data } from '@/api/result'
import type { components } from '@/api/schema'

export type Site = components['schemas']['SiteOut']
type SiteCreate = components['schemas']['SiteCreate']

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

/** How often the install check asks while the answer is "not yet". */
export const VERIFY_POLL_MS = 5_000
/** How long the install check keeps asking before it offers "Check again". */
export const VERIFY_TIMEOUT_MS = 600_000

/**
 * Whether the site's first event has reached ClickHouse. Always stale, so a mount asks again;
 * polled every 5 s while the answer is `false`, and no more once it is `true`.
 */
export function verifyQuery(siteId: number) {
  return queryOptions({
    queryKey: ['sites', siteId, 'verify'],
    queryFn: async ({ signal }): Promise<boolean> => {
      const body = await data(
        api.GET('/api/v1/sites/{site_id}/verify', {
          params: { path: { site_id: siteId } },
          signal,
        }),
      )
      return body.installed
    },
    staleTime: 0,
    refetchInterval: (query) => (query.state.data === false ? VERIFY_POLL_MS : false),
  })
}

/**
 * Adds a site; the server cleans the domain. The answer fills the site's own cache, so its page
 * opens without asking again, and joins the cached list, which is asked again where it shows.
 */
export function useCreateSite() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (body: SiteCreate) => data(api.POST('/api/v1/sites', { body })),
    onSuccess: (site) => {
      // Invalidating ['sites'] marks ['sites', id] too, so the answer is set after it
      void queryClient.invalidateQueries({ queryKey: sitesQuery.queryKey })
      queryClient.setQueryData(siteQuery(site.id).queryKey, site)
      // The "/" redirect and the /sites loader read the list with staleTime 'static', which
      // ignores the invalidation; the list is oldest first, so the new site goes last
      queryClient.setQueryData(sitesQuery.queryKey, (old) => old && [...old, site])
    },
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
