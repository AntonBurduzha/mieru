# Data model

> Part of the [system design](README.md).

## Postgres (everything that is not an event)

```mermaid
erDiagram
    users ||--o{ memberships : has
    users ||--o{ auth_sessions : has
    users ||--o{ email_tokens : has
    organizations ||--o{ memberships : has
    organizations ||--o{ sites : owns
    organizations ||--o{ usage_monthly : metered_by
    organizations ||--o{ notification_channels : has
    sites ||--o{ goals : has
    sites ||--o{ shared_links : has
    sites ||--o{ alert_rules : has
    notification_channels ||--o{ alert_rules : delivers

    users {
        uuid id PK
        text email UK
        text password_hash
        timestamptz email_verified_at
    }
    organizations {
        uuid id PK
        text name
        text plan "free | starter | pro"
        text stripe_customer_id
        text stripe_subscription_id
        text subscription_status
        timestamptz current_period_end
        timestamptz created_at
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
        text purpose "verify_email"
        text password_hash
        timestamptz expires_at
        timestamptz used_at
    }
    sites {
        int id PK "also the site_id in ClickHouse"
        uuid organization_id FK
        text domain UK
        text timezone
        text status "active | over_quota | blocked"
        int rate_limit_per_min
        timestamptz created_at
    }
    goals {
        uuid id PK
        int site_id FK
        text kind "event | page"
        text event_name
        text page_path
    }
    shared_links {
        uuid id PK
        int site_id FK
        text slug UK
    }
    usage_monthly {
        uuid organization_id PK
        date month PK
        bigint events
    }
    notification_channels {
        uuid id PK
        uuid organization_id FK
        text kind "email"
        text target
        timestamptz verified_at
    }
    alert_rules {
        uuid id PK
        int site_id FK
        uuid channel_id FK
        text kind "spike | weekly_report"
        int threshold
        timestamptz last_fired_at
    }
    salts {
        date day PK
        bytea salt
    }
    stripe_events {
        text id PK "Stripe event id"
        text type
        timestamptz processed_at
    }
```

**MVP tables:** `users`, `organizations`, `memberships`, `auth_sessions`, `email_tokens`, `sites`, `salts`. The others are created with their features after the MVP.

**Built so far:** `organizations`, `sites` and `salts`, created by Alembic revision `0001` (`apps/backend/migrations/`), then `users`, `memberships`, `auth_sessions` and `email_tokens` by `0002` (T16). The models are in `mieru.models`. `organizations` has only `id`, `name` and `created_at` for now; the plan and Stripe columns come with billing. Every table has a `created_at` (decision 6 below).

Decisions worth noting:

1. **Every user gets a personal organization at signup**, and sites belong to the organization. Adding team members later is then a row in `memberships`, not a migration.
2. **`sites.id` is a plain integer**, unlike the other keys. It is repeated on every event row in ClickHouse, where a 4-byte integer sorts and compresses far better than a UUID. It is `GENERATED ALWAYS AS IDENTITY`, so only Postgres hands out ids. Organization ids stay UUIDs (`gen_random_uuid()`), which reveal neither how many customers there are nor the next id.
3. **`stripe_events` exists only for idempotency.** Stripe may deliver a webhook more than once; the unique event id makes the second delivery a no-op.
4. **`sites.status` is `text` with a CHECK**, not a Postgres enum. A later migration replaces a CHECK in one statement, while a value can't be removed from an enum. The cost: Postgres knows the allowed values only through the CHECK.
5. **`sites.domain` is unique and stored normalized**: one lowercase ASCII hostname, without a leading `www.`, an internationalized name in its punycode form (`mieru.services.sites.clean_domain`; [conventions.md](../conventions.md) section 5). So `WWW.Example.com` and `example.com` collide, across organizations too. Deleting an organization deletes its sites (`ON DELETE CASCADE`). Deleting a site deletes only its row: its events stay in ClickHouse ([decision 64](decisions.md)).
6. **`created_at` is set by the application** from `mieru.core.clock.now()`, not by a database default, so tests can freeze it. A raw `INSERT` must supply it.
7. **Every constraint is named by a convention** on `Base.metadata`: `pk_sites`, `uq_sites_domain`, `ck_sites_status`, `fk_sites_organization_id_organizations`, `ix_sites_organization_id`. A later migration can then drop or change a constraint by a name it knows, on every database.
8. **`salts` has one row per UTC day**, shared by every site: `day` is the key, and a CHECK keeps `salt` at exactly 16 bytes. When rows are created and deleted: [privacy.md](privacy.md), "Salt lifecycle". The key also makes creation safe to race: `repositories.salts.insert_salt` is `INSERT ... ON CONFLICT (day) DO NOTHING`, so the first salt written for a day is the one every process reads. It returns whether it stored the row. `repositories.salts.delete_salts_before` deletes the days before a given one; the worker calls it every hour, so the table holds three rows: yesterday's, today's and tomorrow's.
9. **`ingest` reads every site** (`repositories.sites.list_all_sites`), across all organizations, to fill its in-memory cache. It is the one query not scoped by organization or site ([conventions.md](../conventions.md) section 2), and its rows never leave `ingest`.
10. **Users and their organizations.** `users.email` is unique and stored stripped and lowercased (`mieru.services.auth.normalize_email`), so `Ann@Example.com ` and `ann@example.com` are one account. `email_verified_at` is null until the link is used. `memberships` has the key `(user_id, organization_id)`, `role` is `owner` or `member` (a CHECK), and an index on `organization_id` serves "who is in this organization". Deleting a user or an organization deletes its memberships, and deleting a user deletes their sessions and email tokens (`ON DELETE CASCADE`).
11. **Tokens are stored only as hashes.** `auth_sessions.token_hash` and `email_tokens.token_hash` hold the SHA-256 hex of a `secrets.token_urlsafe(32)` token (`mieru.core.security`), so a leaked table opens no session and no link. The token itself goes only into the cookie or the emailed link. Each is unique and indexed, since every lookup is by hash. A session is live while `expires_at` is ahead (30 days, `SESSION_TTL_DAYS`); logout deletes its row. An email token is usable while `used_at` is null and `expires_at` (24 h) is ahead. A `verify_email` token also holds the argon2 hash of the password given at the registration that sent it (decision 61). Using it runs `UPDATE users SET email_verified_at, password_hash ... WHERE email_verified_at IS NULL` (`repositories.users.verify_user`), sets its `used_at`, and deletes the user's other unused links and all their sessions. The `WHERE` makes a second link, or one left from before, open nothing; it is also what serializes two links opened at once, so the token row takes no lock. Used links keep their copy of the hash until the cleanup job (T25). `purpose` is a CHECK with `verify_email` only, so a later link kind is a one-line migration. Expired rows of both stay until a cleanup job deletes them (T25).

## ClickHouse (events)

ClickHouse stores each column separately and keeps rows sorted by the table's `ORDER BY` key. A query that filters on the first key columns reads only the matching slice of only the columns it names. That is why "top pages for site 42 in October" is fast even with hundreds of millions of rows in the table.

**Built in T06:** `apps/backend/clickhouse/0001_events.sql`, applied by `mieru.tools.ch_migrate` (decision 37). The runner records each applied file in `schema_migrations` (`0000_schema_migrations.sql`).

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

- **`ORDER BY (site_id, date, ...)`** matches the filter every dashboard query has. It also puts one site's rows next to each other, which is what makes compression good.
- **`LowCardinality`** stores a column with few distinct values (browser, country) as small integers plus a dictionary.
- **Monthly partitions** make dropping old data a cheap metadata operation.
- **Session attributes on every row** trade disk (cheap, and repeated values compress to almost nothing) for never needing a join.
- **`DateTime('UTC')`**, not plain `DateTime`, so the server's timezone never changes how a timestamp is read or written.
- **`non_replicated_deduplication_window = 1000`** makes ClickHouse remember the last 1000 inserted blocks and drop a repeat of one, so a batch the writer retries is stored once ([write-path.md](write-path.md), "Delivery guarantees").
- **The enrichment columns** (T13): `country` is the entry's `cc`, which ingest looks up from the IP (`ZZ` when unknown); `device`, `browser` and `os` come from the user agent, and `source` and `utm_*` from the referrer and the URL, in the writer ([write-path.md](write-path.md), "What `writer` does per batch"). An unknown browser or OS is `Other`, and a UTM tag that isn't set is `''`. Rows written before T13 have `''` in all of them but `country`, which is `ZZ`.
- **The session columns** (T14): `session_id`, `session_start`, and the first-touch attributes (`source`, `referrer`, `utm_*`, `country`, `device`, `browser`, `os`) are the session's, the same on every event of it, taken from its first event ([write-path.md](write-path.md), step 4). `visitor_id` stays each event's own, so a session that crosses midnight has yesterday's id before 00:00 and today's after. Rows written before T14 have `session_id = 0`, `session_start` at their own time and their own source; they never reach `sessions`.
- **The writer's columns** are `mieru.writer.enrich.EventRow`, in table order. A test checks them against the table, so a column added here and not there fails CI.

**Sessions** are derived, not written by the application. Built in T14: `clickhouse/0002_sessions.sql` and `0003_sessions_mv.sql`, shown here without their comments.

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

A materialized view in ClickHouse is an insert trigger: each batch inserted into `events` is aggregated and the result is written to `sessions`. `AggregatingMergeTree` then merges rows with the same key in the background. A session that receives events in five different batches has up to five partial rows until they merge, so every read groups by `session_id` to combine them:

```sql
SELECT count()                               AS visits,
       countIf(pv = 1) / count()             AS bounce_rate,
       avg(last - session_start)             AS avg_duration_s
FROM (
    SELECT session_id, session_start, sum(pageviews) AS pv, max(last_seen) AS last
    FROM sessions
    WHERE site_id = 42 AND session_start >= '2026-10-01' AND session_start < '2026-11-01'
    GROUP BY session_id, session_start
);
```

`session_start` is carried on every event so that all partial rows of one session share the same sort key and partition. Without it, the sessions table could not be filtered by date.

**How the stats API reads them (T18).** `mieru.stats.query_builder` reads `sessions` as above, grouped by `session_id, session_start` and placed by `session_start`. ClickHouse returns three counts: visits, bounces (`pageviews = 1`) and the total of `max(last_seen) - session_start`. Python turns them into `bounce_rate` (whole percent) and `visit_duration` (whole seconds) with `round`. `sessions` holds no paths besides the entry and exit pages, so the `page` filter keeps the visits whose `session_id` is in a subquery on `events`: a page view of that path in the range. Since T19 the `entry_page` and `exit_page` filters and breakdowns read the merged `argMinMerge(entry_page)` and `argMaxMerge(exit_page)`. The query runs as the read-only `mieru_reader` ([read-path.md](read-path.md), "Built in T18"). Rows from the seed tool (`mieru.tools.seed`) have the hostname `seed.example`.

- **Its own deduplication window.** ClickHouse 26.8 sends a retried block on to the view (`deduplicate_blocks_in_dependent_materialized_views` is on by default) and drops it in `sessions` only through the window there. Without it, the block the writer retries after a crash would count its sessions' page views twice; the writer crash test checks it ([write-path.md](write-path.md), "Delivery guarantees").
- **`WHERE session_id != 0`** keeps out the rows of a writer older than T14: the one still running while a deploy migrates, or one a rollback brings back.
- **Entry and exit pages** are the page views with the earliest and the latest `timestamp`. ClickHouse keeps whole seconds, so two page views in the same second tie, and either may be chosen.

## Redis keys

| Key | Type | Purpose | Lifetime |
|---|---|---|---|
| `events` | Stream + consumer group `writers` | Buffer between `ingest` and `writer`. Entry fields: [reference/backend-names.md](../reference/backend-names.md), "Stream entry" | Entry deleted after acknowledgement. Never trimmed: `XADD` runs without `MAXLEN`, which would delete entries the writer hasn't stored |
| `sess:{site_id}:{visitor_id}` | Hash | A live session (`mieru.writer.sessions.SessionRecord`): `sid`, `start` and `last` (event times in ms), `source`, `referrer`, `utm_*`, `cc`, `device`, `browser`, `os`. Written by the writer with the batch's acknowledgement. After midnight a session found under yesterday's id moves to today's key, and yesterday's is deleted | 2 h, reset on each write. Only cleanup: the 30-minute gap is measured on event times, and the 2 h cover a writer up to 90 minutes behind ([decision 55](decisions.md)) |
| `rl:{site_id}:{minute}` | Counter | Per-site rate limit: events of the site in one UTC minute, `minute` being the Unix time divided by 60 (`rl:7:29910960` is 2026-11-14 12:00 UTC). `ingest` runs `INCR` and `EXPIRE … 120 NX` in one pipeline (`mieru.ingest.stream.count_event`) and drops events past the site's `rate_limit_per_min` | 120 s from the first event of the minute; `NX` keeps later events from moving it |
| `sites:version` | Counter | Raised by the api (`INCR`) after each committed site change. `ingest` reads it every second and reloads its site cache when the value moves ([decision 63](decisions.md)). Only its changes matter, never its value | None. If it's lost, the next `INCR` may repeat a value ingest has already seen; the 30 s reload covers that change |
| `auth:{token_hash}` | String | The user id of a live session, so most dashboard requests skip Postgres. Written by `mieru.services.auth.authenticate` after a miss; logout deletes it, and verifying an email deletes it for all of the user's sessions, after the commit. A write that races a logout is undone: `authenticate` reads the row again after the write | 60 s, or the time the session has left when that is shorter |
| `rl:login:{client_key}:{minute}` | Counter | Login attempts from one IP in one UTC minute (`minute` as in `rl:{site_id}:{minute}`); the 6th gets `429`. `client_key` is the first 16 hex characters of the IP's SHA-256 (`mieru.api.deps.client_key`), never the IP. `INCR` and `EXPIRE … NX` in one pipeline (`mieru.core.ratelimit.hit`) | 60 s from the first attempt |
| `rl:login-email:{sha256(email)[:16]}:{hour}` | Counter | Login attempts for one email in one UTC hour (`hour` is the Unix time divided by 3600), from any IP; the 11th gets `429` | 1 h from the first attempt |
| `rl:register:{client_key}:{hour}` | Counter | Registrations from one IP in one UTC hour; the 6th gets `429` | 1 h from the first attempt |
| `rl:register-email:{sha256(email)[:16]}:{hour}` | Counter | Registrations of one email in one UTC hour, from any IP; from the 4th on, the usual `202` and no email, link or change ([decision 62](decisions.md)) | 1 h from the first attempt |
| `usage:{org_id}:{yyyymm}` | Counter | *(after MVP)* Events accepted this month | 60 days |
| `cache:stats:{hash}` | String | One stats answer as JSON (`mieru.stats.cache`); `hash` is the SHA-256 of the resolved query, so no filter value shows in the key ([read-path.md](read-path.md), "Built in T19") | 30 s, or 24 h once the range ended 2 hours ago; realtime 10 s ([decision 70](decisions.md)) |
| `alert:cooldown:{rule_id}` | Flag | *(after MVP)* Stops a rule firing repeatedly | 1 h |
| Task queue keys | Lists | *(after MVP)* Background job queue | Until processed |

Everything in Redis except the stream can be lost and rebuilt: sessions restart, counters are re-derived from ClickHouse, the cache refills.
