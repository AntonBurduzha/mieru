---
id: T29
title: Backend telemetry
status: build
features: []
depends: [T25]
branch: t29-backend-telemetry
---

# T29 Backend telemetry

## Goal
Ingest, api, writer and worker send traces and the pipeline metrics over OpenTelemetry, through the server's Alloy container, to Grafana Cloud. Their log lines carry the `trace_id`. A Pipeline dashboard and its alerts show whether events flow, so the developer sees a slow ingest, a failing writer or slow stats before a user does.

## Context pack
- **Docs:**
  - `docs/architecture/observability.md` "After MVP (T29)" and its table: the metrics and their alerts.
  - `docs/reference/backend-names.md` "Later", the Telemetry row: the reserved names.
  - `docs/conventions.md` section 4 (structured logs, comments) and 7.6 (no IP in traces).
  - `docs/architecture/security.md` "After the MVP", Traces: `client.address` must never appear.
  - Decision 50 in `decisions/write-path.md` (drop counts) and decision 80 in `decisions/deployment.md` (the Alloy path, the 10k-series budget).
  - `ops/README.md` section 18: "Alloy on the server", "The rehearsal on the Mac" and "Grafana as code".
- **Code to follow:**
  - `apps/backend/src/mieru/core/logging.py:26` is the `shared` processors, where `add_trace_context` goes. Its `RequestContextMiddleware` at :91 is the pure-ASGI pattern for `TelemetryMiddleware`.
  - `core/config.py:54` holds the `otel_*` settings.
  - `ingest/routes.py:59-62` is where drops and accepts are counted.
  - `writer/consumer.py`: `run_once` at :94 (the insert at :118), and `run_forever`'s failed cycle at :157.
  - `stats/cache.py:50` `cached` holds the hit and the miss.
  - `worker/rotation.py:47` `rotate_forever` logs `job_failed`.
  - `ops/alloy/config.alloy:160-182` holds the batch processor and the Grafana Cloud exporter.
  - `ops/grafana/alerting.tf:31-141` holds the `server_rules` map and its rule group.
  - `ops/grafana/dashboards/server.json` shows the variables and the panel style.
- **Rules for this task:**
  - No span name or attribute holds an IP, a user agent, a referrer, a query string or a body. HTTP spans carry only `http.request.method`, `http.route` (the template, never the raw path) and `http.response.status_code`, plus the attributes named in Interfaces.
  - No `opentelemetry-instrumentation-*` package. The apps make their own spans and metrics.
  - Metric names and labels are exactly those in Interfaces, so the series stay countable. Every histogram has the explicit buckets listed there.
  - With no `OTEL_EXPORTER_OTLP_ENDPOINT`, nothing is exported and nothing is logged about it. Log lines still carry `trace_id`.
  - `setup_telemetry` installs the global providers once per process; a later call returns the installed ones. Exit paths only `force_flush`, and the SDK's atexit hook shuts the providers down, so tests can build many apps.
  - Ages come from `mieru.core.clock`, durations from `time.perf_counter`.
  - `events_counted` stays as it is, beside the new counter. Decision 50 is updated to say so.
  - The stream entry does not change: no `tp` in this task.

## Scope
- **In:** `mieru.core.telemetry` (the providers, the OTLP/HTTP exporters, the sampler, `TelemetryMiddleware`); `trace_id` in the logs; spans per request, writer batch and worker job; the metrics in Interfaces; Alloy's OTLP receiver on `internal`, traces to Grafana Cloud and only `mieru.*` app metrics; the apps' OTEL setting in `compose.prod.yaml`; the Pipeline rules and dashboard in Terraform; the docs.
- **Out:** one trace from ingest through the stream to the writer (`tp` stays reserved); ClickHouse's own metrics (the host disk rule covers its disk); the privacy test over traces (T26); web vitals (T30); the load test; the live `terraform apply` and Alloy restart on the server, after the merge as in T25.
- **Files allowed to change:**
  - Backend: `apps/backend/{pyproject.toml,uv.lock}`, `apps/backend/src/mieru/core/{telemetry.py,logging.py,config.py}`, `.../ingest/{app.py,routes.py}`, `.../api/app.py`, `.../stats/cache.py`, `.../services/stats.py`, `.../writer/{__main__.py,consumer.py}`, `.../worker/{__main__.py,rotation.py}` (`...` is `apps/backend/src/mieru`).
  - Tests: `apps/backend/tests/conftest.py` (new), `apps/backend/tests/**/test_telemetry.py` (new), `apps/backend/tests/unit/core/{test_logging.py,test_config.py}`, `apps/backend/tests/integration/worker/test_rotation.py`.
  - Ops: `.env.example`, `compose.prod.yaml`, `ops/alloy/config.alloy`, `ops/grafana/{alerting.tf,dashboards.tf,dashboards/pipeline.json}`, `ops/README.md`.
  - Docs: `docs/architecture/{observability.md,security.md,deployment.md,decisions.md}`, `docs/architecture/decisions/{write-path.md,deployment.md}`, `docs/reference/{backend-names.md,backend-tests.md}`.
  - Always allowed: this spec, `docs/roadmap.md` and `docs/features.json`.

## Interfaces
- **Settings:**
  - `otel_exporter_otlp_endpoint: AnyHttpUrl | None = None` is a base URL; the exporters post to `<base>/v1/traces` and `<base>/v1/metrics`.
  - `otel_service_name` is removed: the service is the name each entry point already passes to `configure_logging`.
  - `otel_traces_sampler_ratio` stays at 0.1.
- **`mieru.core.telemetry.setup_telemetry(settings, *, service, span_exporter=None, metric_reader=None) -> Telemetry`:**
  - The resource is `service.name`, `service.version` (`git_sha`) and `deployment.environment` (`env`). It is built with `Resource(...)`, so no `OTEL_*` variable overrides it.
  - The sampler is `ParentBased(TraceIdRatioBased(ratio))`.
  - Spans go through a `BatchSpanProcessor`, and metrics through a 60 s `PeriodicExportingMetricReader`. The injected exporter and reader are for tests.
  - `Telemetry.flush()` force-flushes both providers.
- **`TelemetryMiddleware(app, *, requests=None, duration=None)`:**
  - A pure ASGI middleware that makes one server span per HTTP request, named `"<METHOD> <route>"`.
  - When given instruments, it records them by `http.route` and `http.response.status_code` (the histogram by route only).
- **`mieru.core.logging.add_trace_context`:** adds `trace_id` and `span_id`, as hex from `format_trace_id` and `format_span_id`, while a valid span context is current.
- **Metrics:**

| Name | Kind, unit | Labels | Where |
|---|---|---|---|
| `mieru.ingest.requests` / `.duration` | counter / histogram, s | route, status / route | `TelemetryMiddleware` on ingest |
| `mieru.ingest.dropped` / `.accepted` | counter | `reason` (a `DropReason`) / none | `ingest/routes.py`, beside `counters` |
| `mieru.stream.length` / `.oldest_age` | gauge; entries / s | none | the writer's new `watch_stream(redis, *, stop, interval_s=15)`, using `stream.length`, `stream.oldest_ms` and `pipeline_age_s` |
| `mieru.writer.batch_size` | histogram, rows | none | `run_once`, after a non-empty read |
| `mieru.writer.insert.duration` / `.failures` | histogram, s / counter | none | around `insert_rows` / `run_forever`'s `except` |
| `mieru.stats.query.duration` | histogram, s | `kind`: aggregate, timeseries, breakdown or realtime | `cached(..., *, kind)`, around `compute` on a miss |
| `mieru.stats.cache` | counter | `result`: `hit` or `miss` | `cached` |
| `mieru.worker.job.failures` | counter | `task` | `rotate_forever`'s `except` |

- **Buckets:** ingest `.005 .01 .025 .05 .1 .25 .5 1 2.5`; stats `.05 .1 .25 .5 1 2.5 5 15`; insert `.01 .05 .1 .25 .5 1 2.5 5`; batch size `1 10 50 100 500 1000 5000`.
- **Spans:** `writer.batch` (attributes `rows`, `invalid`), started after a non-empty read; `worker.<task>` around each job run.
- **Alloy:** `otelcol.receiver.otlp "apps"` (HTTP, `0.0.0.0:4318`). Its metrics pass `otelcol.processor.filter "apps"` (only `mieru.*`) into the existing batch processor, which gains a `traces` output. In `compose.prod.yaml`, `alloy` joins `internal` and `x-app` gains `OTEL_EXPORTER_OTLP_ENDPOINT: http://alloy:4318`.
- **Grafana alerts:** `grafana_rule_group.pipeline` ("Pipeline") from a `locals.pipeline_rules` map shaped like `server_rules`: ingest p99 on `/api/event` over 100 ms for 5 min; drops (`bot` excluded) over 1% of accepted for 10 min; any writer failure for over 1 min; stats p95 over 1 s for 10 min; any worker job failure in 1 h.
- **Grafana dashboard:** `grafana_dashboard.pipeline` (uid `mieru-pipeline`, `dashboards/pipeline.json`, the variables of `server.json`), with panels for ingest rate and p50/p95/p99, drops by reason, stream length and oldest age, batch size and insert duration, writer failures, stats p95 by kind, cache hit ratio, and job failures.

## Acceptance criteria
1. A log line inside a span carries its `trace_id` and `span_id`; a line outside any span has neither. (auto: `uv run --directory apps/backend pytest tests/unit/core/test_logging.py -k trace`)
2. With no endpoint, `setup_telemetry` builds no exporter, and a second call returns the first `Telemetry`. Settings refuse a ratio outside [0, 1]. (auto: `uv run --directory apps/backend pytest tests/unit/core/test_telemetry.py tests/unit/core/test_config.py`)
3. An event is sent with a distinctive IP (`X-Real-IP`), user agent, referrer and query string. It gives one span named `POST /api/event`, and no exported span's name or attribute holds any of those values. (auto: `uv run --directory apps/backend pytest tests/integration/ingest/test_telemetry.py -k privacy`)
4. Ingest counts requests by route and status. One event per drop reason gives `mieru.ingest.dropped{reason}` = 1 each, and `events_counted` is unchanged. (auto: `uv run --directory apps/backend pytest tests/integration/ingest/test_telemetry.py`)
5. A writer batch records `batch_size`, `insert.duration` and a `writer.batch` span. A failing insert increments `insert.failures`, and `watch_stream` records the stream's length and age. (auto: `uv run --directory apps/backend pytest tests/integration/writer/test_telemetry.py`)
6. A stats request records `cache{result="miss"}` and `query.duration{kind}`, and the same request again records a `hit`. Api spans carry the route template. (auto: `uv run --directory apps/backend pytest tests/integration/api/test_telemetry.py`)
7. A failing rotation increments `mieru.worker.job.failures{task="rotate_salts"}` and logs `job_failed` with a `trace_id`. (auto: `uv run --directory apps/backend pytest tests/integration/worker/test_rotation.py -k failure`)
8. The Alloy config validates, and the Terraform passes fmt and validate. (auto: `docker run --rm -v "$PWD/ops/alloy:/etc/alloy:ro" grafana/alloy:v1.23.0 validate /etc/alloy/config.alloy && ops/grafana/tf.sh check`)
9. The prod stack rehearsed on the Mac with `lgtm` and `OTEL_TRACES_SAMPLER_RATIO=1`. After an event and a stats page load, Tempo on `localhost:3001` shows the `POST /api/event` trace with only the allowed attributes; Prometheus has every `mieru_*` metric above and no other app metric; and an `ingest-1` log line's `trace_id` opens its trace. (human)
10. After the merge, `ops/grafana/tf.sh plan` adds the Pipeline rule group and dashboard, and after the apply the dashboard shows the server's last hour. (human)

## Slices
1. **Telemetry core and trace ids in logs:** `core/telemetry.py` with `flush`, `add_trace_context`, the settings and `.env.example`, the OTel packages as direct dependencies, setup and flush in the four entry points, and the in-memory exporter and reader fixture in `tests/conftest.py`. Criteria 1, 2. About 300 lines.
2. **Ingest and api:** `TelemetryMiddleware` on both apps, the ingest counters, and `cached(..., kind=)`. Criteria 3, 4, 6. About 350 lines.
3. **Writer and worker:** the `writer.batch` span, the batch and insert metrics, `watch_stream` run beside `run_forever`, and the job span and failure counter. Criteria 5, 7. About 300 lines.
4. **Alloy, compose, Grafana and docs:** the receiver, filter and traces in `config.alloy`; `alloy` on `internal` and the OTEL setting in `compose.prod.yaml`; the Pipeline rules and dashboard. Docs: `ops/README.md` section 18 (the app telemetry and its rehearsal), `observability.md` (the table becomes the current state), `backend-names.md` (the Telemetry row moves into "Names by area"), `security.md` (Traces), `deployment.md` (the Alloy row), `backend-tests.md` (the telemetry fixture), decision 50 updated, and the new decision 82 (the telemetry design). Criterion 8. About 450 lines, mostly the dashboard JSON.

## Tests to write
- **Slice 1:** `tests/unit/core/test_logging.py::test_trace_ids_in_lines_inside_a_span`, `::test_no_trace_ids_outside_a_span` (criterion 1); `tests/unit/core/test_telemetry.py::test_no_endpoint_no_exporter`, `::test_setup_twice_returns_the_first`, `::test_resource_names_the_service`, `tests/unit/core/test_config.py::test_sampler_ratio_bounds`, `::test_endpoint_unset_by_default` (criterion 2).
- **Slice 2:** `tests/integration/ingest/test_telemetry.py::test_privacy_no_ip_user_agent_referrer_or_query_in_spans` (criterion 3), `::test_drops_counted_by_reason`, `::test_requests_and_duration_by_route` (criterion 4); `tests/integration/api/test_telemetry.py::test_cache_miss_then_hit_and_query_duration_by_kind`, `::test_api_span_uses_route_template` (criterion 6).
- **Slice 3:** `tests/integration/writer/test_telemetry.py::test_batch_metrics_and_span`, `::test_insert_failure_counted`, `::test_watch_stream_records_length_and_age` (criterion 5); `tests/integration/worker/test_rotation.py::test_failure_counted_and_logged_with_trace_id` (criterion 7).
- **Slice 4:** none. Criterion 8 and CI's `monitoring` job prove the config.

## Proof of done
- `docker run --rm -v "$PWD/ops/alloy:/etc/alloy:ro" grafana/alloy:v1.23.0 validate /etc/alloy/config.alloy` exits 0.
- `ops/grafana/tf.sh check` exits 0.
- `grep -c opentelemetry-instrumentation apps/backend/uv.lock` prints `0`.

## Notes
Written at gate 1, from the code on `main` at 8c8b87f.
- **Packages:** `uv.lock` already pins `opentelemetry-api` and `-sdk` 1.45.2 and `opentelemetry-exporter-otlp-proto-http` 1.45.1, through `fastapi[standard]`. Make them direct dependencies at those versions; add nothing else (no gRPC, no instrumentation).
- **The exporter:** `OTLPSpanExporter(endpoint=...)` from `opentelemetry.exporter.otlp.proto.http.trace_exporter` takes the full signal URL, so pass `<base>/v1/traces`, and `/v1/metrics` for the metric exporter. Given no endpoint, it falls back to the `OTEL_EXPORTER_OTLP_*` environment, which is why the code always passes one or builds no exporter.
- **The SDK's helpers:**
  - `Meter.create_gauge` exists in the installed API, so the writer can `set()` the stream gauges from its async loop. The SDK's observable callbacks are synchronous and can't await Redis.
  - `InMemorySpanExporter` comes from `opentelemetry.sdk.trace.export.in_memory_span_exporter`, and `InMemoryMetricReader` from `opentelemetry.sdk.metrics.export`.
  - `View(instrument_name=..., aggregation=ExplicitBucketHistogramAggregation(boundaries))` sets the buckets.
- **One provider per process, shared by the tests:**
  - The global providers can be set only once per process, so the tests install them once, with ratio 1.0 and the in-memory exporter and reader (`tests/conftest.py`, session scope).
  - The metric reader is cumulative, so tests assert deltas: a value read before the action, then after it.
  - Clear the span exporter before each test.
- **The settings:**
  - `env_ignore_empty` is on, so `OTEL_EXPORTER_OTLP_ENDPOINT=` (empty) means unset.
  - The developer's own `.env` may still say `http://localhost:4317`: run 1's end block tells them to empty it, or to set `http://localhost:4318` while `lgtm` runs.
- **Logging:**
  - Put `add_trace_context` in `shared` (`core/logging.py:26`), so uvicorn's and stdlib's lines get the ids too.
  - An unsampled span still has a valid context, so its lines carry a `trace_id` that Tempo won't have. That's expected at ratio 0.1.
- **Ingest:**
  - The IP comes from `client_ip()` (`ingest/routes.py:91`, `X-Real-IP` or the peer), and the user agent from the header at :52. Neither may reach the middleware's attributes.
  - The middleware reads the route template from `scope["route"].path` after the app has run. An unmatched path gets no route label, never the raw path.
- **Stats:** `cached` (`stats/cache.py:50`) has four callers in `services/stats.py` (:65, :104, :148, :161), and their kinds are already the strings given to `stats_key`. `has_events` (`stats/events.py:11`) is not cached and gets no metric.
- **The writer:**
  - The `batch_inserted` `ms` (`writer/consumer.py:126`) covers build, sessions, insert and ack. `insert.duration` is the insert alone (:118).
  - `run_forever`'s `except` (:157) catches any failed cycle, and `insert.failures` counts each of them.
  - `watch_stream` runs as a task in `writer/__main__.py`'s stack, beside `run_forever`, and stops on the same `stop` event.
- **Prod networks:**
  - `writer` and `worker` are on `internal` only (`compose.prod.yaml:88`, :100), and `alloy` is on `edge` only (:202). Joining `alloy` to `internal` is what lets them reach `alloy:4318`.
  - `alloy` stays on `edge` for its way out, and nothing publishes 4318 on the host.
- **Grafana:**
  - Grafana Cloud's OTLP translation turns `mieru.ingest.duration` (unit `s`) into `mieru_ingest_duration_seconds_bucket`, and counters gain `_total`. Check the names on the `lgtm` rehearsal before writing the rules' PromQL.
  - Keep the series near a few hundred: 9 ingest buckets × about 5 routes × 2 replicas is the biggest family.
- **Risks:**
  - Traces add to Alloy's 320 MB memory limit (decision 79): watch the container's working set on the rehearsal.
  - Slice 4 runs to about 450 lines because of the dashboard JSON; that's the only slice over the size guide.
- **Decision 82** (a row in `decisions.md`, the full row in `decisions/deployment.md`) records:
  - our own instrumentation, with no instrumentation packages;
  - OTLP over HTTP, unset by default;
  - one provider per process, with the atexit shutdown;
  - query duration per stats answer.

**Build progress**

## Review
