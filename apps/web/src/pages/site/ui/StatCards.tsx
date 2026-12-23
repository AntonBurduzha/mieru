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
      <StatsProblem query={aggregate} problem={problem} what="the numbers" className="min-h-27.5" />
    );
  }
  const totals = aggregate.data;
  return (
    // The cards' right and bottom hairlines: the panel's own border hides the outer ones
    <ul
      className="-mr-px -mb-px grid grid-cols-[repeat(auto-fit,minmax(136px,1fr))]"
      aria-label="Totals"
    >
      {METRICS.map((m) => (
        <li key={m} className={cn(m === 'visitors' && 'max-sm:col-span-2')}>
          {/* As tall as a card with its change line, which comes with the comparison */}
          <button
            type="button"
            aria-pressed={m === metric}
            onClick={() => {
              onSelect(m);
            }}
            className={cn(
              'flex h-full min-h-27.5 w-full flex-col items-start border-r border-b px-4.5 pt-4 pb-3.5 text-left hover:bg-accent focus-visible:-outline-offset-2',
              m === metric && 'shadow-[inset_0_-2px_0_var(--primary)]',
            )}
          >
            <span className={cn('label-caps', m === metric && 'text-foreground')}>
              {METRIC_LABELS[m]}
            </span>{' '}
            {totals === undefined ? (
              <Skeleton className="mt-2 h-[31px] w-16" />
            ) : (
              <span
                className="mt-2 text-[28px] leading-[1.1] font-semibold tracking-[-0.02em] whitespace-nowrap tabular-nums"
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
