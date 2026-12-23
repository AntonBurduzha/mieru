import { createFileRoute, redirect } from '@tanstack/react-router';

import { sitesQuery } from '@/entities/site';

export const Route = createFileRoute('/_app/')({
  beforeLoad: async ({ context }) => {
    const sites = await context.queryClient.query({ ...sitesQuery, staleTime: 'static' });
    const only = sites.length === 1 ? sites[0] : undefined;
    if (only !== undefined) {
      throw redirect({ to: '/sites/$siteId', params: { siteId: only.id } });
    }
    throw redirect({ to: '/sites' });
  },
});
