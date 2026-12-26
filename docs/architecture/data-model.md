# Data model

> Part of the [system design](README.md).

## Postgres (everything that is not an event)

The MVP tables, made by Alembic revisions `0001` (`organizations`, `sites`, `salts`), `0002` (`users`, `memberships`, `auth_sessions`, `email_tokens`) and `0003` (`outbox_emails`) in `apps/backend/migrations/`. The models are in `mieru.models`.

```mermaid
erDiagram
    users ||--o{ memberships : has
    users ||--o{ auth_sessions : has
    users ||--o{ email_tokens : has
    users ||--o{ outbox_emails : has
    organizations ||--o{ memberships : has
    organizations ||--o{ sites : owns

    users {
        uuid id PK
        text email UK
        text password_hash
        timestamptz email_verified_at
    }
    organizations {
        uuid id PK
        text name
    }
    memberships {
        uuid user_id PK
        uuid organization_id PK
        text role "owner | member"
    }
    auth_sessions {
        uuid id PK
        uuid user_id FK
        text token_hash UK
        timestamptz expires_at
    }
    email_tokens {
        uuid id PK
        uuid user_id FK
        text token_hash UK
        text purpose "verify_email | reset_password"
        text password_hash
        timestamptz expires_at
        timestamptz used_at
    }
    outbox_emails {
        uuid id PK
        uuid user_id FK
        text body "null once final"
        text html "null once final"
        text status "pending | sent | failed"
        int attempts
        timestamptz next_attempt_at
        timestamptz expires_at
    }
    sites {
        int id PK "also the site_id in ClickHouse"
        uuid organization_id FK
        text domain UK
        text timezone
        text status "active | over_quota | blocked"
        int rate_limit_per_min
    }
    salts {
        date day PK
        bytea salt
    }
```

Every table also has a `created_at timestamptz`.

*(after MVP)* Tables and columns created with their features:

| Table | Columns |
|---|---|
| `organizations` (billing) | `plan` (`free`, `starter` or `pro`), `stripe_customer_id`, `stripe_subscription_id`, `subscription_status`, `current_period_end` |
| `goals` | `id`, `site_id`, `kind` (`event` or `page`), `event_name`, `page_path` |
| `shared_links` | `id`, `site_id`, `slug` (unique) |
| `usage_monthly` | key `(organization_id, month date)`, `events bigint` |
| `notification_channels` | `id`, `organization_id`, `kind` (`email`), `target`, `verified_at` |
| `alert_rules` | `id`, `site_id`, `channel_id`, `kind` (`spike` or `weekly_report`), `threshold int`, `last_fired_at` |
| `stripe_events` | `id text` (Stripe's event id), `type`, `processed_at`; only so a webhook delivered twice is a no-op |

### Conventions for every table

- **`created_at` is set by the application** from `mieru.core.clock.now()`, not by a database default, so tests can freeze it. A raw `INSERT` must supply it.
- **Every constraint is named by a convention** on `Base.metadata`: `pk_sites`, `uq_sites_domain`, `ck_sites_status`, `fk_sites_organization_id_organizations`, `ix_sites_organization_id`. A later migration can then drop or change a constraint by a name it knows, on every database.
- **Fixed sets of values are `text` with a CHECK** (`sites.status`, `memberships.role`, `email_tokens.purpose`, `outbox_emails.status`), not Postgres enums: a migration replaces a CHECK in one statement, while a value can't be removed from an enum.
- **Keys are UUIDs** (`gen_random_uuid()`), which reveal neither the customer count nor the next id. The exception is `sites.id`.

### Organizations and sites

- **Every user gets a personal organization at signup**, and sites belong to the organization. Adding team members later is a row in `memberships`, not a migration.
- **`sites.id` is a plain integer**, `GENERATED ALWAYS AS IDENTITY`, so only Postgres hands out ids and none is ever reused. It is repeated on every event row in ClickHouse, where a 4-byte integer sorts and compresses far better than a UUID.
- **`sites.domain` is unique and stored normalized**: one lowercase ASCII hostname, without a leading `www.`, an internationalized name in its punycode form (`mieru.services.sites.clean_domain`; [conventions.md](../conventions.md), "Shared interfaces"). So `WWW.Example.com` and `example.com` collide, across organizations too.
- **Deleting an organization deletes its sites** (`ON DELETE CASCADE`). **Deleting a site deletes only its Postgres row**, and ingest stops counting the domain within a second. Its events and sessions stay in ClickHouse until account deletion's cleanup *(after MVP)*: site ids are never reused and the stats API reaches a site only through its Postgres row, so nothing can read them, and the api keeps no write path into ClickHouse. Cost: they take disk, and adding the domain again gives a new id and an empty dashboard.
- **`ingest` reads every site** (`repositories.sites.list_all_sites`), across all organizations, to fill its in-memory cache. It is the one query not scoped by organization or site ([conventions.md](../conventions.md), "Backend layering"), and its rows never leave `ingest`.

### Users and authentication

- **`users.email` is unique and stored stripped and lowercased** (`mieru.services.auth.normalize_email`), so `Ann@Example.com ` and `ann@example.com` are one account. `email_verified_at` is null until the link is used.
- **`memberships`** has the key `(user_id, organization_id)`, and an index on `organization_id` serves "who is in this organization". Deleting a user or an organization deletes its memberships; deleting a user deletes their sessions, email tokens and outbox emails (`ON DELETE CASCADE`).
- **Tokens are stored only as hashes.** `auth_sessions.token_hash` and `email_tokens.token_hash` hold the SHA-256 hex of a `secrets.token_urlsafe(32)` token (`mieru.core.security`), so a leaked table opens no session and no link. The token itself goes only into the cookie or the emailed link. Each hash is unique and indexed, since every lookup is by hash.
- **A session** is live while `expires_at` is ahead (30 days, `SESSION_TTL_DAYS`). Logout deletes its row.
- **An email token** is usable while `used_at` is null and `expires_at` is ahead: 24 h for `verify_email`, 1 h for `reset_password` (`services.auth.VERIFY_LINK_TTL`, `RESET_LINK_TTL`). `purpose` allows only these two (CHECK `ck_email_tokens_purpose`, widened by migration 0004), so a later link kind is a one-line migration.
- **A `reset_password` token carries the account's `password_hash` when the link was asked for** (`services.auth.request_password_reset`). So any password change since, by another reset, a verify link or a login's rehash, kills it. Opening it runs `UPDATE users SET password_hash = :new, email_verified_at = coalesce(email_verified_at, :now) WHERE id = :id AND password_hash = :that_hash` (`repositories.users.reset_user_password`), sets the token's `used_at`, and deletes the user's other unused reset links and all their sessions, in one commit. The `WHERE` makes a link work once and serializes two links opened at once, so the token row takes no lock; the `coalesce` verifies an unverified account and keeps a verified one's date.
- **A `verify_email` token carries the argon2 hash of the password** given at the registration that sent it. A registration never changes an existing account: only the inbox's owner can open a link, so the owner's registration sets the password, whoever registered the address first. Opening the link runs `UPDATE users SET email_verified_at, password_hash ... WHERE email_verified_at IS NULL` (`repositories.users.verify_user`), sets the token's `used_at`, and deletes the user's other unused links and all their sessions. The `WHERE` makes a second link open nothing and serializes two links opened at once, so the token row takes no lock. Cost: until they verify, the owner can log in only with the first registration's password.
- **Expired sessions and tokens, and used tokens with their password hash, stay** until a cleanup job deletes them. That job is not built yet.

### Outbox emails

The api never sends an email: it inserts an `outbox_emails` row in the transaction that creates the user, the link or both, so a registration is all or nothing. The worker delivers it ([deployment.md](deployment.md), `worker`).

- **Columns:** `to_email`, `subject`, `body` (the plain text) and `html` of one email to one user; `status` (`pending`, `sent` or `failed`, CHECK `ck_outbox_emails_status`, default `pending`); `attempts` (default 0); `next_attempt_at`, when it is due; `expires_at`, when it stops being worth sending (the link's expiry for a link email, 24 h after queueing for the others); `sent_at` and `provider_id` (Resend's id for the email), null until sent; `last_error`, an error class name or `http_<status>`, never a response body.
- **The body and the html live only while the row is pending.** The update that marks a row `sent` or `failed` sets both to null, and the CHECK `ck_outbox_emails_body`, `(status = 'pending') = (body IS NOT NULL) AND (status = 'pending') = (html IS NOT NULL)`, holds them there: a leaked table opens no link.
- **One delivery is one row in one transaction.** `repositories.outbox_emails.claim_due_outbox_email` takes the oldest due pending row `FOR UPDATE SKIP LOCKED`, and the row stays locked through the send until the commit that settles it. So a slow send never holds other rows, and two workers never send one row. A partial index on `next_attempt_at` `WHERE status = 'pending'` serves the claim.
- **A failed attempt waits** `services.emails.retry_delay(attempts)`: 60 s after the first failure, doubling after each, at most 1 h. The 8th failure (`EMAIL_MAX_ATTEMPTS`) marks the row `failed`, about 2 h after the first try, well inside the provider's 24 h idempotency window.
- **A row dies with its link.** A row claimed at or after its `expires_at` is marked `failed` with `last_error = 'expired'` and never sent: a reset link lives 1 h, shorter than the retries, and a backlog queued without a key doesn't go out with dead links once a key is set. `insert_outbox_email` takes `expires_at` from its caller. Its server default, `now() + interval '24 hours'`, is only for the api of the release before, which inserts without the column while a deploy rolls; migration 0004 gave the rows it found `created_at + 24 h`.
- **Rows stay** as each email's delivery record, `sent` and `failed` too, until a cleanup job, like `email_tokens` (not built yet). `user_id` is indexed, and deleting the user deletes their rows.

### Salts

`salts` has one row per UTC day, shared by every site: `day` is the key, and a CHECK keeps `salt` at exactly 16 bytes. When rows are created and deleted: [privacy.md](privacy.md), "Salt lifecycle".

- `repositories.salts.insert_salt` is `INSERT ... ON CONFLICT (day) DO NOTHING`, so creation is safe to race: the first salt written for a day is the one every process reads. It returns whether it stored the row.
- `repositories.salts.delete_salts_before` deletes the days before a given one. The worker calls it every hour, so the table holds three rows: yesterday's, today's and tomorrow's.

## ClickHouse (events)

ClickHouse stores each column separately and keeps rows sorted by the table's `ORDER BY` key. A query filtering on the first key columns reads only the matching slice of the columns it names. So "top pages for site 42 in October" is fast even over hundreds of millions of rows. Postgres would need a hand-built rollup table for every breakdown. Cost: ClickHouse takes about a third of the server's memory, and it is one more system to operate.

All sites share the `events` and `sessions` tables, with `site_id` first in the sort key: one schema to migrate, and the sort key already keeps each site's data together on disk.

**Migrations** are plain SQL files in `apps/backend/clickhouse/`, one statement each, applied in order by `mieru.tools.ch_migrate`. The runner records each applied file with its sha256 in `schema_migrations` (`0000_schema_migrations.sql`). ClickHouse DDL has no transactions, so every statement is `IF NOT EXISTS` and a rerun after a crash is safe. A recorded version with no file is only a warning, so a rollback to an older image still deploys. There are no down migrations. The runner needs no dependency, and each file's SQL is exactly what ClickHouse runs.

`0001_events.sql`:

```sql
CREATE TABLE IF NOT EXISTS events
(
    site_id        UInt32,                            -- sites.id in Postgres
    timestamp      DateTime('UTC') CODEC(Delta, ZSTD),
    name           LowCardinality(String),            -- 'pageview' or a custom event name
    visitor_id     UInt64,                            -- the daily rotating hash
    session_id     UInt64,
    session_start  DateTime('UTC'),                   -- the same on every event of a session
    hostname       LowCardinality(String),
    pathname       String CODEC(ZSTD(3)),
    -- session attributes, copied onto every event by the writer
    source         LowCardinality(String),            -- 'Google', 'Direct', ...
    referrer       String CODEC(ZSTD(3)),
    utm_source     LowCardinality(String),
    utm_medium     LowCardinality(String),
    utm_campaign   LowCardinality(String),
    country        LowCardinality(FixedString(2)),    -- 'ZZ' when unknown
    device         LowCardinality(String),            -- desktop | mobile | tablet
    browser        LowCardinality(String),
    os             LowCardinality(String),
    props          Map(LowCardinality(String), String)
)
ENGINE = MergeTree
PARTITION BY toYYYYMM(timestamp)
ORDER BY (site_id, toDate(timestamp), name, visitor_id, timestamp)
SETTINGS non_replicated_deduplication_window = 1000;
```

- **`ORDER BY (site_id, date, ...)`** matches the filter every dashboard query has, and keeps one site's rows together, which makes compression good.
- **`LowCardinality`** stores a column with few distinct values (browser, country) as small integers and a dictionary.
- **Monthly partitions** make dropping old data a cheap metadata operation.
- **Session attributes on every row** trade disk (repeated values compress to almost nothing) for never needing a join.
- **`DateTime('UTC')`**, not plain `DateTime`, so the server's timezone never changes how a timestamp is read or written.
- **`props`** holds custom properties, read as `props['plan']`.
- **`non_replicated_deduplication_window = 1000`** makes ClickHouse remember the last 1000 inserted blocks and drop a repeat of one, so a batch the writer retries is stored once ([write-path.md](write-path.md), "Delivery guarantees").
- **Enrichment columns.** `country` is the entry's `cc`, which ingest looks up from the IP (`ZZ` when unknown). The writer derives `device`, `browser` and `os` from the user agent, and `source` and `utm_*` from the referrer and the URL ([write-path.md](write-path.md), "What `writer` does per batch"). An unknown browser or OS is `Other`; a UTM tag that isn't set is `''`. Rows older than enrichment have `''` in all of them but `country` (`ZZ`).
- **Session columns.** `session_id`, `session_start` and the first-touch attributes (`source`, `referrer`, `utm_*`, `country`, `device`, `browser`, `os`) belong to the session: the same on every event of it, taken from its first event ([write-path.md](write-path.md), "What `writer` does per batch"). `visitor_id` stays each event's own, so a session that crosses midnight has yesterday's id before 00:00 and today's after. Rows older than sessions have `session_id = 0`, `session_start` at their own time and their own source; they never reach `sessions`.
- **The writer's columns** are `mieru.writer.enrich.EventRow`, in table order. A test checks them against the table, so a column added here and not there fails CI.

**Sessions** are derived, not written by the application: `0002_sessions.sql` and `0003_sessions_mv.sql`, shown here without their comments.

```sql
CREATE TABLE IF NOT EXISTS sessions
(
    site_id        UInt32,
    session_start  DateTime('UTC'),
    session_id     UInt64,
    visitor_id     SimpleAggregateFunction(any, UInt64),
    last_seen      SimpleAggregateFunction(max, DateTime('UTC')),
    pageviews      SimpleAggregateFunction(sum, UInt64),
    events         SimpleAggregateFunction(sum, UInt64),
    entry_page     AggregateFunction(argMin, String, DateTime('UTC')),
    exit_page      AggregateFunction(argMax, String, DateTime('UTC')),
    source         SimpleAggregateFunction(any, LowCardinality(String)),
    referrer       SimpleAggregateFunction(any, String),
    utm_source     SimpleAggregateFunction(any, LowCardinality(String)),
    utm_medium     SimpleAggregateFunction(any, LowCardinality(String)),
    utm_campaign   SimpleAggregateFunction(any, LowCardinality(String)),
    country        SimpleAggregateFunction(any, LowCardinality(FixedString(2))),
    device         SimpleAggregateFunction(any, LowCardinality(String)),
    browser        SimpleAggregateFunction(any, LowCardinality(String)),
    os             SimpleAggregateFunction(any, LowCardinality(String))
)
ENGINE = AggregatingMergeTree
PARTITION BY toYYYYMM(session_start)
ORDER BY (site_id, session_start, session_id)
SETTINGS non_replicated_deduplication_window = 1000;

CREATE MATERIALIZED VIEW IF NOT EXISTS sessions_mv TO sessions AS
SELECT site_id, session_start, session_id,
       any(visitor_id) AS visitor_id, max(timestamp) AS last_seen,
       countIf(name = 'pageview') AS pageviews, count() AS events,
       argMinStateIf(pathname, timestamp, name = 'pageview') AS entry_page,
       argMaxStateIf(pathname, timestamp, name = 'pageview') AS exit_page,
       any(source) AS source, any(referrer) AS referrer, any(utm_source) AS utm_source,
       any(utm_medium) AS utm_medium, any(utm_campaign) AS utm_campaign, any(country) AS country,
       any(device) AS device, any(browser) AS browser, any(os) AS os
FROM events
WHERE session_id != 0
GROUP BY site_id, session_start, session_id;
```

A materialized view in ClickHouse is an insert trigger: each batch inserted into `events` is aggregated and the result is written to `sessions`. `AggregatingMergeTree` then merges rows with the same key in the background. A session that receives events in five different batches has up to five partial rows until they merge, so every read groups by `session_id, session_start` to combine them: `sum(pageviews)`, `max(last_seen)`, and the `-Merge` functions for the entry and exit pages.

`session_start` is carried on every event so that all partial rows of a session share one sort key and partition, and `sessions` can be filtered by date.

- **Its own deduplication window.** ClickHouse 26.8 sends a retried block on to the view (`deduplicate_blocks_in_dependent_materialized_views` is on by default) and drops it in `sessions` only through the window there. Without it, a block retried after a writer crash would count its page views twice; the writer crash test checks it ([write-path.md](write-path.md), "Delivery guarantees").
- **`WHERE session_id != 0`** keeps out rows with no session: old rows, and those of an older writer image running during a deploy or brought back by a rollback.
- **Entry and exit pages** are the page views with the earliest and the latest `timestamp`. ClickHouse keeps whole seconds, so two page views in the same second tie, and either may be chosen.

**How the stats API reads them** ([read-path.md](read-path.md)). `mieru.stats.query_builder` groups `sessions` as above and places a visit by `session_start`. ClickHouse returns visits, bounces (`pageviews = 1`) and the total of `max(last_seen) - session_start`; Python rounds them into `bounce_rate` (whole percent) and `visit_duration` (whole seconds). `sessions` holds no paths but the entry and exit pages, so the `page` filter keeps the visits whose `session_id` is in a subquery on `events` (a page view of that path in the range). `entry_page` and `exit_page` filters and breakdowns read `argMinMerge(entry_page)` and `argMaxMerge(exit_page)`. Queries run as the read-only `mieru_reader`. Seed rows (`mieru.tools.seed`) have the hostname `seed.example`.

## Redis keys

| Key | Type | Purpose | Lifetime |
|---|---|---|---|
| `events` | Stream + consumer group `writers` | Buffer between `ingest` and `writer`. Entry fields: [reference/backend-names.md](../reference/backend-names.md), "Stream entry" | Entry deleted after acknowledgement. Never trimmed: `XADD` runs without `MAXLEN`, which would delete entries the writer hasn't stored |
| `sess:{site_id}:{visitor_id}` | Hash | A live session (`mieru.writer.sessions.SessionRecord`): `sid`, `start` and `last` (event times in ms), `source`, `referrer`, `utm_*`, `cc`, `device`, `browser`, `os`. Written by the writer with the batch's acknowledgement. After midnight a session found under yesterday's id moves to today's key, and yesterday's is deleted | 2 h, reset on each write. Only cleanup: the 30-minute gap that ends a session is measured on event times, so a lagging writer still splits at real gaps; the 2 h cover a writer up to 90 minutes behind |
| `rl:{site_id}:{minute}` | Counter | Per-site rate limit: events of the site in one UTC minute, `minute` being the Unix time divided by 60 (`rl:7:29910960` is 2026-11-14 12:00 UTC). `ingest` runs `INCR` and `EXPIRE … 120 NX` in one pipeline (`mieru.ingest.stream.count_event`) and drops events past the site's `rate_limit_per_min` | 120 s from the first event of the minute; `NX` keeps later events from moving it |
| `sites:version` | Counter | Raised by the api (`INCR`) after each committed site change. `ingest` reads it every second and reloads its site cache when the value moves. Only its changes matter. Unlike pub/sub, a reconnecting replica can't miss it | None. If it's lost, the next `INCR` may repeat a value ingest has already seen; the 30 s reload covers that change |
| `auth:{token_hash}` | String | The user id of a live session, so most dashboard requests skip Postgres. Written by `mieru.services.auth.authenticate` after a miss; logout deletes it, and verifying an email or resetting the password deletes it for all of the user's sessions, after the commit. A write that races a logout is undone: `authenticate` reads the row again after the write | 60 s, or the time the session has left when that is shorter |
| `rl:login:{client_key}:{minute}` | Counter | Login attempts from one IP in one UTC minute (`minute` as in `rl:{site_id}:{minute}`); the 6th gets `429`. `client_key` is the first 16 hex characters of the IP's SHA-256 (`mieru.api.deps.client_key`), never the IP. `INCR` and `EXPIRE … NX` in one pipeline (`mieru.core.ratelimit.hit`) | 60 s from the first attempt |
| `rl:login-email:{sha256(email)[:16]}:{hour}` | Counter | Login attempts for one email in one UTC hour (`hour` is the Unix time divided by 3600), from any IP; the 11th gets `429`. A password reset deletes the address's counter of the current hour after its commit, so the new password gets in | 1 h from the first attempt |
| `rl:register:{client_key}:{hour}` | Counter | Registrations from one IP in one UTC hour; the 6th gets `429` | 1 h from the first attempt |
| `rl:register-email:{sha256(email)[:16]}:{hour}` | Counter | Emails to one address in one UTC hour, from any IP: registrations and `POST /auth/resend-verification` count together. From the 4th on, a registration answers the usual `202` with no email, link or change, and a resend answers `429 rate_limited` (its caller is logged in as the owner: nothing to hide). Stops a sender with many IPs flooding an inbox; the same `202` hides that the address was registered | 1 h from the first attempt |
| `rl:reset:{client_key}:{hour}` | Counter | Password reset requests from one IP in one UTC hour; the 6th gets `429` | 1 h from the first attempt |
| `rl:reset-email:{sha256(email)[:16]}:{hour}` | Counter | Password reset requests for one address in one UTC hour, from any IP, counted before the address is looked up. From the 4th on, the usual `202` with no link or email, known address or not. Apart from `rl:register-email`, so sign-ups never block a reset | 1 h from the first attempt |
| `rl:reset-confirm:{client_key}:{hour}` | Counter | Attempts to set a password with a reset link from one IP in one UTC hour, counted after the password is accepted and before the link is looked up; the 6th gets `429`. Apart from `rl:reset`, so asking for links never blocks using one | 1 h from the first attempt |
| `usage:{org_id}:{yyyymm}` | Counter | *(after MVP)* Events accepted this month | 60 days |
| `cache:stats:{hash}` | String | One stats answer as JSON (`mieru.stats.cache`); `hash` is the SHA-256 of the resolved query, so no filter value shows in the key ([read-path.md](read-path.md)) | 30 s, or 24 h once the range ended 2 hours ago (by then the writer has closed its visits and caught up); realtime 10 s |
| `alert:cooldown:{rule_id}` | Flag | *(after MVP)* Stops a rule firing repeatedly | 1 h |
| Task queue keys | Lists | *(after MVP)* Background job queue | Until processed |

Everything in Redis except the stream can be lost and rebuilt: sessions restart, counters are re-derived from ClickHouse, the cache refills.
