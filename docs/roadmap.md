# Mieru: roadmap

> What's being built now, what comes next, and every task up to the MVP. The scope is in [product.md](product.md) section 5. How a task runs, from spec to merge, is in [workflow.md](workflow.md).

---

## Now

| | |
|---|---|
| **Next** | T35 |
| **Open questions** | IPv6: T03 publishes no AAAA record, so every visitor connects over IPv4; IPv6 on `edge` waits for T26. T24's criteria 7 and 8 (the backup timers on the server, the OPS2 restore drill) are checked on the new CX23 server after the merge; OPS2 flips to passing then, in its own commit. T25's server checks finish after its push and merge: Alloy on the server (before the merge), the failing-check email, and the app containers' memory limits from the drill's peaks, in their own commit with decision 79. T29's stand found that the prod image's registration answers `500` on `PermissionError: '.outbox'` but still commits the user row; it needs its own fix, and with the launch task gone no task owns the Resend sender (decision 60). T30 finishes after its merge: `grafana.yml` applies the Frontend Observability app, its `faro_collector_url` goes into `apps/web/src/shared/lib/faro.ts` (and its host into the CSP if it differs) in its own commit, then criterion 9 on the rehearsal; the `Web no Faro measurement` watchdog alerts until a session arrives. |
| **Updated** | 2026-12-23 |

---

## How to read the task table

- **Status** goes `todo`, `spec`, `build`, `test`, `done`. What each status means and what you do at it: [workflow.md](workflow.md) section 3.
- **Features** are the ids in [features.json](features.json) that the task makes pass. A task's spec may make a feature's check more precise, never weaker.
- **Depends** lists the tasks that must be `done` first.
- **The order** builds the thinnest working loop first: one real page view from a real site into ClickHouse, in production. Each part is made complete after that loop works.

---

## M0: Ship the skeleton

**Done when:** `https://<api domain>/health/ready` and `https://<ingest domain>/health/ready` answer `ok` from the real server, a merge to `main` deploys by itself, and a rollback to the previous image has been rehearsed.

| ID | Task | Features | Depends | Status |
|---|---|---|---|---|
| T01 | **Config and startup hardening.** Safe defaults for an unset `ENV`, secret database URLs, apps built by `uvicorn --factory`, the api up while ClickHouse is down; lint, types, coverage and the image build on every PR | | | done |
| T02 | **Production compose, Caddy and TLS, rehearsed locally.** `compose.prod.yaml` and the Caddyfile (routing, health checks and retries, `X-Real-IP`, the log filter, headers), memory limits, the whole stack rehearsed on the Mac | | T01 | done |
| T03 | **Server bootstrap and first manual deploy.** `ops/bootstrap.sh`, the provider firewall, DNS in Cloudflare (DNS only), the real domain, the first deploy by hand | | T02 | done |
| T04 | **Automated deploy.** `ops/deploy.sh` (pull, migrate, rolling restart), a CI key that can only run it, `deploy.yml`, a rollback drill | | T03 | done |

## M1: First page view, end to end

**Done when:** a page view on one of your own sites lands in production ClickHouse within 35 seconds, and the end-to-end pipeline test passes in CI.

| ID | Task | Features | Depends | Status |
|---|---|---|---|---|
| T05 | **Postgres layer.** Async SQLAlchemy, Alembic, `organizations`, `sites`, `salts`, the test database with rollback per test, factories, the create-site tool | | T01 | done |
| T06 | **ClickHouse schema.** The `events` table, the migration runner (`mieru.tools.ch_migrate`), the test database, site-id isolation in tests | | T01 | done |
| T07 | **Ingest core.** Validation and limits, the site cache, daily salts and the visitor hash, `X-Mieru-Dropped`, `XADD`, the IP never leaving the request | I1 | T05 | done |
| T08 | **Writer core.** Consumer group, batches, insert with a dedup token, acknowledge only after the insert, clean shutdown | | T06, T07 | done |
| T09 | **Tracker.** Page views, SPA navigation, custom events, no `file:` pages or automated browsers, the 1 KB budget in CI, Playwright tests | T1-T4 (with T11) | | done |
| T10 | **Worker and salt rotation.** `python -m mieru.worker`: tomorrow's salt created and old salts deleted at startup and every full UTC hour | | T05 | done |
| T11 | **Pipeline test and first real traffic.** `tests/e2e/test_pipeline.py` in CI, writer and worker in production, ingest serving `/js/p.js`, the script on your own sites | T1-T4 | T04, T08, T09, T10 | done |

## M2: Complete the write path

**Done when:** I2, I3, I4 and OPS1 pass. Drops are counted by reason, events carry country, device and source, sessions survive midnight, and a deploy under traffic loses nothing.

| ID | Task | Features | Depends | Status |
|---|---|---|---|---|
| T12 | **Ingest defences.** Bots, spam referrers, the per-site rate limit, backpressure, the fallback queue while Redis is down, drop counters | I2 | T11 | done |
| T13 | **Enrichment.** Country from DB-IP (ingest), device, browser, OS, source and UTM tags (writer) | I3 | T11 | done |
| T14 | **Sessions.** Session state in Redis, the midnight hand-over, the `sessions` table and view, the writer crash test | I4 | T13 | done |
| T15 | **No lost events.** A drill that deploys under traffic and compares sent and stored counts, run on the server | OPS1 | T12, T14 | done |

## M3: Accounts and the dashboard

**Done when:** A1, A2, D1-D4 and D6 pass. A new user signs up, adds a site, installs the script and sees their traffic on the dashboard.

| ID | Task | Features | Depends | Status |
|---|---|---|---|---|
| T16 | **Auth.** Users, memberships, server-side sessions, argon2, email verification with the dev outbox, the login limiter, the Origin check, the tenant-isolation test | A1 (with T20) | T05 | done |
| T17 | **Sites API.** Create, list, update and delete; domain rules; the snippet; the "is it installed?" endpoint | A2 (with T23) | T16 | done |
| T18 | **Stats query builder.** Aggregate and timeseries in the site's timezone, filters, the read-only ClickHouse user and its limits, `stats_unavailable`, the seed tool | D1, D2 (with T21) | T14 | done |
| T19 | **Breakdowns and realtime.** Breakdowns by every MVP property with paging, current visitors, the stats cache | D3, D4 (with T22) | T18 | done |
| T20 | **Web foundation.** The Vite app per [frontend.md](frontend.md): router, typed client, queries, shell, theme, auth pages, sites list, the web CI job and size budgets | A1 | T16, T17 | done |
| T28 | **Web deploy.** The `mieru-web` image, atomic installs by `deploy.sh`, Caddy serving the files with the cache headers of [frontend.md](frontend.md) section 3 | | T20 | done |
| T21 | **Dashboard.** Date range, stat cards, the chart, filters in the URL | D1, D2, D6 (with T22) | T19, T20 | done |
| T22 | **Breakdown panels.** Panels with tabs, click to filter, "show more", the realtime badge, loading, empty and error states, the "IP Geolocation by DB-IP" credit under the countries panel (CC BY 4.0) | D3, D4, D6 | T21 | done |
| T23 | **Onboarding.** Add a site, the snippet with a copy button, the install check turning green | A2 | T17, T20 | done |

## M4: MVP launch

**Done when:** OPS2 and SEC1 pass.

| ID | Task | Features | Depends | Status |
|---|---|---|---|---|
| T24 | **Backups.** `pg_dump` nightly and ClickHouse `BACKUP` weekly to R2, encrypted, and a restore drill into empty databases on the Mac | OPS2 | T15 | done |
| T25 | **Server monitoring.** Grafana Cloud's free tier fed by a Grafana Alloy container: host and container metrics, container logs. Outside uptime checks on both domains and on `/health/pipeline` (the stream's age); email alerts for disk over 70%, memory, a stale backup and a silent Alloy; the Grafana config in Terraform; the app containers' memory limits measured under load (`api` and `ingest-1` run near theirs, decision 79) | | T15, T24 | done |
| T29 | **Backend telemetry.** OpenTelemetry in ingest, api, writer and worker, sent through Alloy: traces with no IP or user agent, the pipeline metrics of [architecture/observability.md](architecture/observability.md), `trace_id` in every log line; the Pipeline dashboard and its alerts | | T25 | done |
| T32 | **Ops automation and secrets.** Every secret in Infisical's free tier (EU), reached by OIDC from GitHub Actions and by its CLI on the Mac, and none left in GitHub; each deploy writes the server's `.env` from it and brings every service to the commit (Alloy and ClickHouse recreated when their config changes, Caddy when its service does, the backup units installed, a fresh server started); the Grafana Terraform planned on every PR that touches it and applied after the merge behind an approval | | T29 | done |
| T30 | **Frontend monitoring and web vitals.** Real-user vitals, load times, JS errors and failed API calls through Grafana Faro into Grafana Cloud Frontend Observability, with its alerts; Lighthouse CI on every PR against the budgets of [frontend.md](frontend.md) section 2; no backend change | | T29, T32 | done |
| T31 | **Cleanup comments.** Only the comments a line needs, in the web app, the backend, the tracker and then the infra files; no links from code to docs; the rule in [conventions.md](conventions.md) section 4 | | | done |
| T33 | **Simplify and dedupe the backend.** One property list, one stats scope and query model, one service lifecycle, one URL parser, shared test fixtures, dead config removed; behaviour, endpoints and the OpenAPI schema unchanged, no test lost | | T31 | done |
| T34 | **Feature-Sliced web app, simplified, with the tracker.** The web app in Feature-Sliced Design layers (pages first), checked by Steiger; unused web code removed, shared form and dashboard helpers, shared Vitest and Playwright helpers, the tracker's tests tidied; `diff-check.sh` following renames and watching `*.test.sh` | | T33 | done |
| T36 | **oxlint and oxfmt in the web app.** ESLint replaced by oxlint (TanStack rules through JS plugins, type-aware rules through `oxlint-tsgolint`), Prettier by oxfmt with Tailwind class sorting, semicolons at the end of statements (`semi: true`), the reformat in its own commit | | T34 | done |
| T35 | **Simplify and dedupe ops.** One test library for the ops shell tests, a simpler `deploy.sh`, the Grafana Terraform with `for_each` and `moved` blocks, the backup scripts' shared helpers, the repeated image checks in CI said once | | T34 | build |
| T26 | **Security and privacy pass.** Headers and CSP checked, `pip-audit`, `pnpm audit`, Trivy and `gitleaks` in CI, the privacy test (telemetry included), a port scan from outside | SEC1 | T23, T28, T29, T30, T31, T35 | todo |

---

## After the MVP

Planned after the launch, roughly in this order. Each gets task ids when it's next:

1. ops/readme.md simplify and docs
2. Goals and custom-property breakdowns (D5)
3. Shared links (D7)
4. Comparison and CSV export (D8)
5. Plans, quotas and usage (A3)
6. Stripe in test mode (A4)
7. Email alerts and the weekly report (A5, A6)
8. Load tests and the rollup decision
9. The Stats API (D8)
10. A landing page

---

## Done before the replan

- **Repository skeleton:** layout, `.gitignore`, `.editorconfig`, the Claude Code settings, hooks and agents, the PR template.
- **FastAPI skeleton:**
  - the `api` and `ingest` apps with `/health`, `/health/ready` and version endpoints;
  - settings, JSON logs with request ids, and the error handler;
  - local Compose with Postgres 17, Redis 7 (AOF) and ClickHouse;
  - pre-commit.
- **CI and image:** lint, types and tests against real databases on every PR; the image pushed to GHCR from `main`.
