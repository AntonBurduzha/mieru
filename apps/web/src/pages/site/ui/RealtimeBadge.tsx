import { useQuery } from '@tanstack/react-query';

import { formatNumber } from '@/shared/lib/format';
import { Skeleton } from '@/shared/ui/skeleton';

import { realtimeQuery } from '../api/queries';

// No live region, so a screen reader isn't interrupted twice a minute; a failed load shows
// nothing, since the count is a nicety and not worth an error
export function RealtimeBadge({ siteId }: { siteId: number }) {
  const { data: visitors, isPending } = useQuery(realtimeQuery(siteId));

  if (visitors === undefined) {
    return isPending ? <Skeleton className="h-5 w-36" /> : null;
  }
  return (
    <p className="flex h-5 items-center gap-2 text-sm text-muted-foreground tabular-nums">
      <span className="size-2 shrink-0 rounded-full bg-chart-2" aria-hidden />
      {formatNumber(visitors)} current {visitors === 1 ? 'visitor' : 'visitors'}
    </p>
  );
}
