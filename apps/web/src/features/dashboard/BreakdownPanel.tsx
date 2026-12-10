import { useQuery, type UseQueryResult } from '@tanstack/react-query'
import { useId, useRef, useState } from 'react'

import { Skeleton } from '@/components/ui/skeleton'
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs'
import { cn } from '@/lib/cn'
import { countryName, flagEmoji, formatCompact, formatNumber } from '@/lib/format'

import { BreakdownDialog } from './BreakdownDialog'
import { filterLabel } from './FilterBar'
import { FILTER_LABELS } from './labels'
import type { Panel, PanelTab } from './panels'
import { type Breakdown, breakdownMetric, type BreakdownItem, breakdownQuery } from './queries'
import type { FilterParam, StatsParams } from './search'
import { StatsProblem } from './StatsProblem'
import { type Problem, useStatsProblem } from './useStatsProblem'

const METRIC_HEADERS = { visitors: 'Visitors', visits: 'Visits' } as const
// The skeleton stands in for a short list while the first rows load
const SKELETON_ROWS = 5

/**
 * One panel under the chart: a section named by the panel, with a tab per property (a heading
 * when it has one), showing the visible tab's top 10 values. The active tab is local state:
 * only it is fetched. A view change keeps the tab's rows, dimmed, until the new ones arrive.
 * "Show more" shows when the tab has more than 10 values.
 */
export function BreakdownPanel({
  siteId,
  params,
  timezone,
  panel,
  periodPhrase,
  onFilter,
}: {
  siteId: number
  params: StatsParams
  timezone: string
  panel: Panel
  /** "in the last 30 days" */
  periodPhrase: string
  onFilter: (property: FilterParam, value: string) => void
}) {
  const [first] = panel.tabs
  const [active, setActive] = useState<FilterParam>(first.property)
  const tab = panel.tabs.find(({ property }) => property === active) ?? first
  const query = useQuery(breakdownQuery(siteId, params, tab.property, timezone))
  const problem = useStatsProblem(query)
  const [dialogOpen, setDialogOpen] = useState(false)
  const sectionRef = useRef<HTMLElement>(null)
  const headingRef = useRef<HTMLHeadingElement>(null)
  const headingId = useId()
  const box = 'flex min-w-0 flex-col gap-3 rounded-lg border p-4'
  const rows = (
    <TabRows
      tab={tab}
      query={query}
      problem={problem}
      periodPhrase={periodPhrase}
      onFilter={onFilter}
    />
  )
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
          headingRef.current
        target?.focus()
      }}
      renderRows={(items, pick) => (
        <BreakdownList property={tab.property} items={items} onFilter={pick} />
      )}
    />
  )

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
    )
  }
  return (
    <section ref={sectionRef} aria-label={panel.name} className={box}>
      <Tabs
        value={tab.property}
        onValueChange={(value) => {
          const next = panel.tabs.find(({ property }) => property === value)
          if (next) setActive(next.property)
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
  )
}

/** The country database's licence (CC BY 4.0) asks for this credit wherever its data shows. */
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
  )
}

/**
 * The tab's state: "Stats are busy. Retrying…" or the failure with Retry; "No <noun>
 * <periodPhrase>" for an empty tab; otherwise the column headers, then the rows, or a skeleton
 * until the tab's first rows arrive. A failure after a view change shows the failure, never
 * the previous view's rows (`useStatsProblem`).
 */
function TabRows({
  tab,
  query,
  problem,
  periodPhrase,
  onFilter,
}: {
  tab: PanelTab
  query: UseQueryResult<Breakdown>
  problem: Problem | null
  periodPhrase: string
  onFilter: (property: FilterParam, value: string) => void
}) {
  const breakdown = query.data

  if (problem !== null) {
    return <StatsProblem query={query} problem={problem} what={tab.noun} className="h-40" />
  }
  if (breakdown?.rows.length === 0) {
    return (
      <p className="flex h-40 items-center justify-center text-center text-sm text-muted-foreground">
        {`No ${tab.noun} ${periodPhrase}`}
      </p>
    )
  }
  return (
    <BreakdownList
      property={tab.property}
      items={breakdown?.rows}
      changing={query.isPlaceholderData}
      onFilter={onFilter}
    />
  )
}

/**
 * The column headers, then the rows, or a skeleton until they arrive (`items` undefined). The
 * panel and the "Show more" dialog both show their rows through it.
 */
function BreakdownList({
  property,
  items,
  changing = false,
  onFilter,
}: {
  property: FilterParam
  items: BreakdownItem[] | undefined
  /** The previous view's rows, dimmed, while the new ones load */
  changing?: boolean
  onFilter: (property: FilterParam, value: string) => void
}) {
  const metricId = useId()
  const largest = Math.max(0, ...(items?.map(({ count }) => count) ?? []))

  return (
    <div className="flex flex-col gap-1">
      <div className="flex justify-between gap-3 px-2 text-xs font-medium text-muted-foreground">
        <span>{FILTER_LABELS[property]}</span>
        <span id={metricId}>{METRIC_HEADERS[breakdownMetric(property)]}</span>
      </div>
      {items === undefined ? (
        <div className="flex flex-col gap-1" aria-busy="true">
          {Array.from({ length: SKELETON_ROWS }, (_row, index) => (
            <Skeleton key={index} className="h-8 w-full" />
          ))}
        </div>
      ) : (
        <ul
          className={cn('flex flex-col gap-1 transition-opacity', changing && 'opacity-60')}
          aria-busy={changing}
        >
          {items.map((item) => (
            <Row
              key={item.value}
              property={property}
              item={item}
              largest={largest}
              metricId={metricId}
              onFilter={onFilter}
            />
          ))}
        </ul>
      )}
    </div>
  )
}

/**
 * A value as a button that adds its filter (plain text when the value holds ";", which the
 * API's `filters` can't carry), over a bar sized against the largest count, with
 * its count beside it: compact, the exact number in `title`. The count and the column's metric
 * describe the button. Visitor text is rendered as text (frontend.md section 8).
 */
function Row({
  property,
  item,
  largest,
  metricId,
  onFilter,
}: {
  property: FilterParam
  item: BreakdownItem
  largest: number
  metricId: string
  onFilter: (property: FilterParam, value: string) => void
}) {
  const countId = useId()
  const isCountry = property === 'country'
  const shown = isCountry ? countryName(item.value) : item.value
  // `ZZ` and a malformed code have no flag
  const flag = isCountry ? flagEmoji(item.value) : ''
  const width = largest > 0 ? (item.count / largest) * 100 : 0
  const box = 'relative flex h-8 min-w-0 flex-1 items-center rounded-md px-2 text-left text-sm'
  const content = (
    <>
      <span
        className="absolute inset-y-0 left-0 rounded-md bg-chart-1/15"
        style={{ width: `${String(width)}%` }}
        aria-hidden
      />
      {flag !== '' && (
        // Decoration: the button's name already says the country
        <span className="relative mr-2 shrink-0" aria-hidden>
          {flag}
        </span>
      )}
      <span className="relative truncate">{shown}</span>
    </>
  )

  return (
    <li className="flex items-center gap-3">
      {/* The API's `filters` has no escape for ";": such a value shows, but can't filter */}
      {item.value.includes(';') ? (
        <div className={box} title={`Can't filter by a value with ";"`}>
          {content}
        </div>
      ) : (
        <button
          type="button"
          aria-label={`Add filter: ${filterLabel(property, item.value)}`}
          aria-describedby={`${countId} ${metricId}`}
          onClick={() => {
            onFilter(property, item.value)
          }}
          className={cn(
            box,
            'outline-none hover:bg-muted/60 focus-visible:ring-3 focus-visible:ring-ring/50',
          )}
        >
          {content}
        </button>
      )}
      <span
        id={countId}
        title={formatNumber(item.count)}
        className="shrink-0 pr-2 text-sm tabular-nums"
      >
        {formatCompact(item.count)}
      </span>
    </li>
  )
}
