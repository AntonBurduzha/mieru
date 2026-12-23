import { createFileRoute } from '@tanstack/react-router';

import { sitesQuery } from '@/entities/site';
import { SitesPage } from '@/pages/sites';

export const Route = createFileRoute('/_app/sites/')({
  loader: ({ context }) => context.queryClient.query({ ...sitesQuery, staleTime: 'static' }),
  component: SitesPage,
});
