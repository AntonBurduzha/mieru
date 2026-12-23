---
id: T38
title: Comparison and the sites table
status: build
features: []
depends: [T37]
branch: t38-comparison-sites-table
tier: standard
---

# T38 Comparison and the sites table

## Goal
A site owner sees how each number moved against the previous period: a change on every stat card, the previous period dashed on the chart, a trend and a change per site on `/sites`. "+ Add filter" filters the dashboard without hunting for a row.

## Context pack
- **Docs:** `docs/architecture/api.md` "Stats endpoints" (the parameters and errors the new `compare` joins); `docs/architecture/read-path.md` "Aggregate and timeseries", "The cache", "Limits and errors" (the queries, the key, the reader's 16-query cap); `docs/reference/backend-names.md` "Stats"; `docs/frontend.md` "Colour" (`--up`, `--down`, `--chart-2`), "Pieces", "Data layer", "State", "The dashboard", "Loading, empty and error states", "Testing"; `docs/conventions.md` "Backend layering", "Tests written by agents".
- **Code to follow:** `apps/backend/src/mieru/services/stats.py:37` (membership, parse, `compute`, `range_entry`, `cached`); `apps/backend/src/mieru/stats/queries.py:35` (`run` gathers the events and sessions queries; `metric_values`); `apps/backend/src/mieru/stats/periods.py` (pure date logic); `apps/web/src/pages/site/api/queries.ts` (`statsDefaults`, query keys); `apps/web/src/pages/site/ui/AreaChart.tsx` (visx, tooltip, keyboard); `apps/web/src/pages/sites/ui/SitesList.tsx` (a query per row, its own error and retry); `apps/web/src/test/dashboard.ts`, `src/test/handlers.ts` (MSW fixtures); `apps/web/e2e/stand.ts` (`standUp`, `seed`, `checkPage`).
- **Rules for this task:**
  - Layers: routes -> services -> `mieru.stats`; the period arithmetic and the change formulas are pure functions with unit tests. Time from `mieru.core.clock` only.
  - Every query keeps `site_id` from the server; the previous period is one more pair of the same queries, sent with the current ones through `asyncio.gather`.
  - `compare` is checked after the membership, like every parameter; without it every answer is byte-for-byte what it is today (`change: null`, no `comparison`).
  - The cache key gains `compare` and the previous bounds; a comparison is never served from a key built without it.
  - `apps/web/src/shared/api/schema.d.ts` is regenerated with `pnpm --dir apps/web api:types`, never edited.
  - Components use tokens, never raw colours: a good change in `--up`, a bad one in `--down`, always with its arrow; bounce rate down is good.
  - Stats requests take their parameters from `statsParams`; the chart metric and the Add filter menu's open state never reach the URL until a value is picked.
  - FSD: a page never imports another page; what two pages share moves down to `entities`.
  - Visitor text (filter values in the menu) is text, never HTML; a value holding `;` can't be picked.
  - Tests query by role and name; e2e numbers come from the API through `page.request`, never hard-coded. Never weaken or delete a test.
  - Every page keeps zero axe violations in both themes and no sideways scroll at 320 px.

## Scope
- **In:** `compare=previous_period` on aggregate and timeseries; the cards' change; the chart's previous period, legend, subtitle, tooltip and table column; `/sites` as a table with avatar, sparkline, visitors, change, the waiting row, the install callout and the site count; "+ Add filter".
- **Out:** comparison on breakdowns, "year over year" and a custom comparison range (not planned); CSV export and the Stats API (rest of D8, after the MVP, so D8 stays `passes: false`); a batch stats endpoint for `/sites` (measure first); password reset (T39); footer links (with the landing page).
- **Files allowed to change:**
  - `apps/backend/src/mieru/stats/periods.py`, `apps/backend/src/mieru/stats/metrics.py`, `apps/backend/src/mieru/stats/queries.py`, `apps/backend/src/mieru/services/stats.py`, `apps/backend/src/mieru/schemas/stats.py`, `apps/backend/src/mieru/api/routes/stats.py`
  - `apps/backend/tests/unit/stats/test_periods.py`, `apps/backend/tests/unit/stats/test_metrics.py`, `apps/backend/tests/unit/stats/test_cache.py`, `apps/backend/tests/integration/stats/test_aggregate.py`, `apps/backend/tests/integration/stats/test_timeseries.py`, `apps/backend/tests/integration/api/test_stats.py`
  - `apps/web/src/shared/api/schema.d.ts`, `apps/web/src/shared/lib/format.ts`, `apps/web/src/shared/lib/format.test.ts`
  - `apps/web/src/pages/site/**` (the `api`, `lib`, `model` and `ui` segments, their tests, `index.ts`)
  - `apps/web/src/pages/sites/**`, `apps/web/src/entities/site/**`, `apps/web/src/app/routes/_app/sites/$siteId/index.tsx`
  - `apps/web/src/test/dashboard.ts`, `apps/web/src/test/handlers.ts`
  - `apps/web/e2e/dashboard.spec.ts`, `apps/web/e2e/sites.spec.ts` (new), `apps/web/e2e/stand.ts`
  - `docs/architecture/api.md`, `docs/architecture/read-path.md`, `docs/reference/backend-names.md`, `docs/frontend.md`, `docs/product.md` (D8's row), `docs/roadmap.md`

## Interfaces
- **Query parameter** `compare` on `GET /sites/{id}/stats/aggregate` and `/timeseries`: `previous_period` or absent; any other value is FastAPI's `422`. Not on breakdown or realtime.
- **The previous period** (`mieru.stats.periods`, pure): `compared_until(dates, today) -> DateRange` is `DateRange(first, min(last, today))`; `previous_range(dates, today) -> DateRange | None` is the same number of days just before `first`, or `None` when it would start before 1970-01-01. So `30d` compares with the 30 days before, `today` with yesterday, `month` on Dec 23 (Dec 1-23) with Nov 8-30, a past custom range with the same length before it.
- **Aggregate:** `MetricValue.change: int | None`. With `compare`, the previous counts come from the previous range's UTC bounds cut to the same time of day as now when the period includes today (today at 14:37 compares with yesterday 00:00-14:37), so a running day isn't measured against a whole one. `mieru.stats.metrics.change(metric, current, previous, previous_visits) -> int | None`:
  - `visitors`, `visits`, `pageviews`, `events`: `round((current - previous) / previous * 100)`; `None` when `previous` is 0;
  - `bounce_rate`: `current - previous` in points; `visit_duration`: `current - previous` in seconds; both `None` when the previous period had no visits.
  - No `previous_range` (before 1970): every `change` is `null`.
- **Timeseries:** `TimeseriesOut.comparison: list[TimeseriesPoint] | None`, left out without `compare` (the route's `exclude_none`). The previous range's buckets, whole days, at the current interval, oldest first, zeros included, each with its own `date` and the metrics asked; paired with `results` by index, and shorter than `results` when the period runs past today. Hours across a clock change pair by index too.
- **Cache:** `range_entry(..., compare=...)` adds `"compare"` and the previous range's UTC bounds to the key parts; the TTL stays the current range's.
- **Web:**
  - `aggregateQuery` asks `compare=previous_period` and returns `{ totals: Totals, changes: Record<Metric, number | null> }`; `timeseriesQuery` asks it too and returns `{ points, comparison: TimeseriesPoint[] }` (empty without one). Same keys as today.
  - `StatCards`: the delta under or beside the value: an arrow (`aria-hidden`), `12%`, `3 pts` or `8s` (`formatDuration` of the absolute difference), in `--up` or `--down` by direction and metric; 0 is `0%` muted with no arrow; `null` shows nothing. Each card's accessible name ends with the change ("Visitors 8.4k, up 12% on the previous period").
  - `VisitorsChart`: heading "Visitors per day · compared with the previous 30 days" (`comparisonPhrase`: "yesterday" for `today`, "the day before" for one other day, else "the previous N days" with N the comparison's days); a legend "This period" (solid `--chart-1`) and "Previous period" (dashed `--chart-2`) left of "Show as table", chart mode only; `AreaChart` takes `previous?: number[]` and draws it as a dashed line under the period, the y scale covering both; the tooltip adds `prev 330` and the live region "previous 330"; the table adds a "Previous" column (blank past the comparison's end). No comparison: no legend, no suffix, no dashed line.
  - `FilterBar` always shows (the "Filters" label and the chips, then "+ Add filter"): a `DropdownMenu` of the properties not yet filtered, by `FILTER_LABELS`, each a submenu that loads the property's first 100 values under the current view (`filterValuesQuery(siteId, params, property)`, key `['stats', siteId, 'breakdown', params, property, 'values']`) with "Loading…", "No values", "Couldn't load values" items; picking one calls `withFilter`. A value holding `;` is a disabled item. With every property filtered, the button is gone.
  - `verifyQuery` and `VERIFY_TIMEOUT_MS` move to `entities/site` (same key), for both pages.
  - `/sites`: an `<h1>` "Sites", the subheading "Visitors in the last 30 days", "Add a site" (primary, with a plus) and a `<table>`: a letter avatar (the domain's first letter on `--tint`), the domain as the row's link (the whole row clicks), a 30-day `Sparkline` (plain SVG polyline, 88 x 24, `--chart-1`, `--chart-2` when the change is down, `aria-hidden`), visitors (compact, exact in `title`), the change (as on the cards), a chevron. Per row, `siteSummaryQuery` (aggregate `period=30d&metrics=visitors&compare=previous_period`) and `siteTrendQuery` (timeseries `period=30d&metrics=visitors`); a row with 0 visitors asks `verifyQuery` once (no polling here), and `false` makes it "Waiting for the first event" (grey, a dashed globe instead of the avatar) plus, under the table, one callout per such site: "<domain> hasn't sent an event yet", "Add the snippet to the site's `<head>`, then open a page.", and "Install the snippet" linking to `/sites/$siteId`. A failed row keeps "Visitors unavailable" with "Retry". Under 640 px the trend and chevron columns hide. The footer's end slot reads "4 sites · each counted in its own timezone" ("1 site").

## Acceptance criteria
1. The previous period follows `previous_range` and `compared_until` for every period, a month mid-way, a past custom range and a range starting at 1970-01-01 (auto: `uv run --directory apps/backend pytest tests/unit/stats/test_periods.py -k previous`)
2. `change` gives a whole percent for counts, points for bounce rate and seconds for visit duration, and `None` for a previous count of 0 or no previous visits (auto: `uv run --directory apps/backend pytest tests/unit/stats/test_metrics.py -k change`)
3. With rows seeded in two periods, `compare=previous_period` fills each metric's `change` with the expected value, today compares with yesterday up to the same time, and without `compare` every `change` is `null` (auto: `uv run --directory apps/backend pytest tests/integration/stats/test_aggregate.py -k compare`)
4. With `compare`, the timeseries carries `comparison`: the previous range's buckets with their own dates, zeros included, shorter for a month mid-way; without it the key is absent (auto: `uv run --directory apps/backend pytest tests/integration/stats/test_timeseries.py -k compare`)
5. `compare=yesterday` is a `422`; a foreign site with `compare` is a `404`; a compared answer and a plain one never share a cache entry (auto: `uv run --directory apps/backend pytest tests/integration/api/test_stats.py tests/unit/stats/test_cache.py -k compare`)
6. Each stat card shows its change with the right arrow, unit and colour, bounce rate down in `--up`, 0 muted, `null` absent, and says it in its accessible name (auto: `pnpm --dir apps/web test -- src/pages/site/ui/StatCards.test.tsx`)
7. The chart's heading names the comparison, the legend shows in chart mode, the table has a "Previous" column, and with no comparison none of them shows (auto: `pnpm --dir apps/web test -- src/pages/site/ui/VisitorsChart.test.tsx`)
8. "+ Add filter" lists the unfiltered properties, loads a property's values, and picking one adds its filter to the URL; a `;` value is disabled; loading, empty and error items show (auto: `pnpm --dir apps/web test -- src/pages/site/ui/FilterBar.test.tsx`)
9. `/sites` shows a row per site with its avatar, sparkline, visitors and change, a site without events as "Waiting for the first event" with its callout, a failed row with "Retry", and the site count in the footer (auto: `pnpm --dir apps/web test -- src/pages/sites`)
10. On the real stack: the dashboard's 7-day cards show the API's change, the legend and the "Previous" column show, "+ Add filter" filters by a source, and `/sites` shows the seeded site's numbers and a new site waiting, axe-clean in both themes and at 320 px (auto: `pnpm --dir apps/web test:e2e -- dashboard.spec.ts sites.spec.ts`)
11. The cards, the dashed line, the legend, the sites table and the Add filter menu match the T37 design in both themes, at 1280 and 320 px (human: log in as the test user, open the dashboard on Last 7 days and Last 30 days, hover the chart, open "+ Add filter", then `/sites`, in light and dark)

## Slices
1. **Backend comparison:** `compare=previous_period` fills `change` and `comparison`, cached apart. Criteria 1-5. Files: the backend files and tests above, `schema.d.ts` (regenerated), `src/test/handlers.ts` if the types demand it, `docs/architecture/api.md`, `read-path.md`, `docs/reference/backend-names.md`, `docs/product.md`. About 380 lines.
2. **Dashboard comparison:** the cards' change, the chart's dashed previous period, legend, heading, tooltip and table column. Criteria 6, 7, 10 (the dashboard part). Files: `pages/site/api/queries.ts`, `lib/labels.ts`, `ui/StatCards.tsx`, `ui/VisitorsChart.tsx`, `ui/AreaChart.tsx`, `ui/Dashboard.tsx`, their tests, `src/test/dashboard.ts`, `handlers.ts`, `shared/lib/format.ts`, `e2e/dashboard.spec.ts`, `docs/frontend.md`. About 400 lines.
3. **Add filter:** the menu and its values query. Criteria 8, 10 (the filter part). Files: `ui/FilterBar.tsx`, its test, `api/queries.ts`, `ui/Dashboard.tsx`, `e2e/dashboard.spec.ts`, `docs/frontend.md`. About 300 lines.
4. **Sites table:** `/sites` as the table, `verifyQuery` moved to `entities/site`. Criteria 9, 10 (the sites part), 11. Files: `pages/sites/**`, `entities/site/**`, `pages/site/api/verify.ts` (removed), `pages/site/index.ts`, `ui/InstallCheck.tsx`, the `$siteId` route, `handlers.ts`, `e2e/sites.spec.ts`, `e2e/stand.ts`, `docs/frontend.md`. About 400 lines.

## Tests to write
- **Slice 1:** `tests/unit/stats/test_periods.py::test_previous_*` (each period, month mid-way, past custom, 1970): 1. `tests/unit/stats/test_metrics.py::test_change_*`: 2. `tests/integration/stats/test_aggregate.py::test_compare_*` (seeded in both periods, today against yesterday at the same hour, without compare): 3. `tests/integration/stats/test_timeseries.py::test_compare_*`: 4. `tests/integration/api/test_stats.py::test_compare_*` (422, 404) and `tests/unit/stats/test_cache.py::test_compare_*` (distinct keys): 5.
- **Slice 2:** `StatCards.test.tsx` (arrow, unit, colour class, bounce rate inverted, 0, null, accessible name): 6. `VisitorsChart.test.tsx` (heading phrase per period, legend, "Previous" column, no comparison): 7. `labels.test.ts` or `format.test.ts` for `comparisonPhrase` and the delta text. `e2e/dashboard.spec.ts`: the 7-day cards' change against `page.request` with `compare=previous_period`, the legend, the column: 10.
- **Slice 3:** `FilterBar.test.tsx` (properties listed minus the filtered ones, values loaded, a pick writes the URL, `;` disabled, loading, empty, error, no button with all eleven filtered): 8. `e2e/dashboard.spec.ts` filter journey: one filter through "+ Add filter": 10.
- **Slice 4:** `pages/sites/ui/SitesList.test.tsx` (row cells, change, sparkline present, waiting row and callout, no verify call for a site with visitors, failed row with Retry, footer count, empty state kept): 9. `e2e/sites.spec.ts`: a stood-up site's visitors and change from the API, a second site waiting with its callout, axe in both themes, 320 px: 10.

## Proof of done
- `pnpm --dir apps/web api:types && git diff --exit-code apps/web/src/shared/api/schema.d.ts`: exit 0, the committed client matches the API.
- `pnpm --dir apps/web build && pnpm --dir apps/web size`: every budget holds; the new sizes go into `docs/frontend.md` "Last measured".

## Notes
- **No debug lab** (the developer's choice, as at T37): Build step 6 is skipped. `qa` still proves the build on a stand and keeps its notes; the run's end block lists what it proved instead of a lab. The T37 design reference lives in the developer's private files; the orchestrator passes its path in each agent's prompt.
- **Backend findings.** The timeseries route has `response_model_exclude_none=True`, so `comparison=None` drops out by itself; the aggregate route doesn't, so `change: null` stays in its answer. `Scope(site_id, timezone, start, end, filters)` takes UTC instants, so the aggregate's same-time-of-day previous window is a `Scope` with shifted instants: give `queries` a bounds-based path rather than faking a `DateRange`. The sessions row is `(visits, bounces, seconds)`, so the previous period's visits come with it; when only event metrics are asked, no sessions query is sent and none is needed. `MetricValue.change` is `float | None` with a "null until the comparison" comment today; both change.
- **Web findings.** The `$siteId` route's loader prefetches `aggregateQuery` and `timeseriesQuery`: the keys stay, the returned shapes change, so the loader needs no edit beyond types. `src/test/dashboard.ts` answers 422 unless all five card metrics are asked; its handlers must accept `compare` and serve `change` and `comparison`. `FilterBar` returns `null` with no filters today: it now always renders, so a test asserting the bar's absence changes with the spec (report it, don't silently rewrite it). `shared/ui/dropdown-menu.tsx` already exports `DropdownMenuSub`, `DropdownMenuSubTrigger`, `DropdownMenuSubContent`. The footer's end slot is `font-mono text-xs` (`app/layout/Footer.tsx:15`, not an allowed file): the sites count sets its own `font-sans` if the design needs it.
- **e2e.** `standUp` seeds 400 events over 20 days, so `30d`'s previous period is empty (`change: null`): prove the cards' change on `7d`. A second site for `sites.spec.ts` comes from `POST /api/v1/sites` with no seed.
- **Risk.** With the comparison, one dashboard load can send about 17 ClickHouse queries against the reader's `max_concurrent_queries_for_user` 16; the dashboard retries `503`. `qa` watches for a `stats_unavailable` on a cold load; raising the cap is an ops change outside this task.
- **Versions:** `@tanstack/react-query` 5.108.7, `@visx/shape` 4.0.0, `radix-ui` 1.8.4, `lucide-react` 1.89.0.

**Build progress**

## Review
