# Deploys and rollbacks

## How a deploy happens

Every merge to `main` deploys itself. CI tests the commit, publishes its two images (`mieru-app`, `mieru-web`) to GHCR, then the `deploy` job:

1. reads the CI deploy key and the server's secrets from Infisical (by OIDC, nothing stored in GitHub);
2. connects to the server with that key, which can only run `ops/deploy.sh <sha>`, and sends the secrets on stdin;
3. checks from outside that `https://<domain>/api/v1/version` and `https://in.<domain>/version` report the commit.

Watch it in GitHub, Actions, the merge's CI run. To see what the server runs:

```bash
curl -s https://<domain>/api/v1/version          # on the Mac: the deployed sha
git -C /srv/mieru rev-parse HEAD                  # on the server: the same sha
```

## What `deploy.sh` does

In order. A failure stops the deploy where it is, and every service not reached yet keeps the old version.

1. Refuses a commit that isn't on `main`, a checkout with local changes, and a second deploy while one runs.
2. Pulls the commit's image and checks out the commit (detached), so the checkout always names what runs.
3. Writes `.env` and the Grafana token file from the secrets CI sent (by hand, it keeps the current `.env`).
4. Brings the services that run no app image to the commit: starts `postgres` and `redis` if they aren't running (never recreates them, see below); recreates `clickhouse`, `alloy` or `caddy` only if its definition or config folder changed; installs the backup units that changed.
5. Migrates Postgres, then ClickHouse, in one-off containers of the new image, while the old containers keep serving.
6. Restarts `writer`, `worker`, `ingest-1`, `ingest-2` and `api`, one at a time, each ready before the next. The stream's reader goes first, so it understands what the new ingest writes. While one ingest restarts, Caddy sends every event to the other: a deploy loses no events.
7. Installs the web app's files into `/opt/mieru/web` and switches its `current` link: `web: <sha> is current; <n> new assets, <m> kept, <k> pruned`.
8. Removes the images of other commits, so the disk doesn't fill: `deploy: <n> old image tags removed`.

The `api` has one replica, so the dashboard's API is down for a few seconds during its restart. The dashboard's files keep loading.

## Deploy a commit by hand

From GitHub (the same steps as a merge): Actions, Deploy, Run workflow, branch `main`, with the commit's full sha.

From the Mac, with your own key:

```bash
ssh deploy@<ip> /srv/mieru/ops/deploy.sh <sha>
```

A deploy by hand keeps the server's `.env` as it is (`deploy: a deploy by hand keeps .env`). To apply a value you changed in the store, use the GitHub way.

## Roll back

A rollback is a deploy of an earlier commit on `main`. The checkout, `compose.prod.yaml`, the Caddyfile and both images go back together.

```bash
git log --first-parent --format='%H %s' origin/main | head    # on the Mac: the candidates
```

Then deploy that sha, from GitHub or by hand (above).

**A rollback never undoes a migration.** Migrations only add (expand, migrate, contract), so older code runs on the newer schema. When the database is ahead of the older image, the deploy logs `Postgres is ahead of this image (a rollback): migrations skipped` and goes on; ClickHouse prints a warning and goes on. This is why a migration that drops or renames something must wait until no commit you might roll back to reads it.

**The web app** rolls back with the rest. Assets of the last 30 days stay on the server, so tabs opened before the rollback keep loading.

Roll back one or a few merges. The first months of the project's history predate parts of today's deploy, and deploying a commit that old isn't supported.

## A failed deploy

The deploy stops at the failing step, and what it hadn't reached keeps running the old version. Read the end of its output in the Actions log. Each stop names itself in one line starting with `deploy:`; [troubleshooting.md](troubleshooting.md#deploys) lists them. Then fix forward with a new commit, or roll back.

Migrations run before any restart, so a failed migration leaves everything on the old version:

```text
deploy: Postgres migrations failed; nothing was restarted
deploy: ClickHouse migrations failed; nothing was restarted
```

Where the databases are:

```bash
docker compose -f compose.prod.yaml exec api alembic current     # the Postgres revision
docker compose -f compose.prod.yaml exec clickhouse sh -c \
  'clickhouse-client -u mieru --password "$CLICKHOUSE_PASSWORD" -q "SELECT name FROM mieru.schema_migrations ORDER BY version"'
```

## Changes a deploy doesn't apply

**The `postgres` or `redis` service** in `compose.prod.yaml` (an image version, a volume, a limit). A recreate drops every connection, so the deploy only warns and keeps the running container:

```text
deploy: warning: postgres's definition changed; apply it by hand (ops/docs/deploy.md)
```

After the deploy, when a short outage is fine, on the server:

```bash
docker compose -f compose.prod.yaml up -d --no-deps --wait postgres    # or redis
```

Every app reconnects by itself. A new **major** version of Postgres can't start on the old data folder: it needs a dump and a restore, which no guide covers yet.

**`ops/bootstrap.sh`** (packages, Docker's settings, sudoers, swap): run it again ([new-server.md, step 3](new-server.md#3-bootstrap)).

**A step a commit needs on the server before its own deploy**, such as a new host folder or a new secret. Add the secret to the store before the merge: the deploy writes `.env` from it. For anything on the host, after the branch is pushed and before the merge, on the server:

```bash
git fetch --quiet origin <branch> && git checkout --quiet --detach FETCH_HEAD
# the step, e.g. sudo install -d -o deploy -g deploy /some/folder
```

Leave the checkout on the branch. The merge's deploy moves it to `main`.

## After a reboot

Docker starts on boot and every service restarts by itself. Check on the server:

```bash
docker compose -f compose.prod.yaml ps                         # all healthy, except writer, worker and alloy: Up (no healthcheck)
docker compose -f compose.prod.yaml logs --tail 20 writer worker
```

## The deploy drill

`ops/drills/deploy-under-traffic.sh` proves that a deploy loses no events. It sends page views through `https://in.<domain>` while `deploy.sh` restarts every app container, then checks that each event got `202` and is stored exactly once. Run it after a change to `deploy.sh`, the Caddyfile, the app services in `compose.prod.yaml`, or how ingest or the writer shut down.

On the Mac:

```bash
MIERU_HOST=<ip> MIERU_DOMAIN=<domain> ops/drills/deploy-under-traffic.sh              # redeploys what the server runs
MIERU_HOST=<ip> MIERU_DOMAIN=<domain> ops/drills/deploy-under-traffic.sh --sha <sha>  # deploys that commit, e.g. a rollback
ops/drills/deploy-under-traffic.sh --local                                            # the rehearsed stack on the Mac (README.md)
```

A first run takes a minute longer: it creates its own site (`deploy-drill.invalid`) and waits until both ingest replicas know it. `--rate` sets the events a second (default 20, at most 50).

It ends with:

```text
==> Result
    events sent      904, 745 of them during the deploy (42s)
    answered 202     904
    failed           0
    dropped          0
    stored           904 rows, 904 distinct paths
    files            /var/folders/.../mieru-drill.XXXXXX
PASS: all 904 events were answered 202 and stored exactly once
```

| Exit | Meaning |
|---|---|
| `0` | `PASS` |
| `1` | An event failed, was dropped, is missing or was stored twice. The result lists the first 20 such paths |
| `2` | The drill couldn't run (a missing tool or variable, SSH, a failed deploy). Its result proves nothing |

**On a failure**, the run's folder (`files` above) holds `sent.log` (one line per event: number, second, status, curl's exit code, drop reason) and `deploy.log` (the deploy's output, each line with its second). Match the failed events' seconds with the deploy's steps: failures while an ingest restarts point at Caddy's retries or ingest's shutdown; events answered `202` but missing point at the writer (`docker compose -f compose.prod.yaml logs --since 10m writer`).

The drill's rows stay in ClickHouse under its own site, apart from every real site. Ctrl+C stops the traffic, but a running deploy goes on to its end.
