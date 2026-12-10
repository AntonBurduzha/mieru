import type { UseQueryResult } from '@tanstack/react-query'

import { Button } from '@/components/ui/button'
import { cn } from '@/lib/cn'

import type { Problem } from './useStatsProblem'

/** "Stats are busy. Retrying…", or the error with Retry, in the panel's place. */
export function StatsProblem({
  query,
  problem,
  what,
  className,
}: {
  query: UseQueryResult
  problem: Problem
  what: string
  className?: string
}) {
  const box = cn(
    'flex flex-wrap items-center justify-center gap-3 rounded-lg border border-dashed p-6 text-center text-sm text-muted-foreground',
    className,
  )
  if (problem === 'busy') {
    return (
      <div className={box} role="status">
        Stats are busy. Retrying…
      </div>
    )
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
  )
}
