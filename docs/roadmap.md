# Mieru: roadmap

> What's being built now, what comes next, and what's built. The scope is in [product.md](product.md). How a task runs, from spec to merge, is in [workflow.md](workflow.md).

## Now

**Next:** T26: the security and privacy pass (it checks the CSP against the self-hosted fonts).

**Open questions:**

- **Two privacy gaps T26's review found, for a follow-up task.** Redis runs with `--appendonly yes` (`compose.yaml`, `compose.prod.yaml`), so the raw user agent of every event in the stream stays on disk in the AOF until a rewrite, against guarantee 4 of `docs/conventions.md`; the fix is parsing the user agent in ingest before `XADD`, or no AOF. And `short_hash` (`mieru.core.security`) is an unkeyed, truncated SHA-256, so the login limiter's keys can be reversed to the user's IP by trying every IPv4 address; the fix is a keyed HMAC.
- **OPS2, the restore drill,** hasn't run against the current server's backups yet. It flips to passing after one drill ([ops/docs/backups.md](../ops/docs/backups.md), "The restore drill"), in its own commit.
- **Server checks of monitoring:** Alloy sending from the server, the alert email ([ops/docs/monitoring.md](../ops/docs/monitoring.md), "Test the alert path"), and the app containers' memory limits re-measured from the drill's peaks ("Re-measure the memory limits"), in their own commit.
- **Faro's alert label.** After the first real dashboard session, check that the Web alerts see Faro's lines ([ops/docs/troubleshooting.md](../ops/docs/troubleshooting.md), "Monitoring").
- **Email alerts.** T39 logs `email_failed` and counts `mieru.worker.emails` by result; an alert on failed or stuck emails comes with the next Grafana change.
- **Grafana's contact point** must move to the new resource once the stack runs Grafana 13.4, before Grafana 14 ([ops/docs/monitoring.md](../ops/docs/monitoring.md), "Due: the contact point resource").

**Updated:** 2026-12-26

## How to read the tables

- **Status** goes `todo`, `spec`, `build`, `test`, `done`. What each means and what you do at it: [workflow.md](workflow.md).
- **Features** are the ids in [features.json](features.json) that the task makes pass. A spec may make a feature's check more precise, never weaker.
- **Depends** lists the tasks that must be `done` first.

## MVP launch

**Done when:** OPS2 and SEC1 pass.

| ID | Task | Features | Depends | Status |
|---|---|---|---|---|
| T37 | **Visual design.** The design of [frontend.md](frontend.md), "Visual design", across the app: the tokens and self-hosted fonts, the logo and favicon, the header, stat cards, chart, breakdown rows with the bundled icons and SVG flags, the centred forms and the footer, in both themes | | T34, T36 | done |
| T38 | **Comparison and the sites table.** `compare=previous_period` on the aggregate and timeseries endpoints fills `change`; the stat cards show their change; the chart draws the previous period dashed, with a legend, the subtitle, the tooltip's previous value and a table column; `/sites` becomes a table: a letter avatar, a 30-day sparkline, visitors and change per site (one query per row through the existing endpoints), "Waiting for the first event" and an install callout for a site without events, the site count in the footer; "+ Add filter" picks a property, then a value from its breakdown | | T37 | done |
| T39 | **Email delivery and resend.** The api puts each email into an `outbox_emails` table in the same transaction as the account and its link; the worker delivers it through Resend with the row id as the idempotency key, retrying with backoff, and keeps each row's delivery status; the prod settings and the operator guide, so sign-up works in production; "Resend the email" on the unverified banner | A1 | T37 | done |
| T41 | **Sparklines on the stat cards.** Each of the five stat cards draws its metric's trend in its bottom-right corner, from the timeseries the dashboard already fetches with all five metrics (no new request, no api change): one point per bucket of the chart's interval, the selected card's line in the accent and the others muted; a bucket without visits draws every line at 0, as the chart does; while the timeseries loads or fails the cards show their numbers without a line | | T38 | done |
| T40 | **Password reset.** "Forgot password?" on login: a reset link by email through `email_tokens` with a new purpose `reset_password` (a CHECK migration) and T39's outbox, request and confirm endpoints with rate limits like register's, the two forms; a reset ends every session | A7 | T39 | done |
| T26 | **Security and privacy pass.** Headers and CSP checked, `pip-audit`, `pnpm audit`, Trivy and `gitleaks` in CI, the privacy test (telemetry included), a port scan from outside | SEC1 | T23, T28, T29, T30, T31, T35, T37, T38, T39, T40, T41 | test |

## After the MVP

Planned after the launch, roughly in this order. Each gets a task id when it's next:

1. API tokens and the MCP server (D9, and D8's API keys): read-only tokens, `/mcp` with the stats tools ([architecture/api.md](architecture/api.md), "MCP")
2. OAuth for MCP connectors (D9), so claude.ai and ChatGPT connect
3. Goals and custom-property breakdowns (D5)
4. Shared links (D7)
5. CSV export (D8; the comparison with the previous period is built in T38)
6. Plans, quotas and usage (A3)
7. Stripe in test mode (A4)
8. Email alerts and the weekly report (A5, A6)
9. Load tests and the rollup decision
10. The Stats API (D8)
11. A landing page

## Built

What each task built is in the code, the docs and its PR; the list keeps the ids for the dependencies above.

| ID | Task | Features | Status |
|---|---|---|---|
| T01 | Config and startup hardening | | done |
| T02 | Production Compose, Caddy and TLS, rehearsed locally | | done |
| T03 | Server bootstrap and first manual deploy | | done |
| T04 | Automated deploy and rollback | | done |
| T05 | Postgres layer | | done |
| T06 | ClickHouse schema and migrations | | done |
| T07 | Ingest core | I1 | done |
| T08 | Writer core | | done |
| T09 | Tracker | T1-T4 | done |
| T10 | Worker and salt rotation | | done |
| T11 | Pipeline test and first real traffic | T1-T4 | done |
| T12 | Ingest defences | I2 | done |
| T13 | Enrichment | I3 | done |
| T14 | Sessions | I4 | done |
| T15 | No lost events: the deploy drill | OPS1 | done |
| T16 | Auth | A1 | done |
| T17 | Sites API | A2 | done |
| T18 | Stats query builder | D1, D2 | done |
| T19 | Breakdowns and realtime | D3, D4 | done |
| T20 | Web foundation | A1 | done |
| T21 | Dashboard | D1, D2, D6 | done |
| T22 | Breakdown panels | D3, D4, D6 | done |
| T23 | Onboarding | A2 | done |
| T24 | Backups and the restore drill | OPS2 | done |
| T25 | Server monitoring | | done |
| T28 | Web deploy | | done |
| T29 | Backend telemetry | | done |
| T30 | Frontend monitoring and web vitals | | done |
| T31 | Cleanup comments | | done |
| T32 | Ops automation and secrets | | done |
| T33 | Simplify and dedupe the backend | | done |
| T34 | Feature-Sliced web app, with the tracker | | done |
| T35 | Simplify and dedupe ops | | done |
| T36 | oxlint and oxfmt in the web app | | done |
