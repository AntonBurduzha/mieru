// Every number the app shows goes through Intl, in the browser's locale (frontend.md section 8)

const compact = new Intl.NumberFormat(undefined, { notation: 'compact', maximumFractionDigits: 1 })
const exact = new Intl.NumberFormat(undefined)

/** 12345 as "12.3K": for tight spaces; show formatNumber's exact value in a tooltip. */
export function formatCompact(value: number): string {
  return compact.format(value)
}

/** 12345 as "12,345". */
export function formatNumber(value: number): string {
  return exact.format(value)
}

const percent = new Intl.NumberFormat(undefined, { style: 'percent', maximumFractionDigits: 0 })

/** An integer percent from the API (bounce rate 41) as "41%". */
export function formatPercent(value: number): string {
  return percent.format(value / 100)
}

/** Whole seconds as "2m 31s", "45s" or "1h 2m": the two largest units that apply. */
export function formatDuration(seconds: number): string {
  const total = Math.max(0, Math.round(seconds))
  const hours = Math.floor(total / 3600)
  const minutes = Math.floor((total % 3600) / 60)
  const rest = total % 60
  if (hours > 0) return `${String(hours)}h ${String(minutes)}m`
  if (minutes > 0) return `${String(minutes)}m ${String(rest)}s`
  return `${String(rest)}s`
}

// A day label is a calendar date, not a moment: formatted in UTC, it can't move a day
const dayLabel = new Intl.DateTimeFormat(undefined, {
  day: 'numeric',
  month: 'short',
  timeZone: 'UTC',
})

/**
 * A timeseries bucket's label. A day (`2026-11-01`) is its day and month; an hour
 * (`2026-10-25T03:00:00+03:00`) is its local start, `03:00`, cut from the string the API
 * already wrote in the site's timezone, so the browser's zone never moves it.
 */
export function formatBucket(date: string): string {
  if (date.length > 10) return date.slice(11, 16)
  return dayLabel.format(new Date(`${date}T00:00:00Z`))
}

const regions = new Intl.DisplayNames(undefined, { type: 'region', fallback: 'code' })

/** A country's name from its ISO code ("DE" as "Germany"); `ZZ`, an unknown country, as "Unknown". */
export function countryName(code: string): string {
  if (code === 'ZZ') return 'Unknown'
  try {
    return regions.of(code) ?? code
  } catch {
    // Not a well-formed region code: show it as it came
    return code
  }
}

// The regional indicator for A; the one for each next letter follows it
const REGIONAL_A = 0x1f1e6

/**
 * A country's flag from its ISO code: the pair of regional-indicator symbols ("NL" as the Dutch flag).
 * `ZZ`, an unknown country, and anything that isn't two uppercase letters have none: `''`.
 */
export function flagEmoji(code: string): string {
  if (code === 'ZZ' || !/^[A-Z]{2}$/.test(code)) return ''
  return String.fromCodePoint(
    ...Array.from(code, (letter) => REGIONAL_A + letter.charCodeAt(0) - 'A'.charCodeAt(0)),
  )
}

/** Today's date, `YYYY-MM-DD`, in `timezone` (a site's), never in the browser's zone. */
export function todayIn(timezone: string): string {
  const parts = new Intl.DateTimeFormat('en-US', {
    timeZone: timezone,
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
  }).formatToParts(new Date())
  const part = (type: Intl.DateTimeFormatPartTypes) =>
    parts.find((p) => p.type === type)?.value ?? ''
  return `${part('year')}-${part('month')}-${part('day')}`
}
