import { screen, waitFor, within } from '@testing-library/react';
import { delay, http } from 'msw';
import { describe, expect, it, vi } from 'vitest';

import { formatBucket } from '@/shared/lib/format';
import {
  bodyRows,
  cellTexts,
  choosePreset,
  columnCells,
  DAY_POINTS,
  dayPoints,
  findCard,
  lastCells,
  lastQuery,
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

// The previous period of DAY_POINTS (Nov 14-16): the same days a month before
const PREVIOUS = [
  makePoint('2026-10-15', { visitors: 20, visits: 22, pageviews: 50 }),
  makePoint('2026-10-16', { visitors: 9, visits: 10, pageviews: 25 }),
  makePoint('2026-10-17', { visitors: 330, visits: 340, pageviews: 900 }),
];

function chartHeading(): HTMLElement {
  return screen.getByRole('heading', { level: 2, name: /per (day|hour)/ });
}

async function chartLoaded(): Promise<void> {
  await screen.findByRole('button', { name: 'Show as table' });
}

describe('the visitors chart, compared with the previous period', () => {
  it('asks the API to compare with the previous period', async () => {
    const { timeseries } = renderDashboard('/sites/1', { comparison: PREVIOUS });

    await chartLoaded();

    expect(lastQuery(timeseries).get('compare')).toBe('previous_period');
  });

  it('names the previous days in its heading, as many as the comparison has', async () => {
    renderDashboard('/sites/1', { comparison: dayPoints('2026-10-01', 30) });

    await chartLoaded();

    expect(chartHeading()).toHaveTextContent(/per day\s*·\s*compared with the previous 30 days$/);
  });

  it('names the days of a shorter comparison, a month not yet over', async () => {
    renderDashboard('/sites/1?period=month', { comparison: dayPoints('2026-10-01', 5) });

    await chartLoaded();

    expect(chartHeading()).toHaveTextContent(/compared with the previous 5 days$/);
  });

  it('says "yesterday" for today', async () => {
    renderDashboard('/sites/1?period=today', {
      points: HOUR_POINTS,
      comparison: [
        makePoint('2026-11-15T00:00:00+03:00', { visitors: 1 }),
        makePoint('2026-11-15T01:00:00+03:00', { visitors: 2 }),
      ],
    });

    await chartLoaded();

    expect(chartHeading()).toHaveTextContent(/per hour\s*·\s*compared with yesterday$/);
  });

  it('says "the day before" for yesterday', async () => {
    renderDashboard('/sites/1?period=yesterday', {
      points: HOUR_POINTS,
      comparison: [makePoint('2026-11-14T00:00:00+03:00', { visitors: 1 })],
    });

    await chartLoaded();

    expect(chartHeading()).toHaveTextContent(/compared with the day before$/);
  });

  it('says "the day before" for a custom range of one day', async () => {
    renderDashboard('/sites/1?period=custom&from=2026-11-10&to=2026-11-10', {
      points: HOUR_POINTS,
      comparison: [makePoint('2026-11-09T00:00:00+03:00', { visitors: 1 })],
    });

    await chartLoaded();

    expect(chartHeading()).toHaveTextContent(/compared with the day before$/);
  });

  it('shows a legend of the period and the previous one, in chart mode only', async () => {
    const { user } = renderDashboard('/sites/1', { comparison: PREVIOUS });

    expect(await screen.findByText('This period')).toBeInTheDocument();
    expect(screen.getByText('Previous period')).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: 'Show as table' }));
    await screen.findByRole('table');

    expect(screen.queryByText('This period')).not.toBeInTheDocument();
    expect(screen.queryByText('Previous period')).not.toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: 'Show as chart' }));

    expect(await screen.findByText('Previous period')).toBeInTheDocument();
  });

  it('adds a "Previous" column to the table, one value per bucket', async () => {
    const { user } = renderDashboard('/sites/1', { comparison: PREVIOUS });

    const table = await showTable(user);

    await waitFor(() => {
      expect(columnCells(table, 'Previous')).toEqual(['20', '9', '330']);
    });
    expect(columnCells(table, 'Unique visitors')).toEqual(['12', '7', '30']);
    expect(within(table).getByRole('columnheader', { name: 'Previous' })).toBeInTheDocument();
  });

  it('follows the chart metric in the "Previous" column', async () => {
    const { user } = renderDashboard('/sites/1?metric=pageviews', { comparison: PREVIOUS });

    const table = await showTable(user);

    await waitFor(() => {
      expect(columnCells(table, 'Previous')).toEqual(['50', '25', '900']);
    });
  });

  it('leaves the "Previous" cell blank past the comparison\'s end', async () => {
    const { user } = renderDashboard('/sites/1', { comparison: PREVIOUS.slice(0, 2) });

    const table = await showTable(user);

    await waitFor(() => {
      expect(columnCells(table, 'Previous')).toEqual(['20', '9', '']);
    });
    expect(bodyRows(table)).toHaveLength(DAY_POINTS.length);
  });

  it('adds the previous value to the tooltip and the live region, for the point read', async () => {
    const { user } = renderDashboard('/sites/1', { comparison: PREVIOUS });
    await chartLoaded();
    const chart = screen.getByRole('group', { name: /Unique visitors chart/ });

    // The keyboard reads the last point, then the one before it
    await user.click(chart);

    expect(screen.getByText(/prev 330\b/)).toBeInTheDocument();
    expect(screen.getByText(/previous 330\b/)).toBeInTheDocument();

    await user.keyboard('{ArrowLeft}');

    expect(screen.getByText(/prev 9\b/)).toBeInTheDocument();
    expect(screen.getByText(/previous 9\b/)).toBeInTheDocument();
    expect(screen.queryByText(/prev 330\b/)).not.toBeInTheDocument();
  });

  describe('with no comparison, a previous period of none', () => {
    it('has no suffix in its heading, no legend and no "Previous" column', async () => {
      const { user } = renderDashboard('/sites/1');

      await chartLoaded();

      expect(chartHeading()).not.toHaveTextContent(/compared/);
      expect(screen.queryByText('This period')).not.toBeInTheDocument();
      expect(screen.queryByText('Previous period')).not.toBeInTheDocument();

      const table = await showTable(user);

      expect(
        within(table).queryByRole('columnheader', { name: 'Previous' }),
      ).not.toBeInTheDocument();
      expect(within(table).getAllByRole('columnheader')).toHaveLength(2);
    });

    it('has no previous value in its tooltip', async () => {
      const { user } = renderDashboard('/sites/1');
      await chartLoaded();

      await user.click(screen.getByRole('group', { name: /Unique visitors chart/ }));

      expect(screen.getByText(/Unique visitors: 30$/)).toBeInTheDocument();
      expect(screen.queryByText(/prev/)).not.toBeInTheDocument();
    });
  });
});
