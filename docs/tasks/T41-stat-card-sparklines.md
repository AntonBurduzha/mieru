---
id: T41
title: Sparklines on the stat cards
status: build          # spec | build | test | done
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
  - `visitors`, `visits`, `pageviews`: the point's value, `?? 0`, zeros drawn as 0. `bounce_rate`, `visit_duration`: `null` (a gap) where the bucket's `visits` is 0, since the API sends 0 there and a ratio of no visits is not 0.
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
  - `docs/frontend.md`

## Interfaces
- `shared/ui/Sparkline.tsx`: `Sparkline({ values, width, height, className }: { values: (number | null)[]; width: number; height: number; className: string })`. An `<svg width height viewBox aria-hidden="true" class="block">`; x spreads the values' indexes over the width (a gap keeps its x), y maps min to max of the non-null values over the height minus 2 px padding top and bottom (a flat series sits on the bottom line, as today). One `<polyline fill="none" stroke-width="1.5" stroke-linejoin="round" stroke-linecap="round">` per run of non-null values, the `className` on each; a run of one value is a polyline of that point twice, which the round cap draws as a dot. No non-null value: renders `null`.
- `SitesList` passes `width={88} height={24}` and `className={down ? 'stroke-chart-2' : 'stroke-chart-1'}`; its values have no nulls, so it still draws exactly one polyline.
- `pages/site/lib/trend.ts`: `cardTrend(points: TimeseriesPoint[], metric: Metric): (number | null)[]`, the rule above.
- `StatCards` gains the prop `timeseries: UseQueryResult<Timeseries>`; `Dashboard` passes it. Each card's button gets `relative @container`; the line is `Sparkline` 48 x 18, absolute at the card's padding (`right-4.5 bottom-3.5`), shown only from a card 160 px wide (`hidden @min-[124px]:block` on a wrapper: the query reads the button's content box, 160 less its 36 px of padding).

## Acceptance criteria
1. Given a timeseries of N buckets, each of the five cards draws one line with N points from its metric's values, and no request beyond the aggregate and the timeseries is made (auto: `pnpm --dir apps/web exec vitest run src/pages/site/ui/StatCards.test.tsx -t "trend"`)
2. The pressed card's line is in `stroke-primary` and the other four in `stroke-muted-foreground`; a click on another card moves it (auto: same command)
3. A bucket with 0 visits splits the bounce rate and visit duration lines into two runs, while visitors, visits and pageviews draw it as 0 in one line (auto: `pnpm --dir apps/web exec vitest run src/pages/site/lib/trend.test.ts src/pages/site/ui/StatCards.test.tsx -t "trend"`)
4. While the timeseries loads or after it fails, the cards show their numbers and no line; a card's accessible name is the same with and without the line (auto: same command as 1)
5. `Sparkline` draws one polyline per run, a dot for a lone value, nothing with no value, and `/sites` is unchanged (auto: `pnpm --dir apps/web exec vitest run src/shared/ui/Sparkline.test.tsx src/pages/sites/ui/SitesList.test.tsx`)
6. On the real stack, a seeded site on Last 7 days shows a line in each of the five cards with one visitors point per bucket the API's timeseries returns, the Visitors line in the accent (auto: `pnpm --dir apps/web test:e2e -g "dashboard: a seeded site"`)
7. The line never covers a card's label, number or change: at 1280 px all five cards show it, at 700 px (five narrow cards) none does, at 360 px the cards two a row show it, at 320 px only the first card's; in both themes the muted lines are visible and the selected one is amber (human: `pnpm --dir apps/web dev` against a seeded site, resize, toggle the theme)

## Slices
1. **Shared sparkline with gaps:** `git mv` `Sparkline` to `shared/ui`, add `width`, `height`, `className` and runs between nulls; `SitesList` passes its 88 x 24 and colours. Criterion 5. Files: `shared/ui/Sparkline.tsx`, `shared/ui/Sparkline.test.tsx`, `pages/sites/ui/SitesList.tsx`, `docs/frontend.md` ("Code layout": `Sparkline` moves from the `sites` slice to `shared/ui`). About 150 lines.
2. **The cards' trends:** `cardTrend`, `timeseries` into `StatCards`, the line in each card's corner with its colour, threshold and states; the journey's check; the docs. Criteria 1-4, 6, 7. Files: `pages/site/lib/trend.ts`, `trend.test.ts`, `StatCards.tsx`, `StatCards.test.tsx`, `Dashboard.tsx`, `test/dashboard.ts`, `test/handlers.ts`, `e2e/dashboard.spec.ts`, `e2e/stand.ts`, `docs/frontend.md` ("Pieces" stat cards, "The dashboard" `StatCards`, "Loading, empty and error states", "Testing" `dashboard` journey). About 330 lines.

## Tests to write
- **Slice 1:** `src/shared/ui/Sparkline.test.tsx`: one polyline for values without gaps, its points spread over the width and min to max over the height; one polyline per run around a `null`, the gap keeping its x; a lone value as a polyline of one point twice; `null` for `[]` and for all nulls; `aria-hidden`, the given size and the `className` on each polyline. `SitesList.test.tsx` runs unchanged.
- **Slice 2:**
  - `src/pages/site/lib/trend.test.ts`: counts keep their zeros; a missing count reads 0; bounce rate and visit duration are `null` where visits is 0 and their value elsewhere (a real 0 bounce rate with visits stays 0); the output has one entry per point.
  - `src/pages/site/ui/StatCards.test.tsx`, in a `describe` named for the trends: each card draws one line of `DAY_POINTS.length` points; the pressed card's polyline has `stroke-primary`, the others `stroke-muted-foreground`, and a click moves it; a zero-visit bucket gives the bounce rate card two polylines and the visitors card one; no line while the timeseries is pending and none after it fails, with the numbers shown; the card's name unchanged; the requests are one aggregate and one timeseries.
  - `e2e/dashboard.spec.ts`, inside the `dashboard` journey: on Last 7 days each of `CARDS` holds a sparkline; the Visitors polylines' points add up to the API's timeseries length; its class is `stroke-primary`.

## Proof of done
Nothing beyond the standard checks; `scripts/check.sh web --full` runs the journeys and the size budgets.

## Notes
- **Versions:** Tailwind 4.3.5: container queries are in core (`@container`, arbitrary `@min-[124px]:`), no plugin. A size query reads the container's content box, hence 124 px for a 160 px card with `px-4.5`. The card button already has `min-h-27.5` (110 px), `pt-4 pb-3.5`.
- **Card geometry, measured from the code:** label, then `mt-2` the value row (28 px number, the change beside it in 12 px Geist Mono, wrapping under it when narrow). A wrapped change is at most about 64 px wide ("↓ 12m 15s"), so 64 + 48 fits a 124 px content box with room; the line sits at the change row's height, never the number's.
- **The API's empty buckets:** `mieru.stats.periods.buckets` fills missing buckets with zeros, and ratios are 0 for no visits (`docs/architecture/read-path.md` "Buckets"), so the gap is decided from `visits === 0` on the client. `TimeseriesPoint` fields are `number | null | undefined` in `schema.d.ts`.
- **`/sites` safety:** `SitesList.test.tsx:132` finds the sparkline through the row's `polyline`, and checks `width` 88, `height` 24 and the `stroke-chart-1`/`stroke-chart-2` class; the moved component must keep those for a series without nulls. knip fails a file left behind, so the old path is moved, not copied.
- **Tests:** `src/test/setup.ts` stubs `ResizeObserver`; the sparkline needs no measuring (fixed size). Dashboard handlers answer 422 unless all five metrics are asked, so the timeseries in tests already carries every metric. A pending timeseries needs a handler that never answers (or answers late) for that test only; add it to `test/handlers.ts` if none exists.
- **Parallel work:** T40's spec may be written in another session during this build. It lives only as an untracked `docs/tasks/T40-*.md`; it is not part of this task's diff or its commit.

## Review
