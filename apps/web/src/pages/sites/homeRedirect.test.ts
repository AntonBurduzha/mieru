import { screen, waitFor } from '@testing-library/react';
import { describe, expect, it } from 'vitest';

import { makeMe, makeSite, meHandler, sitesHandlers, visitorsHandler } from '@/test/handlers';
import { renderApp } from '@/test/render';
import { server } from '@/test/server';

const ALPHA = makeSite({ id: 1, domain: 'alpha.example' });
const BETA = makeSite({ id: 2, domain: 'beta.example' });

describe('the / page', () => {
  it("goes to the only site's dashboard", async () => {
    server.use(meHandler(makeMe()), ...sitesHandlers([ALPHA]), visitorsHandler({ 1: 845 }));

    const { router } = renderApp('/');

    expect(
      await screen.findByRole('heading', { level: 1, name: 'alpha.example' }),
    ).toBeInTheDocument();
    expect(router.state.location.pathname).toBe('/sites/1');
  });

  it('goes to /sites when there are several sites', async () => {
    server.use(
      meHandler(makeMe()),
      ...sitesHandlers([ALPHA, BETA]),
      visitorsHandler({ 1: 1, 2: 2 }),
    );

    const { router } = renderApp('/');

    await waitFor(() => {
      expect(router.state.location.pathname).toBe('/sites');
    });
    expect(await screen.findByRole('link', { name: /beta\.example/ })).toBeInTheDocument();
  });

  it('goes to /sites when there is none', async () => {
    server.use(meHandler(makeMe()), ...sitesHandlers([]));

    const { router } = renderApp('/');

    expect(await screen.findByText('No sites yet')).toBeInTheDocument();
    expect(router.state.location.pathname).toBe('/sites');
  });
});
