---
id: T15
title: No lost events
mode: agent
status: done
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
     - Each ingest replica reloads its sites every 30 s, on its own clock, so one accepted probe proves only that the replica it reached knows the site. While the site is younger than 35 s by the server's clock (`now() - created_at`, worked out in Postgres), the drill waits out the rest.
     - Then a probe page view of `/drill/probe` goes out every 3 s, for up to 45 s, until it's accepted.
  2. **Traffic.**
     - The run id is `<UTC yyyymmddThhmmss>-<pid>`, and the event is `{"n":"pageview","d":"deploy-drill.invalid","u":"https://deploy-drill.invalid/drill/<run>/<seq>","r":null,"p":{}}`.
     - It goes as `text/plain`, with a desktop Chrome user agent: the bot filter drops curl's own.
     - A background loop starts one `curl --max-time 10` per event, every 1/rate s. Each curl appends `<seq> <second> <status> <curl exit code> <x-mieru-dropped>` to `sent.log` in the run's directory (`mktemp -d`). `<second>` is when it started, counted from the drill's start (`$SECONDS`), so the report can count the events sent during the deploy. curl runs without `-S`: its own messages name the host.
     - A stop file ends the loop, and the `EXIT` trap writes the stop file too. The loop also ends when the drill's process is gone (`kill -0 $$`), since a SIGKILL skips the trap.
  3. **The deploy.** After 5 s of traffic, the deploy runs as a background job that the drill waits for, so it ignores Ctrl+C and isn't left half done. Its output goes to `deploy.log`, each line after the second it arrived, with its `==>` lines echoed. 5 s after it returns, the traffic stops, and the drill waits for the last curls. ssh runs with `-q`: its own messages name the server's address.
  4. **Stored.** `SELECT count(), uniqExact(pathname) FROM mieru.events WHERE site_id = {site:UInt32} AND startsWith(pathname, {prefix:String})` runs in the `clickhouse` container, with the query on stdin and the parameters as flags. It repeats every 2 s, until there is a row for every event answered `202` with no `X-Mieru-Dropped`, or 90 s pass.
  5. **Report.**
     - Always:
       - sent, and how many of them during the deploy;
       - answered `202`;
       - failed, by status (`000` means no answer);
       - dropped, by reason;
       - stored rows and distinct paths;
       - the run's directory.
     - On a mismatch, also: the missing paths and the paths stored twice, each as a count and the first 20, and the stream's `XLEN events` and the count of `XPENDING events writers`.
     - The last line starts with `PASS:` or `FAIL:`.
- **Exit codes:**
  - `0`: every event got `202` with no `X-Mieru-Dropped`, and the stored rows, the distinct paths and the events sent are equal.
  - `1`: an event failed, was dropped, is missing or was stored twice.
  - `2`: the drill couldn't run: usage, a missing variable or tool, SSH, the probe, a failed deploy, or no reading of ClickHouse that worked. The report still prints when traffic went out.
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
4. On the local stack the drill passes. It sends at least 100 events, most of them during the restarts. All are answered `202` and stored once. The first run on a fresh stack creates the drill site and waits until both ingest replicas have loaded it; a second run reuses it without waiting. (auto: `ops/drills/deploy-under-traffic.sh --local && ops/drills/deploy-under-traffic.sh --local`)
5. The drill catches a loss.
   - With both ingest replicas stopped for 8 s, it reports failed requests and exits 1.
   - With the writer stopped, the stream trimmed and the writer started again, it lists missing paths and exits 1.

   (auto, in bash, as one block:)
   ```bash
   d=ops/drills/deploy-under-traffic.sh; p='docker compose -f compose.prod.yaml --env-file ops/rehearsal.env'
   DRILL_DEPLOY_CMD="$p stop ingest-1 ingest-2 && sleep 8 && $p start ingest-1 ingest-2" $d --local; test $? = 1 || exit 1
   DRILL_DEPLOY_CMD="$p stop writer && sleep 5 && $p exec -T redis redis-cli XTRIM events MAXLEN 0 && $p start writer" $d --local; test $? = 1
   ```
6. On the server, a redeploy of the current commit under 20 events a second passes. The deploy log ends with `Deployed <sha>`, the drill exits 0, and afterwards both hosts report that sha. (human: the developer runs it once after criteria 1-5 pass, and Claude records the report in Review: `MIERU_HOST=… MIERU_DOMAIN=… ops/drills/deploy-under-traffic.sh`, then `curl -s https://$MIERU_DOMAIN/api/v1/version` and `curl -s https://in.$MIERU_DOMAIN/version`. Claude was to run it, but Claude Code's auto mode refuses its SSH to production: see Notes)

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
- Built, 2026-11-30: the script and the docs. On a stand (a scratch worktree, the rehearsed stack as Compose project `mieru-drill`) criteria 1-5 pass: `--local` twice with `PASS` (709 and 714 events, 554 and 553 during a 31 s restart); both ingest replicas stopped gives 101 failed (`503` 99, `502` 2) and exit 1; a trimmed stream gives 93 missing and exit 1. Two choices made while building: `sent.log` gains each event's start second, so the report counts the events sent during the deploy, and the writer is waited for until every *accepted* event has a row, so failed requests don't cost the full 90 s.
- Server run, 2026-11-30: Claude Code's auto-mode classifier refused Claude's read-only `ssh deploy@<host>` to production, so the developer runs criterion 6 and pastes the report with `/task T15`. Its numbers then go into `deployment.md` (the `SERVER_RESULT` placeholder) and `ops/README.md` section 15.
- Review fixes, 2026-11-30: no host in the output (paths only) and no address in the files (`ssh -q`; curl's exit code instead of its messages); the deploy runs as a background job, so Ctrl+C can't leave a container recreated but not started; the traffic stops when the drill's process is gone; an unreadable ClickHouse is exit 2, not a loss; `deploy.log` lines carry the second on `sent.log`'s clock. Proven on the stand: criteria 1-5 again (748 events `PASS`; 150 failed and exit 1; 96 missing and exit 1); a process-group SIGINT during the restart ends the drill and its traffic at once, and the restart goes on through `ingest-2` and `api`; after `kill -9` of the drill no event follows.
- Server run 1, 2026-11-30 (the developer, criterion 6): FAIL, exit 1. It redeployed `a464b2f` cleanly: 903 sent, 736 during the deploy (41 s), 0 failed, all 798 accepted events stored once. The other 105 were answered `202` with `X-Mieru-Dropped: unknown_site`: every other event from 1 to 209 (96 odd, then 9 even once the round robin's turn shifted), sent in seconds 13-25, before the deploy restarted ingest-1 in second 28. The run had just created the site. Each ingest replica reloads its sites every 30 s on its own clock, about 10 s apart since the last deploy restarted them 10 s apart, so the accepted probe proved only one replica, and round robin sent every other event to the one that didn't know the site yet. The deploy lost nothing; the drill's preflight was wrong. Both hosts report `a464b2f` (checked from the Mac with `curl`; the two `not_found` answers in the paste came from other URLs).
- Fix, 2026-11-30: the preflight reads the site's age from Postgres and, while it is under 35 s, waits out the rest (`SITE_LOAD_SECONDS`). Reproduced on a stand whose replicas reload 10.9 s apart, with `DRILL_DEPLOY_CMD='sleep 20'`: before the fix FAIL, 74 `unknown_site` of 521; after it, with replicas 11.8 s apart, `Waiting 35s` and PASS, 522 of 522, no drop on either replica. The stand is a separate Compose project with Caddy on ports 18080/18443 and every database on tmpfs, so the developer's `mieru-drill` lab stack stayed up and untouched. On a fresh stand with the replicas apart again, criteria 1-5 pass: `--local` twice with `PASS` (720 events after `Waiting 35s`, then 739 with no wait); both ingest replicas stopped gives 117 failed (`503` 115, `502` 2) and exit 1; a trimmed stream gives 88 missing and exit 1. The drill's own `compose up` calls run without the stand's override, so they left three empty volumes `mieru-t15-stand_{postgres,redis,clickhouse}-data`, which `protect.sh` keeps Claude from removing.
- Server run 2, 2026-11-30 (the developer, criterion 6, after the fix): PASS. A redeploy of `a464b2f`: 904 sent, 745 during the 42 s deploy, all `202` and stored once; the site was older than 35 s, so no wait. `deploy.log` ends with `Deployed a464b2f…`, and both `/api/v1/version` and ingest's `/version` answer `a464b2f`. The run's files hold no address, and `clickhouse-errors.log` is empty. Its numbers went into `deployment.md` and `ops/README.md` section 15.

## Review
**Server run 2, 2026-11-30: PASS** (exit 0: the drill prints `PASS:` only then), after the preflight fix:
```text
==> Deploying a464b2f0db0f4cbd32123775fc9460a151180192 under traffic
    ...
    ==> Deployed a464b2f0db0f4cbd32123775fc9460a151180192
==> Result
    events sent      904, 745 of them during the deploy (42s)
    answered 202     904
    failed           0
    dropped          0
    stored           904 rows, 904 distinct paths
PASS: all 904 events were answered 202 and stored exactly once
{"version":"a464b2f0db0f4cbd32123775fc9460a151180192"}
{"version":"a464b2f0db0f4cbd32123775fc9460a151180192"}
```

**Server run 1, 2026-11-30: FAIL** (exit 1), the preflight's fault, not the deploy's (Notes):
```text
events sent      903, 736 of them during the deploy (41s)
answered 202     798
failed           0
dropped          105 (unknown_site: 105)
stored           798 rows, 798 distinct paths
stored twice     0
stream           XLEN events 0, XPENDING events writers 0
FAIL: 903 sent, 798 answered 202, 798 stored once, 0 extra rows
```

**Reviewer, 2026-11-30:** 2 must-fix, 5 should-fix, 7 nits.
1. [must-fix, fixed] `ops/drills/deploy-under-traffic.sh:392`: the traffic line printed `in.<domain>`, which Review copies into a tracked file. It now names the paths only.
2. [must-fix, fixed] `ops/drills/deploy-under-traffic.sh:243`: Ctrl+C reached ssh, so `deploy.sh` died of SIGPIPE at its next line, possibly between removing a container and starting its replacement. The deploy now runs as a background job, which ignores SIGINT.
3. [should-fix, fixed] `ops/drills/deploy-under-traffic.sh:186`: after a SIGKILL of the drill, the sender went on forever. The loop now also checks `kill -0 $$`.
4. [should-fix, fixed] `ops/drills/deploy-under-traffic.sh:274`: a ClickHouse that couldn't be read showed up as a loss (exit 1). It is now exit 2, with the errors in `clickhouse-errors.log`.
5. [should-fix, fixed] `ops/drills/deploy-under-traffic.sh:100`: ssh's own messages named the server's address. It now runs with `ssh -q`.
6. [should-fix, fixed] `ops/drills/deploy-under-traffic.sh:137`: curl's messages, which name the host, went to `curl-errors.log`. `sent.log` now holds curl's exit code instead.
7. [should-fix, fixed] `ops/drills/deploy-under-traffic.sh:226`: `deploy.log` had no clock to match with `sent.log`. Each line now carries its second.
8. [nit, left] `ops/drills/deploy-under-traffic.sh:384`: a failed `mktemp -d` exits 1, which reads as a loss; it should be 2.
9. [nit, left] `docs/architecture/deployment.md:77`: "a request in flight on a stopping replica" should name the real gap, an idle keep-alive connection that the stopping replica has just closed.
10. [nit, fixed with the preflight fix] `ops/README.md:232`: the probe is sent every 3 s, not once.
11. [nit, left] `ops/README.md` section 15: the result block keeps its placeholders until the server run. It is filled in run 2.
12. [nit, rejected] `docs/features.json` is not in the allowed list: it is always allowed.
13. [nit, left] `ops/drills/deploy-under-traffic.sh:100`: there is no `ServerAliveInterval`, so a stalled connection hangs a reading or the deploy.
14. [nit, left] `README.md:56`, outside T15: the rehearsal's `curl` has no browser `-A`, so since T12 it gets `bot`.

**Lab, 2026-11-30:** proven on a stand (a scratch worktree, the rehearsed stack as project `mieru-drill`), with no change to the code. A process-group SIGINT during the restart ended the drill and its traffic at 260 events, and the restart went on through `ingest-2` and `api`. After `kill -9` no event followed. Caddy logs one error per failed request (`no upstreams available` 503, `dial … refused` 502). The stand's containers are down. Its volumes stay, since `protect.sh` blocks `down -v`, so the lab starts with `prod down -v`.

**Verifier, 2026-11-30: NEED_HUMAN.** 1 pass · 2 pass · 3 pass · 4 pass (710 and 716 events, `PASS`) · 5 pass (118 failed, exit 1; 92 missing, exit 1) · 6 human: the server run, not yet · OPS1 not run (it needs the server) · Scope clean · Test integrity clean.

**Reviewer, the preflight fix, 2026-11-30:** 0 must-fix, 1 should-fix, 2 nits.
1. [should-fix, fixed] `ops/drills/deploy-under-traffic.sh:124`: the comment said Postgres's clock set `created_at`. The `api` container sets it (`default=clock.now`); only `now()` is Postgres's. Both run on the server's one clock, so the code was right. The comment, `ops/README.md:232` and the spec's step 1 now say "the server's clock".
2. [nit, left] `ops/drills/deploy-under-traffic.sh:32-35`: the comment doesn't say where the 5 s over 30 come from: a refresh's own run time, milliseconds normally, up to `REFRESH_TIMEOUT_S`. A slower or failed refresh still shows as `unknown_site` drops.
3. [nit, left] criterion 4: its command checks two exits of 0, which a fresh stack passes even without the wait, since both replicas start together there. The regression proof is the out-of-step stand in Notes.

**Verifier, after the preflight fix, 2026-11-30: NEED_HUMAN.** On the stand, with the replicas 10.8 s apart: 1 pass · 2 pass · 3 pass · 4 pass (664 events after `Waiting 35s`, then 673 with no wait, `PASS`) · 5 pass (110 failed, exit 1; 91 missing, exit 1) · 6 human: the server rerun, not yet · OPS1 not run (it needs the server) · Scope clean · Test integrity clean.

**Verifier, final, 2026-11-30: DONE.** 1 pass · 2 pass · 3 pass · 4 pass and 5 pass, carried over from the stand runs of the same script (sha256 `59d1b7d5…`) · 6 confirmed: server run 2, `PASS`, 904 of 904, both hosts on `a464b2f`, checked against the run's files · OPS1 met by that run · Scope clean · Test integrity clean. Nit, left: `ops/drills/deploy-under-traffic.sh:13`, the header's exit-2 list leaves out a ClickHouse it couldn't read, which the code and `ops/README.md` include.

**Done, 2026-11-30:** OPS1 passes. A redeploy of production under 20 events a second lost nothing: 904 sent, 745 during the deploy, all stored exactly once.
