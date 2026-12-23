import { screen, waitFor, within } from '@testing-library/react';
import { delay, http } from 'msw';
import { describe, expect, it, vi } from 'vitest';

import { formatBucket } from '@/shared/lib/format';
import {
  bodyRows,
  cellTexts,
  choosePreset,
  DAY_POINTS,
  findCard,
  lastCells,
  renderDashboard,
  showTable,
} from '@/test/dashboard';
import {
  internalError,
  makePoint,
  makeTotals,
  statsUnavailable,
  timeseriesHandler,
} from '@/test/handlers';
import { server } from '@/test/server';
import { useLiveFakeTime } from '@/test/time';

// The hours of a day in UTC+3, labelled with their offset as the API does
const HOUR_POINTS = [
  makePoint('2026-11-16T00:00:00+03:00', { visitors: 3 }),
  makePoint('2026-11-16T01:00:00+03:00', { visitors: 0 }),
  makePoint('2026-11-16T02:00:00+03:00', { visitors: 5 }),
  makePoint('2026-11-16T03:00:00+03:00', { visitors: 11 }),
];

describe('the visitors chart', () => {
  it('"Show as table" lists every point, with its bucket and value', async () => {
    const { user } = renderDashboard('/sites/1?period=today', { points: HOUR_POINTS });

    const table = await showTable(user);

    await waitFor(() => {
      expect(bodyRows(table)).toHaveLength(HOUR_POINTS.length);
    });
    const rows = bodyRows(table).map(cellTexts);
    expect(rows.map((cells) => cells[0])).toEqual(['00:00', '01:00', '02:00', '03:00']);
    expect(rows.map((cells) => cells.at(-1))).toEqual(['3', '0', '5', '11']);
    expect(
      within(table).getByRole('columnheader', { name: /Unique visitors/ }),
    ).toBeInTheDocument();
  });

  it('names the day with each hour when the hours span two days', async () => {
    const points = [
      makePoint('2026-11-03T00:00:00+00:00', { visitors: 1 }),
      makePoint('2026-11-03T23:00:00+00:00', { visitors: 2 }),
      makePoint('2026-11-04T00:00:00+00:00', { visitors: 3 }),
      makePoint('2026-11-04T23:00:00+00:00', { visitors: 4 }),
    ];
    const { user } = renderDashboard('/sites/1?period=custom&from=2026-11-03&to=2026-11-04', {
      points,
    });

    const table = await showTable(user);

    await waitFor(() => {
      expect(bodyRows(table)).toHaveLength(4);
    });
    expect(bodyRows(table).map((row) => cellTexts(row)[0])).toEqual([
      `${formatBucket('2026-11-03')}, 00:00`,
      `${formatBucket('2026-11-03')}, 23:00`,
      `${formatBucket('2026-11-04')}, 00:00`,
      `${formatBucket('2026-11-04')}, 23:00`,
    ]);
  });

  it('toggles between the table and the chart, with aria-pressed', async () => {
    const { user } = renderDashboard('/sites/1');

    const toTable = await screen.findByRole('button', { name: 'Show as table' });
    expect(toTable).toHaveAttribute('aria-pressed', 'false');
    expect(screen.queryByRole('table')).not.toBeInTheDocument();

    await user.click(toTable);

    expect(await screen.findByRole('table')).toBeInTheDocument();
    const toChart = screen.getByRole('button', { name: 'Show as chart' });
    expect(toChart).toHaveAttribute('aria-pressed', 'true');

    await user.click(toChart);

    await waitFor(() => {
      expect(screen.queryByRole('table')).not.toBeInTheDocument();
    });
    expect(screen.getByRole('button', { name: 'Show as table' })).toBeInTheDocument();
  });

  it('shows the chart metric from the URL', async () => {
    const { user } = renderDashboard('/sites/1?metric=visits');

    const table = await showTable(user);

    expect(within(table).getByRole('columnheader', { name: /Visits/ })).toBeInTheDocument();
    await waitFor(() => {
      expect(lastCells(table)).toEqual(['15', '9', '31']);
    });
  });

  it('says "No visitors in" the period when it has none', async () => {
    renderDashboard('/sites/1', {
      totals: makeTotals({
        visitors: 0,
        visits: 0,
        pageviews: 0,
        bounce_rate: 0,
        visit_duration: 0,
      }),
      points: DAY_POINTS.map((point) => makePoint(point.date)),
    });

    const messages = await screen.findAllByText(/No visitors in/);
    for (const message of messages) expect(message).toHaveTextContent(/last 30 days/i);
  });

  it('shows an error with Retry on the chart alone when the timeseries fails', async () => {
    const { user } = renderDashboard('/sites/1', { points: internalError });

    const retry = await screen.findByRole('button', { name: 'Retry' });
    expect(screen.getAllByRole('button', { name: 'Retry' })).toHaveLength(1);
    expect(await within(await findCard('visitors')).findByText('845')).toBeInTheDocument();

    server.use(timeseriesHandler(DAY_POINTS));
    await user.click(retry);

    const table = await showTable(user);
    await waitFor(() => {
      expect(lastCells(table)).toEqual(['12', '7', '30']);
    });
    expect(screen.queryByRole('button', { name: 'Retry' })).not.toBeInTheDocument();
  });

  describe('while ClickHouse stays busy after a period change', () => {
    useLiveFakeTime('2026-11-15T12:00:00Z');

    it('offers no table of the previous period, even while the next round asks', async () => {
      const { user } = renderDashboard('/sites/1');
      expect(await screen.findByRole('button', { name: 'Show as table' })).toBeInTheDocument();
      server.use(
        http.get('/api/v1/sites/:siteId/stats/timeseries', async () => {
          await delay(500);
          return statsUnavailable();
        }),
      );

      await choosePreset(user, /Last 30 days/, 'Last 7 days');

      // While the first answer is awaited, the previous period's chart may stay, dimmed
      await vi.advanceTimersByTimeAsync(600);
      expect(await screen.findByText('Stats are busy. Retrying…')).toBeInTheDocument();
      expect(screen.queryByRole('button', { name: 'Show as table' })).not.toBeInTheDocument();

      // The next round has asked and is waiting for its answer
      await vi.advanceTimersByTimeAsync(10_000);

      expect(screen.getByText('Stats are busy. Retrying…')).toBeInTheDocument();
      expect(screen.queryByRole('button', { name: 'Show as table' })).not.toBeInTheDocument();
    });
  });
});
