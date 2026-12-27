# Deployment on one VPS

> Part of the [system design](README.md). This file is the design: what runs where, and why. The steps, commands and expected outputs are in the operator guides: [ops/README.md](../../ops/README.md) and `ops/docs/`.

Everything runs as one Docker Compose project on a single Linux server in the EU, deployed by a short script, `ops/deploy.sh`.

- **Why a VPS**, not Railway, Fly.io or Render: on Railway this stack cost about twice as much for under a quarter of the memory (ClickHouse's RAM was 40% of the bill), with volumes capped at 5 GB. The cost: we own TLS, deploys, backups and patching, and have no preview environment per pull request and no protection against the server itself failing.
- **Why Compose and a script**, not Kamal, Swarm or Kubernetes: every step is explicit and auditable. If the script grows, Kamal or Swarm (rolling deploys out of the box) are the next step.

## The server

| | |
|---|---|
| **Size** | Hetzner CX23: 2 shared vCPU, 4 GB RAM, 40 GB local SSD |
| **CPU** | x86 only: the images are built for `linux/amd64` |
| **OS** | Ubuntu 26.04 LTS, supported until 2031. It ships `sudo-rs` and the Rust coreutils, younger than the GNU tools |
| **Why Hetzner** | EU company and data centres, hourly billing (useful for load tests), a firewall outside the server |

Nothing is specific to Hetzner: any EU x86 server of this size under 15 EUR/month will do.

## Containers

| Container | Image | Networks | Memory limit | What a deploy does to it |
|---|---|---|---|---|
| `caddy` | caddy (official) | edge; TCP 80, 443 published | 128 MB | Recreated only when its service changed; a changed Caddyfile is reloaded |
| `ingest-1`, `ingest-2` | `mieru-app` | edge, internal | 256 MB each | Restarted one at a time |
| `api` | `mieru-app` | edge, internal | 384 MB | Restarted |
| `writer` | `mieru-app` | internal | 256 MB | Restarted |
| `worker` | `mieru-app` | edge (out to Resend), internal | 192 MB | Restarted |
| `postgres` | official | internal | 256 MB | Started when missing, never recreated |
| `redis` | official | internal | 256 MB (`maxmemory` 192 MB) | Started when missing, never recreated |
| `clickhouse` | official | internal | 2304 MB (2 GiB cap inside, `low-memory.xml`) | Recreated when its service or `ops/clickhouse/` changed |
| `alloy` | grafana/alloy, privileged, root | edge, internal | 320 MB | Recreated when its service or `ops/alloy/` changed |

- **The web app** has no container: its static files come from the `mieru-web` image, are installed into `/opt/mieru/web` at each deploy, and are served by `caddy` (see "The web install").
- **`alloy`** ships metrics and logs to Grafana Cloud and receives the apps' telemetry on `alloy:4318` (OTLP over HTTP, no host port). Its design is in [observability.md](observability.md).
- **`worker`** runs two asyncio loops in one `TaskGroup`: it rotates the salts at startup and every full UTC hour, and every 2 seconds it delivers the due rows of the Postgres outbox, `outbox_emails` ([data-model.md](data-model.md), "Outbox emails"). The outbox is the queue, so emails need no broker. *(after MVP)* Alert and report jobs may bring a task queue; Taskiq is the first candidate (async-native, with a scheduler). Its `startup_complete` line names the `mailer`: `resend` when `RESEND_API_KEY` is set (production, where compose passes it with `EMAIL_FROM` `hello@` the domain, to this service only), `none` otherwise (the rehearsal): then the delivery loop doesn't run, and the emails stay pending in Postgres. One send waits at most 10 s in all, under the 15 s stop grace period, and a SIGTERM ends the delivery run after the row in flight.
- **App settings** are an explicit `environment:` list per service in `compose.prod.yaml`, not `env_file: .env`, so a stray line in the server's `.env` can't override the image.
- **The domain** is a variable, `MIERU_DOMAIN`, and ingest is `in.<domain>`, so the same files run on the Mac with `localhost`.

**Memory.** The limits are ceilings, not reservations: they add up to about 4.5 GiB on 4 GB of RAM. Measured in December 2026, the whole stack used about 1.1 GiB, ClickHouse 167 MiB of it; `api` and `ingest-1` run near their limits. 2 GB of swap absorbs a rare peak instead of the OOM killer; such a peak is slow. Fitting every limit into 4 GB without swap would cut ClickHouse below 1.5 GiB, and the stats reader with it. Alloy's send queue is capped at 100 requests, so a Grafana Cloud outage makes it wait rather than grow. Before adding a container, give it a limit and measure it.

## Routing (Caddy)

| Request | Goes to |
|---|---|
| `in.<domain>/*` | `ingest-1` and `ingest-2`, round robin; includes `/js/p.js`, the tracking script, which ingest serves from memory |
| `<domain>/health`, `/health/ready`, `/health/pipeline` | `api`, so an uptime check and the deploy can reach them |
| `<domain>/api/*` | `api` |
| `<domain>/*` | the web app's static files; unknown paths get `index.html` |
| any other host name | connection closed |

**Why Caddy**, not nginx or Traefik: automatic certificates, active and passive health checks, retries that look the upstream up again, and a static file server, in one open-source binary with no access to the Docker socket. Open-source nginx has only passive checks, and its `resolve` lost retries when a stopped replica left Docker's DNS mid-request. Traefik needs the Docker socket and can't serve files.

## How Caddy is set up

One `Caddyfile` in `ops/caddy/` describes both sites.

- **TLS.** Caddy gets and renews Let's Encrypt certificates itself (HTTP challenge on port 80), kept in the `caddy-data` volume. On the Mac, with `localhost`, it signs with its own local authority.
- **Health and retries.** Caddy asks each replica's `/health` every 2 seconds and takes a failing one out of the rotation; a failed request also marks it down for a few seconds. A failed connection is retried on another replica for up to 5 seconds: the request was never sent, so this is safe even for a `POST`. Other failures are retried only for `GET`. Idle upstream connections close after 4 seconds, before uvicorn's 5, so Caddy never sends on a connection the app is closing.
- **Container addresses.** The upstreams are Compose service names, looked up in Docker's DNS on every new connection: a stopped container fails at once and is retried, a recreated one is found at its new address with no reload. Replicas beyond fixed names would need `dynamic a` on a network alias, which gives up the active checks.
- **Client IP.** Caddy sets `X-Real-IP` to the TCP peer and removes `X-Forwarded-For` and `Forwarded`, so nothing the client sends gets through. Ingest reads only `X-Real-IP`.
- **Privacy in logs.** The ingest site has no access log. Every other Caddy line goes through a filter that deletes the client address, port, request headers and query string. The level stays `INFO`: at `DEBUG`, failed TLS handshakes print the client address in the message. The cost: a log line can't be tied to a client, so abuse is investigated from the apps' counters. Alloy ships every container's log but its own, less two kinds of Postgres line that print row values: `DETAIL:` (a taken domain, a racing email) and COPY's `CONTEXT:`. They stay in `docker logs`. Postgres's `ERROR:` and `STATEMENT:` lines go, since statements carry `$1` placeholders. Redis logs no key or value; ClickHouse logs to files inside its container, so its query texts never leave.
- **Headers.** HSTS, `X-Content-Type-Options`, `Referrer-Policy`, `Permissions-Policy` and the CSP from [frontend.md](../frontend.md) on the dashboard; `Access-Control-Allow-Origin: *` on ingest only; `Server` and `Via` removed.
- **HTTP/3 off**, so the firewall stays at TCP 80 and 443. QUIC adds nothing measurable for one small request per page view.
- **The web app's files.** `/opt/mieru/web` is mounted read-only at `/srv/web`. `/assets/*` comes from the shared `assets/` folder, everything else from `current/`, with `index.html` for any path that isn't a file. A `.gz` copy is sent when the client accepts gzip, with `Vary: Accept-Encoding`. The cache headers are in [frontend.md](../frontend.md); an asset gets its year-long `immutable` only when the file exists, so a 404 is never cached.

## Network and access

- The databases sit on the `internal` network and publish no ports.
- The provider's firewall allows only TCP 22, 80 and 443. It must be outside the server: Docker's own packet-filter rules bypass a host firewall such as `ufw` for published ports.
- SSH with keys only; no root login, no passwords.
- **DNS** is on Cloudflare, DNS-only. Proxied mode would show a third party every visitor's IP and can interfere with load tests. The cost: the server's address is public, and there is no CDN.
- **A records only, no AAAA: IPv4 only,** for two reasons. Through Docker's userland proxy every IPv6 visitor reaches Caddy as the bridge gateway, so the daily hash would merge them all into one visitor and the limiters would count them as one client. And one IPv6 client owns a whole /64, so the login and registration limiters would have to count per prefix, not per address. IPv6-only clients rely on their network's NAT64. `ops/security-check.sh` scans the open ports from outside ([new-server.md](../../ops/docs/new-server.md#check-the-edge-from-outside)).
- **One `deploy` user**: SSH key, `docker` group, passwordless sudo. A Docker-only second user adds no boundary, since the `docker` group already equals root; the CI key is limited by a forced command instead.
- **The code** is a git checkout at `/srv/mieru`, detached at the deployed commit, so config and image always come from one commit. The repository is public, so the server needs no access token.
- **ClickHouse users.** `mieru` writes (writer, migrations, seed tool). The api reads as `mieru_reader`, read-only with query limits, from `ops/clickhouse/users.xml` mounted into `users.d/`. Passwords: `CLICKHOUSE_PASSWORD`, `CLICKHOUSE_READER_PASSWORD`.

## Secrets

- **The store** is Infisical's EU cloud, free tier, environment `prod`, one project per trust boundary: `mieru-prod` (folders `/server`, `/deploy`, `/restore`) and `mieru-grafana` (Terraform's values, see [observability.md](observability.md)). Nobody types a value: `ops/secrets.sh` fills and reads the store from the Mac ([ops/docs/secrets.md](../../ops/docs/secrets.md)).
- **On the server**: `/srv/mieru/.env` (mode 600) and `secrets/grafana-cloud-token`, readable only by `deploy`. Each CI deploy rewrites both from `/server`.
- **CI holds no secret.** Each job reads the store by OIDC as a machine identity that views one project, its subject an exact GitHub environment or event. The deploy job's is the `production` environment, which only `main` can use. The images on GHCR are public, so the server needs no registry token.

A project per trust boundary because roles per folder may need a paid plan, and what a pull request's plan may read must stay apart from what the server runs on. The costs: deploys depend on Infisical being up and its free tier (5 identities: the developer and 3 machines), and the developer's Infisical login holds every secret.

## Deploy pipeline

```mermaid
flowchart TD
    P["push to main"] --> CI["tests, build and push images"]
    CI --> SSH["secrets from Infisical, SSH to the server"]
    SSH --> INF["write .env, bring up the infra, migrate"]
    INF --> ROLL["restart apps one at a time, install web files"]
```

How to run, watch and roll back a deploy: [ops/docs/deploy.md](../../ops/docs/deploy.md).

- **Trigger.** CI's `deploy` job runs after `publish` and `ops` on every push to `main`, through the reusable workflow `deploy.yml`, which also runs by hand for any commit on `main`. CI on `main` runs one at a time, so deploys follow merge order.
- **The CI key.** Its `authorized_keys` line forces `ops/deploy.sh` with `restrict`. It sends only the commit sha, and the script refuses anything but a full sha on `main`. Its stdin carries the store's `/server` folder as `NAME='value'` lines. A stolen key can redeploy a commit already on `main` and write `.env` within `server-env.sh`'s names and charsets, nothing else. Sending the values with the deploy means a changed value arrives with the next deploy, and the server holds no Infisical credential.

**`ops/deploy.sh`**, in order:

1. **Stage 1** takes a lock, checks the commit, pulls both images, checks that `/opt/mieru/web` is writable and detaches the checkout at the commit. A failure here changes nothing. It then `exec`s the commit's own copy of the script, so a commit that changes the deploy steps is deployed by those steps.
2. **Write `.env`.** Under the forced command, stdin goes to `ops/server-env.sh`, which writes `.env` and the token file or refuses the whole stream (a missing, unknown or unsafe name; a changed `POSTGRES_PASSWORD` or `BACKUP_PASSPHRASE`). An empty or refused stream stops the deploy before any migration or restart. A deploy by hand keeps `.env`.
3. **Bring the infra to the commit.** Start `postgres` and `redis` if missing, and warn if their definition changed. Run `up -d --no-deps --wait` for `clickhouse`, `alloy` and `caddy`, so Compose recreates exactly the ones that changed. Install the backup units that differ from the installed ones. So a fresh server, after `ops/bootstrap.sh`, comes up from one deploy.
4. **Migrate** Postgres, then ClickHouse, in one-off containers of the new image.
5. **Restart** the apps one at a time, **install** the web files, reload Caddy's config, and **remove** every other commit's images.

- **Config folders.** Compose can't see a change inside a bind-mounted folder (a single-file mount keeps the old inode after a checkout, and Alloy reads its config only at start). So the deploy writes the git tree hashes of `ops/clickhouse` and `ops/alloy` into `.env` (`MIERU_CLICKHOUSE_CONFIG`, `MIERU_ALLOY_CONFIG`), and `compose.prod.yaml` puts them in a `mieru.config` label: a folder change becomes a definition change. A forced recreate at every deploy would restart ClickHouse and Caddy for nothing. Costs: a change to `ops/clickhouse/` restarts ClickHouse for seconds (the stream holds the events), and a crash-looping `alloy` stops the deploy before the migrations.
- **`postgres` and `redis` are never recreated by a deploy.** A recreate drops every connection, and a new definition (a major version, a volume) can need steps of its own. The deploy only warns; the change is applied by hand.
- **Restart order: `writer`, `worker`, `ingest-1`, `ingest-2`, `api`.** Consumers before producers: when the stream entry's format changes, the new writer reads both formats before any new ingest writes the new one, where an old writer would drop the new entries as invalid. `writer` and `worker` have no healthcheck, so each counts as ready once its new container logs `startup_complete` within 30 seconds (a crash right after it goes unseen).
- **No lost events.** After restarting `ingest-1`, the script waits for its `/health/ready`, then 10 more seconds (longer than Caddy's `fail_duration` plus one check interval), then restarts `ingest-2`. Meanwhile Caddy routes around the down replica and retries failed connections on the other. A `POST` in flight on a stopping replica is the known gap: Caddy retries a `POST` only when the connection failed. `api` has one replica, so the dashboard's API is down for a few seconds.
- **The deploy drill**, `ops/drills/deploy-under-traffic.sh`, proves it from the Mac: one `curl` per page view through `in.<domain>` during a real deploy, each with a unique path in its own site, then a check that each got `202` and is stored exactly once. On the server, 904 events (745 during the 42-second deploy) were all stored once. One client at 20 events a second can miss a rare race.
- **Clean shutdown.** On SIGTERM, ingest finishes its requests and the writer finishes and acknowledges its batch. `stop_grace_period` is 45 seconds for the writer (one insert times out at 30) and 15 for the worker (one rotation times out at 10 and one send at 10 in all; the delivery run checks for the stop between rows, so only the row in flight is finished). A SIGKILL after that loses nothing: the batch stays pending and is stored once on the next start, a cut-short rotation rolls back, and a cut-short delivery leaves its row pending, sent again with the same idempotency key.
- **Migrations are expand-only** (expand, migrate, contract), so old and new code run on the same schema. A failed migration stops the deploy before any restart, with one exception: when Postgres is at a revision the image doesn't know (`Can't locate revision`, a rollback past a migration), the deploy logs `Postgres is ahead of this image (a rollback): migrations skipped` and goes on. Nothing runs `alembic downgrade`, which could drop data written since. A migration that isn't expand-only would break the older code with no warning.
- **A failed deploy stops** where it failed; what it hadn't reached keeps the old version. No automatic rollback: stopping keeps the evidence, and a second deploy can fail the same way (a database down).
- **Rollback** is a deploy of an earlier commit on `main`: checkout, config and images go back together.
- **Images** are tagged with the commit's full sha. Each deploy removes every other local tag of `mieru-app` and `mieru-web`, so the 40 GB disk doesn't fill; a rollback pulls its image from GHCR again.

## The web install

`/opt/mieru/web` is a host folder owned by `deploy`, created by `ops/bootstrap.sh`, not a named volume, so it stays readable with plain `ls` and `readlink current` and belongs to `deploy` rather than root.

The install runs after `api` restarts, so the new `index.html` goes live only once the api it calls runs the same commit. A one-off `mieru-web` container (no network, read-only root, `deploy`'s uid) adds the new hashed assets without overwriting any, copies the rest into `releases/<sha>/`, and renames a new `current` link over the old one.

Pruning goes by age: assets and releases older than 30 days are deleted, except what this install ships (it touches every asset it ships) and the release `current` names. No asset lists to store, and 30 days covers any open tab and a rollback to a recent release. A release unused for longer loses its old chunks, and the app reloads once on `vite:preloadError`.

## Backups and restore

| What | How | Kept |
|---|---|---|
| Postgres | `pg_dump -Fc` every night at 02:30 UTC to Cloudflare R2 | 30 days |
| ClickHouse | `BACKUP DATABASE` every Sunday at 03:00 UTC to R2 | 28 days |
| Server setup | `ops/bootstrap.sh` and the Compose file, in the repo | git history |
| Redis | not backed up: its stream only holds events on their way to ClickHouse | |
| Whole disk | none: the provider's backups are off | |

Losing the server loses at most a day of accounts and a week of analytics. R2's free tier covers 10 GB. The provider's disk backups stay off: they sit with the same provider, catch databases mid-write, and cost 20% of the server for what the dumps already cover. How to check backups and run a restore: [ops/docs/backups.md](../../ops/docs/backups.md).

- **How a backup runs.** Two systemd timers start `mieru-backup@postgres` and `mieru-backup@clickhouse`, which run `ops/backup/backup.sh <kind>` as `deploy` with `.env` as the environment, logging to journald. `Persistent=true` runs a missed backup at the next boot. The tools run in containers: `pg_dump` in `postgres`, `clickhouse-client` in `clickhouse`, rclone from its pinned official image.
- **Encrypted before it leaves.** rclone's `crypt` layer encrypts each file's content with `BACKUP_PASSPHRASE`; names stay clear, so backups list by stamp. Secrets enter rclone's container as `-e NAME` and the passphrase is obscured inside it from stdin, so none reaches an argv, a file or a log. The R2 token is scoped to the one bucket. rclone and not restic or borg: it streams a dump with no temporary file and keeps names listable, with no repository format to restore through. R2's server-side encryption alone would leave the data readable to anyone with the token. **Losing `BACKUP_PASSPHRASE` loses every backup**, so it lives in a password manager too.
- **Layout.** `postgres/<stamp>.dump`, `clickhouse/<stamp>/`, and per backup a manifest `<kind>/<stamp>.counts` with every table's row count; `<stamp>` is the run's UTC time, `YYYYMMDDTHHMMSSZ`.
- **Postgres** streams from `pg_dump` into `rclone rcat` with no file on the server. **ClickHouse** backs up to the local disk `backups` (the `clickhouse-backups` volume) before the upload, so it needs free space about the size of the database. Its counts cover the MergeTree tables, with `FINAL` for a merging engine such as `sessions`, so merges don't change them.
- **Complete or not at all.** The manifest is written last, so a backup without one is incomplete. A failed step removes the run's partial objects and prunes nothing.
- **Last success.** A complete upload writes `/var/lib/mieru/metrics/backup_<kind>.prom` (`mieru_backup_last_success_timestamp_seconds{kind="<kind>"}`) by an atomic `mv`, for Alloy's textfile collector. A failed run leaves it, so its age is the time since the last good backup, and an alert watches it ([observability.md](observability.md)).
- **Retention.** After a successful upload, backups of that kind whose stamp is older than the retention are deleted whole. The stamp decides, not the objects' times, so the newest backup always survives.
- **Restore.** `ops/backup/restore.sh` takes a stamp per kind, or the newest with a manifest. It reads both manifests first (proving the stamps complete and the passphrase right) and writes only into empty databases. The dump goes through `pg_restore --single-transaction`, so a failure leaves Postgres empty. `RESTORE DATABASE` attaches the backup's parts, so a materialized view doesn't fill its table twice. `ops/backup/restore-check.sh` then compares every table with its manifest. CI tests both scripts with `ops/backup/backup.test.sh`, a local folder in R2's place.

**The restore drill** runs on the Mac, into empty volumes of the Compose project `mieru-restore`, in under an hour. It proves what can fail silently: that the backups decrypt, restore and hold every row. Recovery onto a new server is written in ops/docs/backups.md but not rehearsed; the bootstrap and the deploy are exercised anyway, so the DNS switch is the untested part.

## Keeping the server healthy

- Automatic security updates.
- Container logs capped by Docker's `local` driver at 5 files of 10 MB each (`/etc/docker/daemon.json`, from `ops/bootstrap.sh`).
- A memory limit per container; 2 GB of swap, swappiness 10.
- Old commits' images removed at each deploy; containers start on boot.
- An email when the root disk passes 70%, host memory runs low or a container nears its limit ([observability.md](observability.md)).

## Local development and CI

`compose.yaml` runs Postgres, Redis and ClickHouse in Docker; the Python services and the web app run natively with reload. CI starts ClickHouse from the same `compose.yaml`, not as a GitHub service container, which starts before the checkout and so can't mount `users.xml`.

## The images

### The app image

One `mieru-app` image runs every app container. A Node 24 stage builds the tracker, so a script over the 1 KB budget fails the image build; a `build` stage installs the `mieru` package with `p.js` inside; the runtime stage holds the virtualenv and the migrations, runs as a non-root user, and has no Node. So one commit gives one image with everything it serves, and a local `docker build` matches CI's. CI's smoke steps check that the image imports the apps and holds the script within budget.

### The web image

`mieru-web` (`apps/web/Dockerfile`, about 5 MB). A Node 24 stage runs `vite build` and writes the `.gz` copies (`pnpm build:dist`); CI's web job checks the types, so no `tsc` here. The final `busybox` stage holds `dist/` at `/web`, without the build manifest, and `apps/web/deploy/install.sh` as the entrypoint `install-web <release id>`, running as uid 65534 unless `--user` says otherwise. CI builds it in the `image` job, tests the install with `apps/web/deploy/install.test.sh`, and `publish` pushes it beside `mieru-app` with the same tags.
