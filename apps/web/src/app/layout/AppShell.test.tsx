import { screen, within } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';

import { renderDashboard } from '@/test/dashboard';
import { makeMe, makeSite, meHandler, sitesHandlers } from '@/test/handlers';
import { renderApp } from '@/test/render';
import { server } from '@/test/server';
import { useLiveFakeTime } from '@/test/time';

const LOGGED_IN_PAGES = [
  ['/sites', 'Sites'],
  ['/sites/new', 'Add a site'],
  ['/settings', 'Settings'],
] as const;

describe('the header of a logged-in page', () => {
  it.each(LOGGED_IN_PAGES)(
    'on %s holds the logo link, the theme toggle and the account menu',
    async (path, heading) => {
      server.use(meHandler(makeMe()), ...sitesHandlers([]));

      renderApp(path);

      await screen.findByRole('heading', { level: 1, name: heading });
      const header = screen.getByRole('banner');
      expect(within(header).getByRole('link', { name: 'Mieru' })).toHaveAttribute('href', '/');
      expect(within(header).getByRole('button', { name: /^Theme/ })).toBeInTheDocument();
      expect(within(header).getByRole('button', { name: 'Account' })).toBeInTheDocument();
    },
  );

  it('lists the logo first, then the theme toggle, then the account menu', async () => {
    server.use(meHandler(makeMe()), ...sitesHandlers([]));

    renderApp('/sites');

    await screen.findByText('No sites yet');
    const header = screen.getByRole('banner');
    const logo = within(header).getByRole('link', { name: 'Mieru' });
    const theme = within(header).getByRole('button', { name: /^Theme/ });
    const account = within(header).getByRole('button', { name: 'Account' });
    const follows = (a: Element, b: Element) =>
      Boolean(a.compareDocumentPosition(b) & Node.DOCUMENT_POSITION_FOLLOWING);
    expect(follows(logo, theme)).toBe(true);
    expect(follows(theme, account)).toBe(true);
  });

  it('keeps the page heading in the page body, not in the header', async () => {
    server.use(meHandler(makeMe()), ...sitesHandlers([]));

    renderApp('/sites');

    const heading = await screen.findByRole('heading', { level: 1, name: 'Sites' });
    expect(within(screen.getByRole('main')).getByRole('heading', { level: 1 })).toBe(heading);
    expect(within(screen.getByRole('banner')).queryByRole('heading')).not.toBeInTheDocument();
  });
});

describe('the All sites menu in the header', () => {
  const SITES = [
    makeSite({ id: 1, domain: 'alpha.example' }),
    makeSite({ id: 2, domain: 'beta.example' }),
  ];

  it.each([
    ['/sites/new', 'Add a site'],
    ['/settings', 'Settings'],
  ] as const)(
    'on %s follows the logo and lists every site, then All sites',
    async (path, heading) => {
      server.use(meHandler(makeMe()), ...sitesHandlers(SITES));

      const { user } = renderApp(path);

      await screen.findByRole('heading', { level: 1, name: heading });
      const header = screen.getByRole('banner');
      const trigger = within(header).getByRole('button', { name: 'All sites' });
      expect(trigger).toHaveAttribute('aria-haspopup', 'menu');
      const logo = within(header).getByRole('link', { name: 'Mieru' });
      expect(logo.compareDocumentPosition(trigger) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
      // The page keeps its own heading: the menu is no heading
      expect(within(header).queryByRole('heading')).not.toBeInTheDocument();

      await user.click(trigger);

      const menu = await screen.findByRole('menu');
      const items = within(menu).getAllByRole('menuitem');
      expect(items.map((item) => item.textContent.trim())).toEqual([
        'alpha.example',
        'beta.example',
        'All sites',
      ]);
      expect(items.map((item) => item.getAttribute('href'))).toEqual([
        '/sites/1',
        '/sites/2',
        '/sites',
      ]);
    },
  );

  it("opens the sites list from the menu's All sites", async () => {
    server.use(meHandler(makeMe()), ...sitesHandlers(SITES));

    const { router, user } = renderApp('/settings');

    await screen.findByRole('heading', { level: 1, name: 'Settings' });
    await user.click(within(screen.getByRole('banner')).getByRole('button', { name: 'All sites' }));
    await user.click(await screen.findByRole('menuitem', { name: 'All sites' }));

    expect(await screen.findByRole('heading', { level: 1, name: 'Sites' })).toBeInTheDocument();
    expect(router.state.location.pathname).toBe('/sites');
  });

  it('is not on the sites list itself', async () => {
    server.use(meHandler(makeMe()), ...sitesHandlers([]));

    renderApp('/sites');

    await screen.findByText('No sites yet');
    expect(
      within(screen.getByRole('banner')).queryByRole('button', { name: 'All sites' }),
    ).not.toBeInTheDocument();
  });

  it('is not on a dashboard, whose header has the site switcher', async () => {
    renderDashboard('/sites/1', { sites: SITES });

    await screen.findByRole('heading', { level: 1, name: 'alpha.example' });
    const header = screen.getByRole('banner');
    expect(within(header).getByRole('button', { name: 'Switch site' })).toBeVisible();
    expect(within(header).queryByRole('button', { name: 'All sites' })).not.toBeInTheDocument();
  });

  // The guide shares the dashboard's URL but has no switcher, so the menu is the way back
  describe("on a site's install guide", () => {
    useLiveFakeTime('2026-11-15T12:00:00Z');

    it('is there, and goes once the guide opens the dashboard', async () => {
      let installed = false;
      const { user } = renderDashboard('/sites/1', { sites: SITES, installed: () => installed });

      await screen.findByRole('heading', { level: 2, name: 'Install the snippet' });
      const header = screen.getByRole('banner');
      expect(within(header).getByRole('button', { name: 'All sites' })).toBeInTheDocument();
      expect(within(header).queryByRole('button', { name: 'Switch site' })).not.toBeInTheDocument();
      installed = true;

      await vi.advanceTimersByTimeAsync(5_500);
      await user.click(await screen.findByRole('button', { name: 'Open the dashboard' }));

      expect(await within(header).findByRole('button', { name: 'Switch site' })).toBeVisible();
      expect(within(header).queryByRole('button', { name: 'All sites' })).not.toBeInTheDocument();
    });
  });
});

describe('the unverified banner under the header', () => {
  it("carries the button that resends an unverified user's email", async () => {
    server.use(meHandler(makeMe({ email_verified: false })), ...sitesHandlers([]));

    renderApp('/sites');

    const text = await screen.findByText(/verify your email/i);
    const banner = text.closest('[role="status"]');
    if (!(banner instanceof HTMLElement)) throw new Error('the banner text is not inside a status');
    expect(within(banner).getByRole('button', { name: 'Resend the email' })).toBeInTheDocument();
  });

  it('is not there for a verified user, nor is the button', async () => {
    server.use(meHandler(makeMe({ email_verified: true })), ...sitesHandlers([]));

    renderApp('/sites');

    await screen.findByText('No sites yet');
    expect(screen.queryByText(/verify your email/i)).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Resend the email' })).not.toBeInTheDocument();
  });
});

describe('the footer of every page', () => {
  useLiveFakeTime('2031-06-15T12:00:00Z');

  it.each(LOGGED_IN_PAGES)(
    'on the logged-in page %s says © the current year Mieru',
    async (path, heading) => {
      server.use(meHandler(makeMe()), ...sitesHandlers([]));

      renderApp(path);

      await screen.findByRole('heading', { level: 1, name: heading });
      const footer = screen.getByRole('contentinfo');
      expect(footer).toHaveTextContent('© 2031 Mieru');
      expect(within(screen.getByRole('main')).queryByText(/© 2031/)).not.toBeInTheDocument();
    },
  );

  it.each([
    ['/login', 'Sign in to Mieru'],
    ['/register', 'Sign up'],
    ['/verify-email', 'Confirm your email'],
  ] as const)('on the logged-out page %s says © the current year Mieru', async (path, heading) => {
    server.use(meHandler(null));

    renderApp(path);

    await screen.findByRole('heading', { level: 1, name: heading });
    expect(screen.getByRole('contentinfo')).toHaveTextContent('© 2031 Mieru');
    expect(within(screen.getByRole('main')).queryByText(/© 2031/)).not.toBeInTheDocument();
  });

  it('has one footer on a page, after the page body', async () => {
    server.use(meHandler(makeMe()), ...sitesHandlers([]));

    renderApp('/sites');

    await screen.findByText('No sites yet');
    expect(screen.getAllByRole('contentinfo')).toHaveLength(1);
    const main = screen.getByRole('main');
    const footer = screen.getByRole('contentinfo');
    expect(main.compareDocumentPosition(footer) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  });
});
