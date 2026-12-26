---
id: T26
title: Security and privacy pass
status: build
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
  - `.github/workflows/ci.yml`, `.gitleaksignore`
  - `apps/web/vite.config.ts`, `apps/web/scripts/caddy-csp.mjs`, `apps/web/scripts/caddy-csp.test.mjs`, `apps/web/e2e/csp.spec.ts`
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

## Review
