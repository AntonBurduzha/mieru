---
id: T34
title: Feature-Sliced web app, simplified, with the tracker
status: build
features: []
depends: [T33]
branch: t34-fsd-web-dedupe
---

# T34 Feature-Sliced web app, simplified, with the tracker

## Goal
The web app follows Feature-Sliced Design 2.1 (pages first), checked by Steiger on every lint. Dead code is gone, the form, dashboard and test helpers are said once, and `diff-check.sh` follows moved files and watches `*.test.sh`. What users see, the URLs, the API calls and the size budgets stay exactly as they are, and no test is lost. Ops gets the same pass in T35.

## Context pack
- **Docs:** `docs/frontend.md` sections 2 (budgets), 4 (routes), 6 (data layer), 8 (components: the layout list this task rewrites), 10 (testing) and 11 (Faro paths); `docs/conventions.md` section 4, "TypeScript and React" (the import rule this task replaces), and 6.8 (tests written by agents); `docs/reference/layout.md`, the `apps/web` block; `docs/architecture/decisions/frontend.md`, the row format for decision 88.
- **FSD:** feature-sliced.design (Context7 `/feature-sliced/documentation`): "Layers", "Public API" and "Migration from v2.0 to v2.1" (pages first). Steiger: the `steiger` and `@feature-sliced/steiger-plugin` READMEs, through Context7.
- **Code to follow:** `apps/web/src/features/sites/index.ts` (a slice's public API); `apps/web/e2e/stand.ts:57` `logInNewUser` (the helper `focus.spec.ts` copies); `apps/web/src/test/dashboard.ts` (where shared Vitest helpers live); `apps/web/src/features/auth/formErrors.ts` `showApiError` (its fallback already does what `LoginForm`'s last two branches do); `scripts/diff-check.sh:35` and `:116-130` (the test pattern and the integrity scan).
- **Rules for this task:**
  - Layers, top to bottom: `app`, `pages`, `features`, `entities`, `shared`. No `widgets`, no `processes`. A slice imports only from layers strictly below it, and another slice only through its `index.ts`. `app` and `shared` have segments, not slices; their segments import each other freely.
  - Pages first: code stays in its page until a second page or `app` needs it. Steiger's `insignificant-slice` must not fire.
  - Route files stay in TanStack Router's naming, under `src/app/routes/`. A route file holds the route's options (`beforeLoad`, `loader`, `validateSearch`, `head`) and renders one component from a page's `index.ts`.
  - `src/shared/ui/` holds the shadcn files unchanged except for their import paths; `components.json` points the shadcn CLI there. Their unused exports stay (frontend.md section 8).
  - `src/test/` (Vitest helpers) stays outside the layers; Steiger ignores it.
  - Moves go through `git mv`, so git and `diff-check.sh` see renames, not deletions.
  - Behaviour, URLs, query keys, API calls, the visible text and the size budgets don't change. The route chunk keys in `scripts/size.mjs` follow the move; the limits don't.
  - Never delete, skip or weaken a test. A test file moves with its code; a helper that two files copy moves into `src/test/` or `e2e/stand.ts` with its assertions.
  - Shell scripts stay bash 3.2-safe (macOS) as well as Linux.

## Scope
- **In:**
  - `diff-check.sh` follows renames and watches `*.test.sh`.
  - The FSD move, Steiger in `lint`, and the dead code knip finds deleted.
  - The form, dashboard and labels helpers said once.
  - The shared e2e and Vitest helpers.
  - The tracker's `PAGE` in `test/helpers.js`, and `@playwright/test` 1.65.2 in the tracker as in the web app.
  - Decision 88, and the docs that name web paths.
- **Out:**
  - Ops, CI's image checks and the Grafana Terraform go to T35.
  - Kept on purpose: `siteVisitorsQuery` stays (`aggregateQuery` per row costs the server more); the tracker's `p.js` and build; `afterPopstate` in `spa.spec.js` (the history-back test waits for a third page view, not for the popstate event); the e2e denial and theme loops.
- **Files allowed to change:**
  - `apps/web/src/` (everything under it: moves, edits, `card.tsx` deleted), `apps/web/e2e/`
  - `apps/web/index.html`, `vite.config.ts`, `components.json`, `package.json`, `pnpm-lock.yaml`, `eslint.config.js`, `.prettierignore`, `steiger.config.ts` (new), `knip.json` (new), `scripts/size.mjs`
  - `apps/tracker/test/`, `apps/tracker/package.json`, `apps/tracker/pnpm-lock.yaml`
  - `scripts/diff-check.sh`, `scripts/diff-check.test.sh` (new)
  - `.github/workflows/ci.yml` (only the `schema.d.ts` path of the web job)
  - `CLAUDE.md` (the `api:types` line), `ops/README.md` (the `faro.ts` path)
  - `docs/frontend.md`, `docs/conventions.md`, `docs/reference/layout.md`, `docs/architecture/decisions.md`, `docs/architecture/decisions/frontend.md`

## Interfaces
The layout after slice 2 (`src/`), each slice with an `index.ts`:
- `app/`: `main.tsx`, `router.tsx`, `styles.css`, `routeTree.gen.ts`, `routes/` (every route file), `layout/` (`AppShell`, `AccountMenu`, `AuthLayout`, `Toaster`, `ErrorState`)
- `pages/login` (`LoginForm`, `redirect.ts`, `useLogin`), `pages/register` (`RegisterForm`, `useRegister`), `pages/verify-email` (`VerifyEmail`, `useVerifyEmail`)
- `pages/sites` (`SitesList`, `siteVisitorsQuery`, `homeRedirect.test.ts`), `pages/new-site` (`AddSiteForm`, `useCreateSite`), `pages/settings` (the settings route's component), `pages/site` (all of `features/dashboard`, `InstallCheck`, `verifyQuery`, `VERIFY_*`, and the `$siteId` route's component as `SitePage`)
- `features/logout` (`useLogout`), `features/theme` (`ThemeToggle`, `useTheme`)
- `entities/session` (`meQuery`, `Me`, `UnverifiedBanner`), `entities/site` (`Site`, `siteQuery`, `sitesQuery`)
- `shared/ui` (shadcn files, `FormField`, `NotFound`), `shared/api` (`client`, `errors`, `result`, `schema.d.ts`), `shared/lib` (`cn`, `format`, `formErrors`, `queryClient`, `useDocumentTitle`, `useFocusHeadingOnNavigation`, `faro`, `faro-start`)

Other names:
- `apps/web/package.json`: `"lint": "eslint . --max-warnings 0 && steiger ./src"`. Exact pins: `steiger` 0.11.0 and `@feature-sliced/steiger-plugin` 0.9.0. `api:types` writes `src/shared/api/schema.d.ts`.
- Slice 3: `FormRootError` in `shared/ui/FormField.tsx`; `pages/site/BreakdownList.tsx` (with `Row`); `STATS_STALE_MS` and `statsDefaults(params, timezone)` in `pages/site/queries.ts`; `filterLabel` and `displayValue(property, value)` in `pages/site/labels.ts`; `MAX_RANGE_DAYS` exported from `search.ts`.
- Slice 4: in `e2e/stand.ts`, `logIn`, `expectNoSidewaysScroll`, `expectInside` and `CARDS`. In `src/test/dashboard.ts`, `findPanel`, `rowButtons` and `cardsLoaded`. `useLiveFakeTime(iso)` and `reading` go in `src/test/`, `statsRoute()` in `handlers.ts`, and the shared Faro mock and `createTestRouter()` in `src/test/faro.ts`.
- `diff-check.sh` output: a moved file prints as `R  <change> <old> -> <new>`. In a `*.test.sh`, a removed `start ` line is a "removed test", and a removed `fail`/`fail_run` call is a "removed assertion".

## Acceptance criteria
1. Moving a test file with `git mv`, unchanged, prints no "deleted test file", and integrity stays clean. A moved test that loses an `expect(` is reported as a removed assertion. (auto: `bash scripts/diff-check.test.sh`)
2. In a `*.test.sh`, a removed `start` line or a removed `fail`/`fail_run` call is reported; a new `*.test.sh` counts as a test file. (auto: `bash scripts/diff-check.test.sh`)
3. `src/` holds only `app`, `pages`, `features`, `entities`, `shared` and `test`, and Steiger passes inside `lint`. (auto: `test "$(ls apps/web/src | tr '\n' ' ')" = "app entities features pages shared test " && pnpm --dir apps/web lint`)
4. No unused file or export outside `shared/ui` and the generated files. (auto: `pnpm --dir apps/web dlx knip@6.57.0 --no-progress`)
5. No test is lost: Vitest lists 244 or more tests, the web journeys 10, and the tracker 26. (auto: `test "$(pnpm --dir apps/web exec vitest list | wc -l)" -ge 244 && pnpm --dir apps/web exec playwright test --list | grep -q 'Total: 10 tests' && pnpm --dir apps/tracker exec playwright test --list | grep -q 'Total: 26 tests'`)
6. The web app works as before, within the same size budgets: the checks, the build with its budgets, and the journeys pass. (auto: `scripts/check.sh web tracker --full`)
7. Each duplicate named in Interfaces exists once: no local copies of `logInNewUser`, the axe helper, `findPanel`, `rowButtons`, `cardsLoaded`, or `containing`'s regex escape. (auto: `! grep -rnE "^(async )?function (findPanel|rowButtons|cardsLoaded|expectNoAxeViolations)\b" apps/web/src --include='*.test.ts*' apps/web/e2e --include='*.spec.ts' && ! grep -rn 'X-Real-IP' apps/web/e2e/focus.spec.ts`)
8. The tracker's tests share one `PAGE` and run on `@playwright/test` 1.65.2. (auto: `! grep -n 'const PAGE' apps/tracker/test/*.spec.js && grep -q '"@playwright/test": "1.65.2"' apps/tracker/package.json && pnpm --dir apps/tracker test`)
9. Logging in, the dashboard with its filters and breakdowns, adding a site and the install check look and behave as on `main`. (human: follow the lab against the running app)

## Slices
1. **diff-check:** renames followed, `*.test.sh` watched, its own test. Criteria 1, 2. Files: `scripts/diff-check.sh`, `scripts/diff-check.test.sh`, `docs/reference/layout.md` (the `scripts/` lines). About 200 lines.
2. **FSD move and dead code:** every web file in its layer, Steiger in `lint`, knip clean, the docs and decision 88. Criteria 3, 4, 5, 6. Files: all of `apps/web/src/` by `git mv`, the web config files, `ci.yml`, `CLAUDE.md`, `ops/README.md`, the docs. About 400 changed lines; the moves themselves count no lines.
3. **Shared web helpers:** `FormRootError` and `LoginForm` through `showApiError`; `BreakdownList.tsx` without the `renderRows` prop; one `PeriodView` from `DashboardSearch`; the filter fields of `search.ts` built from `FILTER_PARAMS`; `CustomRange` using `MAX_RANGE_DAYS`; `statsDefaults`; `filterLabel`/`displayValue` in `labels.ts`; one `formatMetric` with a compact option; `InstallCheck` without the `wait` counter. Criterion 6. About 300 lines.
4. **Shared test helpers and the tracker:** the e2e and Vitest helpers of Interfaces, `escapeRegExp` through `containing`, and `faro.test.ts` deduped inside; the tracker's `PAGE` and Playwright pin. Criteria 5, 7, 8. About 400 lines.

## Tests to write
- **Slice 1:** `scripts/diff-check.test.sh`, bash 3.2-safe. It builds a temporary git repo, copies `diff-check.sh` into it, and covers: a moved test file (criterion 1), a moved file that loses an `expect(` (1), and a `.test.sh` that loses a `start` line, a `fail` call or a `fail_run` call (2).
- **Slice 2:** none. It moves code without changing behaviour; criteria 3 to 6 and the existing suite prove it.
- **Slice 3:** `pages/site/labels.test.ts::displayValue` (a country shows its name, another property its value), since `displayValue` is a new export. Everything else is proven by the existing tests.
- **Slice 4:** none new. Every moved assertion keeps its place in a helper, and criterion 5 counts the tests.

## Proof of done
- `scripts/diff-check.sh --spec docs/tasks/T34-fsd-web-dedupe.md` prints `Scope: clean` and `Test integrity: clean`, or explains each line as a moved assertion.
- `git diff --stat main -- apps/web apps/tracker` shows fewer lines than `main` (the line counts before and after go in Review).

## Notes
- **Baseline on `main` (564b6e3):** `vitest list` prints 244 lines, one per test (one name, `safeRedirect > turns %s into /`, repeats on purpose: `it.each`). Web journeys: `Total: 10 tests in 4 files`. Tracker: `Total: 26 tests in 5 files`. Count again after each slice.
- **knip 6.57.0 on `main`:** unused files `src/components/ui/card.tsx`, plus `lighthouserc.mjs` and `e2e/lighthouse.setup.ts`, which the `lighthouse` script and lhci use, so they go into `knip.json`'s entries. It also lists `uv` as an unlisted binary (`ignoreBinaries`). Unused exports outside the shadcn files: `TOO_MANY_ATTEMPTS`, `PERIODS`, `VERIFY_POLL_MS`, `shouldRetry`, `THEME_KEY`, `applyTheme`, `ALPHA`, `REALTIME_VISITORS`, `DASHBOARD_METRICS`, `orderingMetric`, the `Me` type, `DashboardSearch` from the barrel, and the barrels' `useLogin`, `useRegister`, `useVerifyEmail`, `withFilter`, `withoutFilter`, `siteVisitorsQuery`, `useCreateSite`, `VERIFY_*`. Drop the `export`, and the code too when nothing uses it. Ignore `schema.d.ts`'s `webhooks` and `$defs`.
- **Who imports what today** (the basis of the layout in Interfaces):
  - `meQuery`: `_app.tsx`, `settings.tsx`, `new.tsx`, `AccountMenu`.
  - `useLogout`: `AccountMenu`, `settings.tsx`.
  - `sitesQuery`: `SiteSwitcher`, `_app/index.tsx`, `sites/index.tsx`.
  - `Site`: the dashboard and the sites feature.
  - `InstallCheck` and `verifyQuery`: only the `$siteId` route.
  - `NotFound`: `__root.tsx` and the `$siteId` route.
  - `ErrorState` and `useFocusHeadingOnNavigation`: only `__root.tsx`.
  - `faro.ts`: `api/client.ts` and `__root.tsx`.
  - `UnverifiedBanner`: `AppShell`; its test lives in `features/sites/`.
- **Paths outside `src/` that move with it:**
  - `vite.config.ts`: `tanstackRouter({ routesDirectory: './src/app/routes', generatedRouteTree: './src/app/routeTree.gen.ts', ... })`, plus the `setupFiles` and `include` globs.
  - `index.html`: `/src/main.tsx`.
  - `eslint.config.js` ignores and `.prettierignore`: `routeTree.gen.ts`, `schema.d.ts`.
  - `package.json`: `api:types -o`.
  - `ci.yml:144`: `git diff --exit-code src/api/schema.d.ts`.
  - `scripts/size.mjs:13,16`: the route chunk keys.
  - `components.json` aliases: `components`, `utils`, `ui`, `lib`.
  - `CLAUDE.md:75`; `ops/README.md:688` (`apps/web/src/lib/faro.ts`).
  - The roadmap's Open questions name `faro.ts`.
  - `docs/features.json` A2's check runs `vitest run src/features/sites src/features/dashboard/SitePage.test.tsx`. Point it at the same tests' new paths (`src/pages/sites src/pages/new-site src/pages/site`); its `passes` stays as it is.
- **Steiger:** `steiger` 0.11.0 and `@feature-sliced/steiger-plugin` 0.9.0 (npm, 2026-12-23), both pre-1.0. Read the config shape through Context7 before writing `steiger.config.ts`. It must ignore `src/test/**`. If a rule fires on direct imports of `shared/ui/<file>` (the paths shadcn writes), turn that rule off for `shared` only, with a one-line reason. Check that `steiger ./src` exits non-zero on a violation: plant one import across slices, run it, and remove the import.
- **`diff-check.sh`:**
  - Today it runs `git diff --no-renames`, so a moved test shows up as `D` plus `??`. Switch to `-M` and handle the `R<score>\told\tnew` lines: scope checks both paths, and the integrity scan diffs the old path against the new one.
  - Git pairs a rename only when the new path is tracked, so builders `git mv` every move. An unstaged new file stays `??` and its old path shows as deleted.
  - `apps/web/deploy/install.test.sh` uses `start`/`fail`/`pass` too, so the new shell rules cover it.
- **Slice 3 details:**
  - `LoginForm.tsx:35-41`: after the 401 branch, `showApiError(error, form.setError, FIELDS)` covers both 422 and the fallback.
  - `CustomRange.tsx:10` copies `MAX_DAYS = 366`, and its message at `:57` hardcodes 366.
  - The five stats queries in `queries.ts` repeat `staleTime: 30_000`. The panel breakdown keeps its own `placeholderData`, and `breakdownPagesQuery` keeps `refetchInterval(params, undefined)`.
  - `formatMetric` and `formatMetricShort` (`labels.ts:75-85`) differ only in `formatCompact` versus `formatNumber`.
  - `PeriodView` (`labels.ts:42`) repeats `DashboardSearch`'s fields: use `Pick`.
  - In `InstallCheck.tsx`, the effect can depend on `[timedOut, installed]` and return early once timed out. "Check again" already sets `timedOut` back to false.
- **Slice 4 details:**
  - `focus.spec.ts:9-31` is a copy of `stand.ts` `logInNewUser`.
  - `auth.spec.ts:9-20` copies `WCAG_AA` and `expectNoAxeViolations`; its `logIn` goes to `stand.ts`, and `logInNewUser` uses it.
  - `dashboard.spec.ts:317` repeats `onboarding.spec.ts`'s sideways-scroll check.
  - `findPanel` and `rowButtons` are copied in `BreakdownDialog.test.tsx:8-15` and `BreakdownPanel.test.tsx:28-35`.
  - `cardsLoaded` appears in `RealtimeBadge.test.tsx` and `SitePage.test.tsx`; `normalized`/`reading` in `RealtimeBadge.test.tsx` and `InstallCheck.test.tsx`.
  - `BreakdownPanel.test.tsx` inlines `containing`'s escape regex.
  - Seven files repeat `vi.useFakeTimers({ shouldAdvanceTime: true })` and then set a time.
  - `client.test.ts` and `faro.test.ts` both mock Faro and build a memory-history router.
  - The four stats handlers in `handlers.ts` (`aggregateHandler`, `timeseriesHandler`, `realtimeHandler`, `breakdownHandler`) share one shape.
- **Order matters:** slice 1 comes before the move, so the move's renames are checked by the new `diff-check`.

## Review
