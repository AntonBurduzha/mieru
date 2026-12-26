---
id: T41
title: Sparklines on the stat cards
status: done           # spec | build | test | done
features: []
depends: [T38]
branch: t41-stat-card-sparklines
tier: standard
---

# T41 Sparklines on the stat cards

## Goal
Each of the dashboard's five stat cards draws its metric's trend over the period in its bottom-right corner, so a user sees the shape of every metric at a glance, not only the one the chart shows. It uses the timeseries the dashboard already fetches: no new request and no api change.

## Context pack
- **Docs:** `docs/frontend.md` "Data layer" (the timeseries asks all five metrics, `keepPreviousData`), "Code layout" (pages first; a component moves to `shared` when a second page needs it), "Colour" (`--primary` is the amber accent, shadcn's `--accent` is only the hover surface), "Pieces" (the stat card's sizes, the sites table's sparkline), "The dashboard" (`StatCards`), "Loading, empty and error states", "Testing"; `docs/architecture/api.md` line 94 and the `comparison` note under it (one point per bucket, zeros included); `docs/conventions.md` "Tests written by agents".
- **Code to follow:**
  - `apps/web/src/pages/sites/ui/Sparkline.tsx`: the sites table's 88 x 24 polyline, min to max over the height. It moves to `shared/ui` and learns gaps.
  - `apps/web/src/pages/sites/ui/SitesList.tsx:121`: its one caller.
  - `apps/web/src/pages/site/ui/StatCards.tsx`: the cards; `Dashboard.tsx:25-26` holds both queries and passes only `aggregate` today.
  - `apps/web/src/pages/site/api/queries.ts:184` `timeseriesQuery` (`{ points, comparison }`); `useStatsProblem` (`model/useStatsProblem.ts`) for its loading or failed state, as `StatCards` uses it on the aggregate.
  - `apps/web/src/test/dashboard.ts`: `renderDashboard(path, { points })`, `DAY_POINTS`, `findCard`; `src/test/handlers.ts` `makePoint`, `timeseriesHandler`.
  - `apps/web/src/pages/sites/ui/SitesList.test.tsx:132`: finds the sparkline as the row's one `polyline`.
  - `apps/web/e2e/dashboard.spec.ts:94` (the `dashboard` journey) and `e2e/stand.ts` `CARDS`: expected numbers from the API through `page.request`.
- **Rules for this task:**
  - The cards read `timeseries.data.points` from the query `Dashboard` already runs; no new query, key or request. The chart metric still asks for nothing.
  - One point per bucket of `points`, oldest first, the current period only (never `comparison`).
  - Every metric: the point's value, `?? 0`, zeros drawn as 0, as the chart draws them (`VisitorsChart.tsx:87`). A bucket with no visits draws bounce rate and visit duration as 0 too, not as a gap (the developer's choice in run 2: the card's line matches the chart under it). `Sparkline` keeps its gaps; the cards never pass a `null`.
  - The line is decorative: `aria-hidden`, and each card's accessible name stays exactly as it is.
  - The selected card's line uses `--primary` (`stroke-primary`), the others `--muted-foreground` (`stroke-muted-foreground`); tokens only, no raw colours.
  - While the timeseries loads, is busy or fails (`useStatsProblem(timeseries) !== null` or no data), the cards show their numbers with no line, no skeleton and no error: the chart already reports it. During a view change the previous period's lines stay, dimmed with the panel, as the numbers do.
  - The line never covers the label, the number or the change; under its width threshold it hides instead of shrinking.
  - `/sites` looks and behaves exactly as before: `SitesList.test.tsx` and the `sites` journey pass unchanged.
  - A moved file goes through `git mv`; no test is edited to fit.

## Scope
- **In:** a shared `Sparkline` with gaps; `cardTrend` for a card's values; the line on each stat card; the docs.
- **Out:** a tooltip or hover on the line, the previous period in the line, sparklines elsewhere on the dashboard. None is planned.
- **Files allowed to change:**
  - `apps/web/src/shared/ui/Sparkline.tsx`, `apps/web/src/shared/ui/Sparkline.test.tsx` (moved from `pages/sites/ui/Sparkline.tsx`, new test)
  - `apps/web/src/pages/sites/ui/SitesList.tsx` (the import)
  - `apps/web/src/pages/site/lib/trend.ts`, `apps/web/src/pages/site/lib/trend.test.ts` (new)
  - `apps/web/src/pages/site/ui/StatCards.tsx`, `apps/web/src/pages/site/ui/StatCards.test.tsx`, `apps/web/src/pages/site/ui/Dashboard.tsx`
  - `apps/web/src/test/dashboard.ts`, `apps/web/src/test/handlers.ts` (helpers only)
  - `apps/web/e2e/dashboard.spec.ts`, `apps/web/e2e/stand.ts`
  - `apps/web/src/pages/site/lib/labels.ts`, `apps/web/src/pages/site/ui/BreakdownIcon.tsx` (run 2, the developer's request: device names and glyphs)
  - `docs/frontend.md`

## Interfaces
- `shared/ui/Sparkline.tsx`: `Sparkline({ values, width, height, className }: { values: (number | null)[]; width: number; height: number; className: string })`. An `<svg width height viewBox aria-hidden="true" class="block">`; x spreads the values' indexes over the width (a gap keeps its x), y maps min to max of the non-null values over the height minus 2 px padding top and bottom (a flat series sits on the bottom line, as today). One `<polyline fill="none" stroke-width="1.5" stroke-linejoin="round" stroke-linecap="round">` per run of non-null values, the `className` on each; a run of one value is a polyline of that point twice, which the round cap draws as a dot. No value other than 0 or `null`: renders `null` (run 2: an all-zero metric shows no line).
- `SitesList` passes `width={88} height={24}` and `className={down ? 'stroke-chart-2' : 'stroke-chart-1'}`; its values have no nulls, so it still draws exactly one polyline.
- `pages/site/lib/trend.ts`: `cardTrend(points: TimeseriesPoint[], metric: Metric): (number | null)[]`, the rule above.
- `StatCards` gains the prop `timeseries: UseQueryResult<Timeseries>`; `Dashboard` passes it. Each card's button gets `relative @container`; the line is `Sparkline` 48 x 18, absolute at the card's padding (`right-4.5 bottom-3.5`), shown only from a card 160 px wide (`hidden @min-[124px]:block` on a wrapper: the query reads the button's content box, 160 less its 36 px of padding).

## Acceptance criteria
1. Given a timeseries of N buckets, each of the five cards draws one line with N points from its metric's values, and no request beyond the aggregate and the timeseries is made (auto: `pnpm --dir apps/web exec vitest run src/pages/site/ui/StatCards.test.tsx -t "trend"`)
2. The pressed card's line is in `stroke-primary` and the other four in `stroke-muted-foreground`; a click on another card moves it (auto: same command)
3. A bucket with 0 visits draws every card's line, bounce rate and visit duration included, as one line through 0 at that bucket (auto: `pnpm --dir apps/web exec vitest run src/pages/site/lib/trend.test.ts src/pages/site/ui/StatCards.test.tsx -t "trend"`)
4. While the timeseries loads or after it fails, the cards show their numbers and no line; a card's accessible name is the same with and without the line (auto: same command as 1)
5. `Sparkline` draws one polyline per run, a dot for a lone value, nothing with no value, and `/sites` is unchanged (auto: `pnpm --dir apps/web exec vitest run src/shared/ui/Sparkline.test.tsx src/pages/sites/ui/SitesList.test.tsx`)
6. On the real stack, a seeded site on Last 7 days shows a line in each of the five cards with one visitors point per bucket the API's timeseries returns, the Visitors line in the accent (auto: `pnpm --dir apps/web test:e2e -g "dashboard: a seeded site"`)
7. The line never covers a card's label, number or change: at 1280 px all five cards show it, at 800 px (five narrow cards) none does, at 360 px the cards two a row show it, at 320 px only the first card's; in both themes the muted lines are visible and the selected one is amber (human: `pnpm --dir apps/web dev` against a seeded site, resize, toggle the theme)

## Slices
1. **Shared sparkline with gaps:** `git mv` `Sparkline` to `shared/ui`, add `width`, `height`, `className` and runs between nulls; `SitesList` passes its 88 x 24 and colours. Criterion 5. Files: `shared/ui/Sparkline.tsx`, `shared/ui/Sparkline.test.tsx`, `pages/sites/ui/SitesList.tsx`, `docs/frontend.md` ("Code layout": `Sparkline` moves from the `sites` slice to `shared/ui`). About 150 lines.
2. **The cards' trends:** `cardTrend`, `timeseries` into `StatCards`, the line in each card's corner with its colour, threshold and states; the journey's check; the docs. Criteria 1-4, 6, 7. Files: `pages/site/lib/trend.ts`, `trend.test.ts`, `StatCards.tsx`, `StatCards.test.tsx`, `Dashboard.tsx`, `test/dashboard.ts`, `test/handlers.ts`, `e2e/dashboard.spec.ts`, `e2e/stand.ts`, `docs/frontend.md` ("Pieces" stat cards, "The dashboard" `StatCards`, "Loading, empty and error states", "Testing" `dashboard` journey). About 330 lines.

## Tests to write
- **Slice 1:** `src/shared/ui/Sparkline.test.tsx`: one polyline for values without gaps, its points spread over the width and min to max over the height; one polyline per run around a `null`, the gap keeping its x; a lone value as a polyline of one point twice; `null` for `[]` and for all nulls; `aria-hidden`, the given size and the `className` on each polyline. `SitesList.test.tsx` runs unchanged.
- **Slice 2:**
  - `src/pages/site/lib/trend.test.ts`: counts keep their zeros; a missing count reads 0; bounce rate and visit duration are 0 where visits is 0 (run 2: no `null` ever) and their value elsewhere; the output has one entry per point.
  - `src/pages/site/ui/StatCards.test.tsx`, in a `describe` named for the trends: each card draws one line of `DAY_POINTS.length` points; the pressed card's polyline has `stroke-primary`, the others `stroke-muted-foreground`, and a click moves it; a zero-visit bucket gives the bounce rate card and the visitors card one polyline each, the bounce rate line at its bottom there (run 2); no line while the timeseries is pending and none after it fails, with the numbers shown; the card's name unchanged; the requests are one aggregate and one timeseries.
  - `e2e/dashboard.spec.ts`, inside the `dashboard` journey: on Last 7 days each of `CARDS` holds a sparkline; the Visitors polylines' points add up to the API's timeseries length; its class is `stroke-primary`.

## Proof of done
Nothing beyond the standard checks; `scripts/check.sh web --full` runs the journeys and the size budgets.

## Notes
- **Versions:** Tailwind 4.3.5: container queries are in core (`@container`, arbitrary `@min-[124px]:`), no plugin. A size query reads the container's content box, hence 124 px for a 160 px card with `px-4.5`. The card button already has `min-h-27.5` (110 px), `pt-4 pb-3.5`.
- **Card geometry, measured from the code:** label, then `mt-2` the value row (28 px number, the change beside it in 12 px Geist Mono, wrapping under it when narrow). A wrapped change is at most about 64 px wide ("↓ 12m 15s"), so 64 + 48 fits a 124 px content box with room; the line sits at the change row's height, never the number's.
- **The API's empty buckets:** `mieru.stats.periods.buckets` fills missing buckets with zeros, and ratios are 0 for no visits (`docs/architecture/read-path.md` "Buckets"), so the client reads every metric `?? 0` and draws no gap (run 2; run 1 decided a gap from `visits === 0`). `TimeseriesPoint` fields are `number | null | undefined` in `schema.d.ts`.
- **`/sites` safety:** `SitesList.test.tsx:132` finds the sparkline through the row's `polyline`, and checks `width` 88, `height` 24 and the `stroke-chart-1`/`stroke-chart-2` class; the moved component must keep those for a series without nulls. knip fails a file left behind, so the old path is moved, not copied.
- **Tests:** `src/test/setup.ts` stubs `ResizeObserver`; the sparkline needs no measuring (fixed size). Dashboard handlers answer 422 unless all five metrics are asked, so the timeseries in tests already carries every metric. A pending timeseries needs a handler that never answers (or answers late) for that test only; add it to `test/handlers.ts` if none exists.
- **Run 2 feedback (2026-12-26):** "Порожні бакети на спарклайнах bounce rate і visit duration малювати як 0, а не обрив/точку, щоб збігалося з великим графіком." The rule in the Context pack and criterion 3 changed with it: `cardTrend` reads `?? 0` for every metric; the trend tests' `null` for a zero-visit ratio becomes 0, and the zero-visit card test expects one polyline on the bounce rate card. A changed requirement, not a weaker test.
- **Parallel work:** T40's spec may be written in another session during this build. It lives only as an untracked `docs/tasks/T40-*.md`; it is not part of this task's diff or its commit.

### Build progress
- Slice 1 tests: `src/shared/ui/Sparkline.test.tsx`, 11 tests, all fail at import (no `shared/ui/Sparkline` yet). A one-value series `[3]` is tested as a lone dot at x 0.
- Slice 1 code: `git mv` to `shared/ui/Sparkline.tsx` (58 lines), `SitesList.tsx` +7 -2, `frontend.md` +2 -2. 35 tests pass (Sparkline 11 + SitesList unchanged); `check.sh web` 3 ok (631 tests). For slice 2: `import { Sparkline } from '@/shared/ui/Sparkline'`, all four props required; no non-null value renders no `<svg>` at all; points are `"x,y"` pairs with `toFixed(1)`.
- Slice 2 tests: `lib/trend.test.ts` (13, fails at import); `StatCards.test.tsx` `describe('the stat cards, with their trend lines')` 6 tests, all red (pending and failed end with the lines appearing: `heldAnswer()` released, or Retry after `server.use(timeseriesHandler(DAY_POINTS))`); `e2e/dashboard.spec.ts` `expectTrends(page, buckets)` after the Last 7 days `expectCards` (Visitors points = `week.results.length`, Visitors `stroke-primary`, Visits `stroke-muted-foreground`), not run yet. Helpers: `handlers.ts` `heldAnswer()`, `TimeseriesAnswer`, async answers in `timeseriesHandler`; `dashboard.ts` `points: TimeseriesAnswer`. `e2e/stand.ts` unchanged.
- Slice 2 code: `lib/trend.ts` (12 lines), `StatCards.tsx` +20 -2 (`@container relative` on the button, `<span class="absolute right-4.5 bottom-3.5 hidden @min-[124px]:block">` around a 48 x 18 `Sparkline`; lines only when `useStatsProblem(timeseries) === null` and data), `Dashboard.tsx` +1, `frontend.md` +7 -7 in total (Pieces, The dashboard, two states rows, the `dashboard` journey, Code layout's `Sparkline` line). Trend tests 19/19, the journey 2/2 (light, dark). The T38 helper `arrowIn` matched the sparkline's aria-hidden svg; the developer approved narrowing it to `svg[aria-hidden="true"]:not(:has(polyline))`, no assertion changed. `check.sh web` 3 ok (650 tests). The e2e sum of Visitors points is exact only because Visitors never has a gap (a lone run draws its point twice).
- Full checks: the `filter: "+ Add filter"` journey (`e2e/dashboard.spec.ts:545`) failed 4/4 on axe `aria-hidden-focus`: axe ran right after Escape while Radix still held `aria-hidden` on the page during the menu's exit. Fix: one wait, `await expect(page.getByRole('menu')).toHaveCount(0)`, before the unchanged axe check. `check.sh web --full` 5 ok (650 tests, 17 journeys; JS `/sites/$siteId` 219.5 of 250 KB).
- Review: must 0, should 1 (no test for the busy timeseries on a view change hiding the lines, nor for the previous lines staying while the new period loads), nit 1 (`arrowIn` relies on the arrow having no polyline). The two test edits judged not weaker.
- The developer asked for no lab in this run (2026-12-26): step 6 (`lab-writer`) is skipped; QA still proves the criteria.
- QA (`docs/learn/T41-qa.md`): criteria 1-6 proven, no code bugs. B1: criterion 7's "700 px, none" was wrong; at 700 px the grid is 4 a row at 163 px, so all five lines show, covering nothing. Five narrow cards with no line happen from about 736 to 852 px, so the criterion now says 800 px. The line appears from a 161 px card (the 1 px border counts). `/sites` polylines gained `stroke-linecap="round"`, as Interfaces require (0.75 px rounder ends).
- Fix round: the review's should-fix as two tests in the trends describe (previous lines kept while the new timeseries is held; no line when a view change hits a busy timeseries, caught after the `BUSY_RETRY_MS` refetch), each shown to fail under its mutation. No code changed, so no QA re-proof (QA's S5 already proved both from outside). `frontend.md` never named 700 px. `check.sh web` 3 ok (652 tests). Nit left: `arrowIn` relies on the arrow having no polyline.
- Run 2 fix (the developer's feedback in Notes above): `trend.ts` 12 → 7 lines (`?? 0` for every metric, `number[]`, `RATIOS` gone); `trend.test.ts` three expectations `null` → 0 and two names; `StatCards.test.tsx` the zero-visit test now one polyline of 5 points on the ratio cards with the empty bucket on the bottom line, and the line-485 test waits for each card's one polyline to reach 5 points instead of `ALL_METRICS.length + 2` polylines (the gap's lines); `e2e/dashboard.spec.ts` one comment; `frontend.md` lines 273 and 323. Red first (4 failing), then `check.sh web` 3 ok (652 tests). No lab to change (none written for T41).
- Run 2, second feedback (2026-12-26): "на графіках, якщо всі числа нульові, взагалі не показувати", and fewer comments in the new TS. `Sparkline` renders nothing when every value is 0 or `null` (new test, red first), so `/sites` drops the line of a site with no visitors too; `DAY_POINTS` gained `visit_duration` values, since an all-zero metric now has no line. T41's added comments cut to the ones conventions.md "Comments" keeps (timing, a selector, a magic 2 px). Outside the spec, asked for directly: devices shown as Desktop / Mobile / Tablet with a glyph each (`lib/labels.ts`, `ui/BreakdownIcon.tsx`), no test of their own. `check.sh web` 3 ok (653 tests); journeys not run.
- Finish: the verifier FAILed the `dashboard panels` journey (both themes): `expectPanelRows` expected "Device is mobile" from the API's raw value, the page now says "Mobile". A changed requirement: the journey's `shownAs` names a device as its row does (its own map, not the app's `displayValue`), as it already did for "Direct / None". `check.sh web --full` 5 ok (653 tests, 17 journeys).

## Review
**Run 2, 2026-12-26.** Reviewer over the fix: 0 must-fix, 1 should-fix, 3 nits.
1. [should-fix, fixed] `docs/frontend.md:323`: the `StatCards` row still said "a ratio `null` where the bucket's visits is 0"; now `?? 0` for every metric.
2. [nit, fixed] this spec's Notes "The API's empty buckets" still said the gap is decided from `visits === 0`.
3. [nit, left] `StatCards.test.tsx:497-499`: before the release, the line-485 test checks one polyline per card but not its `DAY_POINTS.length` points; the final wait for 5 points still proves the swap.
4. [nit, left] `shared/ui/Sparkline.tsx`: no caller passes a `null` now; its gap branch stays, as the Context pack decides.

Verifier: NEED_HUMAN. 1-6 pass (3 on the new rule: 21 passed) · 7 human, awaits the developer · `check.sh web --full` 5 ok on the second run (652 tests, 17 journeys); the first run failed the `filter: "+ Add filter"` journey on axe `color-contrast` 2.62 against a stat card still `opacity-60 aria-busy`, then passed 3 of 3 alone: a timing flake, not this fix · Scope clean · Test integrity clean.

**Verifier, Finish, 2026-12-26: FAIL, then DONE.** The first run failed the `dashboard panels` journey on "Device is mobile" (the run-2 device names); the journey's `shownAs` fixed it. Then: 1-6 pass · 7 confirmed by the developer · `check.sh web --full` 5 ok (653 tests, 17 journeys; JS `/sites/$siteId` 219.7 of 250 KB) · Scope clean · Test integrity clean (`expectPanelRows` judged a changed requirement, its own name map).

**Done, 2026-12-26:** the developer tested it on the local stack; one commit on `t41-stat-card-sparklines`.

**Reviewer, 2026-12-26:** 0 must-fix, 1 should-fix, 1 nit.
1. [should-fix, fixed] `apps/web/src/pages/site/ui/StatCards.test.tsx`: no test covered the `useStatsProblem(timeseries)` check at `StatCards.tsx:28` or the previous lines kept during a view change; two tests added, each failing under its mutation. No code changed.
2. [nit, left] `apps/web/src/pages/site/ui/StatCards.test.tsx:168`: `arrowIn` relies on the change arrow having no `<polyline>`; a polyline icon in `Change` would make the two "no arrow" tests vacuous.

**QA, 2026-12-26:** criteria 1-6 proven on the stand, no code bugs. B1: criterion 7's 700 px was wrong (the grid is 4 a row there, all lines show, covering nothing); corrected to 800 px.

**Verifier, 2026-12-26: NEED_HUMAN.** 1 pass (exit 0) · 2 pass · 3 pass · 4 pass · 5 pass · 6 pass (2 passed) · 7 human: QA measured it, awaits the developer · `check.sh web --full` 5 ok (652 tests, 17 journeys) · Scope clean · Test integrity clean.
