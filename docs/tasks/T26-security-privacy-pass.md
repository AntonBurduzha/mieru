---
id: T26
title: Security and privacy pass
status: test
features: [SEC1]
depends: [T23, T28, T29, T30, T31, T35, T37, T38, T39, T40, T41]
branch: t26-security-privacy-pass
tier: critical
---

# T26 Security and privacy pass

## Goal
The privacy promise is proven by a test on every PR. CI fails on a vulnerable dependency, a vulnerable image or a committed secret. One script checks the live edge from outside: headers, CSP, open ports, and Caddy's log.

## Context pack
- **Docs:**
  - `docs/conventions.md` "Secrets, server, headers, dependencies", "Privacy guarantees and the privacy test" and "Checklist by area": the headers, the scanners' rules and the guarantees this task proves.
  - `docs/reference/backend-tests.md` "Other processes", "Telemetry", "ClickHouse", "The pipeline test" and "The privacy test": the fixtures to reuse and the privacy test's planned steps.
  - `docs/architecture/security.md` "Traces"; `docs/architecture/privacy.md` "Salt lifecycle" and "What is stored where".
  - `docs/architecture/deployment.md` "How Caddy is set up" and "Network and access": the headers, the log filter, the firewall, and the A-records-only decision.
  - `docs/frontend.md` "Headers" (the CSP) and "Visual design" (the fonts).
  - `ops/README.md` "Tools on the Mac" and "The ops tests".
- **Code to follow:**
  - `apps/backend/tests/e2e/test_pipeline.py`: the real ingest app through `serve`, `X-Real-IP`, then `run_once` and the ClickHouse reads.
  - `apps/backend/tests/e2e/conftest.py`: `live_site` and `live_owner`.
  - `apps/backend/tests/integration/ingest/test_telemetry.py:65`: `span_texts`, and searching every span for private values.
  - `apps/backend/src/mieru/services/salts.py:31`: `rotate_salts(session, today)`.
  - `.github/workflows/ci.yml:202`: a tool run as a pinned `docker run`. The `image` job loads `mieru-app:ci` and `mieru-web:ci` into the daemon.
  - `ops/testlib.sh` and `ops/server-env.test.sh`: shell tests with fakes on `PATH`.
  - `apps/web/scripts/precompress.mjs` with its `.test.mjs`: a build script tested by Vitest.
  - `apps/web/playwright.config.ts`: the `preview` web server.
- **Rules for this task:**
  - Never weaken or skip a test. If the privacy test finds a real leak, stop and ask: the fix is outside the allowed files.
  - The probe values come from documentation ranges: IP `203.0.113.77`, user agent `MieruPrivacyProbe/1.0`.
  - Logs are captured with `capfd`, since `configure_logging` binds its handler to stderr when the app is created.
  - Postgres is searched through SQL, every table's rows as `row_to_json(...)::text`, not `pg_dump`: CI's runner has no `pg_dump` that matches Postgres 17.
  - Time comes from `mieru.core.clock`; the two days are made with `time_machine`.
  - Workflows: `permissions` per job, at most `contents: read`. Tools are pinned by version and digest (an image) or commit SHA (an action). The scanners run as `docker run` of pinned images, so no third-party action code runs inside the job.
  - A scanner fails the job on high severity or worse: `pnpm audit --audit-level high`, Trivy `HIGH,CRITICAL` with `--ignore-unfixed`. pip-audit and gitleaks have no severity, so any finding fails them.
  - Shell scripts: bash 3.2 compatible (macOS); they print names, never a secret. The test greps its fakes' calls.
  - The CSP has one source, `ops/caddy/Caddyfile`. Preview and the script read it from there; neither keeps a copy.
  - IPv6 stays off: A records only. The doc says why: Docker's proxy shows every IPv6 visitor as the bridge gateway, and one client owns a whole /64, so the login and registration limiters would have to count per prefix.

## Scope
- **In:** the privacy test; pip-audit, pnpm audit, gitleaks and Trivy in CI; the CSP served by `vite preview` and a journey under it; `ops/security-check.sh` (headers, redirects, unknown host, port scan); the IPv4-only decision recorded; the "planned" wording removed.
- **Out:** IPv6 for visitors (its own task, if ever needed); Trivy on third-party images (caddy, postgres, redis, clickhouse, alloy); checks of the logs in Loki; account deletion (after the MVP).
- **Files allowed to change:**
  - `apps/backend/tests/e2e/test_privacy.py`
  - `.github/workflows/ci.yml`
  - `.gitleaksignore`
  - `apps/backend/Dockerfile` (added in the build, 2026-12-26: the runtime stage drops the base image's unused system pip, whose vendored packages fail Trivy)
  - `apps/web/vite.config.ts`, `apps/web/scripts/caddy-csp.mjs`, `apps/web/scripts/caddy-csp.test.mjs`, `apps/web/e2e/csp.spec.ts`
  - `apps/web/tsconfig.node.json` (added in the build, 2026-12-26: `allowJs`, so TS takes `readCsp`'s types from the `.mjs`'s JSDoc)
  - `ops/security-check.sh`, `ops/security-check.test.sh`
  - Docs: `docs/conventions.md`, `docs/reference/backend-tests.md`, `docs/architecture/security.md`, `docs/architecture/deployment.md`, `docs/frontend.md`, `ops/README.md`, `ops/docs/new-server.md`
  - The spec, `docs/roadmap.md`, `docs/features.json`

## Interfaces
- `apps/web/scripts/caddy-csp.mjs`: `export function readCsp(caddyfile: string): string` returns the value of the dashboard site's `Content-Security-Policy` header, and throws if there is none. `vite.config.ts` sets `preview.headers['Content-Security-Policy']` from it. `pnpm dev` is untouched.
- `ops/security-check.sh [--local]`: needs `MIERU_DOMAIN`, plus `MIERU_HOST` unless `--local` is given; `MIERU_HOST6` is optional. It prints one `ok - <check>` or `FAIL - <check>: <why>` line per check, and exits 1 if any check fails, 2 if it can't run (no curl or nmap, a variable missing). `--local` adds curl's `-k` for Caddy's local CA and skips the port scan.
- CI: a `security` job (`pip-audit`, `pnpm audit` ×2, `gitleaks`); the `image` job gets one Trivy step per image; the `ops` job runs `ops/security-check.test.sh`.

## Acceptance criteria
1. Events with IP `203.0.113.77` (in `X-Real-IP`) and user agent `MieruPrivacyProbe/1.0` go through the real ingest app. A failed api login comes from the same IP and user agent, then a writer cycle runs. After that, neither string, nor the token `MieruPrivacyProbe`, appears in:
   - Redis: every key name and value;
   - ClickHouse: `events` and `sessions` rows as text;
   - Postgres: every table's rows;
   - the captured logs, or any span.

   (auto: `uv run --directory apps/backend pytest -m e2e tests/e2e/test_privacy.py`)
2. The same IP and user agent get different visitor ids on two days, and after `rotate_salts` the salt from the day before yesterday is gone. (auto: `uv run --directory apps/backend pytest -m e2e tests/e2e/test_privacy.py -k days`)
3. CI runs, each pinned and failing on a finding:
   - `pip-audit` on the locked dependencies;
   - `pnpm audit --prod --audit-level high` for `apps/web` and `apps/tracker`;
   - `gitleaks` over the full history (`fetch-depth: 0`), with the two known test dummies in `.gitleaksignore`;
   - Trivy on `mieru-app:ci` and `mieru-web:ci`.

   (auto: the commands of "Proof of done" exit 0 locally; human: the PR's CI is green)
4. `vite preview` sends the Caddyfile's CSP. A journey through login, the sites page and a dashboard sees no `securitypolicyviolation` event, and Geist and Geist Mono are loaded (`document.fonts`). (auto: `pnpm --dir apps/web test:e2e e2e/csp.spec.ts`; `pnpm --dir apps/web test scripts/caddy-csp.test.mjs`)
5. `ops/security-check.sh` checks against `MIERU_DOMAIN`:
   - on the dashboard: HSTS, `nosniff`, `Referrer-Policy`, `Permissions-Policy`, and a CSP equal to the Caddyfile's;
   - on both hosts: no `Server` or `Via` header;
   - on `in.<domain>/js/p.js`: `Access-Control-Allow-Origin: *`, `Cache-Control: public, max-age=86400`, no CSP and no `Set-Cookie`;
   - `http://` redirects to `https://`, and an unknown host gets a closed connection;
   - `nmap` over every TCP port of `MIERU_HOST`, and `MIERU_HOST6` when set, finds exactly 22, 80 and 443 open.

   Each check fails on its own broken case. (auto: `bash ops/security-check.test.sh`)
6. The script passes against production, and Caddy's log holds no trace of the developer's IP after they use the dashboard. (human: `MIERU_HOST=<ip> MIERU_DOMAIN=<domain> ops/security-check.sh` prints only `ok` lines. Then, on the server, `docker compose -f compose.prod.yaml logs --since 15m caddy | grep -cF '<your IP>'` prints `0`.)
7. The docs say what is true now: the IPv4-only decision and its two reasons are in deployment.md, the roadmap's IPv6 open question is gone, and neither the privacy test nor the scanners are "planned" any more. (auto: `! grep -nF -e 'test_privacy.py`, planned' -e 'Planned: a security pass' -e 'privacy test *(planned)*' -e 'reconsidered in T26' docs/conventions.md docs/reference/backend-tests.md docs/architecture/security.md docs/roadmap.md`)

## Slices
1. **The privacy test:** after it, SEC1's check proves the guarantees. Criteria 1, 2. Files: `test_privacy.py`, and the docs `backend-tests.md` "The privacy test", `conventions.md` "Privacy guarantees and the privacy test", `security.md` "Traces". About 250 lines.
2. **Scanners in CI:** after it, CI fails on a vulnerable package or image, or a leaked secret. Criterion 3. Files: `ci.yml`, `.gitleaksignore`, and `conventions.md` "Dependencies", with the local commands and no "Planned". No test-writer: it's CI YAML, proven by running the commands. About 80 lines.
3. **The CSP in the browser:** after it, a CSP that breaks the dashboard fails a journey. Criterion 4. Files: `caddy-csp.mjs` and its test, `vite.config.ts`, `csp.spec.ts`, and `frontend.md` "Headers". About 150 lines.
4. **The outside check:** after it, one command checks the live edge. Criteria 5, 6, 7. Files: `security-check.sh` and its test, the `ops` job in `ci.yml`, `ops/README.md` (nmap in "Tools on the Mac", the ops tests, a "Which guide" row), `new-server.md` "9. After the first deploy" (a step and a short section), `deployment.md` "Network and access", and the roadmap's open question. About 300 lines.

## Tests to write
- **Slice 1:** `apps/backend/tests/e2e/test_privacy.py::test_no_probe_ip_or_user_agent_anywhere` (criterion 1); `::test_visitor_ids_differ_across_days_and_old_salt_is_deleted` (criterion 2).
- **Slice 2:** none; the scanner commands are run in Proof of done.
- **Slice 3:** `apps/web/scripts/caddy-csp.test.mjs` (it reads the real Caddyfile; it throws when there is no header); `apps/web/e2e/csp.spec.ts` (criterion 4).
- **Slice 4:** `ops/security-check.test.sh`: a passing run, then one failing case per check of criterion 5, plus `--local`, which skips the scan, and exit 2 when a variable is missing.

## Proof of done
From the repo root, each exits 0:
- `uv export --directory apps/backend --locked --no-emit-project --format requirements-txt > /tmp/t26-req.txt && uvx pip-audit --strict --disable-pip -r /tmp/t26-req.txt`
- `pnpm --dir apps/web audit --prod --audit-level high && pnpm --dir apps/tracker audit --prod --audit-level high`
- `docker run --rm -v "$PWD:/repo:ro" <the pinned gitleaks image> git /repo --redact` prints `no leaks found`
- Trivy, the pinned image, on both images built locally with the commands of ci.yml's `image` job
- `scripts/check.sh --full`

## Notes
Found at gate 1 (2026-12-26), by read-only runs on `main` at e75f095:
- **Scanners today:** `pnpm audit --prod` is clean for web and tracker. `pip-audit --strict` is clean over `uv export --locked --no-dev --no-emit-project` (about 1,950 lines). `gitleaks git` (ghcr.io/gitleaks/gitleaks, latest at the time) scanned 148 commits and found 2 `generic-api-key` hits, both test dummies:
  - `apps/backend/tests/integration/api/test_password_reset.py:490` (`NEW_PASSWORD`, commit 87f0a98);
  - `apps/backend/tests/unit/core/test_email.py:18` (`KEY`, commit 3c4e362).

  Put their fingerprints (`<commit>:<file>:<rule>:<line>`, from `--report-format json`) in `.gitleaksignore`. An inline `gitleaks:allow` can't fix past commits. `pip-audit`: decide whether dev deps are scanned too (both is safer; the dev group runs in CI).
- **Trivy:** not run yet. The app image is `python:3.13-slim` (Debian), so `--ignore-unfixed` matters. The web image is `busybox:1.37.0` holding static files. Run it in the `image` job after `./.github/actions/images`, which loads both `:ci` tags (`load: true`). Mount the Docker socket into the pinned Trivy image (`-v /var/run/docker.sock:/var/run/docker.sock`). Cache Trivy's DB if it helps (`actions/cache`, pinned by SHA). Look up the current Trivy and gitleaks releases and pin each image by its digest. Trivy's GitHub Action and some Trivy releases were hijacked in a 2026 supply-chain attack, so check the release you pin isn't one of them.
- **gitleaks in CI:** the `security` job's checkout needs `fetch-depth: 0` for the history. `persist-credentials: false` as in every job.
- **Tools on the Mac:** neither `trivy`, `gitleaks` nor `nmap` is installed; Docker Desktop runs. The scanners run through `docker run` and pip-audit through `uvx`. nmap must be on the Mac (`brew install nmap`), since Docker Desktop's NAT makes a scan from a container unreliable and usually has no IPv6.
- **Privacy test:** `tests/e2e/conftest.py` star-imports the integration fixtures (`settings`, `db_engine`, `redis_db`, `serve`), so `test_privacy.py` sits beside `test_pipeline.py` and reuses `live_site`, `live_owner`, `tracker_body`-style bodies and `run_once`. `span_texts` is in `tests/integration/ingest/test_telemetry.py`: import it, don't copy it. Spans come from the `telemetry` fixture (`tests/conftest.py`). Login is `LOGIN = "/api/v1/auth/login"` in `tests/integration/api/conftest.py`. The login limiter's Redis keys hold an IP hash, which the search must not match: search for the raw strings only. The two days: `time_machine.travel`, `ensure_salts`/`rotate_salts` from `mieru.services.salts`, and `visitor_id` from `mieru.ingest.visitor`, or two runs of the ingest app on two travelled days. Redis: `SCAN` with a type check per key (string, hash, stream, zset, set, list).
- **The CSP:** Vitest already includes `scripts/**/*.test.mjs`, so the reader is `apps/web/scripts/caddy-csp.mjs`. The CSP is on the `{$MIERU_DOMAIN}` site block of `ops/caddy/Caddyfile` (one `header Content-Security-Policy "..."` line); the ingest block has none. `vite.config.ts` has `preview: { port: 3000, strictPort: true, proxy }`; add `headers` there only. Playwright runs `pnpm preview` in CI and `pnpm build && pnpm preview` locally. Faro is off in the preview build, so `connect-src` only needs `'self'`. Fonts are in `src/app/fonts/` (Geist, Geist Mono, woff2), served from `/assets/`.
- **The outside check:** follow `ops/server-env.test.sh` for the fakes on `PATH` and `ops/testlib.sh` for `start`, `pass` and `fail`. The script reads the expected CSP from the Caddyfile (same source as preview). The unknown host: `curl --resolve other.<domain>:443:<ip>` gets a closed connection (Caddy's `https:// { abort }`). HTTP: `http://<domain>/` answers `308` with `Location: https://...`. Ingest has no access log, and the dashboard's log filter deletes the client address. Criterion 6 checks this in prod, where the developer runs the commands themselves.
- **Docs to change:** `conventions.md` lines 199, 317 and 331 (the privacy test and the scanners, "planned"); `backend-tests.md` "The privacy test *(planned)*"; `security.md` "Traces", last sentence; `deployment.md` "Network and access", the A-records line; the roadmap's IPv6 open question, which is removed. The Now block's Updated date changes with it.
- **Risks:** a real leak found by the privacy test (stop and ask). Trivy finding a fixable HIGH in the base image: that means a Dockerfile change, which is outside the files; ask. CI's `permissions` is `contents: read` at the top of `ci.yml` (conventions says `{}`; leave it as it is, out of scope).

**Build progress**
- Slice 1 tests: `test_privacy.py`, both tests pass at once (the behaviour exists; the task adds the proof); no leak found. Each search was shown to see real rows (by sanity checks kept in the test, and a reverted swap to known strings). Beyond the spec: a successful login of the probe plus `GET /api/v1/me`, so `auth_sessions` is searched too. For the docs: backend-tests.md still says `pg_dump` and `HGETALL/XRANGE/GET`; the test uses `row_to_json` and a per-type `SCAN` read. After a writer cycle Redis holds `sess:<site>:<vid>`, `rl:login:<hash>:*`, `rl:login-email:<hash>:*`, `rl:<site>:*` and the empty `events` stream.
- Slice 1 code: no source change; docs `backend-tests.md` "The privacy test" (+20 -16), `conventions.md` (+4 -4, "planned" gone from four places), `security.md` "Traces" (+1 -1). Test 277 lines. `scripts/check.sh backend` 4 ok (1773 passed); `pytest -m e2e tests/e2e/test_privacy.py` 2 passed. `conventions.md` "Planned: a security pass" is left for slice 2.
- Slice 2 code (blocked): `ci.yml` +54 (a `security` job; 2 Trivy steps and a `TRIVY` env in `image`), `.gitleaksignore` (2 fingerprints), `conventions.md` "Dependencies". Pinned: gitleaks v8.30.1 and Trivy 0.77.0 by digest (0.77.0 is outside GHSA-69fq-xp46-6x23, the March 2026 attack), `pip-audit@2.10.1`; dev deps scanned too. Local: pip-audit, pnpm audit ×2, gitleaks (149 commits) and Trivy on `mieru-web:ci` exit 0, and each fails on a planted finding; actionlint and the workflow schema pass; check.sh backend 4 ok. **Stop:** Trivy on `mieru-app:ci` finds 5 fixable HIGHs, all in the base image's system pip `_vendor` (msgpack, urllib3, setuptools 70.3.0), which the app never runs. Proposed fix: delete system pip and ensurepip in the Dockerfile's final stage (tried on a throwaway image: Trivy 0, smoke test passes). Needs `apps/backend/Dockerfile` in the allowed files. Also: `scripts/diff-check.sh --spec` misses the second path on a line (`.gitleaksignore`), a parser bug outside this task.
- Slice 2 unblocked: the developer approved the Dockerfile fix. `apps/backend/Dockerfile` +4 -1: the runtime stage's existing `groupadd`/`useradd` RUN also deletes system pip, its dist-info, `ensurepip` and `/usr/local/bin/pip*` (no new layer). Nothing calls pip at runtime (grep over ops, compose, Dockerfiles, CI, src, migrations, scripts); `alembic` runs from the venv. Trivy 0.77.0 exits 0 on both images; the image job's checks pass (smoke test, tracker budget, GeoIP, `install.test.sh`). check.sh backend 4 ok; diff-check clean. No doc describes the image's contents. The prod app container now has no pip.
- Slice 3 tests: `caddy-csp.test.mjs` (6 tests: the real Caddyfile's value verbatim, dashboard vs ingest blocks, throws with none) and `e2e/csp.spec.ts` (2 tests: the header on `/login` and `/sites`; a journey with an init-script violation listener and `document.fonts`). Both fail on the missing module. A throwaway injected CSP showed the journey catches `font-src 'none'` (fonts []) and `style-src` without `'unsafe-inline'` (8 violations), and passes under the real CSP. Risk: `tsconfig.node.json` has no `allowJs`, so importing the `.mjs` from TS may raise TS7016.
- Slice 3 code (blocked): `caddy-csp.mjs` (25 lines, JSDoc types), `vite.config.ts` +17 -3 (a function config; the Caddyfile is read only when `isPreview`, since the web image build copies `apps/web` without `ops/`), `frontend.md` "Headers" +1. The CSP journey passes 2/2 (against `build:dist` + `preview`). **Stops:** (1) `caddy-csp.test.mjs:10` can't load: in jsdom, Vitest rewrites `new URL('<literal>', import.meta.url)` to `self.location`, so `readFileSync` gets an http URL; fix in the test is `join(import.meta.dirname, ...)` (a throwaway copy passes 6/6). (2) TS7016 and oxlint `no-unsafe-*` on the `.mjs` import: needs `"allowJs": true` in `tsconfig.node.json`, or a `caddy-csp.d.mts`; both outside the files.
- Slice 3 unblocked (the developer approved both): the test's line 10 builds the path with `join(import.meta.dirname, ...)` (+2 -1, no assertion changed); `tsconfig.node.json` gets `"allowJs": true` (it pulls in only `scripts/caddy-csp.mjs`; `checkJs` stays off). Unit 6 passed, CSP journey 2 passed through the normal `pnpm build`, `scripts/check.sh web` 3 ok (680 passed).
- Slice 4 tests: `ops/security-check.test.sh`, 23 checks, all failing on the missing script. The fake contract (check names, curl by URL host, header block only with CRLF, closed connection = exit 35/52, `--resolve` must point at `MIERU_HOST`, nmap parsed from normal output) is a comment at the top of the test. The test-writer couldn't run it against a reference script (auto mode refused), so the builder's first green run is also the test's first. Left open: `--local` without nmap on PATH.
- Slice 4 code: `ops/security-check.sh` (198 lines; `--resolve` to `MIERU_HOST` on every call; the unknown host is `mieru-unknown-host.<domain>`, curl exit 35/52/56 = closed; nmap `[-6] -Pn -T4 -p-`; `--local` needs no nmap), the `ops` job step in `ci.yml` (+2 -1), `ops/README.md` +3, `new-server.md` +23 -1 (step 5 and "Check the edge from outside"; it finds the developer's IP with `curl -4s https://api.ipify.org`), `deployment.md` +1 -1, the roadmap's IPv6 question gone. Test 23/23 (also under bash 3.2 and on Linux), check.sh 7 ok, every ops test exits 0, criterion 7's grep exits 0. Against the rehearsed stack, `MIERU_DOMAIN=localhost ops/security-check.sh --local`: 15 `ok` lines. Found after: the roadmap's "Built" table (42 lines) had been lost from the working tree; the orchestrator restored it from HEAD minus the IPv6 line. A stray `./sys` link at the repo root comes from the test: `make_sys_path` runs `ln -s "$dir"/* "$SYS"/` under `nullglob`, so an empty PATH folder leaves `ln -s $SYS/`, which links into the cwd. The link was removed; the test's fix goes to the fix round (no assertion changes).
- Full checks: `scripts/check.sh --full` 10 ok (pytest 1773, e2e 3, vitest 680, size within budgets, journeys 21).
- Review: 0 must, 6 should (`security-check.sh` HSTS/Referrer/Permissions values not checked exactly; new-server.md omits `MIERU_HOST6`; the privacy test misses the IP truncated or as an integer; ClickHouse tables hardcoded; `uvx pip-audit` deps unpinned (`--exclude-newer`); which scanners block a deploy undocumented (design)), 5 nits. Outside the diff: Redis AOF keeps raw user agents on disk, and `short_hash` is unkeyed. The developer chose a follow-up task; both are recorded as a roadmap open question.
- QA: S1-S13 proven (notes `docs/learn/T26-qa.md`), criterion 6 left to the developer with its commands. One bug: the test's `./sys` link (trigger: `/opt/homebrew/sbin` holds only a dotfile). Observation: Trivy can't scan inside `busybox` ("Supported files for scanner(s) not found"), so the web image's step catches only secrets. An orphaned `vite preview` on :3000 from slice 3's builder was stopped. nmap isn't on the Mac yet (`brew install nmap` for criterion 6).
- Fix round: the `./sys` leak fixed in setup only; HSTS, Referrer-Policy and Permissions-Policy checked by exact value (the Caddyfile and conventions agree), with 3 new wrong-value cases; `MIERU_HOST6` in new-server.md's command; `PROBES` adds `203.0.113.` and the IP as an integer; ClickHouse tables from `system.tables` (now `schema_migrations` too), Postgres every schema but the catalogs (a planted leak in each was caught, then removed); `uvx --exclude-newer 2026-12-26T00:00:00Z pip-audit@2.10.1`; `deploy` needs `[publish, ops, security]`, explained in conventions.md; the busybox gap noted. Test 23/23 under bash 3.2, privacy test 2 passed, actionlint 0, check.sh 7 ok, diff-check clean. Nits left: the ci.yml/conventions wording on third-party actions, the ipify lookup, `python3.*` in the Dockerfile, `tracker_body` copied, metric attributes not searched.
- Re-review of the fix: 0 must, 1 should (conventions.md "Scanners in CI": with `deploy` needing `security`, an advisory with no fixed release blocks every deploy, and the doc gives no way out), 1 nit (a real leaked secret: rotate first, then its fingerprint in `.gitleaksignore`). `deploy`'s wiring confirmed right: `security` has no `if:`, so it never skips `deploy`.
- QA re-proof: S3, S4, S10, S11, S12 pass again. Surprise: the privacy test fails when another pytest runs at once (both share Redis db 15 and `mieru_test`); the lab must say so.
- Verifier: NEED_HUMAN, nothing failed: criteria 1, 2, 3a, 4, 5, 7 pass; 3b (the PR's CI) and 6 (prod) are the developer's. Its first `check.sh --full` failed in unrelated tests (`mieru_test` missing, a 320 px journey) while the QA call shared the test databases; the rerun was 10 ok. SEC1's check exits 0.
- Doc fix: conventions.md "Scanners in CI" (+1 -1) gives the way out when no fix exists: `--ignore-vuln <ID>` on the pip-audit line, or the GHSA under `audit.ignore` in the app's `pnpm-workspace.yaml` (`pnpm audit --ignore`), each with a reason and an end date; an urgent hotfix goes through deploy.yml's `workflow_dispatch` with the full sha. check.sh 7 ok; criterion 7's grep 0. No scenario touched.
- Lab: `docs/learn/T26-security-privacy-pass.md`, 16 scenarios; one `needs proof` (the `wrong_password` log line) proven by `qa` and filled in, plus a cleanup scoped to the probe's `site_id` and `visitor_id`. `grep -c 'needs proof'` prints 0.

## Review
**Reviewer, 2026-12-26:** 0 must-fix, 6 should-fix, 5 nits; the re-review of the fix: 0 must-fix, 1 should-fix, 1 nit.
1. [should-fix, fixed] `ops/security-check.sh:93`: HSTS, Referrer-Policy and Permissions-Policy only checked for presence; now exact values, with three wrong-value cases in the test.
2. [should-fix, fixed] `ops/docs/new-server.md:161`: the IPv6 side was never scanned; the command sets `MIERU_HOST6`.
3. [should-fix, fixed] `apps/backend/tests/e2e/test_privacy.py:41`: the IP truncated or as an integer would slip past; both are probes now.
4. [should-fix, fixed] `apps/backend/tests/e2e/test_privacy.py:127`: ClickHouse tables hardcoded; now from `system.tables`, and Postgres from every schema but the catalogs.
5. [should-fix, fixed] `.github/workflows/ci.yml:245`: pip-audit's dependencies resolved fresh; now `uvx --exclude-newer`.
6. [should-fix (design), fixed] `.github/workflows/ci.yml:334`: only Trivy blocked a deploy; `deploy` now needs `security`, explained in conventions.md.
7. [should-fix, fixed] `docs/conventions.md:317`: no way out when an advisory has no fixed release; now an ignore with a reason and an end date, or the manual deploy.
8. [nit, left] `.github/workflows/ci.yml:228`, `docs/conventions.md:317`: "no third-party action code runs beside the checkout" isn't true (setup-uv, pnpm, setup-node); "no scanner runs as a third-party action" is.
9. [nit, left] `ops/docs/new-server.md:169`: `curl -4s https://api.ipify.org` sends the operator's IP to a third party; `echo "${SSH_CLIENT%% *}"` on the server gives it.
10. [nit, left] `apps/backend/Dockerfile:33`: `python3.13` in the paths; `python3.*` survives a base bump.
11. [nit, left] `apps/backend/tests/e2e/test_privacy.py:56`: `tracker_body` copies `test_pipeline.py:32`; import it.
12. [nit, left] `apps/backend/tests/e2e/test_privacy.py:211`: metric attributes aren't searched.
13. [nit, left] `docs/conventions.md:317`: a real leaked secret is rotated first, then its fingerprint goes in `.gitleaksignore`.

QA: one bug, fixed: `ops/security-check.test.sh` left a `./sys` link in the cwd when a PATH folder was empty. Outside the diff, for a follow-up task (the roadmap's open question): the Redis AOF keeps raw user agents on disk, and `short_hash` is unkeyed.

**Verifier, 2026-12-26: NEED_HUMAN.** 1 pass (exit 0) · 2 pass · 3 pass locally (pip-audit, pnpm audit ×2, gitleaks, Trivy ×2); the PR's CI: human · 4 pass · 5 pass · 6 human (prod) · 7 pass · `check.sh --full` 10 ok · Scope clean · Test integrity clean. Run before the doc fix of finding 7 (conventions.md only).
