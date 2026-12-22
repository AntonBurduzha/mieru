---
id: T33
title: Simplify and dedupe the backend
status: build
features: []
depends: [T31]
branch: t33-simplify-backend
---

# T33 Simplify and dedupe the backend

## Goal
The backend says each thing once: one property list, one stats scope, one service lifecycle, one URL parser, shared test fixtures, and no dead config. Behaviour, endpoints, Redis keys, tables and the OpenAPI schema stay exactly as they are; no test loses a case or an assertion. The web app, the tracker and ops get the same pass in T34.

## Context pack
- **Docs:** `docs/conventions.md` sections 2 (layers), 3 "Settings", 4 "Python" and "Comments", 6.1 and 6.8 (tests); `docs/reference/backend-names.md` "Session record" and "Names by area" (the names this task moves or adds); `docs/reference/backend-tests.md` "Databases and fixtures" (where fixtures live; slice 4 moves some).
- **Code to follow:** `stats/breakdowns.py:28` (`get_args` over a `Literal`, the pattern for one property list); `core/ratelimit.py:4` (`hit`, the one rate-limit counter); `core/health.py` (pure helpers that slice 3 extends); `tests/integration/api/conftest.py:139` (`Account`, the shape of a shared fixture).
- **Rules for this task:**
  - A refactor, not a feature: every endpoint, status code, response body, header, Redis key and hash field, log event, span and metric name stays the same.
  - `scripts/check.sh backend` green after every slice; `--full` (the pipeline test) at the end.
  - Never delete, skip or weaken a test. A test that moves keeps every assertion and case; a parametrized table keeps one case per old test, so the collected count never drops.
  - Tests come first only for the new helpers (`Scope`, `core.urls`, `core.lifecycle`, `error_span`, `backlog`, `health.ready`, the `Settings` origins). Where a name moves or a signature changes, `test-writer` adapts the existing tests' imports and call sites in the same slice, and changes nothing they assert. For those, failing on the new name's `ImportError` is the expected red.
  - Layers hold: `core` imports nothing from `stats`, `services`, `api`, `ingest` or `writer`. Routes call one service function.
  - Time from `mieru.core.clock`; errors as `AppError` subclasses; no IP, user agent or body logged.
  - `resend_api_key` and `email_from` stay in `Settings` and `.env.example`: the Resend sender is an open question (decision 60).
  - Comments follow conventions section 4 "Comments": a moved line keeps its comment only if it still earns it.
  - A library API (FastAPI query-parameter models, SQLAlchemy `Annotated` columns, Pydantic aliases): Context7 first.
  - A name other code relies on, added or moved, is updated in `docs/reference/backend-names.md` in the same slice.

## Scope
- **In:** the backend source and tests listed below, `.env.example`, and the three reference docs.
- **Out:** the web app, its tests, the tracker, ops, CI and `scripts/diff-check.sh` (T34). Left as they are on purpose: `Counters` beside OTel (decision 50), `accepts_gzip`, `FallbackQueue`, `QuotaExceeded` and the `AppError` overrides, `test_sites.py`'s denial table, the DST tests, `ClickHouse.select(sql, parameters)` (taking a `Query` would make `core` import `stats`), `ch_migrate.migrate`'s return value (its tests use the list).
- **Files allowed to change:**
  - `apps/backend/src/mieru/stats/{breakdowns,filters,metrics,queries,query_builder}.py`, `services/{stats,sites,auth}.py`, `api/routes/{stats,auth,sites,health}.py`, `api/{app,deps,origin}.py`, `schemas/stats.py`
  - `apps/backend/src/mieru/core/{config,telemetry,security,health}.py`, new `core/lifecycle.py` and `core/urls.py`; `models/*.py`
  - `apps/backend/src/mieru/ingest/{stream,routes,bots,pipeline,app}.py`, `writer/{__main__,consumer,sources,enrich,sessions}.py`, `worker/{__main__,rotation}.py`, `stats/cache.py`
  - `apps/backend/tests/**` (conftests, `factories.py`, test files; new `tests/integration/writer/conftest.py`, `tests/unit/core/test_urls.py`, `tests/unit/core/test_lifecycle.py`)
  - `.env.example`; `apps/web/src/api/schema.d.ts` (regenerated, only if criterion 3 needs it); `docs/reference/backend-names.md`, `docs/reference/backend-tests.md`, `docs/reference/layout.md`

## Interfaces
- The one property list is `mieru.stats.breakdowns.BreakdownProperty` (name kept) and `BREAKDOWN_PROPERTIES = get_args(BreakdownProperty)`; `filters.FILTER_PROPERTIES` is that same tuple, and the unused `breakdowns.SESSION_PROPERTIES` goes. `breakdowns._PAGE`/`_VISIT` use `metrics.EVENT_METRICS`/`SESSION_METRICS`. `query_builder`'s `SESSION_FILTERS` and `SESSION_COLUMN_VALUES` come from one table, and one `{page: (merge, alias)}` table replaces the four `VISIT_PAGE_*` dicts. `TimeseriesPoint` and `BreakdownRow` share a metric-fields base, field order kept.
- `mieru.stats.query_builder.Scope(site_id, timezone, start, end, filters)`, frozen dataclass, `.parameters() -> dict[str, object]`. `events_query(scope, *, metrics, interval=None)`, `sessions_query(scope, ...)`, `events_breakdown_query(scope, *, by, ..., limit, offset)`, `sessions_breakdown_query(scope, ..., keys=None)`. `queries.aggregate/timeseries/breakdown` keep their public signatures and build the `Scope` once (one `utc_bounds` per call).
- `mieru.schemas.stats.StatsRange(period, date_from, date_to, metrics, filters)`: one FastAPI query model (`Annotated[StatsRange, Query()]`) for the aggregate, timeseries and breakdown routes; aliases `from`/`to` kept.
- `services.sites.site_for(session, user_id, site_id, *, owner=False) -> Site` (public); `services.stats.readable_site` and `check_install` use it.
- `mieru.core.security.short_hash(value) -> str`; `services.auth` and `api.deps.client_key` use it. `ingest.stream.count_event` calls `core.ratelimit.hit`.
- `Settings.app_origin`, `Settings.ingest_origin`, `Settings.otlp_base` (properties, no trailing `/`).
- `mieru.core.lifecycle`: `stop_on_signals(stop)`, `async wait_stop(stop, seconds) -> bool` (true when stopped), `run_service(name, run)` (logging, telemetry, `asyncio.run`, flush). `mieru.core.urls`: `host(url) -> str | None` (lowercase, no `www.`), `parent_domains(host)`.
- `mieru.core.telemetry.error_span(name, **kwargs)`: a context manager that marks the span `ERROR` with no exception details. `mieru.ingest.stream.backlog(redis, *, now) -> (length, oldest_age_s)`. `mieru.core.health.ready(response, probes)` and one liveness/version router used by api and ingest at their current paths.
- Dead settings removed: `loadtest_secret`, `stripe_secret_key`, `stripe_webhook_secret`, `stripe_price_starter`, `stripe_price_pro`, `mieru_version`.

## Acceptance criteria
1. Behaviour is unchanged: the unit, integration and pipeline tests pass. (auto: `scripts/check.sh backend --full`)
2. No test is lost: at least 1,530 tests are collected (the count on `main`), plus the new ones. (auto: `cd apps/backend && test "$(uv run pytest --collect-only -q | tail -n 1 | grep -oE '^[0-9]+')" -ge 1530`)
3. The OpenAPI schema is unchanged. (auto: `pnpm --dir apps/web api:types && git diff --exit-code apps/web/src/api/schema.d.ts`)
4. The models match the migrations. (auto: `cd apps/backend && uv run alembic check`, with `docker compose up -d`)
5. The property list exists once: `FILTER_PROPERTIES`, `BREAKDOWN_PROPERTIES` and `BreakdownRow`'s property fields are the same tuple. (auto: `cd apps/backend && uv run pytest tests/unit/stats -k one_property_list`)
6. The new helpers do what their names say: `Scope.parameters`, `host`/`parent_domains`, `wait_stop`, `error_span`, `backlog`, `health.ready`, the `Settings` origins. (auto: `cd apps/backend && uv run pytest tests/unit/core tests/unit/stats/test_query_builder.py -k "scope or urls or lifecycle or error_span or origin or ready" && uv run pytest tests/integration/ingest -k backlog`)
7. Dead config is gone and Resend stays. (auto: `! grep -nE 'loadtest_secret|stripe_|mieru_version' apps/backend/src/mieru/core/config.py && ! grep -nE '^(LOADTEST_SECRET|STRIPE_|MIERU_VERSION)' .env.example && grep -q resend_api_key apps/backend/src/mieru/core/config.py`)
8. The backend is shorter: `src` and `tests` together hold fewer than 22,585 lines of Python (6,217 + 16,368 on `main`). (auto: `test "$(find apps/backend/src apps/backend/tests -name '*.py' -print0 | xargs -0 cat | wc -l)" -lt 22585`)
9. Every assertion `scripts/diff-check.sh` lists as removed exists again in the branch (moved, or one case of a parametrized table), and nothing is skipped. (human: the reviewer and verifier read each listed line against its new place)
10. On a stand, nothing a user or operator sees changes: register and log in, add a site, the dashboard's cards, chart and panels for seeded traffic, a tracker event landing in ClickHouse, `/health`, `/health/ready`, `/health/pipeline` and the version endpoints, the writer and worker stopping cleanly on Ctrl+C. (human: qa on the local stack)

## Slices
1. **Stats:** one property list, `Scope`, `StatsRange`, the metric/property schema bases, one bucket column, `site_for` in stats. Criteria 3, 5, 6 (Scope). Files: the stats module, `services/stats.py`, `services/sites.py`, `api/routes/stats.py`, `schemas/stats.py`, `tests/unit/stats/*`, `backend-names.md` Stats row. About 350 lines.
2. **Core and services:** `Settings` origins, `count_event` on `hit`, one `_limited` in `services/auth.py` (key prefixes unchanged), `short_hash` in `core/security.py`, `Annotated` model columns, `BadOrigin`'s code in `origin.py`, cookie and "Not logged in" constants, dead config out. Criteria 4, 6 (origins), 7. About 250 lines.
3. **Pipelines:** `core/lifecycle.py` for the writer and worker entry points and the three `wait_for(stop.wait())` sites, `error_span` for the three error spans, `stream.backlog`, `health.ready` and the shared liveness/version router, `core/urls.py` for bots, sources and enrich, `SessionRecord` first-touch fields as one tuple (hash field `cc` unchanged), `v=1` dropped, one way to start counters at zero. Criterion 6. About 350 lines.
4. **Tests:** one logged-in-user fixture and the shared stats helpers in `tests/integration/api/conftest.py`; seeded constants and helpers in `tests/integration/stats/conftest.py`; `page_view()` and `count_events()` in `factories.py`; a new `tests/integration/writer/conftest.py` and more in `tests/integration/ingest/conftest.py`; `SpyCounter` in `tests/conftest.py`; the aggregate filter tests, the stats 404/503 tests and the query-builder pairs parametrized; `backend-tests.md` updated. Criteria 1, 2, 8, 9. About 650 lines, mostly deletions.

## Tests to write
- **Slice 1:** `tests/unit/stats/test_breakdowns.py::test_one_property_list` (criterion 5); `tests/unit/stats/test_query_builder.py::test_scope_parameters` (6); the 21 builder calls in that file adapted to `Scope`.
- **Slice 2:** `tests/unit/core/test_config.py::test_origin_*` (6); `test_limits.py`'s `short_hash` import from `mieru.core.security`.
- **Slice 3:** `tests/unit/core/test_urls.py`, `tests/unit/core/test_lifecycle.py::test_wait_stop_*`, `tests/unit/core/test_telemetry.py::test_error_span_*`, `tests/unit/core/test_health.py::test_ready_*`, `tests/integration/ingest/test_*::test_backlog_*` (6).
- **Slice 4:** no new tests; moved helpers and parametrized tables only.

## Proof of done
- `cd apps/backend && uv run pytest --collect-only -q | tail -n 1`: a count of 1,530 or more.
- The line counts of `src` and `tests` before and after, reported in run 2.

## Notes
Findings from the code at gate 1 (paths under `apps/backend/src/mieru` unless they start with `tests/`):
- **Baseline on `main`:** 1,530 tests collected (1 deselected); `src` 91 files and 6,217 lines, `tests` 84 files and 16,368 lines. The stats code is 1,307 lines (`query_builder.py` 304, `queries.py` 200, `services/stats.py` 208, `api/routes/stats.py` 134). Versions: FastAPI 0.162.0, SQLAlchemy 2.1.6, Alembic 1.20.1 (`alembic check` exists).
- **Stats:** `filters.py:10-22` and `breakdowns.py:14-26` list the same 11 properties in the same order, and `schemas/stats.py:32-56` `BreakdownRow` is the third copy. `breakdowns.py:31-33` `SESSION_PROPERTIES` is unused; `tests/unit/stats/test_breakdowns.py:32` has its own local list. `query_builder.py:18` `Query`; :39-116 the filter, page and bucket tables; the four builders (:132, :151, :171, :197) each end with `parameters(...)` (:297). `utc_bounds` is called at `queries.py:93` and :163 and at `services/stats.py:181` (cache key). `tests/unit/stats/test_query_builder.py` has 21 builder calls; the integration stats tests call `queries.aggregate/timeseries/breakdown` 36 times, hence their public signatures stay.
- **Routes:** `api/routes/stats.py:21-28` aliases (`DateFrom` with `alias="from"`, `DateTo` with `"to"`, `By` with `"property"`); the three ranged routes repeat `period, date_from, date_to, metrics, filters`. Criterion 3 shows at once whether a `StatsRange` model changes the schema: parameter order, descriptions and `required` must match.
- **Services:** `services/sites.py:123` `_site_for`; `services/stats.py:196` `readable_site` repeats it plus a commit; `check_install` (:218) commits inline. `services/auth.py:98` `short_hash`, `api/deps.py:51` repeats it, `tests/integration/api/test_limits.py:237-240` imports it and asserts the four `rl:` prefixes. `services/auth.py:103-110` `_window`/`_over_limit`, four call pairs (:171-179, :254-259).
- **Origins:** `.rstrip("/")` at `core/telemetry.py:89`, `api/app.py:69`, `api/routes/auth.py:42`, `api/routes/sites.py:16-17`, `tests/integration/api/conftest.py:80-82`.
- **Models:** uuid pk with `gen_random_uuid()` in organization, user, email_token, auth_session; `created_at` default `clock.now` in six models; the users FK in email_token, auth_session, membership (part of its pk).
- **Origin and errors:** `api/origin.py:25` builds the 403 by hand; `core/errors.py:83` `BadOrigin` is never raised. The cookie attributes repeat at `api/routes/auth.py:74-82` and :93-99; "Not logged in" at `services/auth.py:285, 295, 303, 323` and `services/sites.py:164`.
- **Dead config:** `core/config.py:43` `loadtest_secret`, :45-48 `stripe_*`, :58 `mieru_version`; `.env.example:19, 21-24, 32`. No reference in src, tests, ops, scripts, CI or compose. `docs/conventions.md:274` and `backend-names.md` "Later" reserve `LOADTEST_SECRET` for after the MVP: leave both.
- **Pipelines:** `writer/__main__.py` (69 lines) and `worker/__main__.py` (48) share about 25 lines. `wait_for(stop.wait(), ...)` at `writer/consumer.py:219, 240` and `worker/rotation.py:52`. Error spans at `writer/consumer.py:139`, `worker/rotation.py:69`, `core/telemetry.py:161` (a SERVER span that also binds contextvars: keep that part). The backlog at `writer/consumer.py:233-238` and `api/routes/health.py:45-51`. Liveness, readiness and version at `api/routes/health.py:16-61` and `ingest/routes.py:30-49` (paths differ: `/api/v1/version` vs `/version`). Host parsing at `ingest/bots.py:40-46`, `writer/sources.py:96-102` `_host`, `writer/enrich.py:70-77` `split_url`. `writer/sessions.py:130-164` copies the first-touch fields one by one; the record field is `cc` (:42). `ingest/pipeline.py:112` repeats `v=1`. Counters start at zero through `ingest/routes.py:24` `start_counters` and `stats/cache.py:40` `start_cache_counter`, but inline at `writer/consumer.py:200` and `worker/rotation.py:62`.
- **Tests:** `test_sites.py:57-90` `Caller`/`caller`, `test_stats.py:58-87` `Member`/`member`/`new_member`; `test_telemetry.py:31` imports helpers from `test_stats`. `UNKNOWN_SITE_ID` twice (`test_sites.py:52`, `test_stats.py:48`); `error_code` only in `test_sites.py:120`, with 11 inline `["error"]["code"]` elsewhere. `tests/integration/writer/conftest.py` doesn't exist yet.
- **diff-check:** `scripts/diff-check.sh` reports every moved assertion as "removed assertion" and exits 1. Expected in slice 4: each listed line must be found at its new place (criterion 9), not treated as a failure to fix.
- **Risks:** `Annotated` columns can change constraint names or server defaults: `alembic check` catches it. A Pydantic alias on `SessionRecord` must still write `cc` to Redis: the contract and sessions tests catch it. The writer and worker subprocess tests (`tests/integration/{writer,worker}/test_main.py`) prove the lifecycle refactor.

**Build progress**
