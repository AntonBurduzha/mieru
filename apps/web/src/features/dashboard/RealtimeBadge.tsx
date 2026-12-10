import { useQuery } from '@tanstack/react-query'

import { Skeleton } from '@/components/ui/skeleton'
import { formatNumber } from '@/lib/format'

import { realtimeQuery } from './queries'

/**
 * "7 current visitors", polled every 30 s. It updates silently: no live region, so a screen
 * reader isn't interrupted twice a minute. A failed first load shows nothing (the count is
 * a nicety, not worth an error), and a failed poll keeps the last number.
 */
export function RealtimeBadge({ siteId }: { siteId: number }) {
  const { data: visitors, isPending } = useQuery(realtimeQuery(siteId))

  if (visitors === undefined) {
    return isPending ? <Skeleton className="h-5 w-36" /> : null
  }
  return (
    <p className="flex h-5 items-center gap-2 text-sm text-muted-foreground tabular-nums">
      <span className="size-2 shrink-0 rounded-full bg-chart-2" aria-hidden />
      {formatNumber(visitors)} current {visitors === 1 ? 'visitor' : 'visitors'}
    </p>
  )
}
