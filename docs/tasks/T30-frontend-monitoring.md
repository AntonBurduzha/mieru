---
id: T30
title: Frontend monitoring and web vitals
status: build
features: []
depends: [T29, T32]
branch: t30-frontend-monitoring
---

# T30 Frontend monitoring and web vitals

## Goal
The dashboard reports, from real users' browsers, its web vitals (FCP, LCP, INP, CLS, TTFB), page and resource load times, JS errors and failed API calls to Grafana Cloud Frontend Observability through the Faro Web SDK, and Grafana alerts past the budgets of `docs/frontend.md` section 2. Lighthouse CI checks the same budgets in the lab on every PR. No backend change.

## Context pack
- **Docs:** `docs/frontend.md` sections 2 (the budgets and the measured sizes: `/login` has about 9 KB left), 3 (one build for every environment; the CSP), 10 and 11 (rewritten here); `docs/architecture/observability.md` "MVP"; `docs/conventions.md` sections 6.8 and 7.6; `docs/architecture/decisions/deployment.md` 83 and 86 (the store and the Grafana apply); `ops/README.md` section 18.
- **Code to follow:** `apps/web/src/routes/__root.tsx` (`errorComponent`, a window listener in an effect); `apps/web/src/api/client.ts` (the `errors` middleware: `onResponse` with `schemaPath`, `onError`); `apps/tracker/src/` `mieru_ignore` (a `localStorage` switch); `apps/web/e2e/stand.ts` (`logInNewUser`, `seed`); `apps/web/scripts/size.mjs` (what counts as first-load JS); `ops/grafana/alerting.tf` (the Pipeline rule group's map), `versions.tf`, `variables.tf`, `tf.sh`; `ops/secrets.sh` `GRAFANA_NAMES` and its test; `ops/caddy/Caddyfile` line 59 (the CSP).
- **Rules for this task:**
  - No file under `apps/backend` changes.
  - Faro is imported only through a dynamic `import()` started after the first render, when the browser is idle, so no Faro byte is first-load JS and the size budgets hold.
  - One build for every environment: the collector URL is a constant in `faro.ts` (it is public in every browser anyway). Faro starts only on an `https:` origin whose host isn't `localhost`, or when `localStorage.mieru_faro` is `"on"`; the environment it reports is `location.hostname`.
  - Nothing identifies a dashboard user: no user meta, no email or user id, sessions not persistent, geolocation off in the app, no console capture, no session replay, no tracing package. URLs lose their query string in `beforeSend`; the view name is the route pattern (`/sites/$siteId`), never a real id.
  - Faro is for the dashboard only; the tracker and ingest never load it, so visitors of tracked sites stay unseen by any third party (conventions 7.6, guarantee 5).
  - A failed or blocked Faro load or send never breaks or slows the app and is never shown.
  - Lighthouse runs only in its own command, never inside `pnpm test:e2e`.
  - Never delete, skip or weaken a test.

## Scope
- **In:** Faro in the web app, with the route error boundary and the API client's failures pushed to it; the Frontend Observability app, the new store secret and the `Web` alert rules in Terraform; the CSP; Lighthouse CI in the web job; the docs.
- **Out:** source maps and their upload; traces from the browser to the api; session replay; vitals on the tracker. The app's first apply runs after the merge in `grafana.yml` (decision 86), and the collector URL it prints goes into `faro.ts` in a follow-up commit (Open questions).
- **Files allowed to change:**
  - `apps/web/package.json`, `apps/web/pnpm-lock.yaml`, `apps/web/src/lib/faro.ts`, `apps/web/src/lib/faro.test.ts`, `apps/web/src/routes/__root.tsx`, `apps/web/src/api/client.ts`, `apps/web/src/api/client.test.ts`, `apps/web/src/test/setup.ts`
  - `apps/web/lighthouserc.cjs`, `apps/web/e2e/lighthouse.setup.ts`, `apps/web/playwright.config.ts`, `.github/workflows/ci.yml`
  - `ops/grafana/frontend.tf`, `ops/grafana/alerting.tf`, `ops/grafana/versions.tf`, `ops/grafana/variables.tf`, `ops/secrets.sh`, `ops/secrets.test.sh`, `ops/caddy/Caddyfile`
  - `docs/frontend.md`, `docs/architecture/observability.md`, `docs/architecture/decisions.md`, `docs/architecture/decisions/frontend.md`, `docs/conventions.md`, `ops/README.md`

## Interfaces
- `apps/web/src/lib/faro.ts`:
  - `shouldStart(location, storage): boolean`;
  - `startFaro(router)`: imports `@grafana/faro-web-sdk` and calls `initializeFaro` with `url: FARO_COLLECTOR_URL`, `app: {name: 'mieru-web', version: <build commit or 'dev'>, environment: location.hostname}`, `getWebInstrumentations({captureConsole: false})`, `sessionTracking: {persistent: false}` and `beforeSend` (query strings stripped); sets the view to the route pattern on each navigation;
  - `reportError(error)` and `reportApiError({route, status})`, no-ops until Faro has started. The last one pushes the event `api_error` with the route template and the status, or `network` for a status.
- `__root.tsx` starts Faro once after the first render, and its `errorComponent` calls `reportError`. `client.ts`'s `errors` middleware calls `reportApiError` on a 5xx (`onResponse`) and on a network failure (`onError`).
- Terraform: `grafana_frontend_o11y_app.mieru` (name `mieru-web`, `allowed_origins` `https://${var.domain}` and `https://localhost`, settings `geolocation.enabled = "0"`) through `provider "grafana" { alias = "cloud" }`, with `data "grafana_cloud_stack"` from `var.stack_name`; `output "faro_collector_url"`. Store secret `GRAFANA_CLOUD_ACCESS_POLICY_TOKEN` in `/grafana`, which the provider reads from the environment.
- Rule group `Web` in the Mieru folder, on the Loki data Faro writes: more than 5 exceptions in 15 min; LCP p75 > 2000 ms, INP p75 > 100 ms, CLS p75 > 0.05, each over 1 h, pending 30 min, no data = OK.
- CSP `connect-src 'self' https://<collector host>`: the host of the app's `collector_endpoint`, the EU collector's, which the build confirms from Grafana's docs and the first apply.
- `pnpm --dir apps/web lighthouse`: the Playwright project `lighthouse-setup` (`e2e/lighthouse.setup.ts`: a new user, a site seeded with 400 events over 20 days, its cookie and id written to `.lighthouseci/stand.json`), then `lhci autorun` with `lighthouserc.cjs`: desktop preset, 3 runs, URLs `/login`, `/register`, `/sites`, `/sites/new`, `/sites/<id>`, the cookie sent through `extraHeaders` to the last three; assertions LCP ≤ 2000 ms, CLS ≤ 0.05, Total Blocking Time ≤ 200 ms (the lab's stand-in for INP); FCP reported; the report in `.lighthouseci/`.

## Acceptance criteria
1. Faro starts on `https://mieru.example`, and not on `http://localhost:3000`, `https://localhost` or a `file:` page, unless `localStorage.mieru_faro` is `"on"`. (auto: `pnpm --dir apps/web exec vitest run src/lib/faro.test.ts -t starts`)
2. Faro gets no user meta, no console capture, non-persistent sessions, and a `beforeSend` that strips every query string from the URLs it sends. (auto: `pnpm --dir apps/web exec vitest run src/lib/faro.test.ts -t privacy`)
3. A route error, an API 5xx and a network failure each push one item: the error, or `api_error` with the route template and the status; a failed Faro import throws nothing and the app renders. (auto: `pnpm --dir apps/web exec vitest run src/lib/faro.test.ts src/api/client.test.ts -t faro`)
4. Faro is not first-load JS: the size budgets hold, and the numbers in `docs/frontend.md` section 2 are updated. (auto: `pnpm --dir apps/web build && pnpm --dir apps/web size`)
5. Lighthouse on the five pages meets LCP ≤ 2000 ms, CLS ≤ 0.05 and TBT ≤ 200 ms; CI's web job runs it after the journeys and uploads the report. (auto: `pnpm --dir apps/web lighthouse`, with `docker compose up -d` and the api running)
6. The Grafana Terraform holds the Frontend Observability app and the `Web` rules, and is formatted and valid. (auto: `ops/grafana/tf.sh check`)
7. The store knows `GRAFANA_CLOUD_ACCESS_POLICY_TOKEN` in `/grafana`. (auto: `bash ops/secrets.test.sh`)
8. The Caddyfile with the new CSP validates. (auto: `docker run --rm -v "$PWD/ops/caddy:/etc/caddy:ro" caddy:2.11.9-alpine caddy validate --config /etc/caddy/Caddyfile`)
9. On the rehearsal, with `mieru_faro` on and the collector URL of the applied app, the Frontend Observability app shows the session's page loads with their vitals, and an error thrown from the console. (human: the lab's steps, after the app exists)

## Slices
1. **Faro in the web app:** `faro.ts`, its start in the root route, the error boundary and the client middleware. Criteria 1-4. Files: the `apps/web/src` files, `package.json`, the lockfile, `frontend.md` sections 2, 3 and 11, `conventions.md` 7.6, decision 87. About 250 lines.
2. **Grafana and the store:** the app, the cloud provider, the rules, the secret, the CSP. Criteria 6-8. Files: `ops/grafana/*`, `ops/secrets.sh`, its test, the Caddyfile, `ops/README.md` section 18, `observability.md`. About 200 lines.
3. **Lighthouse CI:** the setup project, the config, the CI step. Criterion 5. Files: `e2e/lighthouse.setup.ts`, `lighthouserc.cjs`, `playwright.config.ts`, `package.json`, the lockfile, `ci.yml`, `frontend.md` sections 2 and 10. About 200 lines.

## Tests to write
- **Slice 1:** `apps/web/src/lib/faro.test.ts`: `starts` and `privacy` cases with `@grafana/faro-web-sdk` mocked at its module; `faro` cases for the error boundary and a failed import. `apps/web/src/api/client.test.ts`: `faro` cases for a 5xx and a network failure, the api mocked by MSW.
- **Slice 2:** `ops/secrets.test.sh`: the new name in `/grafana`'s list. The Terraform and the Caddyfile are proven by their check commands.
- **Slice 3:** none beyond the command: `pnpm --dir apps/web lighthouse` is the test.

## Proof of done
- `ops/grafana/tf.sh check` and `bash ops/secrets.test.sh` exit 0.
- The Caddy validate command of criterion 8 exits 0.
- `pnpm --dir apps/web lighthouse` exits 0, with the stack up.

## Notes
Written at gate 1, 2026-12-20, for the build.
- **Gate history.** The first draft put custom `/api/v1/vitals` and `/api/v1/client-errors` endpoints in the api; the developer refused any backend work and chose standard tools: Faro for RUM and errors, Lighthouse CI for the synthetic side, on every PR.
- **Versions.** Web: React 19.3, TanStack Router 1.171, openapi-fetch 0.17, Vite 8.4, Vitest 5.1, Playwright 1.65, MSW 3. Grafana provider `~> 5.3`, Terraform `~> 1.17.0`; the default provider reads every `GRAFANA_*` from the environment (`tf.sh` passes `GRAFANA_*`, `AWS_*`, `TF_VAR_*` by name). Caddy `2.11.9-alpine`.
- **Sizes at T23:** `/login` 141.3 of 150 KB, `/sites/$siteId` 203.1 of 250 KB. `scripts/size.mjs` counts the entry chunk, the route's lazy chunks and their static imports, so Faro must be reachable only through a dynamic `import()`.
- **Faro.** `getWebInstrumentations` adds UserAction, Errors, WebVitals, Session, View, Navigation, Frustration, Performance and CSP instrumentations; `captureConsole: false` drops the console one. `webVitalsInstrumentation.trackAttributionSources` stays off (it sends URLs). Context7 id `/grafana/faro-web-sdk`. Check the lazy chunk's gzipped size and say it in `frontend.md` section 2.
- **Terraform.** `grafana_frontend_o11y_app` needs `provider = grafana.cloud`, `stack_id` from `data "grafana_cloud_stack"` (slug `var.stack_name`), and `allowed_origins`, `extra_log_attributes`, `settings` (all required; `extra_log_attributes = {}` is fine); read-only `collector_endpoint`. Context7 id `/grafana/terraform-provider-grafana`. `grafana.yml` loads the whole `/grafana` folder, so it needs no change; `ops/secrets.sh` `GRAFANA_NAMES` and `ops/secrets.test.sh` line 28 do.
- **Risks.** Confirm that Frontend Observability is in the free tier and which EU collector host the stack gets; confirm the Loki labels and fields Faro writes (`kind=measurement|exception`, the app name) before writing the rules' LogQL; leave a rule out with a note rather than guess its query. The first apply (after the merge) prints the collector URL; until it's in `faro.ts`, `FARO_COLLECTOR_URL` is empty and `startFaro` does nothing.
- **Lighthouse.** The GitHub runner has Chrome; `lhci` finds it. `/login` and `/register` get no cookie (a session there may redirect). The web job already runs the api, Postgres, Redis and ClickHouse for the journeys; run `pnpm lighthouse` after `pnpm test:e2e` while they're up, or start them as `playwright.config.ts`'s `webServer` does.
- **The stand (qa).** Faro can't reach Grafana Cloud from the stand: prove the start rules, the lazy chunk in the build, the pushed items (a stubbed collector, e.g. a local server on the URL the test sets) and the Lighthouse run. Criterion 9 is the developer's, after the apply.

**Build progress**

## Review
