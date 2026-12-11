import { useQuery, useSuspenseQuery } from '@tanstack/react-query'
import { Link } from '@tanstack/react-router'

import { Button } from '@/components/ui/button'
import { formatCompact, formatNumber } from '@/lib/format'

import { type Site, sitesQuery, siteVisitorsQuery } from './queries'

/** Every site the user can see, each linked to its dashboard with its last 30 days' visitors. */
export function SitesList() {
  const { data: sites } = useSuspenseQuery(sitesQuery)
  if (sites.length === 0) {
    return (
      <div className="rounded-lg border border-dashed p-8 text-center">
        <p className="font-medium">No sites yet</p>
        <p className="mt-1 text-sm text-muted-foreground">
          Sites you add or are invited to appear here.
        </p>
        <Button asChild variant="outline" className="mt-4">
          <Link to="/sites/new">Add a site</Link>
        </Button>
      </div>
    )
  }
  return (
    <ul className="divide-y rounded-lg border" aria-label="Your sites">
      {sites.map((site) => (
        <SiteRow key={site.id} site={site} />
      ))}
    </ul>
  )
}

function SiteRow({ site }: { site: Site }) {
  return (
    <li className="flex flex-wrap items-center justify-between gap-x-4 gap-y-1 px-4 py-3">
      <Link
        to="/sites/$siteId"
        params={{ siteId: site.id }}
        className="min-w-0 font-medium break-all underline-offset-4 hover:underline"
      >
        {site.domain}
      </Link>
      <Visitors siteId={site.id} />
    </li>
  )
}

/** One row's count: its own query, so a failure stays on its row with a retry. */
function Visitors({ siteId }: { siteId: number }) {
  const visitors = useQuery(siteVisitorsQuery(siteId))
  if (visitors.isPending) {
    return <span className="h-5 w-28 animate-pulse rounded bg-muted" aria-hidden />
  }
  if (visitors.isError) {
    return (
      <span className="flex items-center gap-2 text-sm text-muted-foreground">
        Visitors unavailable
        <Button
          variant="outline"
          size="sm"
          disabled={visitors.isFetching}
          onClick={() => void visitors.refetch()}
        >
          Retry
        </Button>
      </span>
    )
  }
  return (
    <span className="text-sm text-muted-foreground tabular-nums">
      <abbr title={formatNumber(visitors.data)} className="text-foreground no-underline">
        {formatCompact(visitors.data)}
      </abbr>{' '}
      visitors in the last 30 days
    </span>
  )
}
