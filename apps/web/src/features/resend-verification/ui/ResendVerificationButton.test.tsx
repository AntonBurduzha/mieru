import { screen, within } from '@testing-library/react';
import { describe, expect, it } from 'vitest';

import {
  checkInbox,
  makeMe,
  meHandler,
  resendVerificationHandler,
  sitesHandlers,
  tooManyEmails,
} from '@/test/handlers';
import { renderApp } from '@/test/render';
import { server } from '@/test/server';

const SENT = 'Sent. Check your inbox.';
const TOO_MANY = 'Too many emails, try again later';

// The button as an unverified user meets it: in the banner of the app's shell, where a toast
// can show too
async function findResendButton(): Promise<HTMLElement> {
  const banner = (await screen.findByText(/verify your email/i)).closest('[role="status"]');
  if (!(banner instanceof HTMLElement)) throw new Error('the banner text is not inside a status');
  return within(banner).findByRole('button', { name: 'Resend the email' });
}

function unverifiedApp(handler: ReturnType<typeof resendVerificationHandler>) {
  server.use(meHandler(makeMe({ email_verified: false })), ...sitesHandlers([]), handler);
  return renderApp('/sites');
}

describe('the resend verification button', () => {
  it('posts once, then says the email was sent', async () => {
    const posts = { count: 0 };
    const { user } = unverifiedApp(resendVerificationHandler(checkInbox, posts));

    await user.click(await findResendButton());

    expect(await screen.findByText(SENT)).toBeInTheDocument();
    expect(posts.count).toBe(1);
    expect(screen.queryByText(TOO_MANY)).not.toBeInTheDocument();
  });

  it('says there were too many emails when the API answers 429', async () => {
    const posts = { count: 0 };
    const { user } = unverifiedApp(resendVerificationHandler(tooManyEmails, posts));

    await user.click(await findResendButton());

    expect(await screen.findByText(TOO_MANY)).toBeInTheDocument();
    expect(posts.count).toBe(1);
    expect(screen.queryByText(SENT)).not.toBeInTheDocument();
  });

  it('posts once when pressed twice while the first post is pending', async () => {
    const posts = { count: 0 };
    let release = () => {};
    const held = new Promise<void>((resolve) => {
      release = resolve;
    });
    const { user } = unverifiedApp(
      resendVerificationHandler(async () => {
        await held;
        return checkInbox();
      }, posts),
    );
    const button = await findResendButton();

    await user.dblClick(button);
    release();

    expect(await screen.findByText(SENT)).toBeInTheDocument();
    expect(posts.count).toBe(1);
  });
});
