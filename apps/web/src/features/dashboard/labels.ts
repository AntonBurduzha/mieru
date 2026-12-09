import {
  formatBucket,
  formatCompact,
  formatDuration,
  formatNumber,
  formatPercent,
} from '@/lib/format'

import type { FilterParam, Metric, Period } from './search'

export const PERIOD_LABELS: Record<Exclude<Period, 'custom'>, string> = {
  today: 'Today',
  yesterday: 'Yesterday',
  '7d': 'Last 7 days',
  '30d': 'Last 30 days',
  month: 'This month',
  '12mo': 'Last 12 months',
}

export const METRIC_LABELS: Record<Metric, string> = {
  visitors: 'Unique visitors',
  visits: 'Visits',
  pageviews: 'Pageviews',
  bounce_rate: 'Bounce rate',
  visit_duration: 'Visit duration',
}

export const FILTER_LABELS: Record<FilterParam, string> = {
  source: 'Source',
  utm_source: 'UTM source',
  utm_medium: 'UTM medium',
  utm_campaign: 'UTM campaign',
  page: 'Page',
  entry_page: 'Entry page',
  exit_page: 'Exit page',
  country: 'Country',
  device: 'Device',
  browser: 'Browser',
  os: 'OS',
}

interface PeriodView {
  period: Period
  from?: string
  to?: string
}

/** A custom range as "Nov 3 – Nov 10". */
function rangeLabel(from: string, to: string): string {
  return from === to ? formatBucket(from) : `${formatBucket(from)} – ${formatBucket(to)}`
}

/** The period as the date picker's button names it. */
export function periodLabel({ period, from, to }: PeriodView): string {
  if (period !== 'custom') return PERIOD_LABELS[period]
  return from !== undefined && to !== undefined ? rangeLabel(from, to) : 'Custom range'
}

/** The period inside a sentence: "in the last 30 days", "today", "from Nov 3 to Nov 10". */
export function periodPhrase({ period, from, to }: PeriodView): string {
  switch (period) {
    case 'today':
      return 'today'
    case 'yesterday':
      return 'yesterday'
    case 'month':
      return 'in this month'
    case 'custom':
      if (from === undefined || to === undefined) return 'in this period'
      return from === to
        ? `on ${formatBucket(from)}`
        : `from ${formatBucket(from)} to ${formatBucket(to)}`
    default:
      return `in the ${PERIOD_LABELS[period].toLowerCase()}`
  }
}

/** A metric's value in a tight space: compact counts, percent, duration. */
export function formatMetricShort(metric: Metric, value: number): string {
  if (metric === 'bounce_rate') return formatPercent(value)
  if (metric === 'visit_duration') return formatDuration(value)
  return formatCompact(value)
}

/** A metric's exact value, for tooltips and the table. */
export function formatMetric(metric: Metric, value: number): string {
  if (metric === 'bounce_rate') return formatPercent(value)
  if (metric === 'visit_duration') return formatDuration(value)
  return formatNumber(value)
}

/** A bucket in full: "Nov 3" for a day, "Nov 3, 03:00" for an hour. */
export function bucketLabel(date: string): string {
  return date.length > 10
    ? `${formatBucket(date.slice(0, 10))}, ${formatBucket(date)}`
    : formatBucket(date)
}
