import type { UseQueryResult } from '@tanstack/react-query';
import { useState } from 'react';

import { formatBucket } from '@/shared/lib/format';
import { Button } from '@/shared/ui/button';
import { Skeleton } from '@/shared/ui/skeleton';

import type { Timeseries, TimeseriesPoint } from '../api/queries';
import {
  bucketLabel,
  comparisonPhrase,
  formatMetric,
  METRIC_LABELS,
  type PeriodView,
  periodPhrase,
} from '../lib/labels';
import type { Metric } from '../model/search';
import { useStatsProblem } from '../model/useStatsProblem';
import { type ChartPoint, AreaChart } from './AreaChart';
import { StatsProblem } from './StatsProblem';

export function VisitorsChart({
  timeseries,
  metric,
  view,
}: {
  timeseries: UseQueryResult<Timeseries>;
  metric: Metric;
  view: PeriodView;
}) {
  // Local state: the table is a way of reading the chart, not part of the view a link shares
  const [asTable, setAsTable] = useState(false);
  const label = METRIC_LABELS[metric];
  const problem = useStatsProblem(timeseries);
  const series = timeseries.data?.points;
  const previous = timeseries.data?.comparison ?? [];
  const bucketName = bucketNamer(series ?? []);
  const empty = series?.every((point) => !point.visitors) ?? true;
  const charted = problem === null && !asTable && !empty;
  // An hour bucket's date starts with its day, so the days are the distinct first 10 characters
  const previousDays = new Set(previous.map((point) => point.date.slice(0, 10))).size;

  return (
    <section aria-labelledby="chart-heading" className="flex flex-col gap-3.5 px-5 pt-4.5 pb-4">
      <div className="flex flex-wrap items-center justify-between gap-x-4 gap-y-2">
        <h2 id="chart-heading" className="text-[13px] font-medium text-muted-foreground">
          {label}
          {series !== undefined && ` per ${bucketNoun(series)}`}
          {series !== undefined && previous.length > 0 && (
            <span className="text-foreground">
              {` · compared with ${comparisonPhrase(view, previousDays)}`}
            </span>
          )}
        </h2>
        {problem === null && series !== undefined && (
          <div className="flex flex-wrap items-center gap-x-4 gap-y-2 text-xs whitespace-nowrap text-muted-foreground">
            {charted && previous.length > 0 && <Legend />}
            <Button
              variant="outline"
              size="xs"
              className="h-6.5 px-2.5 text-muted-foreground"
              aria-pressed={asTable}
              onClick={() => {
                setAsTable((shown) => !shown);
              }}
            >
              {asTable ? 'Show as chart' : 'Show as table'}
            </Button>
          </div>
        )}
      </div>
      {problem !== null ? (
        <StatsProblem query={timeseries} problem={problem} what="the chart" className="h-[274px]" />
      ) : series === undefined ? (
        <Skeleton className="h-[274px] w-full" />
      ) : asTable ? (
        <PointsTable series={series} previous={previous} metric={metric} bucketName={bucketName} />
      ) : empty ? (
        <p className="flex h-[274px] items-center justify-center text-sm text-muted-foreground">
          {`No visitors ${periodPhrase(view)}`}
        </p>
      ) : (
        <AreaChart
          points={series.map((point): ChartPoint => ({
            tick: formatBucket(point.date),
            bucket: bucketLabel(point.date),
            value: point[metric] ?? 0,
          }))}
          previous={previous.length > 0 ? previous.map((point) => point[metric] ?? 0) : undefined}
          label={label}
          formatTick={(value) => formatMetric(metric, value, { compact: true })}
          formatValue={(value) => formatMetric(metric, value)}
        />
      )}
    </section>
  );
}

function bucketNoun(series: TimeseriesPoint[]): string {
  return series.some((point) => point.date.length > 10) ? 'hour' : 'day';
}

function bucketNamer(series: TimeseriesPoint[]): (date: string) => string {
  const first = series[0]?.date ?? '';
  const last = series.at(-1)?.date ?? '';
  const hoursOfSeveralDays = first.length > 10 && first.slice(0, 10) !== last.slice(0, 10);
  return hoursOfSeveralDays ? bucketLabel : formatBucket;
}

function Legend() {
  return (
    <>
      <span className="inline-flex items-center gap-1.5">
        <span aria-hidden className="h-0.5 w-3.5 rounded-[1px] bg-chart-1" />
        This period
      </span>
      <span className="inline-flex items-center gap-1.5">
        <span aria-hidden className="w-3.5 border-t-[1.5px] border-dashed border-chart-2" />
        Previous period
      </span>
    </>
  );
}

function PointsTable({
  series,
  previous,
  metric,
  bucketName,
}: {
  series: TimeseriesPoint[];
  previous: TimeseriesPoint[];
  metric: Metric;
  bucketName: (date: string) => string;
}) {
  const noun = bucketNoun(series);
  return (
    // Focusable, so a keyboard can scroll a year of days (axe: scrollable-region-focusable)
    <div
      className="max-h-80 overflow-auto rounded-md"
      // eslint-disable-next-line jsx-a11y/no-noninteractive-tabindex
      tabIndex={0}
      role="region"
      aria-label={`${METRIC_LABELS[metric]} by ${noun}`}
    >
      <table className="w-full text-sm tabular-nums">
        <thead className="sticky top-0 bg-card">
          <tr className="border-b text-left text-muted-foreground">
            <th scope="col" className="py-2 font-medium">
              {noun === 'hour' ? 'Hour' : 'Day'}
            </th>
            <th scope="col" className="py-2 text-right font-medium">
              {METRIC_LABELS[metric]}
            </th>
            {previous.length > 0 && (
              <th scope="col" className="py-2 text-right font-medium">
                Previous
              </th>
            )}
          </tr>
        </thead>
        <tbody>
          {series.map((point, index) => {
            // Paired by index; a period running past today has more buckets than its comparison
            const before = previous[index];
            return (
              <tr key={point.date} className="border-b last:border-0">
                <th scope="row" className="py-1.5 text-left font-normal">
                  {bucketName(point.date)}
                </th>
                <td className="py-1.5 text-right">{formatMetric(metric, point[metric] ?? 0)}</td>
                {previous.length > 0 && (
                  <td className="py-1.5 text-right text-muted-foreground">
                    {before === undefined ? '' : formatMetric(metric, before[metric] ?? 0)}
                  </td>
                )}
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}
