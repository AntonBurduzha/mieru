import { useId } from 'react';

import { cn } from '@/shared/lib/cn';
import { flagEmoji, formatCompact, formatNumber } from '@/shared/lib/format';
import { Skeleton } from '@/shared/ui/skeleton';

import { breakdownMetric, type BreakdownItem } from '../api/queries';
import { displayValue, FILTER_LABELS, filterLabel } from '../lib/labels';
import type { FilterParam } from '../model/search';

const METRIC_HEADERS = { visitors: 'Visitors', visits: 'Visits' } as const;
const SKELETON_ROWS = 5;

export function BreakdownList({
  property,
  items,
  changing = false,
  onFilter,
}: {
  property: FilterParam;
  items: BreakdownItem[] | undefined;
  changing?: boolean;
  onFilter: (property: FilterParam, value: string) => void;
}) {
  const metricId = useId();
  const largest = Math.max(0, ...(items?.map(({ count }) => count) ?? []));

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
  );
}

// Visitor text is rendered as text, never as HTML
function Row({
  property,
  item,
  largest,
  metricId,
  onFilter,
}: {
  property: FilterParam;
  item: BreakdownItem;
  largest: number;
  metricId: string;
  onFilter: (property: FilterParam, value: string) => void;
}) {
  const countId = useId();
  const isCountry = property === 'country';
  const shown = displayValue(property, item.value);
  const flag = isCountry ? flagEmoji(item.value) : '';
  const width = largest > 0 ? (item.count / largest) * 100 : 0;
  const box = 'relative flex h-8 min-w-0 flex-1 items-center rounded-md px-2 text-left text-sm';
  const content = (
    <>
      <span
        className="absolute inset-y-0 left-0 rounded-md bg-chart-1/15"
        style={{ width: `${String(width)}%` }}
        aria-hidden
      />
      {flag !== '' && (
        <span className="relative mr-2 shrink-0" aria-hidden>
          {flag}
        </span>
      )}
      <span className="relative truncate">{shown}</span>
    </>
  );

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
            onFilter(property, item.value);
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
  );
}
