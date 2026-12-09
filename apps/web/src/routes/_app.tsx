import { createFileRoute, Outlet, redirect } from '@tanstack/react-router'

import { isApiError } from '@/api/errors'
import { AppShell } from '@/components/AppShell'
import { meQuery } from '@/features/auth'

// Every logged-in page sits under this pathless layout: the session check, then the shell
export const Route = createFileRoute('/_app')({
  beforeLoad: async ({ context, location }) => {
    try {
      await context.queryClient.query({ ...meQuery, staleTime: 'static' })
    } catch (error) {
      if (isApiError(error) && error.status === 401) {
        throw redirect({ to: '/login', search: { redirect: location.href } })
      }
      throw error
    }
  },
  component: () => (
    <AppShell>
      <Outlet />
    </AppShell>
  ),
})
