import { screen, waitFor, within } from '@testing-library/react'
import type { UserEvent } from '@testing-library/user-event'
import { expect } from 'vitest'

import type { AppRouter } from '@/router'

import {
  aggregateHandler,
  type DashboardMetric,
  makeMe,
  makePoint,
  makeSite,
  makeTotals,
  meHandler,
  type Site,
  sitesHandlers,
  type StatsAnswer,
  type StatsRequest,
  timeseriesHandler,
  type TimeseriesPoint,
  type Totals,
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

/**
 * The dashboard at `path` (`/sites/1?period=7d`), for a logged-in member of `sites`, with the
 * stats endpoints answering `totals` and `points` (or an error, as `internalError`). `aggregates` and `timeseries` record every
 * stats request, so a test can read the parameters the app sent.
 */
export function renderDashboard(
  path: string,
  {
    sites = [ALPHA],
    totals = makeTotals(),
    points = DAY_POINTS,
  }: {
    sites?: Site[]
    totals?: StatsAnswer<Totals>
    points?: StatsAnswer<TimeseriesPoint[]>
  } = {},
) {
  const aggregates: StatsRequest[] = []
  const timeseries: StatsRequest[] = []
  server.use(
    meHandler(makeMe()),
    ...sitesHandlers(sites),
    aggregateHandler(totals, aggregates),
    timeseriesHandler(points, timeseries),
  )
  return { ...renderApp(path), aggregates, timeseries }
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
