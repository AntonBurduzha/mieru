---
id: T21
title: Dashboard
mode: agent
status: build
features: [D1, D2, D6]
depends: [T19, T20]
branch: t21-dashboard
---

# T21 Dashboard

## Goal
A member opens `/sites/$siteId` and sees the five headline numbers and the trend chart for any period, in the site's timezone. The period, the custom dates, the chart's metric and the filters live in the URL, so a link or a reload brings back the same view. They can remove a filter and switch to another site. The breakdown panels, whose rows add filters by click, come in T22.

## Context to read
- `docs/frontend.md` sections 2, 4 and 6-10
- `docs/architecture/api.md` "Stats endpoints"; `read-path.md` "Buckets" (an hour's label carries its offset)
- `docs/conventions.md` sections 4 and 5 (`filters`)
- Patterns: `apps/web/src/features/sites/queries.ts` (query factories, `data()`); `src/routes/_app/sites/$siteId/index.tsx` (the loader, `notFound`); `src/routes/login.tsx` (`validateSearch` with `zod/mini`); `e2e/auth.spec.ts` (axe in both themes, `X-Real-IP`); the `backend` job in `.github/workflows/ci.yml` (ClickHouse through compose)

## Scope
- **In:**
  - Search params on `/sites/$siteId`, validated with `zod/mini`. `.catch()` falls back to the default, and `stripSearchParams` keeps defaults out of the URL. `period` defaults to `30d`, `from` and `to` come only with `custom`, `metric` defaults to `visitors`, and then the eleven filter params. A broken custom range (a date missing, `from` after `to`, more than 366 days) falls back to `30d`. A filter value containing `;`, or longer than 2,000 characters, is dropped, because the API's `filters` can't carry it.
  - The loader waits for the site (a 404 shows NotFound, as now). It starts the aggregate and timeseries fetches without waiting for them, so the data loads alongside the route's code and a period change never blocks navigation.
  - `DashboardHeader`: the domain as the `<h1>`; `SiteSwitcher`, a dropdown of `sitesQuery` with the current site marked; `DateRangePicker`, with the presets Today, Yesterday, Last 7 days, Last 30 days, This month, Last 12 months and "Custom range…". The custom range opens a popover with shadcn's Calendar, whose chunk loads only when the popover opens. The range is at most 366 days, nothing after the site's today, and it writes `period=custom&from&to`.
  - `FilterBar`: one chip per active filter ("Source is Google"; "Country is Germany" through `Intl.DisplayNames`). Its × button, named "Remove filter: Source is Google", removes the param.
  - `StatCards`: Unique visitors, Visits, Pageviews, Bounce rate, Visit duration. Each card is a button with `aria-pressed`, and a click sets `metric`. Compact numbers, with the exact value in `title`.
  - `VisitorsChart`, drawn with visx: an area chart of `metric`, with axes and a tooltip on hover and focus that gives the bucket and the exact value. No animation; colour from `--chart-1`. A "Show as table" / "Show as chart" toggle (`aria-pressed`, local state) swaps in a `<table>` of the same points.
  - States: on first load, skeletons of the final size. On a change, the previous data stays, dimmed (`keepPreviousData`), under a thin progress bar. When the period has no visitors, "No visitors in <period>". The cards and the chart each show their own error with "Retry". `stats_unavailable` shows "Stats are busy. Retrying…".
  - Polling: the stats refetch every 60 s while the period includes the site's today. That's every preset except `yesterday`, and `custom` when `to` is today or later. The site's today comes from `Intl` with `timeZone: site.timezone`, never from the browser's zone.
  - End-to-end journeys on the real stack, with ClickHouse data from the seed tool. CI's `web` job gets ClickHouse and its migrations.
- **Out:** breakdown panels, adding a filter by clicking a row, "show more" and the realtime badge (T22); the install guide on a site without events (T23); comparison arrows (D8, after the MVP); filter values that contain `;` (they need an escape in the API's syntax, after the MVP). D6 stays `passes: false` until T22 adds the row clicks its story needs.
- **Files allowed to change:**
  - `apps/web/src/features/dashboard/**` (new)
  - `apps/web/src/routes/_app/sites/$siteId/index.tsx`, `apps/web/src/routeTree.gen.ts`
  - `apps/web/src/lib/format.ts`, `apps/web/src/lib/format.test.ts` (new)
  - `apps/web/src/components/ui/popover.tsx`, `calendar.tsx`, `skeleton.tsx` (new, from the shadcn CLI)
  - `apps/web/src/styles.css` (tokens only), `apps/web/src/test/**`
  - `apps/web/e2e/dashboard.spec.ts`, `apps/web/e2e/stand.ts` (new)
  - `apps/web/package.json`, `apps/web/pnpm-lock.yaml`, `apps/web/pnpm-workspace.yaml`
  - `.github/workflows/ci.yml` (the `web` job only)
  - Docs: `docs/frontend.md` (sections 1, 2, 3, 7, 8, 10), `docs/architecture/decisions.md` (rows 75 and 76)

## Interfaces
- **`features/dashboard/search.ts`:** `dashboardSearch` (the schema), `type DashboardSearch`, `FILTER_PARAMS` (the eleven names, in the API's order), `toApiFilters(search): string | undefined` (`source==Google;country==DE`, in `FILTER_PARAMS` order; `undefined` with no filters), `statsParams(search)` (`{period, from?, to?, filters?}`), `withFilter(search, property, value)` and `withoutFilter(search, property)`. `index.ts` exports the last two for T22.
- **`features/dashboard/queries.ts`:** `aggregateQuery(siteId, params)` with the key `['stats', siteId, 'aggregate', params]`, and `timeseriesQuery(siteId, params)` with the key `['stats', siteId, 'timeseries', params]`. Both ask for all five metrics, so clicking a card needs no request. Both have `staleTime` 30 s, `placeholderData: keepPreviousData`, and `refetchInterval` from `pollInterval(params, today)`, which is `60_000` or `false`.
- **`lib/format.ts`** gains:
  - `formatPercent(41)` → `41%`;
  - `formatDuration(151)` → `2m 31s` (also `0s` and `1h 2m`);
  - `formatBucket(date)`: `2026-11-01` becomes day and month through `Intl` in UTC; `2026-10-25T03:00:00+03:00` becomes `03:00`, cut from the string and never moved to the browser's zone;
  - `countryName(code)` (`ZZ` → "Unknown");
  - `todayIn(timezone)` → `YYYY-MM-DD`, through `Intl` with `timeZone`.
- **Decisions:** row 75 is the chart library: visx, in place of Recharts through shadcn's `chart`. Row 76 is the custom range: shadcn's Calendar in a lazy chunk.

## Acceptance criteria
1. The search schema: defaults are stripped; a bad `period`, `metric` or date falls back; a broken custom range falls back to `30d`; a value with `;` or over 2,000 characters drops that filter; `toApiFilters` and `statsParams` give the API's parameters (auto: `pnpm --dir apps/web test src/features/dashboard/search.test.ts`).
2. Formatting: percent, duration, both kinds of bucket label in any browser zone (the test runs under `TZ=Pacific/Kiritimati`), country names, `todayIn` (auto: `pnpm --dir apps/web test src/lib/format.test.ts`).
3. The cards show the API's five numbers. A card click sets `metric`, and the chart follows. An error shows Retry on the cards or the chart alone. `stats_unavailable` shows "Stats are busy. Retrying…". A period without visitors shows "No visitors in <period>". "Show as table" lists every point (auto: `pnpm --dir apps/web test src/features/dashboard`).
4. The date picker writes `period`, plus `from` and `to` for a custom range, which can't go past the site's today. The filter bar removes a param. The switcher links every site (auto: as 3).
5. Polling runs only while the period includes the site's today (auto: as 3).
6. Journey `dashboard`: a verified user has a new site, seeded through `mieru.tools.seed`. For 30 days the cards show the API's aggregate. "Last 7 days" puts `period=7d` in the URL, and the table holds the API's day buckets; "Today" gives its hour buckets. The Pageviews card sets `metric=pageviews`. A reload keeps the view. Axe finds nothing, in light and dark (auto: `pnpm --dir apps/web test:e2e --grep dashboard`).
7. Journey `filter`: `?source=Google` shows the chip and the API's filtered numbers, which differ from the unfiltered ones. Removing the chip clears the param and brings the unfiltered numbers back (auto: `pnpm --dir apps/web test:e2e --grep filter`).
8. Types, lint, build and size: the dashboard stays within 250 KB, and frontend.md section 2 records the new numbers (auto: `pnpm --dir apps/web typecheck && pnpm --dir apps/web lint && pnpm --dir apps/web build && pnpm --dir apps/web size`).
9. The picker, the calendar, the cards, the chart's tooltip, the table toggle and the chips work with the keyboard alone and at 320 px (human: tab through the dashboard, then again at 320 px).
10. The `web` job passes in CI (human: after the push, the PR's `web` check is green).

## Tests to write
- `src/features/dashboard/search.test.ts`: criterion 1
- `src/lib/format.test.ts`: criterion 2
- `src/features/dashboard/StatCards.test.tsx`, `VisitorsChart.test.tsx`: criterion 3
- `DateRangePicker.test.tsx`, `FilterBar.test.tsx`, `SiteSwitcher.test.tsx`: criterion 4
- `polling.test.ts`: criterion 5
- MSW handlers for the stats endpoints, in `src/test/handlers.ts`
- `e2e/dashboard.spec.ts`: criteria 6 and 7 (titles start with `dashboard` and `filter`)

## Proof of done
- `docker compose up -d`, then `pnpm --dir apps/web test:e2e` runs every journey and passes.
- `pnpm --dir apps/web build && pnpm --dir apps/web size` prints the dashboard within 250 KB.

## Notes
- **Chart library, chosen at spec time (2026-12-09).** By bundlephobia, Recharts 3.11 costs about 100 KB gzipped for one area chart (Redux Toolkit, immer, d3), and the dashboard was already 165.9 KB of its 250 KB. visx 4.0 (`shape`, `scale`, `axis`, `group`, `responsive`, `tooltip`, `event`) costs about 30-40 KB, draws SVG that the CSS tokens theme directly, and accepts React 19. Also considered: uPlot (21 KB, canvas, an imperative API) and Chart.js (about 57 KB, canvas).
- **For the build (from spec time, 2026-12-09).** On npm now: `@visx/*` 4.0.0 (peer React `^18 || ^19`), react-day-picker 10.0.2. Before using them, check in Context7 which react-day-picker major shadcn 4.24's `calendar` expects, and visx's API. pnpm's one-day `minimumReleaseAge` may need entries in `pnpm-workspace.yaml`. Keep `zod/mini` (conventions section 4).
- **API facts.** `bounce_rate` is an integer percent and `visit_duration` whole seconds. The aggregate value is `results[metric].value`. Timeseries points carry only the metrics asked for. `month` is the whole calendar month (future days are zeros), and `12mo` ends with this month. `custom` over 366 days is `range_too_long`. A day bucket is `2026-11-01`, an hour bucket `2026-10-25T03:00:00+03:00`. The `filters` grammar has no escape: `parse_filters` splits on `;`, then on the first `==`.
- **The e2e stand.** Register, verify and log in the way `auth.spec.ts` does, through a helper in `e2e/stand.ts`, so `auth.spec.ts` stays untouched. Create the site with `page.request.post('/api/v1/sites')`; it needs an `Origin: http://localhost:3000` header for the api's CSRF check (`api/origin.py`). Seed with `uv run --directory ../backend python -m mieru.tools.seed --site-id <id> --events 400 --days 20`. The seed writes with `CLICKHOUSE_URL`, which comes from the repo's env file locally and from the job in CI. The expected numbers come from the API through `page.request`, never hard-coded, so old rows in a developer's ClickHouse can't break the test. With 400 events the numbers stay under 1,000, so the compact and exact forms match.
- **CI `web` job.** Add `CLICKHOUSE_READER_URL` (as in `backend`), `docker compose up -d --wait clickhouse` from the repo root, and `uv run python -m mieru.tools.ch_migrate` before Playwright. Replace the comment that says the api needs no ClickHouse.
- **Docs.** frontend.md section 1: the Charts row becomes visx, with the alternatives. Section 2: the budget line no longer names Recharts, plus the measured numbers. Section 3: the CSP's `'unsafe-inline'` for styles is still needed for Radix positioning; drop the shadcn chart as its reason. Section 8: the custom range uses the lazy Calendar. `eslint.config.js` keeps its `dangerouslySetInnerHTML` ban, since no chart file needs an exception any more.
- **Size.** `scripts/size.mjs` already measures `/sites/$siteId` as the entry chunk plus the route's chunks and their static imports. The lazy Calendar chunk isn't counted, because it isn't first-load JS.
- **The loader** awaits only `siteQuery`, as now. It starts the stats with `void queryClient.prefetchQuery(...)` from `loaderDeps` on the search params, so the old numbers stay on screen, dimmed, while the new ones load.
