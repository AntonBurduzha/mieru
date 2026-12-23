import { queryOptions } from '@tanstack/react-query';

import { api, data } from '@/shared/api';

const VISITORS_30D = { period: '30d', metrics: 'visitors' } as const;

export function siteVisitorsQuery(siteId: number) {
  return queryOptions({
    queryKey: ['stats', siteId, 'aggregate', VISITORS_30D],
    queryFn: async ({ signal }) => {
      const body = await data(
        api.GET('/api/v1/sites/{site_id}/stats/aggregate', {
          params: { path: { site_id: siteId }, query: VISITORS_30D },
          signal,
        }),
      );
      return body.results.visitors?.value ?? 0;
    },
    staleTime: 30_000,
  });
}
