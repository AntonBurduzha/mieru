import { useSuspenseQuery } from '@tanstack/react-query'
import { createFileRoute, notFound } from '@tanstack/react-router'

import { isApiError } from '@/api/errors'
import { NotFound } from '@/components/NotFound'
import { siteQuery } from '@/features/sites'
import { useDocumentTitle } from '@/lib/useDocumentTitle'

// A site id is 1 to 2^31-1 (api.md); anything else can't be a site, and parses as 0
function parseSiteId(raw: string): number {
  const id = Number(raw)
  return /^\d+$/.test(raw) && id >= 1 && id <= 2 ** 31 - 1 ? id : 0
}

// The dashboard comes in T21; for now the page loads the site and names it
export const Route = createFileRoute('/_app/sites/$siteId/')({
  params: {
    parse: ({ siteId }) => ({ siteId: parseSiteId(siteId) }),
    stringify: ({ siteId }) => ({ siteId: String(siteId) }),
  },
  loader: async ({ context, params }) => {
    if (params.siteId === 0) throw notFound()
    try {
      await context.queryClient.query({ ...siteQuery(params.siteId), staleTime: 'static' })
    } catch (error) {
      if (isApiError(error) && error.status === 404) throw notFound()
      throw error
    }
  },
  component: SitePage,
  notFoundComponent: NotFound,
})

function SitePage() {
  const { siteId } = Route.useParams()
  const { data: site } = useSuspenseQuery(siteQuery(siteId))
  useDocumentTitle(site.domain)
  return (
    <div className="flex flex-col gap-2">
      <h1 className="text-2xl font-semibold">{site.domain}</h1>
      <p className="text-muted-foreground">The dashboard for this site is coming soon.</p>
    </div>
  )
}
