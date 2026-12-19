# Backend tests

> Reference for [conventions.md](../conventions.md) section 6: what the backend's test databases and fixtures set up, the limits they bring, and what the two most important tests check. Read it before writing backend tests; the rules themselves are in conventions section 6.

## Databases and fixtures

The stores and how each isolates tests: conventions section 6.3.

**Postgres fixtures** (`tests/integration/conftest.py`). `test_database` runs once per run, before the first integration test, without being asked for (`autouse=True`): it creates `mieru_test` if it's missing and runs `alembic upgrade head` on it. A test that asks for `db_session` gets a session on a connection whose outer transaction is rolled back when the test ends. The session joins that transaction with `join_transaction_mode="create_savepoint"`, so a `commit()` or `rollback()` in the code under test acts on a SAVEPOINT, and the test can check what a commit leaves behind. The limit: code that opens its own connection (an app's own engine) can't see the test's rows, so an API test must hand its route the test's session. The migration test works on a scratch database of its own, `mieru_test_migrations`, so going down and up never touches `mieru_test`.

**Ingest fixtures** (`tests/integration/ingest/conftest.py`). The ingest app loads its caches through its own engine, so it can't see a site the test added in `db_session`. A test that adds one calls `refresh()`, which runs `refresh_once` with the test's session on the app's own caches. The app's startup commits today's and tomorrow's salts to `mieru_test` through its own engine, and those rows outlive the run, so salt tests use a day far from today (`date(2031, 3, 10)`). Rotation tests are the exception: a rotation deletes every salt before yesterday, so on a later day its `deleted` count would include those committed rows. They use a day earlier than every real salt (`date(2001, 3, 10)`). The worker's subprocess test (`tests/integration/worker/test_main.py`) runs a real rotation on `mieru_test`, which deletes every committed salt dated before yesterday.

**Country files** (`tests/factories.py`, `tests/integration/conftest.py`). Tests never read the real DB-IP file. `make_geoip_db(path, networks)` writes a small database shaped like DB-IP's, each CIDR mapped to a code, with `mmdb-writer` (a dev dependency). The session fixture `geoip_db` writes one for the run, with `198.51.100.0/24` as `NL` and `2001:db8::/32` as `DE`, and `settings` points `geoip_db_path` at it, so the ingest app in integration and e2e tests looks countries up from it. `203.0.113.0/24`, the privacy probe's range, isn't in it, so those events keep `ZZ`. The file is written while time-machine holds 2026-11-02 03:00 UTC, so its build date is known.

**Redis fixtures** (`tests/integration/conftest.py`). `redis_db` empties Redis database 15 before the test and hands over a client for it: the database the ingest app and the writer under test use. `make_entry(site_id, **overrides)` in `tests/factories.py` builds a valid stream entry, for the writer's tests. **Redis down** (`tests/integration/ingest/test_defences.py`): a test swaps `app.state.delivery.redis` for a client on `redis://127.0.0.1:1/0`, where nothing listens, and swaps it back to see the queue drain. A small `stream_high_water` or `ingest_fallback_queue` comes from `settings.model_copy(update=...)`, and a site's limit from `site.rate_limit_per_min = 3`, a flush and `refresh()`.

**Telemetry** (T29, `tests/conftest.py`). The global tracer and meter providers can be set once per process, so the session fixture `telemetry` installs them before any app is built, with ratio 1.0, an `InMemorySpanExporter` and an `InMemoryMetricReader`, and no endpoint. Every later `setup_telemetry` (each app's, each entry point's) returns that one, so every span and metric of the run lands in memory. It returns a `TelemetryProbe`: `spans()` flushes and lists the spans finished since the test started (the autouse `clear_spans` empties the exporter before each test), `points(name)` a metric's data points, and `total(name, attributes)` a counter's or gauge's value or a histogram's count over the points that carry those attributes. The reader is cumulative and shared by the run, so a test reads a value before its action and asserts the difference after it. A test of `setup_telemetry` itself runs it in a fresh interpreter (`tests/unit/core/test_telemetry.py`).

**Waiting for another process** (`tests/integration/conftest.py`). `await eventually(check, *, timeout_s=5)` polls an async `check()` every 50 ms until it returns true, and raises `TimeoutError` after `timeout_s`. The writer's subprocess test uses it to wait until its entries are pending before it sends SIGTERM (conventions section 6.6). The name isn't `timeout` because ruff's ASYNC109 refuses an async parameter called that.

**ClickHouse fixtures** (`tests/integration/conftest.py`). `ch_test_database` runs once per run without being asked for, and returns the time it started. It connects to the developer's database `mieru`, because a client can't connect to a database that doesn't exist, and from there drops and creates `mieru_test`. Then it runs `migrate` on `mieru_test`. `ch` is one `AsyncClient` for `mieru_test`, shared by the run. `site_id` gives each test the next number from 100,000 up. `make_event(site_id, **overrides)` builds a valid page view, and `insert_events(client, events)` inserts a list in one block, as the writer does. The runner's own test works on a scratch database, `mieru_test_migrations`, with its SQL files in `tmp_path`.

**Stats fixtures** (T18). When `.env` has `CLICKHOUSE_READER_URL`, `settings` points it at `mieru_test` too, so the api under test reads as `mieru_reader`; without it the reader falls back to `CLICKHOUSE_URL`, and `tests/integration/stats/test_reader.py` fails with a message naming the missing line. In `tests/integration/stats/conftest.py`, `reader` is `ClickHouse(settings, reader=True)`, and `seeded` stores 1,500 rows from `mieru.tools.seed.generate` with a fixed seed under the test's `site_id`. `expected_metrics(rows, start, end, *, where, page, entry_page, exit_page)` computes the six metrics from those rows in plain Python, sharing no code with the queries it checks, and `expected_breakdown` (T19) a breakdown's rows the same way. ClickHouse down, for the API: a second app whose reader URL is `127.0.0.1:1`, where nothing listens (`tests/integration/api/test_stats.py`).

ClickHouse has no cheap rollback, and truncating per test costs tens of milliseconds. Every real query filters by `site_id` anyway, so a unique id per test is free isolation. The database is recreated, not truncated, because of the dedup window: ClickHouse may drop a block identical to one it stored before, and `TRUNCATE` is not sure to clear that memory. Tests with a frozen clock and a counter that restarts at 100,000 insert identical blocks run after run.

## The pipeline test

`tests/e2e/test_pipeline.py` runs on every PR and proves the backend half of T1-T4 and the stats API; the tracker's Playwright tests prove the browser half. What it does, and what each task added:

- `live_site` (`tests/e2e/conftest.py`) commits an org and a site, so the real ingest app's own startup loads them, along with today's salts. The conftest reuses the integration fixtures with a star import;
- the test posts the three bodies the tracker sends, as `text/plain` with a browser user agent and `X-Real-IP`: a page view, an SPA page view with a query string, and a custom event with props;
- it runs one writer cycle (`run_once`), then checks ClickHouse: three rows with their paths, `props` and referrer, one shared visitor id, and an empty stream;
- since T13 the posts come from `198.51.100.10`, which the test country file maps to `NL`, and every row has country `NL`, browser Chrome, OS macOS, device desktop, source `news.example` and no UTM tags;
- since T14 the three rows share one non-zero `session_id` and `session_start`, and `sessions` holds one session for the site with 2 page views and 3 events;
- since T18 the site has a committed, verified owner (`live_owner`), who logs in to the real api app and asks for `stats/aggregate?period=today&metrics=visitors,visits,pageviews,events`: 1 visitor, 1 visit, 2 page views and 3 events;
- since T19 the owner also gets `stats/breakdown?property=source&period=today` as one row, `news.example` with 1 visitor and no `next_page`, and `stats/realtime` as 1 visitor.

## The privacy test (T26)

`tests/e2e/test_privacy.py` proves the guarantees of conventions section 7.6. It is written in T26:

1. Send events with a distinctive IP (`203.0.113.77`, from a documentation range, in `X-Real-IP`) and a distinctive user agent (`MieruPrivacyProbe/1.0`).
2. Run the writer until the events are acknowledged.
3. Search everything:
   - Redis: every key name and value (`SCAN`, then `HGETALL`, `XRANGE`, `GET`);
   - ClickHouse: every row of `events` and `sessions` as text;
   - Postgres: `pg_dump --data-only` of the test database;
   - logs: the captured structlog output of the whole test.
4. Expect no trace of the IP or the user agent string.
5. Also check that the same IP and user agent get different visitor ids on two days, and that the day-before-yesterday salt is gone after `rotate_salts`.

After the MVP the test also covers exported traces, because some OpenTelemetry instrumentations record `client.address` by default. Since T29 the apps make their own spans, and `tests/integration/ingest/test_telemetry.py` already checks that an event's span holds none of its IP, user agent, referrer or query string; T26 adds the traces to this test.
