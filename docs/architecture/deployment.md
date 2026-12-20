# Deployment on one VPS

> Part of the [system design](README.md).

Everything runs as one Docker Compose project on a single Linux server in the EU. The first draft of this design used Railway; [decision 17](decisions.md) explains the switch.

**The server**

| | |
|---|---|
| **Size** | 2 shared vCPU, 4 GB RAM, 40 GB local SSD, x86, Ubuntu 26.04 LTS ([decision 79](decisions.md)) |
| **Ordered** | Hetzner CX23, on 2026-12-12. It replaced the CPX32 (4 vCPU, 8 GB, 30.49 EUR/month) ordered in T03 as a stopgap while CX33 couldn't be ordered: the stack used about 1.1 GiB of its 8 GB. x86 only: the `mieru-app` image is built for `linux/amd64` |
| **Why Hetzner** | EU company and data centres, hourly billing (useful for load tests), and a firewall outside the server |

Nothing in this design is specific to Hetzner: any EU x86 server of this size under 15 EUR/month will do.

**Containers**

| Container | Image | Networks | Open to the internet | Restarted by a deploy |
|---|---|---|---|---|
| `caddy` | caddy (official) | edge | ports 80, 443 (TCP) | Recreated only when its service in `compose.prod.yaml` changed (`up -d --no-deps`, before the migrations); a changed Caddyfile is reloaded (`caddy reload`), not restarted |
| `web` | No container. Static files from the `mieru-web` image, installed into `/opt/mieru/web` by a one-off container at each deploy and served by `caddy` ([frontend.md](../frontend.md) section 3, [decision 73](decisions.md)) | - | via Caddy | Files switched atomically |
| `ingest-1`, `ingest-2` | mieru-app | edge, internal | no | Yes, one at a time |
| `api` | mieru-app | edge, internal | no | Yes |
| `writer`, `worker` | mieru-app | internal | no | Yes |
| `postgres`, `redis` | official images | internal | no | Never: started when missing (`up -d --no-recreate`), so a fresh server's first deploy creates them. A changed definition only prints `deploy: warning: <svc>'s definition changed`, and is applied by hand (`ops/README.md` section 11, [decision 85](decisions.md)) |
| `clickhouse` | official image | internal | no | Recreated when its service or a file in `ops/clickhouse/` changed: its `mieru.config` label holds that folder's tree hash ([decision 85](decisions.md)) |
| `alloy` | grafana/alloy, privileged, as root | edge (it sends out to Grafana Cloud), internal (the apps send to it) | no | Recreated when its service or a file in `ops/alloy/` changed, as `clickhouse` ([decision 85](decisions.md)). Host metrics, each container's memory and CPU (cAdvisor), the backups' last-success files, and every container's log but its own, over OTLP to Grafana Cloud ([decision 80](decisions.md)). Since T29 it also receives the apps' traces and `mieru.*` metrics on `alloy:4318`, OTLP over HTTP, published on no host port, and forwards them the same way ([decision 82](decisions.md)) |

**Routing (Caddy)**

| Request | Goes to |
|---|---|
| `in.mieru.example/*` | `ingest-1` and `ingest-2`, round robin. A replica that fails its health check leaves the rotation, and a request that can't connect is retried on the other. That includes `/js/p.js`, the tracking script, which ingest serves from memory ([decision 44](decisions.md)) |
| `mieru.example/api/*` | `api` |
| `mieru.example/*` | the web app's static files; unknown paths get `index.html` |
| any other host name | the connection is closed |

**How Caddy is set up**

One `Caddyfile` in `ops/caddy/` describes both sites.

- **TLS.** Caddy gets Let's Encrypt certificates itself, using the HTTP challenge on port 80, and renews them in the background. The certificates live in the `caddy-data` volume. There is no certbot, no renewal timer and no reload. On the Mac, the domain is `localhost`, and Caddy signs certificates with its own local authority instead.
- **Health and retries.** Active checks: Caddy asks each replica's `/health` every 2 seconds and takes a failing one out of the rotation. Passive checks: a failed request marks the replica down for a few seconds. When a connection fails, Caddy picks another replica and tries again for up to 5 seconds. A failed connection means the request was never sent, so this is safe even for a `POST`. Other failures are retried only for `GET`. Idle connections to the apps are closed after 4 seconds, before uvicorn's own 5-second limit, so Caddy never sends a request on a connection the app is closing.
- **Container addresses.** The upstreams are Compose service names. Caddy looks the name up in Docker's DNS on every new connection. A stopped container's name doesn't resolve, so the connection fails at once and is retried. A recreated container is found at its new address, with no reload. Adding replicas past fixed names would use `dynamic a` on a shared network alias, which gives up the active checks ([decision 24](decisions.md)).
- **Client IP.** Caddy sets `X-Real-IP` to the address of the TCP peer and removes `X-Forwarded-For` and `Forwarded` before proxying, so nothing the client sends gets through. `ingest` reads only `X-Real-IP`, and only from the proxy.
- **Privacy in logs.** The ingest site has no access log. The dashboard's access log and every other Caddy log line (errors, health checks, TLS) go through a filter that deletes the client address, the port, all request headers and the query string. The log level stays at `INFO`: at `DEBUG`, failed TLS handshakes print the client's address in the message text. Alloy sends every container's Docker log to Grafana Cloud but its own. Postgres prints row values in an error's `DETAIL:` line (`Key (domain)=(...) already exists` when a domain is taken, an email when two registrations race) and COPY's data in a `CONTEXT:` line, so Alloy drops those two kinds of Postgres line; they stay in `docker logs` on the server. Its `ERROR:` and `STATEMENT:` lines go, since the app's statements carry `$1` placeholders, not values. Redis logs no key or value. ClickHouse logs to files inside its container, not to Docker, so none of its lines, which hold query texts, leave ([decision 80](decisions.md)).
- **Headers.** HSTS, `X-Content-Type-Options`, `Referrer-Policy`, `Permissions-Policy`, and the CSP from [frontend.md](../frontend.md) on the dashboard. `Access-Control-Allow-Origin: *` on ingest only. The `Server` and `Via` headers are removed.
- **HTTP/3 off.** Caddy speaks HTTP/1.1 and HTTP/2 only. That keeps the firewall at TCP 80 and 443, and HTTP/3 adds nothing measurable for one small request per page view.
- **The web app's files.** `caddy` mounts `/opt/mieru/web` read-only at `/srv/web`. On the dashboard host, `/assets/*` comes from the shared `assets/` folder, and everything else from `current/`, with `index.html` for any path that isn't a file. `file_server` sends the `.gz` copy beside a file when the client accepts gzip, with `Vary: Accept-Encoding`. The cache headers are in [frontend.md](../frontend.md) section 3; an asset gets its year-long `immutable` only when the file exists, so a 404 is never cached.
- **Health checks from outside.** On the dashboard host, `/health`, `/health/ready` and `/health/pipeline` also go to `api`, so an uptime check and the deploy can reach them at `https://mieru.example/health/ready`, and the stream's check at `https://mieru.example/health/pipeline` ([decision 81](decisions.md)).

**Network and access**

- Databases sit on the `internal` Compose network and have no published ports.
- The provider's firewall, outside the server, allows only 22, 80 and 443. This matters because Docker writes its own packet-filter rules and bypasses a host firewall such as `ufw` for published ports.
- SSH with keys only; no root login, no passwords.
- Cloudflare hosts DNS in DNS-only mode ([decision 21](decisions.md)).
- DNS has A records only, no AAAA ([decision 30](decisions.md)).
- Server layout: one `deploy` user with an SSH key, the `docker` group and passwordless sudo ([decision 32](decisions.md)). The repository is checked out at `/srv/mieru`, and the stack's variables live in `/srv/mieru/.env`, mode 600 ([decision 33](decisions.md)). `ops/bootstrap.sh` prepares a fresh server; `ops/README.md` is the runbook.
- **ClickHouse users.** `mieru` writes: the writer, the migrations and the seed tool. The api reads as `mieru_reader`, a read-only user with query limits, defined in `ops/clickhouse/users.xml` and mounted into `users.d/` ([decision 65](decisions.md)). Each password is in the server's `.env`: `CLICKHOUSE_PASSWORD` and `CLICKHOUSE_READER_PASSWORD`.
- **Secrets** live in Infisical's EU cloud, environment `prod`, one project per trust boundary: `mieru-prod` (folders `/server`, `/deploy`, `/restore`) and `mieru-grafana` (Terraform's names) ([decision 83](decisions.md)). Nobody types one; `ops/secrets.sh` fills and reads the store from the Mac (`ops/README.md` section 19).
- On the server they live in `.env` and `secrets/grafana-cloud-token`, readable only by the deploy user, never in the repository. Each CI deploy writes both from the store's `/server`, sent on the deploy's stdin, through `ops/server-env.sh` ([decision 84](decisions.md)).
- **CI holds no secret.** The deploy job reads `/deploy` (the SSH deploy key) and `/server` by OIDC, as a machine identity whose subject is the `production` environment, which only `main` can use. `grafana.yml` reads `mieru-grafana` the same way: as the plan identity on a pull request, and as the apply identity in the `grafana` environment, which the developer approves ([decision 86](decisions.md)). The server needs no registry token: the image on GHCR is public, and CI pushes it with the job's own `GITHUB_TOKEN`.

**Deploy pipeline**

```mermaid
flowchart LR
    P["push to main"] --> CI["GitHub Actions<br/>ruff, mypy, pytest,<br/>vitest, script size check"]
    CI --> IMG["build images,<br/>push to registry"]
    IMG --> SSH["secrets from Infisical,<br/>SSH to the server,<br/>pull images"]
    SSH --> MIG["write .env from stdin,<br/>bring up the databases,<br/>run migrations"]
    MIG --> ROLL["restart app containers<br/>one at a time,<br/>wait for healthy"]
```

- **Who triggers it.** CI's `deploy` job runs after `publish` and `ops` (the tests of `deploy.sh`, `server-env.sh` and `secrets.sh`) on every push to `main`. It calls `.github/workflows/deploy.yml`, which can also be run by hand with any commit on `main` ([decision 35](decisions.md)). CI on `main` runs one at a time, so deploys happen in merge order.
- **Where CI's secrets come from.** The deploy job asks GitHub for an OIDC token (`id-token: write`, its only permission) and `Infisical/secrets-action` trades it twice: `/deploy`'s key into the job's environment, masked in the log, and `/server` into a file the SSH step pipes to the deploy's stdin and removes ([decision 83](decisions.md)).
- **What the CI key can do.** It connects as `deploy`, and its line in `authorized_keys` forces `ops/deploy.sh` with `restrict`. The client's command is only the commit sha, and the script refuses anything but a full sha on `main` ([decision 34](decisions.md)). Its stdin is the store's `/server` folder as `NAME='value'` lines, which only stage 2 under the forced command reads ([decision 84](decisions.md)). `ops/secrets.sh deploy-key` makes a new key, stores it in `/deploy` and replaces the server's line.
- **`ops/deploy.sh`.** Stage 1 takes a lock, checks the commit, pulls its image with `docker pull` (Compose would need `.env`, which a fresh server doesn't have yet) and detaches the checkout at it; a failure there changes nothing. Then it `exec`s the target commit's own copy for stage 2, so a commit that changes the deploy steps is deployed by those steps. Stage 2 first writes `.env`: under the forced command it pipes stdin into `ops/server-env.sh`, and an empty or refused stream stops the deploy before anything changes; a deploy by hand keeps `.env`. Next it brings what runs no app image to the commit: it starts `postgres` and `redis` when missing and never recreates them, warns when their definition changed, sets the two config lines in `.env`, brings `clickhouse`, `alloy` and `caddy` up (Compose recreates the ones that changed), and installs the backup units unlike the installed ones, so a fresh server comes up from one deploy ([decision 85](decisions.md)). Then it runs the migrations, sets `MIERU_TAG` in `.env`, restarts the app containers one at a time, installs the web app's files, reloads Caddy's config, and removes the local images of every other commit. For a commit that has `apps/web/Dockerfile` (T28 on), stage 1 also checks that `/opt/mieru/web` is writable and pulls `mieru-web:<sha>`, and stage 2 does both again before migrating, since stage 1 may be the older copy of a pre-T28 checkout. An older commit skips both, so a rollback past T28 still works.
- **Restart order:** `writer`, `worker`, `ingest-1`, `ingest-2`, `api`. The stream's reader is new before any new ingest writes to it ([decision 46](decisions.md)). `writer` and `worker` have no port and no healthcheck, so the script counts one as ready when its new container has logged `startup_complete`, within 30 seconds.
- **No lost events during a deploy.** The script restarts `ingest-1`, waits until its `/health/ready` answers, waits 10 more seconds (longer than Caddy's `fail_duration` plus one health check interval, so Caddy routes to it again), then restarts `ingest-2`. While one replica is down, Caddy's health checks take it out of the rotation and any request that fails to connect is retried on the other. `api` has one replica, so the dashboard is unavailable for a few seconds while it restarts. The deploy drill (`ops/drills/deploy-under-traffic.sh`, T15, [decision 56](decisions.md)) measures this. It sends page views through `in.<domain>` while `deploy.sh` runs, then checks that each one got `202` and is stored exactly once. On the server, a redeploy under 20 events a second sent 904 events, 745 of them during the 42 s deploy, and every one got `202` and is stored exactly once. A request in flight on a stopping replica isn't covered by the retries: Caddy retries a `POST` only when the connection failed. One run at about 20 events a second can miss that race (`ops/README.md` section 15).
- **Clean shutdown.** On SIGTERM `ingest` finishes in-flight requests and `writer` finishes and acknowledges its current batch. The writer's `stop_grace_period` is 45 seconds, longer than one insert can take (the ClickHouse client's 30-second timeout). The worker's is 15 seconds, longer than one rotation's 10-second timeout. A SIGKILL after that loses nothing: the writer's batch stays pending and is stored once on the next start, and a rotation cut short only rolls back.
- **Failed migration** stops the deploy before any container restarts. Schema changes follow expand, migrate, contract so old and new code can overlap. One failure is let through: when the database is at a revision the image doesn't know (`Can't locate revision`, a rollback past a migration), the script logs `Postgres is ahead of this image (a rollback): migrations skipped` and goes on, since the older code runs on the expanded schema ([decision 57](decisions.md)). That holds for rollbacks to T16 or later; an older `deploy.sh` still stops there.
- **A failed deploy stops** where it failed and doesn't roll back by itself: the services it hadn't reached keep the old version ([decision 36](decisions.md)).
- **Rollback** is a deploy of an earlier commit on `main`, with the same script: the checkout, the config and the images (tagged with the commit) go back together.
- **Old images.** Every image is tagged with its commit's full sha, so a tag names exactly the code it holds. Each deploy pulls a new tag of `mieru-app` and `mieru-web`, and its last step removes every other local tag of the two, then the layers no tag names. A rollback pulls its image from GHCR again, so no old tag is kept for it. A removal that fails only warns: the deploy is done by then ([decision 79](decisions.md)).
- **The web install** runs after `api`, so the new release's `index.html` goes live only once the api it calls runs the same commit. The one-off container has no network, a read-only root and `deploy`'s uid. It adds the new hashed assets without overwriting any, copies the rest into `releases/<sha>/`, renames a new `current` link over the old one, and prunes assets and releases older than 30 days, except the ones it just shipped and the release `current` names ([decision 74](decisions.md)).
- **`postgres` and `redis` are never recreated** by a deploy: a recreate drops every connection, and a new definition (a major version, a volume) can need steps of its own. A change to their service is applied by hand (`ops/README.md` section 11); the deploy only warns.

**Backups and restore**

| What | How | Kept | Off the server |
|---|---|---|---|
| Postgres | `pg_dump -Fc` every night at 02:30 UTC to Cloudflare R2 | 30 days | Yes |
| ClickHouse | `BACKUP DATABASE` every Sunday at 03:00 UTC to R2 | 28 days | Yes |
| Server setup | Bootstrap script and Compose file in the repo | git history | Yes |
| Whole disk | None: the provider's backups are off ([decision 77](decisions.md)) | | |

Losing the server loses at most a day of accounts and a week of analytics. Redis isn't backed up: its stream only holds events on their way to ClickHouse. R2's free tier covers 10 GB.

- **How a backup runs.** Two systemd timers, installed by `ops/bootstrap.sh`, start `mieru-backup@postgres` and `mieru-backup@clickhouse`. Each runs `ops/backup/backup.sh <kind>` as `deploy` in `/srv/mieru`, with the server's `.env` as its environment, and logs to journald. `Persistent=true` starts a run missed while the server was off at the next boot. Everything runs in containers: `pg_dump` in `postgres`, `clickhouse-client` in `clickhouse`, and rclone from its official image, pinned to a version, with `docker run --rm`.
- **Encrypted before it leaves.** rclone's `crypt` layer over the R2 remote encrypts each file's content with `BACKUP_PASSPHRASE`. File and folder names stay clear, so the backups can be listed by stamp. The R2 keys and the passphrase enter rclone's container as `-e NAME` with no value, and the passphrase is turned into rclone's obscured form inside it from stdin, so no secret reaches an argv, a file or the log. The R2 token is scoped to the one bucket, hence `no_check_bucket`.
- **Layout in the bucket.** `<stamp>` is the run's UTC time, `YYYYMMDDTHHMMSSZ`: `postgres/<stamp>.dump`, `clickhouse/<stamp>/` (the files of the backup), and a manifest `<kind>/<stamp>.counts` for each, with one `<table>\t<rows>` line per table, sorted by table.
- **Postgres.** The dump streams from `pg_dump` into `rclone rcat` with no file on the server. It is then read back from R2, and `pg_restore --data-only` counts its COPY rows per table for the manifest.
- **ClickHouse.** `BACKUP DATABASE mieru TO Disk('backups', 'clickhouse/<stamp>/')` writes to the local disk `backups` (`ops/clickhouse/backups.xml`), the volume `clickhouse-backups` at `/backups`. It is a full copy on the server's disk before the upload, so the backup needs free space about the size of the database. A temporary read-only database over the backup (`ENGINE = Backup`) gives the counts of the MergeTree tables; a materialized view has no rows of its own. A merging engine (`sessions` is an `AggregatingMergeTree`) is counted with `FINAL`, so the count doesn't depend on when the background merges ran. Then rclone uploads the folder from the volume, mounted read-only, and the local copy is deleted.
- **Complete or not at all.** The manifest is written last, so a backup without one is incomplete. A failed step exits 1, removes the run's partial objects (and the local copy) and prunes nothing. The last line of a success is `backup: <kind> <stamp> uploaded: <n> tables, <rows> rows, <bytes> bytes; pruned <k>`.
- **The last-success metric.** When `BACKUP_METRICS_DIR` is set (the unit sets `/var/lib/mieru/metrics`, which `ops/bootstrap.sh` creates, owner `deploy`), a complete upload writes `backup_<kind>.prom` there: `mieru_backup_last_success_timestamp_seconds{kind="<kind>"} <unix seconds>`. It goes to a temp file in the same folder, whose name doesn't end in `.prom`, then `mv` replaces the old file, so Alloy's textfile collector never reads half of one. A failed run leaves the file as it was, so its age is the time since the last good backup, and an alert watches it (T25). Without the variable nothing is written.
- **Retention.** After a successful upload, the backups of that kind whose stamp is older than the retention are deleted, whole, with or without a manifest. The stamp in the name decides, not the objects' times, so the newest backup always survives.
- **Restore.** `ops/backup/restore.sh` takes a stamp of each kind, or `latest`: the newest stamp that has a manifest, so an incomplete backup is never chosen. It reads both manifests first, which proves the stamps are complete and the passphrase decrypts them. It writes only into empty databases: when Postgres has a table or ClickHouse's `mieru` has one, it refuses, exits 1 and changes nothing. The empty `mieru` database the ClickHouse image creates stays: `RESTORE DATABASE` accepts a database that exists and creates the tables in it. Then the ClickHouse backup is downloaded into `/backups`, so a broken remote or a wrong passphrase fails before any database is written. The dump streams from R2 into `pg_restore --no-owner --exit-on-error --single-transaction`, so a failure leaves Postgres empty. `RESTORE DATABASE mieru FROM Disk('backups', 'clickhouse/<stamp>/')` attaches the backup's parts, so a materialized view doesn't fill its table a second time. The download is then deleted. The last line is the `restore-check.sh` command for the two stamps.
- **The restore check.** `ops/backup/restore-check.sh --postgres <stamp> --clickhouse <stamp>` prints each backup's age, then a line per manifest line: the table, the rows the manifest expects, the rows the database holds, and `ok` or `MISMATCH`. ClickHouse is counted as the backup counted it (MergeTree tables, `FINAL` for a merging engine). Its last line is `PASS: <n> tables match` (exit 0) or `FAIL: <kind>/<table>, ...` (exit 1); exit 2 when it couldn't run.
- **The test.** `ops/backup/backup.test.sh` runs `postgres` and `clickhouse` from `compose.prod.yaml` in a Compose project of its own, with a local folder (`BACKUP_REMOTE`) in R2's place under the same crypt layer. It checks the uploads, the counts, the encryption, the retention, a failed upload and the last-success metric; then, on fresh volumes, the restore of the latest backups, the restore check, the refusal on databases that have tables, a deleted row and a wrong passphrase. CI runs it in the job `backup`.

Before launch, one restore drill: last night's backups restored on the Mac into empty volumes of the Compose project `mieru-restore`, and every table's row count checked against its manifest. Target: under an hour. Recovery on a new server (bootstrap script, restore, switch DNS) is written in the runbook but not run ([decision 78](decisions.md)).

**Keeping the server healthy:** automatic security updates; container logs capped by Docker's `local` driver at 5 files of 10 MB per container (`/etc/docker/daemon.json`, `ops/bootstrap.sh`); a memory limit per container; 2 GB of swap for a rare peak; the images of old commits pruned at each deploy; containers set to start on boot; an email when the root disk passes 70%, host memory runs low or a container nears its limit ([observability.md](observability.md)).

**Local development:** the same Compose file with a dev override. Postgres, Redis and ClickHouse run in Docker; the Python services and the web app run natively with reload. Since T18, CI starts ClickHouse from the same `compose.yaml`: a GitHub service container starts before the checkout, so it can't mount `users.xml`.

**What this gives up compared with a platform like Railway:** a preview environment per pull request, managed TLS and deploys, and any protection against the server itself failing.

**MVP stack:** Caddy (which also serves the web app's files and renews its own certificates), two ingest replicas, api, writer, worker, Postgres, Redis and ClickHouse, and since T25 Alloy for the monitoring. That is 10 containers on 4 GB. Before adding a container, set a memory limit for it and measure it. Since T11 all of them run in `compose.prod.yaml`. The limits are ceilings, not reservations, so their sum (about 4.5 GiB) may pass the RAM: on 2026-12-12 the whole stack used about 1.1 GiB, ClickHouse 167 MiB of it. ClickHouse is capped at 2 GiB by `low-memory.xml` inside a 2304 MB limit; Postgres and Redis have 256 MB (Redis's `maxmemory` is 192 MB); the apps keep their first estimates, and `api` and `ingest-1` already run near theirs, which T25 measures under load ([decision 79](decisions.md)). Alloy has 320 MB: it used about 80 MiB in the Mac rehearsal, and its send queue is capped at 100 requests, so a Grafana Cloud outage makes it wait rather than grow.

**The image.** One `mieru-app` image runs every app container. Its Dockerfile has three stages ([decision 45](decisions.md)):
- `tracker` (Node 24): installs the tracker's locked dev dependencies and runs `build.mjs`, so a script over the 1 KB budget fails the image build;
- `build`: installs the Python dependencies, then the `mieru` package with the built `p.js` inside it;
- the runtime stage: copies the virtualenv and the migration files, and runs as a non-root user. Node never reaches it.

CI's smoke steps check that the image imports the apps and holds the script within budget.

**The web image.** `mieru-web` (`apps/web/Dockerfile`) has two stages:
- `build` (Node 24): installs the web app's locked dependencies, runs `vite build` and writes the `.gz` copies (`pnpm build:dist`). CI's web job checks the types, so `tsc` doesn't run here;
- the final stage, `busybox`: `dist/` at `/web`, without the build manifest, and `apps/web/deploy/install.sh` as the entrypoint `install-web <release id>`. It runs as uid 65534 unless `--user` says otherwise. About 5 MB.

CI builds it in the `image` job and runs `apps/web/deploy/install.test.sh` against a temporary folder; `publish` pushes it next to `mieru-app`, with the same tags.
