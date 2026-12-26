# Observability and load test

> Part of the [system design](README.md). Mieru is itself a monitoring product, so its own pipeline has to be visible. This file says what is measured and why. Setup, the full alert list and Terraform: [ops/docs/monitoring.md](../../ops/docs/monitoring.md).

## Where the signals go

One Grafana Cloud stack on the free tier, in the EU, fed by one Grafana Alloy container on the server:

- **Host and container metrics:** CPU, load, memory, disks, and each container's memory and CPU from cAdvisor. An allowlist of metric names keeps them near 100 series of the tier's 10k.
- **Logs:** structured JSON to Docker, capped per container. Alloy sends every container's log but its own, less the Postgres lines that print row values ([deployment.md](deployment.md), "Privacy in logs").
- **The apps' traces and metrics** over OTLP, the backups' last success, and the dashboard's real users through Faro (all below).
- **Alerts**, by email: three uptime checks from EU probes, six server rules (disk, memory, container limits, backup age, Alloy silent), and the pipeline and web rules below.

Why not self-hosted: Prometheus, Loki and Grafana won't fit beside the app on the 4 GB server, and a second server would need watching from outside. Costs: host metrics and logs leave for Grafana Labs (the logs hold no IP, user agent or query string); the free tier's limits (10k series, 50 GB of logs, 14 days) can change; and Alloy runs privileged, as root, with the Docker and containerd sockets so cAdvisor can read every container's cgroups, which makes it root on the host.

The Grafana side (checks, rules, dashboards, the Faro app) is Terraform in `ops/grafana/`, planned on a pull request and applied by CI on merge, so `main` and the stack never drift. A plan file holds every variable in clear text and a public repository's artifacts and logs are public, so plan and apply share one job, and every value Terraform prints must be masked or marked sensitive.

## Health endpoints

Every HTTP service has `/health/ready`, which never looks at the stream: deploys wait on it, and a writer catching up after a restart must not fail a deploy.

`GET /health/pipeline` on the api, also at `https://<domain>/health/pipeline` through Caddy, is what the uptime check watches for the stream. It reads `XLEN events` and the first entry's id (`XRANGE events - + COUNT 1`). The age is `clock.now()` minus that id's millisecond part, in whole seconds, never below 0.

| Answer | When |
|---|---|
| `200 {"status": "ok", "stream_length": 3, "oldest_age_s": 1}` | Oldest entry at most 30 s old (`PIPELINE_MAX_AGE_S`). An empty stream is `0`, `0` |
| `503 {"status": "behind", ...}` with both numbers | Oldest entry older than 30 s: the writer or ClickHouse is behind |
| `503 {"status": "error", "stream_length": null, "oldest_age_s": null}` | Redis didn't answer within 2 s. The api logs `dependency_unavailable` (`dependency`, `error_type`) |

An HTTP answer needs no telemetry stack. Costs: each check is one sample, and anyone can read the stream's length (no tenant data).

## Ingest's log lines

None holds an IP, a user agent or a referrer.

| Event | Fields | When |
|---|---|---|
| `events_counted` | `accepted`, `dropped` (reason to count, non-zero only) | Every 60 s and at shutdown, unless nothing came in. Held events count as accepted |
| `redis_unavailable` | `error_type` | An outage's first failed Redis call; the event went to the fallback queue |
| `fallback_full` | `size` | Once per outage: the queue is full, drops as `redis_unavailable` begin |
| `fallback_drained` | `events` | The queue is empty; that many held events reached the stream |
| `fallback_lost` | `events` | At shutdown, the held events the last drain couldn't write in 5 s |
| `delivery_failed` | `error_type` | The once-a-second check and drain failed on a non-Redis error; the loop goes on |
| `startup_complete` | `sites`, `spam_domains`, `geoip` (country file's date, or null) | Everything is loaded |
| `geoip_unavailable` | `path`, `error_type` | At startup: the country file is missing or invalid. Ingest serves, every country is `ZZ` |

Drops are counted in memory per process: they cost no Redis write and survive a Redis outage. `events_counted` stays beside the `mieru.ingest.dropped` counter: the counters reach Grafana only through Alloy, and the log still shows a replica's counts when that path is down.

## Backup metric

Each successful backup writes `/var/lib/mieru/metrics/backup_<kind>.prom` (`mieru_backup_last_success_timestamp_seconds{kind="postgres|clickhouse"}`, Unix seconds) for Alloy's textfile collector ([deployment.md](deployment.md), "Backups and restore"). The alert fires on a stale value and on a missing one.

## The apps' telemetry

Ingest, the api, the writer and the worker push traces and metrics over OTLP/HTTP to `alloy:4318`. Alloy keeps only `mieru.*` metrics, drops their `service.version` (traces keep it), adds `env` and forwards. With the endpoint unset (the default) nothing is exported.

The apps make their own spans and instruments (`mieru.core.telemetry`). No instrumentation package, and FastAPI's built-in telemetry is off: they record `url.path`, `url.query` or `client.address` and add metric names of their own ([security.md](security.md), "Traces"). Push, not a scraped `/metrics`, because the writer and the worker have no HTTP port.

- **Spans.** One server span per HTTP request from `TelemetryMiddleware`, `"<METHOD> <route>"`, with only the method, the route template (none for an unmatched path) and the status; ERROR on a 5xx. `writer.batch` (`rows`, `invalid`) around each non-empty batch; `worker.<task>` around each job run after the startup one: `worker.rotate_salts` every hour, `worker.deliver_emails` at each 2-second poll of the outbox. No span records an exception or reads a `traceparent`, and the stream carries no trace to the writer (`tp` stays reserved). One trace in ten is kept (`OTEL_TRACES_SAMPLER_RATIO`).
- **Resource.** `service.name`, `service.instance.id` (the host name, set per service in `compose.prod.yaml`, so the two ingest replicas write separate series), `service.version`, `deployment.environment`. Built with `Resource(...)`, so no `OTEL_*` variable changes it.
- **Providers.** `setup_telemetry` installs them once per process; exit paths only flush.
- **Logs.** Every line written inside a span, uvicorn's too, carries its `trace_id` and `span_id`, as does `unhandled_error`. Most of these ids name an unsampled trace.
- **Metrics.** Sent every 60 s. Histograms have explicit buckets, keeping series countable. No commit label, so a deploy starts no new series. Counters an alert or ratio watches start at 0: one that first appears at 1 shows no `increase()`, and an absent denominator reads as OK.

Costs: each new route, job or query needs its span or instrument by hand, and no span times Postgres, Redis or ClickHouse.

## The dashboard in real browsers

The web app loads the Faro Web SDK after its first render and sends web vitals, page and resource timings, JS errors and failed API calls to the Frontend Observability app `mieru-web` (`ops/grafana/frontend.tf`). What is never sent: [docs/frontend.md](../frontend.md), "Watching in production". The tracker and ingest never load Faro.

Signals land in Loki, one line each, labelled `app_id` and `kind` (`measurement`, `exception`, `event` ...), fields in logfmt, a vital under its own name (`lcp`, `inp`, `cls` ...). The `Web` rules alert on more than 5 JS errors in 15 min, and on the 24-hour p75 of LCP, INP or CLS above the budgets of `docs/frontend.md`, "Quality bar" (2000 ms, 100 ms, 0.05) for 30 min, given at least 20 measurements, so one slow session fires nothing. No data counts as OK, but a watchdog fires after 7 days with no measurement, the empty result a wrong label or data source gives. Lighthouse CI checks the same budgets on every pull request.

## The numbers that say whether the pipeline is healthy

| Metric | Where | Alert when |
|---|---|---|
| Ingest requests/s by route and status, latency p50/p95/p99 (`mieru.ingest.requests`, `.duration`) | `ingest` | `/api/event`'s p99 > 100 ms for 5 min |
| Events dropped by reason, and accepted (`mieru.ingest.dropped`, `.accepted`) | `ingest` | Drops other than `bot` > 1% of accepted for 10 min |
| **Stream length and oldest entry's age** (`mieru.stream.length`, `.oldest_age`) | `writer`, every 15 s | Oldest > 30 s, through `/health/pipeline` |
| Batch size, insert duration, failures (`mieru.writer.batch_size`, `.insert.duration`, `.insert.failures`: every failed cycle, a Redis outage too) | `writer` | Failures in two 60-s sends in a row |
| Stats duration by kind, on a cache miss (`mieru.stats.query.duration`) | `api` | One kind's p95 > 1 s for 10 min |
| Cache hits and misses (`mieru.stats.cache`) | `api` | Informational |
| Job failures by task (`mieru.worker.job.failures`: `rotate_salts`, `deliver_emails`) | `worker` | Any in the last hour |
| Email deliveries by result (`mieru.worker.emails`: `sent`, `retry`, `failed`) | `worker` | Informational; an alert on failed or stuck emails is an open question |

The stats duration times a whole answer, since that is what the user waits for and one answer can run several queries. ClickHouse's own metrics aren't sent; the disk rule covers its disk.

Stream age is the single best signal: if it grows, the writer or ClickHouse is behind, whatever the cause.

## Load test (k6) *(after MVP)*

k6 runs on an hourly second server in the same data centre, against the public domain, so TLS and Caddy are measured and the load takes no CPU from the system under test. Each scenario runs three times (shared vCPUs); the median counts. All traffic comes from one IP, so a header accepted only with a load-test secret supplies a visitor seed.

| # | Scenario | Passes when |
|---|---|---|
| 1 | 1,000 events/s for 10 min | p99 < 100 ms, stream age < 5 s, rows = events sent |
| 2 | Burst to 3,000 events/s for 30 s | No errors; stream drains within 60 s |
| 3 | One site at 5x its rate limit | Others unaffected; excess counted as `rate_limited` |
| 4 | Kill `writer`, during 1 | No loss or duplicates, lag recovers |
| 5 | Restart ClickHouse during 1 | No loss; ingest latency unaffected |
| 6 | 20 dashboard users on a 10M-event site, during 1 | p95 < 300 ms |
| 7 | Deploy, during 1 | No loss, no failed request |

Results and bottlenecks go in the README: "N events/s on one 2 vCPU / 4 GB server (Hetzner CX23)".
