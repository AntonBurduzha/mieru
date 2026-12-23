---
id: T34
title: Feature-Sliced web app, simplified, with the tracker
status: done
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
  - `apps/web/index.html`, `vite.config.ts`, `components.json`, `package.json`, `pnpm-lock.yaml`, `eslint.config.js`, `.prettierignore`, `.prettierrc.json` (only `tailwindStylesheet`), `steiger.config.ts` (new), `knip.json` (new), `apps/web/scripts/size.mjs`
  - `apps/tracker/test/`, `apps/tracker/package.json`, `apps/tracker/pnpm-lock.yaml`
  - `scripts/diff-check.sh`, `scripts/diff-check.test.sh` (new)
  - `.github/workflows/ci.yml` (only the `schema.d.ts` path of the web job)
  - `CLAUDE.md` (the `api:types` line), `ops/README.md` (the `faro.ts` path)
  - `docs/frontend.md`, `docs/conventions.md`, `docs/reference/layout.md`, `docs/architecture/decisions.md`, `docs/architecture/decisions/frontend.md`

## Interfaces
The layout after slice 2 (`src/`), each slice with an `index.ts` and its files in segment folders (`ui/`, `api/`, `model/`, `lib/`), which Steiger needs to see a slice:
- `app/`: `main.tsx`, `router.tsx`, `styles.css`, `routeTree.gen.ts`, `routes/` (every route file), `layout/` (`AppShell`, `AccountMenu`, `AuthLayout`, `Toaster`, `ErrorState`)
- `pages/login` (`LoginForm`, `redirect.ts`, `useLogin`), `pages/register` (`RegisterForm`, `useRegister`), `pages/verify-email` (`VerifyEmail`, `useVerifyEmail`)
- `pages/sites` (`SitesList`, `siteVisitorsQuery`, `homeRedirect.test.ts`), `pages/new-site` (`AddSiteForm`, `useCreateSite`), `pages/settings` (the settings route's component), `pages/site` (all of `features/dashboard`, `InstallCheck`, `verifyQuery`, `VERIFY_*`, and the `$siteId` route's component as `SitePage`)
- `features/logout` (`useLogout`), `features/theme` (`ThemeToggle`, `useTheme`)
- `entities/session` (`meQuery`, `Me`, `UnverifiedBanner`), `entities/site` (`Site`, `siteQuery`, `sitesQuery`)
- `shared/ui` (shadcn files, `FormField`, `NotFound`), `shared/api` (`client`, `errors`, `result`, `schema.d.ts`), `shared/lib` (`cn`, `format`, `formErrors`, `queryClient`, `useDocumentTitle`, `useFocusHeadingOnNavigation`, `faro`, `faro-start`)

Other names:
- `apps/web/package.json`: `"lint": "eslint . --max-warnings 0 && steiger ./src"`. Exact pins: `steiger` 0.11.0 and `@feature-sliced/steiger-plugin` 0.9.0. `api:types` writes `src/shared/api/schema.d.ts`.
- Slice 3: `FormRootError` in `shared/ui/FormField.tsx`; `pages/site/ui/BreakdownList.tsx` (with `Row`); `STATS_STALE_MS` and `statsDefaults(params, timezone)` in `pages/site/api/queries.ts`; `filterLabel` and `displayValue(property, value)` in `pages/site/lib/labels.ts`; `MAX_RANGE_DAYS` exported from `search.ts`.
- Slice 4: in `e2e/stand.ts`, `logIn`, `expectNoSidewaysScroll`, `expectInside` and `CARDS`. In `src/test/dashboard.ts`, `findPanel`, `rowButtons` and `cardsLoaded`. `useLiveFakeTime(iso)` and `reading` go in `src/test/`, `statsRoute()` in `handlers.ts`, and the shared Faro mock and `createTestRouter()` in `src/test/faro.ts`.
- `diff-check.sh` output: a moved file prints as `R  <change> <old> -> <new>`. In a `*.test.sh`, a removed `start ` line is a "removed test", and a removed `fail`/`fail_run` call is a "removed assertion".

## Acceptance criteria
1. Moving a test file with `git mv`, unchanged, prints no "deleted test file", and integrity stays clean. A moved test that loses an `expect(` is reported as a removed assertion. (auto: `bash scripts/diff-check.test.sh`)
2. In a `*.test.sh`, a removed `start` line or a removed `fail`/`fail_run` call is reported; a new `*.test.sh` counts as a test file. (auto: `bash scripts/diff-check.test.sh`)
3. `src/` holds only `app`, `pages`, `features`, `entities`, `shared` and `test`, and Steiger passes inside `lint`. (auto: `test "$(ls apps/web/src | tr '\n' ' ')" = "app entities features pages shared test " && pnpm --dir apps/web lint`)
4. No unused file or export outside `shared/ui` and the generated files. (auto: `cd apps/web && pnpm dlx knip@6.57.0 --no-progress`)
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
- **Slice 3:** `pages/site/lib/labels.test.ts::displayValue` (a country shows its name, another property its value), since `displayValue` is a new export. Everything else is proven by the existing tests.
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

### Build progress
- Slice 1 tests: `scripts/diff-check.test.sh`, 8 checks, 7 fail for the missing behaviour (the scope-both-paths check passes today, a guard through `-M`). Choices: the rename line matches `R` padded (not `R100`); a removed assertion in a moved file may be reported under either path; "a new `.test.sh` counts" is proven by a deleted `.test.sh` reported as a deleted test file and a new one's `test.skip(` reported as a new skip.
- Slice 1 done: `diff-check.sh` +36 −14, `layout.md` +2 −1; 8/8 checks pass under `/bin/bash` 3.2 and Linux bash 5 (mawk). Renames read with `git diff -M` (numstat with `-z`), printed `R  +a -d old -> new`; scope counts each path of a move; the integrity scan diffs both paths in one `git diff -M -U0` and reports under the new path. `*.test.sh` gets only the shell rules (`--fail` ignored). `--help` now prints only the header. Expected flag: `new skip: scripts/diff-check.test.sh:224` is fixture text, to explain in Review. From here every move must be `git mv`, or a test shows as deleted.
- Slice 2 tests: none, per "Tests to write" (a move without behaviour change; criteria 3-6 and the existing suite prove it).
- Slice 2 done: 99 renames by `git mv` (new files `git add -N`), `card.tsx` deleted, 21 new files (slices' `index.ts`, split query/hook files, page components); `src/` +438 −506. `check.sh web tracker --full` all ok: Vitest 334 passed (`vitest list` 244 lines), budgets `/login` 142.0/150 KB, `/sites/$siteId` 203.7/250 KB, CSS 9.8/30 KB (was 10.2: `card.tsx`'s classes gone); journeys 10, tracker 26. Steiger exits 1 on a planted cross-slice import, 0 without. knip clean. Decisions:
  - Segment folders in every slice (developer approved, 2026-12-23): Steiger's `no-segmentless-slices` fires on flat slices and then leaves cross-slice imports unchecked. Interfaces' slice 3 paths updated.
  - `shared/api/index.ts` exists because `public-api` fired on it; `shared/ui` and `shared/lib` keep direct file imports, no rule turned off. Steiger ignores `src/test/**`; `forbidden-imports` is off for `*.test.*` (three tests mount `app/router`). `steiger.config.ts` is linted through `allowDefaultProject`.
  - knip entries: `steiger.config.ts`, `lighthouserc.mjs`, `e2e/lighthouse.setup.ts`; `ignoreBinaries: uv`; `ignoreIssues` for the shadcn files and `schema.d.ts`. Unused exports lost `export` (code kept, used in-file); the `Me` type removed (unused).
  - Login, register and verify-email routes keep a small wrapper around `AuthLayout` (in `app`, so pages can't import it). `SitePage` reads params and loader data through `getRouteApi`. `components.json`'s `hooks` alias points at `@/shared/lib`. `sideEffects` points at `./src/app/main.tsx`.
  - `apps/web/.prettierrc.json` added to allowed files (developer, 2026-12-23): `tailwindStylesheet` must follow `styles.css` to `./src/app/styles.css`, or Prettier and CI's `api:types` fail. The spec's `scripts/size.mjs` written out as `apps/web/scripts/size.mjs` so diff-check's scope reads it.
  - Replacing ESLint/Prettier with oxlint/oxfmt and `semi: true` (developer, 2026-12-23) is T36, after T34: a reformat here would break git's rename pairing.
  - I updated A2's check in `features.json` to the same tests' new paths, and the roadmap's `faro.ts` path.
  - `.prettierrc.json` fixed (+1 −1); `prettier --check src` clean; `check.sh web` 3 ok; diff-check `Scope: clean`, integrity only the slice 1 fixture line.
- Slice 3 tests: `pages/site/lib/labels.test.ts` (new, untracked), 2 tests under `displayValue`; both fail with `displayValue is not a function`. No existing test imports a slice 3 name; `displayValue` replaces the inline ternary at `pages/site/ui/FilterBar.tsx:9`. `vitest list` goes to 246.
- Slice 3 done: `src/` now +640 −712 against `main` (slice 3 about +202 −206). `FormRootError` used by the three forms; `LoginForm` keeps its 401 branch, then `showApiError` (the root error now carries `type: 'server'`, nothing visible). `BreakdownList.tsx` (+129, with `Row`) split out of `BreakdownPanel` (−133); `renderRows` gone. `labels.ts`: `PeriodView` via `Pick`, `displayValue`, `filterLabel` (from FilterBar), `formatMetric(metric, value, { compact })`. `search.ts` exports `MAX_RANGE_DAYS`, filter fields from `FILTER_PARAMS` via `Object.fromEntries` with one commented cast. `STATS_STALE_MS`/`statsDefaults` not exported (only `queries.ts` uses them); `siteVisitorsQuery` keeps its own `staleTime: 30_000` (a page can't import another page). `InstallCheck` effect on `[timedOut, installed]`. `check.sh web --full` green: Vitest 336 passed, list 246, journeys 10, `/login` 142.0, `/sites/$siteId` 203.6, CSS 9.8 KB. knip and Steiger clean; diff-check `Scope: clean`.
  - Spec gap fixed: criterion 4's command ran `pnpm --dir apps/web dlx knip`, but pnpm 12.11.2's `dlx` ignores `--dir` and exits 2 ("Unable to find package.json") from the root. It is now `cd apps/web && pnpm dlx knip@6.57.0 --no-progress` (exit 0): the same check, in the right folder.
- Slice 4 tests: none new, per "Tests to write" (moved assertions keep their place in helpers; criterion 5 counts the tests, criteria 7 and 8 are greps).
- Slice 4 done: e2e, `src/test/` and tracker files +377 −469. `check.sh web tracker --full` 6 ok (Vitest 336, list 246, journeys 10, tracker 26; budgets unchanged); criteria 5, 7, 8 and knip exit 0. diff-check: `Scope: clean`; integrity lists 16 removed assertions, each moved: axe and `dark` checks into `stand.ts` `expectNoAxeViolations`/`checkPage` (auth.spec calls `checkPage` 7 times, as before); the sideways-scroll checks into `expectInside(locator, width)`; focus.spec's register/verify into `logInNewUser`; onboarding's inline regexes into `CARDS.*` (same patterns, same lines); faro.test's "Something went wrong" into its own `renderErrorPage()`, and `testRouter()` renamed `createTestRouter()`. Plus slice 1's fixture line.
  - `useLiveFakeTime(iso)` registers `beforeEach`/`afterEach` inside a `describe`; StatCards and VisitorsChart now start at a fixed `2026-11-15T12:00:00Z` instead of the real time. `reading` in `src/test/text.ts`; `statsRoute` private to `handlers.ts`; `src/test/faro.ts` exports `mockFaroSdk`, `createTestRouter()`, `pushedEvents` and the constants. `auth.spec` also drops its copies of `useTheme` and `checkPage`.
  - Open for review: `docs/frontend.md:315` still names only `logInNewUser` and `seed` in `stand.ts`. Proof of done's "fewer lines than `main`": +1286 −1178 with the lockfiles (+250 −13, Steiger and knip), +1036 −1165 (net −129) without.
- Full checks: `scripts/check.sh --full` 6 ok, 0 failed (tracker 26; web typecheck, lint, Vitest 336, build and size, journeys 10).
- QA: no bugs. Every criterion proven on a stand, with criterion 9 diffed against a `main` build (same texts, URLs and `/api` calls; S1-S13 in the QA notes). Pre-existing on `main`, not T34's: the tab title stays "Add a site" on the install guide; the login form shows a raw "Bad Gateway" with the api down; Vite warns `%VITE_GIT_SHA%` in dev. The developer's local `mieru` has no `bo@example.com` (41 users and 29 sites left by journey and Lighthouse runs), so the lab registers bo, adds `bo-shop.example` and seeds it.
- Review: 1 must-fix (a test renamed to a non-test path passes diff-check silently under `-M`), 3 should-fix (frontend.md:60 `lib/faro.ts`; frontend.md:315 `stand.ts`'s helpers; Proof of done's line counts, for Review), 3 nits (layout.md:114 `test/` list; `FormRootError` beside `FormField` against conventions' one component per file; dashboard.spec:306 order). Must-fix and the two doc should-fixes went to a builder.
- Review fixes: `deleted=` also prints the old path of an `R*` line whose old path is a test and new path isn't; new check `test_test_renamed_to_a_non_test_is_a_deletion` failed first, now 9/9 pass. frontend.md:60 and :315 fixed. `check.sh` 4 ok. diff-check's fixture skip now at `diff-check.test.sh:234`. No `(design)` fix, so no second review.
- QA B1 (regression the fix left): a test renamed inside `tests/` or `e2e/` to a non-test name (`test_pipeline.py` → `pipeline_disabled.py`, `auth.spec.ts` → `auth.disabled.ts`) passed clean. Fixed: renames compare `TEST_NAME` (`test_*.py`, `*_test.py`, `*.test.*`, `*.spec.*` for `[cm]?[jt]sx?`, `*.test.sh`), not the folder rule; deletions, edits and new files still go through `TESTS`. A helper moved inside a test folder (`conftest.py`, `stand.ts`) is no deletion. `lighthouse.setup.ts` (a Playwright `testMatch`) isn't in `TEST_NAME`. 12/12 checks pass; `check.sh` 4 ok; the fixture skip is now at `diff-check.test.sh:279`.
- QA re-proved B1 fixed (S12 in the notes). Verifier: NEED_HUMAN. Criteria 1-8 pass; 9 waits for the developer; the "fewer lines" line holds only without the lockfiles.

## Review
**Reviewer, 2026-12-23:** 1 must-fix, 3 should-fix, 3 nits.
1. [must-fix, fixed] `scripts/diff-check.sh:118`: under `-M`, a test renamed to a non-test path (`a.test.ts` → `a.disabled.ts`) printed `R` and `Test integrity: clean`. A rename whose old path is a test by name and whose new path isn't now counts as a deleted test file. QA then found the same gap inside test folders (B1: `test_pipeline.py` → `pipeline_disabled.py`), so renames now compare runner file names (`TEST_NAME`), not the folder rule. `diff-check.test.sh` grew to 12 checks.
2. [should-fix, fixed] `docs/frontend.md:60`: `lib/faro.ts` → `shared/lib/faro.ts`.
3. [should-fix, fixed] `docs/frontend.md:315`: names `stand.ts`'s shared checks.
4. [should-fix, for the developer] Proof of done's "fewer lines than `main`": `git diff --stat main -- apps/web apps/tracker` gives +1286 −1178 (net +108). Without the lockfiles it is +1036 −1165 (net −129). The lockfiles grow by +250 −13 for the exact Steiger and knip pins the spec asks for, plus the Playwright bump.
5. [nit, left] `docs/reference/layout.md:114`: the `test/` line leaves out `faro.ts` (the SDK mock, `createTestRouter`) and `time.ts` (`useLiveFakeTime`).
6. [nit, left] `apps/web/src/shared/ui/FormField.tsx:33`: exports `FormField` and `FormRootError`, against conventions section 4's "one exported component each"; the spec put it there.
7. [nit, left] `apps/web/e2e/dashboard.spec.ts:306`: `expectNoSidewaysScroll(page, 320)` now runs before `await expect(campaigns).toBeVisible()`; the poll retries, so harmless.

**Verifier, 2026-12-23: NEED_HUMAN.** 1 pass (exit 0, 12 checks) · 2 pass · 3 pass · 4 pass (run from `apps/web`) · 5 pass (246 / 10 / 26) · 6 pass (6 ok; `/login` 142.0, `/sites/$siteId` 203.6, CSS 9.8 KB) · 7 pass · 8 pass · 9 human: proven on a stand against a `main` build, waiting for the developer · Scope clean · Test integrity: 16 removed assertions, each moved into a helper (Build progress, "Slice 4 done"), plus the fixture `new skip` at `scripts/diff-check.test.sh:279`. The lab was dropped at the developer's word (2026-12-23).

**Done, 2026-12-23:** the developer tested the app against criterion 9 (no lab, at their word) and accepted Proof of done's line counts without the lockfiles (net −129; +108 with them). Final verdict DONE.
