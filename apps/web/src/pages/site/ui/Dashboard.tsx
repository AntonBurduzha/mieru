import { useQuery } from '@tanstack/react-query';
import { getRouteApi } from '@tanstack/react-router';

import type { Site } from '@/entities/site';
import { cn } from '@/shared/lib/cn';
import { ShellSlot } from '@/shared/ui/ShellSlot';

import { aggregateQuery, timeseriesQuery } from '../api/queries';
import { periodPhrase } from '../lib/labels';
import { PANELS } from '../model/panels';
import { statsParams, withFilter, withoutFilter } from '../model/search';
import { BreakdownPanel } from './BreakdownPanel';
import { DashboardHeader } from './DashboardHeader';
import { FilterBar } from './FilterBar';
import { StatCards } from './StatCards';
import { VisitorsChart } from './VisitorsChart';

// The route file imports this one; getRouteApi reads the route's types without importing it
const route = getRouteApi('/_app/sites/$siteId/');

export function Dashboard({ site }: { site: Site }) {
  const search = route.useSearch();
  const navigate = route.useNavigate();
  const params = statsParams(search);
  const aggregate = useQuery(aggregateQuery(site.id, params, site.timezone));
  const timeseries = useQuery(timeseriesQuery(site.id, params, site.timezone));
  const changing = aggregate.isPlaceholderData || timeseries.isPlaceholderData;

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
          void navigate({ search: (prev) => ({ ...prev, period, from, to }) });
        }}
      />
      <ShellSlot name="footer-end">
        <span>Times in {site.timezone}</span>
      </ShellSlot>
      <FilterBar
        siteId={site.id}
        params={params}
        search={search}
        onAdd={(property, value) => {
          void navigate({ search: (prev) => withFilter(prev, property, value) });
        }}
        onRemove={(property) => {
          void navigate({ search: (prev) => withoutFilter(prev, property) });
        }}
      />
      {/* The stat cards and the chart share one panel */}
      <div
        className={cn(
          'overflow-hidden rounded-lg border bg-card transition-opacity',
          changing && 'opacity-60',
        )}
        aria-busy={changing}
      >
        <StatCards
          aggregate={aggregate}
          timeseries={timeseries}
          metric={search.metric}
          onSelect={(metric) => {
            void navigate({ search: (prev) => ({ ...prev, metric }) });
          }}
        />
        <VisitorsChart timeseries={timeseries} metric={search.metric} view={search} />
      </div>
      <div className="grid grid-cols-[repeat(auto-fit,minmax(min(100%,520px),1fr))] gap-4">
        {PANELS.map((panel) => (
          <BreakdownPanel
            key={panel.name}
            siteId={site.id}
            params={params}
            timezone={site.timezone}
            panel={panel}
            periodPhrase={periodPhrase(search)}
            onFilter={(property, value) => {
              void navigate({ search: (prev) => withFilter(prev, property, value) });
            }}
          />
        ))}
      </div>
    </div>
  );
}
