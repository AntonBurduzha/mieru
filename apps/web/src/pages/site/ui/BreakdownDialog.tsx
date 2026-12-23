import { useInfiniteQuery } from '@tanstack/react-query';
import { ChevronRightIcon } from 'lucide-react';
import { useRef } from 'react';

import { Button } from '@/shared/ui/button';
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
  DialogTrigger,
} from '@/shared/ui/dialog';

import { breakdownPagesQuery } from '../api/queries';
import type { PanelTab } from '../model/panels';
import type { FilterParam, StatsParams } from '../model/search';
import { useStatsProblem } from '../model/useStatsProblem';
import { BreakdownList } from './BreakdownList';
import { StatsProblem } from './StatsProblem';

export function BreakdownDialog({
  siteId,
  params,
  tab,
  open,
  onOpenChange,
  showMore,
  onFilter,
  focusAfterFilter,
}: {
  siteId: number;
  params: StatsParams;
  tab: PanelTab;
  open: boolean;
  onOpenChange: (open: boolean) => void;
  showMore: boolean;
  onFilter: (property: FilterParam, value: string) => void;
  focusAfterFilter: () => void;
}) {
  // After a row's filter, "Show more" may be gone, so Radix can't hand focus back to it
  const filtered = useRef(false);

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      {showMore && (
        <DialogTrigger asChild>
          <Button variant="ghost" className="gap-1 text-[13px] text-muted-foreground">
            Show more
            <ChevronRightIcon className="size-3.5" aria-hidden />
          </Button>
        </DialogTrigger>
      )}
      <DialogContent
        aria-describedby={undefined}
        className="flex max-h-[85vh] flex-col gap-4 sm:max-w-lg"
        onCloseAutoFocus={(event) => {
          if (!filtered.current) return;
          filtered.current = false;
          event.preventDefault();
          focusAfterFilter();
        }}
      >
        <DialogHeader>
          <DialogTitle>{tab.label}</DialogTitle>
        </DialogHeader>
        <DialogRows
          siteId={siteId}
          params={params}
          tab={tab}
          open={open}
          onFilter={(property, value) => {
            filtered.current = true;
            onOpenChange(false);
            onFilter(property, value);
          }}
        />
      </DialogContent>
    </Dialog>
  );
}

function DialogRows({
  siteId,
  params,
  tab,
  open,
  onFilter,
}: {
  siteId: number;
  params: StatsParams;
  tab: PanelTab;
  open: boolean;
  onFilter: (property: FilterParam, value: string) => void;
}) {
  const query = useInfiniteQuery({
    ...breakdownPagesQuery(siteId, params, tab.property),
    // A closing dialog asks for nothing more, and keeps its rows while its filter changes the view
    enabled: open,
  });
  const problem = useStatsProblem(query);
  const items = query.data?.pages.flatMap(({ rows }) => rows);

  if (problem !== null) {
    return <StatsProblem query={query} problem={problem} what={tab.noun} className="h-40" />;
  }
  return (
    <div className="-mx-1 flex min-h-0 flex-col gap-3 overflow-y-auto px-1">
      <BreakdownList property={tab.property} items={items} onFilter={onFilter} />
      {query.hasNextPage && (
        <div className="flex items-center justify-center gap-3">
          {query.isFetchNextPageError && (
            <span className="text-sm text-muted-foreground" role="alert">
              Couldn&apos;t load more {tab.noun}.
            </span>
          )}
          <Button
            variant="outline"
            size="sm"
            disabled={query.isFetchingNextPage}
            onClick={() => void query.fetchNextPage()}
          >
            Load more
          </Button>
        </div>
      )}
    </div>
  );
}
