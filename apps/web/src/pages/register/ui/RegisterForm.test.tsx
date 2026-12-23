import { screen, waitFor } from '@testing-library/react';
import { http, type HttpResponse } from 'msw';
import { describe, expect, it } from 'vitest';

import type { components } from '@/shared/api';
import {
  type ErrorBody,
  errorResponse,
  fieldErrors,
  meHandler,
  registerHandler,
} from '@/test/handlers';
import { renderApp } from '@/test/render';
import { server } from '@/test/server';
import { containing } from '@/test/text';

const EMAIL = 'ana@example.com';
// Long enough for any check in the browser: the refusals below come from the API
const PASSWORD = 'a-long-enough-password';

async function signUp() {
  const app = renderApp('/register');
  await app.user.type(await screen.findByLabelText('Email'), EMAIL);
  await app.user.type(screen.getByLabelText('Password'), PASSWORD);
  await app.user.click(screen.getByRole('button', { name: 'Sign up' }));
  return app;
}

function registerAnswers(response: () => HttpResponse<ErrorBody>) {
  server.use(meHandler(null), http.post('/api/v1/auth/register', response));
}

describe('the sign-up form', () => {
  it('sends the email and password, then says "Check your inbox"', async () => {
    const bodies: components['schemas']['RegisterRequest'][] = [];
    server.use(meHandler(null), registerHandler(bodies));

    await signUp();

    expect(await screen.findByText(/check your inbox/i)).toBeInTheDocument();
    expect(bodies).toEqual([{ email: EMAIL, password: PASSWORD }]);
  });

  it.each([
    ['too_short', 'Password must have at least 10 characters'],
    ['too_common', 'Password is too common'],
  ])('puts the %s refusal under the password', async (reason, message) => {
    registerAnswers(() => errorResponse(422, 'validation_failed', message, { reason }));

    await signUp();

    const password = screen.getByLabelText('Password');
    await waitFor(() => {
      expect(password).toHaveAccessibleDescription(containing(message));
    });
    expect(password).toHaveAttribute('aria-invalid', 'true');
    expect(screen.getByLabelText('Email')).not.toHaveAttribute('aria-invalid', 'true');
  });

  it('puts a 422 field error under the field named by the last loc item', async () => {
    const message = 'value is not a valid email address: The domain name does not exist.';
    registerAnswers(() => fieldErrors({ loc: ['body', 'email'], msg: message }));

    await signUp();

    const email = screen.getByLabelText('Email');
    await waitFor(() => {
      expect(email).toHaveAccessibleDescription(containing(message));
    });
    expect(email).toHaveAttribute('aria-invalid', 'true');
    expect(screen.getByLabelText('Password')).not.toHaveAttribute('aria-invalid', 'true');
  });

  it('shows "Too many attempts. Try again in a minute." on a 429', async () => {
    registerAnswers(() => errorResponse(429, 'rate_limited', 'Too many attempts, try again later'));

    await signUp();

    expect(await screen.findByRole('alert')).toHaveTextContent(
      'Too many attempts. Try again in a minute.',
    );
    expect(screen.queryByText(/check your inbox/i)).not.toBeInTheDocument();
  });

  it('shows any other error at the top of the form', async () => {
    registerAnswers(() => errorResponse(500, 'internal_error', 'Internal server error'));

    await signUp();

    expect(await screen.findByRole('alert')).toHaveTextContent('Internal server error');
    expect(screen.getByLabelText('Email')).not.toHaveAttribute('aria-invalid', 'true');
    expect(screen.getByLabelText('Password')).not.toHaveAttribute('aria-invalid', 'true');
    expect(screen.queryByText(/check your inbox/i)).not.toBeInTheDocument();
  });

  // Its colour is close to the sentence's, so the underline is what marks it as a link (WCAG 1.4.1)
  it('underlines the "Log in" link inside its sentence', async () => {
    server.use(meHandler(null));

    renderApp('/register');

    expect(await screen.findByRole('link', { name: 'Log in' })).toHaveClass('underline');
  });
});
