import { useQuery } from '@tanstack/react-query';

import { formatNumber } from '@/shared/lib/format';
import { Skeleton } from '@/shared/ui/skeleton';

import { realtimeQuery } from '../api/queries';

// No live region, so a screen reader isn't interrupted twice a minute; a failed load shows
// nothing, since the count is a nicety and not worth an error
export function RealtimeBadge({ siteId }: { siteId: number }) {
  const { data: visitors, isPending } = useQuery(realtimeQuery(siteId));

  if (visitors === undefined) {
    return isPending ? <Skeleton className="h-6.5 w-36" /> : null;
  }
  return (
    <p className="inline-flex h-6.5 items-center gap-1.75 rounded-md border pr-2.5 pl-2.25 text-[12.5px] whitespace-nowrap text-muted-foreground">
      <span className="size-1.75 shrink-0 rounded-full bg-live ring-3 ring-live/22" aria-hidden />
      <span>
        <span className="font-mono font-medium text-foreground">{formatNumber(visitors)}</span>{' '}
        current {visitors === 1 ? 'visitor' : 'visitors'}
      </span>
    </p>
  );
}
