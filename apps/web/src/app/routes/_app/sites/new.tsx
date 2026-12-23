import { createFileRoute } from '@tanstack/react-router';

import { NewSitePage } from '@/pages/new-site';

export const Route = createFileRoute('/_app/sites/new')({
  component: NewSitePage,
});
