# Backend names

> The backend's modules, functions and data shapes, behind [conventions.md](../conventions.md) "Shared interfaces". A spec takes its names from here when they exist, and a task that adds a name other code relies on adds it here.

## Stream entry

Written by `ingest`, read by `writer`: `mieru.ingest.stream.StreamEntry`, on the stream `STREAM = "events"`.

Fields: `v` (format version, `1`), `site_id`, `org_id`, `ts` (ms), `n` (event name), `u` (URL), `r` (referrer), `ua` (user agent), `vid` (visitor id), `pvid` (yesterday's visitor id), `cc` (country), `p` (props).

- `to_fields()` makes every value a string, as Redis stores it: `r` is `""` when the event had no referrer, `pvid` is `""` when yesterday's salt is missing, and `p` is compact JSON (`{"plan":"pro"}`, non-ASCII kept as is). `StreamEntry.from_fields(fields)` is the inverse, for the writer.
- `append(redis, entry)`: a plain `XADD` with no `MAXLEN`. `append_many(redis, entries)` sends several in one `MULTI`, so Redis stores all or none.
- `length(redis)`: `XLEN events`.
- `backlog(redis, *, now)` returns `(length, oldest_age_s)`, `(0, 0)` for an empty stream. The age comes from the millisecond part of the first entry's id (`XRANGE events - + COUNT 1`), through `mieru.core.health.pipeline_age_s(oldest_ms, *, now)` (pure, whole seconds, never below 0). The api's `/health/pipeline` and the writer's `watch_stream` read it.
- The pipeline's health: the age against `PIPELINE_MAX_AGE_S = 30` decides `mieru.schemas.health.PipelineHealth(status, stream_length, oldest_age_s)`, `status` one of `ok`, `behind`, `error` ([architecture/observability.md](../architecture/observability.md) "Health endpoints").
- The rate limit's `rate_key(site_id, now)` and `count_event(redis, site_id, now)` live in the same module (key format: [architecture/data-model.md](../architecture/data-model.md) "Redis keys").

A contract test builds an entry with the real ingest code and reads it with the real writer code.

## Session record

A Redis hash, `sess:{site_id}:{visitor_id}`: `mieru.writer.sessions.SessionRecord`, with `to_fields()` and `from_fields(fields)` like the stream entry's.

Fields, every value a string: `sid`, `start` and `last` (event times in ms), `source`, `referrer`, `utm_source`, `utm_medium`, `utm_campaign`, `cc`, `device`, `browser`, `os`. The model's field `country` has the alias `cc`, the hash field's name. `FIRST_TOUCH` names the nine first-touch fields (`source` to `os`), the same in the record and the events row.

## Names by area

### Core

- `mieru.core.config.Settings`: properties `app_origin`, `ingest_origin` and `otlp_base` (`None` when the endpoint is unset), the base URLs with no trailing `/`.
- `mieru.core.security`: `new_token`, `hash_token`, `short_hash` (the first 16 hex characters of the SHA-256, the `rl:` keys' IP or email part), `hash_password`, `verify_password`, `needs_rehash`, `is_common_password`.
- `mieru.core.email`: `Email(to, subject, text, html)`, `render_email(template, *, to, subject, **context) -> Email` (`templates/email/<template>.txt` and `.html` through Jinja2, autoescaped in the HTML, a missing value raises; templates `verify_email` and `reset_password` with `link`, `already_registered` with `login_url`), the `Mailer` protocol (`async send(email, *, idempotency_key) -> str`, the provider's id for the email), `ResendMailer(api_key, sender, client)` (posts `text` and `html` to `/emails` on the client's base URL with `Idempotency-Key`, returns Resend's `id`; the whole post capped by `SEND_TIMEOUT_S = 10`; anything but a 2xx with an `id` raises `EmailUnavailable` with `http_<status>`, the error's class name (`TimeoutError` for the cap) or `invalid_response`), the only mailer.
- Settings `resend_api_key` (unset by default: the worker sends nothing), `resend_base_url` (default `https://api.resend.com`; the tests point it at a stub), `email_from`.
- `mieru.core.errors.EmailUnavailable(*, error)`: `503`, code `email_unavailable`; the provider didn't take the email, `error` an error class name or `http_<status>`. Raised only in the worker.
- `mieru.core.ratelimit.hit(redis, key, *, window_s)`: `INCR` and `EXPIRE NX`, returns the count. The login, register and reset limits and ingest's `count_event` all use it.
- `mieru.core.urls`, for the spam blocklist and the sources: `host(url)` (lowercase, no port, one leading `www.` removed; `None` without a host), `parent_domains(host)` (the host, then each domain it belongs to, never the bare top-level label).
- `mieru.core.lifecycle`, the writer's and worker's `main`: `stop_on_signals(stop)` (SIGTERM and SIGINT set the event), `wait_stop(stop, seconds)` (a pause that a stop ends early; true when stopped), `run_service(name, run)` (logging, telemetry, `asyncio.run(run(settings))`, then the flush).
- `mieru.core.health`: `check(probes)`, `ready(response, probes)` (the readiness answer, 503 when a probe fails), and the shared endpoints `liveness` and `version`. The api serves them at `/health` and `/api/v1/version`, ingest at `/health` and `/version`.
- `mieru.core.clickhouse.ClickHouse(settings, *, reader=False)`: `reader=True` connects with `CLICKHOUSE_READER_URL` (or `CLICKHOUSE_URL` when it's unset) and a 15 s timeout (30 s otherwise). `select(sql, parameters)` returns the rows and raises `StatsUnavailable` when ClickHouse is busy or unreachable.
- `mieru.db.session.SessionFactory`: the session factory that the worker's loops and ingest's refresh take.

### Auth

- `mieru.services.auth`: `register`, `resend_verification`, `request_password_reset` (counts under `rl:reset` and `rl:reset-email`; `RESET_PASSWORD`, `RESET_LINK_TTL` 1 h, `RESET_PER_IP_PER_HOUR` 5, `RESET_PER_EMAIL_PER_HOUR` 3), `reset_password(session, redis, *, token, password, client_key)` (checks the password, counts under `rl:reset-confirm`, looks the link up through `get_usable_email_token`, sets the password with `repositories.users.reset_user_password(session, user_id, *, old_hash, new_hash, at) -> bool`, ends the sessions and deletes the hour's `rl:login-email` counter after its commit), `verify_email`, `login` (returns `NewSession(token, user_id)`), `logout`, `authenticate` (returns `CurrentSession(user_id, token_hash)`), `get_me` (returns `schemas.auth.Me`). Each commits its own work. `register`, `resend_verification` and `request_password_reset` queue their email with `insert_outbox_email`, its `expires_at` the link's (`VERIFY_LINK_TTL` 24 h for a verify link and for `already_registered`), before their one commit and send nothing; `register` and `resend_verification` count under `rl:register-email` (the reset keeps its own keys, above), and `resend_verification` raises `Conflict` (`ALREADY_VERIFIED`) for a verified user. `NOT_LOGGED_IN` is the 401 message, also used by `services.sites`.
- `mieru.api.deps`: `get_session`, `get_redis`, `client_key`, `current_session` and its alias `CurrentUser`, `SESSION_COOKIE`.
- `mieru.api.origin.OriginCheckMiddleware`: the CSRF check.
- The api app holds `state.sessionmaker`; it has no mailer, only the worker sends.

### Sites and salts

- `mieru.services.sites`: `normalize_domain`, `clean_domain`, `snippet(domain, ingest_base_url)`, `SITES_VERSION`; `create_site`, for the tool and `add_site` (the caller commits); `list_sites`, `get_site`, `add_site`, `update_site`, `delete_site`, `check_install`, each committing its own work and returning `schemas.sites.SiteOut` or `InstallCheck`; `site_for(session, user_id, site_id, *, owner=False)`, the site or `NotFound`, which `services.stats` uses too.
- `mieru.repositories.sites`: `insert_site`, `list_all_sites` (ingest only), `list_sites_for_user(session, user_id)`, `get_site_for_user(session, user_id, site_id, *, owner=False)`, `update_site_fields`, `delete_site_by_id`.
- `mieru.services.salts`: `ensure_salts`, `rotate_salts`.

### Stats

The api holds `state.clickhouse`, a `ClickHouse(settings, reader=True)`; `mieru.api.deps` has `get_clickhouse` and `ClickHouseDep`. A refused parameter is `ValidationFailed` with `details={"reason": ...}`.

- `mieru.stats.events.has_events(ch, site_id)`: the install check.
- `mieru.stats.periods` (pure): `Period`, `Interval`, `Compare` (`previous_period`), `EPOCH`, `DateRange(first, last)`, `resolve_period(period, today, *, date_from, date_to)`, `utc_bounds(dates, timezone)`, `compared_until(dates, today)`, `previous_range(dates, today)` (`None` before 1970), `previous_bounds(dates, timezone, now)` (the aggregate's previous UTC bounds, cut at now's time of day), `choose_interval(dates, interval)`, `buckets(dates, timezone, interval)`.
- `mieru.stats.metrics`: `Metric`, `METRICS`, `EVENT_METRICS`, `SESSION_METRICS`, `AGGREGATE_DEFAULT`, `TIMESERIES_DEFAULT`, `DIFFERENCE_METRICS`, `parse_metrics(raw, *, default)`, `change(metric, current, previous, previous_visits)`.
- `mieru.stats.breakdowns` (pure): `BreakdownProperty`, the one property list; `BREAKDOWN_PROPERTIES = get_args(BreakdownProperty)`; `VISIT_PAGES`, `BREAKDOWN_METRICS`, `order_metric(by)`, `parse_breakdown_metrics(raw, by)`.
- `mieru.stats.filters`: `FILTER_PROPERTIES` (the same tuple as `BREAKDOWN_PROPERTIES`), `Filter(property, value)`, `parse_filters(raw)`.
- `mieru.stats.query_builder` (pure):
  - `Query(sql, parameters)`.
  - `Scope(site_id, timezone, start, end, filters)`: frozen, `filters` a tuple, `.parameters()` the values of every placeholder.
  - `events_query(scope, *, interval=None)`, `sessions_query(scope, *, interval=None)`.
  - `events_breakdown_query(scope, *, by, limit, offset)`, `sessions_breakdown_query(scope, *, by, limit=None, offset=None, keys=None)`.
  - `realtime_query(site_id, *, since)`.
- `mieru.stats.queries`, each building one `Scope` per call: `aggregate(ch, site_id, *, timezone, dates, metrics, filters)`, `compared_aggregate(..., dates, previous, ...)` (`previous` the UTC bounds; each metric's `(value, change)`), `timeseries(..., interval, ...)`, `breakdown(..., by, metrics, filters, limit, page)`, `current_visitors(ch, site_id, *, now)`.
- `mieru.stats.cache`: `stats_key(kind, site_id, parts)`, `range_ttl(end, now)`, `REALTIME_TTL_S`, `cached(redis, key, ttl_s, model, compute, *, kind)`. `kind` is a `StatsKind` (`aggregate`, `timeseries`, `breakdown`, `realtime`), the same string its key was built with.
- `mieru.services.stats`: `get_aggregate`, `get_timeseries`, `get_breakdown`, each `(session, redis, ch, user_id, site_id, stats_range, ...)` (a breakdown's `property` is the parameter `by`; the aggregate and the timeseries take `compare`); `get_realtime(session, redis, ch, user_id, site_id)`; `range_entry(kind, site, dates, *, metrics, filters, ..., compare=None)`; `readable_site`; `site_today(timezone)`.
- `mieru.schemas.stats`:
  - `StatsRange(period, date_from, date_to, metrics, filters)`: the query model of the aggregate, timeseries and breakdown routes (`Annotated[StatsRange, Query()]`, aliases `from` and `to`).
  - `MetricValue`, `AggregateOut`, `TimeseriesPoint`, `TimeseriesOut`, `BreakdownRow`, `BreakdownOut`, `RealtimeOut`. `TimeseriesPoint` and `BreakdownRow` share the metric fields of `MetricFields`. `MetricValue.change` is `int | None`; `TimeseriesOut.comparison` is `list[TimeseriesPoint] | None`, `None` without `compare`.

### Ingest

- `mieru.ingest.bots`: `is_bot(user_agent)`, `spam_domains()` (the shipped `referrer_spam.txt`, cached), `is_spam_referrer(referrer, domains)`.
- `mieru.ingest.delivery.Delivery(redis, *, high_water, fallback_size)`: `send(accepted, *, now)` returns `None` or a `DropReason`; `run()` measures the stream and drains the `FallbackQueue` every second; `flush()` is the last drain at shutdown.
- `mieru.ingest.counters`: `Counters`, `report`, `report_forever`.
- `mieru.ingest.geo`: `UNKNOWN_COUNTRY` (`ZZ`), `Geo(reader=None)` with `country(ip)`, `build_date` and `close()`, `open_geo(path)`. `process` takes it as `geo=`.
- `mieru.ingest.tracker.load_tracker` reads `ingest/static/p.js` (gitignored) at startup; ingest serves it gzipped from memory at `/js/p.js`. The tracker's `build.mjs` copies `dist/p.js` there, as the image's `tracker` stage does before the package is built.
- The app holds `state.delivery`, `state.counters` and `state.geo`.
- Log lines: [architecture/observability.md](../architecture/observability.md) "Ingest's log lines".

### Writer

The rules: [architecture/write-path.md](../architecture/write-path.md) "What `writer` does per batch".

- `mieru.writer.useragent`: `UserAgent(browser, os, device)`, `parse_user_agent(user_agent)`, `OTHER`.
- `mieru.writer.sources`: `Source(source, utm_source, utm_medium, utm_campaign)`, `classify_source(url, referrer)`, `DIRECT`, `KNOWN_SOURCES`.
- `mieru.writer.sessions`: `SESSION_GAP_MS`, `SESSION_TTL_S`, `session_key(site_id, visitor_id)`, `session_id(entry_id)`, `SessionRecord`, `Assignment(rows, records, moved, started)`, `session_keys(events)`, `assign_sessions(events, found)` (pure), `load_sessions(redis, keys)`, `store_sessions(pipe, assignment)`.
- `mieru.writer.batch`: `BatchEvent(entry_id, previous_visitor_id, row)`; `Batch.events`.
- `mieru.writer.consumer`: `run_once` and `run_forever` take `crash_after_insert`, which `__main__` sets from `WRITER_TEST_CRASH_AFTER_INSERT`; `store_batch(redis, ch, entries, span, *, crash_after_insert)` is `run_once`'s work after the read; `watch_stream(redis, *, stop, interval_s=WATCH_INTERVAL_S)` sets the stream gauges every 15 s.

### Worker

`mieru.worker.rotation`:
- `rotate_once` runs `rotate_salts` for today in its own transaction and logs `salts_rotated` (`today`, `created`, `deleted`).
- `rotate_forever` runs it at every full UTC hour; a failure logs `job_failed` (`task`, `error_type`).
- `TASK` is `rotate_salts`. `job_failures` (`mieru.worker.job.failures`, by `task`) is shared with the email loop.

`mieru.services.emails`:
- `EMAIL_MAX_ATTEMPTS = 8`; `retry_delay(attempts) -> timedelta`, 60 s after the first failure, doubling after each, at most 1 h; called with the attempts made after a failure.
- `DeliveryResult`, a `StrEnum`: `sent`, `retry`, `failed`.
- `deliver_one(session, mailer, now) -> DeliveryResult | None`: claims the oldest due row, sends it with its id as the idempotency key, settles it and commits; `None` when nothing is due. A row claimed at or after its `expires_at` is marked `failed` with `last_error = "expired"`, unsent. Logs `email_sent` (`outbox_id`, `user_id`, `provider_id`), `email_retry` (`outbox_id`, `attempts`, `error`), `email_failed` (`outbox_id`, `user_id`, `error`).

`mieru.worker.emails`:
- `deliver_due(sessions, mailer, *, stop=None) -> int` delivers rows until none is due or `stop` is set (checked between rows), each in its own session with a 15 s timeout, and counts each result on `mieru.worker.emails` (`result`).
- `deliver_forever(sessions, mailer, *, stop)` runs it every `EMAIL_POLL_S = 2` seconds; a failed run logs `job_failed` and counts `job_failures` with `TASK` `deliver_emails`.
- `mieru.worker.__main__.run` rotates once; with `resend_api_key` set, opens an `httpx.AsyncClient` (`base_url=resend_base_url`, 10 s timeout) and builds `ResendMailer`; logs `startup_complete` (`mailer`: `resend` or `none`), then runs `rotate_forever`, and `deliver_forever` only with the mailer, in one `asyncio.TaskGroup` until SIGTERM.

### Telemetry

`mieru.core.telemetry`:
- `setup_telemetry(settings, *, service, span_exporter=None, metric_reader=None)` returns `Telemetry(tracer_provider, meter_provider)` with `flush()`. It installs once per process (a later call returns the installed one); ingest and the api keep it in `app.state.telemetry`.
- `TelemetryMiddleware(app, *, requests=None, duration=None)`.
- `FASTAPI_TELEMETRY_OFF`, which both apps pass as `FastAPI(telemetry=...)`.
- `HISTOGRAM_BUCKETS`: a name's explicit buckets.
- `error_span(name, *, tracer=None, kind, attributes)`: the current span of work that may fail, marked `ERROR` with no exception event or description when it raises. `writer.batch` and `worker.<task>` pass their module's tracer, so the scope stays theirs. The server span keeps its own status logic, from the response's status.
- `start_at_zero(counter, *attribute_sets)`: a zero add per attribute set at startup, so the first increase shows.
- The resource: `service.name` (the name given to `configure_logging`), `service.instance.id` (the host name), `service.version`, `deployment.environment`.
- Settings `otel_exporter_otlp_endpoint` (a base URL, unset by default) and `otel_traces_sampler_ratio` (0.1).
- `mieru.core.logging.add_trace_context` adds `trace_id` and `span_id` to log lines.
- Code takes `metrics.get_meter(__name__)` and `trace.get_tracer(__name__)` at module level, and names an instrument `<name>_counter`, `<name>_duration` and the like.

Metrics (labels in brackets; Prometheus names in [ops/docs/monitoring.md](../../ops/docs/monitoring.md) "Reference"):
- ingest: `mieru.ingest.requests` (`http.route`, `http.response.status_code`), `mieru.ingest.duration` (`http.route`), `mieru.ingest.dropped` (`reason`), `mieru.ingest.accepted`;
- writer: `mieru.stream.length`, `mieru.stream.oldest_age`, `mieru.writer.batch_size`, `mieru.writer.insert.duration`, `mieru.writer.insert.failures`;
- api: `mieru.stats.query.duration` (`kind`), `mieru.stats.cache` (`result`);
- worker: `mieru.worker.job.failures` (`task`).

Spans: `"<METHOD> <route>"` (just `"<METHOD>"` for an unmatched path), `writer.batch` (`rows`, `invalid`), `worker.<task>`.

### Postgres

- `email_tokens(id, user_id, token_hash unique, purpose, password_hash, expires_at, used_at, created_at)`: email links.
- `outbox_emails(id, user_id, to_email, subject, body, html, status, attempts, next_attempt_at, sent_at, provider_id, last_error, created_at, expires_at)`: queued emails, kept as their delivery record (model `OutboxEmail`). `mieru.repositories.outbox_emails`: `insert_outbox_email(session, user_id, email, now, *, expires_at)`, `claim_due_outbox_email(session, now)` (`FOR UPDATE SKIP LOCKED`), `mark_outbox_email_sent(session, row, provider_id, now)`, `reschedule_outbox_email(session, row, next_attempt_at, error)`, `mark_outbox_email_failed(session, row, error)`; each flushes, the caller commits.
- Shared column types in `mieru.models.base`: `UuidPk` (`gen_random_uuid()`), `CreatedAt` (`clock.now`), `UserFk` (`users.id`, cascade; a model adds `index=True` or `primary_key=True`).
- Constraint names: `pk_<table>`, `fk_<table>_<column>_<referred table>`, `uq_<table>_<column>`, `ck_<table>_<name>`, `ix_<table>_<column>`.
- Migrations: `migrations/versions/<NNNN>_<slug>.py` with revision id `<NNNN>`, made by `alembic revision --autogenerate --rev-id <NNNN> -m "<what>"` and read before committing.

### ClickHouse

- Migrations: `clickhouse/<NNNN>_<slug>.sql`, from `0000_schema_migrations.sql` to `0003_sessions_mv.sql`. One statement per file, always `IF NOT EXISTS`.
- An applied file never changes: its sha256 is recorded, so add a new file instead.
- `events` and `sessions` have `non_replicated_deduplication_window = 1000`.

### Tools

**`python -m mieru.tools.create_site --domain <d> [--timezone <tz>] (--org-name <name> | --org-id <uuid>)`**
- Prints `site_id=<int> organization_id=<uuid> domain=<normalized>`.
- Exit 1 on `conflict`, `not_found`, `validation_failed` or `invalid_domain`, with nothing written.

**`python -m mieru.tools.seed --site-id <id> [--events 1000] [--days 30] [--seed 1] [--end <ISO 8601, default now>]`**
- Fake traffic into ClickHouse through `CLICKHOUSE_URL`: page-view visits of 1 to 6 pages, some with a `signup`, hostname `seed.example`.
- The same arguments, `--end` included, give the same rows and the same dedup tokens, so such a rerun stores nothing twice. Without `--end` the end is now, and each run adds new traffic.
- Prints `inserted <n> events for site <id>`. Exit 1 with nothing written when `ENV=prod`.
- `generate(site_id, *, events, days, end, seed)` is the pure generator the stats tests use.

**`python -m mieru.tools.ch_migrate [--dir clickhouse]`**
- Applies the pending `clickhouse/*.sql` in order; `--dir` is relative to the working directory.
- Prints `applied <name>` per file, or `up to date (<latest>)`.
- Exit 1 on `migration_failed` (a failed statement, a changed applied file, a bad file name), with stderr naming the file. A recorded version with no file is only a warning.

## Later (after the MVP)

Names reserved so later work fits. Don't build them in MVP tasks.

- Stats API: metric `conversion_rate`; properties `goal`, `prop:<key>`; filter `goal==<goal_id>`; `GET .../stats/export` (CSV); the same stats under `/api/v1/share/{slug}/stats/...`.
- Endpoints: `GET /api/v1/sites/{site_id}/shared-links`, `DELETE /api/v1/shared-links/{id}`, `PATCH /api/v1/alerts/{id}`, `DELETE /api/v1/me` (deletes the account and all its data), `GET/POST /api/v1/api-keys`, `DELETE /api/v1/api-keys/{id}`, `POST /api/v1/client-errors` (frontend errors, rate limited).
- Error codes: `plan_limit_reached`, `invalid_signature`.
- Services: `services/plans.py`.
- Worker tasks: `persist_usage`, `reconcile_usage`, `update_quota_status`, `evaluate_spike_alerts`, `send_weekly_reports`, `send_email`, `process_stripe_event`, `notify_first_event`.
- Redis: `chan:verify:{token_hash}` (24 h), `rl:apikey:{key_id}:{hour}`.
- Telemetry: the stream entry gains `tp` (traceparent), for one trace from ingest through the stream to the writer.
- Load tests: scenarios in `ops/k6/scenarios/`; headers `X-Mieru-Loadtest: <LOADTEST_SECRET>` and `X-Mieru-Visitor-Seed: <int>`, honoured only when `LOADTEST_SECRET` is set and matches.
- ClickHouse: `events_hourly` and `events_hourly_mv`, only if load tests show they are needed.
