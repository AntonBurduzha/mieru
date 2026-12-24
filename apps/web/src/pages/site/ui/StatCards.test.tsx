import { screen, waitFor, within } from '@testing-library/react';
import { delay, http } from 'msw';
import { describe, expect, it, vi } from 'vitest';

import { formatCompact, formatNumber } from '@/shared/lib/format';
import {
  cardsLoaded,
  choosePreset,
  findCard,
  lastCells,
  lastQuery,
  renderDashboard,
  searchOf,
  showTable,
} from '@/test/dashboard';
import { aggregateHandler, internalError, makeTotals, statsUnavailable } from '@/test/handlers';
import { server } from '@/test/server';
import { useLiveFakeTime } from '@/test/time';

const TOTALS = makeTotals({
  visitors: 845,
  visits: 912,
  pageviews: 2301,
  bounce_rate: 41,
  visit_duration: 151,
});

describe('the stat cards', () => {
  it("show the API's five numbers", async () => {
    renderDashboard('/sites/1', { totals: TOTALS });

    expect(await within(await findCard('visitors')).findByText('845')).toBeInTheDocument();
    expect(within(await findCard('visits')).getByText('912')).toBeInTheDocument();
    expect(within(await findCard('bounce_rate')).getByText('41%')).toBeInTheDocument();
    expect(within(await findCard('visit_duration')).getByText('2m 31s')).toBeInTheDocument();
  });

  it('show a large number compact, with the exact value in its title', async () => {
    renderDashboard('/sites/1', { totals: TOTALS });

    const pageviews = await findCard('pageviews');
    const compact = await within(pageviews).findByText(formatCompact(2301));
    expect(compact).toHaveAttribute('title', formatNumber(2301));
    expect(compact.textContent).not.toBe(formatNumber(2301));
  });

  it('mark the chart metric pressed, unique visitors by default', async () => {
    renderDashboard('/sites/1', { totals: TOTALS });

    expect(await findCard('visitors')).toHaveAttribute('aria-pressed', 'true');
    for (const metric of ['visits', 'pageviews', 'bounce_rate', 'visit_duration'] as const) {
      expect(await findCard(metric)).toHaveAttribute('aria-pressed', 'false');
    }
  });

  // The panel clips what spills over its edges, and the cards sit flush against them
  it('draw their focus ring inside the card, where the panel cannot clip it', async () => {
    renderDashboard('/sites/1', { totals: TOTALS });

    for (const metric of [
      'visitors',
      'visits',
      'pageviews',
      'bounce_rate',
      'visit_duration',
    ] as const) {
      expect(await findCard(metric)).toHaveClass('focus-visible:-outline-offset-2');
    }
  });

  it('set metric in the URL on a click, and the chart follows', async () => {
    const { router, user, aggregates, timeseries } = renderDashboard('/sites/1', {
      totals: TOTALS,
    });
    const table = await showTable(user);
    await waitFor(() => {
      expect(lastCells(table)).toEqual(['12', '7', '30']);
    });
    const requests = { aggregates: aggregates.length, timeseries: timeseries.length };

    await user.click(await findCard('pageviews'));

    await waitFor(() => {
      expect(searchOf(router).get('metric')).toBe('pageviews');
    });
    expect(await findCard('pageviews')).toHaveAttribute('aria-pressed', 'true');
    expect(await findCard('visitors')).toHaveAttribute('aria-pressed', 'false');
    const shown = await screen.findByRole('table');
    expect(within(shown).getByRole('columnheader', { name: /Pageviews/ })).toBeInTheDocument();
    await waitFor(() => {
      expect(lastCells(shown)).toEqual(['40', '21', '88']);
    });
    expect(aggregates).toHaveLength(requests.aggregates);
    expect(timeseries).toHaveLength(requests.timeseries);
  });

  it('show an error with Retry on the cards alone when the aggregate fails', async () => {
    const { user } = renderDashboard('/sites/1', { totals: internalError });

    const retry = await screen.findByRole('button', { name: 'Retry' });
    expect(screen.getAllByRole('button', { name: 'Retry' })).toHaveLength(1);
    expect(screen.queryByText('845')).not.toBeInTheDocument();
    const table = await showTable(user);
    await waitFor(() => {
      expect(lastCells(table)).toEqual(['12', '7', '30']);
    });

    server.use(aggregateHandler(TOTALS));
    await user.click(retry);

    expect(await within(await findCard('visitors')).findByText('845')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Retry' })).not.toBeInTheDocument();
  });

  it('say "Stats are busy. Retrying…" on stats_unavailable', async () => {
    renderDashboard('/sites/1', { totals: statsUnavailable, points: statsUnavailable });

    expect(await screen.findAllByText('Stats are busy. Retrying…')).not.toHaveLength(0);
    expect(screen.queryByText('845')).not.toBeInTheDocument();
  });

  describe('while ClickHouse stays busy after a period change', () => {
    useLiveFakeTime('2026-11-15T12:00:00Z');

    it("keep saying so, and never bring back the previous period's numbers", async () => {
      const { user } = renderDashboard('/sites/1', { totals: TOTALS });
      expect(await within(await findCard('visitors')).findByText('845')).toBeInTheDocument();
      server.use(
        http.get('/api/v1/sites/:siteId/stats/aggregate', async () => {
          await delay(500);
          return statsUnavailable();
        }),
      );

      await choosePreset(user, /Last 30 days/, 'Last 7 days');
      await vi.advanceTimersByTimeAsync(600);

      expect(await screen.findByText('Stats are busy. Retrying…')).toBeInTheDocument();

      // The next round has asked and is waiting for its answer
      await vi.advanceTimersByTimeAsync(10_000);

      expect(screen.getByText('Stats are busy. Retrying…')).toBeInTheDocument();
      expect(screen.queryByText('845')).not.toBeInTheDocument();
    });
  });
});

type Tone = 'up' | 'down' | 'muted';

// The colour a change is drawn in, by the token's class on it or on the element holding it
function toneOf(element: HTMLElement): Tone | null {
  if (element.closest('.text-up')) return 'up';
  if (element.closest('.text-down')) return 'down';
  if (element.closest('.text-muted-foreground')) return 'muted';
  return null;
}

function arrowIn(card: HTMLElement): Element | null {
  return card.querySelector('svg[aria-hidden="true"]');
}

describe('the stat cards, compared with the previous period', () => {
  it('ask the API to compare with the previous period', async () => {
    const { aggregates } = renderDashboard('/sites/1', { totals: TOTALS });

    await cardsLoaded();

    expect(lastQuery(aggregates).get('compare')).toBe('previous_period');
  });

  it('show a rise in visitors as its percent with an arrow, in the good colour', async () => {
    renderDashboard('/sites/1', { totals: TOTALS, changes: { visitors: 12 } });

    const card = await findCard('visitors');
    const change = await within(card).findByText('12%');

    expect(toneOf(change)).toBe('up');
    expect(arrowIn(card)).not.toBeNull();
  });

  it('show a fall in pageviews as its percent without a minus, in the bad colour', async () => {
    renderDashboard('/sites/1', { totals: TOTALS, changes: { pageviews: -7 } });

    const card = await findCard('pageviews');
    const change = await within(card).findByText('7%');

    expect(toneOf(change)).toBe('down');
    expect(card).not.toHaveTextContent('-');
    expect(arrowIn(card)).not.toBeNull();
  });

  it('show a fall in bounce rate in points, in the good colour', async () => {
    renderDashboard('/sites/1', { totals: TOTALS, changes: { bounce_rate: -3 } });

    const card = await findCard('bounce_rate');
    const change = await within(card).findByText('3 pts');

    expect(toneOf(change)).toBe('up');
    expect(arrowIn(card)).not.toBeNull();
  });

  it('show a rise in bounce rate in points, in the bad colour', async () => {
    renderDashboard('/sites/1', { totals: TOTALS, changes: { bounce_rate: 5 } });

    const change = await within(await findCard('bounce_rate')).findByText('5 pts');

    expect(toneOf(change)).toBe('down');
  });

  it('show a rise in visit duration in seconds, in the good colour', async () => {
    renderDashboard('/sites/1', { totals: TOTALS, changes: { visit_duration: 8 } });

    const rise = await within(await findCard('visit_duration')).findByText('8s');
    expect(toneOf(rise)).toBe('up');
  });

  it('show a fall in visit duration as the absolute duration, in the bad colour', async () => {
    renderDashboard('/sites/1', { totals: TOTALS, changes: { visit_duration: -75 } });

    const fall = await within(await findCard('visit_duration')).findByText('1m 15s');

    expect(toneOf(fall)).toBe('down');
  });

  it('show no change as 0% muted, with no arrow', async () => {
    renderDashboard('/sites/1', { totals: TOTALS, changes: { visits: 0 } });

    const card = await findCard('visits');
    const change = await within(card).findByText('0%');

    expect(toneOf(change)).toBe('muted');
    expect(arrowIn(card)).toBeNull();
  });

  it('show nothing when there is no change to compare, a null', async () => {
    renderDashboard('/sites/1', { totals: TOTALS, changes: { visitors: 12 } });
    await within(await findCard('visitors')).findByText('12%');

    const card = await findCard('visits');

    expect(card).toHaveTextContent(/^Visits\s*912$/);
    expect(arrowIn(card)).toBeNull();
    expect(card).not.toHaveAccessibleName(/previous period/);
  });

  it('end their accessible name with the change', async () => {
    renderDashboard('/sites/1', {
      totals: TOTALS,
      changes: { visitors: 12, pageviews: -7, bounce_rate: -3, visit_duration: 8, visits: 0 },
    });
    await within(await findCard('visitors')).findByText('12%');

    expect(await findCard('visitors')).toHaveAccessibleName(
      'Unique visitors 845, up 12% on the previous period',
    );
    expect(await findCard('pageviews')).toHaveAccessibleName(/, down 7% on the previous period$/);
    expect(await findCard('bounce_rate')).toHaveAccessibleName(
      /, down 3 (pts|points) on the previous period$/,
    );
    expect(await findCard('visit_duration')).toHaveAccessibleName(
      /, up (8s|8 seconds) on the previous period$/,
    );
  });

  it('say nothing of a previous period in the name of an unchanged card', async () => {
    renderDashboard('/sites/1', { totals: TOTALS, changes: { visits: 0, visitors: 12 } });
    await within(await findCard('visitors')).findByText('12%');

    expect(await findCard('visits')).not.toHaveAccessibleName(/\b(up|down)\b/);
  });

  it('keep clicking a card for the chart metric', async () => {
    const { router, user } = renderDashboard('/sites/1', {
      totals: TOTALS,
      changes: { pageviews: -7 },
    });
    await within(await findCard('pageviews')).findByText('7%');

    await user.click(await findCard('pageviews'));

    await waitFor(() => {
      expect(searchOf(router).get('metric')).toBe('pageviews');
    });
    expect(searchOf(router).has('compare')).toBe(false);
  });
});
