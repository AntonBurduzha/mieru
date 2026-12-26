import { setTimeout as sleep } from 'node:timers/promises';

import { RESEND_STUB_URL, type StubEmail } from './resend-stub';

const LINK = /\/verify-email\?token=[A-Za-z0-9_-]+/;
// The worker polls the outbox table every 2 s
const WAIT_S = 10;
const POLL_MS = 200;

/** The newest email to `email` the worker has posted to the Resend stub, or null. */
async function newestTo(email: string): Promise<StubEmail | null> {
  const response = await fetch(`${RESEND_STUB_URL}/emails`);
  if (!response.ok) throw new Error(`the Resend stub answered ${String(response.status)}`);
  const emails = (await response.json()) as StubEmail[];
  const address = email.toLowerCase();
  return emails.findLast((sent) => sent.to.some((to) => to.toLowerCase() === address)) ?? null;
}

/**
 * The `/verify-email?token=...` path from the newest email to `email` in the Resend stub
 * (e2e/resend-stub.ts), waiting up to 10 s for the worker to deliver it.
 */
export async function verifyLink(email: string): Promise<string> {
  const deadline = Date.now() + WAIT_S * 1000;
  let found = await newestTo(email);
  while (!found && Date.now() < deadline) {
    await sleep(POLL_MS);
    found = await newestTo(email);
  }
  if (!found) throw new Error(`no email to ${email} in the Resend stub after ${String(WAIT_S)} s`);
  const link = LINK.exec(found.text)?.[0];
  if (!link) throw new Error(`the newest email to ${email} (${found.id}) has no verify link`);
  return link;
}
