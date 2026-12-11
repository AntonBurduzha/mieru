import { screen, waitFor, within } from '@testing-library/react'
import type { UserEvent } from '@testing-library/user-event'
import { expect } from 'vitest'

import type { AppRouter } from '@/router'

import {
  aggregateHandler,
  type BreakdownAnswer,
  breakdownHandler,
  type BreakdownItem,
  type BreakdownProperty,
  type DashboardMetric,
  makeMe,
  makePoint,
  makeSite,
  makeTotals,
  meHandler,
  realtimeHandler,
  type Site,
  sitesHandlers,
  type StatsAnswer,
  type StatsRequest,
  timeseriesHandler,
  type TimeseriesPoint,
  type Totals,
  type VerifyAnswer,
  verifyHandler,
} from './handlers'
import { renderApp } from './render'
import { server } from './server'

export const ALPHA = makeSite({ id: 1, domain: 'alpha.example' })

/** Three days of the default view, with a different number for each metric. */
export const DAY_POINTS: TimeseriesPoint[] = [
  makePoint('2026-11-14', { visitors: 12, visits: 15, pageviews: 40, bounce_rate: 33 }),
  makePoint('2026-11-15', { visitors: 7, visits: 9, pageviews: 21, bounce_rate: 50 }),
  makePoint('2026-11-16', { visitors: 30, visits: 31, pageviews: 88, bounce_rate: 25 }),
]

/** The current visitors realtime answers with by default. */
export const REALTIME_VISITORS = 7

/**
 * Each property's rows the breakdown answers with by default, most first: under 10 each, so
 * no "Show more". No count or value is one another dashboard test looks for on the page.
 */
export const BREAKDOWN_ROWS: Record<BreakdownProperty, BreakdownItem[]> = {
  source: [
    { value: 'Google', count: 430 },
    { value: 'Direct', count: 210 },
    { value: 'news.example', count: 95 },
  ],
  utm_source: [{ value: 'newsletter', count: 64 }],
  utm_medium: [{ value: 'email', count: 63 }],
  utm_campaign: [{ value: 'launch', count: 62 }],
  page: [
    { value: '/', count: 520 },
    { value: '/pricing', count: 260 },
    { value: '/blog/hello', count: 120 },
  ],
  entry_page: [
    { value: '/', count: 480 },
    { value: '/pricing', count: 150 },
  ],
  exit_page: [
    { value: '/pricing', count: 310 },
    { value: '/', count: 205 },
  ],
  country: [
    { value: 'NL', count: 330 },
    { value: 'DE', count: 220 },
    { value: 'ZZ', count: 11 },
  ],
  device: [
    { value: 'Desktop', count: 610 },
    { value: 'Mobile', count: 230 },
    { value: 'Tablet', count: 5 },
  ],
  browser: [
    { value: 'Chrome', count: 500 },
    { value: 'Firefox', count: 240 },
    { value: 'Safari', count: 105 },
  ],
  os: [
    { value: 'Windows', count: 350 },
    { value: 'macOS', count: 280 },
    { value: 'Android', count: 215 },
  ],
}

/**
 * The dashboard at `path` (`/sites/1?period=7d`), for a logged-in member of `sites`, with the
 * stats endpoints answering `totals`, `points`, `realtime` and `breakdown` (or an error, as
 * `internalError`), and the install check answering `installed` (true by default: the site has
 * events). `aggregates`, `timeseries`, `realtimes` and `breakdowns` record every stats request,
 * so a test can read the parameters the app sent; `verifies` records the site id of each check.
 */
export function renderDashboard(
  path: string,
  {
    sites = [ALPHA],
    totals = makeTotals(),
    points = DAY_POINTS,
    realtime = REALTIME_VISITORS,
    breakdown = (property) => BREAKDOWN_ROWS[property],
    installed = true,
  }: {
    sites?: Site[]
    totals?: StatsAnswer<Totals>
    points?: StatsAnswer<TimeseriesPoint[]>
    realtime?: StatsAnswer<number>
    breakdown?: BreakdownAnswer
    installed?: VerifyAnswer
  } = {},
) {
  const aggregates: StatsRequest[] = []
  const timeseries: StatsRequest[] = []
  const realtimes: StatsRequest[] = []
  const breakdowns: StatsRequest[] = []
  const verifies: number[] = []
  server.use(
    meHandler(makeMe()),
    ...sitesHandlers(sites),
    aggregateHandler(totals, aggregates),
    timeseriesHandler(points, timeseries),
    realtimeHandler(realtime, realtimes),
    breakdownHandler(breakdown, breakdowns),
    verifyHandler(installed, verifies),
  )
  return { ...renderApp(path), aggregates, timeseries, realtimes, breakdowns, verifies }
}

/** The search params of the URL the app is on, as the address bar shows them. */
export function searchOf(router: AppRouter): URLSearchParams {
  return new URLSearchParams(router.state.location.searchStr)
}

/** The query string of the last stats request recorded. */
export function lastQuery(requests: StatsRequest[]): URLSearchParams {
  const last = requests.at(-1)
  if (!last) throw new Error('no stats request was made')
  return last.query
}

// "Visits" must not match "Visit duration" or "Unique visitors"
const CARD_NAMES: Record<DashboardMetric, RegExp> = {
  visitors: /Unique visitors/,
  visits: /\bVisits\b/,
  pageviews: /Pageviews/,
  bounce_rate: /Bounce rate/,
  visit_duration: /Visit duration/,
}

/** A stat card: a button named by its label (and its value). */
export function findCard(metric: DashboardMetric): Promise<HTMLElement> {
  return screen.findByRole('button', { name: CARD_NAMES[metric] })
}

/** The rows of a table that hold data, not column headers. */
export function bodyRows(table: HTMLElement): HTMLElement[] {
  return within(table)
    .getAllByRole('row')
    .filter((row) => within(row).queryAllByRole('columnheader').length === 0)
}

/** The text of each cell of a row, header cells included, trimmed. */
export function cellTexts(row: HTMLElement): string[] {
  return Array.from(row.querySelectorAll('th, td'), (cell) => cell.textContent.trim())
}

/** The text of each data row's last cell: the chart metric's values, oldest first. */
export function lastCells(table: HTMLElement): string[] {
  return bodyRows(table).map((row) => cellTexts(row).at(-1) ?? '')
}

/** Clicks "Show as table" and returns the table it shows. */
export async function showTable(user: UserEvent): Promise<HTMLElement> {
  await user.click(await screen.findByRole('button', { name: 'Show as table' }))
  return screen.findByRole('table')
}

// The picker's presets may be menu items, radio menu items or listbox options
const OPTION_ROLES = ['menuitemradio', 'menuitem', 'option'] as const

/** The one open menu entry or listbox option named `name`. */
export function findOption(name: string | RegExp): Promise<HTMLElement> {
  return waitFor(() => {
    const found = OPTION_ROLES.flatMap((role) => screen.queryAllByRole(role, { name }))
    expect(found).toHaveLength(1)
    return found[0] as HTMLElement
  })
}

/** Opens the date picker, whose button shows the current period, and picks `preset`. */
export async function choosePreset(
  user: UserEvent,
  current: string | RegExp,
  preset: string,
): Promise<void> {
  await user.click(await screen.findByRole('button', { name: current }))
  await user.click(await findOption(preset))
}
