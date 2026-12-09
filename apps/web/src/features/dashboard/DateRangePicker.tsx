import { CalendarIcon, ChevronDownIcon } from 'lucide-react'
import { lazy, Suspense, useRef, useState } from 'react'

import { Button } from '@/components/ui/button'
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuRadioGroup,
  DropdownMenuRadioItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu'
import { Popover, PopoverAnchor, PopoverContent } from '@/components/ui/popover'
import { Skeleton } from '@/components/ui/skeleton'
import { todayIn } from '@/lib/format'

import { PERIOD_LABELS, periodLabel } from './labels'
import type { Period } from './search'

const CustomRange = lazy(() => import('./CustomRange'))

const PRESETS = Object.keys(PERIOD_LABELS) as Exclude<Period, 'custom'>[]

export interface PeriodChoice {
  period: Period
  from?: string
  to?: string
}

/**
 * The period: a menu of presets, and "Custom range…", which opens a calendar in a popover.
 * The calendar's code loads only then. Its last day is the site's today, from `timezone`.
 */
export function DateRangePicker({
  value,
  timezone,
  onChange,
}: {
  value: PeriodChoice
  timezone: string
  onChange: (choice: PeriodChoice) => void
}) {
  const [customOpen, setCustomOpen] = useState(false)
  // Choosing "Custom range…" closes the menu and opens the popover: the menu must not then
  // take the focus back to its button
  const openingCustom = useRef(false)
  // The popover has an anchor, not a trigger, so Radix doesn't know where focus goes back to
  const button = useRef<HTMLButtonElement>(null)

  return (
    <Popover open={customOpen} onOpenChange={setCustomOpen}>
      <DropdownMenu>
        <PopoverAnchor asChild>
          <DropdownMenuTrigger asChild>
            <Button ref={button} variant="outline" className="min-w-0">
              <CalendarIcon aria-hidden />
              <span className="truncate">{periodLabel(value)}</span>
              <ChevronDownIcon aria-hidden className="text-muted-foreground" />
            </Button>
          </DropdownMenuTrigger>
        </PopoverAnchor>
        <DropdownMenuContent
          align="end"
          className="min-w-48"
          onCloseAutoFocus={(event) => {
            if (openingCustom.current) {
              openingCustom.current = false
              event.preventDefault()
            }
          }}
        >
          <DropdownMenuRadioGroup
            value={value.period}
            onValueChange={(period) => {
              onChange({ period: period as Period })
            }}
          >
            {PRESETS.map((period) => (
              <DropdownMenuRadioItem key={period} value={period}>
                {PERIOD_LABELS[period]}
              </DropdownMenuRadioItem>
            ))}
          </DropdownMenuRadioGroup>
          <DropdownMenuSeparator />
          <DropdownMenuItem
            onSelect={() => {
              openingCustom.current = true
              setCustomOpen(true)
            }}
          >
            Custom range…
          </DropdownMenuItem>
        </DropdownMenuContent>
      </DropdownMenu>
      <PopoverContent
        align="end"
        className="w-auto"
        aria-label="Custom range"
        onCloseAutoFocus={(event) => {
          event.preventDefault()
          button.current?.focus()
        }}
      >
        {customOpen && (
          <Suspense fallback={<Skeleton className="h-80 w-64" />}>
            <CustomRange
              today={todayIn(timezone)}
              from={value.period === 'custom' ? value.from : undefined}
              to={value.period === 'custom' ? value.to : undefined}
              onApply={(from, to) => {
                setCustomOpen(false)
                onChange({ period: 'custom', from, to })
              }}
            />
          </Suspense>
        )}
      </PopoverContent>
    </Popover>
  )
}
