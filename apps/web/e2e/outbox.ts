import { readdir, readFile } from 'node:fs/promises';
import { fileURLToPath } from 'node:url';

// The api, run from apps/backend, writes each email here as one .eml (OutboxMailer)
const OUTBOX = fileURLToPath(new URL('../../backend/.outbox/', import.meta.url));

const TO = /^To:\s*(.+)$/im;
const LINK = /\/verify-email\?token=[A-Za-z0-9_-]+/;

/**
 * The `/verify-email?token=...` path from the newest email to `email` in the dev outbox.
 * File names start with the UTC time, so the last one by name is the newest. The body is
 * 8bit, so the link is in the file as it was written.
 */
export async function verifyLink(email: string): Promise<string> {
  const names = (await readdir(OUTBOX))
    .filter((name) => name.endsWith('.eml'))
    .sort()
    .reverse();
  for (const name of names) {
    const message = await readFile(`${OUTBOX}${name}`, 'utf8');
    if (TO.exec(message)?.[1]?.trim().toLowerCase() !== email.toLowerCase()) continue;
    const link = LINK.exec(message)?.[0];
    if (!link) throw new Error(`the newest email to ${email} (${name}) has no verify link`);
    return link;
  }
  throw new Error(`no email to ${email} in ${OUTBOX}`);
}
