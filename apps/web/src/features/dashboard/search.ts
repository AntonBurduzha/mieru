// zod/mini: the tree-shakable API (conventions.md section 4)
import * as z from 'zod/mini'

export const PERIODS = ['today', 'yesterday', '7d', '30d', 'month', '12mo', 'custom'] as const
export type Period = (typeof PERIODS)[number]

/** The stat cards, in the API's order; the one in `metric` drives the chart. */
export const METRICS = ['visitors', 'visits', 'pageviews', 'bounce_rate', 'visit_duration'] as const
export type Metric = (typeof METRICS)[number]

/** The eleven filters, one URL param each, in the order the API's `filters` lists them. */
export const FILTER_PARAMS = [
  'source',
  'utm_source',
  'utm_medium',
  'utm_campaign',
  'page',
  'entry_page',
  'exit_page',
  'country',
  'device',
  'browser',
  'os',
] as const
export type FilterParam = (typeof FILTER_PARAMS)[number]

/** The view's defaults, which `stripSearchParams` keeps out of the URL. */
export const SEARCH_DEFAULTS = { period: '30d', metric: 'visitors' } as const

// The API's limits: a custom range is at most 366 days, a filter value at most 2,000 characters,
// and a date fits ClickHouse's DateTime (api.md, "Stats endpoints")
const MAX_RANGE_DAYS = 366
const MAX_FILTER_LENGTH = 2000
const DAY_MS = 86_400_000

/** A real `YYYY-MM-DD` day between 1970 and 2105, as a UTC timestamp; otherwise undefined. */
function dayOf(value: string | undefined): number | undefined {
  if (value === undefined || !/^\d{4}-\d{2}-\d{2}$/.test(value)) return undefined
  const time = Date.parse(`${value}T00:00:00Z`)
  // Date.parse rolls February 30 into March; a real day prints back as itself
  if (Number.isNaN(time) || new Date(time).toISOString().slice(0, 10) !== value) return undefined
  const year = Number(value.slice(0, 4))
  return year >= 1970 && year <= 2105 ? time : undefined
}

/** Days in the range from `from` to `to`, both counted. */
export function rangeDays(from: string, to: string): number {
  const start = dayOf(from)
  const end = dayOf(to)
  if (start === undefined || end === undefined) return Number.NaN
  return (end - start) / DAY_MS + 1
}

function isValidRange(from: string | undefined, to: string | undefined): boolean {
  const start = dayOf(from)
  const end = dayOf(to)
  return (
    start !== undefined &&
    end !== undefined &&
    start <= end &&
    (end - start) / DAY_MS < MAX_RANGE_DAYS
  )
}

// The router reads `?utm_campaign=2024` as the number 2024; a filter value is text
const filterValue = z.catch(
  z.optional(
    z.pipe(
      z.transform((value: unknown) => (typeof value === 'number' ? String(value) : value)),
      // The API's `filters` splits on ";" and has no escape, so such a value can't be sent
      z.string().check(
        z.maxLength(MAX_FILTER_LENGTH),
        z.refine((value) => !value.includes(';')),
      ),
    ),
  ),
  undefined,
)

const date = z.catch(z.optional(z.string()), undefined)

const fields = z.object({
  period: z.catch(z.optional(z.enum(PERIODS)), undefined),
  from: date,
  to: date,
  metric: z.catch(z.optional(z.enum(METRICS)), undefined),
  source: filterValue,
  utm_source: filterValue,
  utm_medium: filterValue,
  utm_campaign: filterValue,
  page: filterValue,
  entry_page: filterValue,
  exit_page: filterValue,
  country: filterValue,
  device: filterValue,
  browser: filterValue,
  os: filterValue,
})

export type DashboardSearch = {
  period: Period
  from?: string
  to?: string
  metric: Metric
} & Partial<Record<FilterParam, string>>

/**
 * The search params of `/sites/$siteId`. A bad value falls back to its default, so an edited
 * or old link never breaks the page. `from` and `to` come only with a custom range, and a
 * broken range (a date missing, `from` after `to`, over 366 days) is the last 30 days.
 */
export const dashboardSearch = z.pipe(
  fields,
  z.transform((raw): DashboardSearch => {
    // Every key is written, a dropped one as undefined: the router lays this search over the
    // URL's raw params, so a key left out would bring the raw value back
    const custom = raw.period === 'custom' && isValidRange(raw.from, raw.to)
    const search: DashboardSearch = {
      period:
        raw.period === 'custom' && !custom
          ? SEARCH_DEFAULTS.period
          : (raw.period ?? SEARCH_DEFAULTS.period),
      from: custom ? raw.from : undefined,
      to: custom ? raw.to : undefined,
      metric: raw.metric ?? SEARCH_DEFAULTS.metric,
    }
    for (const param of FILTER_PARAMS) search[param] = raw[param]
    return search
  }),
)

/** The API's `filters` (`source==Google;country==DE`), in FILTER_PARAMS order; none without filters. */
export function toApiFilters(search: DashboardSearch): string | undefined {
  const parts = FILTER_PARAMS.flatMap((param) => {
    const value = search[param]
    return value === undefined ? [] : [`${param}==${value}`]
  })
  return parts.length > 0 ? parts.join(';') : undefined
}

/** The parameters every stats request of the view shares. The chart metric is not one of them. */
export interface StatsParams {
  period: Period
  from?: string
  to?: string
  filters?: string
}

export function statsParams(search: DashboardSearch): StatsParams {
  const params: StatsParams = { period: search.period }
  if (search.period === 'custom' && search.from !== undefined && search.to !== undefined) {
    params.from = search.from
    params.to = search.to
  }
  const filters = toApiFilters(search)
  if (filters !== undefined) params.filters = filters
  return params
}

/** The view with `property` filtered to `value` (replacing any value it had). */
export function withFilter(
  search: DashboardSearch,
  property: FilterParam,
  value: string,
): DashboardSearch {
  return { ...search, [property]: value }
}

/** The view without the filter on `property`. */
export function withoutFilter(search: DashboardSearch, property: FilterParam): DashboardSearch {
  const next = { ...search }
  // eslint-disable-next-line @typescript-eslint/no-dynamic-delete -- property is one of FILTER_PARAMS
  delete next[property]
  return next
}
