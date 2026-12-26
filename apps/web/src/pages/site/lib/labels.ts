import {
  countryName,
  formatBucket,
  formatCompact,
  formatDuration,
  formatNumber,
  formatPercent,
} from '@/shared/lib/format';

import type { DashboardSearch, FilterParam, Metric, Period } from '../model/search';

export const PERIOD_LABELS: Record<Exclude<Period, 'custom'>, string> = {
  today: 'Today',
  yesterday: 'Yesterday',
  '7d': 'Last 7 days',
  '30d': 'Last 30 days',
  month: 'This month',
  '12mo': 'Last 12 months',
};

export const METRIC_LABELS: Record<Metric, string> = {
  visitors: 'Unique visitors',
  visits: 'Visits',
  pageviews: 'Pageviews',
  bounce_rate: 'Bounce rate',
  visit_duration: 'Visit duration',
};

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
};

export type PeriodView = Pick<DashboardSearch, 'period' | 'from' | 'to'>;

const DEVICE_NAMES: Partial<Record<string, string>> = {
  desktop: 'Desktop',
  mobile: 'Mobile',
  tablet: 'Tablet',
};

export function displayValue(property: FilterParam, value: string): string {
  if (property === 'country') return countryName(value);
  if (property === 'device' && Object.hasOwn(DEVICE_NAMES, value)) {
    return DEVICE_NAMES[value] ?? value;
  }
  return value;
}

export function filterLabel(property: FilterParam, value: string): string {
  return `${FILTER_LABELS[property]} is ${displayValue(property, value)}`;
}

function rangeLabel(from: string, to: string): string {
  return from === to ? formatBucket(from) : `${formatBucket(from)} – ${formatBucket(to)}`;
}

export function periodLabel({ period, from, to }: PeriodView): string {
  if (period !== 'custom') return PERIOD_LABELS[period];
  return from !== undefined && to !== undefined ? rangeLabel(from, to) : 'Custom range';
}

export function periodPhrase({ period, from, to }: PeriodView): string {
  switch (period) {
    case 'today':
      return 'today';
    case 'yesterday':
      return 'yesterday';
    case 'month':
      return 'in this month';
    case 'custom':
      if (from === undefined || to === undefined) return 'in this period';
      return from === to
        ? `on ${formatBucket(from)}`
        : `from ${formatBucket(from)} to ${formatBucket(to)}`;
    default:
      return `in the ${PERIOD_LABELS[period].toLowerCase()}`;
  }
}

// What the chart's previous period is called: `days` is how many days the comparison holds
export function comparisonPhrase({ period, from, to }: PeriodView, days: number): string {
  if (period === 'today') return 'yesterday';
  if (period === 'yesterday' || (period === 'custom' && from !== undefined && from === to)) {
    return 'the day before';
  }
  return days === 1 ? 'the day before' : `the previous ${String(days)} days`;
}

// `compact` writes counts as 1.2K, for an axis tick or a card's big number
export function formatMetric(metric: Metric, value: number, { compact = false } = {}): string {
  if (metric === 'bounce_rate') return formatPercent(value);
  if (metric === 'visit_duration') return formatDuration(value);
  return compact ? formatCompact(value) : formatNumber(value);
}

export function bucketLabel(date: string): string {
  return date.length > 10
    ? `${formatBucket(date.slice(0, 10))}, ${formatBucket(date)}`
    : formatBucket(date);
}
