import { screen, waitFor, within } from '@testing-library/react';
import { delay, http } from 'msw';
import { describe, expect, it, vi } from 'vitest';

import { formatCompact, formatNumber } from '@/shared/lib/format';
import {
  choosePreset,
  findCard,
  lastCells,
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
