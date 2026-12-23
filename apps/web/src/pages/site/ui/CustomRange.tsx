// Its own chunk: react-day-picker loads only when the custom range opens
import { useState } from 'react';
import type { DateRange } from 'react-day-picker';

import { Button } from '@/shared/ui/button';
import { Calendar } from '@/shared/ui/calendar';

import { MAX_RANGE_DAYS, rangeDays } from '../model/search';

// Local time, not UTC: the calendar counts days in local time
function toDate(day: string): Date {
  const [year = 1970, month = 1, date = 1] = day.split('-').map(Number);
  return new Date(year, month - 1, date);
}

function toDay(date: Date): string {
  const pad = (n: number) => String(n).padStart(2, '0');
  return `${String(date.getFullYear())}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}`;
}

export default function CustomRange({
  today,
  from,
  to,
  onApply,
}: {
  today: string;
  from?: string;
  to?: string;
  onApply: (from: string, to: string) => void;
}) {
  const [range, setRange] = useState<DateRange | undefined>(
    from !== undefined && to !== undefined ? { from: toDate(from), to: toDate(to) } : undefined,
  );
  const last = toDate(today);
  const start = range?.from === undefined ? undefined : toDay(range.from);
  const end = range?.to === undefined ? start : toDay(range.to);
  const days = start === undefined || end === undefined ? 0 : rangeDays(start, end);
  const tooLong = days > MAX_RANGE_DAYS;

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
          {tooLong
            ? `Pick at most ${String(MAX_RANGE_DAYS)} days.`
            : start === undefined
              ? 'Pick the first day.'
              : ''}
        </p>
        <Button
          size="sm"
          disabled={start === undefined || end === undefined || tooLong}
          onClick={() => {
            if (start !== undefined && end !== undefined) onApply(start, end);
          }}
        >
          Apply
        </Button>
      </div>
    </div>
  );
}
