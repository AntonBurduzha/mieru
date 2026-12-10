import { useQuery } from '@tanstack/react-query'
import { getRouteApi } from '@tanstack/react-router'

import type { Site } from '@/features/sites'
import { cn } from '@/lib/cn'

import { BreakdownPanel } from './BreakdownPanel'
import { DashboardHeader } from './DashboardHeader'
import { FilterBar } from './FilterBar'
import { periodPhrase } from './labels'
import { PANELS } from './panels'
import { aggregateQuery, timeseriesQuery } from './queries'
import { statsParams, withFilter, withoutFilter } from './search'
import { StatCards } from './StatCards'
import { VisitorsChart } from './VisitorsChart'

// The route file imports this one; getRouteApi reads the route's types without importing it
const route = getRouteApi('/_app/sites/$siteId/')

/**
 * A site's dashboard: the header (domain, site switcher, date picker), the filters, the cards
 * the chart and the four breakdown panels. The view lives in the URL; changing it keeps the old
 * numbers on screen, dimmed under a thin progress bar, until the new ones arrive. Each panel
 * dims on its own.
 */
export function Dashboard({ site }: { site: Site }) {
  const search = route.useSearch()
  const navigate = route.useNavigate()
  const params = statsParams(search)
  const aggregate = useQuery(aggregateQuery(site.id, params, site.timezone))
  const timeseries = useQuery(timeseriesQuery(site.id, params, site.timezone))
  const changing = aggregate.isPlaceholderData || timeseries.isPlaceholderData

  return (
    <div className="flex flex-col gap-4">
      {changing && (
        <div
          className="fixed inset-x-0 top-0 z-50 h-0.5 bg-primary motion-safe:animate-pulse"
          role="progressbar"
          aria-label="Loading the new view"
        />
      )}
      <DashboardHeader
        site={site}
        period={search}
        onPeriodChange={({ period, from, to }) => {
          void navigate({ search: (prev) => ({ ...prev, period, from, to }) })
        }}
      />
      <FilterBar
        search={search}
        onRemove={(property) => {
          void navigate({ search: (prev) => withoutFilter(prev, property) })
        }}
      />
      <div
        className={cn('flex flex-col gap-4 transition-opacity', changing && 'opacity-60')}
        aria-busy={changing}
      >
        <StatCards
          aggregate={aggregate}
          metric={search.metric}
          onSelect={(metric) => {
            void navigate({ search: (prev) => ({ ...prev, metric }) })
          }}
        />
        <VisitorsChart
          timeseries={timeseries}
          metric={search.metric}
          periodPhrase={periodPhrase(search)}
        />
      </div>
      <div className="grid gap-4 md:grid-cols-2">
        {PANELS.map((panel) => (
          <BreakdownPanel
            key={panel.name}
            siteId={site.id}
            params={params}
            timezone={site.timezone}
            panel={panel}
            periodPhrase={periodPhrase(search)}
            // A row click sets its property's filter, replacing any value it had
            onFilter={(property, value) => {
              void navigate({ search: (prev) => withFilter(prev, property, value) })
            }}
          />
        ))}
      </div>
    </div>
  )
}
