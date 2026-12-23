# Mieru: roadmap

> What's being built now, what comes next, and what's built. The scope is in [product.md](product.md). How a task runs, from spec to merge, is in [workflow.md](workflow.md).

## Now

**Next:** T37, then T26: the security pass checks the CSP against the self-hosted fonts.

**Open questions:**

- **IPv6 for visitors.** There are no AAAA records, so every visitor connects over IPv4 (Docker's proxy would hide IPv6 addresses). IPv6 on the `edge` network is reconsidered in T26.
- **OPS2, the restore drill,** hasn't run against the current server's backups yet. It flips to passing after one drill ([ops/docs/backups.md](../ops/docs/backups.md), "The restore drill"), in its own commit.
- **Server checks of monitoring:** Alloy sending from the server, the alert email ([ops/docs/monitoring.md](../ops/docs/monitoring.md), "Test the alert path"), and the app containers' memory limits re-measured from the drill's peaks ("Re-measure the memory limits"), in their own commit.
- **Faro's alert label.** After the first real dashboard session, check that the Web alerts see Faro's lines ([ops/docs/troubleshooting.md](../ops/docs/troubleshooting.md), "Monitoring").
- **Sign-up in production** answers `500`: there is no email sender, and the dev outbox can't write inside the image, yet the user row is saved first. It needs its own fix and an email provider; no task owns it yet.
- **Grafana's contact point** must move to the new resource once the stack runs Grafana 13.4, before Grafana 14 ([ops/docs/monitoring.md](../ops/docs/monitoring.md), "Due: the contact point resource").

**Updated:** 2026-12-23

## How to read the tables

- **Status** goes `todo`, `spec`, `build`, `test`, `done`. What each means and what you do at it: [workflow.md](workflow.md).
- **Features** are the ids in [features.json](features.json) that the task makes pass. A spec may make a feature's check more precise, never weaker.
- **Depends** lists the tasks that must be `done` first.

## MVP launch

**Done when:** OPS2 and SEC1 pass.

| ID | Task | Features | Depends | Status |
|---|---|---|---|---|
| T37 | **Visual design.** The design of [frontend.md](frontend.md), "Visual design", across the app: the tokens and self-hosted fonts, the logo and favicon, the header, stat cards, chart, breakdown rows with the bundled icons and SVG flags, the centred forms and the footer, in both themes; screenshot tests lock the dashboard, login and add-site pages | | T34, T36 | build |
| T26 | **Security and privacy pass.** Headers and CSP checked, `pip-audit`, `pnpm audit`, Trivy and `gitleaks` in CI, the privacy test (telemetry included), a port scan from outside | SEC1 | T23, T28, T29, T30, T31, T35, T37 | todo |

## After the MVP

Planned after the launch, roughly in this order. Each gets a task id when it's next:

1. API tokens and the MCP server (D9, and D8's API keys): read-only tokens, `/mcp` with the stats tools ([architecture/api.md](architecture/api.md), "MCP")
2. OAuth for MCP connectors (D9), so claude.ai and ChatGPT connect
3. Goals and custom-property breakdowns (D5)
4. Shared links (D7)
5. Comparison and CSV export (D8)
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
