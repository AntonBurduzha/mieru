import { queryOptions } from '@tanstack/react-query';

import { api, type components, data } from '@/shared/api';

export type Site = components['schemas']['SiteOut'];

export const sitesQuery = queryOptions({
  queryKey: ['sites'],
  queryFn: ({ signal }) => data(api.GET('/api/v1/sites', { signal })),
  staleTime: 60_000,
});

export function siteQuery(siteId: number) {
  return queryOptions({
    queryKey: ['sites', siteId],
    queryFn: ({ signal }) =>
      data(api.GET('/api/v1/sites/{site_id}', { params: { path: { site_id: siteId } }, signal })),
    staleTime: 60_000,
  });
}
