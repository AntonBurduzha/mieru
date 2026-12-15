---
id: T25
title: Server monitoring
status: build
features: []
depends: [T15, T24]
branch: t25-server-monitoring
---

# T25 Server monitoring

## Goal
The server is watched from outside and alerts the developer by email: when a domain is down, the stream falls behind, the disk passes 70%, memory runs out, a backup goes stale, or telemetry stops arriving. Host and container metrics and every container's logs are in Grafana Cloud's free tier, sent by one Grafana Alloy container, and the Grafana side is code in `ops/grafana/` (Terraform). The app containers' memory limits come from a measurement under load.

## Context pack
- **Docs:** `docs/architecture/observability.md` (the whole file: the MVP list and the alert table this task builds part of); `docs/architecture/deployment.md` "Containers", "Backups and restore", "Keeping the server healthy" and "MVP stack" (the services, the backup timers, the memory budget); `docs/architecture/decisions/deployment.md` 27, 36, 77, 79; `docs/conventions.md` 7.5 and 7.7 (secrets, non-root containers, memory limits); `docs/reference/backend-names.md` "Stream entry"; `ops/README.md` sections 11 and 16 (changes `deploy.sh` doesn't apply; the `.env` rules).
- **Code to follow:** `apps/backend/src/mieru/api/routes/health.py` (the health routes, `health.check` with a 2 s probe timeout); `apps/backend/src/mieru/ingest/stream.py:95` (`length`, the pattern for a stream helper); `apps/backend/tests/integration/api/test_health.py` (`api_client`, a broken Redis on port 1); `ops/backup/backup.sh:172` (`main`, where a success ends); `ops/backup/backup.test.sh`; `ops/bootstrap.sh:174` (`install_backup_timers`); `compose.prod.yaml` (`caddy` mounts its config directory, not a file); `ops/caddy/Caddyfile:84` (`@api` matcher).
- **Rules for this task:**
  - `/health/pipeline` is separate from `/health/ready`: `deploy.sh wait_ready` needs `/health/ready` to answer 200, and a writer that is behind must not fail a deploy.
  - Time comes from `mieru.core.clock`. The oldest entry's age is `clock.now()` minus the millisecond part of its stream id, never below 0.
  - No telemetry carries an IP, a user agent, a request body or a query string. Alloy collects host, container and log data only; the Caddy and app logs it ships are already filtered (deployment.md "Privacy in logs").
  - Secrets: the Grafana Cloud token is a file (mode 600, `/srv/mieru/secrets/grafana-cloud-token`), mounted as a Compose secret, never a `.env` line (README section 16: `.env` values are read by systemd, Compose and bash). Terraform's secrets live on the Mac only, in gitignored files or the environment.
  - Grafana Cloud's free tier holds 10k active series: Alloy keeps an allowlist of metric names, and the stack stays under 3k series.
  - Pinned versions: `grafana/alloy:v1.23.0`, `grafana/otel-lgtm:0.43.0`, Terraform `1.17.3` (the `hashicorp/terraform` image), provider `grafana/grafana` `~> 5.3`. `.terraform.lock.hcl` is committed.
  - `deploy.sh` doesn't restart `alloy`; like `caddy`, a change to it is applied by hand (README section 11).
  - Every container has a memory limit. `alloy` runs privileged (cAdvisor needs it) and as root; that cost goes in decision 80.

## Scope
- **In:** `GET /health/pipeline`; the backup's last-success metric; the `alloy` container and its config; a local `observability` Compose profile with `grafana/otel-lgtm`; Terraform for the contact point, the notification policy, three Synthetic Monitoring checks and their alerts, the server alert rules and the Server dashboard; a CI job that validates the Alloy and Terraform files; the runbook; the app limits from a measurement.
- **Out:** OpenTelemetry in the apps, traces, pipeline metrics and their dashboard (T29); web vitals, client errors (T30); telemetry in the privacy test (T26).
- **Files allowed to change:**
  - `apps/backend/src/mieru/api/routes/health.py`, `apps/backend/src/mieru/ingest/stream.py`, `apps/backend/src/mieru/core/health.py`, new `apps/backend/src/mieru/schemas/health.py`; `apps/backend/tests/integration/api/test_health.py`, `apps/backend/tests/unit/core/test_health.py`; `apps/web/src/api/schema.d.ts` (regenerated).
  - `ops/backup/backup.sh`, `ops/backup/backup.test.sh`, `ops/backup/systemd/mieru-backup@.service`, `ops/bootstrap.sh`, `ops/caddy/Caddyfile`.
  - New `ops/alloy/config.alloy`, `ops/alloy/rehearsal.token`; `compose.prod.yaml`, `compose.yaml`, `ops/rehearsal.env`, `ops/server.env.example`, `.gitignore`.
  - New `ops/grafana/` (`*.tf`, `.terraform.lock.hcl`, `tf.sh`, `terraform.tfvars.example`, `backend.hcl.example`, `dashboards/server.json`); `.github/workflows/ci.yml`.
  - `ops/README.md`, `README.md` (the local commands), `docs/architecture/observability.md`, `docs/architecture/deployment.md`, `docs/architecture/decisions.md`, `docs/architecture/decisions/deployment.md`, `docs/reference/backend-names.md`, `docs/reference/layout.md`, `CLAUDE.md` (Commands).
  - This spec, `docs/roadmap.md`, `docs/features.json`.

## Interfaces
- `GET /health/pipeline` (api, and `https://<domain>/health/pipeline` through Caddy). `200 {"status": "ok", "stream_length": 3, "oldest_age_s": 1}`; `503 {"status": "behind", ...}` when `oldest_age_s > 30`; `503 {"status": "error", "stream_length": null, "oldest_age_s": null}` when Redis doesn't answer within 2 s. An empty stream is `0`, `0`. In the OpenAPI schema.
- `mieru.schemas.health.PipelineHealth(status: Literal["ok", "behind", "error"], stream_length: int | None, oldest_age_s: int | None)`; `mieru.core.health.PIPELINE_MAX_AGE_S = 30`; `mieru.ingest.stream.oldest_ms(redis) -> int | None` (the millisecond part of the first entry's id, from `XRANGE events - + COUNT 1`).
- `backup.sh`, after a successful upload and when `BACKUP_METRICS_DIR` is set, writes `$BACKUP_METRICS_DIR/backup_<kind>.prom` atomically (temp file, then `mv`): `mieru_backup_last_success_timestamp_seconds{kind="<kind>"} <unix seconds>`. A failed run leaves the file as it was. The unit sets `BACKUP_METRICS_DIR=/var/lib/mieru/metrics`; `bootstrap.sh` creates it, owner `deploy`.
- `alloy` in `compose.prod.yaml`: networks `[edge]`, `privileged: true`, `mem_limit: 320m`, read-only mounts of `/`, `/proc`, `/sys`, `/var/lib/docker`, the Docker socket and `/var/lib/mieru/metrics`; `./ops/alloy` mounted as a directory; secret `grafana_cloud_token` from `${GRAFANA_CLOUD_TOKEN_FILE:-./secrets/grafana-cloud-token}`; env `GRAFANA_OTLP_ENDPOINT`, `GRAFANA_OTLP_INSTANCE_ID`, `MIERU_ENV` (`prod` or `rehearsal`, a label on everything).
- `ops/alloy/config.alloy`: `prometheus.exporter.unix` (collectors `cpu`, `filesystem`, `meminfo`, `loadavg`, `textfile`) and `prometheus.exporter.cadvisor` (`docker_only = true`), scraped every 30 s through a `prometheus.relabel` allowlist; `discovery.docker` + `loki.source.docker` with a `container` label; all of it into `otelcol.receiver.prometheus` / `otelcol.receiver.loki`, then one `otelcol.exporter.otlphttp` with `otelcol.auth.basic` (`client_auth`, `password_file`).
- `compose.yaml` profile `observability`: service `lgtm` (`grafana/otel-lgtm:0.43.0`), Grafana on `127.0.0.1:3001`, OTLP HTTP on `127.0.0.1:4318`. `docker compose up -d` alone doesn't start it.
- `ops/grafana/tf.sh <terraform args>` runs the pinned Terraform image over `ops/grafana/`, passing `GRAFANA_*`, `AWS_*` and `TF_VAR_*` from the environment; `ops/grafana/tf.sh check` runs `fmt -check` and `init -backend=false && validate`. State: the `s3` backend on its own R2 bucket, configured by a gitignored `backend.hcl`. Variables: `domain`, `alert_email`, `stack_name`.

## Acceptance criteria
1. With an empty stream, `/health/pipeline` answers 200 `{"status": "ok", "stream_length": 0, "oldest_age_s": 0}`; with an entry added 2 s ago by the clock, 200 with `oldest_age_s` 2. (auto: `uv run --directory apps/backend pytest tests/integration/api/test_health.py -k pipeline`)
2. With an entry whose id is 31 s old, 503 with `status` `behind`; with Redis on port 1, 503 with `status` `error` and both numbers `null`. (auto: same)
3. `/health/ready` is unchanged: its tests pass as they are. (auto: `uv run --directory apps/backend pytest tests/integration/api/test_health.py`)
4. A successful backup writes `backup_<kind>.prom` holding the metric with a time from this run; a failed upload leaves an earlier file unchanged; without `BACKUP_METRICS_DIR` nothing is written. (auto: `ops/backup/backup.test.sh`)
5. `ops/alloy/config.alloy` validates with the pinned Alloy. (auto: `docker run --rm -v "$PWD/ops/alloy:/etc/alloy:ro" grafana/alloy:v1.23.0 validate /etc/alloy/config.alloy`)
6. The Terraform is formatted and valid. (auto: `ops/grafana/tf.sh check`)
7. In the prod stack rehearsed on the Mac with the `observability` profile up, `https://localhost/health/pipeline` answers through Caddy, and Grafana at `localhost:3001` shows `node_filesystem_avail_bytes` with `env="rehearsal"` and the `api` container's log lines. (human: `ops/README.md` "Monitoring", rehearsal)
8. After `terraform apply` on the Grafana Cloud stack: three Synthetic Monitoring checks pass, the Server dashboard shows disk, host memory and each container's memory against its limit, and Loki holds the containers' logs. (human: `ops/README.md` "Monitoring")
9. The contact point's test sends an email; `docker stop api` on the server brings a failing-check email within 10 minutes, and a resolved one after `docker start api`. (human: same)
10. With the deploy drill at `--rate 50` and a few dashboard loads, each app container's peak memory is read from the Server dashboard; each app limit in `compose.prod.yaml` becomes the peak × 1.3, rounded up to 32 MB, and decision 79 records the peaks. (human: the developer's numbers in run 2)
11. The PR's CI is green, the new `monitoring` job included. (human: the PR's checks)

## Slices
1. **Pipeline health and the backup metric:** `/health/pipeline` through Caddy, and every backup marks its success for Alloy to read. Criteria 1-4. Files: the backend files and tests above, `schema.d.ts`, `Caddyfile`, `backup.sh`, `backup.test.sh`, the unit, `bootstrap.sh`; docs `observability.md`, `deployment.md` (backups), `backend-names.md`. About 250 lines.
2. **Alloy:** the container, its config, the rehearsal into `otel-lgtm`, the `monitoring` CI job's Alloy step. Criteria 5, 7. Files: `ops/alloy/`, both Compose files, `rehearsal.env`, `server.env.example`, `.gitignore`, `ci.yml`; docs `deployment.md` (containers), decision 80 (the monitoring stack), `ops/README.md` "Monitoring" (rehearsal part) and section 11, `layout.md`, `README.md`, `CLAUDE.md`. About 300 lines.
3. **Grafana as code:** contact point, policy, checks and their alerts, the server rules, the dashboard, and `tf.sh` in CI. Criteria 6, 8, 9. Files: `ops/grafana/`, `ci.yml`, `.gitignore`; `ops/README.md` "Monitoring" (Grafana Cloud part). About 400 lines.

Criterion 10 runs in run 2, on the server, with the developer's numbers; a `builder` then sets the limits.

## Tests to write
- **Slice 1:** `tests/integration/api/test_health.py::test_pipeline_*` (empty, fresh, behind, Redis down; ids set with `XADD events <ms>-0`, time frozen through `clock`): criteria 1-2. `tests/unit/core/test_health.py::test_pipeline_age_*` (the age from an id, floored at 0): criterion 1. New cases in `ops/backup/backup.test.sh`: criterion 4.
- **Slice 2:** none beyond criterion 5's command in CI: the config is declarative, and the stand proves what it sends.
- **Slice 3:** none beyond `tf.sh check` in CI; `terraform plan` against the stack is run by the developer.

## Proof of done
- `docker run --rm -v "$PWD/ops/alloy:/etc/alloy:ro" grafana/alloy:v1.23.0 validate /etc/alloy/config.alloy` exits 0.
- `ops/grafana/tf.sh check` exits 0.
- `ops/backup/backup.test.sh` ends with its passing line.

## Notes
- **Versions checked on 2026-12-15:** Alloy v1.23.0 (also `-distroless`); otel-lgtm 0.43.0 (Grafana 3000, OTLP 4317/4318, Prometheus 9090 with the remote-write receiver; login admin/admin); provider `grafana/grafana` v5.3.0; Terraform v1.17.3.
- **Alloy facts:**
  - `prometheus.exporter.unix` takes `rootfs_path`, `procfs_path`, `sysfs_path`, `set_collectors`, and a `textfile { directory }` block.
  - `prometheus.exporter.cadvisor` needs `privileged` plus mounts of `/`, `/var/run`, `/sys`, `/var/lib/docker`, `/dev/disk`. It **does not run on Docker Desktop for Mac**, so criterion 7 checks host metrics and logs only; container memory shows only on the server.
  - `loki.source.docker` reads through the Docker API, which works with the `local` log driver `bootstrap.sh` sets. Container names start with `/`: relabel `"/(.*)"`.
  - In `otelcol.auth.basic`, top-level `username`/`password` are deprecated: use `client_auth { username, password_file }`. `sys.env("X")` gives `""` when unset.
  - `otelcol.exporter.otlphttp` appends `/v1/metrics` and `/v1/logs` to `client.endpoint`. Grafana Cloud's is `https://otlp-gateway-<region>.grafana.net/otlp`; the user is the stack's numeric OTLP instance id; the token is an access policy token with `metrics:write`, `logs:write` (and `traces:write` for T29). Locally, the endpoint is `http://host.docker.internal:4318`.
  - Grafana recommends `prometheus.remote_write` + `loki.write` for infrastructure data. OTLP is chosen here for one endpoint and one credential, the path T29's traces need anyway. Since v1.14, `otelcol.receiver.prometheus` sets no start time, which is harmless for gauges.
  - `alloy validate` exists since v1.9: it checks references and arguments but builds no components.
- **Terraform facts:**
  - Provider: `url` + `auth` (a service account token of the stack), `sm_url` + `sm_access_token` (from Synthetics > Config; for EU the URL is like `https://synthetic-monitoring-api-eu-west-2.grafana.net`, copied from that page).
  - Checks: `grafana_synthetic_monitoring_check` (`frequency` in ms, `valid_status_codes = [200]`; probe ids from `data "grafana_synthetic_monitoring_probes"`, whose key names must be listed with `tf.sh console` first: pick three EU probes).
  - Check alerts: `grafana_synthetic_monitoring_check_alerts` with `ProbeFailedExecutionsTooHigh` (period 5m) and `TLSTargetCertificateCloseToExpiring` (14 days). These are Grafana-managed with label `namespace=synthetic_monitoring`.
  - Notification: `grafana_notification_policy` owns the whole tree, so keep exactly one, with the email contact point as the root.
  - Rules: `grafana_rule_group` with `data` stages (query `A` on `data "grafana_data_source"` named `grafanacloud-<stack>-prom`, threshold `C` on uid `-100`).
  - Server rules: root disk used > 70% for 10m; MemAvailable/MemTotal < 10% for 10m; `container_memory_working_set_bytes / container_spec_memory_limit_bytes > 0.9` for 10m; `time() - mieru_backup_last_success_timestamp_seconds` > 26 h (postgres) or > 8 d (clickhouse), `no_data_state = Alerting`; no `node_memory_MemTotal_bytes` for 10m (Alloy silent).
  - Free accounts email only users of their own Grafana instance, so `alert_email` is the developer's Grafana login.
- **R2 backend:** `backend "s3"` with `region = "auto"`, `endpoints = { s3 = ... }`, `skip_credentials_validation`, `skip_metadata_api_check`, `skip_region_validation`, `skip_requesting_account_id`, `skip_s3_checksum`, `use_path_style`. Keys come from `AWS_ACCESS_KEY_ID`/`AWS_SECRET_ACCESS_KEY`. Use a bucket of its own (`mieru-tfstate`) with its own token, kept on the Mac: the server's backup token must not reach the state. `use_lockfile = true` on R2 is undocumented, so the runbook tests it once (a second `plan -lock-timeout=0` while one holds the lock); if it fails, drop it, since one developer applies.
- **Risks:**
  - Alloy as root with the Docker socket is root-equivalent on the host. It is accepted for the demo and recorded as decision 80's cost; T26 reviews it.
  - `api` and `ingest-1` sit near their limits (decision 79); criterion 10 sets them.
  - On the Mac, cAdvisor errors: if Alloy won't start with a failing component, gate cAdvisor behind `MIERU_ENV != "rehearsal"`, or leave it unhealthy, whichever `alloy` allows. Write which in the runbook.
- **Decisions to add:** 80, the monitoring stack (Grafana Cloud free in the EU, fed by one Alloy container, configured with Terraform; alternatives LGTM self-hosted on the server or on a second server, Better Stack + Sentry; cost: telemetry leaves to Grafana Labs, 10k series, a privileged Alloy). 81, `/health/pipeline` beside `/health/ready` (alternative: the age inside `/health/ready`, which would fail deploys while the writer catches up).
- **Before the merge, on the server** (runbook, as T24 did): create the stack and tokens; write the token file; `install -d` the metrics folder; reinstall the backup unit; check out the branch and `docker compose up -d alloy`; `tf.sh init -backend-config=backend.hcl && tf.sh apply` from the Mac.

## Review
