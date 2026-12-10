import type { UseQueryResult } from '@tanstack/react-query'
import { useState } from 'react'

import { Button } from '@/components/ui/button'
import { Skeleton } from '@/components/ui/skeleton'
import { formatBucket } from '@/lib/format'

import { type ChartPoint, AreaChart } from './AreaChart'
import { bucketLabel, formatMetric, formatMetricShort, METRIC_LABELS } from './labels'
import type { TimeseriesPoint } from './queries'
import type { Metric } from './search'
import { StatsProblem } from './StatsProblem'
import { useStatsProblem } from './useStatsProblem'

/**
 * The trend of the chart metric, one point per bucket, or the same points as a table.
 * "No visitors <period>" when the period has none.
 */
export function VisitorsChart({
  timeseries,
  metric,
  periodPhrase,
}: {
  timeseries: UseQueryResult<TimeseriesPoint[]>
  metric: Metric
  /** "in the last 30 days" */
  periodPhrase: string
}) {
  // Local state: the table is a way of reading the chart, not part of the view a link shares
  const [asTable, setAsTable] = useState(false)
  const label = METRIC_LABELS[metric]
  const problem = useStatsProblem(timeseries)
  const series = timeseries.data
  const bucketName = bucketNamer(series ?? [])

  return (
    <section aria-labelledby="chart-heading" className="flex flex-col gap-3 rounded-lg border p-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 id="chart-heading" className="font-medium">
          {label}
        </h2>
        {problem === null && series !== undefined && (
          <Button
            variant="outline"
            size="sm"
            aria-pressed={asTable}
            onClick={() => {
              setAsTable((shown) => !shown)
            }}
          >
            {asTable ? 'Show as chart' : 'Show as table'}
          </Button>
        )}
      </div>
      {problem !== null ? (
        <StatsProblem query={timeseries} problem={problem} what="the chart" className="h-60" />
      ) : series === undefined ? (
        <Skeleton className="h-60 w-full" />
      ) : asTable ? (
        <PointsTable series={series} metric={metric} bucketName={bucketName} />
      ) : series.every((point) => !point.visitors) ? (
        <p className="flex h-60 items-center justify-center text-sm text-muted-foreground">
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
          formatTick={(value) => formatMetricShort(metric, value)}
          formatValue={(value) => formatMetric(metric, value)}
        />
      )}
    </section>
  )
}

/**
 * How a bucket is named on the axis and in the table: "Nov 3", or "03:00" for an hour. Hours
 * that span two days (a custom range of two days) carry their day: "Nov 3, 03:00".
 */
function bucketNamer(series: TimeseriesPoint[]): (date: string) => string {
  const first = series[0]?.date ?? ''
  const last = series.at(-1)?.date ?? ''
  const hoursOfSeveralDays = first.length > 10 && first.slice(0, 10) !== last.slice(0, 10)
  return hoursOfSeveralDays ? bucketLabel : formatBucket
}

function PointsTable({
  series,
  metric,
  bucketName,
}: {
  series: TimeseriesPoint[]
  metric: Metric
  bucketName: (date: string) => string
}) {
  const byHour = series.some((point) => point.date.length > 10)
  return (
    // Focusable, so a keyboard can scroll a year of days (axe: scrollable-region-focusable)
    <div
      className="max-h-80 overflow-auto rounded-md outline-none focus-visible:ring-3 focus-visible:ring-ring/50"
      // eslint-disable-next-line jsx-a11y/no-noninteractive-tabindex
      tabIndex={0}
      role="region"
      aria-label={`${METRIC_LABELS[metric]} by ${byHour ? 'hour' : 'day'}`}
    >
      <table className="w-full text-sm tabular-nums">
        <thead className="sticky top-0 bg-background">
          <tr className="border-b text-left text-muted-foreground">
            <th scope="col" className="py-2 font-medium">
              {byHour ? 'Hour' : 'Day'}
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
  )
}
