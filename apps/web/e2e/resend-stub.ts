import { randomUUID } from 'node:crypto';
import { createServer, type IncomingMessage, type ServerResponse } from 'node:http';

// Playwright's worker posts here (RESEND_BASE_URL), so a journey never reaches Resend; run alone,
// it is a local mail catcher with the emails on http://127.0.0.1:3101 (ops/docs/email.md)
export const RESEND_STUB_PORT = 3101;
export const RESEND_STUB_URL = `http://127.0.0.1:${String(RESEND_STUB_PORT)}`;

export interface StubEmail {
  id: string;
  from: string;
  to: string[];
  subject: string;
  text: string;
  html: string;
  receivedAt: string;
}

type Posted = Omit<StubEmail, 'id' | 'receivedAt'>;

const emails: StubEmail[] = [];
const byKey = new Map<string, StubEmail>();

interface Answer {
  status: number;
  body: unknown;
  replayed?: boolean;
  /** A page instead of JSON */
  page?: string;
}

async function readJson(request: IncomingMessage): Promise<Posted> {
  const chunks: Buffer[] = [];
  for await (const chunk of request) chunks.push(chunk as Buffer);
  return JSON.parse(Buffer.concat(chunks).toString('utf8')) as Posted;
}

function escapeHtml(value: string): string {
  return value
    .replaceAll('&', '&amp;')
    .replaceAll('<', '&lt;')
    .replaceAll('>', '&gt;')
    .replaceAll('"', '&quot;')
    .replaceAll("'", '&#39;');
}

/** Every email kept, newest first, each as its mail client would show it, then its text. */
function inbox(): string {
  const items = emails.toReversed().map((email) => {
    // Links open in a new tab; the sandbox runs no script from the email
    const srcdoc = escapeHtml(`<base target="_blank">${email.html}`);
    return `<article>
<p><b>${escapeHtml(email.subject)}</b><br>to ${escapeHtml(email.to.join(', '))} at ${email.receivedAt}</p>
<iframe sandbox="allow-popups allow-popups-to-escape-sandbox" srcdoc="${srcdoc}"></iframe>
<pre>${escapeHtml(email.text)}</pre>
</article>`;
  });
  return `<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>Resend stub (${String(emails.length)})</title>
<style>
body { font: 14px system-ui, sans-serif; margin: 24px auto; max-width: 720px; }
article { border-top: 1px solid #ccc; padding: 12px 0; }
iframe { width: 100%; height: 520px; border: 1px solid #ccc; }
pre { white-space: pre-wrap; background: #f6f7f9; padding: 12px; }
</style>
</head>
<body>
<h1>Emails posted to the Resend stub</h1>
${items.join('\n') || '<p>None yet. Reload after a sign-up.</p>'}
</body>
</html>`;
}

/**
 * Resend's `POST /emails`, in memory: each email gets an id, and the same `Idempotency-Key`
 * again answers the first id with `idempotent-replayed`, as Resend does, instead of a second
 * email. `GET /emails` gives every email kept, oldest first, for `verifyLink`; `GET /` shows
 * them in a browser.
 */
async function reply(request: IncomingMessage): Promise<Answer> {
  const path = new URL(request.url ?? '/', RESEND_STUB_URL).pathname;
  if (path === '/' && request.method === 'GET') return { status: 200, body: null, page: inbox() };
  if (path !== '/emails') return { status: 404, body: { message: 'not found' } };
  if (request.method === 'GET') return { status: 200, body: emails };
  if (request.method !== 'POST') return { status: 405, body: { message: 'method not allowed' } };
  let body: Posted;
  try {
    body = await readJson(request);
  } catch {
    return { status: 422, body: { message: 'invalid JSON' } };
  }
  const key = request.headers['idempotency-key'];
  const first = typeof key === 'string' ? byKey.get(key) : undefined;
  if (first) return { status: 200, body: { id: first.id }, replayed: true };
  const email = { ...body, id: randomUUID(), receivedAt: new Date().toISOString() };
  emails.push(email);
  if (typeof key === 'string') byKey.set(key, email);
  return { status: 200, body: { id: email.id } };
}

function send(response: ServerResponse, { status, body, replayed, page }: Answer): void {
  if (page !== undefined) {
    response.writeHead(status, { 'Content-Type': 'text/html; charset=utf-8' });
    response.end(page);
    return;
  }
  response.writeHead(status, {
    'Content-Type': 'application/json',
    ...(replayed ? { 'idempotent-replayed': 'true' } : {}),
  });
  response.end(JSON.stringify(body));
}

// Run as `node e2e/resend-stub.ts` by Playwright's webServer; imported, it only gives the URL
if (import.meta.main) {
  createServer((request, response) => {
    void reply(request).then((answer) => {
      send(response, answer);
    });
  }).listen(RESEND_STUB_PORT, '127.0.0.1', () => {
    console.log(`resend stub on ${RESEND_STUB_URL}`);
  });
}
