import { screen, waitFor } from '@testing-library/react';
import { describe, expect, it } from 'vitest';

import { errorResponse, meHandler, sessionHandlers, verifyEmailHandler } from '@/test/handlers';
import { renderApp } from '@/test/render';
import { server } from '@/test/server';

const TOKEN = 'Zq3x-token_from-the-email';
const PATH = `/verify-email?token=${TOKEN}`;

describe('the verify-email page', () => {
  it('sends nothing when the link is opened, so a mail scanner cannot verify', async () => {
    const tokens: string[] = [];
    server.use(meHandler(null), verifyEmailHandler(tokens));

    renderApp(PATH);

    expect(await screen.findByRole('button', { name: 'Confirm' })).toBeInTheDocument();
    expect(tokens).toEqual([]);
  });

  it('posts the token once on "Confirm", then goes to /login?verified=1', async () => {
    const tokens: string[] = [];
    server.use(...sessionHandlers().handlers, verifyEmailHandler(tokens));

    const { router, user } = renderApp(PATH);
    await user.click(await screen.findByRole('button', { name: 'Confirm' }));

    await waitFor(() => {
      expect(router.state.location.pathname).toBe('/login');
    });
    expect(router.state.location.search).toEqual({ verified: 1 });
    expect(tokens).toEqual([TOKEN]);
  });

  it('shows the invalid_token message for an unknown, used or expired link', async () => {
    const tokens: string[] = [];
    server.use(
      meHandler(null),
      verifyEmailHandler(tokens, () =>
        errorResponse(400, 'invalid_token', 'This link is invalid or has expired'),
      ),
    );

    const { router, user } = renderApp(PATH);
    await user.click(await screen.findByRole('button', { name: 'Confirm' }));

    expect(await screen.findByRole('alert')).toHaveTextContent(
      'This link is invalid or has expired',
    );
    expect(router.state.location.pathname).toBe('/verify-email');
    expect(tokens).toEqual([TOKEN]);
  });

  // Its colour is close to the sentence's, so the underline is what marks it as a link (WCAG 1.4.1)
  it('underlines the "sign up" link inside the incomplete-link sentence', async () => {
    server.use(meHandler(null));

    renderApp('/verify-email');

    expect(await screen.findByRole('link', { name: 'sign up' })).toHaveClass('underline');
  });
});
