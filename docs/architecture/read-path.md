# Read path: dashboard queries

> Part of the [system design](README.md).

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

**One dashboard load is about eight queries** (top numbers, chart, six breakdowns), sent in parallel. Each is a single aggregate over one site's slice of `events` or `sessions`:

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

**Query builder.** The API never accepts SQL or column names from the client. Metrics, dimensions and filters come from fixed lists and are turned into parameterised queries. `site_id` is added by the server after the membership check; this is the tenant boundary in ClickHouse.

**Caching**

| Range | TTL | Reason |
|---|---|---|
| Ended less than 2 hours ago, or not yet | 30 s | Data is still arriving |
| Ended 2 hours ago or more | 24 h | The data cannot change any more |
| Current visitors | 10 s | Shown as "live"; the dashboard polls every 30 s |

The cache key is a hash of the site, the kind of query and everything that shapes its answer, the site's timezone included ("Built in T19" below).

**Guard rails for a 2 GB ClickHouse:** every query runs with a time limit (10 s), a memory limit and a low thread count, so one expensive query cannot starve inserts.

## Built in T18: aggregate and timeseries

The endpoints and their errors are in [api.md](api.md), "Stats endpoints"; the parameters in [conventions.md](../conventions.md) section 5. The cache and the breakdowns came in T19 (below).

**One request, in order** (`mieru.services.stats`, then `mieru.stats.queries`):
1. The membership check reads the site from Postgres (`404` for anything else), and the transaction ends there, so a slow ClickHouse never holds a Postgres connection.
2. `today` is `clock.now()` in the site's timezone; `resolve_period` turns the period into local dates, both ends included, and `utc_bounds` turns them into UTC instants, end exclusive. Each day runs from local midnight to the next one, through `zoneinfo`, so a daylight-saving day has 23 or 25 hours.
3. `parse_metrics` and `parse_filters` check the query string against fixed lists.
4. `mieru.stats.query_builder` builds two queries, one over `events` and one over `sessions`. `asyncio.gather` sends them together, so the wait is the slower one, not the sum. A query whose metrics nobody asked for isn't sent.

**Where each metric comes from**

| Metric | Table | Placed in time by |
|---|---|---|
| `visitors` (`uniq(visitor_id)`: daily ids, [decision 6](decisions.md)), `pageviews`, `events` | `events` | each event's `timestamp` |
| `visits`, `bounce_rate` (share of visits with one page view, whole percent), `visit_duration` (mean `max(last_seen) - session_start`, whole seconds) | `sessions`, merged by `session_id` | the visit's `session_start` ([decision 68](decisions.md)) |

ClickHouse returns counts; the ratios are computed in Python with `round`, and are 0 for a period without visits.

**Filters.** The eight session properties (`source`, the three UTM tags, `country`, `device`, `browser`, `os`) are columns of both tables, so each is one equality on either query. `page` is `events.pathname`: on `events` it keeps the events on that path, and on `sessions` it keeps the visits with a page view of that path in the range, through `session_id IN (SELECT session_id FROM events WHERE ...)`.

**The SQL is constants.** Every fragment is a constant in `query_builder`, chosen through a fixed dictionary, and a filter outside the list raises `ValueError` (a bug, not a user error). The site id, the bounds, the timezone and every filter value are `{name:Type}` parameters, which ClickHouse receives apart from the SQL.

**Buckets** ([decision 67](decisions.md)). `interval` is `hour` for a range of up to 2 days and `day` beyond; `hour` over a longer range is refused. ClickHouse groups by `toDate(timestamp, tz)` or the Unix time of `toStartOfHour(timestamp, tz)`, and returns only the buckets that have rows. Python lists every bucket of the range, oldest first, and fills the missing ones with zeros. A day is labelled `2026-11-01`, and an hour by its local start with the offset, `2026-10-25T03:00:00+03:00`, so the two 03:00 hours of the night the clocks go back stay apart.

**The reader** ([decision 65](decisions.md)). The api connects to ClickHouse as `mieru_reader` (`ops/clickhouse/users.xml`), and so do `/health/ready` and the install check. Its profile has `readonly=1`, `max_execution_time=10`, `max_memory_usage` 256 MiB and `max_threads=2`. `readonly=1` refuses writes, and also any `SETTINGS` in a query, so no query can raise its own limits. The client waits 15 s for an answer, longer than the server's 10 s limit.

**Busy is `503`** ([decision 66](decisions.md)). `ClickHouse.select` turns a request that got no answer (refused, reset, timed out) and the codes 159 (`TIMEOUT_EXCEEDED`), 241 (`MEMORY_LIMIT_EXCEEDED`) and 202 (`TOO_MANY_SIMULTANEOUS_QUERIES`) into `503 stats_unavailable`, and logs `stats_unavailable` with the code. Any other error is a bug or a broken config, and stays a `500`. The client connects lazily and tries again on the next request, so the api recovers when ClickHouse is back, without a restart.

## Built in T19: breakdowns, current visitors, the cache

The endpoints are in [api.md](api.md), "Stats endpoints".

**One table per property** ([decision 69](decisions.md)). A breakdown groups the rows of the table that holds the property, under the same scope and filters as the aggregate, so a row's numbers are the aggregate's with that row's filter added. A click on a row (D6) then shows the same numbers on the cards.

| `property` | Read from | Metrics | Rows ordered by |
|---|---|---|---|
| `source`, the UTM tags, `country`, `device`, `browser`, `os` | `events`, then `sessions` for visit metrics | all six | visitors |
| `page` | `events.pathname`, every event on it | `visitors`, `pageviews`, `events` | visitors |
| `entry_page`, `exit_page` | `sessions`, the merged first and last page view | `visits`, `bounce_rate`, `visit_duration` | visits |

Any other metric is `422 unsupported_metric`: it would need a join between the tables. Rows come most first, then by value, and an empty value (no UTM tag, a visit without a page view) is never a row.

**Paging.** The first query reads one row more than the page holds; if it comes back, `next_page` is set. When a session property is asked for visit metrics too, a second query reads `sessions` for that page's values only (`IN {keys:Array(String)}`), so the order and the page come from one query. The paging values are bound as `row_limit` and `row_offset`, since ClickHouse can read a parameter named `limit` as a setting.

**Entry and exit pages as filters.** They exist only once a visit's partial rows are merged (`argMinMerge(entry_page)`, `argMaxMerge(exit_page)`), so on `sessions` the filter applies to the merged rows. On `events` it keeps the events of those visits: `session_id IN (SELECT session_id FROM sessions ... HAVING ...)`, over the visits started in the range ([decision 68](decisions.md)).

**Current visitors** are `uniq(visitor_id)` of the site's events with a timestamp in the 5 minutes before the api's clock. No filters.

**The cache** ([decision 70](decisions.md), `mieru.stats.cache`). Every stats answer is one Redis string, `cache:stats:` and a SHA-256 of the query: the kind, the site, its timezone, the UTC bounds, the interval, the metrics in order, the filters in any order, the property and the page. A key never shows a filter value, and "today" gets a new key at the site's midnight. The services check the membership and the parameters first, so a refused or foreign request never reaches the cache, and a failed query stores nothing. A Redis error is a `500`, as everywhere in the api. Two identical requests that miss together both query ClickHouse; at this scale that is cheaper than a lock.

**The reader's total** ([decision 71](decisions.md)). Besides each query's limits, the profile caps all of the reader's queries at once: 16 of them and 768 MiB together. A dashboard load runs 7 to 10 queries (aggregate 2, timeseries 1, realtime 1, and 1 or 2 for each of the three panels), so two loads at the same moment can pass 16. Past either cap, ClickHouse answers 202 or 241, which is already `503`, and the dashboard retries it.

**Rollups: measure first.** Raw queries with the right sort key are expected to meet the 300 ms target at this scale. If the load test says otherwise, the next step is an hourly rollup table fed by a second materialized view. One detail matters there: **unique counts cannot be added up.** A visitor seen at 10:00 and at 11:00 is one visitor, not two, so an hourly table must store a mergeable sketch (`uniqState`) rather than a number, and the query merges sketches across hours. Page views, by contrast, are plain sums.
