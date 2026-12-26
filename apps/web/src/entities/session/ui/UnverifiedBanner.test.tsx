import { QueryClientProvider } from '@tanstack/react-query';
import { render, screen, within } from '@testing-library/react';
import type { ReactNode } from 'react';
import { describe, expect, it } from 'vitest';

import { makeMe, meHandler, sitesHandlers } from '@/test/handlers';
import { createTestQueryClient, renderApp } from '@/test/render';
import { server } from '@/test/server';

import { meQuery } from '../api/queries';
import { UnverifiedBanner } from './UnverifiedBanner';

// The banner alone, with the user already in the cache, so only its own markup is on the page
function renderBanner(action: ReactNode) {
  const queryClient = createTestQueryClient();
  queryClient.setQueryData(meQuery.queryKey, makeMe({ email_verified: false }));
  render(
    <QueryClientProvider client={queryClient}>
      <UnverifiedBanner action={action} />
    </QueryClientProvider>,
  );
}

describe('the unverified banner with an action', () => {
  it('shows the action inside the banner', () => {
    renderBanner(<button type="button">Do the thing</button>);

    const banner = screen.getByRole('status');
    expect(banner).toHaveTextContent(/verify your email/i);
    expect(within(banner).getByRole('button', { name: 'Do the thing' })).toBeInTheDocument();
  });
});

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
