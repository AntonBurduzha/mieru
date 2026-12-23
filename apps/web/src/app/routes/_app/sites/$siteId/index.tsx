import { createFileRoute, notFound, stripSearchParams } from '@tanstack/react-router';

import { siteQuery } from '@/entities/site';
import {
  aggregateQuery,
  breakdownQuery,
  dashboardSearch,
  PANELS,
  realtimeQuery,
  SEARCH_DEFAULTS,
  SitePage,
  statsParams,
  timeseriesQuery,
  verifyQuery,
} from '@/pages/site';
import { isApiError } from '@/shared/api';
import { NotFound } from '@/shared/ui/NotFound';

function parseSiteId(raw: string): number {
  const id = Number(raw);
  // sites.id is a Postgres integer; anything else can't be a site, and parses as 0
  return /^\d+$/.test(raw) && id >= 1 && id <= 2 ** 31 - 1 ? id : 0;
}

export const Route = createFileRoute('/_app/sites/$siteId/')({
  params: {
    parse: ({ siteId }) => ({ siteId: parseSiteId(siteId) }),
    stringify: ({ siteId }) => ({ siteId: String(siteId) }),
  },
  validateSearch: dashboardSearch,
  search: { middlewares: [stripSearchParams(SEARCH_DEFAULTS)] },
  // Without the chart metric: a card click doesn't run the loader
  loaderDeps: ({ search }) => statsParams(search),
  loader: async ({ context, params, deps }) => {
    if (params.siteId === 0) throw notFound();
    const loadSite = async () => {
      try {
        await context.queryClient.query({ ...siteQuery(params.siteId), staleTime: 'static' });
      } catch (error) {
        if (isApiError(error) && error.status === 404) throw notFound();
        throw error;
      }
    };
    // An installed site stays installed, so it's never asked again; a failure answers null and
    // shows the dashboard at once, without retries: only `false` shows the guide
    const checkInstalled = () =>
      context.queryClient
        .query({
          ...verifyQuery(params.siteId),
          staleTime: (query) => (query.state.data === true ? 'static' : 0),
          retry: false,
        })
        .catch(() => null);
    const [, installed] = await Promise.all([loadSite(), checkInstalled()]);
    if (installed === false) return { installed };
    // Started, not awaited: a period change never waits, so the old numbers stay on screen while
    // the new ones load. A failure stays in the cache, where the panel shows it with Retry
    const ignore = () => undefined;
    void context.queryClient.query(aggregateQuery(params.siteId, deps)).catch(ignore);
    void context.queryClient.query(timeseriesQuery(params.siteId, deps)).catch(ignore);
    // Realtime doesn't depend on the view: asked only when nothing is cached, so a view change
    // or a preload never asks again. The badge's own poll keeps it fresh
    void context.queryClient
      .query({ ...realtimeQuery(params.siteId), staleTime: 'static' })
      .catch(ignore);
    for (const { tabs } of PANELS) {
      const query = breakdownQuery(params.siteId, deps, tabs[0].property);
      void context.queryClient.query(query).catch(ignore);
    }
    return { installed };
  },
  component: SitePage,
  notFoundComponent: NotFound,
});
