import { queryOptions } from '@tanstack/react-query';

import { api, data } from '@/shared/api';

export const meQuery = queryOptions({
  queryKey: ['me'],
  queryFn: ({ signal }) => data(api.GET('/api/v1/me', { signal })),
  staleTime: 5 * 60_000,
});
