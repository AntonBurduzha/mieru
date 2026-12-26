import { screen, waitFor } from '@testing-library/react';
import { http, type HttpResponse } from 'msw';
import { describe, expect, it } from 'vitest';

import {
  type ErrorBody,
  errorResponse,
  fieldErrors,
  makeSite,
  meHandler,
  sessionHandlers,
  sitesHandlers,
  visitorsHandler,
} from '@/test/handlers';
import { renderApp } from '@/test/render';
import { server } from '@/test/server';
import { containing } from '@/test/text';

const EMAIL = 'ana@example.com';
const PASSWORD = 'a-long-enough-password';

async function logIn(path: string) {
  const app = renderApp(path);
  await app.user.type(await screen.findByLabelText('Email'), EMAIL);
  await app.user.type(screen.getByLabelText('Password'), PASSWORD);
  await app.user.click(screen.getByRole('button', { name: 'Sign in' }));
  return app;
}

function loginAnswers(response: () => HttpResponse<ErrorBody>) {
  server.use(meHandler(null), http.post('/api/v1/auth/login', response));
}

describe('the login form', () => {
  it('shows "Invalid email or password" at the top of the form on a 401', async () => {
    loginAnswers(() => errorResponse(401, 'unauthorized', 'Invalid email or password'));

    const { router } = await logIn('/login');

    expect(await screen.findByRole('alert')).toHaveTextContent('Invalid email or password');
    expect(router.state.location.pathname).toBe('/login');
  });

  it('shows "Too many attempts. Try again in a minute." on a 429', async () => {
    loginAnswers(() => errorResponse(429, 'rate_limited', 'Too many attempts, try again later'));

    await logIn('/login');

    expect(await screen.findByRole('alert')).toHaveTextContent(
      'Too many attempts. Try again in a minute.',
    );
  });

  it.each([
    ['Email', 'email', 'String should have at most 320 characters'],
    ['Password', 'password', 'String should have at most 1024 characters'],
  ])(
    'puts a 422 field error under the %s field, named by the last loc item',
    async (label, field, message) => {
      loginAnswers(() => fieldErrors({ loc: ['body', field], msg: message }));

      await logIn('/login');

      const input = screen.getByLabelText(label);
      await waitFor(() => {
        expect(input).toHaveAccessibleDescription(containing(message));
      });
      expect(input).toHaveAttribute('aria-invalid', 'true');
    },
  );

  it('shows any other error at the top of the form', async () => {
    loginAnswers(() => errorResponse(403, 'bad_origin', 'Origin not allowed'));

    await logIn('/login');

    expect(await screen.findByRole('alert')).toHaveTextContent('Origin not allowed');
    expect(screen.getByLabelText('Email')).not.toHaveAttribute('aria-invalid', 'true');
    expect(screen.getByLabelText('Password')).not.toHaveAttribute('aria-invalid', 'true');
  });

  it('logs in with the email and password typed, then goes to the redirect target', async () => {
    const session = sessionHandlers();
    server.use(
      ...session.handlers,
      ...sitesHandlers([makeSite({ id: 1, domain: 'alpha.example' })]),
      visitorsHandler({ 1: 845 }),
    );

    const { router } = await logIn(`/login?redirect=${encodeURIComponent('/sites/1?period=7d')}`);

    expect(
      await screen.findByRole('heading', { level: 1, name: 'alpha.example' }),
    ).toBeInTheDocument();
    expect(router.state.location.href).toBe('/sites/1?period=7d');
    expect(session.logins).toEqual([{ email: EMAIL, password: PASSWORD }]);
  });

  it('goes home, not to another site, when the redirect target is unsafe', async () => {
    server.use(...sessionHandlers().handlers, ...sitesHandlers([]));

    const { router } = await logIn(`/login?redirect=${encodeURIComponent('//evil.example')}`);

    expect(await screen.findByText('No sites yet')).toBeInTheDocument();
    expect(router.state.location.pathname).toBe('/sites');
  });

  it('says the email is verified when it comes from the verify page', async () => {
    server.use(...sessionHandlers().handlers);

    renderApp('/login?verified=1');

    expect(await screen.findByText(/verified/i)).toBeInTheDocument();
  });

  it('says nothing about verifying on a plain visit', async () => {
    server.use(...sessionHandlers().handlers);

    renderApp('/login');

    expect(await screen.findByRole('button', { name: 'Sign in' })).toBeInTheDocument();
    expect(screen.queryByText(/verified/i)).not.toBeInTheDocument();
  });

  it('says the password is changed when it comes from the reset page', async () => {
    server.use(...sessionHandlers().handlers);

    renderApp('/login?reset=1');

    expect(
      await screen.findByText('Your password is changed. Sign in with the new one.'),
    ).toBeInTheDocument();
    expect(screen.queryByText(/verified/i)).not.toBeInTheDocument();
  });

  it('says nothing about a reset on a plain visit', async () => {
    server.use(...sessionHandlers().handlers);

    renderApp('/login');

    expect(await screen.findByRole('button', { name: 'Sign in' })).toBeInTheDocument();
    expect(screen.queryByText(/password is changed/i)).not.toBeInTheDocument();
  });

  it('shows only the verified notice after verifying', async () => {
    server.use(...sessionHandlers().handlers);

    renderApp('/login?verified=1');

    expect(await screen.findByText(/verified/i)).toBeInTheDocument();
    expect(screen.queryByText(/password is changed/i)).not.toBeInTheDocument();
  });

  it('opens /forgot-password from "Forgot password?"', async () => {
    server.use(...sessionHandlers().handlers);

    const { router, user } = renderApp('/login');
    await user.click(await screen.findByRole('link', { name: 'Forgot password?' }));

    await waitFor(() => {
      expect(router.state.location.pathname).toBe('/forgot-password');
    });
    expect(
      await screen.findByRole('heading', { level: 1, name: 'Reset your password' }),
    ).toBeInTheDocument();
  });

  // The link sits under the button, so a keyboard user reaches "Sign in" first
  it('puts "Forgot password?" after "Sign in" in the Tab order', async () => {
    server.use(...sessionHandlers().handlers);

    const { user } = renderApp('/login');
    const forgot = await screen.findByRole('link', { name: 'Forgot password?' });
    const signIn = screen.getByRole('button', { name: 'Sign in' });
    await user.click(screen.getByLabelText('Password'));
    await user.tab();

    expect(signIn).toHaveFocus();
    expect(signIn.compareDocumentPosition(forgot) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  });

  // Its colour is close to the sentence's, so the underline is what marks it as a link (WCAG 1.4.1)
  it('underlines the "Create one" link inside its sentence', async () => {
    server.use(...sessionHandlers().handlers);

    renderApp('/login');

    expect(await screen.findByRole('link', { name: 'Create one' })).toHaveClass('underline');
  });
});
