# API surface

> Part of the [system design](README.md).

## Ingest

Public, on its own domain.

| Method | Path | Notes |
|---|---|---|
| POST | `/api/event` | Body below, with any content type (the tracker sends `text/plain`, which needs no CORS preflight). `202` with an empty body when well formed, kept or dropped; a dropped event carries `X-Mieru-Dropped: <reason>`. `400 invalid_event` when not, with the fixed message `Malformed event` and no echo of the input. `Access-Control-Allow-Origin: *`, set by Caddy. Never sets a cookie |
| GET, HEAD | `/js/p.js` | The tracking script, from memory. `Content-Type: text/javascript; charset=utf-8`, `Cache-Control: public, max-age=86400`, `Vary: Accept-Encoding`, gzipped when `Accept-Encoding` takes gzip ([tracker.md](tracker.md), "Serving it"). `404 not_found` when no script was built. Never sets a cookie |
| GET | `/health` | Liveness: answers while the process runs |
| GET | `/health/ready` | Readiness: checks Redis. Postgres isn't checked, because ingest doesn't start without it ([write-path.md](write-path.md), "The caches") |
| GET | `/version` | The image's git commit |

```json
{ "n": "pageview", "d": "example.com", "u": "https://example.com/pricing?utm_source=hn",
  "r": "https://news.ycombinator.com/", "p": { "plan": "pro" } }
```

`n` name, `d` site domain, `u` full URL (`http://` or `https://`), `r` optional referrer, `p` optional properties, string values only (the tracker converts numbers). Unknown keys are ignored. The limits are in [conventions.md](../conventions.md), "Ingest, the public edge". The server sets the timestamp; client clocks are not trusted.

## Dashboard API

Caddy routes `mieru.example/api/v1/...` to `api` on the dashboard's origin, so there is no CORS config.

| Area | Endpoints |
|---|---|
| Auth | `POST /auth/register`, `/auth/login`, `/auth/logout`, `/auth/verify-email`, `/auth/resend-verification`; `GET /me` |
| Sites | `GET/POST /sites`, `GET/PATCH/DELETE /sites/{id}`, `GET /sites/{id}/verify` |
| Stats | `GET /sites/{id}/stats/aggregate`, `/timeseries`, `/breakdown`, `/realtime` |
| Goals *(after MVP)* | `GET/POST /sites/{id}/goals`, `DELETE /goals/{id}` |
| Sharing *(after MVP)* | `POST /sites/{id}/shared-links`; `GET /share/{slug}/stats/...` (no login, read-only) |
| Billing *(after MVP)* | `GET /billing/usage`, `POST /billing/checkout`, `POST /billing/portal`, `POST /billing/webhook`. Stripe Checkout and webhooks, so no card data reaches Mieru |
| Alerts *(after MVP)* | `GET/POST /sites/{id}/alerts`, `GET/POST /channels`, `POST /channels/{id}/verify` |
| Tokens *(after MVP)* | `GET/POST /tokens`, `DELETE /tokens/{id}`: the API tokens of MCP and the Stats API |
| MCP *(after MVP)* | `POST /mcp`, outside `/api/v1`; see "MCP" below |

**Conventions.** JSON, with one error shape: `{"error": {"code", "message", "details"}}`. A site the user cannot access returns `404`, not `403`, so ids cannot be probed.

**Auth model.** A server-side session behind an opaque `HttpOnly` cookie, not JWTs, so a session can be revoked at once; the cost is one cached lookup per request. The controls (token, cookie, lifetime, limits, CSRF) are in [conventions.md](../conventions.md), "Authentication and sessions". The Origin check runs inside the request-id middleware, so its `403 bad_origin` carries `X-Request-Id`.

**Public routes.** All routes need a session except `/health`, `/health/ready`, `/health/pipeline` (stream length and age, no tenant data; [observability.md](observability.md)), `/api/v1/version`, the OpenAPI docs and `/api/v1/auth/*`. `tests/integration/test_tenant_isolation.py` expects `401` from every other route without a cookie.

## Auth endpoints

Under `/api/v1`.

| Request | Response |
|---|---|
| `POST /auth/register {email, password}` | `202 {"status": "check_inbox"}` for a new and a known email alike. A new email gets a user, a personal organization named after the address's local part, an `owner` membership, and a link `{APP_BASE_URL}/verify-email?token=<token>` (24 h, single use). A known unverified email gets one more link, carrying this registration's password; the account doesn't change. A verified one gets a "you already have an account" email. Each email is queued in `outbox_emails` in the one commit of the account and its link, and the worker sends it, so a registration is all or nothing. Past 3 registrations of one email in an hour, from any IP, nothing is sent or stored. `429 rate_limited` from the 6th registration in an hour from one IP. `422 validation_failed` for an invalid email or a password under 10 characters (`details.reason` `too_short`), common (`too_common`) or over 1,024 |
| `POST /auth/resend-verification` | `202 {"status": "check_inbox"}`, and a new verify link is queued in the one commit with its `outbox_emails` row; it carries the account's current password hash, so opening it verifies and keeps the password. Counted under the register limit of the user's address (`rl:register-email`) before any other check: from the 4th email of either kind to one address in an hour, `429 rate_limited`. `409 conflict` "Your email is already verified"; `401 unauthorized` without a session |
| `POST /auth/verify-email {token}` | `200 {"status": "verified"}`. The account takes the password of the registration that sent this link, the user's other links stop working, and every session opened before it ends (log in again). `400 invalid_token` when the token is unknown, used or expired |
| `POST /auth/forgot-password {email}` | `202 {"status": "check_inbox"}` for a known and an unknown email alike; the email is validated, stripped and lowercased as in registration. A known one, verified or not, gets a link `{APP_BASE_URL}/reset-password?token=<token>` (1 h, single use), its token and its `outbox_emails` row (expiring with the link) in one commit; an unknown one stores nothing. Past 3 requests for one email in an hour, from any IP, known or not, nothing is stored, with the same `202`. `429 rate_limited` from the 6th request in an hour from one IP. `422 validation_failed` for a malformed email |
| `POST /auth/reset-password {token, password}` | `200 {"status": "password_reset"}`, and no cookie: the user logs in with the new password. The account takes the new password, an unverified one becomes verified (its verify links then open nothing), the link is marked used and the user's other reset links are deleted, every session ends at once, and the address's login counter of the hour (`rl:login-email`) is deleted, so wrong guesses before the reset don't refuse the new password. Checked in this order: the password (`422 validation_failed`, `details.reason` as in registration, a refused one uses up neither the limit nor the link), then `429 rate_limited` from the 6th attempt in an hour from one IP, then the link: `400 invalid_token` when it is unknown, used, expired, of the verify kind, or older than another password change |
| `POST /auth/login {email, password}` | `200` with the `/me` body and `Set-Cookie: mieru_session=<token>; HttpOnly; SameSite=Lax; Path=/; Max-Age=2592000` (`Secure` per `SESSION_COOKIE_SECURE`). `401 unauthorized` "Invalid email or password" for a wrong password and an unknown email alike. An unverified user can log in |
| `POST /auth/logout` | `204`, and the cookie is cleared, with or without a session |
| `GET /me` | `200 {"id", "email", "email_verified", "organizations": [{"id", "name", "role"}]}`; `401 unauthorized` without a session |

**Who is calling.** `mieru.api.deps.current_session` (its alias `CurrentUser`) reads only the `mieru_session` cookie, never a query string or a header. `mieru.services.auth.authenticate` hashes the token and reads `auth:{token_hash}` from Redis; on a miss, it reads a live `auth_sessions` row and caches the user id for 60 s, or for the time the session has left when that is shorter. Logout deletes the row and the cache key, so the next request gets `401`; verifying an email and resetting the password do so for all the user's sessions, after the commit. After writing a cache key, `authenticate` re-reads the row and deletes the key if a logout committed meanwhile, so a revoked session is never cached.

**Why the register rules.** A verify link sets its registration's password (`email_tokens.password_hash`, one conditional `UPDATE`): only the inbox owner can open it, so a stranger who registered first keeps nothing. The per-email limit (`rl:register-email:{sha256(email)[:16]}:{hour}`) stops a sender with many IPs flooding an inbox; its silent `202` hides that the address was registered. Resending a link counts under the same key, so the two together send at most 3 emails an hour to an inbox; over it, resending answers `429`, since its caller is logged in as the address's owner.

**Why the reset rules.** Asking for a link answers the same `202` whether the address has an account or is over its limit, so the endpoint tells nobody which addresses are registered; only the per-IP limit (`rl:reset:{client_key}:{hour}`) answers `429`. The per-email limit (`rl:reset-email:{sha256(email)[:16]}:{hour}`) is counted before the address is looked up, so a known and an unknown one are limited alike. Both keys are apart from registration's, so sign-ups for an address never block its reset. The token carries the account's password hash when it was asked for, and the reset is one `UPDATE users ... WHERE id = :id AND password_hash = :that_hash` (`repositories.users.reset_user_password`): a link works once, of two opened at once only the first counts, and any later password change kills it, with no other lock. The user row is written before the token rows, as in a verify, so the two can't deadlock; argon2 runs only once the link is found usable. Setting the password has its own per-IP counter (`rl:reset-confirm:{client_key}:{hour}`), counted only for an acceptable password, so asking for links never uses it up. A reset verifies an unverified account, since the link proves the inbox as a verify link does; otherwise a later click on an old verify link would put back that registration's password. A known address costs two INSERTs more than an unknown one; with 3 tries an hour per address and 5 per IP there is nothing to average.

**Password hashing.** argon2id with `time_cost=2`, `memory_cost=19456` (19 MiB), `parallelism=1`, behind `asyncio.Semaphore(4)` in a worker thread: at most 76 MiB hashes at once in the 384 MiB api container, which the 64 MiB default wouldn't allow.

**Email.** The api never sends: `services.auth.register`, `resend_verification` and `request_password_reset` render the email with `mieru.core.email.render_email` (Jinja2 templates in `src/mieru/templates/email/`, an HTML version in the web app's dark theme and a plain-text one with the same link) and insert an `outbox_emails` row (`repositories.outbox_emails.insert_outbox_email`, with the link's expiry as the row's `expires_at`) before its one commit, and the worker delivers it within a few seconds ([data-model.md](data-model.md), "Outbox emails"). The worker sends through the `mieru.core.email.Mailer` protocol, `send(email, *, idempotency_key) -> str`, with the row's id as the key; it returns the provider's id. The only mailer is `ResendMailer`, which the worker builds at startup when `RESEND_API_KEY` is set: it posts to `/emails` on an httpx client whose base URL is `RESEND_BASE_URL` (Resend's API by default; a stub of it in the tests), with both versions and `Idempotency-Key`, so a re-send after a crash replays the first answer instead of a second email; a non-2xx, a send over 10 s in all, a transport error or a 2xx without an `id` raises `EmailUnavailable` with only the status, the error's class name or `invalid_response`, never Resend's body, so each counts as an attempt. Without a key the worker sends nothing, and each row stays `pending` with its body and html; once a key is set, a row at its `expires_at` (1 h after queueing for a reset link, 24 h for the others) fails as `expired` unsent. In production only the worker gets the key and `EMAIL_FROM` (`hello@` the domain) from the compose file; the rehearsal has no key; setting up the domain: `ops/docs/email.md`.

**Logs** carry ids only: `user_registered`, `email_verified`, `login_succeeded`, `login_failed` (`reason`), `login_rate_limited` (`scope`: `ip` or `email`), `register_rate_limited` (`scope`: `ip` or `email`), `verification_resent` (`user_id`), `resend_rate_limited` (`user_id`), `password_reset_requested` (`user_id`), `password_reset_ignored` (`reason`: `unknown_email`), `reset_rate_limited` (`scope`: `ip`, `email` or `confirm`), `password_reset` (`user_id`), `logged_out`; from the worker, `email_sent` (`outbox_id`, `user_id`, `provider_id`), `email_retry` (`outbox_id`, `attempts`, `error`) and `email_failed` (`outbox_id`, `user_id`, `error`). Never an email address, a subject, a body or its HTML, a password, a token or an IP.

## Sites endpoints

Under `/api/v1`, every one with a session. The domain rules are in [conventions.md](../conventions.md), "Shared interfaces".

| Request | Response |
|---|---|
| `GET /sites` | `200` with the sites of every organization the caller belongs to, oldest first: `[{"id", "organization_id", "domain", "timezone", "status", "created_at", "snippet"}]` |
| `POST /sites {domain, timezone?}` | `201` with the site. It goes to the caller's own organization, the oldest one they own; `timezone` defaults to `UTC`. `422 invalid_domain` for a domain that isn't one hostname, `422 validation_failed` for an unknown timezone, `409 conflict` for a domain any organization holds, `403 forbidden` "Verify your email to add a site" for an unverified user |
| `GET /sites/{site_id}` | `200` with the site; `404` |
| `PATCH /sites/{site_id} {domain?, timezone?}` | `200` with the site; only the fields given change. The same `422` and `409` as `POST`; `404` |
| `DELETE /sites/{site_id}` | `204`; `404`. The site's ClickHouse rows stay until account deletion's cleanup *(after MVP)*; ids are never reused, so no later site reaches them, and re-adding the domain gives an empty dashboard |
| `GET /sites/{site_id}/verify` | `200 {"installed": bool}`: has any event reached ClickHouse (`mieru.stats.events.has_events`, one granule through the sort key, as the read-only user); `404`; `503 stats_unavailable` while ClickHouse is busy or unreachable |

- **Who may do what.** Reading needs a membership in the site's organization, and a change or a delete needs the `owner` role. Anything else answers `404 not_found`. A `site_id` outside 1 to 2^31-1 answers `422`.
- **The snippet** is the two lines of [tracker.md](tracker.md), "The snippet", with the site's domain and `INGEST_BASE_URL`, so one web build shows the right ingest host everywhere.
- **Ingest follows within a second:** after a change commits, the service runs `INCR sites:version`, which ingest reads every second ([write-path.md](write-path.md), "The caches"). If the `INCR` fails, the request answers `500`, the change stands, and ingest sees it on its 30 s reload.
- **Logs** carry ids only: `site_created` (`site_id`, `organization_id`), `site_updated`, `site_deleted` (`site_id`).

## Stats endpoints

Under `/api/v1`. Any member of the site's organization may read; how they read ClickHouse is in [read-path.md](read-path.md).

| Request | Response |
|---|---|
| `GET /sites/{site_id}/stats/aggregate?period&from&to&metrics&filters&compare` | `200 {"results": {"visitors": {"value": 120, "change": 12}, ...}}`, the metrics in the order asked; `change` is `null` without `compare`. Default metrics `visitors,visits,pageviews,bounce_rate,visit_duration` |
| `GET /sites/{site_id}/stats/timeseries?period&from&to&metrics&filters&interval&compare` | `200 {"results": [{"date": "2026-11-01", "visitors": 10}, ...]}`, one point per bucket, oldest first, zeros included, each carrying only the metrics asked; with `compare`, also `"comparison": [{"date": "2026-10-02", "visitors": 8}, ...]`, absent without it. Default metric `visitors`; `interval` defaults to `hour` up to 2 days and `day` beyond |
| `GET /sites/{site_id}/stats/breakdown?property&period&from&to&metrics&filters&limit&page` | `200 {"results": [{"source": "Google", "visitors": 30}, ...], "next_page": 2}`: one page of the property's values in the order of [read-path.md](read-path.md), "Breakdowns". Each row carries its property and only the metrics asked; `next_page` only when more rows follow; a page past the end is `{"results": []}`. Default metric: the one that orders the rows |
| `GET /sites/{site_id}/stats/realtime` | `200 {"visitors": 7}`: unique visitors with an event in the last 5 minutes. No parameters, no filters |

| Parameter | Values |
|---|---|
| `period` | `today`, `yesterday`, `7d`, `30d` (the default), `month`, `12mo`, `custom` (with `from` and `to` as `YYYY-MM-DD`, inclusive, in the site's timezone, at most 366 days) |
| `metrics` | comma list of `visitors`, `visits`, `pageviews`, `events`, `bounce_rate`, `visit_duration`; repeats dropped |
| `property` (breakdown, required) | `source`, `utm_source`, `utm_medium`, `utm_campaign`, `page`, `entry_page`, `exit_page`, `country`, `device`, `browser`, `os`; the metrics each takes are in [read-path.md](read-path.md), "Breakdowns" |
| `filters` | `property==value` pairs joined by `;`, for example `source==Google;country==DE`: equality only, each property once, a value of at most 2,000 characters, empty parts ignored. Properties: the eleven of `property` |
| `interval` (timeseries) | `hour`, `day` |
| `compare` (aggregate, timeseries) | `previous_period`, or absent for no comparison |
| `limit`, `page` (breakdown) | `limit` 1-100 (default 10), `page` 1-1000 (default 1) |

- **`503 stats_unavailable`** when ClickHouse is busy or unreachable ([read-path.md](read-path.md), "Limits and errors"). Logged as `stats_unavailable` with the ClickHouse error `code`, or none when no answer came.
- **`422 validation_failed`** with `details.reason`: `unknown_metric`, `malformed_filter`, `unknown_filter`, `duplicate_filter`, `filter_too_long`, `dates_required` (`custom` without both dates), `dates_without_custom`, `from_after_to`, `range_too_long` (over 366 days), `interval_too_fine` (`hour` over more than 2 days), `property_required` (a breakdown without `property`), `unsupported_metric` (a metric the property can't be broken down by).
- **FastAPI's own `422`** for an unknown `period`, `interval`, `property` or `compare`, a `limit` or `page` out of range, or a date that isn't `YYYY-MM-DD` or falls outside 1970-01-01 to 2105-12-31 (what ClickHouse's `DateTime` holds).
- **Cached** in Redis, after the membership check ("The cache" in read-path.md).
- **The comparison** (`compare=previous_period`) measures the range up to today against as many days just before it: `30d` against the 30 days before, `today` against yesterday, `month` on the 23rd against the 23 days before the 1st, a past custom range against the same length before it. A range that would reach back before 1970-01-01 has none. How the previous period is cut and counted is in [read-path.md](read-path.md), "Aggregate and timeseries".
- **`change`**: for `visitors`, `visits`, `pageviews`, `events`, the whole percent of the previous count (`12` is up 12 %), `null` when that was 0; for `bounce_rate` the difference in points and for `visit_duration` in seconds, `null` when the previous period had no visits. Every `change` is `null` without `compare` or without a previous period.
- **`comparison`**: the previous period's buckets at the same interval, whole days, oldest first, zeros included, each with its own `date` and the metrics asked. It pairs with `results` by index and is shorter when the range runs past today; `[]` without a previous period.

## MCP *(after MVP)*

A read-only [Model Context Protocol](https://modelcontextprotocol.io/specification) server, so an AI assistant (Claude, ChatGPT, Cursor) can answer questions about a site's traffic. Two tasks build it, in the order of [roadmap.md](../roadmap.md), "After the MVP".

- **Transport.** Stateless Streamable HTTP at `POST /mcp` in the `api` service, which Caddy routes on the dashboard's origin. Not stdio, which runs only on the user's own machine.
- **Tools.** `list_sites`, then one tool per stats endpoint: `get_aggregate`, `get_timeseries`, `get_breakdown`, `get_realtime`, with the parameters of "Stats endpoints". Each calls the same function of `mieru.services.stats`, so the membership check, the cache and the validation rules hold as they are. Why four tools and not one `query_stats`: the endpoints differ in their parameters, and a typed schema per tool is easier for the model to fill in correctly. No tool changes anything.
- **Auth, step 1: API tokens.** A user creates a token on a settings page and sends it as `Authorization: Bearer`. A token can only read, carries its user's memberships, is shown once and stored as a hash like a session, and a revoked one fails on the next call. Claude Code and Cursor take a header, so this step serves them. The same tokens are the Stats API's keys (D8).
- **Auth, step 2: OAuth 2.1 with PKCE.** The discovery metadata, `/authorize` with login and consent, `/token` with refresh, and Client ID Metadata Documents, so claude.ai and ChatGPT connectors work. Its own task, being the larger and more sensitive.
- **Budget.** An hourly budget of MCP calls per organization, a Redis counter like the login limiter, answering a tool error once it runs out.
- **Logs** carry ids only: `mcp_call` (`tool`, `site_id`). Never a prompt, a parameter value or a token.

The MCP Python SDK's API (stateless HTTP inside FastAPI, its auth hooks) is checked when each task's spec is written.
