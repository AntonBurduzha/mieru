import type { UseQueryResult } from '@tanstack/react-query'

import { Skeleton } from '@/components/ui/skeleton'
import { cn } from '@/lib/cn'

import { formatMetric, formatMetricShort, METRIC_LABELS } from './labels'
import type { Totals } from './queries'
import { type Metric, METRICS } from './search'
import { StatsProblem } from './StatsProblem'
import { useStatsProblem } from './useStatsProblem'

/**
 * The five headline numbers. Each card is a toggle button: pressing one makes its metric the
 * chart's. A count shows compact, with the exact value in its title.
 */
export function StatCards({
  aggregate,
  metric,
  onSelect,
}: {
  aggregate: UseQueryResult<Totals>
  metric: Metric
  onSelect: (metric: Metric) => void
}) {
  const problem = useStatsProblem(aggregate)
  if (problem !== null) {
    return (
      <StatsProblem query={aggregate} problem={problem} what="the numbers" className="min-h-24" />
    )
  }
  const totals = aggregate.data
  return (
    <ul className="grid grid-cols-2 gap-2 sm:grid-cols-3 lg:grid-cols-5" aria-label="Totals">
      {METRICS.map((m) => (
        <li key={m} className={cn(m === 'visitors' && 'col-span-2 sm:col-span-1')}>
          <button
            type="button"
            aria-pressed={m === metric}
            onClick={() => {
              onSelect(m)
            }}
            className={cn(
              'flex h-full w-full flex-col items-start gap-1 rounded-lg border px-4 py-3 text-left transition-colors outline-none hover:bg-muted/60 focus-visible:ring-3 focus-visible:ring-ring/50',
              m === metric && 'border-primary bg-muted/60',
            )}
          >
            <span className="text-xs font-medium text-muted-foreground">{METRIC_LABELS[m]}</span>{' '}
            {totals === undefined ? (
              <Skeleton className="h-8 w-16" />
            ) : (
              <span
                className="text-2xl leading-8 font-semibold tabular-nums"
                title={formatMetric(m, totals[m])}
              >
                {formatMetricShort(m, totals[m])}
              </span>
            )}
          </button>
        </li>
      ))}
    </ul>
  )
}
