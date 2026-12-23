import type { UseQueryResult } from '@tanstack/react-query';

import { cn } from '@/shared/lib/cn';
import { Button } from '@/shared/ui/button';

import type { Problem } from '../model/useStatsProblem';

export function StatsProblem({
  query,
  problem,
  what,
  className,
}: {
  query: UseQueryResult;
  problem: Problem;
  what: string;
  className?: string;
}) {
  const box = cn(
    'flex flex-wrap items-center justify-center gap-3 rounded-lg border border-dashed p-6 text-center text-sm text-muted-foreground',
    className,
  );
  if (problem === 'busy') {
    return (
      <div className={box} role="status">
        Stats are busy. Retrying…
      </div>
    );
  }
  return (
    <div className={box} role="alert">
      <span>Couldn&apos;t load {what}.</span>
      <Button
        variant="outline"
        size="sm"
        disabled={query.isFetching}
        onClick={() => void query.refetch()}
      >
        Retry
      </Button>
    </div>
  );
}
