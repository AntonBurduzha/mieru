import type { UseQueryResult } from '@tanstack/react-query';

import { Change } from '@/entities/site';
import { cn } from '@/shared/lib/cn';
import { Skeleton } from '@/shared/ui/skeleton';
import { Sparkline } from '@/shared/ui/Sparkline';

import type { Aggregate, Timeseries } from '../api/queries';
import { formatMetric, METRIC_LABELS } from '../lib/labels';
import { cardTrend } from '../lib/trend';
import { type Metric, METRICS } from '../model/search';
import { useStatsProblem } from '../model/useStatsProblem';
import { StatsProblem } from './StatsProblem';

export function StatCards({
  aggregate,
  timeseries,
  metric,
  onSelect,
}: {
  aggregate: UseQueryResult<Aggregate>;
  timeseries: UseQueryResult<Timeseries>;
  metric: Metric;
  onSelect: (metric: Metric) => void;
}) {
  const problem = useStatsProblem(aggregate);
  // The chart reports loading and failures; the cards go without lines
  const points = useStatsProblem(timeseries) === null ? timeseries.data?.points : undefined;
  if (problem !== null) {
    return (
      <StatsProblem query={aggregate} problem={problem} what="the numbers" className="min-h-27.5" />
    );
  }
  const totals = aggregate.data?.totals;
  const changes = aggregate.data?.changes;
  return (
    // The cards' right and bottom hairlines: the panel's own border hides the outer ones
    <ul
      className="-mr-px -mb-px grid grid-cols-[repeat(auto-fit,minmax(136px,1fr))]"
      aria-label="Totals"
    >
      {METRICS.map((m) => (
        <li key={m} className={cn(m === 'visitors' && 'max-sm:col-span-2')}>
          {/* As tall as a card whose change has dropped under its value */}
          <button
            type="button"
            aria-pressed={m === metric}
            onClick={() => {
              onSelect(m);
            }}
            className={cn(
              '@container relative flex h-full min-h-27.5 w-full flex-col items-start border-r border-b px-4.5 pt-4 pb-3.5 text-left hover:bg-accent focus-visible:-outline-offset-2',
              m === metric && 'shadow-[inset_0_-2px_0_var(--primary)]',
            )}
          >
            <span className={cn('label-caps', m === metric && 'text-foreground')}>
              {METRIC_LABELS[m]}
            </span>{' '}
            {totals === undefined ? (
              <Skeleton className="mt-2 h-[31px] w-16" />
            ) : (
              <span className="mt-2 flex flex-wrap items-baseline gap-x-2 gap-y-0.5 whitespace-nowrap">
                <span className="text-[28px] leading-[1.1] font-semibold tracking-[-0.02em] tabular-nums">
                  <span title={formatMetric(m, totals[m])}>
                    {formatMetric(m, totals[m], { compact: true })}
                  </span>
                  {/* The name's comma, unseen: in the number's own box, since a browser joins
                      the flex items' text with a space, which would land before it */}
                  {changes?.[m] != null && <span className="text-[0px]">,</span>}
                </span>
                {/* The space, like the label's, is for a name built without layout; flex
                    renders none */}
                {changes?.[m] != null && (
                  <>
                    {' '}
                    <Change metric={m} change={changes[m]} />
                  </>
                )}
              </span>
            )}
            {/* In the corner, at the change's height; hidden on a card too narrow to keep it
                clear of the number and the change (the query reads the content box) */}
            {points !== undefined && (
              <span className="absolute right-4.5 bottom-3.5 hidden @min-[124px]:block">
                <Sparkline
                  values={cardTrend(points, m)}
                  width={48}
                  height={18}
                  className={m === metric ? 'stroke-primary' : 'stroke-muted-foreground'}
                />
              </span>
            )}
          </button>
        </li>
      ))}
    </ul>
  );
}
