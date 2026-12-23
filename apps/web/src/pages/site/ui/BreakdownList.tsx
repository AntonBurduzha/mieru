import { useId } from 'react';

import { cn } from '@/shared/lib/cn';
import { formatCompact, formatNumber } from '@/shared/lib/format';
import { Skeleton } from '@/shared/ui/skeleton';

import { breakdownMetric, type BreakdownItem } from '../api/queries';
import { displayValue, FILTER_LABELS } from '../lib/labels';
import type { FilterParam } from '../model/search';
import { BreakdownIcon } from './BreakdownIcon';

export const METRIC_HEADERS = { visitors: 'Visitors', visits: 'Visits' } as const;
const SKELETON_ROWS = 5;
const PATHS: readonly FilterParam[] = ['page', 'entry_page', 'exit_page'];

// The row's own text: a direct visit reads "Direct / None", while its filter keeps `Direct`
function rowText(property: FilterParam, value: string): string {
  return property === 'source' && value === 'Direct'
    ? 'Direct / None'
    : displayValue(property, value);
}

// `metricId` names the metric's label when the panel shows it in its tab strip; without it the
// list shows its own column headers
export function BreakdownList({
  property,
  items,
  changing = false,
  metricId,
  onFilter,
}: {
  property: FilterParam;
  items: BreakdownItem[] | undefined;
  changing?: boolean;
  metricId?: string;
  onFilter: (property: FilterParam, value: string) => void;
}) {
  const ownMetricId = useId();
  const largest = Math.max(0, ...(items?.map(({ count }) => count) ?? []));

  return (
    <div className="flex flex-col">
      {metricId === undefined ? (
        <div className="flex justify-between gap-3 px-2.5 pb-1 label-caps">
          <span>{FILTER_LABELS[property]}</span>
          <span id={ownMetricId}>{METRIC_HEADERS[breakdownMetric(property)]}</span>
        </div>
      ) : (
        // The strip above shows the tab and the metric; a screen reader also hears the column
        <span className="sr-only">{FILTER_LABELS[property]}</span>
      )}
      {items === undefined ? (
        <div className="flex flex-col gap-1" aria-busy="true">
          {Array.from({ length: SKELETON_ROWS }, (_row, index) => (
            <Skeleton key={index} className="h-7 w-full" />
          ))}
        </div>
      ) : (
        <ul
          className={cn('flex flex-col transition-opacity', changing && 'opacity-60')}
          aria-busy={changing}
        >
          {items.map((item) => (
            <Row
              key={item.value}
              property={property}
              item={item}
              largest={largest}
              metricId={metricId ?? ownMetricId}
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
  const shown = rowText(property, item.value);
  const width = largest > 0 ? (item.count / largest) * 100 : 0;
  const box = 'relative flex h-full min-w-0 flex-1 items-center gap-2 rounded-md pl-2.5 text-left';
  const content = (
    <>
      <BreakdownIcon property={property} value={item.value} />
      <span className={cn('truncate', PATHS.includes(property) && 'font-mono text-[13px]')}>
        {shown}
      </span>
    </>
  );

  return (
    <li className="relative flex h-8 items-center gap-2 rounded-md hover:bg-accent">
      <span
        className="absolute inset-y-0.75 left-0 rounded-sm bg-tint"
        style={{ width: `${String(width)}%` }}
        aria-hidden
      />
      {/* The API's `filters` has no escape for ";": such a value shows, but can't filter */}
      {item.value.includes(';') ? (
        <div className={box} title={`Can't filter by a value with ";"`}>
          {content}
        </div>
      ) : (
        <button
          type="button"
          aria-label={`Add filter: ${FILTER_LABELS[property]} is ${shown}`}
          aria-describedby={`${countId} ${metricId}`}
          onClick={() => {
            onFilter(property, item.value);
          }}
          className={box}
        >
          {content}
        </button>
      )}
      <span
        id={countId}
        title={formatNumber(item.count)}
        className="relative shrink-0 pr-2.5 font-mono text-sm tabular-nums"
      >
        {formatCompact(item.count)}
      </span>
    </li>
  );
}
