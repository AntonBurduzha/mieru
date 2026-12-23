# Monitoring and alerts

Everything goes to one Grafana Cloud stack on the free tier, and every alert arrives by email.

| Signal | From | How |
|---|---|---|
| Host and container metrics, container logs | The server | The `alloy` container scrapes them every 30 s and sends them over OTLP |
| The apps' traces and metrics | `ingest-1`, `ingest-2`, `api`, `writer`, `worker` | OpenTelemetry to `alloy:4318` inside Docker; Alloy forwards them. One trace in ten is kept |
| Backup freshness | The backup timers | A file per kind in `/var/lib/mieru/metrics/`, read by Alloy |
| Real-user web vitals, JS errors | Visitors' browsers on the dashboard | Grafana Faro, to Grafana Cloud Frontend Observability |
| Uptime and certificates | Three EU probes | Synthetic Monitoring checks every 5 min |

The Grafana side (alerts, checks, dashboards, the Faro app) is Terraform in `ops/grafana/`, applied by CI. What is measured and why is in [docs/architecture/observability.md](../../docs/architecture/observability.md).

## Set up Grafana Cloud

Once:

1. Sign up for Grafana Cloud's free tier at grafana.com and create a stack in an EU region. Its name, `<stack>`, is the part before `.grafana.net` in its URL.
2. In the stack, the OpenTelemetry tile, Configure. Copy the OTLP endpoint and the instance id, and generate an access policy token with `metrics:write`, `logs:write` and `traces:write`.
3. Paste them into the store's `/server` folder ([secrets.md](secrets.md)):

   | Name | Value |
   |---|---|
   | `GRAFANA_OTLP_ENDPOINT` | `https://otlp-gateway-<region>.grafana.net/otlp` |
   | `GRAFANA_OTLP_INSTANCE_ID` | The instance id |
   | `GRAFANA_CLOUD_TOKEN` | The token |

The next deploy writes the first two into `.env` and the token into `secrets/grafana-cloud-token` on the server, and brings `alloy` up. A new token reaches Alloy with no restart. To apply a changed value without a new commit, run the Deploy workflow with `main`'s sha ([deploy.md](deploy.md#deploy-a-commit-by-hand)).

Check on the server that Alloy sends:

```bash
docker compose -f compose.prod.yaml logs --since 2m alloy | grep -c 'level=error'   # 0
```

And in the stack's Explore, within a minute: `node_memory_MemTotal_bytes{env="prod"}` has a series.

Alerts email only the stack's own users, so they go to your Grafana login. The free tier holds 10k active series (Mieru uses a few hundred), 100k Synthetic Monitoring checks a month and 50k Frontend Observability sessions a month.

## Alerts

All in the folder `Mieru`, on `env="prod"`. An alert emails when it fires, again every 4 h while it fires, and when it resolves.

**Server**

| Alert | Fires when | Look first |
|---|---|---|
| Disk over 70% | `/` is over 70% full for 10 min | `df -h /`, `docker system df` |
| Host memory under 10% | Available memory under 10% for 10 min | `docker stats --no-stream` |
| Container near its memory limit | A container over 90% of its `mem_limit` for 10 min | The Server dashboard's memory panels; [re-measure the limits](#re-measure-the-memory-limits) |
| Postgres backup stale, ClickHouse backup stale | No success in 26 h (Postgres) or 8 days (ClickHouse) | `journalctl -u mieru-backup@postgres -n 20` ([backups.md](backups.md#check-the-backups)) |
| Alloy silent | No host metric for 10 min | Is the server up? `docker compose -f compose.prod.yaml logs --since 10m alloy` |

**Pipeline** (from the apps' metrics; no data counts as OK)

| Alert | Fires when | Look first |
|---|---|---|
| Ingest p99 over 100 ms | `/api/event`'s p99 above 100 ms for 5 min | The Pipeline dashboard; Redis and the host's CPU |
| Drops over 1% of accepted | Drops other than bots over 1% of accepted events for 10 min | The Pipeline dashboard's drops by reason |
| Writer failing | Failed writer cycles in two sends in a row | `docker compose -f compose.prod.yaml logs --since 10m writer` |
| Stats p95 over 1 s | One query kind's p95 above 1 s for 10 min | The Pipeline dashboard's stats panel; ClickHouse's memory |
| Worker job failed | Any job failure in the last hour | `docker compose -f compose.prod.yaml logs --since 1h worker` |

**Web** (from Faro; a vitals alert needs at least 20 measurements in its 24 h window, so one slow session doesn't fire it)

| Alert | Fires when |
|---|---|
| Web exceptions | More than 5 JS errors in 15 min |
| Web LCP p75 over 2 s, INP p75 over 100 ms, CLS p75 over 0.05 | The last 24 h's p75 above the budget of [frontend.md](../../docs/frontend.md), for 30 min |
| Web no Faro measurement | No measurement from the dashboard in 7 days: no visits, or Faro is broken ([troubleshooting.md](troubleshooting.md#monitoring)) |

**Uptime checks**, each from three EU probes every 5 min, alerting on more than one failed run in 15 min:

| Check | URL |
|---|---|
| `mieru-dashboard` | `https://<domain>/` |
| `mieru-ingest` | `https://in.<domain>/health` |
| `mieru-pipeline` | `https://<domain>/health/pipeline`: 503 when the writer falls behind |

Both domains also alert when their certificate has under 14 days left.

## Dashboards

In Grafana, Dashboards, Mieru:

- **Server**: root disk, host memory, each container's memory against its limit and its peak, the time since each backup, the containers' logs.
- **Pipeline**: ingest requests by route and status, latency percentiles, events accepted and dropped by reason, the stream's length and age, the writer's batches and failures, stats latency by kind, the cache hit ratio, job failures, the apps' logs.

Logs in Explore, the `grafanacloud-<stack>-logs` source: `{service_name="api"}` selects one service, `{deployment_environment="prod"}` all of them. App lines are JSON: `{service_name="api"} | json | event="request_finished"`. A line written inside a request carries `trace_id`; paste it into Tempo's search (most traces aren't kept, at one in ten).

To change a dashboard: edit it in Grafana, export it (Share, Export, without "Export for sharing externally"), and replace `ops/grafana/dashboards/<name>.json` with the export, keeping its `uid` and no `id`. An edit made only in Grafana is undone by the next apply.

## Grafana as code

`ops/grafana/` holds the stack's config in Terraform. A pull request that changes it runs a plan; its merge runs the apply, after your approval.

| File | What it makes |
|---|---|
| `alerting.tf` | The email contact point, the notification policy, the folder `Mieru` and its alert groups |
| `synthetic.tf` | The three uptime checks and their certificate alerts |
| `dashboards.tf`, `dashboards/*.json` | The Server and Pipeline dashboards |
| `frontend.tf` | The Frontend Observability app `mieru-web` that Faro sends to |
| `versions.tf`, `variables.tf` | Terraform and the provider's versions, the state in R2, the variables |

### Set up, once

1. **The values**, in the Infisical project `mieru-grafana` ([secrets.md](secrets.md#what-the-store-holds)), each pasted from the page that shows it:
   - `GRAFANA_URL` (`https://<stack>.grafana.net`) and `GRAFANA_AUTH`: Administration, Users and access, Service accounts, Add (role Admin), then Add service account token, no expiry.
   - `GRAFANA_SM_URL` and `GRAFANA_SM_ACCESS_TOKEN`: Testing & synthetics, Synthetics, Config. Add `https://` in front of the API host the page shows.
   - `GRAFANA_CLOUD_ACCESS_POLICY_TOKEN`: grafana.com, My Account, Security, Access Policies, Create: realm the stack, scopes `stacks:read` and `frontend-observability:read`, `write`, `delete`; then Add token, no expiry.
   - `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY`, `AWS_ENDPOINT_URL_S3`: an R2 bucket `mieru-tfstate` and a token with "Object Read & Write" on it only, as in [backups.md](backups.md#set-up-the-r2-bucket). Never the backups' token: one token per bucket.
   - `TF_VAR_domain` (`<domain>`), `TF_VAR_alert_email` (your Grafana login), `TF_VAR_stack_name` (`<stack>`).
2. **The GitHub `grafana` environment**, which holds the apply until you approve it. Settings, Environments, New environment `grafana`: required reviewers yourself ("Prevent self-review" off), deployment branches "Selected branches and tags" with the rule `main`, no secrets, no variables. Check:

   ```bash
   gh api repos/AntonBurduzha/mieru/environments/grafana --jq '.protection_rules | map(.type)'   # ["required_reviewers","branch_policy"]
   ```

3. **Before the first apply**, in the shell of `ops/secrets.sh grafana`:
   - Alloy sends from the server (above), and each backup has run once ([backups.md](backups.md#check-the-backups)). Otherwise the stale-backup alerts fire on the first evaluation.
   - The probes in `synthetic.tf` (`Frankfurt`, `London`, `Paris`) exist. List them, and change `probe_names` if one is missing:

     ```bash
     echo 'sort(keys(data.grafana_synthetic_monitoring_probes.main.probes))' | ops/grafana/tf.sh console -plan
     ```

### Plan and apply

In CI, nothing typed:

- A pull request that changes `ops/grafana/` runs `Grafana / plan`. The run's Summary shows its `Plan:` or `No changes` line, and the job's log the whole plan with every secret masked.
- The merge runs `Grafana / apply`, which waits for you: Actions, the run, Review deployments, `grafana`, Approve and deploy. It plans again and applies that plan.
- One apply runs at a time. The state has no lock (R2 doesn't keep Terraform's lock file), so don't apply from the Mac while a Grafana run is in progress.

A plan should list only your change: `+` creates, `~` changes in place, `-/+` replaces, `-` destroys. Anything else was changed by hand in Grafana, and the apply sets it back.

From the Mac, with the values in the environment only:

```bash
ops/secrets.sh grafana -- ops/grafana/tf.sh plan
ops/secrets.sh grafana -- ops/grafana/tf.sh apply     # only when CI can't; shows the plan, then asks
ops/grafana/tf.sh check                               # CI's check: fmt, init without a backend, validate; no secrets needed
```

`tf.sh` runs the pinned Terraform image over `ops/grafana/` and passes it only the `GRAFANA_*`, `AWS_*` and `TF_VAR_*` variables.

### If the Faro collector URL changes

A recreated `mieru-web` app gets a new collector URL. The apply prints it, and `ops/secrets.sh grafana -- ops/grafana/tf.sh output faro_collector_url` prints it again. One commit puts it in three places: `FARO_COLLECTOR_URL` in `apps/web/src/shared/lib/faro.ts`, its host in the CSP's `connect-src` in `ops/caddy/Caddyfile`, and in [frontend.md, "Rendering and deploy"](../../docs/frontend.md). With a wrong host the browser blocks Faro and the app works as before.

### Due: the contact point resource

`alerting.tf` uses `grafana_contact_point`, deprecated in the provider (`tf.sh check` warns `Deprecated Resource`). Its replacement needs Grafana 13.4 on the stack; switch before Grafana 14 removes the old API. Check the version with `curl -s "$GRAFANA_URL/api/health"` in the shell of `ops/secrets.sh grafana`. From 13.4 on, replace the `grafana_contact_point` `"email"` resource with

```hcl
resource "grafana_apps_notifications_receiver_v1beta1" "email" {
  metadata {
    uid = "mieru-email"
  }
  spec {
    title = "Mieru email"
    email_v1 {
      uid       = "mieru-email-1"
      addresses = [var.alert_email]
    }
  }
}
```

and in `grafana_notification_policy` `"root"` set `contact_point = grafana_apps_notifications_receiver_v1beta1.email.spec.title`. The plan then replaces the contact point and changes the policy.

## Test the alert path

After the first apply, and after a change to the contact point or policy:

1. A test email. Terraform's `Mieru email` is read-only in Grafana, so copy its address from Alerting, Contact points, View. Then + Create contact point, Integration Email, the same address, Test, Send test notification, and Cancel without saving. The email arrives within a minute.
2. A real alert. On the server, `docker compose -f compose.prod.yaml stop api`. The dashboard's API is down; ingest and the writer go on, so no event is lost. Within 10 min an email whose subject starts with `[FIRING` names `ProbeFailedExecutionsTooHigh` for `mieru-pipeline`.
3. `docker compose -f compose.prod.yaml up -d --wait api`. A `[RESOLVED]` email follows within about 20 min.

## Re-measure the memory limits

Each app container's `mem_limit` in `compose.prod.yaml` is its peak under traffic × 1.3. Re-measure after a change that may use more memory:

1. Run the deploy drill at its highest rate: `MIERU_HOST=<ip> MIERU_DOMAIN=<domain> ops/drills/deploy-under-traffic.sh --rate 50` ([deploy.md](deploy.md#the-deploy-drill)).
2. While it runs and for a few minutes after, load the dashboard of a site with data a few times: today, 30 days, 12 months.
3. In the Server dashboard, set the time range from just before the drill to now. The "Container memory" legend's `Max` column is each container's peak.
4. The new limit, in MiB, rounded up to a multiple of 32:

   ```bash
   python3 -c 'import math, sys; print(math.ceil(float(sys.argv[1]) * 1.3 / 32) * 32)' <peak in MiB>
   ```

## Rehearse it on the Mac

The rehearsed prod stack (the root [README](../../README.md), "Production stack, rehearsed locally") sends to a local `grafana/otel-lgtm` container: Grafana, Prometheus, Loki, Tempo and an OTLP receiver in one. On the Mac:

```bash
docker compose --profile observability up -d lgtm   # Grafana on http://localhost:3001 (admin/admin)
mkdir -p .rehearsal/metrics
printf 'mieru_backup_last_success_timestamp_seconds{kind="postgres"} %s\n' "$(date +%s)" > .rehearsal/metrics/backup_postgres.prom
prod() { docker compose -f compose.prod.yaml --env-file ops/rehearsal.env "$@"; }
OTEL_TRACES_SAMPLER_RATIO=1 prod up -d --wait       # every trace kept
curl -sk https://localhost/health/pipeline          # {"status":"ok","stream_length":0,"oldest_age_s":0}
prod logs --since 2m alloy | grep -c 'level=error'  # 0
```

Send an event to a site of the stack ([sites.md](sites.md)) and load its dashboard. A minute later, in Grafana at `localhost:3001`, Explore:

- Prometheus: `container_memory_working_set_bytes{env="rehearsal"}` has a series per container; `count by (__name__) ({__name__=~"mieru_.+", env="rehearsal"})` lists the app metrics below.
- Loki: `{service_name="api"}` shows the api's JSON lines.
- Tempo: `{resource.service.name="ingest"}` has a `POST /api/event` trace.

To try the dashboards: Dashboards, New, Import, paste a file from `ops/grafana/dashboards/`, then Environment `rehearsal`. `docker compose rm -sf lgtm` stops it and deletes what it received; `prod down` stops the stack.

After a change to `ops/alloy/`, validate it (as CI does), then restart Alloy in the rehearsal and read its log: the validator builds no component, so some errors show only at run time.

```bash
docker run --rm -v "$PWD/ops/alloy:/etc/alloy:ro" grafana/alloy:v1.23.0 validate /etc/alloy/config.alloy
prod restart alloy && prod logs --since 1m alloy
```

## Reference

**Host and container metrics** (each with `env`, `job`, `instance`):

| Metric | Extra labels |
|---|---|
| `node_cpu_seconds_total`, `node_load1`, `node_load5`, `node_load15` | `cpu`, `mode` |
| `node_memory_MemTotal_bytes`, `node_memory_MemAvailable_bytes`, `node_memory_SwapTotal_bytes`, `node_memory_SwapFree_bytes` | |
| `node_filesystem_avail_bytes`, `node_filesystem_size_bytes` | `mountpoint`, `device`, `fstype` |
| `mieru_backup_last_success_timestamp_seconds` | `kind` |
| `container_memory_working_set_bytes`, `container_spec_memory_limit_bytes`, `container_cpu_usage_seconds_total` | `container` (the Compose service), `name` |

**App metrics** (`job` is the service, `instance` the container):

| Metric | Extra labels |
|---|---|
| `mieru_ingest_requests_total`, `mieru_ingest_duration_seconds_bucket` | `http_route`, `http_response_status_code` (the counter only) |
| `mieru_ingest_dropped_total`, `mieru_ingest_accepted_total` | `reason` (dropped only) |
| `mieru_stream_length`, `mieru_stream_oldest_age_seconds` | |
| `mieru_writer_batch_size_bucket`, `mieru_writer_insert_duration_seconds_bucket`, `mieru_writer_insert_failures_total` | |
| `mieru_stats_query_duration_seconds_bucket`, `mieru_stats_cache_total` | `kind` / `result` |
| `mieru_worker_job_failures_total` | `task` |

Only these names leave the server. Spans and log lines never hold an IP, a user agent, a referrer, a query string or a request body, and Postgres's `DETAIL:` and `CONTEXT:` lines, which can hold row values, stay on the server.
