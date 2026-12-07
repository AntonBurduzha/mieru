---
id: T18
title: Stats query builder
mode: human
status: done
features: [D1, D2]
depends: [T14]
branch: t18-stats-query-builder
---

# T18 Stats query builder

## Goal
A member of a site's organization gets the site's headline numbers and trend for any MVP period, in the site's timezone, filtered by a session property or a page: `GET .../stats/aggregate` and `.../stats/timeseries`. Every stats query runs as a read-only ClickHouse user under time, memory and thread limits, and a busy or unreachable ClickHouse answers `503 stats_unavailable`, the install check included. The seed tool gives the tests, and the developer, traffic with known answers. The web half of D1 and D2 is T21.

## Context to read
- `docs/architecture/read-path.md`; `data-model.md` "ClickHouse (events)" (`sessions` and how it's read); `api.md` "Dashboard API"; `decisions.md` rows 5, 6, 9, 16, 64
- `docs/conventions.md` sections 2, 3 (`mieru_reader`), 5 (Stats API, error codes, Tools), 6.3 (ClickHouse fixtures), 6.4, 6.5, 7.4, 7.7 (Stats); `ops/README.md` sections 5 and 11
- Patterns, under `apps/backend/`: `services/sites.py` `check_install` (membership, commit, then ClickHouse), `api/routes/sites.py` (`SiteId`), `stats/events.py` (bound parameters; `ClickHouse` imported only for type checking, so ingest loads no driver), `core/clickhouse.py`, `tools/create_site.py` (a CLI), `writer/inserter.py` (`insert_rows`), `tests/integration/conftest.py` (`ch`, `site_id`), `tests/factories.py` (`make_event`, `insert_events`)

## Scope
- **In:** the read-only user and its limits; `stats_unavailable`; periods, metrics, filters, the query builder; the two endpoints; the seed tool; the stats check in the pipeline test.
- **Out:** breakdowns, current visitors and the stats cache (T19); filters on `entry_page` and `exit_page` (T19, with their breakdowns); a `change` other than `null`, goals and `prop:` filters (after the MVP); the dashboard (T21); rollup tables (decision 9).
- **Changed on purpose** (nothing loosened): `tests/unit/api/test_app.py` (its fake `ClickHouse` takes `reader`); `tests/integration/api/test_health.py` ("ClickHouse is down" moves the reader's URL too, since the api reads through it); `tests/integration/conftest.py` (the reader's URL for `mieru_test`); `tests/e2e/conftest.py` and `test_pipeline.py` (the stats check of conventions 6.5).
- **Files allowed to change** (code under `apps/backend/`):
  - `src/mieru/core/{errors,config,clickhouse}.py`; `src/mieru/stats/events.py`; new `src/mieru/stats/{periods,metrics,filters,query_builder,queries}.py`
  - new `src/mieru/schemas/stats.py`, `src/mieru/services/stats.py`, `src/mieru/api/routes/stats.py`; `src/mieru/api/app.py`; new `src/mieru/tools/seed.py`
  - Repo root: `.env.example`, `compose.yaml`, `compose.prod.yaml`, new `ops/clickhouse/users.xml`, `ops/server.env.example`, `ops/rehearsal.env`, `.github/workflows/ci.yml`
  - Tests: new `tests/unit/stats/`, `tests/unit/tools/test_seed.py`, `tests/integration/stats/`, `tests/integration/api/test_stats.py`, `tests/integration/tools/test_seed.py`; new tests only in `tests/unit/core/test_{clickhouse,errors,config}.py` and `tests/integration/api/test_sites.py`; the changed files above
  - Docs: `docs/architecture/{read-path,api,data-model,decisions,deployment}.md`, `docs/conventions.md` (sections 1, 3, 5, 6.3, 6.5, 7.7), `ops/README.md` (sections 5, 11), `CLAUDE.md` (Commands)

## Interfaces
- **The reader** (`ops/clickhouse/users.xml`, mounted as `/etc/clickhouse-server/users.d/mieru.xml` by `compose.yaml` and `compose.prod.yaml`): user `mieru_reader`, password `from_env="CLICKHOUSE_READER_PASSWORD"`, `SELECT` on `mieru.*` and `mieru_test.*` only; its profile has `readonly=1`, `max_execution_time=10`, `max_memory_usage=268435456` (256 MiB), `max_threads=2`. CI starts ClickHouse with `docker compose up -d --wait clickhouse`, since a service container can't mount the file. Local password `mieru`; the server's is `openssl rand -hex 32`.
- **Settings:** `clickhouse_reader_url: Secret[AnyHttpUrl] | None = None` (`CLICKHOUSE_READER_URL`, e.g. `http://mieru_reader:mieru@localhost:8123/mieru`). It is optional, so the unit tests' bare `Settings` stay valid; `compose.prod.yaml` builds it from `${CLICKHOUSE_READER_PASSWORD:?}`, so production can't start without it.
- **`mieru.core.clickhouse`:** `ClickHouse(settings, *, reader=False)`; `reader=True` connects with `clickhouse_reader_url` (or `clickhouse_url` when it's unset: unit tests, an old `.env`) and a 15 s receive timeout. The api builds its client so, and `/health/ready` and `verify` read through it. `ClickHouse.select(sql, parameters) -> list[tuple[Any, ...]]` runs a read with bound parameters. A failed connect or transport error (`OperationalError` with no `code`) and the server codes 159 (`TIMEOUT_EXCEEDED`), 241 (`MEMORY_LIMIT_EXCEEDED`) and 202 (`TOO_MANY_SIMULTANEOUS_QUERIES`) log `stats_unavailable` (`code`) and raise `StatsUnavailable`; any other error propagates (`500`). `has_events` uses it.
- **Error:** `StatsUnavailable` (`stats_unavailable`, 503) in `mieru.core.errors`.
- **Periods** (`mieru.stats.periods`, pure). `today` is the site's local date (`clock.now()` in its timezone). `DateRange(first, last)` holds local dates, inclusive:

  | `period` | Range |
  |---|---|
  | `today`, `yesterday` | that day |
  | `7d`, `30d` (the default) | the 7 or 30 days ending today |
  | `month` | this calendar month, first to last day |
  | `12mo` | the first day of the month 11 months ago to the last day of this month |
  | `custom` | `from` to `to` (`YYYY-MM-DD`), both needed, `from <= to`, at most 366 days |

  A day runs from local midnight to the next local midnight, turned into UTC with `zoneinfo`, so it has 23 or 25 hours across a daylight-saving change. `interval` defaults to `hour` for a range of up to 2 days and `day` beyond; `hour` over a longer range is refused. Buckets are made in Python, one per day or local hour of the range, oldest first, with zeros where nothing happened. A day bucket is `YYYY-MM-DD`; an hour bucket is its local start with the offset, `2026-10-25T03:00:00+03:00`, unique even when the clocks go back.
  Names: `Period` and `Interval` (`Literal`s); `DateRange` (a frozen dataclass); `resolve_period(period, today, *, date_from=None, date_to=None) -> DateRange`; `utc_bounds(dates, timezone) -> tuple[datetime, datetime]` (aware UTC, end exclusive); `choose_interval(dates, interval) -> Interval` (`interval` may be `None`); `buckets(dates, timezone, interval) -> list[str]`. A refusal is `ValidationFailed` with `details={"reason": ...}`.
- **Metrics** (`mieru.stats.metrics`): `visitors` (`uniq(visitor_id)`: daily ids, decision 6), `pageviews` (events named `pageview`) and `events` (all) come from `events` by `timestamp`. `visits`, `bounce_rate` (the share of visits with exactly one page view, a whole percent) and `visit_duration` (the mean `max(last_seen) - session_start`, whole seconds) come from `sessions`, grouped by `session_id` and placed by `session_start`; both are 0 with no visits. Rounding is Python's `round`. `metrics` is a comma list: unknown names are refused, repeats dropped. Defaults: aggregate `visitors,visits,pageviews,bounce_rate,visit_duration`; timeseries `visitors`. Names: `Metric` (a `Literal`), `METRICS` (the six, in that order), `EVENT_METRICS`, `SESSION_METRICS`, `AGGREGATE_DEFAULT`, `TIMESERIES_DEFAULT`, `parse_metrics(raw, *, default) -> list[Metric]` (`raw` may be `None` or empty: the default).
- **Filters** (`mieru.stats.filters`): `property==value` pairs joined by `;`, empty parts ignored, equality only, each property once, a value of at most 2,000 characters. `source`, `utm_source`, `utm_medium`, `utm_campaign`, `country`, `device`, `browser` and `os` are columns of both tables. `page` is `events.pathname`; on session metrics it keeps the visits with a page view of that path in the range (`session_id IN (subquery)`). Names: `FILTER_PROPERTIES` (the nine), `Filter(property, value)` (a frozen dataclass), `parse_filters(raw) -> list[Filter]` (`None` or empty: none).
- **Query builder** (`mieru.stats.query_builder`, pure): `Query(sql, parameters)` (a frozen dataclass); `events_query(site_id, *, start, end, timezone, filters, interval=None) -> Query` and `sessions_query(...)` with the same arguments; `start` and `end` are `utc_bounds`'s. SQL text comes only from constants and the whitelists, and a `Filter` whose property isn't in `FILTER_PROPERTIES` raises `ValueError`. The site id, the bounds, the timezone and every filter value are bound `{name:Type}` parameters.
- **`mieru.stats.queries`:** `aggregate(ch, site_id, *, timezone, dates, metrics, filters) -> dict[Metric, int]` (keys in the order of `metrics`); `timeseries(ch, site_id, *, timezone, dates, interval, metrics, filters) -> list[TimeseriesPoint]`. `ch` is a `ClickHouse`, `dates` a `DateRange`, `filters` a list of `Filter`. Each runs only the queries its metrics need, concurrently (`asyncio.gather`).
- **`mieru.services.stats`:** `get_aggregate(session, ch, user_id, site_id, *, period, date_from, date_to, metrics, filters) -> AggregateOut`; `get_timeseries(..., interval) -> TimeseriesOut`. `metrics` and `filters` are the raw query strings (`str | None`). Any membership reads, anything else is `404`. The transaction ends before ClickHouse, as in `check_install`.
- **Schemas** (`mieru.schemas.stats`): `MetricValue(value: int, change: float | None = None)`, `AggregateOut(results: dict[Metric, MetricValue])`, `TimeseriesPoint(date: str, <each metric>: int | None = None)`, `TimeseriesOut(results: list[TimeseriesPoint])`.
- **Endpoints** (`api/routes/stats.py`, under `/api/v1`, with a session; `site_id` as `SiteId`):

  | Request | Response |
  |---|---|
  | `GET /sites/{site_id}/stats/aggregate?period&from&to&metrics&filters` | `200 {"results": {"visitors": {"value": 120, "change": null}, ...}}`, in the order asked |
  | `GET /sites/{site_id}/stats/timeseries?period&from&to&metrics&filters&interval` | `200 {"results": [{"date": "2026-11-01", "visitors": 10}, ...]}`, only the metrics asked |

  Both: `404`; `503 stats_unavailable`; `422 validation_failed` with `details.reason` one of `unknown_metric`, `malformed_filter`, `unknown_filter`, `duplicate_filter`, `filter_too_long`, `dates_required`, `dates_without_custom`, `from_after_to`, `range_too_long`, `interval_too_fine` (an unknown `period` or `interval`, or a bad date, is FastAPI's own `422`).
- **Seed** (`mieru.tools.seed`): `generate(site_id, *, events, days, end, seed) -> list[EventRow]` is pure and deterministic: exactly `events` rows, whole seconds, all in `[end - days, end)`, in sessions of 1 to 6 page views, some with a `signup` event; a session's rows share its id, its start (its first row, a page view) and its session columns; a visitor's id changes with the UTC day. `python -m mieru.tools.seed --site-id <id> [--events 1000] [--days 30] [--seed 1] [--end <ISO 8601, default now>]` inserts them through `CLICKHOUSE_URL` in blocks of 10,000 with `insert_rows` and a token made from its arguments, so a rerun with the same ones stores nothing twice, and prints `inserted <n> events for site <id>`. As in `create_site`: `parse_args(argv)`, `run(args, ch, *, env) -> int` (the exit code; `ch` is a `ClickHouse`, `env` the setting) and `main(argv)`, which builds both from the settings. With `ENV=prod` it writes nothing and exits 1 (T27 decides how the demo site is seeded).

## Acceptance criteria
1. Periods, metrics, filters and the query builder are pure and exact: each table row above, Kyiv's 23- and 25-hour days, every `reason`, and no value in any SQL text. (auto: `uv run --directory apps/backend pytest tests/unit/stats`)
2. As `mieru_reader`, `getSetting` gives `readonly` 1, `max_execution_time` 10, `max_memory_usage` 268435456, `max_threads` 2, and an `INSERT` and a query with `SETTINGS max_execution_time = 60` are refused. `select` turns codes 159, 241 and 202 and a dead port into `StatsUnavailable`, and lets a syntax error through. `CLICKHOUSE_READER_URL` is read as a secret. (auto: `uv run --directory apps/backend pytest tests/integration/stats/test_reader.py tests/unit/core`)
3. `aggregate` over seeded rows equals the answer computed from `generate`'s rows, for a period and with `source`, `country` and `page` filters; small built cases give the bounce rate, the duration, an event at 23:30 UTC counted on the next day in `Europe/Kyiv`, and zeros for an empty period. (auto: `uv run --directory apps/backend pytest tests/integration/stats -k aggregate`)
4. `timeseries` gives one bucket per local day, 24 hours on a normal Kyiv day and 23 and 25 on its daylight-saving days with their offsets, zeros where empty, and daily page views that add up to the aggregate's. (auto: `uv run --directory apps/backend pytest tests/integration/stats -k timeseries`)
5. Through the API, a member gets both shapes, the defaults and each `reason`; another organization and an unknown site get `404`; the tenant-isolation test, unchanged, covers both routes. (auto: `uv run --directory apps/backend pytest tests/integration/api/test_stats.py tests/integration/test_tenant_isolation.py`)
6. With ClickHouse unreachable, `aggregate`, `timeseries` and `verify` answer `503 stats_unavailable` in the error shape. (auto: `uv run --directory apps/backend pytest tests/integration/api -k unavailable`)
7. The seed tool is deterministic and exact; the CLI stores the rows, a rerun stores nothing new, and `ENV=prod` exits 1 with nothing stored. (auto: `uv run --directory apps/backend pytest tests/unit/tools/test_seed.py tests/integration/tools/test_seed.py`)
8. The pipeline test, after its writer cycle, asks the API for `aggregate?period=today` as the site's owner and gets 1 visitor, 1 visit, 2 page views and 3 events. (auto: `uv run --directory apps/backend pytest -m e2e`)
9. Both compose files give ClickHouse the users file and the password, and the api the reader's URL. (auto: `docker compose config clickhouse | grep -q users.d/mieru.xml && docker compose -f compose.prod.yaml --env-file ops/rehearsal.env config api | grep -q CLICKHOUSE_READER_URL`)
10. Against the running api with seeded data, each period and a filter in Bruno match a `SELECT` in the SQL client, and with ClickHouse stopped the api answers `503`, then recovers once it's back, without a restart. (human: the private tutorial)

## Tests to write
- `tests/unit/stats/test_{periods,metrics,filters,query_builder}.py` (1); `tests/unit/core/test_{clickhouse,errors,config}.py` (2: a fake client raising the driver's errors; `StatsUnavailable` is 503; the reader URL is a secret)
- `tests/integration/stats/conftest.py` (a reader client for `mieru_test`), `test_reader.py` (2), `test_aggregate.py` (3), `test_timeseries.py` (4): rows from `generate` and `make_event`, inserted with `insert_events`, under the `site_id` fixture
- `tests/integration/api/test_stats.py` (5, 6) through `auth_client`, `register_verified` and `log_in`, with the site's events in ClickHouse; the reader on a dead port for 6; `verify`'s `503` in `test_sites.py`
- `tests/unit/tools/test_seed.py`, `tests/integration/tools/test_seed.py` (7); `tests/e2e/test_pipeline.py` (8)

## Proof of done
- CI passes on the PR, with ClickHouse started from `compose.yaml`.
- D1 and D2 stay `passes: false`: their check also needs `apps/web` (T21).

## Notes
- Production, once, before the merge: add `CLICKHOUSE_READER_PASSWORD` to the server's `.env`, and recreate `clickhouse` from this branch's `compose.prod.yaml` (ops/README.md section 11). Without it the deploy restarts the api with a user ClickHouse doesn't know, and stops at the api's `/health/ready`.
- Locally: `CLICKHOUSE_READER_URL` goes into `.env` by hand, and `docker compose up -d clickhouse` recreates the container; the data stays in its volume.
- The error mapping is a method of `ClickHouse`, so `stats.events` still imports the driver only for type checking: importing even its exceptions loads the whole driver into ingest.
- After Gate 1, before the tests: the Interfaces gained the exact names the tests import, `range` became `dates` (it shadowed the builtin), and the reader URL is no longer required when `ENV=prod`. Three existing tests build production `Settings` without it, and `compose.prod.yaml`'s `:?` already stops a server without the password.
- Tests first (`test-writer`), written by Claude before the build in human mode: 289 new tests. Before the build each failed on a missing module or name, or the 404 of a route that wasn't there; the existing 813 passed. A prototype on a stand (a scratch worktree, its own ClickHouse with the reader user) passed all 1,102 and the e2e test, after one change on purpose: `test_health.py`'s "ClickHouse is down" now moves the reader's URL too. The developer's settings, with no reader URL yet, had hidden it.

## Review
**Before the review, 2026-12-07:** `.env.example`'s reader line had lost the second half of its comment ("unset, the api reads as CLICKHOUSE_URL"); restored.

**Reviewer, 2026-12-07:** 0 must-fix, 3 should-fix, 5 nits.
1. [should-fix, fixed] `api/routes/stats.py`: `custom` with dates at the calendar's ends (`from=9999-12-30&to=9999-12-31`, or `0001-01-01` on a `Europe/Kyiv` site) overflowed in `utc_bounds` and answered `500`. `from` and `to` are bounded to 1970-01-01 through 2105-12-31, what ClickHouse's `DateTime` holds, so such a date is FastAPI's own `422`. Its new test failed before the fix.
2. [should-fix, fixed] `api.md`: the overview row offered `from`/`to` instead of `period`; they need `period=custom`.
3. [should-fix, fixed] `CLAUDE.md`, `conventions.md` section 5: the seed gives the same rows for the same arguments only with `--end`; without it the end is now.
4. [nit, design, left for T19] `ops/clickhouse/users.xml`: the profile bounds each query, not the reader's total, so about 8 heavy queries at once could reach the server's 2 GiB cap and fail the writer's inserts. `max_concurrent_queries_for_user` and `max_memory_usage_for_user` would bound it, and their errors (202, 241) already answer `503`. T19 adds the cache and the breakdowns, and picks the values.
5. [nit, fixed] tests: `getattr(..., "clickhouse_reader_url", None)`, left from before the field existed, reads the field directly.
6. [nit, fixed] tests: the reader's URL and 15 s timeout, and an `--end` without an offset read as UTC, each have a unit test now.
7. [nit, fixed] `ops/README.md` section 11: a later rollback past T18 has the same `users.xml` hazard; a paragraph says what to do.
8. [nit, left] the spec: after Gate 1, the reader URL stopped being required with `ENV=prod`, and criterion 2 lost that check (Notes say why). Raised with the developer in run 2.

**Verifier, 2026-12-07: DONE.** 1-9 pass (exit 0) · 10 human: confirmed in run 2 · pytest 1109 passed · e2e 1 passed · D1, D2 stay false (their check needs `apps/web`, T21) · Scope clean · Test integrity clean.

**Done, 2026-12-07:** the developer followed the tutorial against the running api, confirmed criterion 10 with `/task T18`, and had Claude apply the review's fixes; final verdict DONE.
