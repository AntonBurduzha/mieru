import { useSuspenseQuery } from '@tanstack/react-query'
import { useState } from 'react'
import { createFileRoute, notFound, stripSearchParams } from '@tanstack/react-router'

import { isApiError } from '@/api/errors'
import { NotFound } from '@/components/NotFound'
import {
  aggregateQuery,
  breakdownQuery,
  Dashboard,
  dashboardSearch,
  PANELS,
  realtimeQuery,
  SEARCH_DEFAULTS,
  statsParams,
  timeseriesQuery,
} from '@/features/dashboard'
import { InstallCheck, type Site, siteQuery, verifyQuery } from '@/features/sites'
import { useDocumentTitle } from '@/lib/useDocumentTitle'

// A site id is 1 to 2^31-1 (api.md); anything else can't be a site, and parses as 0
function parseSiteId(raw: string): number {
  const id = Number(raw)
  return /^\d+$/.test(raw) && id >= 1 && id <= 2 ** 31 - 1 ? id : 0
}

export const Route = createFileRoute('/_app/sites/$siteId/')({
  params: {
    parse: ({ siteId }) => ({ siteId: parseSiteId(siteId) }),
    stringify: ({ siteId }) => ({ siteId: String(siteId) }),
  },
  // The view lives in the URL (frontend.md section 7); defaults stay out of it
  validateSearch: dashboardSearch,
  search: { middlewares: [stripSearchParams(SEARCH_DEFAULTS)] },
  // The stats' parameters, without the chart metric: a card click doesn't run the loader
  loaderDeps: ({ search }) => statsParams(search),
  loader: async ({ context, params, deps }) => {
    if (params.siteId === 0) throw notFound()
    const loadSite = async () => {
      try {
        await context.queryClient.query({ ...siteQuery(params.siteId), staleTime: 'static' })
      } catch (error) {
        if (isApiError(error) && error.status === 404) throw notFound()
        throw error
      }
    }
    // The install check, asked alongside the site. An installed site stays installed, so its
    // answer is never asked again in the session; a failure answers null, and shows the
    // dashboard at once, without retries: only `false` shows the guide
    const checkInstalled = () =>
      context.queryClient
        .query({
          ...verifyQuery(params.siteId),
          staleTime: (query) => (query.state.data === true ? 'static' : 0),
          retry: false,
        })
        .catch(() => null)
    const [, installed] = await Promise.all([loadSite(), checkInstalled()])
    // A site without events has no stats to ask for: the guide shows instead
    if (installed === false) return { installed }
    // Started, not awaited: the stats load alongside the route's code, and a period change
    // never waits for them, so the old numbers stay on screen while the new ones load. A
    // failure stays in the cache, where the panel shows it with Retry
    const ignore = () => undefined
    void context.queryClient.query(aggregateQuery(params.siteId, deps)).catch(ignore)
    void context.queryClient.query(timeseriesQuery(params.siteId, deps)).catch(ignore)
    // Realtime doesn't depend on the view: asked only when nothing is cached, so a view change
    // or a link's preload never asks again. The badge's own poll keeps it fresh
    void context.queryClient
      .query({ ...realtimeQuery(params.siteId), staleTime: 'static' })
      .catch(ignore)
    // Each panel's first tab: a panel left on another tab leaves one of these unused
    for (const { tabs } of PANELS) {
      const query = breakdownQuery(params.siteId, deps, tabs[0].property)
      void context.queryClient.query(query).catch(ignore)
    }
    return { installed }
  },
  component: SitePage,
  notFoundComponent: NotFound,
})

function SitePage() {
  const { siteId } = Route.useParams()
  const { data: site } = useSuspenseQuery(siteQuery(siteId))
  const { installed } = Route.useLoaderData()
  useDocumentTitle(site.domain)
  // A new site starts afresh: the previous data kept on a view change, and the choice between
  // the guide and the dashboard, belong to this site only
  return <SiteView key={site.id} site={site} showGuide={installed === false} />
}

/**
 * The guide when the check's first answer was "not installed", the dashboard otherwise. Green
 * alone doesn't swap them: "Open the dashboard" does, when the user chooses.
 */
function SiteView({ site, showGuide }: { site: Site; showGuide: boolean }) {
  const [guide, setGuide] = useState(showGuide)
  if (guide) {
    return (
      <InstallCheck
        site={site}
        onDone={() => {
          setGuide(false)
        }}
      />
    )
  }
  return <Dashboard site={site} />
}
