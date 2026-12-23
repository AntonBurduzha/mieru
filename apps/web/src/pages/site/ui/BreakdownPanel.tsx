import { useQuery, type UseQueryResult } from '@tanstack/react-query';
import { useId, useRef, useState } from 'react';

import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/shared/ui/tabs';

import { type Breakdown, breakdownQuery } from '../api/queries';
import type { Panel, PanelTab } from '../model/panels';
import type { FilterParam, StatsParams } from '../model/search';
import { type Problem, useStatsProblem } from '../model/useStatsProblem';
import { BreakdownDialog } from './BreakdownDialog';
import { BreakdownList } from './BreakdownList';
import { StatsProblem } from './StatsProblem';

export function BreakdownPanel({
  siteId,
  params,
  timezone,
  panel,
  periodPhrase,
  onFilter,
}: {
  siteId: number;
  params: StatsParams;
  timezone: string;
  panel: Panel;
  periodPhrase: string;
  onFilter: (property: FilterParam, value: string) => void;
}) {
  const [first] = panel.tabs;
  const [active, setActive] = useState<FilterParam>(first.property);
  const tab = panel.tabs.find(({ property }) => property === active) ?? first;
  const query = useQuery(breakdownQuery(siteId, params, tab.property, timezone));
  const problem = useStatsProblem(query);
  const [dialogOpen, setDialogOpen] = useState(false);
  const sectionRef = useRef<HTMLElement>(null);
  const headingRef = useRef<HTMLHeadingElement>(null);
  const headingId = useId();
  const box = 'flex min-w-0 flex-col gap-3 rounded-lg border p-4';
  const rows = (
    <TabRows
      tab={tab}
      query={query}
      problem={problem}
      periodPhrase={periodPhrase}
      onFilter={onFilter}
    />
  );
  const dialog = (
    <BreakdownDialog
      siteId={siteId}
      params={params}
      tab={tab}
      open={dialogOpen}
      onOpenChange={setDialogOpen}
      showMore={problem === null && query.data?.nextPage != null}
      onFilter={onFilter}
      // "Show more" can vanish under the filter: focus goes to the tab, or to the heading
      focusAfterFilter={() => {
        const target =
          sectionRef.current?.querySelector<HTMLElement>('[role="tab"][aria-selected="true"]') ??
          headingRef.current;
        target?.focus();
      }}
    />
  );

  if (panel.tabs.length === 1) {
    return (
      <section ref={sectionRef} aria-labelledby={headingId} className={box}>
        <h2 ref={headingRef} id={headingId} tabIndex={-1} className="font-medium outline-none">
          {panel.name}
        </h2>
        {rows}
        {dialog}
        {tab.property === 'country' && <GeoCredit />}
      </section>
    );
  }
  return (
    <section ref={sectionRef} aria-label={panel.name} className={box}>
      <Tabs
        value={tab.property}
        onValueChange={(value) => {
          const next = panel.tabs.find(({ property }) => property === value);
          if (next) setActive(next.property);
        }}
        className="gap-3"
      >
        {/* The tabs wrap on a narrow screen rather than scroll the page sideways */}
        <TabsList className="h-auto max-w-full flex-wrap justify-start group-data-horizontal/tabs:h-auto">
          {panel.tabs.map(({ property, label }) => (
            <TabsTrigger key={property} value={property} className="flex-none">
              {label}
            </TabsTrigger>
          ))}
        </TabsList>
        {panel.tabs.map(({ property }) => (
          <TabsContent key={property} value={property}>
            {property === tab.property && rows}
          </TabsContent>
        ))}
      </Tabs>
      {dialog}
    </section>
  );
}

// The country database's licence (CC BY 4.0) asks for this credit wherever its data shows
function GeoCredit() {
  return (
    <p className="mt-auto px-2 text-xs text-muted-foreground">
      IP Geolocation by{' '}
      <a
        href="https://db-ip.com"
        target="_blank"
        rel="noopener noreferrer"
        className="underline underline-offset-2 hover:text-foreground"
      >
        DB-IP
      </a>
    </p>
  );
}

function TabRows({
  tab,
  query,
  problem,
  periodPhrase,
  onFilter,
}: {
  tab: PanelTab;
  query: UseQueryResult<Breakdown>;
  problem: Problem | null;
  periodPhrase: string;
  onFilter: (property: FilterParam, value: string) => void;
}) {
  const breakdown = query.data;

  // Problem first: a failure after a view change must not show the previous view's rows
  if (problem !== null) {
    return <StatsProblem query={query} problem={problem} what={tab.noun} className="h-40" />;
  }
  if (breakdown?.rows.length === 0) {
    return (
      <p className="flex h-40 items-center justify-center text-center text-sm text-muted-foreground">
        {`No ${tab.noun} ${periodPhrase}`}
      </p>
    );
  }
  return (
    <BreakdownList
      property={tab.property}
      items={breakdown?.rows}
      changing={query.isPlaceholderData}
      onFilter={onFilter}
    />
  );
}
