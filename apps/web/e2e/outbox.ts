import { setTimeout as sleep } from 'node:timers/promises';

import { RESEND_STUB_URL, type StubEmail } from './resend-stub';

const VERIFY_LINK = /\/verify-email\?token=[A-Za-z0-9_-]+/;
const RESET_LINK = /\/reset-password\?token=[A-Za-z0-9_-]+/;
// The worker polls the outbox table every 2 s
const WAIT_S = 10;
const POLL_MS = 200;

/** The newest email to `email` holding `link` that the worker has posted to the Resend stub, or null. */
async function newestTo(email: string, link: RegExp): Promise<StubEmail | null> {
  const response = await fetch(`${RESEND_STUB_URL}/emails`);
  if (!response.ok) throw new Error(`the Resend stub answered ${String(response.status)}`);
  const emails = (await response.json()) as StubEmail[];
  const address = email.toLowerCase();
  return (
    emails.findLast(
      (sent) => sent.to.some((to) => to.toLowerCase() === address) && link.test(sent.text),
    ) ?? null
  );
}

/** The `link` path from the newest email to `email` that holds one, waiting up to 10 s. */
async function linkTo(email: string, link: RegExp, kind: string): Promise<string> {
  const deadline = Date.now() + WAIT_S * 1000;
  let found = await newestTo(email, link);
  while (!found && Date.now() < deadline) {
    await sleep(POLL_MS);
    found = await newestTo(email, link);
  }
  if (!found) {
    throw new Error(`no ${kind} email to ${email} in the Resend stub after ${String(WAIT_S)} s`);
  }
  const path = link.exec(found.text)?.[0];
  if (!path) throw new Error(`the newest ${kind} email to ${email} (${found.id}) has no link`);
  return path;
}

/**
 * The `/verify-email?token=...` path from the newest email to `email` in the Resend stub
 * (e2e/resend-stub.ts) that holds one, waiting up to 10 s for the worker to deliver it.
 */
export async function verifyLink(email: string): Promise<string> {
  return linkTo(email, VERIFY_LINK, 'verify');
}

/** The `/reset-password?token=...` path, as `verifyLink` finds its own. */
export async function resetLink(email: string): Promise<string> {
  return linkTo(email, RESET_LINK, 'reset');
}
