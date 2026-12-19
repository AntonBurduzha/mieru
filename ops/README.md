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

The script upgrades packages, turns on security updates, and installs Docker from Docker's repository. It caps every container's log at 5 files of 10 MB (Docker's `local` driver, `/etc/docker/daemon.json`) and adds 2 GB of swap (`/swapfile`, swappiness 10) as a cushion for a memory peak. It creates the `deploy` user (SSH key, `docker` group, passwordless sudo) and turns off root and password logins. Then it clones this repository into `/srv/mieru`, creates the web app's folder, the backups' metrics folder and `secrets/` with an empty Grafana Cloud token (section 18 writes the real one), and installs the backup timers (section 16). Later runs use `ssh deploy@<ip> 'sudo bash -s' < ops/bootstrap.sh`. A later run upgrades packages as well: when a new Docker Engine is out, the upgrade restarts Docker and every container, so run it when a short outage is fine. A change to the log cap restarts Docker too, and applies to each container from its next recreate.

## 4. DNS

In Cloudflare, add two A records to the server's IPv4: `<domain>` and `in.<domain>`. Proxy status: DNS only. No AAAA records: over IPv6, Docker's proxy would hide every visitor's address behind the bridge gateway ([decision 30](../docs/architecture/decisions.md)).
Check: `dig +short A in.<domain> @1.1.1.1` prints the server's IPv4.

## 5. The server's `.env`

As `deploy`, in `/srv/mieru`, with the names from [server.env.example](server.env.example):

```bash
git pull --ff-only
read -rp 'Domain: ' domain && read -rp 'ACME email: ' email
( set -o noclobber; umask 077; cat > .env <<EOF
MIERU_TAG=$(git rev-parse HEAD)
MIERU_DOMAIN=$domain
POSTGRES_PASSWORD=$(openssl rand -hex 32)
CLICKHOUSE_PASSWORD=$(openssl rand -hex 32)
CLICKHOUSE_READER_PASSWORD=$(openssl rand -hex 32)
ACME_EMAIL=$email
EOF
)
```

Write it once. Postgres keeps the password it was first started with, so a new `POSTGRES_PASSWORD` locks the apps out. `noclobber` makes a second paste fail with "cannot overwrite existing file" instead of writing new passwords.

Before the first start, add the backup lines (section 16) and Alloy's two lines and token file (section 18). Until then only `alloy` fails, restarting in a loop: `bootstrap.sh` leaves an empty token file, because with no file at all Compose stops the whole `up` at `alloy`'s secret and leaves the services after it `Created`.

## 6. First start

The first time only, the whole stack starts by hand:

```bash
cd /srv/mieru
docker manifest inspect ghcr.io/antonburduzha/mieru-app:$(git rev-parse HEAD) > /dev/null   # CI has published this commit
ls -ld /opt/mieru/web                            # owned by deploy (bootstrap.sh)
ls -l secrets/grafana-cloud-token                # -rw------- deploy: the token, or bootstrap.sh's empty one
docker run --rm --network none --read-only --user "$(id -u):$(id -g)" -v /opt/mieru/web:/target \
  ghcr.io/antonburduzha/mieru-web:$(git rev-parse HEAD) $(git rev-parse HEAD)   # the web app's files
docker compose -f compose.prod.yaml up -d --wait postgres redis clickhouse
docker compose -f compose.prod.yaml run --rm --no-deps api alembic upgrade head   # the Postgres tables
docker compose -f compose.prod.yaml run --rm --no-deps api python -m mieru.tools.ch_migrate   # the ClickHouse tables
docker compose -f compose.prod.yaml up -d --wait   # the rest; the worker needs the salts table, the writer the events table
timeout 120 docker compose -f compose.prod.yaml logs -f caddy | grep -m1 'certificate obtained successfully'   # the first issuance can take a minute
curl -s https://<domain>/api/v1/version          # the sha from step 5
curl -s https://<domain>/ | grep -c '<div id="root">'   # 1: the dashboard app
```

After that, every merge to `main` deploys itself (step 9). To deploy a commit by hand:

```bash
ssh deploy@<ip> /srv/mieru/ops/deploy.sh <full sha on main>
```

`deploy.sh` refuses a commit that isn't on `main`, a checkout with local changes, and a second deploy while one runs. It pulls the image, detaches the checkout at the commit, migrates Postgres and then ClickHouse, sets `MIERU_TAG` in `.env`, and restarts `writer`, `worker`, `ingest-1`, `ingest-2` and `api` one at a time, each ready before the next. `writer` and `worker` go first, so the stream's reader is new before any new ingest writes to it. They have no port, so they count as ready once their log shows `startup_complete`. Then a one-off container of the `mieru-web` image installs the web app's files into `/opt/mieru/web` and switches its `current` link to the commit's release (its last line: `web: <sha> is current; <n> new assets, <m> kept, <k> pruned`). The databases and `caddy` keep running; Caddy only reloads its config, and serves the new files without one. Last, it removes the local images of every other commit, which would otherwise fill the disk, one tag per deploy (`deploy: <n> old image tags removed`); a rollback pulls its image again. The checkout stays detached at the deployed commit, so `git -C /srv/mieru rev-parse HEAD` names what runs.

**Migrations.** `alembic upgrade head` runs in a one-off `api` container of the new image (`run --rm --no-deps`), while the old containers keep serving. A migration waits at most 10 s for a lock (`lock_timeout` in `migrations/env.py`). A failed migration stops the deploy before `.env` changes and before any restart; the log ends with `deploy: Postgres migrations failed; nothing was restarted`. Then `python -m mieru.tools.ch_migrate` runs the same way and applies the pending files in `/app/clickhouse`. Its failure stops the deploy too, with `deploy: ClickHouse migrations failed; nothing was restarted`, and the line above it names the file. That is why every migration must work with the code already running (expand, migrate, contract: [deployment.md](../docs/architecture/deployment.md)). `docker compose -f compose.prod.yaml exec api alembic current` names the Postgres revision the database is at. This lists the ClickHouse files applied:

```bash
docker compose -f compose.prod.yaml exec clickhouse sh -c \
  'clickhouse-client -u mieru --password "$CLICKHOUSE_PASSWORD" -q "SELECT name FROM mieru.schema_migrations ORDER BY version"'
```

## 7. After a reboot

Docker starts on boot and every service has `restart: unless-stopped`, so the stack comes back by itself. Check it with `docker compose -f compose.prod.yaml ps`: every service is `healthy`, except `writer`, `worker` and `alloy`, which have no healthcheck and show `Up`. `docker compose -f compose.prod.yaml logs --tail 20 writer worker` shows what they did since their start.

## 8. The CI deploy key

CI connects with its own key, which can run `ops/deploy.sh` and nothing else. On the Mac:

```bash
ssh-keygen -t ed25519 -N '' -C mieru-ci-deploy -f ~/.ssh/mieru_ci_deploy
pub=$(cat ~/.ssh/mieru_ci_deploy.pub)
ssh deploy@<ip> "echo 'restrict,command=\"/srv/mieru/ops/deploy.sh\" $pub' >> ~/.ssh/authorized_keys"
```

- `command=` makes sshd run the script whatever the client asks for; the client's text reaches it as `SSH_ORIGINAL_COMMAND` and must be a single sha. `restrict` turns off forwarding and the terminal.
- Your own key stays unrestricted, on its own line.
- To replace the key: delete its line in `~/.ssh/authorized_keys` on the server, then repeat this step and step 9's secret.

## 9. The GitHub `production` environment

Settings -> Environments -> New environment `production`:

- Deployment branches and tags: "Selected branches and tags", rule `main`.
- No required reviewers: a merge deploys by itself.
- Secret `DEPLOY_SSH_KEY`: `gh secret set DEPLOY_SSH_KEY --env production < ~/.ssh/mieru_ci_deploy`
- Variables:
  - `DEPLOY_HOST`: the server's IPv4.
  - `MIERU_DOMAIN`: the dashboard's host name.
  - `DEPLOY_KNOWN_HOSTS`: the server's host key, so CI never trusts a key on first use. Take it with `ssh-keyscan -t ed25519 <ip>`, and check that its fingerprint (`ssh-keygen -lf <(ssh-keyscan -t ed25519 <ip>)`) matches the one the server prints: `ssh deploy@<ip> ssh-keygen -lf /etc/ssh/ssh_host_ed25519_key.pub`.

```bash
gh variable set DEPLOY_HOST --env production --body <ip>
gh variable set MIERU_DOMAIN --env production --body <domain>
gh variable set DEPLOY_KNOWN_HOSTS --env production --body "$(ssh-keyscan -t ed25519 <ip> 2>/dev/null)"
```

From then on, CI's `deploy` job runs after `publish` on every push to `main`. It ends by checking from outside that `https://<domain>/api/v1/version` and `https://in.<domain>/version` report the commit.

Once T04's checks of the key are done (criteria 4 and 8), delete the local private key with `rm ~/.ssh/mieru_ci_deploy`. The secret is the only copy CI needs, and a new key is cheap.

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

`deploy.sh` restarts only the app services. When a commit changes the `caddy`, `postgres`, `redis`, `clickhouse` or `alloy` service in `compose.prod.yaml` (an image version, a volume, a limit), apply it by hand after the deploy, when a short outage of that service is fine:

```bash
cd /srv/mieru && docker compose -f compose.prod.yaml up -d --wait <service>
```

Alloy reads `ops/alloy/config.alloy` only when it starts, so after a deploy that changes it: `docker compose -f compose.prod.yaml restart alloy`. Each container's log goes on from where Alloy stopped reading it (the `alloy-data` volume), so a restart doesn't send the logs again.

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

**After a change to `users.xml` or `low-memory.xml`.** Compose mounts each as a single file, and a checkout replaces the file rather than rewriting it, so the running container keeps reading the old copy (or none at all) and `up -d` sees no change to apply. After the deploy, recreate it:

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

**Accounts before T27.** Registration in production answers `500` until the Resend sender (T27): the dev outbox can't write under `/app` in the image ([decision 60](../docs/architecture/decisions.md)). The user row is committed first, so each such attempt leaves an unverified account. To see them: `docker compose -f compose.prod.yaml exec postgres psql -U mieru -d mieru -c 'SELECT id, created_at, email_verified_at FROM users'`.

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
2. Manage API tokens -> Create API token: permission "Object Read & Write", "Apply to specific buckets only" with `mieru-backups`, no expiry. The page shows the Access Key ID and the Secret Access Key once. Keep the page open for the next step and close it after: the server's `.env` is the only copy.
3. For the restore drill on the Mac (section 17), a second token, "Object Read only", on the same bucket only. Keep it in the password manager.

A token scoped to one bucket can't list the account's buckets, so rclone runs with `no_check_bucket`.

**The passphrase.** `BACKUP_PASSPHRASE` encrypts every backup. Without it no backup can be read, and a lost server takes its `.env` with it. So generate it with letters and digits only: `openssl rand -hex 32` on the Mac, or the password manager's generator with symbols off, 64 characters. The same `.env` line is read three ways: by systemd for the timers, by Compose, and by bash in the recovery below (`. ./.env`). They treat `$`, `\`, quotes, backticks, `#` and spaces differently, so a passphrase with any of them could make the backups with one key and the recovery read them with another, and every backup would read as a wrong passphrase on the day it's needed. Save it in the password manager first, and only then type it on the server. Never change it: the backups made before would still need the old one.

**The `.env` lines.** As `deploy`, in `/srv/mieru`, in bash. `read -rs` keeps each secret off the screen, out of the shell history and out of any argv:

```bash
cd /srv/mieru
grep -c '^R2_\|^BACKUP_' .env    # 0: not typed yet; otherwise edit those lines rather than adding them twice
read -rp 'R2 account id: ' account && read -rp 'R2 bucket: ' bucket
read -rsp 'R2 Access Key ID: ' key_id && echo
read -rsp 'R2 Secret Access Key: ' secret && echo
read -rsp 'Backup passphrase: ' passphrase && echo
( umask 077; cat >> .env <<EOF
R2_ENDPOINT=https://$account.r2.cloudflarestorage.com
R2_BUCKET=$bucket
R2_ACCESS_KEY_ID=$key_id
R2_SECRET_ACCESS_KEY=$secret
BACKUP_PASSPHRASE=$passphrase
EOF
)
unset key_id secret passphrase
```

**The timers.** `ops/bootstrap.sh` installs `mieru-backup@.service` and its two timers and enables them. Each run is `ops/backup/backup.sh postgres|clickhouse` as `deploy` in `/srv/mieru`, with `.env` as its environment, and logs to journald. `Persistent=true` starts a run missed while the server was off at the next boot.

```bash
systemctl list-timers 'mieru-backup*'                 # both timers, with their next run
sudo systemctl start mieru-backup@postgres            # a backup now; returns when it's done
journalctl -u mieru-backup@postgres -n 20 --no-pager
sudo systemctl start mieru-backup@clickhouse
journalctl -u mieru-backup@clickhouse -n 20 --no-pager
```

A success ends with `backup: <kind> <stamp> uploaded: <n> tables, <rows> rows, <bytes> bytes; pruned <k>`. `<stamp>` is the run's UTC time, `YYYYMMDDTHHMMSSZ`; `pruned` counts the backups past their retention that the run deleted. A failure ends with `backup: <kind> <stamp> failed: <step>; removing its partial objects, pruning nothing`, and `systemctl status mieru-backup@<kind>` shows `failed`. Nothing alerts on a failure yet, so read the journal after a night (an alert is an open question for T25).

- **A missing variable** exits 2 with `backup: R2_ENDPOINT is not set` (or another name): the `.env` lines are missing.
- **`Code: 318 ... 'backups.allowed_disk' configuration parameter is not set ... (INVALID_CONFIG_PARAMETER)`**, then `failed: BACKUP DATABASE mieru to /backups/...`: `clickhouse` wasn't recreated after T24, so it has neither `backups.xml` nor the volume at `/backups` (section 11).
- **The bucket** holds `postgres/<stamp>.dump`, `clickhouse/<stamp>/...` and a manifest `<kind>/<stamp>.counts` for each, every file with the suffix `.bin`. The names are clear and the content is encrypted. A backup without its manifest is incomplete: a restore never takes it, and the retention deletes it with its stamp.

## 17. Restore drill

`ops/backup/restore.sh` restores the latest complete backups into empty databases, and `ops/backup/restore-check.sh` proves that every table holds the rows its backup's manifest counted. The drill runs on the Mac against R2, into the Compose project `mieru-restore`, whose volumes are its own ([decision 78](../docs/architecture/decisions.md)). Target: under an hour from the start to `PASS`. Run it before launch, and after a change to `ops/backup/`.

From the repo root, in bash (zsh's `read` takes other flags), with Docker running. The drill's databases hold production data, accounts and password hashes included, so the last steps remove them.

```bash
bash
SECONDS=0
read -rp 'R2 account id: ' account && read -rp 'R2 bucket: ' R2_BUCKET
R2_ENDPOINT=https://$account.r2.cloudflarestorage.com
read -rsp 'R2 Access Key ID (read-only token): ' R2_ACCESS_KEY_ID && echo
read -rsp 'R2 Secret Access Key: ' R2_SECRET_ACCESS_KEY && echo
read -rsp 'Backup passphrase: ' BACKUP_PASSPHRASE && echo
export R2_ENDPOINT R2_BUCKET R2_ACCESS_KEY_ID R2_SECRET_ACCESS_KEY BACKUP_PASSPHRASE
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
2. Write its `.env` (section 5) with `MIERU_TAG` set to the commit the old server ran: normally the newest on `main`, `git log --first-parent -1 --format=%H origin/main`. Then the backup lines (section 16), with the same `BACKUP_PASSPHRASE` from the password manager, and Alloy's two lines and token file (section 18).
3. Stop the timers until the restore is checked, so that no backup of the empty databases becomes the latest:

   ```bash
   sudo systemctl stop mieru-backup-postgres.timer mieru-backup-clickhouse.timer
   ```

4. Install the web app's files and start the databases, as section 6 does up to `up -d --wait postgres redis clickhouse`. Don't migrate yet: a database with tables makes the restore refuse.
5. Restore and check, with `.env` as the environment:

   ```bash
   cd /srv/mieru
   ( set -a && . ./.env && set +a && ops/backup/restore.sh )
   ( set -a && . ./.env && set +a && ops/backup/restore-check.sh --postgres <stamp> --clickhouse <stamp> )
   ```

6. Go on with section 6 from its migrations: they find the restored schema and have nothing to do. Then start every service but `caddy`: `docker compose -f compose.prod.yaml up -d --wait writer worker ingest-1 ingest-2 api`. Until DNS names the new server, Let's Encrypt's HTTP challenge would reach the old address and fail, and five failures in an hour block the name for an hour.
7. Switch DNS: the two A records of section 4 to the new IPv4. Set their TTL to 1 min a few minutes before, so the switch takes a minute. Once `dig +short A <domain> @1.1.1.1` and `@8.8.8.8` print the new IPv4 for both names, start `caddy` (`up -d --wait caddy`), wait for its two `certificate obtained successfully` lines, and run the checks of section 6.
8. CI: the deploy key (section 8), and the `production` environment's `DEPLOY_HOST` and `DEPLOY_KNOWN_HOSTS` (section 9).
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

**The Grafana Cloud stack.** Once: sign up for Grafana Cloud's free tier at grafana.com and create a stack in an EU region. Its name, `<stack>`, is the part before `.grafana.net` in its URL, and its Prometheus data source is named `grafanacloud-<stack>-prom` (Connections -> Data sources). The free tier holds 10k active series and runs 100k Synthetic Monitoring checks a month (check both on grafana.com/pricing: the checks' frequency in `ops/grafana/synthetic.tf` is set to stay under the second). Alerts email only the stack's own users, so they go to the developer's Grafana login.

**Alloy on the server.** It needs three values from the Grafana Cloud stack: the OTLP endpoint and instance id, from the stack's OpenTelemetry tile -> Configure, and an access policy token with `metrics:write`, `logs:write` and `traces:write`, generated on the same page. As `deploy`, in `/srv/mieru`, in bash:

```bash
cd /srv/mieru
grep -c '^GRAFANA_' .env    # 0: not typed yet; otherwise edit those lines rather than adding them twice
read -rp 'OTLP endpoint (https://otlp-gateway-<region>.grafana.net/otlp): ' endpoint
read -rp 'OTLP instance id: ' instance
( umask 077; printf 'GRAFANA_OTLP_ENDPOINT=%s\nGRAFANA_OTLP_INSTANCE_ID=%s\n' "$endpoint" "$instance" >> .env )
install -d -m 700 secrets
read -rsp 'Grafana Cloud token: ' token && echo
( umask 077; printf '%s' "$token" > secrets/grafana-cloud-token )   # no newline: it would be part of the password
unset token
docker compose -f compose.prod.yaml up -d alloy
docker compose -f compose.prod.yaml logs --since 2m alloy | grep -c 'level=error'   # 0
```

With T29, Alloy's new config and its `internal` network come before the apps' first deploy: `docker compose -f compose.prod.yaml up -d alloy` recreates it (section 11). An app that can't reach `alloy:4318` goes on serving, and the OpenTelemetry exporter logs its failed sends.

The token is a file, mounted as the Compose secret `grafana_cloud_token`, never a `.env` line: the `.env` is read by systemd, Compose and bash (section 16). `secrets/` is gitignored. Alloy reads the file again when it changes, so a new token needs no restart. Without the two `.env` lines, or with the empty token `bootstrap.sh` leaves, only Alloy fails: the lines are optional to Compose, so the deploys and the backup timers, which read the same `.env`, go on. The file itself must exist: with it missing, a full `up -d` stops at `alloy`'s secret and leaves the services after it `Created`. Alloy has no healthcheck, so `docker compose ps` shows it `Up`. Its own log stays on the server (`logs alloy`), since a failure to send would otherwise be one more line to send. `401` in it means a wrong instance id or token, or a newline in the token file.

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

**Grafana as code.** `ops/grafana/` holds the stack's side in Terraform ([decision 80](../docs/architecture/decisions.md)), applied from the Mac:

| File | What it makes |
|---|---|
| `alerting.tf` | The email contact point, the one notification policy (everything to that email, again every 4 h while it fires), the folder `Mieru` and its rule groups `Server` and `Pipeline` |
| `synthetic.tf` | Three checks every 5 min from three EU probes: `mieru-dashboard` (`https://<domain>/`), `mieru-ingest` (`https://in.<domain>/health`), `mieru-pipeline` (`https://<domain>/health/pipeline`, 503 when the stream is behind; a body without `"status":"ok"`, such as the web app's page when Caddy doesn't route the path to the api, fails too); each alerts on more than one failed run in 15 min, and the two domains when their certificate has under 14 days left |
| `dashboards.tf`, `dashboards/server.json` | The Server dashboard: root disk, host memory, each container's memory against its limit and its peak, the time since each backup, the containers' logs |
| `dashboards.tf`, `dashboards/pipeline.json` | The Pipeline dashboard (uid `mieru-pipeline`, the same variables): ingest requests by route and status, its p50/p95/p99, events accepted and dropped by reason, the stream's length and oldest age, batch size, insert duration, writer failures, stats p95 by kind, the cache hit ratio, job failures, the apps' logs |
| `versions.tf`, `variables.tf` | Terraform 1.17, provider `grafana/grafana` `~> 5.3` (exact versions and checksums in `.terraform.lock.hcl`), the state in R2; `domain`, `alert_email`, `stack_name` |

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

`ops/grafana/tf.sh <args>` runs `terraform <args>` in the pinned `hashicorp/terraform:1.17.3` image over `ops/grafana/`, passing only the environment's `GRAFANA_*`, `AWS_*` and `TF_VAR_*` variables, by name. `ops/grafana/tf.sh check` is CI's step: `fmt -check`, then `init -backend=false` with the lock file read-only, then `validate`; no credentials needed.

**The secrets, on the Mac only.** Four, kept in the password manager, typed into the shell that runs Terraform:

1. A service account token of the stack: Administration -> Users and access -> Service accounts -> Add, role Admin, then Add service account token, no expiry. It is `GRAFANA_AUTH`, and `GRAFANA_URL` is `https://<stack>.grafana.net`.
2. Synthetic Monitoring: Testing & synthetics -> Synthetics -> Config. The first visit initialises it. The page shows the API URL (`GRAFANA_SM_URL`, for an EU stack like `https://synthetic-monitoring-api-eu-west-2.grafana.net`) and generates an access token (`GRAFANA_SM_ACCESS_TOKEN`).
3. The state's bucket, in Cloudflare R2 as in section 16: bucket `mieru-tfstate`, and a token with "Object Read & Write" on that bucket only. Its keys are `AWS_ACCESS_KEY_ID` and `AWS_SECRET_ACCESS_KEY`. Never the server's backup token: one token per bucket, so a leaked one reaches only its own bucket, and the server never reaches the state.
4. The two gitignored files, from their examples:

   ```bash
   cp ops/grafana/backend.hcl.example ops/grafana/backend.hcl             # the R2 account id
   cp ops/grafana/terraform.tfvars.example ops/grafana/terraform.tfvars   # domain, your Grafana login, the stack's name
   ```

In bash, from the repo root, for each session:

```bash
bash
read -rp 'Stack name: ' stack && export GRAFANA_URL=https://$stack.grafana.net
read -rsp 'Grafana service account token: ' GRAFANA_AUTH && echo
read -rp 'Synthetic Monitoring API URL: ' GRAFANA_SM_URL
read -rsp 'Synthetic Monitoring token: ' GRAFANA_SM_ACCESS_TOKEN && echo
read -rsp 'R2 state Access Key ID: ' AWS_ACCESS_KEY_ID && echo
read -rsp 'R2 state Secret Access Key: ' AWS_SECRET_ACCESS_KEY && echo
export GRAFANA_AUTH GRAFANA_SM_URL GRAFANA_SM_ACCESS_TOKEN AWS_ACCESS_KEY_ID AWS_SECRET_ACCESS_KEY
ops/grafana/tf.sh init -backend-config=backend.hcl   # once; "Terraform has been successfully initialized!"
```

`exit` ends the session and drops the secrets.

**Before the first apply.**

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

**Plan and apply.**

```bash
ops/grafana/tf.sh plan    # the first time: "Plan: 11 to add, 0 to change, 0 to destroy."; with T29, 2 to add
ops/grafana/tf.sh apply   # shows the same plan, then asks; type yes
```

A plan lists each change: `+` creates, `~` changes in place, `-/+` replaces, `-` destroys. Later, after a change to `ops/grafana/`, the plan should list only that change; anything else was changed by hand in Grafana, and apply sets it back. The policy replaces the stack's default notification tree: the default contact point stays, and nothing goes to it. The contact point and the rules can't be edited in the UI. The dashboard can, but the next apply sets it back: to change it, edit it in Grafana, export it (Share -> Export, without "Export for sharing externally") and replace `server.json` with the export, keeping `uid` `mieru-server` and no `id`.

**The state lock.** There is none. `use_lockfile = true` writes a lock file beside the state, which R2 doesn't document, so it was tested after the first apply: while `ops/grafana/tf.sh console` held the lock, a second `ops/grafana/tf.sh plan -lock-timeout=0` ran without `Error acquiring the state lock`. R2 didn't keep the lock, so `versions.tf` has no `use_lockfile`. One developer applies, so no lock is acceptable: never run two `apply` at once. To try again, after R2 documents conditional writes: add `use_lockfile = true` to the backend, run `ops/grafana/tf.sh init -reconfigure -backend-config=backend.hcl`, and repeat the test; the second plan must fail.

**After the apply (criterion 8).** Within 15 min:

- Testing & synthetics -> Synthetics -> Checks: `mieru-dashboard`, `mieru-ingest` and `mieru-pipeline`, each up from its three probes.
- Dashboards -> Mieru -> Server: the root disk and host memory gauges, a line per container in both memory panels, both backups' age, and log lines with Service `All`.
- Explore, the `grafanacloud-<stack>-logs` source: `{deployment_environment="prod"}` has lines from every `mieru-prod` service but `alloy`.
- Alerting -> Alert rules: folder `Mieru`, group `Server`, six rules `Normal`; and the checks' rules under the Synthetic Monitoring namespace.
- With T29: Dashboards -> Mieru -> Pipeline shows the last hour (ingest requests, the stream, the writer's batches), and group `Pipeline` has five rules `Normal`.

**The alerts reach the email (criterion 9).**

1. A test email. Terraform provisions `Mieru email`, so Grafana shows it read-only (View, no Edit, no Test). Copy its address from View, then Contact points -> + Create contact point, Integration Email, the same address -> Test -> Send test notification -> Cancel, without saving: the test sends the form as it is. An email in a minute, through the same Grafana Cloud mail that `Mieru email` uses; step 2 proves the real route.
2. On the server, as `deploy`, in `/srv/mieru`: `docker compose -f compose.prod.yaml stop api`. Write down the time. The dashboard and its API are down until the start below; ingest and the writer go on, so no event is lost. Within 10 min, an email whose subject starts with `[FIRING` and names `ProbeFailedExecutionsTooHigh`, for `mieru-pipeline` (Caddy answers 502). `mieru-dashboard` stays up: Caddy serves the files itself.
3. `docker compose -f compose.prod.yaml up -d --wait api`. The failed runs leave the 15-min window, and a `[RESOLVED]` email follows, up to about 20 min later.

**Measuring the app containers' memory (criterion 10).** The `mem_limit` of `api`, `ingest-1`, `ingest-2`, `writer` and `worker` comes from their peak under traffic ([decision 79](../docs/architecture/decisions.md)):

1. Run the deploy drill at its highest rate (section 15): `MIERU_HOST=<ip> MIERU_DOMAIN=<domain> ops/drills/deploy-under-traffic.sh --rate 50`.
2. While it runs, and for a few minutes after, load the dashboard of a site with data a few times, changing the period: today, 30 days, 12 months.
3. In the Server dashboard, set the time range from just before the drill to now. The "Container memory" panel's legend has a `Max` column: each container's peak (sampled every 30 s).
4. Each limit is the peak × 1.3, rounded up to a multiple of 32 MB: `python3 -c 'import math, sys; print(math.ceil(float(sys.argv[1]) * 1.3 / 32) * 32)' <peak in MiB>` prints the `mem_limit` in `m`. The peaks and limits go to the task's run 2, which writes them into `compose.prod.yaml` and decision 79.
