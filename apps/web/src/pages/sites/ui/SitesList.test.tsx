import { screen, within } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';

import { formatCompact, formatNumber } from '@/shared/lib/format';
import {
  makeMe,
  makeSite,
  meHandler,
  type SiteStats,
  siteStatsHandlers,
  sitesHandlers,
  type StatsRequest,
  verifyHandler,
  visitorsHandler,
} from '@/test/handlers';
import { renderApp } from '@/test/render';
import { server } from '@/test/server';
import { useLiveFakeTime } from '@/test/time';

const ALPHA = makeSite({ id: 1, domain: 'alpha.example' });
const BETA = makeSite({ id: 2, domain: 'beta.example' });

async function rowOf(domain: string): Promise<HTMLElement> {
  const link = await screen.findByRole('link', { name: new RegExp(domain.replace('.', '\\.')) });
  const row = link.closest('li, tr');
  if (!(row instanceof HTMLElement)) throw new Error(`no list item or table row holds ${domain}`);
  return row;
}

describe('the sites list', () => {
  it('shows each domain, linked to its dashboard, with its visitors in the last 30 days', async () => {
    server.use(
      meHandler(makeMe()),
      ...sitesHandlers([ALPHA, BETA]),
      visitorsHandler({ 1: 845, 2: 7 }),
    );

    renderApp('/sites');

    const alpha = await rowOf('alpha.example');
    const beta = await rowOf('beta.example');
    expect(within(alpha).getByRole('link', { name: /alpha\.example/ })).toHaveAttribute(
      'href',
      '/sites/1',
    );
    expect(within(beta).getByRole('link', { name: /beta\.example/ })).toHaveAttribute(
      'href',
      '/sites/2',
    );
    expect(await within(alpha).findByText(/\b845\b/)).toBeInTheDocument();
    expect(await within(beta).findByText(/\b7\b/)).toBeInTheDocument();
  });

  it('says "No sites yet" when there are none', async () => {
    server.use(meHandler(makeMe()), ...sitesHandlers([]));

    renderApp('/sites');

    expect(await screen.findByText('No sites yet')).toBeInTheDocument();
    expect(screen.queryByRole('link', { name: /\.example/ })).not.toBeInTheDocument();
  });

  it('opens /sites/new from "Add a site" in the header', async () => {
    server.use(meHandler(makeMe()), ...sitesHandlers([ALPHA]), visitorsHandler({ 1: 845 }));

    const { user, router } = renderApp('/sites');

    // With sites listed there is no empty state: the one link is the header's
    const links = await screen.findAllByRole('link', { name: 'Add a site' });
    expect(links).toHaveLength(1);
    await user.click(links[0] as HTMLElement);

    expect(
      await screen.findByRole('heading', { level: 1, name: 'Add a site' }),
    ).toBeInTheDocument();
    expect(router.state.location.pathname).toBe('/sites/new');
    expect(document.title).toBe('Add a site · Mieru');
  });

  it('links "Add a site" in the empty state to /sites/new', async () => {
    server.use(meHandler(makeMe()), ...sitesHandlers([]));

    const { user, router } = renderApp('/sites');

    const emptyState = (await screen.findByText('No sites yet')).parentElement;
    if (!emptyState) throw new Error('"No sites yet" has no container');
    const link = within(emptyState).getByRole('link', { name: 'Add a site' });
    expect(link).toHaveAttribute('href', '/sites/new');
    expect(screen.getAllByRole('link', { name: 'Add a site' })).toHaveLength(2);

    await user.click(link);

    expect(
      await screen.findByRole('heading', { level: 1, name: 'Add a site' }),
    ).toBeInTheDocument();
    expect(router.state.location.pathname).toBe('/sites/new');
  });

  it('shows a failed count on its own row only, with a retry', async () => {
    // No count for site 1: its stats answer 503
    server.use(meHandler(makeMe()), ...sitesHandlers([ALPHA, BETA]), visitorsHandler({ 2: 7 }));

    const { user } = renderApp('/sites');

    const alpha = await rowOf('alpha.example');
    const beta = await rowOf('beta.example');
    const retry = await within(alpha).findByRole('button', { name: /retry/i });
    expect(await within(beta).findByText(/\b7\b/)).toBeInTheDocument();
    expect(within(beta).queryByRole('button', { name: /retry/i })).not.toBeInTheDocument();

    server.use(visitorsHandler({ 1: 845, 2: 7 }));
    await user.click(retry);

    expect(await within(alpha).findByText(/\b845\b/)).toBeInTheDocument();
  });
});

// The table of the sites page, from the T37 design: each row loads its own numbers
const GAMMA = makeSite({ id: 3, domain: 'gamma.example' });
const DELTA = makeSite({ id: 4, domain: 'delta.example' });

type Tone = 'up' | 'down' | 'muted';

// The colour a change is drawn in, by the token's class on it or on the element holding it
function toneOf(element: HTMLElement): Tone | null {
  if (element.closest('.text-up')) return 'up';
  if (element.closest('.text-down')) return 'down';
  if (element.closest('.text-muted-foreground')) return 'muted';
  return null;
}

// The sparkline is the one SVG that draws a polyline
function sparklineIn(row: HTMLElement): SVGElement | null {
  return row.querySelector('polyline')?.closest('svg') ?? null;
}

function renderSites(
  sites: ReturnType<typeof makeSite>[],
  stats: Record<number, SiteStats>,
  { installed = false }: { installed?: boolean } = {},
) {
  const requests: StatsRequest[] = [];
  const verifies: number[] = [];
  server.use(
    meHandler(makeMe()),
    ...sitesHandlers(sites),
    ...siteStatsHandlers(stats, requests),
    verifyHandler(installed, verifies),
  );
  return { ...renderApp('/sites'), requests, verifies };
}

// The callout of one waiting site: the nearest ancestor of its heading that holds the link
async function calloutOf(domain: string): Promise<HTMLElement> {
  const title = await screen.findByText(
    new RegExp(`${domain.replace('.', '\\.')} hasn.t sent an event yet`),
  );
  let element: HTMLElement | null = title;
  while (element && within(element).queryByRole('link', { name: 'Install the snippet' }) === null) {
    element = element.parentElement;
  }
  if (!element) throw new Error(`no callout around the title of ${domain}`);
  return element;
}

describe('the sites table', () => {
  it('has the heading, the subheading and a table with a row per site', async () => {
    renderSites([ALPHA, BETA], { 1: { visitors: 845 }, 2: { visitors: 7 } });

    expect(await screen.findByRole('heading', { level: 1, name: 'Sites' })).toBeInTheDocument();
    expect(screen.getByText('Visitors in the last 30 days')).toBeInTheDocument();
    const table = await screen.findByRole('table');
    const rows = within(table)
      .getAllByRole('row')
      .filter((row) => within(row).queryAllByRole('columnheader').length === 0);
    expect(rows).toHaveLength(2);
    expect(await screen.findAllByRole('link', { name: 'Add a site' })).toHaveLength(1);
  });

  it("asks each site for its 30-day visitors with the previous period's change, and its trend", async () => {
    const { requests } = renderSites([ALPHA, BETA], {
      1: { visitors: 845, change: 12 },
      2: { visitors: 7, change: -8 },
    });

    const alpha = await rowOf('alpha.example');
    await within(alpha).findByText('845');
    await within(await rowOf('beta.example')).findByText('7');

    const bySite = (siteId: number) => requests.filter((request) => request.siteId === siteId);
    for (const siteId of [1, 2]) {
      expect(bySite(siteId)).toHaveLength(2);
    }
    // The summary compares; the trend is the plain timeseries
    expect(requests.map((request) => request.query.get('compare'))).toContain('previous_period');
    expect(requests.filter((request) => request.query.has('compare'))).toHaveLength(2);
    for (const request of requests) {
      expect(request.query.get('period')).toBe('30d');
      expect(request.query.get('metrics')).toBe('visitors');
    }
  });

  it("shows a row's avatar letter, its domain as the link, a sparkline and its visitors compact with the exact count in the title", async () => {
    renderSites([ALPHA], { 1: { visitors: 8412, change: 12, trend: [3, 9, 4, 12, 8, 15] } });

    const row = await rowOf('alpha.example');

    expect(within(row).getByText('A')).toBeInTheDocument();
    expect(within(row).getByRole('link', { name: /alpha\.example/ })).toHaveAttribute(
      'href',
      '/sites/1',
    );
    const visitors = await within(row).findByText(formatCompact(8412));
    expect(visitors).toHaveAttribute('title', formatNumber(8412));
    expect(visitors.textContent).not.toBe(formatNumber(8412));

    const sparkline = sparklineIn(row);
    expect(sparkline).not.toBeNull();
    expect(sparkline).toHaveAttribute('aria-hidden', 'true');
    expect(sparkline).toHaveAttribute('width', '88');
    expect(sparkline).toHaveAttribute('height', '24');
  });

  it('draws one point of the sparkline per day of the trend', async () => {
    renderSites([ALPHA], { 1: { visitors: 845, change: 12 } });

    const row = await rowOf('alpha.example');
    await within(row).findByText('845');

    await vi.waitFor(() => {
      const points = sparklineIn(row)?.querySelector('polyline')?.getAttribute('points') ?? '';
      expect(points.trim().split(/\s+/)).toHaveLength(30);
    });
  });

  it('shows a rise as its percent with an arrow in the good colour, and the sparkline in the first chart colour', async () => {
    renderSites([ALPHA], { 1: { visitors: 845, change: 12 } });

    const row = await rowOf('alpha.example');
    const change = await within(row).findByText('12%');

    expect(toneOf(change)).toBe('up');
    expect(change.parentElement?.querySelector('svg[aria-hidden="true"]')).not.toBeNull();
    expect(row).toHaveTextContent('up 12% on the previous period');
    expect(sparklineIn(row)?.outerHTML).toContain('chart-1');
    expect(sparklineIn(row)?.outerHTML).not.toContain('chart-2');
  });

  it('shows a fall as its percent without a minus, in the bad colour, and the sparkline in the second chart colour', async () => {
    renderSites([BETA], { 2: { visitors: 390, change: -8 } });

    const row = await rowOf('beta.example');
    const change = await within(row).findByText('8%');

    expect(toneOf(change)).toBe('down');
    expect(change.parentElement?.querySelector('svg[aria-hidden="true"]')).not.toBeNull();
    expect(row).not.toHaveTextContent('-8');
    expect(row).toHaveTextContent('down 8% on the previous period');
    expect(sparklineIn(row)?.outerHTML).toContain('chart-2');
    expect(sparklineIn(row)?.outerHTML).not.toContain('chart-1');
  });

  it('names the change cell by its words alone, with no stray comma before them', async () => {
    renderSites([ALPHA], { 1: { visitors: 845, change: 12 } });

    const row = await rowOf('alpha.example');
    await within(row).findByText('12%');

    expect(
      within(row).getByRole('cell', { name: 'up 12% on the previous period' }),
    ).toBeInTheDocument();
  });

  it("gives the row's link the exact visitors in its title, so it shows anywhere on the row", async () => {
    // Site 3 has no stats: its requests answer 503
    renderSites([ALPHA, BETA, GAMMA], { 1: { visitors: 8412, change: 12 }, 2: { visitors: 0 } });

    const alpha = await rowOf('alpha.example');
    await within(alpha).findByText(formatCompact(8412));
    expect(within(alpha).getByRole('link', { name: /alpha\.example/ })).toHaveAttribute(
      'title',
      `${formatNumber(8412)} visitors in the last 30 days`,
    );

    // A waiting row and a failed row have no count to give
    const waiting = await rowOf('beta.example');
    await within(waiting).findByText('Waiting for the first event');
    expect(within(waiting).getByRole('link', { name: /beta\.example/ })).not.toHaveAttribute(
      'title',
    );
    const failed = await rowOf('gamma.example');
    await within(failed).findByText('Visitors unavailable');
    expect(within(failed).getByRole('link', { name: /gamma\.example/ })).not.toHaveAttribute(
      'title',
    );
  });

  it('shows no change as 0% muted with no arrow, and a null change as nothing', async () => {
    renderSites([GAMMA, DELTA], {
      3: { visitors: 120, change: 0 },
      4: { visitors: 64, change: null },
    });

    const gamma = await rowOf('gamma.example');
    const zero = await within(gamma).findByText('0%');
    expect(toneOf(zero)).toBe('muted');
    expect(zero.parentElement?.querySelector('svg[aria-hidden="true"]')).toBeNull();

    const delta = await rowOf('delta.example');
    await within(delta).findByText('64');
    expect(delta).not.toHaveTextContent('%');
    expect(delta).not.toHaveTextContent('previous period');
  });

  it('shows a site without events as "Waiting for the first event", with a dashed globe instead of the avatar', async () => {
    renderSites([ALPHA, BETA], { 1: { visitors: 845, change: 12 }, 2: { visitors: 0 } });

    const waiting = await rowOf('beta.example');

    expect(await within(waiting).findByText('Waiting for the first event')).toBeInTheDocument();
    expect(within(waiting).getByRole('link', { name: /beta\.example/ })).toHaveAttribute(
      'href',
      '/sites/2',
    );
    expect(within(waiting).queryByText('B')).not.toBeInTheDocument();
    expect(sparklineIn(waiting)).toBeNull();
    expect(waiting).not.toHaveTextContent('%');
    // The site with visitors is not waiting
    const live = await rowOf('alpha.example');
    expect(within(live).queryByText('Waiting for the first event')).not.toBeInTheDocument();
  });

  it('adds under the table one callout per waiting site, with a link to install the snippet', async () => {
    renderSites([ALPHA, BETA, GAMMA], {
      1: { visitors: 845 },
      2: { visitors: 0 },
      3: { visitors: 0 },
    });

    const beta = await calloutOf('beta.example');
    const gamma = await calloutOf('gamma.example');

    expect(beta).toHaveTextContent("Add the snippet to the site's <head>, then open a page.");
    expect(within(beta).getByRole('link', { name: 'Install the snippet' })).toHaveAttribute(
      'href',
      '/sites/2',
    );
    expect(within(gamma).getByRole('link', { name: 'Install the snippet' })).toHaveAttribute(
      'href',
      '/sites/3',
    );
    expect(screen.getAllByRole('link', { name: 'Install the snippet' })).toHaveLength(2);
    expect(screen.queryByText(/alpha\.example hasn.t sent an event yet/)).not.toBeInTheDocument();
    expect(await screen.findByRole('table')).not.toContainElement(beta);
  });

  it('shows no callout and no waiting row when every site has visitors', async () => {
    renderSites([ALPHA, BETA], { 1: { visitors: 845 }, 2: { visitors: 7 } });

    await within(await rowOf('beta.example')).findByText('7');

    expect(screen.queryByText('Waiting for the first event')).not.toBeInTheDocument();
    expect(screen.queryByRole('link', { name: 'Install the snippet' })).not.toBeInTheDocument();
  });

  it('asks whether the snippet is installed for a site without visitors only, and just once', async () => {
    const { verifies } = renderSites([ALPHA, BETA], {
      1: { visitors: 845, change: 12 },
      2: { visitors: 0 },
    });

    await within(await rowOf('beta.example')).findByText('Waiting for the first event');
    await within(await rowOf('alpha.example')).findByText('845');

    expect(verifies).toEqual([2]);
  });

  describe('while a site keeps waiting', () => {
    useLiveFakeTime('2026-12-23T12:00:00Z');

    it('never polls whether the snippet is installed', async () => {
      const { verifies } = renderSites([BETA], { 2: { visitors: 0 } });
      await within(await rowOf('beta.example')).findByText('Waiting for the first event');

      await vi.advanceTimersByTimeAsync(30_000);

      expect(verifies).toEqual([2]);
    });
  });

  it('turns a site waiting no more into a normal row when the check says it is installed', async () => {
    const { verifies } = renderSites([BETA], { 2: { visitors: 0 } }, { installed: true });

    const row = await rowOf('beta.example');
    await vi.waitFor(() => {
      expect(verifies).toEqual([2]);
    });

    expect(within(row).queryByText('Waiting for the first event')).not.toBeInTheDocument();
    expect(screen.queryByRole('link', { name: 'Install the snippet' })).not.toBeInTheDocument();
  });

  it('shows a failed row as "Visitors unavailable" with Retry, and the other rows as usual', async () => {
    // Site 1 has no stats: both its requests answer 503
    const { user, requests } = renderSites([ALPHA, BETA], { 2: { visitors: 7, change: 3 } });

    const alpha = await rowOf('alpha.example');
    const beta = await rowOf('beta.example');
    expect(await within(alpha).findByText('Visitors unavailable')).toBeInTheDocument();
    const retry = within(alpha).getByRole('button', { name: 'Retry' });
    expect(await within(beta).findByText('7')).toBeInTheDocument();
    expect(within(beta).queryByText('Visitors unavailable')).not.toBeInTheDocument();
    expect(within(beta).queryByRole('button', { name: 'Retry' })).not.toBeInTheDocument();
    expect(within(alpha).getByRole('link', { name: /alpha\.example/ })).toBeInTheDocument();

    server.use(
      ...siteStatsHandlers({ 1: { visitors: 845, change: 12 }, 2: { visitors: 7 } }, requests),
    );
    await user.click(retry);

    expect(await within(alpha).findByText('845')).toBeInTheDocument();
    expect(within(alpha).queryByText('Visitors unavailable')).not.toBeInTheDocument();
  });

  it('counts the sites in the footer, each in its own timezone', async () => {
    renderSites([ALPHA, BETA, GAMMA, DELTA], {
      1: { visitors: 845 },
      2: { visitors: 7 },
      3: { visitors: 120 },
      4: { visitors: 64 },
    });

    await within(await rowOf('delta.example')).findByText('64');

    expect(await screen.findByRole('contentinfo')).toHaveTextContent(
      '4 sites · each counted in its own timezone',
    );
  });

  it('counts a single site as "1 site"', async () => {
    renderSites([ALPHA], { 1: { visitors: 845 } });

    await within(await rowOf('alpha.example')).findByText('845');

    const footer = await screen.findByRole('contentinfo');
    expect(footer).toHaveTextContent('1 site · each counted in its own timezone');
    expect(footer).not.toHaveTextContent('1 sites');
  });

  it('keeps the empty state, with no table and no count in the footer', async () => {
    renderSites([], {});

    expect(await screen.findByText('No sites yet')).toBeInTheDocument();
    expect(screen.queryByRole('table')).not.toBeInTheDocument();
    expect(screen.getByRole('contentinfo')).not.toHaveTextContent(
      'each counted in its own timezone',
    );
  });
});
