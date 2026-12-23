// zod/mini, not zod: the full one would push the page over its size budget
import * as z from 'zod/mini';

const PERIODS = ['today', 'yesterday', '7d', '30d', 'month', '12mo', 'custom'] as const;
export type Period = (typeof PERIODS)[number];

export const METRICS = [
  'visitors',
  'visits',
  'pageviews',
  'bounce_rate',
  'visit_duration',
] as const;
export type Metric = (typeof METRICS)[number];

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
] as const;
export type FilterParam = (typeof FILTER_PARAMS)[number];

export const SEARCH_DEFAULTS = { period: '30d', metric: 'visitors' } as const;

// The API's limits: a range of 366 days, a filter value of 2,000 characters
export const MAX_RANGE_DAYS = 366;
const MAX_FILTER_LENGTH = 2000;
const DAY_MS = 86_400_000;

function dayOf(value: string | undefined): number | undefined {
  if (value === undefined || !/^\d{4}-\d{2}-\d{2}$/.test(value)) return undefined;
  const time = Date.parse(`${value}T00:00:00Z`);
  // Date.parse rolls February 30 into March; a real day prints back as itself
  if (Number.isNaN(time) || new Date(time).toISOString().slice(0, 10) !== value) return undefined;
  // The API takes only dates that fit ClickHouse's DateTime
  const year = Number(value.slice(0, 4));
  return year >= 1970 && year <= 2105 ? time : undefined;
}

export function rangeDays(from: string, to: string): number {
  const start = dayOf(from);
  const end = dayOf(to);
  if (start === undefined || end === undefined) return Number.NaN;
  return (end - start) / DAY_MS + 1;
}

function isValidRange(from: string | undefined, to: string | undefined): boolean {
  const start = dayOf(from);
  const end = dayOf(to);
  return (
    start !== undefined &&
    end !== undefined &&
    start <= end &&
    (end - start) / DAY_MS < MAX_RANGE_DAYS
  );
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
);

const date = z.catch(z.optional(z.string()), undefined);

// Object.fromEntries types its keys as any string; they are exactly FILTER_PARAMS
const filterFields = Object.fromEntries(
  FILTER_PARAMS.map((param) => [param, filterValue]),
) as Record<FilterParam, typeof filterValue>;

const fields = z.object({
  period: z.catch(z.optional(z.enum(PERIODS)), undefined),
  from: date,
  to: date,
  metric: z.catch(z.optional(z.enum(METRICS)), undefined),
  ...filterFields,
});

export type DashboardSearch = {
  period: Period;
  from?: string;
  to?: string;
  metric: Metric;
} & Partial<Record<FilterParam, string>>;

// A bad value falls back to its default, so an edited or old link never breaks the page
export const dashboardSearch = z.pipe(
  fields,
  z.transform((raw): DashboardSearch => {
    // Every key is written, even as undefined: the router lays this over the URL's raw params
    const custom = raw.period === 'custom' && isValidRange(raw.from, raw.to);
    const search: DashboardSearch = {
      period:
        raw.period === 'custom' && !custom
          ? SEARCH_DEFAULTS.period
          : (raw.period ?? SEARCH_DEFAULTS.period),
      from: custom ? raw.from : undefined,
      to: custom ? raw.to : undefined,
      metric: raw.metric ?? SEARCH_DEFAULTS.metric,
    };
    for (const param of FILTER_PARAMS) search[param] = raw[param];
    return search;
  }),
);

export function toApiFilters(search: DashboardSearch): string | undefined {
  const parts = FILTER_PARAMS.flatMap((param) => {
    const value = search[param];
    return value === undefined ? [] : [`${param}==${value}`];
  });
  return parts.length > 0 ? parts.join(';') : undefined;
}

export interface StatsParams {
  period: Period;
  from?: string;
  to?: string;
  filters?: string;
}

export function statsParams(search: DashboardSearch): StatsParams {
  const params: StatsParams = { period: search.period };
  if (search.period === 'custom' && search.from !== undefined && search.to !== undefined) {
    params.from = search.from;
    params.to = search.to;
  }
  const filters = toApiFilters(search);
  if (filters !== undefined) params.filters = filters;
  return params;
}

export function withFilter(
  search: DashboardSearch,
  property: FilterParam,
  value: string,
): DashboardSearch {
  return { ...search, [property]: value };
}

export function withoutFilter(search: DashboardSearch, property: FilterParam): DashboardSearch {
  const next = { ...search };
  // eslint-disable-next-line @typescript-eslint/no-dynamic-delete -- property is one of FILTER_PARAMS
  delete next[property];
  return next;
}
