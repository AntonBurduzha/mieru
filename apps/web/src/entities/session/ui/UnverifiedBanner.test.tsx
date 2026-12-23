import { screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';

import { makeMe, meHandler, sitesHandlers } from '@/test/handlers';
import { renderApp } from '@/test/render';
import { server } from '@/test/server';

describe('the unverified banner', () => {
  it('tells an unverified user to verify by the emailed link', async () => {
    server.use(meHandler(makeMe({ email_verified: false })), ...sitesHandlers([]));

    renderApp('/sites');

    const banner = await screen.findByText(/verify your email/i);
    expect(banner).toHaveTextContent(/link/i);
  });

  it('is not shown to a verified user', async () => {
    server.use(meHandler(makeMe({ email_verified: true })), ...sitesHandlers([]));

    renderApp('/sites');

    expect(await screen.findByText('No sites yet')).toBeInTheDocument();
    expect(screen.queryByText(/verify your email/i)).not.toBeInTheDocument();
  });
});
