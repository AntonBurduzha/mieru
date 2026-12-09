# Operating the server

How a fresh server becomes the running production stack, and how it is deployed and rolled back. The design is in [deployment.md](../docs/architecture/deployment.md).

## 1. Order the server

- Hetzner Cloud, x86 only (CX, CPX or CCX). The `mieru-app` image is built for `linux/amd64`, so the Arm line (CAX) can't run it.
- Size: 4 vCPU, 8 GB, at least 80 GB. Location: Falkenstein, Nuremberg or Helsinki. Image: Ubuntu 26.04.
- Networking: public IPv4 and IPv6. SSH key: yours. Firewall: `mieru` (step 2). Backups: off until T24.

## 2. Firewall

A Hetzner Cloud Firewall named `mieru`, applied to the server. Inbound: TCP 22, 80 and 443 from any IPv4 and IPv6, nothing else. Outbound: no rules, which allows everything.
It sits outside the server, so Docker's own packet-filter rules can't bypass it.

## 3. Bootstrap

```bash
ssh root@<ip> 'bash -s' < ops/bootstrap.sh
ssh deploy@<ip> sudo true        # from a second terminal, before closing the root session
ssh deploy@<ip> sudo reboot      # only if the script says a reboot is needed
```

The script upgrades packages, turns on security updates, and installs Docker from Docker's repository. It creates the `deploy` user (SSH key, `docker` group, passwordless sudo) and turns off root and password logins. Finally, it clones this repository into `/srv/mieru`. Later runs use `ssh deploy@<ip> 'sudo bash -s' < ops/bootstrap.sh`. A later run upgrades packages as well: when a new Docker Engine is out, the upgrade restarts Docker and every container, so run it when a short outage is fine.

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

## 6. First start

The first time only, the whole stack starts by hand:

```bash
cd /srv/mieru
docker manifest inspect ghcr.io/antonburduzha/mieru-app:$(git rev-parse HEAD) > /dev/null   # CI has published this commit
ls -ld /opt/mieru/web                            # owned by deploy (bootstrap.sh)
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

`deploy.sh` refuses a commit that isn't on `main`, a checkout with local changes, and a second deploy while one runs. It pulls the image, detaches the checkout at the commit, migrates Postgres and then ClickHouse, sets `MIERU_TAG` in `.env`, and restarts `writer`, `worker`, `ingest-1`, `ingest-2` and `api` one at a time, each ready before the next. `writer` and `worker` go first, so the stream's reader is new before any new ingest writes to it. They have no port, so they count as ready once their log shows `startup_complete`. Then a one-off container of the `mieru-web` image installs the web app's files into `/opt/mieru/web` and switches its `current` link to the commit's release (its last line: `web: <sha> is current; <n> new assets, <m> kept, <k> pruned`). The databases and `caddy` keep running; Caddy only reloads its config, and serves the new files without one. The checkout stays detached at the deployed commit, so `git -C /srv/mieru rev-parse HEAD` names what runs.

**Migrations.** `alembic upgrade head` runs in a one-off `api` container of the new image (`run --rm --no-deps`), while the old containers keep serving. A migration waits at most 10 s for a lock (`lock_timeout` in `migrations/env.py`). A failed migration stops the deploy before `.env` changes and before any restart; the log ends with `deploy: Postgres migrations failed; nothing was restarted`. Then `python -m mieru.tools.ch_migrate` runs the same way and applies the pending files in `/app/clickhouse`. Its failure stops the deploy too, with `deploy: ClickHouse migrations failed; nothing was restarted`, and the line above it names the file. That is why every migration must work with the code already running (expand, migrate, contract: [deployment.md](../docs/architecture/deployment.md)). `docker compose -f compose.prod.yaml exec api alembic current` names the Postgres revision the database is at. This lists the ClickHouse files applied:

```bash
docker compose -f compose.prod.yaml exec clickhouse sh -c \
  'clickhouse-client -u mieru --password "$CLICKHOUSE_PASSWORD" -q "SELECT name FROM mieru.schema_migrations ORDER BY version"'
```

## 7. After a reboot

Docker starts on boot and every service has `restart: unless-stopped`, so the stack comes back by itself. Check it with `docker compose -f compose.prod.yaml ps`: every service is `healthy`, except `writer` and `worker`, which have no healthcheck and show `Up`. `docker compose -f compose.prod.yaml logs --tail 20 writer worker` shows what they did since their start.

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

`deploy.sh` restarts only the app services. When a commit changes the `caddy`, `postgres`, `redis` or `clickhouse` service in `compose.prod.yaml` (an image version, a volume, a limit), apply it by hand after the deploy, when a short outage of that service is fine:

```bash
cd /srv/mieru && docker compose -f compose.prod.yaml up -d --wait <service>
```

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
