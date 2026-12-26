import { screen, waitFor } from '@testing-library/react';
import { HttpResponse } from 'msw';
import { describe, expect, it } from 'vitest';

import type { components } from '@/shared/api';
import { errorResponse, makeMe, makeSite, meHandler, resetPasswordHandler } from '@/test/handlers';
import { renderApp } from '@/test/render';
import { server } from '@/test/server';
import { containing } from '@/test/text';

type ResetPasswordRequest = components['schemas']['ResetPasswordRequest'];

const TOKEN = 'Zq3x-reset_token-from-the-email';
const PATH = `/reset-password?token=${TOKEN}`;
// Long enough for the check in the browser: the refusals below come from the API
const PASSWORD = 'a-brand-new-long-password';

/** The links on the page that lead to `/forgot-password`, whatever their wording. */
function forgotPasswordLinks(): HTMLElement[] {
  return screen
    .queryAllByRole('link')
    .filter((link) => link.getAttribute('href') === '/forgot-password');
}

async function choosePassword(path = PATH, password = PASSWORD) {
  const app = renderApp(path);
  await app.user.type(await screen.findByLabelText('New password'), password);
  await app.user.click(screen.getByRole('button', { name: 'Save the password' }));
  return app;
}

describe('the reset-password page', () => {
  it('posts nothing when the link is opened or typed into, so a mail scanner uses up nothing', async () => {
    const bodies: ResetPasswordRequest[] = [];
    server.use(meHandler(null), resetPasswordHandler(bodies));

    const { user } = renderApp(PATH);
    expect(
      await screen.findByRole('heading', { level: 1, name: 'Choose a new password' }),
    ).toBeInTheDocument();
    const field = screen.getByLabelText('New password');
    expect(field).toHaveAttribute('type', 'password');
    expect(field).toHaveAttribute('autocomplete', 'new-password');
    await user.type(field, PASSWORD);

    expect(bodies).toEqual([]);
  });

  it('posts the token and the password once on "Save the password", then goes to /login?reset=1', async () => {
    const bodies: ResetPasswordRequest[] = [];
    server.use(meHandler(null), resetPasswordHandler(bodies));

    const { router } = await choosePassword();

    await waitFor(() => {
      expect(router.state.location.pathname).toBe('/login');
    });
    expect(router.state.location.search).toEqual({ reset: 1 });
    expect(
      await screen.findByText('Your password is changed. Sign in with the new one.'),
    ).toBeInTheDocument();
    expect(bodies).toEqual([{ token: TOKEN, password: PASSWORD }]);
  });

  // The reset ends every session of the account, so nothing cached for the old one may stay
  it('clears the query cache when the password is changed', async () => {
    server.use(meHandler(null), resetPasswordHandler());

    const app = renderApp(PATH);
    app.queryClient.setQueryData(['me'], makeMe());
    app.queryClient.setQueryData(['sites'], [makeSite({ id: 1, domain: 'alpha.example' })]);
    await app.user.type(await screen.findByLabelText('New password'), PASSWORD);
    await app.user.click(screen.getByRole('button', { name: 'Save the password' }));

    await waitFor(() => {
      expect(app.router.state.location.pathname).toBe('/login');
    });
    expect(app.queryClient.getQueryData(['me'])).toBeUndefined();
    expect(app.queryClient.getQueryData(['sites'])).toBeUndefined();
  });

  it('says the link is incomplete, with a way to ask for a new one, when it has no token', async () => {
    const bodies: ResetPasswordRequest[] = [];
    server.use(meHandler(null), resetPasswordHandler(bodies));

    renderApp('/reset-password');

    expect(await screen.findByText(/this link is incomplete/i)).toBeInTheDocument();
    expect(forgotPasswordLinks()).not.toEqual([]);
    expect(screen.queryByLabelText('New password')).not.toBeInTheDocument();
    expect(bodies).toEqual([]);
  });

  it('says the link is invalid or has expired on invalid_token, with a way to ask for a new one', async () => {
    const bodies: ResetPasswordRequest[] = [];
    server.use(
      meHandler(null),
      resetPasswordHandler(bodies, () =>
        errorResponse(400, 'invalid_token', 'This link is invalid or has expired'),
      ),
    );

    const { router } = await choosePassword();

    expect(await screen.findByRole('alert')).toHaveTextContent(
      'This link is invalid or has expired.',
    );
    expect(forgotPasswordLinks()).not.toEqual([]);
    expect(router.state.location.pathname).toBe('/reset-password');
    expect(bodies).toEqual([{ token: TOKEN, password: PASSWORD }]);
  });

  it.each([
    ['too_short', 'Password must have at least 10 characters'],
    ['too_common', 'Password is too common'],
  ])('puts the %s refusal under the new password', async (reason, message) => {
    server.use(
      meHandler(null),
      resetPasswordHandler([], () => errorResponse(422, 'validation_failed', message, { reason })),
    );

    const { router } = await choosePassword();

    const field = screen.getByLabelText('New password');
    await waitFor(() => {
      expect(field).toHaveAccessibleDescription(containing(message));
    });
    expect(field).toHaveAttribute('aria-invalid', 'true');
    expect(router.state.location.pathname).toBe('/reset-password');
  });

  // A refused password uses up neither the link nor the limit, so the form takes another one
  it('sends another password with the same token after a refused one', async () => {
    const bodies: ResetPasswordRequest[] = [];
    server.use(
      meHandler(null),
      resetPasswordHandler(bodies, (count) =>
        count === 1
          ? errorResponse(422, 'validation_failed', 'Password is too common', {
              reason: 'too_common',
            })
          : HttpResponse.json({ status: 'password_reset' as const }),
      ),
    );

    const { router, user } = await choosePassword();
    const field = screen.getByLabelText('New password');
    await waitFor(() => {
      expect(field).toHaveAccessibleDescription(containing('Password is too common'));
    });
    await user.clear(field);
    await user.type(field, `${PASSWORD}-2`);
    await user.click(screen.getByRole('button', { name: 'Save the password' }));

    await waitFor(() => {
      expect(router.state.location.pathname).toBe('/login');
    });
    expect(bodies).toEqual([
      { token: TOKEN, password: PASSWORD },
      { token: TOKEN, password: `${PASSWORD}-2` },
    ]);
  });

  it('refuses a password under 10 characters in the browser, posting nothing', async () => {
    const bodies: ResetPasswordRequest[] = [];
    server.use(meHandler(null), resetPasswordHandler(bodies));

    await choosePassword(PATH, 'short');

    const field = screen.getByLabelText('New password');
    await waitFor(() => {
      expect(field).toHaveAccessibleDescription(
        containing('Password must have at least 10 characters'),
      );
    });
    expect(bodies).toEqual([]);
  });

  it('says "Too many attempts, try again later" on a 429, its limit being hourly', async () => {
    server.use(
      meHandler(null),
      resetPasswordHandler([], () =>
        errorResponse(429, 'rate_limited', 'Too many attempts, try again later'),
      ),
    );

    const { router } = await choosePassword();

    const alert = await screen.findByRole('alert');
    expect(alert).toHaveTextContent('Too many attempts, try again later');
    expect(alert).not.toHaveTextContent(/in a minute/i);
    expect(router.state.location.pathname).toBe('/reset-password');
  });
});
