import { createFileRoute, Link } from '@tanstack/react-router'

import { Button } from '@/components/ui/button'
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
      <div className="flex flex-wrap items-center justify-between gap-4">
        <h1 className="text-2xl font-semibold">Sites</h1>
        <Button asChild>
          <Link to="/sites/new">Add a site</Link>
        </Button>
      </div>
      <SitesList />
    </div>
  )
}
