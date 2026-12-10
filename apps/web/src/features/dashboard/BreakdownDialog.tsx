import { useInfiniteQuery } from '@tanstack/react-query'
import { type ReactNode, useRef } from 'react'

import { Button } from '@/components/ui/button'
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
  DialogTrigger,
} from '@/components/ui/dialog'

import type { PanelTab } from './panels'
import { type BreakdownItem, breakdownPagesQuery } from './queries'
import type { FilterParam, StatsParams } from './search'
import { StatsProblem } from './StatsProblem'
import { useStatsProblem } from './useStatsProblem'

/** Renders a list of rows; the panel passes its own, so both look the same. */
export type RenderRows = (
  items: BreakdownItem[] | undefined,
  onFilter: (property: FilterParam, value: string) => void,
) => ReactNode

/**
 * "Show more" and the dialog it opens: the tab's every value, 100 a page, with "Load more"
 * while the API has a next page. A row adds its filter and closes the dialog; focus then goes
 * to `focusAfterFilter`'s target, since "Show more" can vanish under the filter. Escape and the
 * close button give focus back to "Show more" (Radix's default).
 */
export function BreakdownDialog({
  siteId,
  params,
  tab,
  open,
  onOpenChange,
  showMore,
  onFilter,
  focusAfterFilter,
  renderRows,
}: {
  siteId: number
  params: StatsParams
  tab: PanelTab
  open: boolean
  onOpenChange: (open: boolean) => void
  /** Whether the panel's first page has a next one */
  showMore: boolean
  onFilter: (property: FilterParam, value: string) => void
  focusAfterFilter: () => void
  renderRows: RenderRows
}) {
  // Set by a row click, read when the dialog hands focus back
  const filtered = useRef(false)

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      {showMore && (
        <DialogTrigger asChild>
          <Button variant="ghost" size="sm" className="self-end">
            Show more
          </Button>
        </DialogTrigger>
      )}
      <DialogContent
        aria-describedby={undefined}
        className="flex max-h-[85vh] flex-col gap-4 sm:max-w-lg"
        onCloseAutoFocus={(event) => {
          if (!filtered.current) return
          filtered.current = false
          event.preventDefault()
          focusAfterFilter()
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
          renderRows={renderRows}
          onFilter={(property, value) => {
            filtered.current = true
            onOpenChange(false)
            onFilter(property, value)
          }}
        />
      </DialogContent>
    </Dialog>
  )
}

/**
 * The dialog's rows, fetched while it is open: a closing dialog asks for nothing more, and
 * keeps its rows while the filter it set changes the view.
 */
function DialogRows({
  siteId,
  params,
  tab,
  open,
  renderRows,
  onFilter,
}: {
  siteId: number
  params: StatsParams
  tab: PanelTab
  open: boolean
  renderRows: RenderRows
  onFilter: (property: FilterParam, value: string) => void
}) {
  const query = useInfiniteQuery({
    ...breakdownPagesQuery(siteId, params, tab.property),
    enabled: open,
  })
  const problem = useStatsProblem(query)
  const items = query.data?.pages.flatMap(({ rows }) => rows)

  if (problem !== null) {
    return <StatsProblem query={query} problem={problem} what={tab.noun} className="h-40" />
  }
  return (
    <div className="-mx-1 flex min-h-0 flex-col gap-3 overflow-y-auto px-1">
      {renderRows(items, onFilter)}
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
  )
}
