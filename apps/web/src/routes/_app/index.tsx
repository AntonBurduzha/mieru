import { createFileRoute, redirect } from '@tanstack/react-router'

import { sitesQuery } from '@/features/sites'

// "/" opens the only site's dashboard, or the list when there are none or several
export const Route = createFileRoute('/_app/')({
  beforeLoad: async ({ context }) => {
    const sites = await context.queryClient.query({ ...sitesQuery, staleTime: 'static' })
    const only = sites.length === 1 ? sites[0] : undefined
    if (only !== undefined) {
      throw redirect({ to: '/sites/$siteId', params: { siteId: only.id } })
    }
    throw redirect({ to: '/sites' })
  },
})
