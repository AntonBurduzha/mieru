import type { UseQueryResult } from '@tanstack/react-query';
import { useState } from 'react';

import { formatBucket } from '@/shared/lib/format';
import { Button } from '@/shared/ui/button';
import { Skeleton } from '@/shared/ui/skeleton';

import type { TimeseriesPoint } from '../api/queries';
import { bucketLabel, formatMetric, METRIC_LABELS } from '../lib/labels';
import type { Metric } from '../model/search';
import { useStatsProblem } from '../model/useStatsProblem';
import { type ChartPoint, AreaChart } from './AreaChart';
import { StatsProblem } from './StatsProblem';

export function VisitorsChart({
  timeseries,
  metric,
  periodPhrase,
}: {
  timeseries: UseQueryResult<TimeseriesPoint[]>;
  metric: Metric;
  periodPhrase: string;
}) {
  // Local state: the table is a way of reading the chart, not part of the view a link shares
  const [asTable, setAsTable] = useState(false);
  const label = METRIC_LABELS[metric];
  const problem = useStatsProblem(timeseries);
  const series = timeseries.data;
  const bucketName = bucketNamer(series ?? []);

  return (
    <section aria-labelledby="chart-heading" className="flex flex-col gap-3.5 px-5 pt-4.5 pb-4">
      <div className="flex flex-wrap items-center justify-between gap-x-4 gap-y-2">
        <h2 id="chart-heading" className="text-[13px] font-medium text-muted-foreground">
          {label}
          {series !== undefined && ` per ${bucketNoun(series)}`}
        </h2>
        {problem === null && series !== undefined && (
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
        )}
      </div>
      {problem !== null ? (
        <StatsProblem query={timeseries} problem={problem} what="the chart" className="h-[274px]" />
      ) : series === undefined ? (
        <Skeleton className="h-[274px] w-full" />
      ) : asTable ? (
        <PointsTable series={series} metric={metric} bucketName={bucketName} />
      ) : series.every((point) => !point.visitors) ? (
        <p className="flex h-[274px] items-center justify-center text-sm text-muted-foreground">
          {`No visitors ${periodPhrase}`}
        </p>
      ) : (
        <AreaChart
          points={series.map((point): ChartPoint => ({
            tick: formatBucket(point.date),
            bucket: bucketLabel(point.date),
            value: point[metric] ?? 0,
          }))}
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

function PointsTable({
  series,
  metric,
  bucketName,
}: {
  series: TimeseriesPoint[];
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
          </tr>
        </thead>
        <tbody>
          {series.map((point) => (
            <tr key={point.date} className="border-b last:border-0">
              <th scope="row" className="py-1.5 text-left font-normal">
                {bucketName(point.date)}
              </th>
              <td className="py-1.5 text-right">{formatMetric(metric, point[metric] ?? 0)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
