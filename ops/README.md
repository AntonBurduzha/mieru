# Operating the server

How a fresh server becomes the running production stack, and how it is deployed and rolled back. The design is in [deployment.md](../docs/architecture/deployment.md).

## 1. Order the server

- Hetzner Cloud, x86 only (CX, CPX or CCX). The `mieru-app` image is built for `linux/amd64`, so the Arm line (CAX) can't run it.
- Size: 2 vCPU, 4 GB, at least 40 GB: CX23 ([decision 79](../docs/architecture/decisions.md)). Location: Falkenstein, Nuremberg or Helsinki. Image: Ubuntu 26.04.
- Networking: public IPv4 and IPv6. SSH key: yours. Firewall: `mieru` (step 2). Backups: off. The databases are backed up to Cloudflare R2 instead (section 16), and the server can be rebuilt from the repo ([decision 77](../docs/architecture/decisions.md)).

## 2. Firewall

A Hetzner Cloud Firewall named `mieru`, applied to the server. Inbound: TCP 22, 80 and 443 from any IPv4 and IPv6, nothing else. Outbound: no rules, which allows everything.
It sits outside the server, so Docker's own packet-filter rules can't bypass it.

## 3. Bootstrap

```bash
ssh root@<ip> 'bash -s' < ops/bootstrap.sh
ssh deploy@<ip> sudo true        # from a second terminal, before closing the root session
ssh deploy@<ip> sudo reboot      # only if the script says a reboot is needed
```

The script upgrades packages, turns on security updates, and installs Docker from Docker's repository. It caps every container's log at 5 files of 10 MB (Docker's `local` driver, `/etc/docker/daemon.json`) and adds 2 GB of swap (`/swapfile`, swappiness 10) as a cushion for a memory peak. It creates the `deploy` user (SSH key, `docker` group, passwordless sudo) and turns off root and password logins. Then it clones this repository into `/srv/mieru`, creates the web app's folder, the backups' metrics folder and `secrets/` with an empty Grafana Cloud token (`server-env.sh` writes the real one, section 5), and installs the backup timers (section 16). Later runs use `ssh deploy@<ip> 'sudo bash -s' < ops/bootstrap.sh`. A later run upgrades packages as well: when a new Docker Engine is out, the upgrade restarts Docker and every container, so run it when a short outage is fine. A change to the log cap restarts Docker too, and applies to each container from its next recreate.

## 4. DNS

In Cloudflare, add two A records to the server's IPv4: `<domain>` and `in.<domain>`. Proxy status: DNS only. No AAAA records: over IPv6, Docker's proxy would hide every visitor's address behind the bridge gateway ([decision 30](../docs/architecture/decisions.md)).
Check: `dig +short A in.<domain> @1.1.1.1` prints the server's IPv4.

## 5. The server's `.env`

`/srv/mieru/.env` (mode 600, owner `deploy`) holds what `compose.prod.yaml` and the backup timers read, with the names of [server.env.example](server.env.example). Nobody types it. Its values live in the store's `/server` folder (section 19), and `ops/server-env.sh` writes them on the server: it reads `NAME=value` or `NAME='value'` lines on stdin, as a deploy sends them, and writes `.env` with one `mv` and the Grafana Cloud token into `secrets/grafana-cloud-token`. So before a new server's first start, `/server` holds every name: `ops/secrets.sh check` prints `secrets: server complete`.

- **What it keeps.** `MIERU_TAG`, `MIERU_CLICKHOUSE_CONFIG` and `MIERU_ALLOY_CONFIG`, the lines `deploy.sh` writes (section 6), stay as the current `.env` has them. Any other line not in the store is dropped.
- **The token** is rewritten in place (the same inode, mode 600, no newline), so the file bind-mounted into `alloy` changes too, and Alloy reads it again with no restart.
- **What it refuses**, exiting 2 with `server-env: <NAME> ...` and writing nothing: a missing, unknown, repeated or empty name; a value with a character outside `A-Z a-z 0-9 . _ : / @ + = , -` (the token: `A-Z a-z 0-9 + / = _ -`); a `POSTGRES_PASSWORD` or `BACKUP_PASSPHRASE` unlike the current `.env`'s. Postgres keeps the password it was first started with, so a new one would lock the apps out, and the backups made before need the old passphrase.
- **What it prints**: `server-env: .env written: <n> names; changed: <names|none>`, names only. `<n>` counts every line of the new `.env`, and `changed` names each value that differs from the current one, the token's included: every name on a new server.

A new server's first Deploy run writes it (section 6). By hand, to write it on a new server without a deploy, from the repo root on the Mac:

```bash
ssh deploy@<ip> 'cd /srv/mieru && git pull --ff-only && (set -o noclobber; umask 077; echo "MIERU_TAG=$(git rev-parse HEAD)" > .env)'
ops/secrets.sh server -- bash -c 'for n in $(ops/server-env.sh --names); do printf "%s=%s\n" "$n" "${!n}"; done' |
  ssh deploy@<ip> /srv/mieru/ops/server-env.sh    # server-env: .env written: 13 names; changed: <every name>
```

The first line writes the one line the store doesn't hold; `noclobber` makes it fail on a server that has a `.env`. The values go from Infisical into the environment of one `bash`, which prints them into the pipe to `ssh`: never into an argv or a file on the Mac.

## 6. First start

A fresh server comes up from one Deploy run, with no `.env` and no container yet. Before it: the server is bootstrapped (section 3), its DNS records resolve (section 4), `ops/secrets.sh check` prints `secrets: server complete` (section 5), and the CI key and the `production` environment are set (sections 8 and 9). Then Actions -> Deploy -> Run workflow, branch `main`, with `main`'s full sha (`git rev-parse origin/main`).

The deploy writes `.env` from the store, starts `postgres` and `redis`, brings `clickhouse`, `alloy` and `caddy` up, installs the backup units that differ from the installed ones (on a server bootstrapped after T24 they match: `deploy: backup units installed: ...` doesn't show), migrates both databases, starts the app services and installs the web app. Its outside check retries for about 30 s; Caddy asks Let's Encrypt for both certificates when it starts, which can take a minute. If that check fails on the first run, see on the server whether the certificates came, then re-run the job (Actions -> Deploy -> Re-run jobs):

```bash
cd /srv/mieru
timeout 120 docker compose -f compose.prod.yaml logs -f caddy | grep -m1 'certificate obtained successfully'
curl -s https://<domain>/api/v1/version          # the deployed sha
curl -s https://<domain>/ | grep -c '<div id="root">'   # 1: the dashboard app
```

After that, every merge to `main` deploys itself (step 9). To deploy a commit by hand:

```bash
ssh deploy@<ip> /srv/mieru/ops/deploy.sh <full sha on main>
```

`deploy.sh` refuses a commit that isn't on `main`, a checkout with local changes, and a second deploy while one runs. It pulls the image, detaches the checkout at the commit, writes `.env` from the store when CI runs it (section 8), brings the services that run no app image and the backup units to the commit (below), migrates Postgres and then ClickHouse, sets `MIERU_TAG` in `.env`, and restarts `writer`, `worker`, `ingest-1`, `ingest-2` and `api` one at a time, each ready before the next. `writer` and `worker` go first, so the stream's reader is new before any new ingest writes to it. They have no port, so they count as ready once their log shows `startup_complete`. Then a one-off container of the `mieru-web` image installs the web app's files into `/opt/mieru/web` and switches its `current` link to the commit's release (its last line: `web: <sha> is current; <n> new assets, <m> kept, <k> pruned`). Caddy only reloads its config, and serves the new files without one. Last, it removes the local images of every other commit, which would otherwise fill the disk, one tag per deploy (`deploy: <n> old image tags removed`); a rollback pulls its image again. The checkout stays detached at the deployed commit, so `git -C /srv/mieru rev-parse HEAD` names what runs.

**The rest of the stack**, before the migrations ([decision 85](../docs/architecture/decisions.md)):

- `postgres` and `redis` start when they aren't running (`up -d --no-recreate`) and are never recreated. When a commit changes either service in `compose.prod.yaml`, the deploy prints `deploy: warning: <svc>'s definition changed; apply it by hand (ops/README.md section 11)` and goes on with the running one.
- `.env`'s `MIERU_CLICKHOUSE_CONFIG` and `MIERU_ALLOY_CONFIG` are set to the tree hashes of `ops/clickhouse` and `ops/alloy` (`git rev-parse HEAD:ops/alloy`), which `compose.prod.yaml` puts in each service's `mieru.config` label. Then `up -d --no-deps --wait` brings `clickhouse`, `alloy` and `caddy` to the commit: Compose recreates the one whose service or folder changed and leaves the others running. A recreate of `clickhouse` takes it down for seconds; the writer holds the events in the stream. A recreated `alloy` reads its config again and goes on with each container's log where it stopped (the `alloy-data` volume).
- Each unit of `ops/backup/systemd/` unlike the one in `/etc/systemd/system/` is installed with `sudo install -m 0644`, then `sudo systemctl daemon-reload`, and the timers among them `sudo systemctl enable --now`: `deploy: backup units installed: <names>`. With every unit as installed, the step makes no `sudo` call. `deploy`'s passwordless sudo comes from `ops/bootstrap.sh`.

**Migrations.** `alembic upgrade head` runs in a one-off `api` container of the new image (`run --rm --no-deps`), while the old containers keep serving. A migration waits at most 10 s for a lock (`lock_timeout` in `migrations/env.py`). A failed migration stops the deploy before `.env` changes and before any restart; the log ends with `deploy: Postgres migrations failed; nothing was restarted`. Then `python -m mieru.tools.ch_migrate` runs the same way and applies the pending files in `/app/clickhouse`. Its failure stops the deploy too, with `deploy: ClickHouse migrations failed; nothing was restarted`, and the line above it names the file. That is why every migration must work with the code already running (expand, migrate, contract: [deployment.md](../docs/architecture/deployment.md)). `docker compose -f compose.prod.yaml exec api alembic current` names the Postgres revision the database is at. This lists the ClickHouse files applied:

```bash
docker compose -f compose.prod.yaml exec clickhouse sh -c \
  'clickhouse-client -u mieru --password "$CLICKHOUSE_PASSWORD" -q "SELECT name FROM mieru.schema_migrations ORDER BY version"'
```

## 7. After a reboot

Docker starts on boot and every service has `restart: unless-stopped`, so the stack comes back by itself. Check it with `docker compose -f compose.prod.yaml ps`: every service is `healthy`, except `writer`, `worker` and `alloy`, which have no healthcheck and show `Up`. `docker compose -f compose.prod.yaml logs --tail 20 writer worker` shows what they did since their start.

## 8. The CI deploy key

CI connects with its own key, which can run `ops/deploy.sh` and nothing else. Its private half lives only in the store's `/deploy` folder (section 19); nobody copies it. On the Mac, from the repo root:

```bash
MIERU_HOST=<ip> ops/secrets.sh deploy-key
# secrets: /deploy holds a new DEPLOY_SSH_KEY
# secrets: the server's mieru-ci-deploy line now holds the new key
# secrets: DEPLOY_SSH_KEY deleted from GitHub's production environment
```

It makes a new ed25519 key in a temporary folder, removed when it exits, then, in this order: sets `/deploy`'s `DEPLOY_SSH_KEY` to it; replaces the line ending in `mieru-ci-deploy` in the server's `~/.ssh/authorized_keys` with `restrict,command="/srv/mieru/ops/deploy.sh" <public key> mieru-ci-deploy`, or adds it when there is none, keeping every other line; deletes the GitHub secret of the same name left from before T32 (`... holds no DEPLOY_SSH_KEY` when it's gone). The private key goes into no argv and no output. A failure stops it where it is; running it again finishes the job.

- `command=` makes sshd run the script whatever the client asks for; the client's text reaches it as `SSH_ORIGINAL_COMMAND` and must be a single sha. `restrict` turns off forwarding and the terminal.
- **What CI sends:** the sha as the command, and the store's `/server` folder on stdin, as `NAME='value'` lines. Under the forced command, the deploy's stage 2 first pipes them into `ops/server-env.sh` (section 5), so `.env` and the token file come from the store on every deploy. An empty stdin stops the deploy with `deploy: CI sent no server env; nothing was changed`; a stream `server-env.sh` refuses stops it too. Either way before any migration or restart.
- **A deploy by hand**, with your own key and so no forced command, prints `deploy: a deploy by hand keeps .env` and reads nothing from stdin.
- Your own key stays unrestricted, on its own line.
- To replace the key: run `deploy-key` again. The old key stops working the moment the server's line changes.

## 9. The GitHub `production` environment

Settings -> Environments -> New environment `production`:

- Deployment branches and tags: "Selected branches and tags", rule `main`.
- No required reviewers: a merge deploys by itself.
- No secrets: the deploy job reads its own from Infisical (section 19).
- Variables:
  - `DEPLOY_HOST`: the server's IPv4.
  - `MIERU_DOMAIN`: the dashboard's host name.
  - `DEPLOY_KNOWN_HOSTS`: the server's host key, so CI never trusts a key on first use. Take it with `ssh-keyscan -t ed25519 <ip>`, and check that its fingerprint (`ssh-keygen -lf <(ssh-keyscan -t ed25519 <ip>)`) matches the one the server prints: `ssh deploy@<ip> ssh-keygen -lf /etc/ssh/ssh_host_ed25519_key.pub`.

```bash
gh variable set DEPLOY_HOST --env production --body <ip>
gh variable set MIERU_DOMAIN --env production --body <domain>
gh variable set DEPLOY_KNOWN_HOSTS --env production --body "$(ssh-keyscan -t ed25519 <ip> 2>/dev/null)"
```

From then on, CI's `deploy` job runs after `publish` and `ops` (the three tests of section 19) on every push to `main`. It asks GitHub for an OIDC token (`id-token: write`, its only permission), which the Infisical action trades twice as the deploy identity (section 19): `/deploy` into the job's environment, masked in the log, and `/server` into `$GITHUB_WORKSPACE/server.env`, which the SSH step sends as the deploy's stdin and removes when it ends. The job ends by checking from outside that `https://<domain>/api/v1/version` and `https://in.<domain>/version` report the commit.

## 10. Roll back

A rollback is a deploy of an earlier commit on `main`; the checkout, `compose.prod.yaml`, the Caddyfile and the image all go back together.

- From GitHub: Actions -> Deploy -> Run workflow, branch `main`, with the commit's full sha. `git log --first-parent --format='%H %s' origin/main` lists the candidates.
- By hand: `ssh deploy@<ip> /srv/mieru/ops/deploy.sh <sha>`.

Migrations follow expand, migrate, contract, so the previous image still works with the newer schema. A rollback never undoes a migration. From T05 on, the older commit's deploy runs `alembic upgrade head` too, which does nothing while its image knows the database's revision. An image older than the database's revision doesn't know it, and Alembic fails with `Can't locate revision identified by '<revision>'`. From T16 on, `deploy.sh` recognises that failure, logs `Postgres is ahead of this image (a rollback): migrations skipped`, and goes on with the restarts ([decision 57](../docs/architecture/decisions.md)). Any other migration failure still stops the deploy before any restart. ClickHouse is just as lenient: when the database has a file the older image doesn't, `ch_migrate` prints a warning and goes on, since the schema only expands. A commit from before T05 runs no migrations, and its code doesn't read the tables.

Rolling back across a migration therefore works for a target at T16 or later. A T05-T15 commit's `deploy.sh` still stops at `Can't locate revision` while the database is at `0002` or later, before any restart, so nothing breaks: fix forward instead, or redeploy the newer commit. That a rollback can skip a migration relies on every migration being expand-only; a migration that drops or renames something must wait until no deployable commit reads it. A commit from before T04 has no `ops/deploy.sh`. The CI key refuses it, because it would lock CI out, so roll back to it by hand only. The server then has no `deploy.sh` either, so deploy the next commit from a local checkout at T04 or later, which pipes its copy of the script:

```bash
ssh deploy@<ip> 'bash -s -- <newer sha>' < ops/deploy.sh
```

**The web app** rolls back with the rest. A commit from before T28 has no `mieru-web` image, so its deploy skips the web install, and its Caddyfile answers "Mieru is coming soon"; `current` keeps naming the last release. Deploying a T28 or later commit installs its release again. The assets of the releases from the last 30 days stay in `/opt/mieru/web/assets/`, so tabs opened before the rollback keep loading their chunks.

A failed deploy stops where it failed: the services it hadn't reached keep the old version. Read its output in the Actions log, then either fix forward with a new commit or roll back.

## 11. Changes that deploy.sh doesn't apply

Since T32 a deploy brings `clickhouse`, `alloy`, `caddy` and the backup units to its commit (section 6). What stays manual:

- **A change to the `postgres` or `redis` service** in `compose.prod.yaml` (an image version, a volume, a limit, a command). The deploy only warns, `deploy: warning: <svc>'s definition changed; apply it by hand (ops/README.md section 11)`. Apply it after the deploy, when a short outage is fine; every app reconnects by itself. A new major version of Postgres can't start on the old data folder: it needs a dump and a restore, which this runbook doesn't cover yet. Anything else:

  ```bash
  cd /srv/mieru && docker compose -f compose.prod.yaml up -d --no-deps --wait postgres
  ```

- **A step a commit needs before its own deploy** can run, such as a folder on the host or a value the store must hold first: the "Once, before" blocks below are such steps, written for their tasks.
- **`ops/bootstrap.sh`'s own changes** (packages, Docker's settings, sudoers, swap): run it again (section 3).

A deploy by hand of a commit from before T32 runs its own older steps, which leave all of this as it is.

**Once, before T18's merge: the read-only ClickHouse user.** T18 gives `clickhouse` a users file (`ops/clickhouse/users.xml`) and a second password, and the api reads as `mieru_reader` from then on. If the merge deploys first, the new api connects as a user ClickHouse doesn't know, and the deploy stops at its `/health/ready`. So, after the branch is pushed and before the merge, as `deploy`:

```bash
cd /srv/mieru
grep -q '^CLICKHOUSE_READER_PASSWORD=' .env || echo "CLICKHOUSE_READER_PASSWORD=$(openssl rand -hex 32)" >> .env
git fetch --quiet origin t18-stats-query-builder && git checkout --quiet --detach FETCH_HEAD
docker compose -f compose.prod.yaml up -d --wait clickhouse
docker compose -f compose.prod.yaml exec clickhouse sh -c 'clickhouse-client -u mieru_reader --password "$CLICKHOUSE_READER_PASSWORD" -q "SELECT currentUser()"'
```

The last line prints `mieru_reader`. ClickHouse is down for a few seconds: the writer holds the events in the stream, and the old api's install check fails until it's back. Leave the checkout on the branch until the merge's deploy moves it. Back on an older commit, `users.xml` would be gone, and on its next start Docker would mount an empty folder in its place.

The same holds for any later rollback past T18 (section 10): the checkout loses `users.xml` while `clickhouse` still mounts it. Before rolling forward again, remove the empty folder Docker may have left (`sudo rmdir ops/clickhouse/users.xml`, only if it is a folder), and after that deploy recreate `clickhouse` as above.

**Once, before T28's merge: the web app's folder and Caddy's mount.** T28 serves the dashboard from `/opt/mieru/web`, which `caddy` mounts read-only and `deploy.sh` writes to as `deploy`. If the merge deploys first, the server's older `deploy.sh` runs stage 1 without the web steps, and T28's stage 2 stops at its start with `/opt/mieru/web is not a directory deploy can write to`: the checkout is at the new commit, but nothing is migrated or restarted. And Caddy, not yet recreated, has no mount to serve the files from. So, after the branch is pushed and before the merge, as `deploy`:

```bash
cd /srv/mieru
sudo install -d -o deploy -g deploy /opt/mieru/web
git fetch --quiet origin t28-web-deploy && git checkout --quiet --detach FETCH_HEAD
docker compose -f compose.prod.yaml up -d --no-deps --wait caddy
```

Recreating `caddy` takes both sites down for a few seconds. Until the merge's deploy installs the first release, `https://<domain>/` answers 404 (the api still answers). Leave the checkout on the branch until the merge's deploy moves it. A server bootstrapped after T28 has the folder already (`ops/bootstrap.sh`).

**The first push of `mieru-web`.** GHCR may create a new package as private, and the server pulls without a token. If the first deploy after the merge stops with `no web image for <sha>`, nothing is migrated or restarted yet (stage 1 checks it, and stage 2 again before migrating): in GitHub, Packages -> `mieru-web` -> Package settings -> Change visibility -> Public, then re-run the Deploy workflow (Actions -> Deploy -> Re-run jobs).

**After a change to `users.xml` or `low-memory.xml`.** Compose mounts each as a single file, and a checkout replaces the file rather than rewriting it, so the running container keeps reading the old copy (or none at all), and on its own `up -d` sees no change to apply. Since T32 the folder's tree hash in the `mieru.config` label is that change, and the deploy recreates `clickhouse` (section 6). Before T32 it was recreated by hand after the deploy:

```bash
cd /srv/mieru && docker compose -f compose.prod.yaml up -d --force-recreate --wait clickhouse
```

T19 is such a change: it adds the reader's limits over all its queries at once. Until the recreate, the old per-query limits hold and nothing breaks. Check it afterwards:

```bash
docker compose -f compose.prod.yaml exec clickhouse sh -c "clickhouse-client -u mieru_reader --password \"\$CLICKHOUSE_READER_PASSWORD\" -q \"SELECT getSetting('max_concurrent_queries_for_user'), getSetting('max_memory_usage_for_user')\""
```

It prints `16	805306368`.

**Once, before T24's merge: the backups.** T24 gives `clickhouse` a volume at `/backups` and a config file that declares the disk `backups` (`ops/clickhouse/backups.xml`), and adds the systemd timers that run `ops/backup/backup.sh`. `deploy.sh` doesn't recreate `clickhouse`, and without the disk the ClickHouse backup fails. So, after the branch is pushed and before the merge, as `deploy`:

1. Create the R2 bucket and its token, and type the `.env` lines (section 16).
2. Check out the branch, recreate `clickhouse` and install the units:

   ```bash
   cd /srv/mieru
   git fetch --quiet origin t24-backups && git checkout --quiet --detach FETCH_HEAD
   docker compose -f compose.prod.yaml up -d --force-recreate --wait clickhouse
   for unit in mieru-backup@.service mieru-backup-postgres.timer mieru-backup-clickhouse.timer; do
     sudo install -m 0644 "ops/backup/systemd/$unit" "/etc/systemd/system/$unit"
   done
   sudo systemctl daemon-reload
   sudo systemctl enable --now mieru-backup-postgres.timer mieru-backup-clickhouse.timer
   ```

3. Start each backup once and read its last line (section 16): `backup: postgres ... uploaded` and `backup: clickhouse ... uploaded`.

ClickHouse is down for a few seconds: the writer holds the events in the stream. Leave the checkout on the branch until the merge's deploy moves it. The units are installed by hand here, because `ops/bootstrap.sh` also upgrades packages, which may restart Docker; its next run installs the same units again. A server bootstrapped after T24 has them already.

**Once, before T25's merge: monitoring.** T25 adds `alloy`, `/health/pipeline` and the backups' last-success files. `deploy.sh` doesn't start `alloy`, and the backup unit that names the files' folder is installed by hand. So, after the branch is pushed and before the merge, as `deploy`:

1. Create the Grafana Cloud stack, type Alloy's two lines and write its token file (section 18), all but its `up -d alloy`.
2. Check out the branch, create the folder, reinstall the backup unit and start Alloy:

   ```bash
   cd /srv/mieru
   git fetch --quiet origin t25-server-monitoring && git checkout --quiet --detach FETCH_HEAD
   sudo install -d -o deploy -g deploy -m 0755 /var/lib/mieru/metrics
   sudo install -m 0644 ops/backup/systemd/mieru-backup@.service /etc/systemd/system/mieru-backup@.service
   sudo systemctl daemon-reload
   docker compose -f compose.prod.yaml up -d alloy
   sudo systemctl start mieru-backup@postgres && cat /var/lib/mieru/metrics/backup_postgres.prom
   ```

   The last line prints `mieru_backup_last_success_timestamp_seconds{kind="postgres"} <now>`. In Grafana Cloud's Explore, `node_memory_MemTotal_bytes{env="prod"}` has a series within a minute.

Leave the checkout on the branch until the merge's deploy moves it. A server bootstrapped after T25 has the folder already (`ops/bootstrap.sh`).

## 12. Create a site

Until the sites API (T17), sites are created by hand, in the running `api` container:

```bash
cd /srv/mieru
docker compose -f compose.prod.yaml exec api python -m mieru.tools.create_site \
  --org-name <name> --domain <domain> --timezone Europe/Kyiv
# site_id=1 organization_id=<uuid> domain=<domain>
```

- The domain is stored lowercase, without a leading `www.`. `--timezone` is an IANA name and defaults to `UTC`.
- For another site of the same organization, pass `--org-id <uuid>` from the first output instead of `--org-name`.
- For a site of a user who has signed up, pass `--org-id` with the id of their personal organization: `organizations[0].id` in their `GET /api/v1/me`, or `SELECT o.id, o.name FROM organizations o JOIN memberships m ON m.organization_id = o.id JOIN users u ON u.id = m.user_id WHERE u.email = '<email>'` in `psql`.
- On an error the tool writes nothing and exits 1 with the reason on stderr: `conflict` (the domain is taken), `not_found` (no such organization) or `validation_failed` (an unknown timezone).
- What exists: `docker compose -f compose.prod.yaml exec postgres psql -U mieru -d mieru -c 'SELECT id, domain, timezone, status FROM sites'`.

**Accounts without a sender.** Registration in production answers `500` until a Resend sender (not planned yet): the dev outbox can't write under `/app` in the image ([decision 60](../docs/architecture/decisions.md)). The user row is committed first, so each such attempt leaves an unverified account. To see them: `docker compose -f compose.prod.yaml exec postgres psql -U mieru -d mieru -c 'SELECT id, created_at, email_verified_at FROM users'`.

**Install the script** on the site: put this in every page's `<head>`, with the domain exactly as `create_site` printed it.

```html
<script>window.mieru=window.mieru||function(){(mieru.q=mieru.q||[]).push(arguments)}</script>
<script defer data-domain="<domain>" src="https://in.<mieru domain>/js/p.js"></script>
```

- The first line is optional. It queues `mieru(...)` calls made before the script loads.
- A site with a Content-Security-Policy needs `https://in.<mieru domain>` in both `script-src` and `connect-src`.
- The script sends nothing from an automated browser, a `file:` page, or a browser where `localStorage.mieru_ignore` is `"true"`. To keep your own visits out, run `localStorage.mieru_ignore = 'true'` in the site's console.

**Check that events arrive.** Open a page of the site in a normal browser window. DevTools, Network shows `p.js` and then `POST /api/event` with `202`. Within a few seconds the event is in ClickHouse:

```bash
docker compose -f compose.prod.yaml exec clickhouse sh -c \
  'clickhouse-client -u mieru --password "$CLICKHOUSE_PASSWORD" -q "SELECT timestamp, name, hostname, pathname FROM mieru.events WHERE site_id = <site_id> ORDER BY timestamp DESC LIMIT 5"'
```

If nothing arrives:
- `curl -sI https://in.<mieru domain>/js/p.js` should show `200`;
- a `202` with `x-mieru-dropped: unknown_site` means `data-domain` doesn't match a site. A new site reaches ingest's cache within 30 s;
- `docker compose -f compose.prod.yaml logs --tail 50 writer` shows `batch_inserted` or `batch_failed`.
- a `202` with `x-mieru-dropped: bot` or `spam_referrer` means ingest filtered it: a test with `curl` needs a browser's `-A`, and a referrer on the spam list never counts.

**What ingest turned away.** Each ingest container logs a line a minute while traffic comes in:

```bash
docker compose -f compose.prod.yaml logs --since 10m ingest-1 ingest-2 | grep -E 'events_counted|redis_unavailable|fallback_'
```

`events_counted` gives `accepted` and the drops by reason, per container, so add the two up. `redis_unavailable`, `fallback_full`, `fallback_drained` and `fallback_lost` trace a Redis outage ([observability.md](../docs/architecture/observability.md)).

## 13. Refresh the referrer spam list

`apps/backend/src/mieru/ingest/referrer_spam.txt` is Matomo's public-domain [`spammers.txt`](https://github.com/matomo-org/referrer-spam-list), pinned at the commit its first line names. Refresh it in a normal change, a few times a year, from the repo root:

```bash
SHA=$(gh api repos/matomo-org/referrer-spam-list/commits/master --jq .sha)
{ echo "# matomo-org/referrer-spam-list spammers.txt at $SHA (public domain)"
  curl -fsSL "https://raw.githubusercontent.com/matomo-org/referrer-spam-list/$SHA/spammers.txt"
} > apps/backend/src/mieru/ingest/referrer_spam.txt
uv run --directory apps/backend pytest tests/unit/ingest/test_bots.py
```

The deploy ships it with the image, and each ingest reads it once at startup: `startup_complete` logs `spam_domains`.


## 14. The country database

Ingest sets each event's country from DB-IP's free "IP to Country Lite" file ([decision 51](../docs/architecture/decisions.md)). The image carries it at `/app/data/dbip-country-lite.mmdb`: CI runs `ops/fetch-geoip.sh` before every image build, which downloads the current month's file, or the month before's early in a month. So each deploy brings the file of its build, and a rollback brings its own back. There is nothing to refresh on the server; a month without a merge still gets a new file with the monthly Dependabot PR.

Check which file each ingest loaded:

```bash
docker compose -f compose.prod.yaml logs ingest-1 ingest-2 | grep -E 'startup_complete|geoip_unavailable'
```

`startup_complete` logs `geoip` as the file's build date. A `geoip_unavailable` warning (`path`, `error_type`) means the file is missing or isn't a MaxMind DB: ingest still serves, and every country is `ZZ` until an image with a good file is deployed. A file corrupt past its header raises no warning and gives `ZZ` for every lookup; CI's smoke step keeps such an image from being published, and on a running server it shows as countries that are all `ZZ`. When db-ip.com is down, the CI step fails and nothing is published; run the job again later.

The data is under CC BY 4.0, which asks for credit where it is shown: "IP Geolocation by DB-IP" with a link to <https://db-ip.com>, under the dashboard's countries panel (T22) and in the README.

## 15. The deploy drill

`ops/drills/deploy-under-traffic.sh` proves that a deploy loses no events ([decision 56](../docs/architecture/decisions.md)). It sends a steady stream of page views through `https://in.<domain>` while `deploy.sh` restarts every app container. Then it checks that every event got `202` and is in ClickHouse exactly once. Run it from the repo root on the Mac, after a change to `deploy.sh`, the Caddyfile, the app services in `compose.prod.yaml`, or the way ingest or the writer shut down:

```bash
MIERU_HOST=<ip> MIERU_DOMAIN=<domain> ops/drills/deploy-under-traffic.sh              # redeploys the commit the server runs
MIERU_HOST=<ip> MIERU_DOMAIN=<domain> ops/drills/deploy-under-traffic.sh --sha <sha>  # deploys that commit on main, e.g. a rollback
ops/drills/deploy-under-traffic.sh --local   # the prod stack rehearsed on the Mac (README.md)
```

- **What it does.**
  - It connects as `deploy` with your own key and looks up the site `deploy-drill.invalid` (organization "Deploy drill"). If the site doesn't exist, it creates it with `create_site`.
  - Each ingest replica reloads its sites every 30 s, each on its own clock, so for up to 30 s a new site is known to one replica only, and the other drops its events as `unknown_site`. A site younger than 35 s, by the server's clock, makes the drill wait out the rest; a first run waits about 35 s.
  - It sends a probe event every 3 s, for up to 45 s, until ingest accepts one.
  - It sends `--rate` events a second (default 20, at most 50) for 5 s, then through `ops/deploy.sh <sha>`, then for 5 s more. Each event is a page view of `/drill/<run>/<n>`, sent with a browser's user agent.
  - It waits up to 90 s for the writer, and counts the run's rows.
  - `--local` swaps the deploy for the same restart order without git or migrations.
- **What it prints.** The deploy's `==>` steps as they happen, then the result. The numbers come from the server run in T15:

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

- **Exit codes.**
  - `0` is the `PASS` above.
  - `1` means an event failed (by status; `000` is no answer, shown with curl's exit code, such as `28` for a timeout), was dropped (by reason), is missing, or was stored twice. The result then lists the first 20 missing and doubled paths, and the stream's `XLEN` and pending count.
  - `2` means the drill couldn't run: a usage error, a missing tool or variable, SSH, the probe, a failed deploy, or a ClickHouse it couldn't read. Past the preflight the result still prints, but proves nothing.
- **The files** in the run's directory. Both logs count seconds from the drill's start, on one clock:
  - `sent.log`: one line per event, `<n> <second it started> <status> <curl exit code> <dropped>`;
  - `deploy.log`: the deploy's whole output, each line after the second it arrived;
  - `clickhouse-errors.log`: errors from the readings of ClickHouse, usually empty.

  Neither they nor the output hold an address or a secret: ssh runs with `-q`, and curl's own messages, which name the host, are left out.
- **The drill's rows** stay in ClickHouse, under the drill site only: about 900 a run at the default rate, 904 in T15's server run. They never mix with a real site's.
- **A failure.** Match the failed events' second in `sent.log` with the deploy's steps in `deploy.log`:
  - failures while an ingest replica restarts point at Caddy's retries or ingest's shutdown;
  - missing events that were answered `202` point at the writer: `docker compose -f compose.prod.yaml logs --since 10m writer`.
- **Ctrl+C** ends the drill and its traffic. A deploy already running goes on to its end: it runs as a background job, which ignores Ctrl+C, and so does its ssh. A dropped connection still cuts a deploy short at its next line of output, like a failed deploy: run `ssh deploy@<ip> /srv/mieru/ops/deploy.sh <sha>` again.

## 16. Backups

Postgres is dumped every night at 02:30 UTC and ClickHouse is backed up every Sunday at 03:00 UTC to a Cloudflare R2 bucket, encrypted on the server before the upload. Postgres is kept 30 days and ClickHouse 28. The design is in [deployment.md](../docs/architecture/deployment.md) "Backups and restore".

**The bucket and its token.** In Cloudflare, R2 Object Storage:

1. Create bucket `mieru-backups`, location automatic. Its settings show the S3 API URL; the endpoint is that URL without the bucket, `https://<account id>.r2.cloudflarestorage.com`.
2. Manage API tokens -> Create API token: permission "Object Read & Write", "Apply to specific buckets only" with `mieru-backups`, no expiry. The page shows the Access Key ID and the Secret Access Key once: paste them into the store's `/server` (section 19) before closing it.
3. For the restore drill on the Mac (section 17), a second token, "Object Read only", on the same bucket only. Its two keys go into the store's `/restore`.

A token scoped to one bucket can't list the account's buckets, so rclone runs with `no_check_bucket`.

**The passphrase.** `BACKUP_PASSPHRASE` encrypts every backup. Without it no backup can be read. `ops/secrets.sh generate` sets it in `/server`, with `openssl rand -hex 32`, if it's unset. The same `.env` line is read three ways: by systemd for the timers, by Compose, and by bash in the recovery below (`. ./.env`). They treat `$`, `\`, quotes, backticks, `#` and spaces differently, so a passphrase with any of them could make the backups with one key and the recovery read them with another, and every backup would read as a wrong passphrase on the day it's needed; `server-env.sh` refuses such a value (section 5). Copy it from Infisical into the password manager too, so that losing the store doesn't lose the backups. Never change it: the backups made before would still need the old one, so `server-env.sh` refuses a new one.

**The values.** `R2_ENDPOINT` (`https://<account id>.r2.cloudflarestorage.com`), `R2_BUCKET`, `R2_ACCESS_KEY_ID`, `R2_SECRET_ACCESS_KEY` and `BACKUP_PASSPHRASE` live in the store's `/server` (section 19) and reach `.env` with the rest (section 5). Nothing is typed on the server.

**The timers.** `ops/bootstrap.sh` installs `mieru-backup@.service` and its two timers and enables them. Each run is `ops/backup/backup.sh postgres|clickhouse` as `deploy` in `/srv/mieru`, with `.env` as its environment, and logs to journald. `Persistent=true` starts a run missed while the server was off at the next boot.

```bash
systemctl list-timers 'mieru-backup*'                 # both timers, with their next run
sudo systemctl start mieru-backup@postgres            # a backup now; returns when it's done
journalctl -u mieru-backup@postgres -n 20 --no-pager
sudo systemctl start mieru-backup@clickhouse
journalctl -u mieru-backup@clickhouse -n 20 --no-pager
```

A success ends with `backup: <kind> <stamp> uploaded: <n> tables, <rows> rows, <bytes> bytes; pruned <k>`. `<stamp>` is the run's UTC time, `YYYYMMDDTHHMMSSZ`; `pruned` counts the backups past their retention that the run deleted. A failure ends with `backup: <kind> <stamp> failed: <step>; removing its partial objects, pruning nothing`, and `systemctl status mieru-backup@<kind>` shows `failed`. Nothing alerts on a failure yet, so read the journal after a night (an alert is an open question for T25).

- **A missing variable** exits 2 with `backup: R2_ENDPOINT is not set` (or another name): `.env` lacks that line, which a `.env` written by `server-env.sh` never does (section 5).
- **`Code: 318 ... 'backups.allowed_disk' configuration parameter is not set ... (INVALID_CONFIG_PARAMETER)`**, then `failed: BACKUP DATABASE mieru to /backups/...`: `clickhouse` wasn't recreated after T24, so it has neither `backups.xml` nor the volume at `/backups` (section 11).
- **The bucket** holds `postgres/<stamp>.dump`, `clickhouse/<stamp>/...` and a manifest `<kind>/<stamp>.counts` for each, every file with the suffix `.bin`. The names are clear and the content is encrypted. A backup without its manifest is incomplete: a restore never takes it, and the retention deletes it with its stamp.

## 17. Restore drill

`ops/backup/restore.sh` restores the latest complete backups into empty databases, and `ops/backup/restore-check.sh` proves that every table holds the rows its backup's manifest counted. The drill runs on the Mac against R2, into the Compose project `mieru-restore`, whose volumes are its own ([decision 78](../docs/architecture/decisions.md)). Target: under an hour from the start to `PASS`. Run it before launch, and after a change to `ops/backup/`.

From the repo root, with Docker running. `ops/secrets.sh restore` opens a `bash` with the store's `/restore` in its environment (section 19): the read-only token's keys, and the endpoint, bucket and passphrase of `/server`. The drill's databases hold production data, accounts and password hashes included, so the last steps remove them.

```bash
ops/secrets.sh restore
SECONDS=0
drill() { docker compose -p mieru-restore -f compose.prod.yaml --env-file ops/rehearsal.env "$@"; }
drill down -v                                   # an earlier drill's volumes, if any
drill up -d --wait postgres clickhouse          # empty databases
ops/backup/restore.sh --project mieru-restore --env-file ops/rehearsal.env
# its last line, run as it is:
ops/backup/restore-check.sh --postgres <stamp> --clickhouse <stamp> --project mieru-restore --env-file ops/rehearsal.env
echo "drill: $((SECONDS / 60)) min $((SECONDS % 60)) s"
drill down -v                                   # the production data leaves the Mac
exit                                            # the secrets leave with the shell
```

- **What `restore.sh` does.**
  - Without `--postgres` or `--clickhouse`, each kind is `latest`: the newest stamp that has a manifest. `--postgres <stamp>` and `--clickhouse <stamp>` take an older one.
  - It reads both manifests first: a wrong passphrase stops it there, before anything is written.
  - It refuses a database that has tables, with `restore: refused: Postgres has <n> tables and ClickHouse's mieru has <m>; ...`, exit 1, and changes nothing. Start again on fresh volumes (`drill down -v`, then `drill up ...`).
  - It downloads the ClickHouse backup into the volume at `/backups`, restores Postgres in one transaction, runs `RESTORE DATABASE mieru`, then deletes the download.
  - If Postgres was restored and ClickHouse failed, it says so: start again on fresh volumes.
- **What it prints**: the stamps and the steps, then the command to run.

  ```text
  restore: postgres <stamp>, clickhouse <stamp>
  restore: postgres <stamp> restored
  restore: clickhouse <stamp> restored; now prove the counts:
  ops/backup/restore-check.sh --postgres <stamp> --clickhouse <stamp> --project mieru-restore --env-file ops/rehearsal.env
  ```

- **The result block**, `restore-check.sh`'s output and the timing line. Paste it into the task's PR:

  ```text
  restore-check: postgres <stamp>, <d>d <h>h <m>m old
  restore-check: clickhouse <stamp>, <d>d <h>h <m>m old
  kind        table                                 expected        actual  verdict
  postgres    <table>                                 <rows>        <rows>  ok
  ...
  clickhouse  <table>                                 <rows>        <rows>  ok
  PASS: <n> tables match
  drill: <m> min <s> s
  ```

  The Postgres backup is at most a day old, and the ClickHouse one at most a week. ClickHouse counts only its MergeTree tables, as the backup did: a materialized view has no rows of its own.
- **Exit codes of `restore-check.sh`.** `0` is the `PASS` above. `1` ends with `FAIL: <kind>/<table>, ...`; those tables' lines say `MISMATCH`, and `-` as the actual count means the table is missing. `2` means it couldn't run: a usage error, a missing variable, a manifest it couldn't read, or a database that didn't answer.

**Recovery on a new server.** Written, not run ([decision 78](../docs/architecture/decisions.md)). Losing the server loses the analytics since the last Sunday's backup and the accounts since last night's.

1. Order a server and its firewall, and bootstrap it (sections 1 to 3).
2. Write its `.env` and token file from the store by hand (section 5). Its `MIERU_TAG` is then the newest commit on `main`, normally the one the old server ran. `/server` holds every value, the same `BACKUP_PASSPHRASE` included; if the store is lost too, the passphrase is in the password manager.
3. Stop the timers until the restore is checked, so that no backup of the empty databases becomes the latest:

   ```bash
   sudo systemctl stop mieru-backup-postgres.timer mieru-backup-clickhouse.timer
   ```

4. Start only the databases, from the checkout step 2 left at that commit. No Deploy run yet: a deploy migrates (section 6), and a database with tables makes the restore refuse.

   ```bash
   cd /srv/mieru
   docker compose -f compose.prod.yaml up -d --wait postgres redis clickhouse
   ```

   `clickhouse` starts with an empty `mieru.config` label, so the first deploy recreates it once; its volume keeps the restored data.
5. Restore and check, with `.env` as the environment:

   ```bash
   cd /srv/mieru
   ( set -a && . ./.env && set +a && ops/backup/restore.sh )
   ( set -a && . ./.env && set +a && ops/backup/restore-check.sh --postgres <stamp> --clickhouse <stamp> )
   ```

6. Switch DNS: the two A records of section 4 to the new IPv4. Set their TTL to 1 min a few minutes before, so the switch takes a minute. Wait until `dig +short A <domain> @1.1.1.1` and `@8.8.8.8` print the new IPv4 for both names. Nothing on the new server starts `caddy` before this: until DNS names the new server, Let's Encrypt's HTTP challenge would reach the old address and fail, and five failures in an hour block the name for an hour.
7. CI: a deploy key on the new server, `MIERU_HOST=<new ip> ops/secrets.sh deploy-key` (section 8), and the `production` environment's `DEPLOY_HOST` and `DEPLOY_KNOWN_HOSTS` set to the new server (section 9). With them, step 8 can be a Deploy run from CI.
8. One deploy brings up the rest of the stack, as on a fresh server (section 6): the migrations find the restored schema and have nothing to do, then `clickhouse`, `alloy` and `caddy`, the app services and the web app's files. Nothing is started by hand. Either:
   - Actions -> Deploy -> Run workflow, branch `main`, with `main`'s full sha (`git rev-parse origin/main`). It needs step 7, and writes `.env` from the store again.
   - Or by hand, from the Mac, which works before step 7 too: `ssh deploy@<new ip> /srv/mieru/ops/deploy.sh <main's full sha>`. A deploy by hand keeps `.env`, so it runs on the one step 2 wrote from the store through section 5's pipe.

   Caddy asks Let's Encrypt for both certificates when it starts: wait for its two `certificate obtained successfully` lines, then run the checks of section 6.
9. Start the timers again, and one backup of each kind (section 16):

   ```bash
   sudo systemctl start mieru-backup-postgres.timer mieru-backup-clickhouse.timer
   ```

## 18. Monitoring

One Grafana Alloy container (`alloy` in `compose.prod.yaml`, its config in `ops/alloy/config.alloy`) sends the server's metrics and logs over OTLP to a Grafana Cloud stack ([decision 80](../docs/architecture/decisions.md)). It runs privileged and as root, and reads the Docker and containerd sockets, `/`, `/proc`, `/sys`, `/var/lib/docker` and the backups' folder, all read-only. Every 30 s it scrapes:

| Metric | From | Labels besides `env` |
|---|---|---|
| `node_cpu_seconds_total`, `node_load1`, `node_load5`, `node_load15` | the host | `cpu`, `mode` |
| `node_memory_MemTotal_bytes`, `node_memory_MemAvailable_bytes`, `node_memory_SwapTotal_bytes`, `node_memory_SwapFree_bytes` | the host | |
| `node_filesystem_avail_bytes`, `node_filesystem_size_bytes` | the host's disks, not `/run` or container layers | `mountpoint`, `device`, `fstype` |
| `mieru_backup_last_success_timestamp_seconds` | `/var/lib/mieru/metrics/backup_<kind>.prom` (section 16) | `kind` |
| `container_memory_working_set_bytes`, `container_spec_memory_limit_bytes`, `container_cpu_usage_seconds_total` | cAdvisor, the `mieru-prod` containers only | `container` (the Compose service: `api`, `ingest-1` ...), `name` |

Only these names leave, so the stack holds about 100 series of the free tier's 10k. Each series also has `env` (`prod`, or `rehearsal` on the Mac), `job` (`integrations/unix` or `integrations/cadvisor`) and `instance` (the domain). Every `mieru-prod` container's log goes too, except Alloy's own and Postgres's `DETAIL:` and `CONTEXT:` lines, which can hold row values (deployment.md "Privacy in logs"). In Loki a line's stream labels are `service_name` (the Compose service) and `deployment_environment`, and `container` and `env` are its structured metadata, so `{service_name="api"}` selects the api's lines.

**The apps' telemetry (T29).** `ingest-1`, `ingest-2`, `api`, `writer` and `worker` send their own traces and metrics over OTLP/HTTP to `alloy:4318` (`OTEL_EXPORTER_OTLP_ENDPOINT` in `compose.prod.yaml`; [decision 82](../docs/architecture/decisions.md)). Alloy joins `internal` for that, and no port publishes 4318 on the host. Its receiver `apps` passes only the `mieru.*` metrics, takes `service.version` off them (the traces keep it), adds the same `env` label as the host's, and sends them and the traces through the batch processor to Grafana Cloud. The metrics leave every 60 s; one trace in ten is kept (`OTEL_TRACES_SAMPLER_RATIO`, 0.1 by default). In Prometheus, as checked on the rehearsal:

| Metric | Labels besides `env`, `job`, `instance` |
|---|---|
| `mieru_ingest_requests_total`, `mieru_ingest_duration_seconds_bucket` (`_sum`, `_count`) | `http_route` (empty for a path no route matched), `http_response_status_code` (the counter only) |
| `mieru_ingest_dropped_total`, `mieru_ingest_accepted_total` | `reason` (the dropped counter only) |
| `mieru_stream_length`, `mieru_stream_oldest_age_seconds` | |
| `mieru_writer_batch_size_bucket`, `mieru_writer_insert_duration_seconds_bucket`, `mieru_writer_insert_failures_total` | |
| `mieru_stats_query_duration_seconds_bucket`, `mieru_stats_cache_total` | `kind` / `result` |
| `mieru_worker_job_failures_total` | `task` |

`job` is the service (`ingest`, `api` ...) and `instance` the container's host name, which `compose.prod.yaml` sets to the Compose service, so the two ingest replicas keep separate series. The commit is no label, so a deploy keeps the same series rather than starting new ones. The ingest histogram is the biggest family (9 buckets × a few routes × 2 replicas); all of them add a few hundred series. A span holds only the method, the route template, the status and the attributes decision 82 lists, never an IP, a user agent, a referrer, a query string or a body. An app log line written inside a request or a job carries `trace_id` and `span_id`, and so does an unhandled error's `unhandled_error` line, though the request's span has closed by then; at 0.1, most of those traces were never kept. `mieru_ingest_accepted_total` and both results of `mieru_stats_cache_total` start at 0 when their app starts, as the two failure counters do, so their first increase counts.

**The Grafana Cloud stack.** Once: sign up for Grafana Cloud's free tier at grafana.com and create a stack in an EU region. Its name, `<stack>`, is the part before `.grafana.net` in its URL, and its Prometheus data source is named `grafanacloud-<stack>-prom` (Connections -> Data sources). The free tier holds 10k active series, runs 100k Synthetic Monitoring checks a month and takes 50k Frontend Observability sessions a month (check them on grafana.com/pricing: the checks' frequency in `ops/grafana/synthetic.tf` is set to stay under the second). Alerts email only the stack's own users, so they go to the developer's Grafana login.

**Alloy on the server.** It needs three values from the Grafana Cloud stack: the OTLP endpoint and instance id, from the stack's OpenTelemetry tile -> Configure, and an access policy token with `metrics:write`, `logs:write` and `traces:write`, generated on the same page. They are pasted into the store's `/server` folder as `GRAFANA_OTLP_ENDPOINT` (`https://otlp-gateway-<region>.grafana.net/otlp`), `GRAFANA_OTLP_INSTANCE_ID` and `GRAFANA_CLOUD_TOKEN` (section 19), and nobody types them on the server. Each deploy writes the first two into `.env` and the token into `secrets/grafana-cloud-token` through `ops/server-env.sh` (section 5), then brings `alloy` to the commit (section 6): a changed endpoint or instance id recreates it, and a new token reaches it with no restart (below). To apply a value changed in the store with no new commit, run the Deploy workflow with `main`'s full sha (section 6). Then, as `deploy` on the server:

```bash
cd /srv/mieru
docker compose -f compose.prod.yaml logs --since 2m alloy | grep -c 'level=error'   # 0
```

The deploy brings `alloy` up before it restarts the apps, so Alloy's config and its `internal` network are in place before an app sends to `alloy:4318`. An app that can't reach `alloy:4318` goes on serving, and the OpenTelemetry exporter logs its failed sends.

The token is a file, mounted as the Compose secret `grafana_cloud_token`, never a `.env` line: the `.env` is read by systemd, Compose and bash (section 16). `secrets/` is gitignored. Alloy reads the file again when it changes, so a new token needs no restart. Without the two `.env` lines, or with the empty token `bootstrap.sh` leaves, Alloy fails. The lines are optional to Compose, so the backup timers, which read the same `.env`, go on, but a deploy stops at `alloy`: it waits for each infra service (section 6) and, with Alloy crash-looping, stops before the migrations. `server-env.sh` refuses a stream missing those names, so this mostly matters for a deploy by hand. The file itself must exist: with it missing, a full `up -d` stops at `alloy`'s secret and leaves the services after it `Created`. Alloy has no healthcheck, so `docker compose ps` shows it `Up`. Its own log stays on the server (`logs alloy`), since a failure to send would otherwise be one more line to send. `401` in it means a wrong instance id or token, or a newline in the token file.

**The rehearsal on the Mac.** The prod stack of the [README](../README.md) "Production stack, rehearsed locally" sends to `grafana/otel-lgtm` (Grafana, Prometheus, Loki and an OTLP receiver in one container), which the `observability` profile of `compose.yaml` starts. `ops/rehearsal.env` points Alloy at it (`http://host.docker.internal:4318`), with `env="rehearsal"`, the dummy token `ops/alloy/rehearsal.token`, and `./.rehearsal/metrics` for the backups' files:

```bash
docker compose --profile observability up -d lgtm   # Grafana on http://localhost:3001 (admin/admin), OTLP on :4318
mkdir -p .rehearsal/metrics
printf 'mieru_backup_last_success_timestamp_seconds{kind="postgres"} %s\n' "$(date +%s)" > .rehearsal/metrics/backup_postgres.prom
prod() { docker compose -f compose.prod.yaml --env-file ops/rehearsal.env "$@"; }
prod up -d --wait                                   # the rehearsed stack, alloy included
curl -sk https://localhost/health/pipeline          # {"status":"ok","stream_length":0,"oldest_age_s":0}
prod logs --since 2m alloy | grep -c 'level=error'  # 0
```

Within a minute, in Grafana at `localhost:3001`, Explore:

- Prometheus: `node_filesystem_avail_bytes{env="rehearsal"}` has a series per disk of Docker Desktop's Linux VM, which is the host here: its disk is `/var/lib`, and there is no `/`, since the VM's root lives in memory. `mieru_backup_last_success_timestamp_seconds` is the time written above.
- Prometheus: `container_memory_working_set_bytes{env="rehearsal"}` has one series per container. cAdvisor runs in the VM too: checked on Docker Desktop 29.9, though Alloy's docs say it doesn't on a Mac. A component that fails to start stops all of Alloy, which then restarts in a loop (`prod ps` shows `Restarting`), and the `failed to evaluate config` line in `prod logs alloy` names the component.
- Loki: `{service_name="api"}` shows the api's JSON lines, with `env="rehearsal"` among their fields.
- Loki: Postgres's lines with row values stay on the server. A taken domain, `prod run --rm --no-deps api python -m mieru.tools.create_site --org-name Me --domain example.com` (`conflict`), puts an `ERROR:`, a `DETAIL:  Key (domain)=(example.com) already exists.` and a `STATEMENT:` line in `prod logs postgres`; `{service_name="postgres"}` shows the `ERROR:` and `STATEMENT:` lines only.

The apps' telemetry, with every trace kept: start the stack with `OTEL_TRACES_SAMPLER_RATIO=1 prod up -d --wait` (the shell's value wins over the env file), send an event to a site of the stack (section 12) and load its dashboard once. A minute later (the metrics leave every 60 s):

- Tempo: `{resource.service.name="ingest"}` has a `POST /api/event` trace whose span holds only `http.request.method`, `http.route` and `http.response.status_code`; `{resource.service.name="writer"}` a `writer.batch` with `rows` and `invalid`.
- Prometheus: `count by (__name__) ({__name__=~"mieru_.+", env="rehearsal"})` lists the names of the table above (the stats ones after the dashboard's load, the worker's at its start), and no other app name.
- Loki: `{service_name="api"} | json | event="request_finished"` shows the dashboard load's stats requests with a `trace_id`; in `otel-lgtm` its Trace link opens the trace in Tempo. On the stack, paste it into Tempo's search. Ingest logs no line for a normal event; its trouble lines, `redis_unavailable` and `fallback_full`, carry the id too.
- `prod stats --no-stream alloy`: its memory, now with the traces, stays well under the 320 MB limit.

`docker compose rm -sf lgtm` stops it and deletes what it received; `prod down` stops the stack. Before a change to `ops/alloy/` goes to the server, `docker run --rm -v "$PWD/ops/alloy:/etc/alloy:ro" grafana/alloy:v1.23.0 validate /etc/alloy/config.alloy` checks references and arguments, as CI's `monitoring` job does. It builds no component, so a value that fails only at run time shows in the rehearsal (`prod restart alloy`, then its log).

The Server and Pipeline dashboards (`ops/grafana/dashboards/server.json`, `pipeline.json`) work here too: Dashboards -> New -> Import, paste the file, then Environment `rehearsal`. Its data sources are picked by name, `grafanacloud-<stack>-prom` and `-logs` on the stack, `Prometheus` and `Loki` in `otel-lgtm`.

**Grafana as code.** `ops/grafana/` holds the stack's side in Terraform ([decision 80](../docs/architecture/decisions.md)), planned on each pull request that changes it and applied after its merge, behind the developer's approval, by `.github/workflows/grafana.yml` ([decision 86](../docs/architecture/decisions.md)):

| File | What it makes |
|---|---|
| `alerting.tf` | The email contact point, the one notification policy (everything to that email, again every 4 h while it fires), the folder `Mieru` and its rule groups `Server`, `Pipeline` and `Web` |
| `frontend.tf` | The Frontend Observability app `mieru-web` (T30), which the dashboard's Faro sends to: CORS for `https://<domain>` and `https://localhost` (the rehearsal), geolocation off; it goes through the provider `grafana.cloud`, which talks to Grafana Cloud's API with `GRAFANA_CLOUD_ACCESS_POLICY_TOKEN`, and finds the stack's id by `stack_name`. Output `faro_collector_url` |
| `synthetic.tf` | Three checks every 5 min from three EU probes: `mieru-dashboard` (`https://<domain>/`), `mieru-ingest` (`https://in.<domain>/health`), `mieru-pipeline` (`https://<domain>/health/pipeline`, 503 when the stream is behind; a body without `"status":"ok"`, such as the web app's page when Caddy doesn't route the path to the api, fails too); each alerts on more than one failed run in 15 min, and the two domains when their certificate has under 14 days left |
| `dashboards.tf`, `dashboards/server.json` | The Server dashboard: root disk, host memory, each container's memory against its limit and its peak, the time since each backup, the containers' logs |
| `dashboards.tf`, `dashboards/pipeline.json` | The Pipeline dashboard (uid `mieru-pipeline`, the same variables): ingest requests by route and status, its p50/p95/p99, events accepted and dropped by reason, the stream's length and oldest age, batch size, insert duration, writer failures, stats p95 by kind, the cache hit ratio, job failures, the apps' logs |
| `versions.tf`, `variables.tf` | Terraform 1.17, provider `grafana/grafana` `~> 5.3` (exact versions and checksums in `.terraform.lock.hcl`), the state in the R2 bucket `mieru-tfstate` at the endpoint of `AWS_ENDPOINT_URL_S3`; `domain`, `alert_email` (sensitive: a plan shows `(sensitive value)`), `stack_name` |

The rules of `Server`, each on `env="prod"`:

| Rule | Fires when |
|---|---|
| Disk over 70% | `/` is over 70% full for 10 min |
| Host memory under 10% | `MemAvailable / MemTotal` < 10% for 10 min |
| Container near its memory limit | A container's working set > 90% of its `mem_limit` for 10 min |
| Postgres backup stale, ClickHouse backup stale | The last success is over 26 h (Postgres) or 8 days (ClickHouse) old, or no metric came in the last hour: a shorter gap in Alloy's sends doesn't fire them |
| Alloy silent | No host metric for 10 min: Alloy, the server or the token is down |

The rules of `Pipeline`, on the apps' metrics and `env="prod"`. No data is `OK` in each: a histogram has no series until its first request, and the two rules above and the checks cover a stack that sends nothing:

| Rule | Fires when |
|---|---|
| Ingest p99 over 100 ms | `/api/event`'s p99, over both replicas, is above 100 ms for 5 min |
| Drops over 1% of accepted | Drops other than `bot` are over 1% of the accepted events for 10 min (5-min rates); drops with nothing accepted fire too, since ingest exports `accepted` at 0 from its start and a missing rate counts as 0 |
| Writer failing | Failed writer cycles in two 60-s sends in a row: a failing insert, Redis or ClickHouse down |
| Stats p95 over 1 s | One kind's query p95 is above 1 s for 10 min (cache misses only) |
| Worker job failed | Any job failure in the last hour; the worker adds a zero at its start, so the first one counts |

The rules of `Web`, on the Loki lines Faro's collector writes for the app `mieru-web` (stream labels `app_id`, the app's id, and `kind`; a web vital's line holds its value under its own name, `lcp`, `inp`, `cls`, read with `logfmt`). The budgets are `docs/frontend.md` section 2's. A vitals rule fires only on at least 20 measurements of its vital in its 24-h window (query B; the condition is a math expression on A and B), so one slow session on a quiet day doesn't. No data is `OK`: no visit, no signal; but for the watchdog, which fires on exactly that. Every environment that sends counts, the rehearsal too, so a session with `mieru_faro` on adds to them:

| Rule | Fires when |
|---|---|
| Web exceptions | More than 5 JS errors in 15 min (`kind` `exception`, as Alloy's Faro receiver writes it, or `error`, as Grafana's docs name it) |
| Web LCP p75 over 2 s | The last 24 h's LCP p75 is above 2000 ms, on at least 20 LCP measurements, for 30 min |
| Web INP p75 over 100 ms | The last 24 h's INP p75 is above 100 ms, on at least 20 INP measurements, for 30 min |
| Web CLS p75 over 0.05 | The last 24 h's CLS p75 is above 0.05, on at least 20 CLS measurements, for 30 min |
| Web no Faro measurement | No `kind="measurement"` line from the app in 7 days, no data included: the watchdog over the other rules' label and data source |

`ops/grafana/tf.sh <args>` runs `terraform <args>` in the pinned `hashicorp/terraform:1.17.3` image over `ops/grafana/`, passing only the environment's `GRAFANA_*`, `AWS_*` and `TF_VAR_*` variables, by name. `ops/grafana/tf.sh check` is CI's step: `fmt -check`, then `init -backend=false` with the lock file read-only, then `validate`; no credentials needed. It initialises in a temporary data dir of its own (`TF_DATA_DIR`, removed when it exits), so it never reads the backend that `init` cached in `ops/grafana/.terraform/`, and passes on a Mac whose `.terraform/` points at R2.

**Terraform's values.** They live in the Infisical project `mieru-grafana` (section 19), whose eleven names `tf.sh` passes on. Each is pasted into Infisical from the page that shows it:

1. A service account token of the stack: Administration -> Users and access -> Service accounts -> Add, role Admin, then Add service account token, no expiry. It is `GRAFANA_AUTH`, and `GRAFANA_URL` is `https://<stack>.grafana.net`.
2. Synthetic Monitoring: Testing & synthetics -> Synthetics -> Config. The first visit initialises it. The page shows the API host (`GRAFANA_SM_URL`, with `https://` added in front: the page leaves it out, and without it the provider fails with "unsupported protocol scheme"; for example `https://synthetic-monitoring-api-eu-west-8.aws-eu-west-3-0.grafana.net`) and generates an access token (`GRAFANA_SM_ACCESS_TOKEN`).
3. The state's bucket, in Cloudflare R2 as in section 16: bucket `mieru-tfstate`, and a token with "Object Read & Write" on that bucket only. Its keys are `AWS_ACCESS_KEY_ID` and `AWS_SECRET_ACCESS_KEY`, and `AWS_ENDPOINT_URL_S3` is `https://<account id>.r2.cloudflarestorage.com`. Never the server's backup token: one token per bucket, so a leaked one reaches only its own bucket, and the server never reaches the state.
4. The variables of `variables.tf`: `TF_VAR_domain` (the dashboard's domain, `MIERU_DOMAIN` on the server), `TF_VAR_alert_email` (the developer's Grafana login) and `TF_VAR_stack_name` (`<stack>`).
5. An access policy token for Grafana Cloud's API, for `frontend.tf` (T30): grafana.com -> My Account -> Security -> Access Policies -> Create access policy, realm the stack, scopes `stacks:read` and `frontend-observability:read`, `write` and `delete`; then Add token, no expiry. It is `GRAFANA_CLOUD_ACCESS_POLICY_TOKEN`. The provider sends the same token to the Frontend Observability API, so no `GRAFANA_FRONTEND_O11Y_API_ACCESS_TOKEN` is needed.

On the Mac, from the repo root, a command runs with them in its environment only:

```bash
ops/secrets.sh grafana -- ops/grafana/tf.sh plan
ops/secrets.sh grafana    # a bash with the eleven names, for several commands; exit drops them
```

Once, on a Mac that ran Terraform before T32: the two local files go, and Terraform reads the backend again, now with its bucket in `versions.tf` and its endpoint from the store. Until then, `plan` and the other commands that read the state fail at the backend; `ops/grafana/tf.sh check` passes either way, in its own data dir.

```bash
rm ops/grafana/backend.hcl ops/grafana/terraform.tfvars    # a terraform.tfvars beats the store's TF_VAR_*
ops/secrets.sh grafana -- ops/grafana/tf.sh init -reconfigure   # "Terraform has been successfully initialized!"
```

**Before the first apply.**

These run in the shell of `ops/secrets.sh grafana`.

- The stack's Grafana version, first. The contact point in `alerting.tf` is `grafana_contact_point`, deprecated in provider 5.3 (`tf.sh check` warns `Deprecated Resource`), because the stack ran a Grafana below 13.4 at the first apply. Its replacement, `grafana_apps_notifications_receiver_v1beta1`, needs 13.4 or later: on 13.3 the apply fails at it with `HTTP 400` `object's metadata.name should be empty`, and the notification policy after it isn't created.

  ```bash
  curl -s "$GRAFANA_URL/api/health"    # or the Help (?) menu in Grafana
  # {
  #   "database": "ok",
  #   "version": "13.4.…",
  #   "commit": "…"
  # }
  ```

  From 13.4 on, and before Grafana 14 removes the old API, switch. In `alerting.tf`, replace the whole `grafana_contact_point` `"email"` resource with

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

  and in `grafana_notification_policy` `"root"` set `contact_point = grafana_apps_notifications_receiver_v1beta1.email.spec.title`. `tf.sh check` then passes without the warning, and the plan replaces the contact point and changes the policy.
- Alloy sends from the server (above): in the stack's Explore, `node_memory_MemTotal_bytes{env="prod"}` and `container_memory_working_set_bytes{env="prod"}` have series, and the names are exactly these. Grafana Cloud's OTLP path could rename a metric; then the rules and the dashboard need the new name. The same for the apps' names (the table above, checked on `otel-lgtm` only): `count by (__name__) ({__name__=~"mieru_.+", env="prod"})`.
- Each backup has run once since the unit sets `BACKUP_METRICS_DIR` (section 16, `sudo systemctl start mieru-backup@postgres`, then `@clickhouse`), and `mieru_backup_last_success_timestamp_seconds{env="prod"}` has both kinds. A stale-backup rule alerts on no data, so without them both fire on the first evaluation.
- The probes. `synthetic.tf` names three, `Frankfurt`, `London` and `Paris`. List the real names:

  ```bash
  echo 'sort(keys(data.grafana_synthetic_monitoring_probes.main.probes))' | ops/grafana/tf.sh console -plan
  ```

  If one of the three isn't there, change `probe_names` to three EU probes from the list. A plan with a wrong name still runs: it warns `A name in local.probe_names is not a probe` with the list, and that check has fewer probes.

**Plan and apply.** In CI, never typed:

- A pull request that changes `ops/grafana/` or `grafana.yml` runs `Grafana / plan`: the plan identity reads `mieru-grafana` (section 19), then `tf.sh init` and `tf.sh plan`. The run's Summary page shows its `Plan:` or `No changes` line, and the job's log the whole plan, each value from the store masked as `***`. A pull request from a fork runs no plan: it gets no OIDC token.
- The merge runs `Grafana / apply`, which waits for the `grafana` environment's approval (section 19): Actions -> the run -> Review deployments -> `grafana` -> Approve and deploy. It plans again into `ops/grafana/tfplan`, against the state as it is then, and applies that file in the same job. The file holds the variables' values in clear, so it never becomes an artifact, which on this public repository would be public.
- The applies share the concurrency group `grafana-state`: one runs at a time, and a running apply is never cancelled. GitHub keeps one waiting job per group, so a newer apply cancels an older one that waits, which is harmless: the newer one applies a later `main`. A plan writes no state, so it has its own group per pull request, `grafana-plan-<number>`, and never waits for an apply; a newer push cancels the pull request's running plan. A plan may read the state while an apply writes it; if its plan looks odd, rerun it once the apply is done.

The plan of the first change after T29: `Plan: 2 to add, 0 to change, 0 to destroy.`, its rule group and dashboard, if nobody applied them from the Mac. A plan from the Mac, `ops/secrets.sh grafana -- ops/grafana/tf.sh plan`, changes nothing. An apply from the Mac, `ops/secrets.sh grafana -- ops/grafana/tf.sh apply` (it shows the plan, then asks; type yes), is for when CI can't, and never while a Grafana run is in progress.

A plan lists each change: `+` creates, `~` changes in place, `-/+` replaces, `-` destroys. Later, after a change to `ops/grafana/`, the plan should list only that change; anything else was changed by hand in Grafana, and apply sets it back. The policy replaces the stack's default notification tree: the default contact point stays, and nothing goes to it. The contact point and the rules can't be edited in the UI. The dashboard can, but the next apply sets it back: to change it, edit it in Grafana, export it (Share -> Export, without "Export for sharing externally") and replace `server.json` with the export, keeping `uid` `mieru-server` and no `id`.

**The state lock.** There is none. `use_lockfile = true` writes a lock file beside the state, which R2 doesn't document, so it was tested after the first apply: while `ops/grafana/tf.sh console` held the lock, a second `ops/grafana/tf.sh plan -lock-timeout=0` ran without `Error acquiring the state lock`. R2 didn't keep the lock, so `versions.tf` has no `use_lockfile`. CI's concurrency group keeps its applies apart, a plan writes no state, and a run from the Mac never overlaps one of them, so no lock is acceptable. To try again, after R2 documents conditional writes: add `use_lockfile = true` to the backend, run `ops/secrets.sh grafana -- ops/grafana/tf.sh init -reconfigure`, and repeat the test; the second plan must fail.

**After the apply (criterion 8).** Within 15 min:

- Testing & synthetics -> Synthetics -> Checks: `mieru-dashboard`, `mieru-ingest` and `mieru-pipeline`, each up from its three probes.
- Dashboards -> Mieru -> Server: the root disk and host memory gauges, a line per container in both memory panels, both backups' age, and log lines with Service `All`.
- Explore, the `grafanacloud-<stack>-logs` source: `{deployment_environment="prod"}` has lines from every `mieru-prod` service but `alloy`.
- Alerting -> Alert rules: folder `Mieru`, group `Server`, six rules `Normal`; and the checks' rules under the Synthetic Monitoring namespace.
- With T29: Dashboards -> Mieru -> Pipeline shows the last hour (ingest requests, the stream, the writer's batches), and group `Pipeline` has five rules `Normal`.
- With T30: Frontend -> `mieru-web` exists, and group `Web` has five rules: four `Normal` (no data yet: `Normal` here says nothing about the rules' label, which "The rules' label" below checks after the first session), and `Web no Faro measurement` firing, with its email. It fires from the first apply until the collector URL is in `faro.ts` (below) and a session reaches the app; if it still fires after that, the rules' label or data source is wrong.

**The collector URL (T30).** Until the dashboard knows it, Faro starts nowhere: `FARO_COLLECTOR_URL` in `apps/web/src/lib/faro.ts` is empty. After the apply that creates `mieru-web`, the apply job's log, or `ops/secrets.sh grafana -- ops/grafana/tf.sh output faro_collector_url`, prints it, `https://faro-collector-<cluster>.grafana.net/collect/<key>`. A follow-up commit puts it into `FARO_COLLECTOR_URL`, and its host into the CSP's `connect-src` in `ops/caddy/Caddyfile`. The Caddyfile holds `faro-collector-prod-eu-west-8.aws-eu-west-3-0.grafana.net`, worked out from the stack's region (the Synthetic Monitoring host of step 2 above) and the provider's Faro API host for it, not read from an apply: if the printed host differs, the same commit replaces it, and `docs/frontend.md` section 3 with it. With a wrong host the browser blocks Faro's sends, and the app goes on as before. Then, on a `https://` page of the dashboard, DevTools -> Network shows successful `collect` POSTs, and Frontend -> `mieru-web` the session.

**The rules' label (T30).** The `Web` rules filter on `app_id="<id>"`, the id the provider gives `grafana_frontend_o11y_app.mieru`, on the assumption that the collector writes the same id as the `app_id` label in Loki. If it doesn't, every query comes back empty: with no data `OK` the four budget rules stay `Normal` for good, which looks the same as a quiet dashboard, and only `Web no Faro measurement` goes on firing. So, after that first real session, in the same follow-up:
- `ops/secrets.sh grafana -- ops/grafana/tf.sh state show grafana_frontend_o11y_app.mieru` prints the `id`.
- Explore, the `grafanacloud-<stack>-logs` source: `{app_id="<id>"}` over the last hour has lines (page loads, `kind="measurement"`).
- The LCP rule's query, from Alerting -> Alert rules -> `Web LCP p75 over 2 s` -> Edit, run over the last hour, returns a value.
- Nothing back: find the label Faro's lines do carry (`{app_name="mieru-web"}`, or the labels Explore's label browser lists for those lines), and fix `web_app` in `ops/grafana/alerting.tf` in the same follow-up commit; the apply then shows the rules evaluating, and `Web no Faro measurement` turns `Normal`.

**The alerts reach the email (criterion 9).**

1. A test email. Terraform provisions `Mieru email`, so Grafana shows it read-only (View, no Edit, no Test). Copy its address from View, then Contact points -> + Create contact point, Integration Email, the same address -> Test -> Send test notification -> Cancel, without saving: the test sends the form as it is. An email in a minute, through the same Grafana Cloud mail that `Mieru email` uses; step 2 proves the real route.
2. On the server, as `deploy`, in `/srv/mieru`: `docker compose -f compose.prod.yaml stop api`. Write down the time. The dashboard and its API are down until the start below; ingest and the writer go on, so no event is lost. Within 10 min, an email whose subject starts with `[FIRING` and names `ProbeFailedExecutionsTooHigh`, for `mieru-pipeline` (Caddy answers 502). `mieru-dashboard` stays up: Caddy serves the files itself.
3. `docker compose -f compose.prod.yaml up -d --wait api`. The failed runs leave the 15-min window, and a `[RESOLVED]` email follows, up to about 20 min later.

**Measuring the app containers' memory (criterion 10).** The `mem_limit` of `api`, `ingest-1`, `ingest-2`, `writer` and `worker` comes from their peak under traffic ([decision 79](../docs/architecture/decisions.md)):

1. Run the deploy drill at its highest rate (section 15): `MIERU_HOST=<ip> MIERU_DOMAIN=<domain> ops/drills/deploy-under-traffic.sh --rate 50`.
2. While it runs, and for a few minutes after, load the dashboard of a site with data a few times, changing the period: today, 30 days, 12 months.
3. In the Server dashboard, set the time range from just before the drill to now. The "Container memory" panel's legend has a `Max` column: each container's peak (sampled every 30 s).
4. Each limit is the peak × 1.3, rounded up to a multiple of 32 MB: `python3 -c 'import math, sys; print(math.ceil(float(sys.argv[1]) * 1.3 / 32) * 32)' <peak in MiB>` prints the `mem_limit` in `m`. The peaks and limits go to the task's run 2, which writes them into `compose.prod.yaml` and decision 79.

## 19. Secrets

Every secret Mieru runs on lives in Infisical's EU cloud (`https://eu.infisical.com`), in the `prod` environment of two projects, and nobody types one on the server or into a shell. `ops/server-env.sh` writes the server's `.env` and token file from it (section 5). On the Mac, `ops/secrets.sh` reads and fills it; it needs `infisical` logged in, and `gh` for the project ids, which are repository variables.

| Project | Folder | Names | Read by |
|---|---|---|---|
| `mieru-prod` | `/server` | `ops/server-env.sh --names`: those of [server.env.example](server.env.example) but `MIERU_TAG`, `MIERU_CLICKHOUSE_CONFIG` and `MIERU_ALLOY_CONFIG` (`deploy.sh` sets them), plus `GRAFANA_CLOUD_TOKEN` | the server's `.env` (section 5) |
| `mieru-prod` | `/deploy` | `DEPLOY_SSH_KEY` | CI's deploy (section 8) |
| `mieru-prod` | `/restore` | `R2_ACCESS_KEY_ID`, `R2_SECRET_ACCESS_KEY`: the read-only token (section 16). `R2_ENDPOINT`, `R2_BUCKET`, `BACKUP_PASSPHRASE`: references to `/server`'s | the restore drill (section 17) |
| `mieru-grafana` | `/` | `GRAFANA_URL`, `GRAFANA_AUTH`, `GRAFANA_SM_URL`, `GRAFANA_SM_ACCESS_TOKEN`, `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY`, `AWS_ENDPOINT_URL_S3`, `TF_VAR_domain`, `TF_VAR_alert_email`, `TF_VAR_stack_name`, `GRAFANA_CLOUD_ACCESS_POLICY_TOKEN` | Terraform (section 18) |

Two projects, because a role on Infisical's free tier covers a whole project (roles per folder may need a paid plan): whatever reads Terraform's names, such as a pull request's plan, can't read the server's.

**The identities.** CI keeps no secret: each job that reads the store asks GitHub for an OIDC token, and Infisical trades it for one project's read access when the token's subject is the one its machine identity names.

| Identity | Subject | Viewer of | Its id, as the repository variable |
|---|---|---|---|
| `github-deploy` | `repo:AntonBurduzha@11467361/mieru@1422418307:environment:production` | `mieru-prod` | `INFISICAL_DEPLOY_IDENTITY_ID` |
| `github-grafana-plan` | `repo:AntonBurduzha@11467361/mieru@1422418307:pull_request` | `mieru-grafana` | `INFISICAL_GRAFANA_PLAN_IDENTITY_ID` |
| `github-grafana-apply` | `repo:AntonBurduzha@11467361/mieru@1422418307:environment:grafana` | `mieru-grafana` | `INFISICAL_GRAFANA_APPLY_IDENTITY_ID` |

- The subject is exact: Infisical reads `*` as `**`, which would match any repository's prefix too. A pull request from a fork gets no OIDC token, so it reads nothing.
- Three identities and the developer fit the free tier's five.
- The workflows set no `oidc-audience`, so the audience is GitHub's default, the owner's URL: `https://github.com/AntonBurduzha`.
- The repository uses GitHub's immutable subjects, with the owner's and the repository's numeric ids, so a subject in the `repo:AntonBurduzha/mieru:...` form would get a 403. To confirm the prefix: `gh api repos/AntonBurduzha/mieru/actions/oidc/customization/sub` prints `"sub_claim_prefix":"repo:AntonBurduzha@11467361/mieru@1422418307"`.

**The GitHub `grafana` environment.** The Grafana apply job runs in it, so the apply identity's subject names a job that only `main` starts and only the developer lets through. Settings -> Environments -> New environment `grafana`:

- Required reviewers: the developer. "Prevent self-review" stays off: the developer both merges and approves.
- Deployment branches and tags: "Selected branches and tags", rule `main`.
- No secrets and no variables: the job reads `mieru-grafana` with the repository variables above.

`gh api repos/AntonBurduzha/mieru/environments/grafana --jq '.protection_rules | map(.type)'` prints `["required_reviewers","branch_policy"]`.

**Once, on the Mac.**

1. `brew install infisical/get-cli/infisical`, then `infisical login --domain https://eu.infisical.com`, which opens the browser.
2. In Infisical, create the project `mieru-prod` (secrets management) and, in its `prod` environment, the folders `server`, `deploy` and `restore`; then the project `mieru-grafana`. Each project's settings show its id.
3. The two ids, as repository variables. They aren't secrets: an id opens nothing without a login.

   ```bash
   gh variable set INFISICAL_PROD_PROJECT_ID --body <mieru-prod's id>
   gh variable set INFISICAL_GRAFANA_PROJECT_ID --body <mieru-grafana's id>
   ```

   Then the three identities of the table: Organization -> Access Control -> Machine Identities -> Create identity (organization role: no access), then Authentication -> Add Auth Method -> OIDC Auth, with `https://token.actions.githubusercontent.com` as both the OIDC Discovery URL and the Issuer, the table's subject and the audience above; then, in its project, Access Control -> Machine Identities -> Add, role Viewer. Their ids, again as repository variables:

   ```bash
   gh variable set INFISICAL_DEPLOY_IDENTITY_ID --body <github-deploy's id>
   gh variable set INFISICAL_GRAFANA_PLAN_IDENTITY_ID --body <github-grafana-plan's id>
   gh variable set INFISICAL_GRAFANA_APPLY_IDENTITY_ID --body <github-grafana-apply's id>
   ```

4. `/server`, from the running server, into the empty folder:

   ```bash
   MIERU_HOST=<ip> ops/secrets.sh import-server    # secrets: imported 13 names from the server into /server
   ```

   It reads the server's `.env` lines of the `--names` set and its token file over SSH as `deploy`, and pipes them into Infisical. It refuses a `/server` that holds any of the names, a name that is missing, empty or twice on the server, and a value `server-env.sh` would refuse. For a new server instead, `ops/secrets.sh generate` sets each unset one of `POSTGRES_PASSWORD`, `CLICKHOUSE_PASSWORD`, `CLICKHOUSE_READER_PASSWORD` and `BACKUP_PASSPHRASE` to an `openssl rand -hex 32` of its own (`secrets: generated in /server: <names>`), never over a set one, and the other names go in by hand.
5. By hand, in Infisical, each value pasted from the page that shows it: in `/restore`, the read-only token's two keys (section 16), and `R2_ENDPOINT`, `R2_BUCKET` and `BACKUP_PASSPHRASE` as references, `${prod.server.R2_ENDPOINT}` and so on, so they follow `/server`'s; in `mieru-grafana`, the values section 18 lists. `/deploy` gets the CI deploy key from `ops/secrets.sh deploy-key` (section 8), never by hand.
6. The check:

   ```bash
   ops/secrets.sh check
   # secrets: server complete
   # secrets: deploy complete
   # secrets: restore complete
   # secrets: grafana complete
   ```

   A folder that misses a name prints `secrets: <folder> missing <names>` instead, and the exit status is 1. An empty value counts as missing.

**Once, before T32's merge.** Until the merge, `main`'s `deploy.yml` deploys with the GitHub secret `DEPLOY_SSH_KEY`; from the merge on, it reads the store. After "Once, on the Mac", in this order:

1. `ops/secrets.sh check` prints `complete` for `server`, `restore` and `grafana`, and `secrets: deploy missing DEPLOY_SSH_KEY`.
2. `MIERU_HOST=<ip> ops/secrets.sh deploy-key` (section 8). From here until the merge, `main` can't deploy: the server takes only the new key, and GitHub holds none. A deploy by hand still works.
3. `ops/secrets.sh check` prints four `complete` lines; `gh secret list --env production` prints nothing.
4. The `grafana` environment exists, as above.
5. Push and open the pull request. It changes `ops/grafana/`, so `Grafana / plan` runs from the store, and its summary shows the `Plan:` or `No changes` line.
6. Merge. `Grafana / apply` waits for the approval, then applies (section 18). The merge's Deploy run passes both Infisical steps, and its log shows `server-env: .env written: <n> names; changed: none` when the store matches the server's `.env`.

**Rotating the CI key.** `MIERU_HOST=<ip> ops/secrets.sh deploy-key`, at any time no deploy runs: the store, the server's line and GitHub change in that order (section 8).

**A command with a folder's secrets.** `ops/secrets.sh <server|deploy|restore|grafana> -- <cmd>` runs `<cmd>` under `infisical run`, with the folder's values in its environment only, and exits with its status. With no command it opens a `bash`, and `exit` drops the values. `ops/secrets.sh grafana -- ops/grafana/tf.sh plan` plans with no typed secret, and `ops/secrets.sh restore` is the drill's shell (section 17). The script first unsets every name of the four folders in its own environment, so the command sees the store's values and nothing a shell left behind.

**Changing a value.** In Infisical. The server's `.env` gets it the next time `server-env.sh` writes it (section 5). Never `POSTGRES_PASSWORD` or `BACKUP_PASSPHRASE`: `server-env.sh` refuses a new one and writes nothing.

**No value in sight.** The scripts print names only. A value moves on a pipe or in a process's environment, never in an argv, a log line or a file on the Mac, and Infisical's own tables, which show values, go to `/dev/null`. The tests, `bash ops/server-env.test.sh` and `bash ops/secrets.test.sh`, run on macOS's bash 3.2 and on Linux: they run the scripts with fakes of `infisical`, `gh` and `ssh`, and grep every argv and output for their dummy values. `ops/deploy.test.sh` runs `deploy.sh` over a temporary checkout with fakes of `docker` and `sudo`, forced and by hand; it needs Linux (`flock`, GNU `timeout`): `docker run --rm -v "$PWD:/repo:ro" -w /repo buildpack-deps:noble-scm ops/deploy.test.sh`. CI's `ops` job runs all three, and a deploy waits for it.
