import { queryOptions } from '@tanstack/react-query';

import { api, data } from '@/shared/api';

const VERIFY_POLL_MS = 5_000;
export const VERIFY_TIMEOUT_MS = 600_000;

export function verifyQuery(siteId: number) {
  return queryOptions({
    queryKey: ['sites', siteId, 'verify'],
    queryFn: async ({ signal }): Promise<boolean> => {
      const body = await data(
        api.GET('/api/v1/sites/{site_id}/verify', {
          params: { path: { site_id: siteId } },
          signal,
        }),
      );
      return body.installed;
    },
    staleTime: 0,
    refetchInterval: (query) => (query.state.data === false ? VERIFY_POLL_MS : false),
  });
}
