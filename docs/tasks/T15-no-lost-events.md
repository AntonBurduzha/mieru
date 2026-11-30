---
id: T15
title: No lost events
mode: agent
status: build
features: [OPS1]
depends: [T12, T14]
branch: t15-no-lost-events
---

# T15 No lost events

## Goal
One command on the Mac redeploys production while it sends a steady stream of page views through `https://in.<domain>`. Then it says whether every event it sent got `202` and is in ClickHouse exactly once. The drill has run against the server and passed, so "a deploy loses nothing" is measured, not only designed.

## Context to read
- `docs/architecture/deployment.md`: "How Caddy is set up" (health and retries), "Deploy pipeline" (restart order, "No lost events during a deploy", "Clean shutdown"); `docs/architecture/decisions.md` rows 7, 24, 34, 36 and 46
- `docs/architecture/write-path.md`: "What `ingest` does per request" step 9 (`202` and `X-Mieru-Dropped`), "Delivery guarantees"
- `docs/conventions.md` sections 1 (`ops/drills/`), 6.1, 7.5
- `ops/README.md` sections 6 (the ClickHouse command), 10 (rollback) and 12 (`create_site`, the `-A` hint); `README.md` "Production stack, rehearsed locally"
- Patterns: `ops/deploy.sh` and `ops/fetch-geoip.sh` (header comment with usage, `set -euo pipefail`, `log`/`die`, readonly constants, the body in `main` called on the last line); `ops/caddy/Caddyfile:102-115` (the retry and health settings the drill exercises)

## Scope
- **In:** `ops/drills/deploy-under-traffic.sh`, with a `--local` mode against the rehearsed prod stack; one run against the server; the runbook and the docs.
- **Out:**
  - k6 load and resilience scenarios, including "deploy during load" (after the MVP: `observability.md`);
  - the stream's age in `/health/ready` (T25);
  - deleting the drill's rows: they stay in their own site;
  - a fix if the server run shows a loss. The likely cause is a POST sent on a keep-alive connection that a stopping replica has just closed: Caddy retries a POST only when the connection itself failed. That fix touches `ops/caddy/Caddyfile` or ingest, outside this list: the build stops and asks.
- **Files allowed to change:**
  - `ops/drills/deploy-under-traffic.sh` (new, executable)
  - `ops/README.md` (a new section 15, "The deploy drill"), `README.md` (one line in the rehearsal block), `CLAUDE.md` (Commands)
  - `docs/architecture/deployment.md` ("No lost events during a deploy"), `docs/architecture/decisions.md` (row 56), `docs/conventions.md` (section 1: `drills/` is no longer "later")

## Interfaces
**`ops/drills/deploy-under-traffic.sh [--local] [--rate <1-50>] [--sha <40 hex>]`**, run from the repo root on the Mac. It must run under macOS's `/bin/bash` 3.2: no associative arrays, `mapfile`, `wait -n`, `${x,,}` or `$EPOCHSECONDS`.
- **Server mode** (the default) needs `MIERU_HOST` and `MIERU_DOMAIN` in the environment, as in the T03 checks. Neither ever appears in a tracked file.
  - Ingest is `https://in.$MIERU_DOMAIN`.
  - Server commands run as `ssh -o BatchMode=yes -o ConnectTimeout=10 deploy@$MIERU_HOST 'cd /srv/mieru && docker compose -f compose.prod.yaml …'`.
  - The deploy is `ssh … /srv/mieru/ops/deploy.sh <sha>`. `<sha>` is `--sha`, else the server checkout's `HEAD`, which makes it a redeploy.
- **`--local`** targets the stack from `README.md`'s rehearsal.
  - Ingest is `https://in.localhost`, with `curl -k` for Caddy's local authority.
  - Compose runs as `docker compose -f compose.prod.yaml --env-file ops/rehearsal.env`, and `COMPOSE_PROJECT_NAME` is honoured.
  - The deploy is `DRILL_DEPLOY_CMD` (run with `bash -c`) when that is set. Otherwise it is `deploy.sh`'s restart order without git or migrations: `writer`, `worker`, `ingest-1`, a 10 s pause, `ingest-2`, `api`, each with `up -d --no-deps --force-recreate --wait --wait-timeout 60`.
  - `--sha` is refused with `--local`.
- **`--rate`** is events a second, 1 to 50, default 20.
- **Steps:**
  1. **Preflight.**
     - The drill site `deploy-drill.invalid` (`.invalid` is reserved, RFC 2606) is looked up with `psql` in the `postgres` container. If it's missing, it is created once with `python -m mieru.tools.create_site --org-name 'Deploy drill' --domain deploy-drill.invalid` in the `api` container.
     - Then a probe page view of `/drill/probe` goes out every 3 s, for up to 45 s, until it's accepted. The site cache reloads every 30 s.
  2. **Traffic.**
     - The run id is `<UTC yyyymmddThhmmss>-<pid>`, and the event is `{"n":"pageview","d":"deploy-drill.invalid","u":"https://deploy-drill.invalid/drill/<run>/<seq>","r":null,"p":{}}`.
     - It goes as `text/plain`, with a desktop Chrome user agent: the bot filter drops curl's own.
     - A background loop starts one `curl --max-time 10` per event, every 1/rate s. Each curl appends `<seq> <status> <x-mieru-dropped>` to `sent.log` in the run's directory (`mktemp -d`).
     - A stop file ends the loop, and the `EXIT` trap ends it too.
  3. **The deploy.** After 5 s of traffic, the deploy runs. Its output goes to `deploy.log`, with its `==>` lines echoed. 5 s after it returns, the traffic stops, and the drill waits for the last curls.
  4. **Stored.** `SELECT count(), uniqExact(pathname) FROM mieru.events WHERE site_id = {site:UInt32} AND startsWith(pathname, {prefix:String})` runs in the `clickhouse` container, with the query on stdin and the parameters as flags. It repeats every 2 s, until the rows equal the events sent or 90 s pass.
  5. **Report.**
     - Always:
       - sent, and how many of them during the deploy;
       - answered `202`;
       - failed, by status (`000` means no answer);
       - dropped, by reason;
       - stored rows and distinct paths;
       - the run's directory.
     - On a mismatch, also: the first 20 missing paths, and the stream's `XLEN events` and the count of `XPENDING events writers`.
     - The last line starts with `PASS:` or `FAIL:`.
- **Exit codes:**
  - `0`: every event got `202` with no `X-Mieru-Dropped`, and the stored rows, the distinct paths and the events sent are equal.
  - `1`: an event failed, was dropped, is missing or was stored twice.
  - `2`: the drill couldn't run: usage, a missing variable or tool, SSH, the probe, or a failed deploy. The report still prints when traffic went out.
- **The drill writes no secret and no address** to its output or its files. Its rows stay in `deploy-drill.invalid`'s site, apart from every real site.

## Acceptance criteria
Criteria 4 and 5 run on the rehearsed prod stack, started as "Proof of done" says.

1. The drill passes shellcheck. (auto: `docker run --rm -v "$PWD:/mnt:ro" -w /mnt koalaman/shellcheck:v0.11.0 ops/drills/deploy-under-traffic.sh`)
2. It parses under macOS's bash 3.2. (auto: `/bin/bash -n ops/drills/deploy-under-traffic.sh`)
3. Usage errors exit 2 with a `usage:` line on stderr, before any request. That covers a missing `MIERU_HOST` or `MIERU_DOMAIN`, `--rate 0`, `--rate 51` and `--rate abc`, `--sha abc`, `--sha` with `--local`, and an unknown option. The variables point at a documentation address, so an argument accepted by mistake would fail later, without `usage:`. (auto, in bash, as one block:)
   ```bash
   d=ops/drills/deploy-under-traffic.sh; export MIERU_HOST=192.0.2.1 MIERU_DOMAIN=example.invalid
   for a in "--rate 0" "--rate 51" "--rate abc" "--sha abc" "--local --sha $(printf '%040d' 0)" "--bogus"; do
     out=$($d $a 2>&1); test $? = 2 && grep -q '^usage:' <<<"$out" || { echo "wrong: $a"; exit 1; }
   done
   for v in MIERU_HOST MIERU_DOMAIN; do
     out=$(env -u $v $d 2>&1); test $? = 2 && grep -q '^usage:' <<<"$out" || { echo "wrong without $v"; exit 1; }
   done
   ```
4. On the local stack the drill passes. It sends at least 100 events, most of them during the restarts. All are answered `202` and stored once. The first run on a fresh stack creates the drill site, and a second run reuses it. (auto: `ops/drills/deploy-under-traffic.sh --local && ops/drills/deploy-under-traffic.sh --local`)
5. The drill catches a loss.
   - With both ingest replicas stopped for 8 s, it reports failed requests and exits 1.
   - With the writer stopped, the stream trimmed and the writer started again, it lists missing paths and exits 1.

   (auto, in bash, as one block:)
   ```bash
   d=ops/drills/deploy-under-traffic.sh; p='docker compose -f compose.prod.yaml --env-file ops/rehearsal.env'
   DRILL_DEPLOY_CMD="$p stop ingest-1 ingest-2 && sleep 8 && $p start ingest-1 ingest-2" $d --local; test $? = 1 || exit 1
   DRILL_DEPLOY_CMD="$p stop writer && sleep 5 && $p exec -T redis redis-cli XTRIM events MAXLEN 0 && $p start writer" $d --local; test $? = 1
   ```
6. On the server, a redeploy of the current commit under 20 events a second passes. The deploy log ends with `Deployed <sha>`, the drill exits 0, and afterwards both hosts report that sha. (human: Claude runs it once in run 1, over SSH with the developer's key, after criteria 1-5 pass, and records the report in Review: `MIERU_HOST=… MIERU_DOMAIN=… ops/drills/deploy-under-traffic.sh`, then `curl -s https://$MIERU_DOMAIN/api/v1/version` and `curl -s https://in.$MIERU_DOMAIN/version`)

## Tests to write
None in Python: the task changes no app code. The proof is criteria 1-6, run with the real tools.

## Proof of done
Criteria 4 and 5 need the rehearsed prod stack, in its own Compose project so the developer's rehearsal volumes stay untouched. Ports 80 and 443 must be free. From the repo root:

```bash
export COMPOSE_PROJECT_NAME=mieru-drill
test -f apps/backend/data/dbip-country-lite.mmdb || ops/fetch-geoip.sh
docker build -f apps/backend/Dockerfile --build-arg GIT_SHA=$(git rev-parse HEAD) -t ghcr.io/antonburduzha/mieru-app:local .
prod() { docker compose -f compose.prod.yaml --env-file ops/rehearsal.env "$@"; }
prod up -d --wait postgres redis clickhouse
prod run --rm --no-deps api alembic upgrade head
prod run --rm --no-deps api python -m mieru.tools.ch_migrate
prod up -d --wait
# criteria 4 and 5, then:
prod down
```

The OPS1 check runs against the server, so the verifier reports it as not run. It counts on criterion 6's run, which Review records with its exit code.

## Notes
- Approved with the spec, 2026-11-30, the developer's choices: Claude runs the server drill in run 1; the sender is bash and curl, not a Python tool (decision 56).
- No `test-writer` run: the task is a shell script and docs, like T04. Criteria 3 and 5 are the drill's negative tests.
- The OPS1 check becomes more precise: the variables, where it runs from, and "stored exactly once".

## Review
