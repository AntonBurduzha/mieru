---
id: T19
title: Breakdowns and realtime
mode: agent
status: done
features: [D3, D4]
depends: [T18]
branch: t19-breakdowns-and-realtime
---

# T19 Breakdowns and realtime

## Goal
A member of a site's organization gets the top values of every MVP property, ten at a time with paging (`GET .../stats/breakdown`), and the visitors of the last 5 minutes (`.../stats/realtime`). The filters gain `entry_page` and `exit_page`. All four stats endpoints answer from a Redis cache while it is fresh, and the reader's total load on ClickHouse is capped. The panels and the live badge are T22.

## Context to read
- `docs/architecture/read-path.md` (Caching; "Built in T18"); `data-model.md` "ClickHouse (events)" (`sessions`, entry and exit pages) and "Redis keys" (`cache:stats:{hash}`); `api.md` "Stats endpoints"; `decisions.md` rows 6, 10, 55, 65, 66, 68
- `docs/conventions.md` sections 2, 5 (Stats API), 6.3 (Stats fixtures), 6.4, 6.5, 7.4, 7.7 (Stats); `ops/README.md` section 11
- Patterns, under `apps/backend/`: `stats/query_builder.py` (SQL from constants, `{name:Type}` parameters), `stats/queries.py` (`asyncio.gather`, `fetch`), `services/stats.py` (`readable_site` commits before ClickHouse), `services/auth.py` `authenticate` (a Redis cache with `ex=`), `api/routes/stats.py` (`DateFrom` with an alias), `tests/integration/stats/conftest.py` (`seeded`, `expected_metrics`), `tests/integration/api/test_stats.py` (`member`, `get_stats`, the dead reader)

## Scope
- **In:** the breakdown and realtime queries and endpoints; the `entry_page` and `exit_page` filters on every endpoint; the stats cache on all four endpoints; the reader's per-user limits (T18 review, nit 4); the e2e checks.
- **Out:** panels, "show more", the live badge (T22); visit metrics on `page` and visitors on entry and exit pages (they need joins: after the MVP, with D5); `goal` and `prop:` breakdowns (D5); cache metrics (OpenTelemetry, after the MVP).
- **Changed on purpose** (nothing loosened): `tests/unit/stats/test_filters.py` (nine properties become eleven; `entry_page==/` and `exit_page==/` move from `unknown_filter` to parsing); `tests/unit/stats/test_query_builder.py` (`entry_page` leaves the "outside the whitelist" cases; `city` and the hostile one stay); `tests/integration/api/test_stats.py` (`unknown_filter_series` asks `goal==1` instead of `entry_page==/`); `tests/e2e/test_pipeline.py` (two more checks).
- **Files allowed to change** (code under `apps/backend/`):
  - `src/mieru/stats/{filters,metrics,query_builder,queries}.py`, new `src/mieru/stats/{breakdowns,cache}.py`; `src/mieru/schemas/stats.py`, `src/mieru/services/stats.py`, `src/mieru/api/routes/stats.py`
  - Repo root: `ops/clickhouse/users.xml`
  - Tests: new `tests/unit/stats/test_{breakdowns,cache}.py`, `tests/integration/stats/test_{breakdown,realtime}.py`; new tests (or new cases in a parametrized list) in `tests/unit/stats/test_{filters,query_builder}.py`, `tests/integration/stats/test_{aggregate,timeseries,reader}.py` and `tests/integration/api/test_stats.py`; `tests/integration/stats/conftest.py` (new helpers, and `expected_metrics` takes `entry_page` and `exit_page`); the changed files above
  - Docs: `docs/architecture/{read-path,api,data-model,decisions}.md`, `docs/conventions.md` (sections 1, 5, 6.3, 6.5, 7.7), `ops/README.md` (section 11)

## Interfaces
- **Breakdowns** (`mieru.stats.breakdowns`, pure). `BreakdownProperty` is a `Literal` of the eleven in the conventions' order; `BREAKDOWN_PROPERTIES` its values. Each property is broken down over the table that holds it, and a row's numbers are the aggregate's with the row's filter added, so a click on a row (D6) shows the same numbers on the cards:

  | `property` | Metrics (`BREAKDOWN_METRICS`) | Default, and what orders the rows (`order_metric`) |
  |---|---|---|
  | `source`, `utm_source`, `utm_medium`, `utm_campaign`, `country`, `device`, `browser`, `os` | all six | `visitors` |
  | `page` (`events.pathname`, every event on it) | `visitors`, `pageviews`, `events` | `visitors` |
  | `entry_page`, `exit_page` (the visit's first and last page view) | `visits`, `bounce_rate`, `visit_duration` | `visits` |

  `parse_breakdown_metrics(raw, by) -> list[Metric]`: `parse_metrics` with the order metric as the default, then a metric outside the property's set is `unsupported_metric`. Rows come most first by the order metric, then by value, ascending; an empty value (`''`: no UTM tag, a visit without a page view) is never a row. Page `n` is `limit` rows from `(n - 1) * limit`.
- **Filters:** `FILTER_PROPERTIES` gains `entry_page` and `exit_page` (eleven). On `sessions` they keep the visits whose merged entry page (`argMinMerge`) or exit page (`argMaxMerge`) equals the value; on `events`, the events of those visits: `session_id IN (SELECT session_id FROM sessions WHERE <scope> GROUP BY session_id HAVING ...)`, the visits started in the range (decision 68).
- **Query builder** (pure): `events_breakdown_query(site_id, *, by, start, end, timezone, filters, limit, offset) -> Query` gives rows `(value, visitors, pageviews, events)`, ordered and paged. `sessions_breakdown_query(site_id, *, by, start, end, timezone, filters, limit=None, offset=None, keys=None)` gives `(value, visits, bounces, duration)`, ordered and paged, or, with `keys`, only those values (`{keys:Array(String)}`), unordered. Paging is `LIMIT {row_limit:UInt32} OFFSET {row_offset:UInt32}` (ClickHouse can read a parameter named `limit` as a setting). `realtime_query(site_id, *, since) -> Query`. A `by` outside the table's whitelist raises `ValueError`.
- **`mieru.stats.queries`:** `breakdown(ch, site_id, *, timezone, dates, by, metrics, filters, limit, page) -> BreakdownOut` runs the primary query (`sessions` for entry and exit pages, else `events`) for `limit + 1` rows, the extra one meaning a next page. For a session metric of a session property it then runs `sessions_breakdown_query` with that page's values as `keys`; a value with no visit gets 0. `current_visitors(ch, site_id, *, now) -> int` is `uniq(visitor_id)` of the events with `timestamp >= now - 5 min`.
- **Cache** (`mieru.stats.cache`):
  - `stats_key(kind, site_id, parts) -> str` is `cache:stats:` plus the SHA-256 hex of a canonical JSON (sorted keys) of `CACHE_VERSION`, the kind, the site id and `parts`: the site's timezone, the UTC bounds, the interval, the metrics in order, the filters sorted by property, the property, `limit` and `page`. No filter value appears in a key.
  - `range_ttl(end, now) -> int` is `86400` once the range's UTC end is at least 2 hours before `now`, else `30`; `REALTIME_TTL_S = 10`.
  - `cached(redis, key, ttl_s, model, compute)`: `GET`; a hit is `model.model_validate_json`; a miss awaits `compute()` and stores its JSON with `SET ... EX ttl_s`. An exception from `compute` stores nothing; a Redis error propagates (`500`), as everywhere in the api.
  - The services check the membership and parse the query first, so a refused or foreign request never reads or writes the cache.
- **Services** (`mieru.services.stats`): `get_aggregate` and `get_timeseries` take `redis` after `session`. New: `get_breakdown(session, redis, ch, user_id, site_id, *, period, date_from, date_to, by, metrics, filters, limit, page) -> BreakdownOut` (`by` is `None` when the query has no `property`: `property_required`); `get_realtime(session, redis, ch, user_id, site_id) -> RealtimeOut`, with `now` from `clock.now()`.
- **Schemas** (`mieru.schemas.stats`): `BreakdownRow` (each of the eleven properties `str | None = None`, each of the six metrics `int | None = None`), `BreakdownOut(results: list[BreakdownRow], next_page: int | None = None)`, `RealtimeOut(visitors: int)`.
- **Endpoints** (`api/routes/stats.py`, under `/api/v1`, with a session; `site_id` as `SiteId`; both `response_model_exclude_none` where rows carry only what was asked):

  | Request | Response |
  |---|---|
  | `GET /sites/{site_id}/stats/breakdown?property&period&from&to&metrics&filters&limit&page` | `200 {"results": [{"source": "Google", "visitors": 30}, ...], "next_page": 2}`; each row has its property and the metrics asked; `next_page` only when more rows follow; a page past the end is `{"results": []}` |
  | `GET /sites/{site_id}/stats/realtime` | `200 {"visitors": 7}`: unique visitors with an event in the last 5 minutes; no parameters, no filters |

  Breakdown: `property` is required; its Python name is `by` (`Query(alias="property")`), as `from` is `date_from`. `limit` 1-100 (default 10), `page` 1-1000 (default 1), and an unknown `property` are FastAPI's own `422`. New reasons: `property_required`, `unsupported_metric`. Both: `404`; `503 stats_unavailable`.
- **The reader's total** (`ops/clickhouse/users.xml`, profile `mieru_reader`): `max_concurrent_queries_for_user` 16 (one dashboard load of 7 to 10 queries and most of a second), `max_memory_usage_for_user` 805306368 (768 MiB: three queries at their 256 MiB limit, leaving over 1 GiB of the server's 2 GiB to inserts, merges and caches). Their errors, 202 and 241, are already `503`.

## Acceptance criteria
1. The pure parts are exact: the breakdowns table and `unsupported_metric`; eleven filter properties; the breakdown, entry and exit and realtime SQL with no value in its text, and a property outside the whitelist a `ValueError`; a cache key that every part changes, the filter order doesn't, and no filter value is in; the TTL's 2-hour boundary. (auto: `uv run --directory apps/backend pytest tests/unit/stats`)
2. Over seeded rows, each of the eleven properties' default breakdown equals the answer computed from `generate`'s rows; every metric a row supports equals `aggregate` with the row's filter added; rows are in order, the pages put together give the whole list, `next_page` is set exactly when more rows follow, filters apply, and no row has an empty value. (auto: `uv run --directory apps/backend pytest tests/integration/stats -k breakdown`)
3. `aggregate` and `timeseries` with an `entry_page` or `exit_page` filter equal the answer computed from the rows. (auto: `uv run --directory apps/backend pytest tests/integration/stats -k "aggregate or timeseries"`)
4. `current_visitors` counts an event 4:59 before now and not one 5:01 before, one visitor's two events once, and nothing of another site. (auto: `uv run --directory apps/backend pytest tests/integration/stats -k realtime`)
5. Through the API, a member gets both new shapes, the defaults, paging and each new `reason`; an unknown property, `limit` 0 or 101 and `page` 0 or 1001 are FastAPI's `422`; another organization and an unknown site get `404`; ClickHouse unreachable gives `503`; the tenant-isolation test, unchanged, covers both new routes. (auto: `uv run --directory apps/backend pytest tests/integration/api/test_stats.py tests/integration/test_tenant_isolation.py`)
6. The cache: on each of the four endpoints, a repeat within the TTL answers as before although an event was inserted in between, and another query doesn't; the key's TTL is 30 s for `today` and for `yesterday` at 01:00 local, 24 h for `yesterday` at 02:00 and for older ranges, 10 s for realtime; a `422`, a `404` and a `503` store nothing; another organization's member gets `404` for a site whose answer is cached. (auto: `uv run --directory apps/backend pytest tests/integration/api/test_stats.py -k cache`)
7. As `mieru_reader`, `getSetting` gives `max_concurrent_queries_for_user` 16 and `max_memory_usage_for_user` 805306368. (auto: `uv run --directory apps/backend pytest tests/integration/stats/test_reader.py`)
8. The pipeline test, after its aggregate, gets `breakdown?property=source&period=today` as `[{"source": "news.example", "visitors": 1}]` with no `next_page`, and `realtime` as `{"visitors": 1}`. (auto: `uv run --directory apps/backend pytest -m e2e`)
9. Against the running api with seeded data, each breakdown and its second page in Bruno match a `SELECT` in the SQL client, realtime counts the tracker's page views of the last 5 minutes, a repeated request answers from Redis (`TTL` on its key), and `getSetting` shows the new limits after ClickHouse is recreated. (human: the private lab)

## Tests to write
- `tests/unit/stats/test_breakdowns.py`, `test_cache.py`; new tests in `test_filters.py` and `test_query_builder.py` (1)
- `tests/integration/stats/test_breakdown.py` (2), `test_realtime.py` (4); new tests in `test_aggregate.py`, `test_timeseries.py` (3) and `test_reader.py` (7); in `conftest.py`, `expected_metrics` takes `entry_page` and `exit_page`, and a new `expected_breakdown` computes a breakdown from the rows in plain Python
- `tests/integration/api/test_stats.py` (5, 6), through `member` and `get_stats`, the cache read with `redis_db`; `tests/e2e/test_pipeline.py` (8)

## Proof of done
- CI passes on the PR; its ClickHouse starts from `compose.yaml` with the new `users.xml`.
- D3 and D4 stay `passes: false`: their check also needs `apps/web` (T22).

## Notes
- After the merge's deploy, on the server: `docker compose -f compose.prod.yaml up -d --force-recreate --wait clickhouse` (ops/README.md section 11). A bind-mounted file keeps the old copy until the container is recreated; until then the old limits hold, and nothing breaks. Locally: `docker compose up -d --force-recreate --wait clickhouse`. Seen in the build: after an edit of `users.xml` the container saw no file at that path until it was recreated.
- Tests first (`test-writer`): 4 new files and new cases in 8, about 560 new cases. Before the build each failed on a missing module or name, a 404 of a route that wasn't there, `unknown_filter` for the new filters, no `cache:stats:*` key, or the reader's `(0, 0)` limits. `stats_key` sorts the filters itself; `order_metric` is a function.
- Build: all 1,488 tests and the e2e test pass, with ruff, format and mypy clean.

## Review
**Reviewer, 2026-12-07:** 0 must-fix, 1 should-fix, 7 nits.
1. [should-fix, fixed] `ops/clickhouse/users.xml`, `read-path.md`, `decisions.md` row 71: a dashboard load runs 7 to 10 queries, not about 8, so 16 hold one load and most of a second; the cost line now says a second load at once can get a `503` on a panel. The value stays 16, as approved; the memory total is what protects inserts.
2. [nit, left] `stats/queries.py:138`: on page 1000 of a property with more values, `next_page` is 1001, which the route refuses (`422`).
3. [nit, left] `ops/clickhouse/users.xml:2`: the header still says ClickHouse rereads users files by itself; ops/README.md section 11 says to recreate the container.
4. [nit, left] `ops/README.md` section 11: "the old copy (or none at all)"; on the Linux server it is the old copy, while Docker Desktop showed no file, which would drop `mieru_reader` until the recreate.
5. [nit, left] `decisions.md` row 70 and `read-path.md`: the lists of what goes into the cache key leave out `limit` (and row 70 the kind).
6. [nit, left] `stats/cache.py`, `decisions.md` row 70: "the writer keeps a visit 2 h (decision 55)" overstates decision 55 (the key's expiry); a visit active past 02:00 can still change yesterday's cached numbers.
7. [nit, left] `stats/cache.py`: `CACHE_VERSION` should also rise when a number's formula changes, not only the shape.
8. [nit, left] `read-path.md`: the sample breakdown SQL filters `name = 'pageview'`; the built one counts every event and pages.

**Verifier, 2026-12-07: NEED_HUMAN.** 1-8 pass (exit 0) · 9 human: the lab · pytest 1488 passed · e2e 1 passed · ruff, format, mypy clean · D3, D4 stay false (their check needs `apps/web`, T22) · Scope clean · Test integrity clean. CI runs on the PR.

**Stand, 2026-12-07:** the lab's requests, SQL, `print`, both "Зламай", the cache helpers and realtime through ingest and the writer were proven on a scratch worktree against `mieru_test` and Redis 13, with the same seed as the developer's site 5; nothing of it is left.

**Done, 2026-12-08:** the developer followed the lab and confirmed 9. Before the commit: pytest 1488 passed, e2e 1 passed, ruff, format and mypy clean. D3, D4 stay `passes: false` until T22.
