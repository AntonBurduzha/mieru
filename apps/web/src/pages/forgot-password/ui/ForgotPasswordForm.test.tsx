import { screen, waitFor } from '@testing-library/react';
import { describe, expect, it } from 'vitest';

import type { components } from '@/shared/api';
import {
  errorResponse,
  fieldErrors,
  forgotPasswordHandler,
  meHandler,
  sessionHandlers,
} from '@/test/handlers';
import { renderApp } from '@/test/render';
import { server } from '@/test/server';
import { containing, reading } from '@/test/text';

type ForgotPasswordRequest = components['schemas']['ForgotPasswordRequest'];

const EMAIL = 'ana@example.com';

async function askForLink() {
  const app = renderApp('/forgot-password');
  await app.user.type(await screen.findByLabelText('Email'), EMAIL);
  await app.user.click(screen.getByRole('button', { name: 'Send the link' }));
  return app;
}

describe('the forgot-password page', () => {
  it('is titled "Reset your password" and posts nothing until "Send the link"', async () => {
    const bodies: ForgotPasswordRequest[] = [];
    server.use(meHandler(null), forgotPasswordHandler(bodies));

    const { user } = renderApp('/forgot-password');
    expect(
      await screen.findByRole('heading', { level: 1, name: 'Reset your password' }),
    ).toBeInTheDocument();
    await user.type(screen.getByLabelText('Email'), EMAIL);

    expect(bodies).toEqual([]);
  });

  it('sends the email, then says "Check your inbox" without saying whether it has an account', async () => {
    const bodies: ForgotPasswordRequest[] = [];
    server.use(meHandler(null), forgotPasswordHandler(bodies));

    await askForLink();

    expect(await screen.findByText(/check your inbox/i)).toBeInTheDocument();
    expect(
      screen.getByText(
        reading(`If ${EMAIL} has an account, we sent it a link. It works for 1 hour.`),
      ),
    ).toBeInTheDocument();
    expect(screen.queryByLabelText('Email')).not.toBeInTheDocument();
    expect(bodies).toEqual([{ email: EMAIL }]);
  });

  it('links back to login from "Check your inbox"', async () => {
    server.use(...sessionHandlers().handlers, forgotPasswordHandler());

    const { router, user } = await askForLink();
    await screen.findByText(/check your inbox/i);
    const links = screen
      .getAllByRole('link')
      .filter((link) => link.getAttribute('href') === '/login');
    expect(links).not.toEqual([]);
    await user.click(links[0] as HTMLElement);

    await waitFor(() => {
      expect(router.state.location.pathname).toBe('/login');
    });
  });

  it('says "Too many attempts, try again later" on a 429, its limit being hourly', async () => {
    server.use(
      meHandler(null),
      forgotPasswordHandler([], () =>
        errorResponse(429, 'rate_limited', 'Too many attempts, try again later'),
      ),
    );

    await askForLink();

    const alert = await screen.findByRole('alert');
    expect(alert).toHaveTextContent('Too many attempts, try again later');
    expect(alert).not.toHaveTextContent(/in a minute/i);
    expect(screen.queryByText(/check your inbox/i)).not.toBeInTheDocument();
  });

  it('puts a 422 field error under the email', async () => {
    const message = 'value is not a valid email address: An email address must have an @-sign.';
    server.use(
      meHandler(null),
      forgotPasswordHandler([], () => fieldErrors({ loc: ['body', 'email'], msg: message })),
    );

    await askForLink();

    const email = screen.getByLabelText('Email');
    await waitFor(() => {
      expect(email).toHaveAccessibleDescription(containing(message));
    });
    expect(email).toHaveAttribute('aria-invalid', 'true');
    expect(screen.queryByText(/check your inbox/i)).not.toBeInTheDocument();
  });

  it('shows any other error at the top of the form', async () => {
    server.use(
      meHandler(null),
      forgotPasswordHandler([], () =>
        errorResponse(500, 'internal_error', 'Internal server error'),
      ),
    );

    await askForLink();

    expect(await screen.findByRole('alert')).toHaveTextContent('Internal server error');
    expect(screen.getByLabelText('Email')).not.toHaveAttribute('aria-invalid', 'true');
    expect(screen.queryByText(/check your inbox/i)).not.toBeInTheDocument();
  });
});
