import { screen, waitFor, within } from '@testing-library/react';
import type { UserEvent } from '@testing-library/user-event';
import { expect } from 'vitest';

import type { AppRouter } from '@/app/router';

import {
  aggregateHandler,
  type BreakdownAnswer,
  breakdownHandler,
  type BreakdownItem,
  type BreakdownProperty,
  type Changes,
  type Comparison,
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
  type TimeseriesAnswer,
  type TimeseriesPoint,
  type Totals,
  type VerifyAnswer,
  verifyHandler,
} from './handlers';
import { renderApp } from './render';
import { server } from './server';

const ALPHA = makeSite({ id: 1, domain: 'alpha.example' });

export const DAY_POINTS: TimeseriesPoint[] = [
  makePoint('2026-11-14', {
    visitors: 12,
    visits: 15,
    pageviews: 40,
    bounce_rate: 33,
    visit_duration: 95,
  }),
  makePoint('2026-11-15', {
    visitors: 7,
    visits: 9,
    pageviews: 21,
    bounce_rate: 50,
    visit_duration: 40,
  }),
  makePoint('2026-11-16', {
    visitors: 30,
    visits: 31,
    pageviews: 88,
    bounce_rate: 25,
    visit_duration: 130,
  }),
];

const REALTIME_VISITORS = 7;

// Under 10 rows each, so no "Show more"; no count or value is one another test looks for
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
};

export function renderDashboard(
  path: string,
  {
    sites = [ALPHA],
    totals = makeTotals(),
    points = DAY_POINTS,
    realtime = REALTIME_VISITORS,
    breakdown = (property) => BREAKDOWN_ROWS[property],
    installed = true,
    changes = {},
    comparison = [],
  }: {
    sites?: Site[];
    totals?: StatsAnswer<Totals>;
    points?: TimeseriesAnswer;
    realtime?: StatsAnswer<number>;
    breakdown?: BreakdownAnswer;
    installed?: VerifyAnswer;
    /** The cards' changes the aggregate answers with `compare=previous_period`. */
    changes?: Changes;
    /** The previous period's buckets the timeseries answers with `compare=previous_period`. */
    comparison?: Comparison;
  } = {},
) {
  const aggregates: StatsRequest[] = [];
  const timeseries: StatsRequest[] = [];
  const realtimes: StatsRequest[] = [];
  const breakdowns: StatsRequest[] = [];
  const verifies: number[] = [];
  server.use(
    meHandler(makeMe()),
    ...sitesHandlers(sites),
    aggregateHandler(totals, aggregates, changes),
    timeseriesHandler(points, timeseries, comparison),
    realtimeHandler(realtime, realtimes),
    breakdownHandler(breakdown, breakdowns),
    verifyHandler(installed, verifies),
  );
  return { ...renderApp(path), aggregates, timeseries, realtimes, breakdowns, verifies };
}

export function searchOf(router: AppRouter): URLSearchParams {
  return new URLSearchParams(router.state.location.searchStr);
}

export function lastQuery(requests: StatsRequest[]): URLSearchParams {
  const last = requests.at(-1);
  if (!last) throw new Error('no stats request was made');
  return last.query;
}

// "Visits" must not match "Visit duration" or "Unique visitors"
const CARD_NAMES: Record<DashboardMetric, RegExp> = {
  visitors: /Unique visitors/,
  visits: /\bVisits\b/,
  pageviews: /Pageviews/,
  bounce_rate: /Bounce rate/,
  visit_duration: /Visit duration/,
};

export function findCard(metric: DashboardMetric): Promise<HTMLElement> {
  return screen.findByRole('button', { name: CARD_NAMES[metric] });
}

/** The visitors card shows the default totals: the dashboard has loaded. */
export async function cardsLoaded(): Promise<void> {
  await within(await findCard('visitors')).findByText('845');
}

export function findPanel(name: string): Promise<HTMLElement> {
  return screen.findByRole('region', { name });
}

/** The rows of a breakdown panel or dialog, each a button that adds its filter. */
export function rowButtons(container: HTMLElement): HTMLElement[] {
  return within(container).queryAllByRole('button', { name: /^Add filter: / });
}

export function bodyRows(table: HTMLElement): HTMLElement[] {
  return within(table)
    .getAllByRole('row')
    .filter((row) => within(row).queryAllByRole('columnheader').length === 0);
}

export function cellTexts(row: HTMLElement): string[] {
  return Array.from(row.querySelectorAll('th, td'), (cell) => cell.textContent.trim());
}

export function lastCells(table: HTMLElement): string[] {
  return bodyRows(table).map((row) => cellTexts(row).at(-1) ?? '');
}

/** The text of the column headed `name`, one cell per data row. */
export function columnCells(table: HTMLElement, name: string): string[] {
  const headers = within(table)
    .getAllByRole('columnheader')
    .map((header) => header.textContent.trim());
  const index = headers.indexOf(name);
  if (index === -1) throw new Error(`the table has no "${name}" column`);
  return bodyRows(table).map((row) => cellTexts(row)[index] ?? '');
}

/** `count` day buckets from `first`, each with the visitors, visits and pageviews `value(i)` gives. */
export function dayPoints(
  first: string,
  count: number,
  value: (index: number) => number = (index) => index + 1,
): TimeseriesPoint[] {
  return Array.from({ length: count }, (_, index) => {
    const date = new Date(Date.parse(`${first}T00:00:00Z`) + index * 86_400_000);
    const n = value(index);
    return makePoint(date.toISOString().slice(0, 10), {
      visitors: n,
      visits: n + 1,
      pageviews: n + 2,
    });
  });
}

export async function showTable(user: UserEvent): Promise<HTMLElement> {
  await user.click(await screen.findByRole('button', { name: 'Show as table' }));
  return screen.findByRole('table');
}

// The picker's presets may be menu items, radio menu items or listbox options
const OPTION_ROLES = ['menuitemradio', 'menuitem', 'option'] as const;

export function findOption(name: string | RegExp): Promise<HTMLElement> {
  return waitFor(() => {
    const found = OPTION_ROLES.flatMap((role) => screen.queryAllByRole(role, { name }));
    expect(found).toHaveLength(1);
    return found[0] as HTMLElement;
  });
}

export async function choosePreset(
  user: UserEvent,
  current: string | RegExp,
  preset: string,
): Promise<void> {
  await user.click(await screen.findByRole('button', { name: current }));
  await user.click(await findOption(preset));
}
