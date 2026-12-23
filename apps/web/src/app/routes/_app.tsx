import { createFileRoute, Outlet, redirect } from '@tanstack/react-router';

import { AppShell } from '@/app/layout/AppShell';
import { meQuery } from '@/entities/session';
import { isApiError } from '@/shared/api';

export const Route = createFileRoute('/_app')({
  beforeLoad: async ({ context, location }) => {
    try {
      await context.queryClient.query({ ...meQuery, staleTime: 'static' });
    } catch (error) {
      if (isApiError(error) && error.status === 401) {
        throw redirect({ to: '/login', search: { redirect: location.href } });
      }
      throw error;
    }
  },
  component: () => (
    <AppShell>
      <Outlet />
    </AppShell>
  ),
});
