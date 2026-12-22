# Observability and load test

> Part of the [system design](README.md).

Mieru is itself a monitoring product, so its own pipeline has to be visible.

**MVP:**
- Structured JSON logs to Docker, with a size cap per container.
- `/health/ready` on every HTTP service, and `/health/pipeline` on the api with the stream length and the age of its oldest entry (below).
- Grafana Cloud's free tier, in the EU, fed by one Grafana Alloy container on the server: host metrics (CPU, load, memory, disks), each container's memory and CPU from cAdvisor, the backups' last success, and every container's log but Alloy's own, less Postgres's lines with row values (deployment.md "Privacy in logs"). An allowlist of metric names keeps it at about 100 series of the 10k ([decision 80](decisions.md)).
- Three Synthetic Monitoring checks every 5 min from three EU probes: the dashboard (`https://<domain>/`), ingest (`https://in.<domain>/health`) and the stream (`https://<domain>/health/pipeline`, which must answer 200 with `"status":"ok"`). Each alerts on more than one failed run in 15 min; the two domains also when their certificate has under 14 days left.
- Six server rules on Alloy's metrics: the root disk over 70% for 10 min; host memory available under 10% for 10 min; a container's working set over 90% of its limit for 10 min; the last Postgres backup over 26 h old, the last ClickHouse one over 8 days, either with no metric at all; no host metric for 10 min (Alloy silent).
- Every alert goes by email. The Grafana side (the contact point, the policy, the checks, the rules, the Server and Pipeline dashboards and the Frontend Observability app) is Terraform in `ops/grafana/`; the runbook is `ops/README.md` section 18, "Monitoring".

**Ingest's log lines (T12, T13).** The drops are in the logs too, beside the `mieru.ingest.dropped` counter (T29, decision 50). None of these lines holds an IP, a user agent or a referrer.

| Event | Fields | When |
|---|---|---|
| `events_counted` | `accepted`, `dropped` (reason to count, non-zero only) | Every 60 s and at shutdown, unless nothing came in. Held events count as accepted |
| `redis_unavailable` | `error_type` | The first event of an outage whose Redis call failed. It went into the fallback queue |
| `fallback_full` | `size` | Once per outage, when the queue is full and events start being dropped as `redis_unavailable` |
| `fallback_drained` | `events` | The queue is empty again, and that many held events are in the stream |
| `fallback_lost` | `events` | At shutdown, the held events the last drain couldn't write in 5 s |
| `delivery_failed` | `error_type` | The once-a-second stream check and drain failed on something other than a Redis error. The loop goes on |
| `startup_complete` | `sites`, `spam_domains`, `geoip` (the country file's build date, or null) | The caches, the spam list, the country file and the script are loaded |
| `geoip_unavailable` | `path`, `error_type` | At startup, a warning: the country file is missing or isn't one. Ingest serves, and every country is `ZZ` |

**Pipeline health (T25).** `GET /health/pipeline`, on the api and through Caddy at `https://<domain>/health/pipeline`, is what the external check watches for the stream (decision 81). It reads `XLEN events` and the first entry's id (`XRANGE events - + COUNT 1`); the age is `clock.now()` minus that id's millisecond part, in whole seconds, never below 0.

| Answer | When |
|---|---|
| `200 {"status": "ok", "stream_length": 3, "oldest_age_s": 1}` | The oldest entry is at most 30 s old (`PIPELINE_MAX_AGE_S`); an empty stream is `0`, `0` |
| `503 {"status": "behind", ...}` with both numbers | The oldest entry is older than 30 s: the writer or ClickHouse is behind |
| `503 {"status": "error", "stream_length": null, "oldest_age_s": null}` | Redis didn't answer within 2 s; the api logs `dependency_unavailable` (`dependency`, `error_type`) |

`/health/ready` doesn't look at the stream, so a writer catching up never fails a deploy's `wait_ready`.

**Backup metric (T25).** Each successful backup writes `/var/lib/mieru/metrics/backup_<kind>.prom` (`mieru_backup_last_success_timestamp_seconds{kind="postgres|clickhouse"}`, Unix seconds) for Alloy's textfile collector; [deployment.md](deployment.md), "Backups and restore".

**The apps' telemetry (T29).** Ingest, the api, the writer and the worker send their own traces and metrics over OTLP/HTTP to the same Alloy container, which keeps only the `mieru.*` metrics and forwards both to the same stack ([decision 82](decisions.md)). There is no instrumentation package: the apps make their own spans and instruments.

- **Spans.** One server span per HTTP request, `"<METHOD> <route>"`, with only the method, the route template and the status; ERROR on a 5xx. `writer.batch` (`rows`, `invalid`) around each non-empty batch, and `worker.<task>` around each job run after the startup one. No span records an exception or reads a `traceparent`: each request is a trace of its own, and the stream doesn't carry one to the writer (`tp` stays reserved). One trace in ten is kept (`OTEL_TRACES_SAMPLER_RATIO`).
- **Logs.** A line written inside a span carries its `trace_id` and `span_id`, uvicorn's and the stdlib's lines too, and so does an unhandled error's `unhandled_error` line, which Starlette logs after the request's span has closed. An unsampled span has ids as well, so most of them name a trace that was never kept.
- **Metrics.** Sent every 60 s; their names in Prometheus are in `ops/README.md` section 18. Histograms have explicit buckets, so the series stay countable (a few hundred of the free tier's 10k), and Alloy takes the commit (`service.version`) off them, so a deploy starts no new series. The counters an alert or a ratio divides or watches start at 0 when their app starts.

**The dashboard in real browsers (T30).** The web app loads the Faro Web SDK after its first render and sends its web vitals, page and resource timings, JS errors and failed API calls to the Frontend Observability app `mieru-web` of the same stack (`ops/grafana/frontend.tf`; `docs/frontend.md` section 11 says what is sent and what never is). The tracker and ingest never load Faro. The free tier takes 50k sessions a month. The app's signals land in the stack's Loki as one line per signal, with the stream labels `app_id` and `kind` (`measurement`, `exception`, `event` ...) and the fields in logfmt, a web vital's value under its own name (`lcp`, `inp`, `cls` ...). The `Web` rule group reads them:

| Signal | Alert when |
|---|---|
| JS errors | More than 5 in 15 min |
| LCP, INP, CLS at p75 over the last 24 h | Above 2000 ms, 100 ms, 0.05 (`docs/frontend.md` section 2) for 30 min, and only on at least 20 measurements of that vital in the 24 h, so one slow session on a quiet day fires nothing |
| No measurement from the app (the watchdog) | None in 7 days |

No data is OK, since a quiet hour sends nothing, but for the watchdog: its whole point is to fire on an empty result, which is what a wrong label or data source in the other rules' queries looks like. Seven days, since a quiet day on the dashboard is normal. Lighthouse CI checks the same budgets in the lab on every pull request.

**The numbers that say whether the pipeline is healthy**

| Metric | Where | Alert when |
|---|---|---|
| Ingest requests/s by route and status, latency p50/p95/p99 (`mieru.ingest.requests`, `.duration`) | `ingest`, `TelemetryMiddleware` | `/api/event`'s p99 > 100 ms for 5 min |
| Events dropped by reason, and accepted (`mieru.ingest.dropped`, `.accepted`) | `ingest` | Drops other than `bot` > 1% of accepted for 10 min |
| **Stream length and age of the oldest entry** (`mieru.stream.length`, `.oldest_age`) | `writer`, every 15 s | Oldest entry > 30 s, through `/health/pipeline` and its check |
| Batch size, insert duration, writer failures (`mieru.writer.batch_size`, `.insert.duration`, `.insert.failures`: every failed cycle, a Redis outage too) | `writer` | Failures in two 60-s sends in a row |
| Stats query duration by kind, on a cache miss (`mieru.stats.query.duration`) | `api` | One kind's p95 > 1 s for 10 min |
| Cache hits and misses (`mieru.stats.cache`) | `api` | Informational |
| Job failures by task (`mieru.worker.job.failures`) | `worker` | Any in the last hour |
| Host CPU, memory and disk; memory per container | `alloy` | Disk > 70%, memory < 10% available, a container > 90% of its limit |

ClickHouse's own metrics (active parts, memory) aren't sent; the host disk rule covers its disk. The Pipeline dashboard in `ops/grafana/` shows every row but the last, which is on the Server dashboard.

Stream age is the single best signal: if it grows, the writer or ClickHouse is behind, whatever the cause.

**Load test (k6)** *(after MVP)*

k6 runs on a second server rented by the hour in the same data centre, so the load generator does not take CPU from the system under test. It targets the public domain, so TLS and Caddy are part of the measurement. The vCPUs are shared with other customers, so each scenario runs three times and the median is reported.

All k6 traffic comes from one IP, which would make every request the same visitor. A header accepted only with a load-test secret lets k6 supply a visitor seed, so the test produces a realistic number of sessions.

| # | Scenario | Passes when |
|---|---|---|
| 1 | Ramp to 1,000 events/s, hold 10 min | p99 < 100 ms, stream age < 5 s, ClickHouse row count = events sent |
| 2 | Burst to 3,000 events/s for 30 s | No errors; stream drains within 60 s |
| 3 | One site at 5x its rate limit, others normal | Other sites' latency unchanged; excess counted as `rate_limited` |
| 4 | Kill `writer` during scenario 1 | No loss, no duplicates, lag recovers after restart |
| 5 | Restart ClickHouse during scenario 1 | No loss; ingest latency unaffected |
| 6 | 20 dashboard users on a 10M-event site during scenario 1 | Dashboard p95 < 300 ms |
| 7 | Deploy a new version during scenario 1 | No loss, no failed requests seen by k6 |

Output: a results table and the bottlenecks found, in the README. The headline is "N events/s on one 2 vCPU / 4 GB server (Hetzner CX23)", with proxy, application, Redis and ClickHouse all sharing that server.
