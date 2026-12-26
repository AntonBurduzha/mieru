# Backend tests

> What the backend's test databases and fixtures set up, the limits they bring, and what the two most important tests check, behind [conventions.md](../conventions.md) "Testing". Read it before writing backend tests; the rules themselves, and how each store isolates tests, are in conventions.md "Real databases".

## Databases and fixtures

### Postgres

`tests/integration/conftest.py`:
- `test_database` runs once per run, before the first integration test, without being asked for (`autouse=True`). It creates `mieru_test` if it's missing and runs `alembic upgrade head` on it.
- `db_session` is a session on a connection whose outer transaction is rolled back when the test ends. The session joins that transaction with `join_transaction_mode="create_savepoint"`, so a `commit()` or `rollback()` in the code under test acts on a SAVEPOINT, and the test can check what a commit leaves behind.
- The limit: code that opens its own connection (an app's own engine) can't see the test's rows, so an API test must hand its route the test's session.
- The migration test works on a scratch database of its own, `mieru_test_migrations`, so going down and up never touches `mieru_test`.

### API

`tests/integration/api/conftest.py`:
- `auth_app` is the api app with every route's database session replaced by the test's; `auth_client` calls it with `X-Real-IP` set as Caddy would.
- `await outbox()` delivers the rows the app has queued in `outbox_emails` through the real `services.emails.deliver_one` into an in-memory `CapturingMailer` (`tests/factories.py`), each at the moment it fell due as a worker beside the app would (so a row queued inside time travel isn't expired once the travel ends), then gives every `Email` delivered, oldest first; `delivered(settings)` gives them without delivering. Each settings object from `auth_settings_for` has its own capture (`outbox_for`), which `register_verified()` uses to open the link it registers. The limit: `deliver_one` claims any due row in `mieru_test`, so a process that commits pending rows there (a stand, a worker) puts its emails into the test's capture; never run one on `mieru_test` beside the tests.
- Paths are constants (`REGISTER`, `VERIFY`, `LOGIN`, `FORGOT`, `RESET`, `ME`, ...); `link_tokens(message, settings)` and `reset_link_tokens(message, settings)` take the tokens of an email's `/verify-email` and `/reset-password` links. `fresh_email()` and `fresh_ip()` keep each test under the per-address and per-IP limits. `test_password_reset.py` races a reset against another password change by monkeypatching `mieru.services.auth.get_usable_email_token`, so the service looks the link up through that name.
- `caller` is a `Caller` (`token`, `user`, `organization`, `headers`): a new account, logged in from an IP of its own, who owns the organization it got at signup. `logged_in(...)` makes a second one.
- For the stats routes, `site_of(session, caller)` commits a site of the caller's organization, and `get_stats(client, caller, site_id, endpoint, params)` asks with time frozen at `NOW` (2026-11-20 12:00 UTC).
- `error(response)` and `error_code(response)` read the error body. `UNKNOWN_SITE_ID` is the largest id a sites row can hold.

### Ingest

`tests/integration/ingest/conftest.py`:
- The ingest app loads its caches through its own engine, so it can't see a site the test added in `db_session`. A test that adds one calls `refresh()`, which runs `load_caches(app, db_session)` (`refresh_once` with the test's session on the app's own caches); a test that builds its own app calls `load_caches` itself.
- `event(domain, **fields)` is a body as the tracker sends it, and `post_event(client, body, *, ip, ...)` posts it as `text/plain` with `X-Real-IP`; each file binds its own IP with `functools.partial`.
- `stream_entries(redis_db)` reads the stream back.
- `redis_down(delivery, settings)` points a delivery at a Redis on port 1 (`dead_redis(settings)`) and gives the working one back after. `tests/integration/ingest/test_defences.py` swaps `app.state.delivery.redis` for a client on `redis://127.0.0.1:1/0`, where nothing listens, and swaps it back to see the queue drain.
- A small `stream_high_water` or `ingest_fallback_queue` comes from `settings.model_copy(update=...)`, and a site's limit from `site.rate_limit_per_min = 3`, a flush and `refresh()`.

**Salts and dates.** The app's startup commits today's and tomorrow's salts to `mieru_test` through its own engine, and those rows outlive the run. So:
- salt tests use a day far from today (`date(2031, 3, 10)`);
- rotation tests use a day earlier than every real salt (`date(2001, 3, 10)`), because a rotation deletes every salt before yesterday, and on a later day its `deleted` count would include those committed rows;
- the worker's subprocess test (`tests/integration/worker/test_main.py`) runs a real rotation on `mieru_test`, which deletes every committed salt dated before yesterday.

### Country files

`tests/factories.py`, `tests/integration/conftest.py`. Tests never read the real DB-IP file.
- `make_geoip_db(path, networks)` writes a small database shaped like DB-IP's, each CIDR mapped to a code, with `mmdb-writer` (a dev dependency).
- The session fixture `geoip_db` writes one for the run, with `198.51.100.0/24` as `NL` and `2001:db8::/32` as `DE`, and `settings` points `geoip_db_path` at it, so the ingest app in integration and e2e tests looks countries up from it.
- `203.0.113.0/24`, the privacy probe's range, isn't in it, so those events keep `ZZ`.
- The file is written while time-machine holds 2026-11-02 03:00 UTC, so its build date is known.

### Redis and the writer

- `redis_db` (`tests/integration/conftest.py`) empties Redis database 15 before the test and hands over a client for it: the database the ingest app and the writer under test use.
- `make_entry(site_id, **overrides)` (`tests/factories.py`) builds a valid stream entry, for the writer's tests.

`tests/integration/writer/conftest.py`:
- `clickhouse` is the writer's own lazy client for `mieru_test`; `clickhouse_down(settings)` is one on port 1, whose every insert is refused.
- `cycle(redis_db, clickhouse)` runs one `run_once` with fast settings.
- `append(redis_db, entries)` adds entries and returns their ids; `pending(redis_db)` counts the group's unacknowledged entries.
- `T` is 2026-11-21 12:00 UTC in milliseconds.

### Other processes

`tests/integration/conftest.py`:
- `await eventually(check, *, timeout_s=5)` polls an async `check()` every 50 ms until it returns true, and raises `TimeoutError` after `timeout_s`. The writer's subprocess test uses it to wait until its entries are pending before it sends SIGTERM (conventions.md "Flaky tests and coverage"). The parameter isn't called `timeout` because ruff's ASYNC109 refuses an async parameter of that name.
- `entry_point(module, settings, **env)` runs `python -m module` in a subprocess on the test databases, and `stop(process)` sends SIGTERM and returns its log. The writer's `test_main.py` binds them with `functools.partial`; the worker's runs it with a dummy `RESEND_API_KEY` and `RESEND_BASE_URL` at a stub of Resend's API served from a thread (`stub_resend`), so a real key in the local env file never sends from it.

### Telemetry

`tests/conftest.py`. The global tracer and meter providers can be set only once per process, so the session fixture `telemetry` installs them before any app is built: ratio 1.0, an `InMemorySpanExporter`, an `InMemoryMetricReader`, no endpoint. Every later `setup_telemetry` (each app's, each entry point's) returns that one, so every span and metric of the run lands in memory.

It returns a `TelemetryProbe`:
- `spans()` flushes and lists the spans finished since the test started (the autouse `clear_spans` empties the exporter before each test);
- `points(name)` lists a metric's data points;
- `total(name, attributes)` is a counter's or gauge's value, or a histogram's count, over the points that carry those attributes.

The reader is cumulative and shared by the run, so a test reads a value before its action and asserts the difference after it. A counter that must start at zero is checked with a `SpyCounter` (same file) patched over the module's counter, since the shared reader already holds earlier tests' adds. A test of `setup_telemetry` itself runs it in a fresh interpreter (`tests/unit/core/test_telemetry.py`).

### ClickHouse

`tests/integration/conftest.py`:
- `ch_test_database` runs once per run without being asked for, and returns the time it started. It connects to the developer's database `mieru`, because a client can't connect to a database that doesn't exist, and from there drops and creates `mieru_test`. Then it runs `migrate` on `mieru_test`.
- `ch` is one `AsyncClient` for `mieru_test`, shared by the run.
- `site_id` gives each test the next number from 100,000 up.
- The runner's own test works on a scratch database, `mieru_test_migrations`, with its SQL files in `tmp_path`.

`tests/factories.py`: `make_event(site_id, **overrides)` builds a valid page view, `page_view(site_id, at, **overrides)` a one-view visit at that instant, `insert_events(client, events)` inserts a list in one block, as the writer does, and `count_events(client, site_id)` counts a site's rows.

**Why a unique `site_id` and a recreated database.** ClickHouse has no cheap rollback, and truncating per test costs tens of milliseconds. Every real query filters by `site_id` anyway, so a unique id per test is free isolation. The database is recreated, not truncated, because of the dedup window: ClickHouse may drop a block identical to one it stored before, and `TRUNCATE` is not sure to clear that memory. Tests with a frozen clock and a counter that restarts at 100,000 insert identical blocks run after run.

### Stats

- When `.env` has `CLICKHOUSE_READER_URL`, `settings` points it at `mieru_test` too, so the api under test reads as `mieru_reader`. Without it the reader falls back to `CLICKHOUSE_URL`, and `tests/integration/stats/test_reader.py` fails with a message naming the missing line.
- ClickHouse down, for the API: `tests/integration/api/test_stats.py` builds a second app whose reader URL is `DEAD_READER_URL` (`tests/integration/conftest.py`), on port 1, where nothing listens.

`tests/integration/stats/conftest.py`:
- `reader` is `ClickHouse(settings, reader=True)`.
- `seeded` stores 1,500 rows from `mieru.tools.seed.generate` with a fixed seed under the test's `site_id`.
- `expected_metrics(rows, start, end, *, where, page, entry_page, exit_page)` computes the six metrics from those rows in plain Python, sharing no code with the queries it checks; `expected_breakdown` computes a breakdown's rows the same way.
- Periods: `SEEDED_DAYS`, `KYIV_DAYS` and their UTC bounds; `ONE_DAY` and `T0` for built cases.
- `visit(...)` builds a session's rows, `most_common_value(rows, prop)` finds a filter value the seed really has, and `narrowed_by(filters)` turns filters into `expected_metrics`' keyword arguments.

## The pipeline test

`tests/e2e/test_pipeline.py` runs on every PR. It proves the backend half of stories T1-T4 ([product.md](../product.md)) and the stats API; the tracker's Playwright tests prove the browser half.

1. `live_site` (`tests/e2e/conftest.py`) commits an org and a site, so the real ingest app's own startup loads them, along with today's salts. The conftest reuses the integration fixtures with a star import.
2. The test posts the three bodies the tracker sends, as `text/plain` with a browser user agent and `X-Real-IP` `198.51.100.10` (which the test country file maps to `NL`): a page view, an SPA page view with a query string, and a custom event with props.
3. It runs one writer cycle (`run_once`), then checks ClickHouse:
   - three rows with their paths, `props` and referrer, one shared visitor id, and an empty stream;
   - every row has country `NL`, browser Chrome, OS macOS, device desktop, source `news.example` and no UTM tags;
   - the three rows share one non-zero `session_id` and `session_start`, and `sessions` holds one session for the site with 2 page views and 3 events.
4. The site's committed, verified owner (`live_owner`) logs in to the real api app and asks for:
   - `stats/aggregate?period=today&metrics=visitors,visits,pageviews,events`: 1 visitor, 1 visit, 2 page views and 3 events;
   - `stats/breakdown?property=source&period=today`: one row, `news.example` with 1 visitor and no `next_page`;
   - `stats/realtime`: 1 visitor.

## The privacy test *(planned)*

`tests/e2e/test_privacy.py` will prove the guarantees of conventions.md "Privacy guarantees and the privacy test":

1. Send events with a distinctive IP (`203.0.113.77`, from a documentation range, in `X-Real-IP`) and a distinctive user agent (`MieruPrivacyProbe/1.0`).
2. Run the writer until the events are acknowledged.
3. Search everything:
   - Redis: every key name and value (`SCAN`, then `HGETALL`, `XRANGE`, `GET`);
   - ClickHouse: every row of `events` and `sessions` as text;
   - Postgres: `pg_dump --data-only` of the test database;
   - logs: the captured structlog output of the whole test;
   - exported traces, since some OpenTelemetry instrumentations record `client.address` by default.
4. Expect no trace of the IP or the user agent string.
5. Also check that the same IP and user agent get different visitor ids on two days, and that the day-before-yesterday salt is gone after `rotate_salts`.

Until then, `tests/integration/ingest/test_telemetry.py` checks that an event's span holds none of its IP, user agent, referrer or query string.
