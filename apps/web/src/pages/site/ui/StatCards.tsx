import type { UseQueryResult } from '@tanstack/react-query';

import { cn } from '@/shared/lib/cn';
import { Skeleton } from '@/shared/ui/skeleton';

import type { Totals } from '../api/queries';
import { formatMetric, METRIC_LABELS } from '../lib/labels';
import { type Metric, METRICS } from '../model/search';
import { useStatsProblem } from '../model/useStatsProblem';
import { StatsProblem } from './StatsProblem';

export function StatCards({
  aggregate,
  metric,
  onSelect,
}: {
  aggregate: UseQueryResult<Totals>;
  metric: Metric;
  onSelect: (metric: Metric) => void;
}) {
  const problem = useStatsProblem(aggregate);
  if (problem !== null) {
    return (
      <StatsProblem query={aggregate} problem={problem} what="the numbers" className="min-h-24" />
    );
  }
  const totals = aggregate.data;
  return (
    <ul className="grid grid-cols-2 gap-2 sm:grid-cols-3 lg:grid-cols-5" aria-label="Totals">
      {METRICS.map((m) => (
        <li key={m} className={cn(m === 'visitors' && 'col-span-2 sm:col-span-1')}>
          <button
            type="button"
            aria-pressed={m === metric}
            onClick={() => {
              onSelect(m);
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
                {formatMetric(m, totals[m], { compact: true })}
              </span>
            )}
          </button>
        </li>
      ))}
    </ul>
  );
}
