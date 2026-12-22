# API surface

> Part of the [system design](README.md).

**Ingest** (public, on its own domain)

| Method | Path | Notes |
|---|---|---|
| POST | `/api/event` | Body below, with any content type (the tracker sends `text/plain`, which needs no CORS preflight). `202` with an empty body when well formed, kept or dropped; a dropped event carries `X-Mieru-Dropped: <reason>`. `400 invalid_event` when not, with the fixed message `Malformed event` and no echo of the input. `Access-Control-Allow-Origin: *`, set by Caddy. Never sets a cookie |
| GET, HEAD | `/js/p.js` | The tracking script, from memory. `Content-Type: text/javascript; charset=utf-8`, `Cache-Control: public, max-age=86400`, `Vary: Accept-Encoding`, gzipped when `Accept-Encoding` takes gzip ([tracker.md](tracker.md), "Serving it"). `404 not_found` when no script was built. Never sets a cookie |
| GET | `/health` | Liveness: answers while the process runs |
| GET | `/health/ready` | Readiness: checks Redis. Postgres isn't checked, because ingest doesn't start without it ([write-path.md](write-path.md), "The caches") |
| GET | `/version` | The git commit the image was built from |

```json
{ "n": "pageview", "d": "example.com", "u": "https://example.com/pricing?utm_source=hn",
  "r": "https://news.ycombinator.com/", "p": { "plan": "pro" } }
```

`n` name, `d` site domain, `u` full URL (`http://` or `https://`), `r` optional referrer, `p` optional properties. Property values are strings: the tracker converts numbers. Unknown keys are ignored. The limits are in [conventions.md](../conventions.md) section 7.2. The timestamp is set by the server; client clocks are not trusted.

**Dashboard API** (same origin as the dashboard: Caddy routes `mieru.example/api/v1/...` to `api`)

| Area | Endpoints |
|---|---|
| Auth | `POST /auth/register`, `/auth/login`, `/auth/logout`, `/auth/verify-email`; `GET /me` |
| Sites | `GET/POST /sites`, `GET/PATCH/DELETE /sites/{id}`, `GET /sites/{id}/verify` (has any event arrived?) |
| Stats | `GET /sites/{id}/stats/aggregate`, `/timeseries`, `/breakdown`, `/realtime`. Common parameters: `period` (`from`/`to` with `custom`), `metrics`, `property`, `filters`, `limit`, `page` |
| Goals *(after MVP)* | `GET/POST /sites/{id}/goals`, `DELETE /goals/{id}` |
| Sharing *(after MVP)* | `POST /sites/{id}/shared-links`; `GET /share/{slug}/stats/...` (no login, read-only) |
| Billing *(after MVP)* | `GET /billing/usage`, `POST /billing/checkout`, `POST /billing/portal`, `POST /billing/webhook` |
| Alerts *(after MVP)* | `GET/POST /sites/{id}/alerts`, `GET/POST /channels`, `POST /channels/{id}/verify` |

**Conventions:** JSON; one error shape `{"error": {"code", "message", "details"}}`; a site the user cannot access returns `404`, not `403`, so ids cannot be probed.

**Auth model:** a server-side session behind an opaque `HttpOnly` cookie ([decision 12](decisions.md)); the controls (token, cookie, lifetime, limits, CSRF) are in [conventions.md](../conventions.md) section 7.3. Caddy serves the dashboard and its API from one origin, so the dashboard API has no CORS configuration.

**Auth endpoints** (built in T16, under `/api/v1`; the rules behind them: [conventions.md](../conventions.md) section 7.3)

| Request | Response |
|---|---|
| `POST /auth/register {email, password}` | `202 {"status": "check_inbox"}` for a new and a known email alike. A new email gets a user, a personal organization named after the address's local part, an `owner` membership, and a link `{APP_BASE_URL}/verify-email?token=<token>` (24 h, single use). A known unverified email gets one more link, which carries this registration's password; the account itself doesn't change. A verified one gets a "you already have an account" email. Past 3 registrations of one email in an hour, from any IP, the answer is the same `202` and nothing is sent or stored. `429 rate_limited` from the 6th registration in an hour from one IP. `422 validation_failed` for an invalid email or a password under 10 characters (`details.reason`: `too_short`), common (`too_common`) or over 1,024 |
| `POST /auth/verify-email {token}` | `200 {"status": "verified"}`. The account takes the password of the registration that sent this link, the user's other links stop working, and every session opened before it ends (log in again); `400 invalid_token` when the token is unknown, used or expired |
| `POST /auth/login {email, password}` | `200` with the `/me` body and `Set-Cookie: mieru_session=<token>; HttpOnly; SameSite=Lax; Path=/; Max-Age=2592000` (`Secure` per `SESSION_COOKIE_SECURE`). `401 unauthorized` "Invalid email or password" for a wrong password and an unknown email alike. An unverified user can log in |
| `POST /auth/logout` | `204`, and the cookie is cleared, with or without a session |
| `GET /me` | `200 {"id", "email", "email_verified", "organizations": [{"id", "name", "role"}]}`; `401 unauthorized` without a valid session |

- **Who is calling.** `mieru.api.deps.current_session` (its alias `CurrentUser`) reads only the `mieru_session` cookie, never a query string or a header. `mieru.services.auth.authenticate` hashes the token and reads `auth:{token_hash}` from Redis; on a miss it reads a live `auth_sessions` row and caches the user id for 60 s, or for the time the session has left when that is shorter. Logout deletes the row and the cache key, so the next request gets `401`. Verifying an email does the same for all of the user's sessions, deleting the cache keys after the commit. After writing a cache key, `authenticate` reads the row once more and deletes the key if a logout committed in between, so a revoked session is never cached.
- **Every route needs a session** except the public list: `/health`, `/health/ready`, `/health/pipeline` (the stream's length and age, no tenant data; [observability.md](observability.md)), `/api/v1/version`, the OpenAPI docs and `/api/v1/auth/*`. `tests/integration/test_tenant_isolation.py` calls every other route without a cookie and expects `401`.
- **Limits and CSRF** follow conventions section 7.3. The Origin check runs inside the request-id middleware, so its `403 bad_origin` carries `X-Request-Id`.
- **Email.** The api sends through `mieru.core.email.Mailer`. Until a Resend sender (not planned yet), `OutboxMailer` writes each email as an `.eml` file to `EMAIL_OUTBOX_DIR` ([decision 60](decisions.md)).
- **Logs** carry ids only: `user_registered`, `email_verified`, `login_succeeded`, `login_failed` (`reason`), `login_rate_limited` (`scope`: `ip` or `email`), `register_rate_limited` (`scope`: `ip` or `email`), `logged_out`, `email_written` (`file`). Never an email address, a password, a token or an IP.

**Sites endpoints** (built in T17, under `/api/v1`, every one with a session; the domain rules: [conventions.md](../conventions.md) section 5)

| Request | Response |
|---|---|
| `GET /sites` | `200` with the sites of every organization the caller belongs to, oldest first: `[{"id", "organization_id", "domain", "timezone", "status", "created_at", "snippet"}]` |
| `POST /sites {domain, timezone?}` | `201` with the site. It goes to the caller's own organization, the oldest one they own; `timezone` defaults to `UTC`. `422 invalid_domain` for a domain that isn't one hostname, `422 validation_failed` for an unknown timezone, `409 conflict` for a domain any organization holds, `403 forbidden` "Verify your email to add a site" for an unverified user |
| `GET /sites/{site_id}` | `200` with the site; `404` |
| `PATCH /sites/{site_id} {domain?, timezone?}` | `200` with the site; only the fields given change. The same `422` and `409` as `POST`; `404` |
| `DELETE /sites/{site_id}` | `204`. The site's ClickHouse rows stay ([decision 64](decisions.md)); `404` |
| `GET /sites/{site_id}/verify` | `200 {"installed": bool}`: has any event of the site reached ClickHouse (`mieru.stats.events.has_events`, one granule read through the sort key, as the read-only user since T18); `404`; `503 stats_unavailable` while ClickHouse is busy or unreachable |

- **Who may do what.** Reading needs a membership in the site's organization, and a change or a delete needs the `owner` role. Anything else answers `404 not_found`, so ids can't be probed. A `site_id` outside 1 to 2^31-1 answers `422`.
- **The snippet** is the two lines of [tracker.md](tracker.md), "The snippet", with the site's domain and `INGEST_BASE_URL`, so the same web build shows the right ingest host in every environment.
- **Ingest follows within a second.** After a change commits, the service runs `INCR sites:version`, and ingest reloads its site cache on its next read of the key ([decision 63](decisions.md)). If the `INCR` fails, the request answers `500` like any Redis failure, the change stands, and ingest sees it on its 30 s reload.
- **Logs** carry ids only: `site_created` (`site_id`, `organization_id`), `site_updated`, `site_deleted` (`site_id`).

**Stats endpoints** (aggregate and timeseries built in T18, breakdown and realtime in T19, under `/api/v1`, every one with a session; how they read: [read-path.md](read-path.md), "Built in T18" and "Built in T19"; the parameters: the table below)

| Request | Response |
|---|---|
| `GET /sites/{site_id}/stats/aggregate?period&from&to&metrics&filters` | `200 {"results": {"visitors": {"value": 120, "change": null}, ...}}`, the metrics in the order asked. Default metrics `visitors,visits,pageviews,bounce_rate,visit_duration` |
| `GET /sites/{site_id}/stats/timeseries?period&from&to&metrics&filters&interval` | `200 {"results": [{"date": "2026-11-01", "visitors": 10}, ...]}`, one point per bucket, oldest first, zeros included, each carrying only the metrics asked. Default metric `visitors`; `interval` defaults to `hour` up to 2 days and `day` beyond |
| `GET /sites/{site_id}/stats/breakdown?property&period&from&to&metrics&filters&limit&page` | `200 {"results": [{"source": "Google", "visitors": 30}, ...], "next_page": 2}`: one page of the property's values, most first by `visitors` (`visits` for `entry_page` and `exit_page`), then by value; each row carries its property and only the metrics asked; `next_page` only when more rows follow; a page past the end is `{"results": []}`. Default metric: the one that orders the rows. `limit` 1-100 (default 10), `page` 1-1000 (default 1) |
| `GET /sites/{site_id}/stats/realtime` | `200 {"visitors": 7}`: unique visitors with an event in the last 5 minutes. No parameters, no filters |

| Parameter | Values |
|---|---|
| `period` | `today`, `yesterday`, `7d`, `30d` (the default), `month`, `12mo`, `custom` (with `from` and `to` as `YYYY-MM-DD`, inclusive, in the site's timezone, at most 366 days) |
| `metrics` | comma list of `visitors`, `visits`, `pageviews`, `events`, `bounce_rate`, `visit_duration`; repeats dropped |
| `property` (breakdown, required) | `source`, `utm_source`, `utm_medium`, `utm_campaign`, `page`, `entry_page`, `exit_page`, `country`, `device`, `browser`, `os`. Session properties take all six metrics; `page` takes `visitors`, `pageviews`, `events`; `entry_page` and `exit_page` take `visits`, `bounce_rate`, `visit_duration` |
| `filters` | `property==value` pairs joined by `;`, for example `source==Google;country==DE`: equality only, each property once, a value of at most 2,000 characters, empty parts ignored. Properties: the eleven of `property` |
| `interval` (timeseries) | `hour`, `day` |
| `limit`, `page` | breakdown paging |

- **All four:** `period` defaults to `30d` (realtime has none). Any membership of the site's organization reads; anything else is `404 not_found`. `503 stats_unavailable` when ClickHouse is busy or unreachable ([decision 66](decisions.md)).
- **`422 validation_failed`** with `details.reason`: `unknown_metric`, `malformed_filter`, `unknown_filter`, `duplicate_filter`, `filter_too_long`, `dates_required` (`custom` without both dates), `dates_without_custom`, `from_after_to`, `range_too_long` (over 366 days), `interval_too_fine` (`hour` over more than 2 days), `property_required` (a breakdown without `property`), `unsupported_metric` (a metric the property can't be broken down by: [decision 69](decisions.md)). An unknown `period`, `interval` or `property`, a `limit` or `page` out of range, or a date that isn't `YYYY-MM-DD` or falls outside 1970-01-01 to 2105-12-31 (what ClickHouse's `DateTime` holds), is FastAPI's own `422`.
- **Cached** in Redis: 30 s, or 24 h once the range ended 2 hours ago; realtime 10 s ([decision 70](decisions.md)). The membership check comes first, so the cache never answers another organization.
- **`change`** is always `null` until the comparison with the previous period (after the MVP).
- **Logs:** `stats_unavailable` (`code`: the ClickHouse error code, or none when no answer came). `/health/ready` and `verify` also read through the read-only user.
