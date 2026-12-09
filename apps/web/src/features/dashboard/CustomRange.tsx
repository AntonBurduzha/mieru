// Its own chunk: react-day-picker loads only when the custom range opens (decision 76)
import { useState } from 'react'
import type { DateRange } from 'react-day-picker'

import { Button } from '@/components/ui/button'
import { Calendar } from '@/components/ui/calendar'

import { rangeDays } from './search'

const MAX_DAYS = 366

/** `YYYY-MM-DD` as a local Date, the way the calendar counts days. */
function toDate(day: string): Date {
  const [year = 1970, month = 1, date = 1] = day.split('-').map(Number)
  return new Date(year, month - 1, date)
}

/** A calendar's local Date as `YYYY-MM-DD`. */
function toDay(date: Date): string {
  const pad = (n: number) => String(n).padStart(2, '0')
  return `${String(date.getFullYear())}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}`
}

/**
 * The custom range: a calendar that offers no day after the site's `today`, and Apply, which
 * hands over the range once it holds a day and is at most 366 days long.
 */
export default function CustomRange({
  today,
  from,
  to,
  onApply,
}: {
  /** The site's today, `YYYY-MM-DD`. */
  today: string
  from?: string
  to?: string
  onApply: (from: string, to: string) => void
}) {
  const [range, setRange] = useState<DateRange | undefined>(
    from !== undefined && to !== undefined ? { from: toDate(from), to: toDate(to) } : undefined,
  )
  const last = toDate(today)
  const start = range?.from === undefined ? undefined : toDay(range.from)
  const end = range?.to === undefined ? start : toDay(range.to)
  const days = start === undefined || end === undefined ? 0 : rangeDays(start, end)
  const tooLong = days > MAX_DAYS

  return (
    <div className="flex flex-col gap-3">
      <Calendar
        mode="range"
        selected={range}
        onSelect={setRange}
        resetOnSelect
        disabled={{ after: last }}
        defaultMonth={range?.from ?? last}
        endMonth={last}
        className="p-0"
      />
      <div className="flex items-center justify-between gap-2">
        <p className="text-sm text-muted-foreground" aria-live="polite">
          {tooLong ? 'Pick at most 366 days.' : start === undefined ? 'Pick the first day.' : ''}
        </p>
        <Button
          size="sm"
          disabled={start === undefined || end === undefined || tooLong}
          onClick={() => {
            if (start !== undefined && end !== undefined) onApply(start, end)
          }}
        >
          Apply
        </Button>
      </div>
    </div>
  )
}
