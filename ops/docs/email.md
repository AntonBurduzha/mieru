# Email

Sign-up sends one email: the link that verifies the address. The api never sends it itself: it stores the email in Postgres (`outbox_emails`) with the account, and the `worker` sends it through [Resend](https://resend.com) within a few seconds, from `hello@<domain>`. An email Resend doesn't take is retried for about two hours, then marked `failed`. Each row keeps its status as the email's delivery record. Every email goes as HTML in the web app's dark theme with a plain-text version beside it, both rendered from the Jinja2 templates in `apps/backend/src/mieru/templates/email/` (a shared `layout.html`, then `<kind>.html` and `<kind>.txt`).

Without `RESEND_API_KEY` (locally, and in the rehearsal) the worker sends nothing: each email stays `pending` in `outbox_emails`, its link in `body` (the text) and `html`.

## Set up the domain

Once per domain:

1. Create a Resend account at resend.com, and in it, Domains, Add Domain: `<domain>`, in an EU region.
2. Resend lists the DNS records the domain needs: DKIM (a TXT record), and SPF and the return path (an MX and a TXT record on a `send` subdomain). Add each, as listed, in Cloudflare, proxy status **DNS only**.
3. Back in Resend, Verify DNS Records. The domain turns **Verified**, which can take a few minutes after the records are in.

## The API key

1. In Resend, API Keys, Create API Key: name `mieru-prod`, permission **Sending access**, domain `<domain>`. A key limited this way can only send from that domain: it can't read or change the account.
2. Paste it into the store's `/server` folder as `RESEND_API_KEY` (Infisical, `mieru-prod`, `prod`, `/server`). Resend shows the key once; nowhere else keeps it.
3. Check the store, on the Mac:

   ```bash
   ops/secrets.sh check    # secrets: server complete
   ```

So put the key in the store before the first deploy of the release that brings email, the merge of the outbox included: every deploy from then on needs the name, and without it `server-env.sh` prints `server-env: RESEND_API_KEY is missing` and the deploy stops before it changes anything. The server gets a new value at the next deploy ([secrets.md](secrets.md#everyday-tasks)).

The sender, `Mieru <hello@<domain>>`, is set in `compose.prod.yaml` from `MIERU_DOMAIN`, so it needs no value in the store.

## Check it

### Locally

Locally the worker sends through Resend only with a real key; without one, catch the emails with the Resend stub, or read the link from Postgres (both below).

With a key for a verified domain, in the repository's root `.env` (gitignored; never in `.env.example`):

```bash
RESEND_API_KEY=<the key>
EMAIL_FROM=Mieru <hello@<domain>>
```

Before the first worker with a real key, settle the local backlog: every sign-up without a key left a `pending` row, and a worker with a key sends every pending row it finds. A row past its `expires_at` (24 h after queueing for a verify email, 1 h for a password reset) fails as `expired` unsent; this marks the younger ones failed too, so no test address gets a real email:

```bash
docker compose up -d
docker compose exec postgres psql -U mieru -d mieru -c \
  "UPDATE outbox_emails SET status = 'failed', body = NULL, html = NULL, last_error = 'local_backlog' WHERE status = 'pending'"
```

Then the stack, each in its own terminal from the repository's root:

```bash
uv run --directory apps/backend alembic upgrade head    # once, after pulling a migration
uv run --directory apps/backend uvicorn --factory mieru.api.app:create_app --port 8000
uv run --directory apps/backend python -m mieru.worker    # startup_complete ... mailer=resend
pnpm --dir apps/web dev
```

1. Open `http://localhost:3000/register` and sign up with your own address.
2. Within a few seconds the worker logs `email_sent` with the row's `outbox_id` and Resend's `provider_id`, and the email is in your inbox (check the spam folder the first time).
3. Open its link and click "Confirm": the page goes on to the login page, where your password logs you in with no "Verify your email" banner.
4. Log out, click "Forgot password?" under "Sign in", enter the same address and click "Send the link": the page says "Check your inbox", and the worker logs `email_sent` again.
5. The email's subject is "Reset your Mieru password"; it says the link works for 1 hour and that ignoring it keeps the password, with a button and the plain link under it. Open the link within the hour, type a new password and click "Save the password": the page goes on to the login page, which says "Your password is changed. Sign in with the new one."
6. The new password logs you in; the old one gets "Invalid email or password". Opening the same link again and saving says "This link is invalid or has expired."

The pytest tests mock Resend, and the worker Playwright starts for the journeys runs with a dummy key and `RESEND_BASE_URL` at a stub of Resend's API, so neither sends through the key in `.env`. Any other worker on the same database does: the journeys use the local `mieru` database, so while a worker with a real key runs, don't run `pnpm --dir apps/web test:e2e`, or it sends the journeys' emails to their made-up addresses. The other way round, a journey run's worker delivers every local pending row to the stub, which forgets them when it stops: read a link you need from Postgres (below) before running the journeys.

To run without a key, comment out `RESEND_API_KEY` in `.env`. An empty `RESEND_API_KEY=` on the command line doesn't turn it off: the settings ignore empty values (`env_ignore_empty`), so the one in `.env` still applies.

To see the emails as a mail client shows them, without a real key, run the stub of Resend's API that Playwright uses as a local mail catcher. Each in its own terminal from the repository's root, with the api and the web app as above:

```bash
node apps/web/e2e/resend-stub.ts    # resend stub on http://127.0.0.1:3101
RESEND_API_KEY=re_stub RESEND_BASE_URL=http://127.0.0.1:3101 uv run --directory apps/backend python -m mieru.worker
```

The stub keeps the emails in memory. The worker logs `startup_complete ... mailer=resend` and, after a sign-up or a "Forgot password?", `email_sent`. Open `http://127.0.0.1:3101`: the emails posted so far, newest first, each with its address, subject and time, its HTML as a mail client renders it, and its text under it. A link in the HTML opens in a new tab, so the verification and reset links work from there. Stopping the stub forgets the emails. Playwright reuses a stub already listening on 3101, so a journey run while it's up adds its emails to the page.

Without a key the worker logs `mailer=none` and sends nothing. The newest link to an address is in its pending row:

```bash
docker compose exec postgres psql -U mieru -d mieru -c \
  "SELECT body FROM outbox_emails WHERE to_email = '<address>' AND status = 'pending' ORDER BY created_at DESC LIMIT 1"
```

### On the server

After the deploy, sign up at `https://<domain>/register` with your own address, then on the server:

```bash
docker compose -f compose.prod.yaml logs worker | grep -m1 '"mailer"'    # startup_complete ... "mailer": "resend"
docker compose -f compose.prod.yaml logs worker | grep email_sent | tail -n 1
```

The email arrives within seconds, and its link verifies the account. Resend's dashboard, Emails, shows it as Delivered.

## An email that didn't arrive

The last emails and their state:

```bash
docker compose -f compose.prod.yaml exec postgres psql -U mieru -d mieru -c \
  "SELECT id, status, attempts, last_error, next_attempt_at, sent_at, provider_id FROM outbox_emails ORDER BY created_at DESC LIMIT 10"
```

- `pending` with a `last_error`: Resend didn't take it, and the worker tries again at `next_attempt_at`. The worker logs `email_retry` with the same error.
- `failed` with `last_error` `expired`: the worker claimed the row at or after its `expires_at`, when the link in it had expired, so it went unsent. A row lives as long as its link: 24 h for a verify email (and for "you already have an account"), 1 h for a password reset, so a reset email that waits out an hour of Resend failures is dropped. The user asks for a new link.
- `failed`: eight attempts failed. Its `last_error` says why: an `http_4xx` is Resend refusing it (a wrong key, a key for another domain, a sender outside the verified domain), and Resend's dashboard shows the refused request with its reason; `http_429` is Resend's rate limit; an `http_5xx` or an error class name such as `ConnectTimeout`, or `TimeoutError` for a send over 10 s, is Resend out of reach; `invalid_response` is a 2xx without an email id. The user can ask for a new link once they log in.
- `sent`, but nothing in the inbox: find the email in Resend's dashboard by the row's `provider_id`, which shows whether the receiving server took it.

The logs never hold an address, a subject or a link: only ids, statuses and error names. The table keeps each row's address and subject as the delivery record, and a sent or failed row keeps no body or html, so its link is gone.
