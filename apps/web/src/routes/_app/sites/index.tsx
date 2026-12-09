import { createFileRoute } from '@tanstack/react-router'

import { SitesList, sitesQuery } from '@/features/sites'
import { useDocumentTitle } from '@/lib/useDocumentTitle'

export const Route = createFileRoute('/_app/sites/')({
  loader: ({ context }) => context.queryClient.query({ ...sitesQuery, staleTime: 'static' }),
  component: SitesPage,
})

function SitesPage() {
  useDocumentTitle('Sites')
  return (
    <div className="flex flex-col gap-6">
      <h1 className="text-2xl font-semibold">Sites</h1>
      <SitesList />
    </div>
  )
}
