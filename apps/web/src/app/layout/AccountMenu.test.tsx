import { screen } from '@testing-library/react';
import { http } from 'msw';
import { describe, expect, it } from 'vitest';

import { errorResponse, makeMe, sessionHandlers, sitesHandlers } from '@/test/handlers';
import { renderApp } from '@/test/render';
import { server } from '@/test/server';

describe('logging out from the account menu', () => {
  it('goes to /login', async () => {
    const session = sessionHandlers(makeMe());
    server.use(...session.handlers, ...sitesHandlers([]));
    const { router, user } = renderApp('/login');
    await user.type(await screen.findByLabelText('Email'), 'ana@example.com');
    await user.type(screen.getByLabelText('Password'), 'a-long-enough-password');
    await user.click(screen.getByRole('button', { name: 'Sign in' }));
    await screen.findByText('No sites yet');

    await user.click(screen.getByRole('button', { name: /account/i }));
    await user.click(await screen.findByRole('menuitem', { name: 'Log out' }));

    expect(await screen.findByRole('button', { name: 'Sign in' })).toBeInTheDocument();
    expect(router.state.location.pathname).toBe('/login');
  });

  it('says so when the logout fails, and stays on the page', async () => {
    server.use(
      http.post('/api/v1/auth/logout', () =>
        errorResponse(500, 'internal_error', 'Internal server error'),
      ),
      ...sessionHandlers(makeMe()).handlers,
      ...sitesHandlers([]),
    );
    const { router, user } = renderApp('/login');
    await user.type(await screen.findByLabelText('Email'), 'ana@example.com');
    await user.type(screen.getByLabelText('Password'), 'a-long-enough-password');
    await user.click(screen.getByRole('button', { name: 'Sign in' }));
    await screen.findByText('No sites yet');

    await user.click(screen.getByRole('button', { name: /account/i }));
    await user.click(await screen.findByRole('menuitem', { name: 'Log out' }));

    expect(await screen.findByText(/couldn't log out/i)).toBeInTheDocument();
    expect(router.state.location.pathname).toBe('/sites');
  });
});
