import { useQuery, type UseQueryResult } from '@tanstack/react-query';
import { useId, useRef, useState } from 'react';

import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/shared/ui/tabs';

import { type Breakdown, breakdownMetric, breakdownQuery } from '../api/queries';
import type { Panel, PanelTab } from '../model/panels';
import type { FilterParam, StatsParams } from '../model/search';
import { type Problem, useStatsProblem } from '../model/useStatsProblem';
import { BreakdownDialog } from './BreakdownDialog';
import { BreakdownList, METRIC_HEADERS } from './BreakdownList';
import { StatsProblem } from './StatsProblem';

// The tab's text where the panel's name says the rest; the dialog keeps the full label
const TAB_TEXT: Partial<Record<FilterParam, string>> = { entry_page: 'Entry', exit_page: 'Exit' };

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
  const metricId = useId();
  const box = 'flex min-w-0 flex-col rounded-lg border bg-card px-2.5 pb-2';
  const strip = '-mx-2.5 mb-2 flex items-start gap-4 border-b px-5';
  const metric = (
    <span id={metricId} className="ml-auto shrink-0 label-caps leading-10">
      {METRIC_HEADERS[breakdownMetric(tab.property)]}
    </span>
  );
  const rows = (
    <TabRows
      tab={tab}
      query={query}
      problem={problem}
      periodPhrase={periodPhrase}
      metricId={metricId}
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
        <div className={strip}>
          <h2
            ref={headingRef}
            id={headingId}
            tabIndex={-1}
            className="leading-10 font-medium outline-none"
          >
            {panel.name}
          </h2>
          {metric}
        </div>
        {rows}
        <div className="mt-auto flex items-center justify-between gap-2 pt-1.5">
          {dialog}
          {tab.property === 'country' && <GeoCredit />}
        </div>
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
        className="flex-1 gap-0"
      >
        <div className={strip}>
          {/* One row that scrolls inside the panel on a narrow screen, never the page. The 4 px
              padding, cancelled by the margin, keeps a focused tab's ring inside the scroller */}
          <TabsList
            variant="line"
            className="-mx-1 -my-1 h-auto min-w-0 scroll-px-1 [scrollbar-width:none] flex-nowrap justify-start gap-x-4.5 overflow-x-auto p-1 group-data-horizontal/tabs:h-auto"
          >
            {panel.tabs.map(({ property, label }) => (
              <TabsTrigger
                key={property}
                value={property}
                className="h-10! flex-none"
                onFocus={(event) => {
                  revealTab(event.currentTarget);
                }}
              >
                {TAB_TEXT[property] ?? label}
              </TabsTrigger>
            ))}
          </TabsList>
          {metric}
        </div>
        {panel.tabs.map(({ property }) => (
          <TabsContent key={property} value={property}>
            {property === tab.property && rows}
          </TabsContent>
        ))}
      </Tabs>
      <div className="flex pt-1.5">{dialog}</div>
    </section>
  );
}

// Chromium's focus() leaves a partly visible tab cut by the scrolling tab list: scroll the list
// alone, never the page, until the tab and its ring sit inside the list's padding
function revealTab(tab: HTMLElement) {
  const list = tab.closest<HTMLElement>('[role="tablist"]');
  if (!list) return;
  const pad = parseFloat(getComputedStyle(list).paddingLeft) || 0;
  const box = list.getBoundingClientRect();
  const { left, right } = tab.getBoundingClientRect();
  if (left < box.left + pad) list.scrollLeft -= box.left + pad - left;
  else if (right > box.right - pad) list.scrollLeft += right - (box.right - pad);
}

// The country database's licence (CC BY 4.0) asks for this credit wherever its data shows
function GeoCredit() {
  return (
    <p className="ml-auto pr-2.5 text-[11.5px] text-muted-foreground">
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
  metricId,
  onFilter,
}: {
  tab: PanelTab;
  query: UseQueryResult<Breakdown>;
  problem: Problem | null;
  periodPhrase: string;
  metricId: string;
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
      metricId={metricId}
      onFilter={onFilter}
    />
  );
}
