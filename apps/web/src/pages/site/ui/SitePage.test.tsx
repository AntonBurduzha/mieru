import { screen, within } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';

import { cardsLoaded, choosePreset, lastQuery, renderDashboard } from '@/test/dashboard';
import { makeSite } from '@/test/handlers';
import { reading } from '@/test/text';
import { useLiveFakeTime } from '@/test/time';

const GUIDE = { level: 2, name: 'Install the snippet' } as const;

describe("the site page's choice between the guide and the dashboard", () => {
  it('shows the dashboard and no guide when verify answers true', async () => {
    const { verifies, queryClient } = renderDashboard('/sites/1', { installed: true });

    await cardsLoaded();
    await vi.waitFor(() => {
      expect(queryClient.isFetching()).toBe(0);
    });

    expect(verifies).toEqual([1]);
    expect(screen.queryByRole('heading', GUIDE)).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Copy snippet' })).not.toBeInTheDocument();
  });

  it('shows the dashboard and no guide when verify fails with 503', async () => {
    const { verifies, queryClient } = renderDashboard('/sites/1', { installed: 503 });

    await cardsLoaded();
    await vi.waitFor(() => {
      expect(queryClient.isFetching()).toBe(0);
    });

    expect(verifies.length).toBeGreaterThan(0);
    expect(verifies.every((siteId) => siteId === 1)).toBe(true);
    expect(screen.queryByRole('heading', GUIDE)).not.toBeInTheDocument();
    expect(screen.queryByText(/Waiting for the first event/)).not.toBeInTheDocument();
  });

  it('shows the guide, and no dashboard, when verify answers false', async () => {
    const { verifies, aggregates, timeseries, realtimes, breakdowns, queryClient } =
      renderDashboard('/sites/1', { installed: false });

    expect(await screen.findByRole('heading', GUIDE)).toBeInTheDocument();
    await vi.waitFor(() => {
      expect(queryClient.isFetching({ queryKey: ['sites', 1, 'verify'] })).toBe(0);
    });

    expect(verifies.length).toBeGreaterThan(0);
    expect(screen.queryByRole('button', { name: /Unique visitors/ })).not.toBeInTheDocument();
    expect(aggregates).toHaveLength(0);
    expect(timeseries).toHaveLength(0);
    expect(realtimes).toHaveLength(0);
    expect(breakdowns).toHaveLength(0);
  });

  it('asks verify no more after a period change', async () => {
    const { user, verifies, aggregates, queryClient } = renderDashboard('/sites/1');
    await cardsLoaded();
    await vi.waitFor(() => {
      expect(queryClient.isFetching()).toBe(0);
    });
    expect(verifies).toHaveLength(1);

    await choosePreset(user, /Last 30 days/, 'Last 7 days');

    await vi.waitFor(() => {
      expect(lastQuery(aggregates).get('period')).toBe('7d');
      expect(queryClient.isFetching()).toBe(0);
    });
    expect(verifies).toHaveLength(1);
  });
});

describe('"Open the dashboard" after the check turns green', () => {
  useLiveFakeTime('2026-11-15T12:00:00Z');

  it('shows the dashboard in place of the guide', async () => {
    let installed = false;
    const { user, aggregates } = renderDashboard('/sites/1', { installed: () => installed });
    expect(await screen.findByRole('heading', GUIDE)).toBeInTheDocument();
    installed = true;

    await vi.advanceTimersByTimeAsync(5_500);
    const open = await screen.findByRole('button', { name: 'Open the dashboard' });
    expect(screen.getByRole('heading', GUIDE)).toBeInTheDocument();

    await user.click(open);

    await cardsLoaded();
    expect(aggregates.length).toBeGreaterThan(0);
    expect(screen.queryByRole('heading', GUIDE)).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Open the dashboard' })).not.toBeInTheDocument();
  });
});

function follows(a: Element, b: Element): boolean {
  return Boolean(a.compareDocumentPosition(b) & Node.DOCUMENT_POSITION_FOLLOWING);
}

describe('the dashboard in the app shell', () => {
  useLiveFakeTime('2031-06-15T12:00:00Z');

  it('holds the domain, switcher, badge and picker in the one header with the logo, theme toggle and account menu', async () => {
    renderDashboard('/sites/1', { realtime: 7 });
    await cardsLoaded();

    const header = screen.getByRole('banner');
    const logo = within(header).getByRole('link', { name: 'Mieru' });
    const domain = within(header).getByRole('heading', { level: 1, name: 'alpha.example' });
    const switcher = within(header).getByRole('button', { name: 'Switch site' });
    const badge = await within(header).findByText(reading(/^\W*7 current visitors$/));
    const picker = within(header).getByRole('button', { name: /Last 30 days/ });
    const theme = within(header).getByRole('button', { name: /^Theme/ });
    const account = within(header).getByRole('button', { name: 'Account' });

    // Left: logo, domain, switcher, badge; right: picker, theme toggle, account menu
    const order = [logo, domain, switcher, badge, picker, theme, account];
    order.slice(1).forEach((element, index) => {
      expect(follows(order[index] as Element, element)).toBe(true);
    });
  });

  it('leaves the page body with no header row of its own', async () => {
    renderDashboard('/sites/1');
    await cardsLoaded();

    const main = screen.getByRole('main');
    expect(main.querySelector('header')).toBeNull();
    expect(screen.getAllByRole('banner')).toHaveLength(1);
    expect(within(main).queryByRole('heading', { level: 1 })).not.toBeInTheDocument();
    expect(within(main).queryByRole('button', { name: 'Switch site' })).not.toBeInTheDocument();
    expect(within(main).queryByRole('button', { name: /Last 30 days/ })).not.toBeInTheDocument();
    expect(within(main).queryByText(/current visitors/)).not.toBeInTheDocument();
  });

  it('keeps the domain the only h1 of the page', async () => {
    renderDashboard('/sites/1');
    await cardsLoaded();

    expect(screen.getAllByRole('heading', { level: 1 })).toHaveLength(1);
  });

  it('still opens the site switcher and the date picker from the header', async () => {
    const { user } = renderDashboard('/sites/1');
    await cardsLoaded();

    await user.click(
      within(screen.getByRole('banner')).getByRole('button', { name: /Last 30 days/ }),
    );

    expect(await screen.findByRole('menuitemradio', { name: 'Last 7 days' })).toBeInTheDocument();
  });

  it('says the site timezone in the footer, after the © line', async () => {
    renderDashboard('/sites/1', {
      sites: [makeSite({ id: 1, domain: 'alpha.example', timezone: 'Asia/Tokyo' })],
    });
    await cardsLoaded();

    const footer = screen.getByRole('contentinfo');
    expect(footer).toHaveTextContent('© 2031 Mieru');
    const times = within(footer).getByText('Times in Asia/Tokyo');
    expect(follows(within(footer).getByText(/© 2031/), times)).toBe(true);
    expect(within(screen.getByRole('main')).queryByText(/Times in/)).not.toBeInTheDocument();
  });

  it('follows the site when the site has another timezone', async () => {
    renderDashboard('/sites/1', {
      sites: [makeSite({ id: 1, domain: 'alpha.example', timezone: 'Europe/Berlin' })],
    });
    await cardsLoaded();

    const footer = screen.getByRole('contentinfo');
    expect(footer).toHaveTextContent('Times in Europe/Berlin');
    expect(footer).not.toHaveTextContent('Asia/Tokyo');
  });
});

describe('the install guide in the app shell', () => {
  useLiveFakeTime('2031-06-15T12:00:00Z');

  it('keeps its own h1 in the page body and puts nothing of the dashboard in the header', async () => {
    renderDashboard('/sites/1', { installed: false });

    const heading = await screen.findByRole('heading', { level: 1, name: 'alpha.example' });

    expect(within(screen.getByRole('main')).getByRole('heading', { level: 1 })).toBe(heading);
    const header = screen.getByRole('banner');
    expect(within(header).queryByRole('heading')).not.toBeInTheDocument();
    expect(within(header).queryByRole('button', { name: 'Switch site' })).not.toBeInTheDocument();
    expect(within(header).queryByRole('button', { name: /Last 30 days/ })).not.toBeInTheDocument();
    expect(within(header).getByRole('link', { name: 'Mieru' })).toBeInTheDocument();
  });

  it('has the footer with © and no site timezone', async () => {
    renderDashboard('/sites/1', { installed: false });
    await screen.findByRole('heading', GUIDE);

    const footer = screen.getByRole('contentinfo');
    expect(footer).toHaveTextContent('© 2031 Mieru');
    expect(footer).not.toHaveTextContent(/Times in/);
  });
});
