# Read path: dashboard queries

> Part of the [system design](README.md). The endpoints, their parameters and their errors are in [api.md](api.md), "Stats endpoints".

```mermaid
sequenceDiagram
    autonumber
    participant B as Dashboard
    participant N as Caddy
    participant A as api
    participant R as Redis
    participant C as ClickHouse

    B->>N: GET /api/v1/sites/42/stats/breakdown (property=source, period=30d)
    N->>A: route /api/* to api, cookie forwarded
    A->>A: check login, check the user's organization owns site 42
    A->>R: look up cache key
    alt cache hit
        R-->>A: cached JSON
    else cache miss
        A->>C: parameterised SELECT, always filtered by site_id = 42
        C-->>A: rows
        A->>R: store with TTL
    end
    A-->>B: JSON
```

**One dashboard load is 8 to 12 queries**, sent in parallel: aggregate 2, timeseries 1, realtime 1, and 1 or 2 for each of the four breakdown panels. Each aggregates one site's `events` or `sessions`:

```sql
SELECT source, uniq(visitor_id) AS visitors
FROM events
WHERE site_id = 42
  AND timestamp >= '2026-10-01' AND timestamp < '2026-11-01'
  AND name = 'pageview'
GROUP BY source
ORDER BY visitors DESC
LIMIT 10;
```

The API never accepts SQL or column names from the client: metrics, properties and filters come from fixed lists. The server adds `site_id` after the membership check; this is the tenant boundary in ClickHouse.

## Aggregate and timeseries

**One request, in order** (`mieru.services.stats`, then `mieru.stats.queries`):
1. The membership check reads the site from Postgres (`404` for anything else); the transaction ends there, so a slow ClickHouse never holds a Postgres connection.
2. `today` is `clock.now()` in the site's timezone. `resolve_period` turns the period into local dates, both ends included; `utc_bounds` turns them into UTC instants, end exclusive, from local midnight to midnight through `zoneinfo`, so a daylight-saving day has 23 or 25 hours.
3. `parse_metrics` and `parse_filters` check the query string against fixed lists.
4. `mieru.stats.query_builder` builds two queries, one over `events` and one over `sessions`. `asyncio.gather` sends them together, so the wait is the slower one. A query whose metrics nobody asked for isn't sent.

**Where each metric comes from**

| Metric | Table | Placed in time by |
|---|---|---|
| `visitors` (`uniq(visitor_id)`), `pageviews`, `events` | `events` | each event's `timestamp` |
| `visits`, `bounce_rate` (share of visits with one page view, whole percent), `visit_duration` (mean `max(last_seen) - session_start`, whole seconds) | `sessions`, merged by `session_id` | the visit's `session_start` |

Visitor ids are daily, so a returning visitor counts again on each day of a range. A visit counts once, on the day it started, even if its page views cross midnight.

Python computes the ratios from ClickHouse's counts with `round`; they are 0 for a period without visits.

**Filters.** The eight session properties (`source`, the three UTM tags, `country`, `device`, `browser`, `os`) are columns of both tables, so each is one equality on either query. `page` is `events.pathname`: on `events` it keeps the events on that path, and on `sessions` it keeps the visits with a page view of that path in the range, through `session_id IN (SELECT session_id FROM events WHERE ...)`.

**The SQL is constants.** Every fragment is a constant in `query_builder`, chosen through a fixed dictionary; a filter outside the list raises `ValueError` (a bug, not a user error). The site id, the bounds, the timezone and every filter value are `{name:Type}` parameters, which ClickHouse receives apart from the SQL.

**Buckets.** `interval` is `hour` up to 2 days and `day` beyond; longer `hour` ranges are refused. ClickHouse groups by `toDate(timestamp, tz)` or the Unix time of `toStartOfHour(timestamp, tz)`, and returns only the buckets that have rows. Python (`mieru.stats.periods.buckets`) lists every bucket of the range, oldest first, and fills the missing ones with zeros. A day is labelled `2026-11-01`, and an hour by its local start with the offset, `2026-10-25T03:00:00+03:00`, so the two 03:00 hours of the night the clocks go back stay apart.

Python fills the gaps, not `WITH FILL`, since it knows the range and makes the labels; its timezone data and ClickHouse's must agree.

**The comparison** (`compare=previous_period`). `mieru.stats.periods` works out the previous period, pure: `compared_until` is the range up to today (`DateRange(first, min(last, today))`), and `previous_range` is as many days just before `first`, or `None` when it would start before 1970-01-01 or the range starts after today. The previous period is one more pair of the same queries, under the same site, timezone and filters, sent with the current pair through one `asyncio.gather`, so a compared request waits as long as a plain one and sends up to four queries.
- The aggregate counts the previous period over `previous_bounds`: the previous range's UTC bounds, its last day cut at the time of day it is now when the range runs through today, so today at 14:37 is measured against yesterday 00:00-14:37 and not a whole day. `mieru.stats.metrics.change` turns the two counts into the change: whole percent for the counts (`None` from 0), points for `bounce_rate` and seconds for `visit_duration` (`None` without previous visits, which come with the sessions row). Only event metrics asked means no sessions query, for either period.
- The timeseries lists the previous range's buckets, whole days, at the current interval, so the chart draws a whole yesterday under a running today. The two lists pair by index, hours across a clock change too (a 25-hour day against a 24-hour one), and the comparison is shorter when the range runs past today.

## Breakdowns

**One table per property.** A breakdown groups the rows of the table that holds the property, under the aggregate's scope and filters. So a row's numbers are the aggregate's with that row's filter added (a click on a row shows them on the cards), and no query needs a join to fit in the reader's 256 MiB.

| `property` | Read from | Metrics | Rows ordered by |
|---|---|---|---|
| `source`, the UTM tags, `country`, `device`, `browser`, `os` | `events`, then `sessions` for visit metrics | all six | visitors |
| `page` | `events.pathname`, every event on it | `visitors`, `pageviews`, `events` | visitors |
| `entry_page`, `exit_page` | `sessions`, the merged first and last page view | `visits`, `bounce_rate`, `visit_duration` | visits |

Any other metric is `422 unsupported_metric`: it would need a join, which nothing builds yet. Rows come most first, then by value, and an empty value (no UTM tag, a visit without a page view) is never a row.

**Paging.** The first query reads one row more than the page holds; if it comes back, `next_page` is set. For visit metrics on a session property, a second query reads `sessions` for that page's values only (`IN {keys:Array(String)}`), so the order and the page come from one query. The paging values are bound as `row_limit` and `row_offset`, since ClickHouse can read a parameter named `limit` as a setting.

**Entry and exit pages as filters.** They exist only once a visit's partial rows are merged (`argMinMerge(entry_page)`, `argMaxMerge(exit_page)`), so on `sessions` the filter applies to the merged rows. On `events` it keeps the events of those visits: `session_id IN (SELECT session_id FROM sessions ... HAVING ...)`, over the visits started in the range.

## Current visitors

`uniq(visitor_id)` of the site's events in the 5 minutes before the api's clock, with no filters. The dashboard polls it every 30 s: it changes slowly, and a poll is stateless and cacheable, unlike a push.

## The cache

Every stats answer is one Redis string (`mieru.stats.cache`), keyed `cache:stats:` and a SHA-256 of the query: the kind, the site, its timezone, the UTC bounds, the interval, the metrics in order, the filters in any order, the property and the page. A compared query adds `compare` and the previous range's UTC bounds, so a comparison is never served from a plain entry and a month's comparison gets a new key each day; a plain query's key is as it was, and the TTL follows the current range. No key shows a filter value; "today" gets a new key at the site's midnight.

| Range | TTL |
|---|---|
| Ended less than 2 hours ago, or not yet | 30 s |
| Ended 2 hours ago or more | 24 h |
| Current visitors | 10 s |

The 2 hours let the data settle: the writer keeps a visit open 2 hours after its last event, and a lagging writer catches up meanwhile. The cost: seeded or late rows in an older range show only after a day, or a `DEL` of the key.

The services check the membership and the parameters first, so a refused or foreign request never reaches the cache; a failed query stores nothing. A Redis error is a `500`, as everywhere in the api. Two identical requests that miss together both query ClickHouse; at this scale that is cheaper than a lock.

## Limits and errors

**The reader.** The api connects to ClickHouse as `mieru_reader`, and so do `/health/ready` and the install check. It is defined in `ops/clickhouse/users.xml`, mounted into `users.d/` by both compose files, with the password `CLICKHOUSE_READER_PASSWORD`. It can only `SELECT`. Its profile:
- `readonly=1`;
- per query: `max_execution_time=10`, `max_memory_usage` 256 MiB, `max_threads=2`;
- all its queries at once: `max_concurrent_queries_for_user` 16, `max_memory_usage_for_user` 768 MiB.

The limits live in the profile, not in `SETTINGS` sent by the app: `readonly=1` refuses writes and any `SETTINGS` in a query, so no query can raise its own limits. The client waits 15 s, longer than the server's 10 s.

The totals leave over 1 GiB of the server's 2 GiB cap for the writer's inserts, merges and caches. Past either total (a dashboard load with the comparison sends about 17 queries, two loads at once more) ClickHouse answers 202 or 241, a `503` the dashboard retries. The memory total protects inserts; the count can rise once a load test measures it.

**Busy is `503`.** `ClickHouse.select` turns these into `503 stats_unavailable`, logging `stats_unavailable` with the code:
- a request that got no answer (refused, reset, timed out: the driver's `OperationalError` with no code);
- code 159 `TIMEOUT_EXCEEDED`, 241 `MEMORY_LIMIT_EXCEEDED`, 202 `TOO_MANY_SIMULTANEOUS_QUERIES`.

Any other error (bad SQL, a missing table, a wrong password) is a bug or broken config: a loud `500` that the dashboard doesn't retry; a new "busy" code is a `500` until added to the list. The mapping is a method of `ClickHouse`, so ingest, which imports `mieru.stats.events`, loads no driver. The client connects lazily, so the api recovers without a restart.

## Rollups: measure first

There are no rollup tables: raw queries over the sort key should meet the 300 ms target at this scale, and the load test decides. If not, add an hourly rollup fed by a second materialized view, storing `uniqState` sketches for unique counts, since a visitor seen at 10:00 and 11:00 is one visitor.
