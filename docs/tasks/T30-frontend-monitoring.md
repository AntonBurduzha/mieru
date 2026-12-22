---
id: T30
title: Frontend monitoring and web vitals
status: done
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
  - Nothing identifies a dashboard user: no user meta, no email or user id, sessions not persistent, geolocation off in the app, no console capture, no session replay, no tracing package. URLs lose their query string in `beforeSend`, and a site id in any URL becomes its template (`/sites/$siteId`, `/api/v1/sites/{site_id}`); `beforeSend` drops the raw `meta.browser.userAgent` and keeps Faro's parsed browser fields; the view name is the route pattern (`/sites/$siteId`), never a real id.
  - Faro is for the dashboard only; the tracker and ingest never load it, so visitors of tracked sites stay unseen by any third party (conventions 7.6, guarantee 5).
  - A failed or blocked Faro load or send never breaks or slows the app and is never shown.
  - Lighthouse runs only in its own command, never inside `pnpm test:e2e`.
  - Never delete, skip or weaken a test.

## Scope
- **In:** Faro in the web app, with the route error boundary and the API client's failures pushed to it; the Frontend Observability app, the new store secret and the `Web` alert rules in Terraform; the CSP; Lighthouse CI in the web job; the docs.
- **Out:** source maps and their upload; traces from the browser to the api; session replay; vitals on the tracker. The app's first apply runs after the merge in `grafana.yml` (decision 86), and the collector URL it prints goes into `faro.ts` in a follow-up commit (Open questions).
- **Files allowed to change:**
  - `apps/web/package.json`, `apps/web/pnpm-lock.yaml`, `apps/web/src/lib/faro.ts`, `apps/web/src/lib/faro-start.ts`, `apps/web/src/lib/faro.test.ts`, `apps/web/index.html`, `apps/web/src/routes/__root.tsx`, `apps/web/src/api/client.ts`, `apps/web/src/api/client.test.ts`, `apps/web/src/test/setup.ts`
  - `apps/web/lighthouserc.mjs`, `apps/web/e2e/lighthouse.setup.ts`, `apps/web/playwright.config.ts`, `apps/web/Dockerfile`, `.github/workflows/ci.yml`, `.gitignore`
  - `ops/grafana/frontend.tf`, `ops/grafana/alerting.tf`, `ops/grafana/versions.tf`, `ops/grafana/variables.tf`, `ops/secrets.sh`, `ops/secrets.test.sh`, `ops/caddy/Caddyfile`
  - `docs/frontend.md`, `docs/architecture/observability.md`, `docs/architecture/decisions.md`, `docs/architecture/decisions/frontend.md`, `docs/conventions.md`, `ops/README.md`

## Interfaces
- `apps/web/src/lib/faro.ts`:
  - `shouldStart(location, storage): boolean`;
  - `startFaro(router)`: imports `@grafana/faro-web-sdk` and calls `initializeFaro` with `url: FARO_COLLECTOR_URL`, `app: {name: 'mieru-web', version: <build commit or 'dev'>, environment: location.hostname}`, `getWebInstrumentations({captureConsole: false})`, `sessionTracking: {persistent: false}` and `beforeSend` (query strings stripped); sets the view to the route pattern on each navigation;
  - `reportError(error)` and `reportApiError({route, status})`, no-ops until Faro has started. The last one pushes the event `api_error` with the route template and the status, or `network` for a status.
- `__root.tsx` starts Faro once after the first render, and its `errorComponent` calls `reportError`. `client.ts`'s `errors` middleware calls `reportApiError` on a 5xx (`onResponse`) and on a network failure (`onError`).
- Terraform: `grafana_frontend_o11y_app.mieru` (name `mieru-web`, `allowed_origins` `https://${var.domain}` and `https://localhost`, settings `geolocation.enabled = "0"`) through `provider "grafana" { alias = "cloud" }`, with `data "grafana_cloud_stack"` from `var.stack_name`; `output "faro_collector_url"`. Store secret `GRAFANA_CLOUD_ACCESS_POLICY_TOKEN` in `/grafana`, which the provider reads from the environment.
- Rule group `Web` in the Mieru folder, on the Loki data Faro writes: more than 5 exceptions in 15 min; LCP p75 > 2000 ms, INP p75 > 100 ms, CLS p75 > 0.05, each over 24 h with at least 20 measurements, pending 30 min, no data = OK; a watchdog, no measurement from the app in 7 days, no data = Alerting.
- CSP `connect-src 'self' https://<collector host>`: the host of the app's `collector_endpoint`, the EU collector's, which the build confirms from Grafana's docs and the first apply.
- `pnpm --dir apps/web lighthouse`: the Playwright project `lighthouse-setup` (`e2e/lighthouse.setup.ts`: a new user, a site seeded with 400 events over 20 days, its cookie and id written to `.lighthouseci/stand.json`), then `lhci autorun` with `lighthouserc.mjs`: desktop preset, 3 runs, URLs `/login`, `/register`, `/sites`, `/sites/new`, `/sites/<id>`, the cookie sent through `extraHeaders` to the last three; assertions LCP ≤ 2000 ms, CLS ≤ 0.05, Total Blocking Time ≤ 200 ms (the lab's stand-in for INP); FCP reported; the report in `.lighthouseci/`.

## Acceptance criteria
1. Faro starts on `https://mieru.example`, and not on `http://localhost:3000`, `https://localhost` or a `file:` page, unless `localStorage.mieru_faro` is `"on"`. (auto: `pnpm --dir apps/web exec vitest run src/lib/faro.test.ts -t starts`)
2. Faro gets no user meta, no console capture, non-persistent sessions, and a `beforeSend` that strips every query string and every site id from the URLs it sends, and drops the raw user agent. (auto: `pnpm --dir apps/web exec vitest run src/lib/faro.test.ts -t privacy`)
3. A route error, an API 5xx and a network failure each push one item: the error, or `api_error` with the route template and the status; a failed Faro import throws nothing and the app renders. (auto: `pnpm --dir apps/web exec vitest run src/lib/faro.test.ts src/api/client.test.ts -t faro`)
4. Faro is not first-load JS: the size budgets hold, and the numbers in `docs/frontend.md` section 2 are updated. (auto: `pnpm --dir apps/web build && pnpm --dir apps/web size`)
5. Lighthouse on the five pages meets LCP ≤ 2000 ms, CLS ≤ 0.05 and TBT ≤ 200 ms; CI's web job runs it after the journeys and uploads the report. (auto: `pnpm --dir apps/web lighthouse`, with `docker compose up -d` and the api running)
6. The Grafana Terraform holds the Frontend Observability app and the `Web` rules, and is formatted and valid. (auto: `ops/grafana/tf.sh check`)
7. The store knows `GRAFANA_CLOUD_ACCESS_POLICY_TOKEN` in `/grafana`. (auto: `bash ops/secrets.test.sh`)
8. The Caddyfile with the new CSP validates. (auto: `docker run --rm -e ACME_EMAIL=ops@example.com -e MIERU_DOMAIN=mieru.example -v "$PWD/ops/caddy:/etc/caddy:ro" caddy:2.11.9-alpine caddy validate --config /etc/caddy/Caddyfile`)
9. On the rehearsal, with `mieru_faro` on and the collector URL of the applied app, the Frontend Observability app shows the session's page loads with their vitals, and an error thrown from the console. (human: the lab's steps, after the app exists)

## Slices
1. **Faro in the web app:** `faro.ts`, its start in the root route, the error boundary and the client middleware. Criteria 1-4. Files: the `apps/web/src` files, `package.json`, the lockfile, `frontend.md` sections 2, 3 and 11, `conventions.md` 7.6, decision 87. About 250 lines.
2. **Grafana and the store:** the app, the cloud provider, the rules, the secret, the CSP. Criteria 6-8. Files: `ops/grafana/*`, `ops/secrets.sh`, its test, the Caddyfile, `ops/README.md` section 18, `observability.md`. About 200 lines.
3. **Lighthouse CI:** the setup project, the config, the CI step. Criterion 5. Files: `e2e/lighthouse.setup.ts`, `lighthouserc.mjs`, `playwright.config.ts`, `package.json`, the lockfile, `ci.yml`, `frontend.md` sections 2 and 10; and the app version: `ARG GIT_SHA` / `ENV VITE_GIT_SHA=$GIT_SHA` in `apps/web/Dockerfile`, the `GIT_SHA` build-arg in `ci.yml`'s web image build. About 200 lines.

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
- Slice 1 tests: `src/lib/faro.test.ts` (19: `starts`, `privacy`, `faro`), `src/api/client.test.ts` (+3 `faro`); fail on the missing `@/lib/faro`, and on assertions against a no-op stand-in. Test-writer's contract: `startFaro(router, collectorUrl = FARO_COLLECTOR_URL): Promise<void>` (the second argument is the test seam; empty URL starts nothing); SDK used only through `initializeFaro`, `getWebInstrumentations`, `faro.api.{pushError,pushEvent,setView}`; `pushEvent('api_error', {route, status: '502' | 'network'})`; 4xx pushes nothing, no double report from `onResponse` then `onError`; view `/sites/$siteId` without TanStack's trailing slash.
- Slice 1 code: `lib/faro.ts` (new, 137), `__root.tsx` +38 -2 (`RootError`, a WeakSet against StrictMode double reports; start through `requestIdleCallback`, 5 s timeout, or a 2 s `setTimeout`), `client.ts` +7 -1, `@grafana/faro-web-sdk` 2.18.0 pinned, docs (frontend.md 2, 3, 11; conventions 7.6; decision 87). `check.sh web` green (320 tests). Sizes: `/login` 142.0/150 KB, `/sites/$siteId` 203.8/250 KB; the lazy Faro chunk `assets/esm-*.js` 40.7 KB gzipped, a dynamic import of the entry only. `FARO_COLLECTOR_URL = ''`; `startFaro` checks `shouldStart` itself, runs once per page, no import retry; `trackGeolocation: false`. App version from `import.meta.env.VITE_GIT_SHA`, `'dev'` when unset. Slice 2: frontend.md section 3 shows `connect-src 'self' https://<Faro collector host>`, to fill in with the real host.
- Developer, 2026-12-20: `apps/web/Dockerfile` allowed, so production reports the build commit instead of `dev` (wired in slice 3).
- Slice 2 tests: `ops/secrets.test.sh` line 28 gains the name, plus `test_check_wants_every_grafana_name` (19 checks); 1 fails on `secrets.sh`'s missing name. Terraform and Caddyfile: their check commands.
- Slice 2 code: `ops/grafana/frontend.tf` (new, 32: provider `grafana.cloud`, `data "grafana_cloud_stack"`, the app, `output "faro_collector_url"`), `alerting.tf` +100 (Loki data source `grafanacloud-<stack>-logs`, `web_rules`, group `Web`), `secrets.sh` +2 -1, Caddyfile +2 -1, README 18-19 +20 -6, observability.md +10 -1, frontend.md 3. `tf.sh check`, `secrets.test.sh` (19), Caddy validate, `check.sh` green. One store secret: provider 5.3.0 sends `cloud_access_policy_token` to the Frontend O11y API when its own token is unset (scopes in README step 5). Free tier: 50k sessions/month. Rules: `{kind="measurement",app_id=<app id>} | logfmt | unwrap lcp|inp|cls`, p75 over 1h; exceptions match `kind=~"exception|error"` (docs say `error`, Alloy writes `exception`); no environment filter, so a rehearsal session with `mieru_faro` on counts. Unconfirmed until the first apply: the collector host `faro-collector-prod-eu-west-8.aws-eu-west-3-0.grafana.net` (inferred from the stack's region; in the CSP and frontend.md 3; README 18's "The collector URL" step replaces it if the output differs) and the Loki data source name.
- Criterion 8's command fixed in the spec: it adds `-e ACME_EMAIL -e MIERU_DOMAIN`, which the Caddyfile needs (it failed on HEAD without them).
- Slice 3 tests: none, as the spec says: `pnpm --dir apps/web lighthouse` is the test.
- Slice 3 code: `e2e/lighthouse.setup.ts` (new, 36), the config (new, 54), `playwright.config.ts` +36 -19 (project `lighthouse-setup` only when `LIGHTHOUSE=1`, preview server only), `@lhci/cli` 0.18.0 exact, Dockerfile +4 (`GIT_SHA` → `VITE_GIT_SHA`), ci.yml +22 -1 (api in the background, `/health` wait, artifact `lighthouse-report`, web job timeout 20 min, `GIT_SHA` in `image` and `publish`), frontend.md 2, 10, 11. `lhci collect` runs twice (the cookie only on the app pages, `--additive`), `upload` before `assert`. Lighthouse exit 0: LCP 245-254 ms, TBT 0, CLS ≤ 0.010 on all five pages; `test:e2e` 10 passed. CI's Chrome not yet tried. Lint was red on the `.cjs` config.
- Developer, 2026-12-20: the config becomes `apps/web/lighthouserc.mjs` (ESM, passes today's ESLint config); `.lighthouseci/` goes in the root `.gitignore` (allowed), in place of a self-written `.lighthouseci/.gitignore`.
- Slice 3 follow-up: `lighthouserc.mjs` (55) replaces the `.cjs`, found by lhci without `--config`; root `.gitignore` +2. `check.sh web` green, Lighthouse exit 0 (LCP 245-250 ms, TBT 0, CLS ≤ 0.010).
- Full checks (`check.sh --full`): web 5 ok (320 tests, sizes 142.0/150 and 203.8/250 KB, journeys 10 passed). QA started, notes in `docs/learn/T30-qa.md`.
- QA 1: criteria 1-8 proven (Lighthouse exit 0, LCP 246-250 ms; esm chunk 41.1 KB gz, dynamic import only). Bugs: (1) site ids leave in `meta.page.url`, resource names and stack frames; (2) a route error on a page load is never reported (the start sits in `Root`'s effect, and the root `errorComponent` renders in its place); (3) a failed Faro import fires `vite:preloadError`, so `useReloadOnMissingChunk` reloads the page. Also: the raw user agent goes out in `meta.browser.userAgent`. Each `pnpm lighthouse` run leaves a user and a site in the local `mieru` (cleanup SQL in the QA notes). Criterion 9 needs the rehearsal's Caddy reloaded and its web image rebuilt.
- Developer, 2026-12-20: site ids templated in every URL Faro sends; the raw user agent dropped (parsed browser fields kept). Rule and criterion 2 updated.
- QA fixes (builder): `beforeSend` (now `scrub`) templates site ids and drops `meta.browser.userAgent`; `RootError` starts Faro the same idle way (once per page, shared promise) and reports when the start resolves (start early rather than hold errors, which the "dropped, not queued" test forbids); `faro.ts` stops `vite:preloadError` in the capture phase only while its import is in flight (route chunks keep their reload; limit: a route chunk failing in that same instant waits for the next load). `setup.ts` deletes `self.__TSR_ROUTER__` before each test (the router plugin's HMR code leaked routers across `vi.resetModules`; "a route error pushes one item" had passed only through it). Sizes 142.2/150, 204.0/250 KB; chunk 40.7 KB gz.
- Developer, 2026-12-20: approved swapping the two expected strings in the slice 1 test "privacy: beforeSend strips the query string…" (faro.test.ts:208-209) to the templated URLs; the query-string checks stay.
- QA 2: bugs 1 and 2 fixed on the stand (0 site ids in 17 POSTs, no `userAgent`; a page-load route error pushes 1 exception at view `/sites/$siteId`). Bug 3 open: on `window`, Chrome runs listeners in the order added, so the capture listener comes after the root's reload listener (jsdom follows spec order, so the unit test passed). Edge, not a bug: a full page load aborts the previous page's `/api` calls, each pushing `api_error` `network`. Builder sent to make the reload hook ignore Faro's preload error, independent of listener order.
- Bug 3 fix 2: capture listener removed; `faro.ts` exports `isLoadingFaro()` (true only while the SDK import is in flight), and `useReloadOnMissingChunk` returns early on it (the event's payload can't name the chunk: Safari's message has no URL). Test helper `inChromeListenerOrder()` failed on the old code. `check.sh web` green (325), sizes 142.2/150, 204.0/250 KB.
- QA 3: Bug 3 fixed in real Chrome 159 and Chromium (blocked Faro chunk: one document request per load, no aborted `/api` call, flag stays null; a blocked route chunk still reloads). No open bugs. Review started.
- Review 1: 0 must-fix, 4 should-fix, 5 nits. Should-fix 4 (Build-progress lines pasted into "Tests to write") fixed by the orchestrator. Should-fix 1 (design): `VITE_GIT_SHA` in the entry chunk changes every chunk's hash per deploy; should-fix 2: confirm the rules' `app_id` label after the first session (README step); should-fix 3: aborted fetches on reload/leave reported as `network`.
- Developer, 2026-12-20: `apps/web/src/lib/faro-start.ts` allowed, loaded only through `import()`: the SDK import, the config and the version, so only that chunk changes per commit.
- Review fixes: `faro-start.ts` (new, 90: SDK import, config, version, `scrub`, view tracking behind `initFaro(router, url)`), `faro.ts` 135 lines (lazy `faro-start`, `isLoadingFaro()` over the whole load, a `leaving` flag on `beforeunload`/`pagehide`, cleared on `pageshow`, so `reportApiError` skips `network` on the way out), client.test.ts +3 `faro` tests, README 18 "The rules' label (T30)" step. 328 tests, sizes 141.8/150, 203.6/250 KB, lazy chunk `faro-start-*.js` 41.6 KB gz. Finding 1 still open: the entry imports the lazy chunk by its hashed name, so any version in JS changes the entry and 20 chunks.
- Developer, 2026-12-20: `apps/web/index.html` allowed: `<meta name="mieru-version" content="%VITE_GIT_SHA%" />`, read by `faro-start.ts` at runtime.
- Finding 1 fixed: the meta tag in `index.html` (+3), `buildVersion()` reads it (`dev` when missing, empty or `%…`; 4 tests under `starts`). Builds with `VITE_GIT_SHA=aaa111` and `bbb222`: only `index.html` line 10 differs, 23 assets and the manifest byte-identical; `docker build --build-arg GIT_SHA=ccc333` puts it in `index.html` and its `.gz`. 332 tests, sizes 141.8/150, 203.6/250 KB. A local build without the variable prints Vite's "%VITE_GIT_SHA% is not defined" warning. Reviewer 2 and QA 4 started.
- Review 2: 0 must-fix, 0 should-fix, 3 nits (the `leaving` flag cleared only by `pageshow`; `docs/reference/layout.md` stale, outside the list; Vite's placeholder warning on every build without `VITE_GIT_SHA`).
- QA 4: no new bugs. Chunk `faro-start-*.js` 41.6 KB gz, dynamic only; version from the meta (`dev` without it); 3 builds and 2 images differ only in `index.html` and its `.gz`; payloads clean (0 site ids, no UA, no query); reload/leave aborts 6 stats calls with 0 `api_error`, blocked calls on a live page still report; page-load route error 1 exception; blocked Faro chunk no reload; Lighthouse exit 0 (LCP 245-250 ms). Verifier next.
- Verifier 1: NEED_HUMAN, criteria 1-8 pass (Lighthouse LCP 245-269 ms, TBT 0, CLS ≤ 0.010; 332 tests; scope and test integrity clean); only criterion 9 open, the developer's after the first apply. Lab next.
- Run 2, 2026-12-21, developer's request "apply review 13-15" (builder): watchdog "Web no Faro measurement" (7 d, not 24 h: a quiet day is normal on the dashboard; no data = Alerting, fires from the first apply until the collector URL is in `faro.ts` and a session arrives); vitals rules over 24 h, condition a math expression `$A > threshold && $B >= 20` (`local.web_min_sample`); `ignoreErrors` with Faro's five browser-noise patterns; tests `faro: ignores the browser noise…` (failed first) and `privacy: Faro looks up no geolocation` (nit 9). `tf.sh check` 0, `check.sh web` green (334 tests). Files: `faro-start.ts`, `faro.test.ts`, `alerting.tf`, README 18, observability.md, frontend.md 11.

## Review

**Reviewer 1, 2026-12-20:** 0 must-fix, 4 should-fix, 5 nits.
1. [should-fix, fixed] `apps/web/src/lib/faro.ts`: `VITE_GIT_SHA` baked into the entry chunk changed every chunk's hash per deploy. Now the version is a `mieru-version` meta in `index.html` read at runtime, and the SDK start sits in the lazy `faro-start.ts`; builds differ only in `index.html`.
2. [should-fix, fixed] `ops/grafana/alerting.tf`: the `Web` rules assume the app's `id` is the `app_id` Loki label. README section 18 gains "The rules' label (T30)" check after the first session.
3. [should-fix, fixed] `apps/web/src/api/client.ts`: fetches aborted by a reload or leave were reported as `network`. A `leaving` flag (`beforeunload`/`pagehide`, cleared on `pageshow`) skips them.
4. [should-fix, fixed] this spec: Build-progress lines pasted into "Tests to write"; removed.
5. [nit, left] `apps/web/src/lib/faro.ts`: a thrown non-`Error` is wrapped anew on each call, so `RootError` may push it twice.
6. [nit, left] `apps/web/src/lib/faro.ts`: a relative URL inside a longer string keeps its query (the site id is still templated).
7. [nit, left] `apps/web/src/api/client.ts`: the "onResponse threw it" comment is wrong for openapi-fetch 0.17.
8. [nit, left] `.github/workflows/ci.yml`, `apps/web/lighthouserc.mjs`: the `lighthouse-report` artifact holds the CI test user's cookie (ephemeral database).
9. [nit, left] this spec, Interfaces: still says `lhci autorun` (the build runs `collect` twice, `upload`, `assert`); no test asserts `trackGeolocation: false`.

**Reviewer 2, 2026-12-20 (after the design fix):** 0 must-fix, 0 should-fix, 3 nits.
10. [nit, left] `apps/web/src/lib/faro.ts`: `leaving` is cleared only by `pageshow`; a `beforeunload` where the page stays (Stop, a 204 or `mailto:` link) silences `network` reports for the tab.
11. [nit, left] `docs/reference/layout.md` (outside the list): doesn't list `faro.ts`, `faro-start.ts`, `lighthouse.setup.ts`, `lighthouserc.mjs`, the lighthouse mode of `playwright.config.ts` or the Frontend Observability app.
12. [nit, left] `apps/web/index.html`: every build without `VITE_GIT_SHA` prints Vite's placeholder warning.

**QA, 2026-12-20:** 3 bugs, all fixed with a failing test first: site ids and the raw user agent left in payloads; a page-load route error was never reported; a failed Faro import reloaded the page (the first fix failed in Chrome's listener order, the second uses `isLoadingFaro()`).

**Review 3 (developer's senior-level check), 2026-12-20:** 0 must-fix, 3 should-fix, for run 2. Lighthouse stays as it is: a default quality check on every PR, not a regression catcher.
13. [should-fix, fixed] `ops/grafana/alerting.tf`: the `Web` rules' labels (`app_id`, `kind`, the logfmt keys `lcp`/`inp`/`cls`) are unconfirmed, and with `no_data_state = "OK"` a wrong one never fires. Add a watchdog rule in the group: no `kind="measurement"` line from the app in 24 h, `no_data_state = "Alerting"`.
14. [should-fix, fixed] `apps/web/src/lib/faro-start.ts`: no `ignoreErrors`, so browser noise feeds the "Web exceptions" rule. Add the patterns Faro's docs recommend: `/^ResizeObserver loop limit exceeded$/`, `/^ResizeObserver loop completed with undelivered notifications$/`, `/^Script error\.$/`, `/chrome-extension:\/\//`, `/moz-extension:\/\//`; a test under `privacy` or `starts` asserts them.
15. [should-fix, fixed] `ops/grafana/alerting.tf`: p75 over 1 h on the dashboard's few sessions fires on one slow session. Each vitals rule also needs a minimum sample (`and on() count_over_time(...) > N`, N about 20) over a 24 h window; the pending time and the thresholds stay.

**Verifier, 2026-12-20: NEED_HUMAN.** 1 pass (exit 0) · 2 pass · 3 pass · 4 pass (141.8/150, 203.6/250 KB) · 5 pass (LCP 245-269 ms, TBT 0, CLS ≤ 0.010) · 6 pass · 7 pass · 8 pass · 9 human: after the first apply · `check.sh` 332 tests · Scope clean · Test integrity clean.

**Verifier, 2026-12-22 (run 2): DONE.** 1-8 pass (exit 0; 334 tests; Lighthouse LCP 245-256 ms, TBT 0, CLS ≤ 0.01; 141.8/150, 203.6/250 KB) · 9 human: after the first apply, as Scope says · Scope clean for the task (diff-check also lists the two docs commits made on the branch before the spec) · Test integrity clean.

**Done, 2026-12-22:** run 2 applied Review 3 (findings 13-15) at the developer's request; criterion 9 is checked after the merge (`grafana.yml`'s apply, the collector URL in `faro.ts`, the lab's steps on the rehearsal). Final verdict DONE.
