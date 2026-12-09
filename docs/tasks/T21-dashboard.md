---
id: T21
title: Dashboard
mode: agent
status: done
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
- **Build progress (2026-12-09).** Tests written by `test-writer` (unit, component, `e2e/dashboard.spec.ts`, `e2e/stand.ts`, `src/test/dashboard.ts`). Implemented `features/dashboard/**`, `lib/format.ts`, the route, the shadcn popover, calendar and skeleton, and the CI `web` job. Vitest 192/192, typecheck, lint, build and size (dashboard 196.6 KB, login 140.3 KB, CSS 9.1 KB) and all 6 journeys are green. Next: docs, then review.
- **Build decisions.** `aggregateQuery` and `timeseriesQuery` take an optional third argument, the site's `timezone`: their `refetchInterval` is a function that reads the site's today at each schedule. The loader's prefetch passes none, and never polls. After its retries, `stats_unavailable` asks again every 10 s, so "Retrying…" stays true. The chart uses only `@visx/shape`, `scale`, `axis`, `curve` and `responsive`, and its tooltip is hand-written (no `@visx/tooltip` or `event`). The shadcn registry wrote `import { cn } from "cn"` and added the `cn` and `date-fns` packages; the imports now point at `@/lib/cn`, and both packages are gone. react-day-picker is 10.0.2, and the calendar typechecks against it. The custom range is written by an Apply button, with `resetOnSelect`. The empty state reads "No visitors in the last 30 days", "No visitors today", "No visitors from Nov 3 to Nov 10".
- **Review 1 (2026-12-09): 0 must-fix, 4 should-fix, 5 nits.** All four should-fixes are applied, each with a test first. The dashboard remounts per site (`key={site.id}`). Focus goes back to the picker after the custom range closes. Hours that span two days carry their day. A journey checks that the chart draws and reads with the keyboard. Vitest 195/195, the 6 journeys, size 196.7 KB. Next: the verifier.
- **Stand bug (lab-writer, 2026-12-09).** TanStack Router builds a match's search as `{ ...rawSearch, ...validatedSearch }`, so a key the schema left out came back from the URL: `?source=a;b` showed a chip and sent `filters=source==a;b` (a `422`), and a dropped `from`/`to` stayed in the URL. Two tests in `FilterBar.test.tsx` reproduced it. The fix: `dashboardSearch` writes every optional key, set to `undefined` when it's dropped. Vitest 197/197.
- **Stand problems 2 and 3 (lab-writer, 2026-12-09).** (2) With ClickHouse busy after a period change, the cards alternated between "Stats are busy. Retrying…" and the previous period's dimmed numbers. Each 10 s round's request clears the query's error, and the placeholder data hid the problem. `problemOf` now ignores placeholder data, and `useStatsProblem` stays `busy` through the next round's request. (3) Removing a chip dropped focus to `<body>`; focus now goes to the next chip, else the one before, else the `<h1>` (`tabIndex={-1}`). A test reproduced each first. Vitest 199/199, the 6 journeys, size 196.9 KB.

## Review
**Reviewer, 2026-12-09:** 0 must-fix, 4 should-fix, 5 nits; then, on the stand-bug fix, 0 must-fix, 0 should-fix, 3 nits.
1. [should-fix, fixed] `routes/_app/sites/$siteId/index.tsx`: after a site switch, `keepPreviousData` showed the old site's numbers under the new site's name; the dashboard now remounts per site (`key={site.id}`), and a SiteSwitcher test checks it.
2. [should-fix, fixed] `features/dashboard/DateRangePicker.tsx`: the popover has an anchor and no trigger, so closing it dropped focus to `<body>`; `onCloseAutoFocus` gives it back to the picker's button, and a test checks it.
3. [should-fix, fixed] `features/dashboard/VisitorsChart.tsx`: a two-day custom range gave two rows per hour label; hours that span two days now carry their day ("Nov 3, 03:00"), and a test checks it.
4. [should-fix, fixed] `e2e/dashboard.spec.ts`: nothing failed if the chart stopped drawing; the journey now checks the SVG, focuses the chart, presses End and reads the tooltip.
5. [stand bug, fixed] `features/dashboard/search.ts`: the router lays the validated search over the URL's raw params, so a dropped key came back (`?source=a;b` sent `filters=source==a;b` and got a 422); the schema writes every key, `undefined` when dropped. Two tests in `FilterBar.test.tsx` reproduce it.
6. [nit, left] `features/dashboard/CustomRange.tsx`: a default export, for `lazy()`; conventions section 4 asks for named exports.
7. [nit, left] `features/dashboard/CustomRange.tsx`: the calendar marks the browser's today, not the site's (`today={last}` would fix it).
8. [nit, left] `docs/frontend.md` section 3: `'unsafe-inline'` for styles is needed for sonner's injected `<style>`, not for Radix's style props, which go through the CSSOM.
9. [nit, left] `features/dashboard/StatsProblem.tsx`: a network failure reads "Couldn't load the numbers." where section 9 says "Can't reach Mieru".
10. [nit, left] `features/dashboard/queries.ts`: no test covers the 10 s rounds after `stats_unavailable`'s retries (the lab shows them).
11. [nit, left] `features/dashboard/DateRangePicker.tsx`: focus goes back to the picker even when the popover closed on a click outside it.
12. [nit, left] `features/dashboard/search.test.ts`: `toEqual` doesn't tell a missing key from an `undefined` one, so only the `FilterBar` tests pin "every key is written".
13. [nit, left] `docs/frontend.md` section 7: the rule behind item 5 is recorded only in a comment in `search.ts`.
14. [nit, left] `docs/frontend.md` section 4: still says the login page never downloads Recharts; section 4 isn't among the spec's allowed sections.

15. [stand, fixed] `features/dashboard/StatsProblem.tsx`: with ClickHouse busy after a period change, the cards alternated with the previous period's numbers; placeholder data no longer hides a problem, and busy holds through the next round (test in `StatCards.test.tsx`).
16. [stand, fixed] `features/dashboard/FilterBar.tsx`: removing a chip dropped focus to `<body>`; it now moves to the next chip, else the `<h1>` (test in `FilterBar.test.tsx`).

**Reviewer, on the stand fixes, 2026-12-09:** 0 must-fix, 2 should-fix, 4 nits.
17. [should-fix, fixed] `features/dashboard/StatsProblem.tsx`: nothing tested that placeholder data never hides a problem; `StatsProblem.test.ts` pins `problemOf`.
18. [should-fix, fixed] `features/dashboard/VisitorsChart.tsx`: "Show as table" came and went with each busy round; it shows only while the panel has no problem (test in `VisitorsChart.test.tsx`).
19. [nit, fixed] `features/dashboard/StatsProblem.tsx`: the busy hold belonged to the component and carried over to a new period's first load; it is now tied to the failure's `errorUpdatedAt`.
20. [nit, left] `features/dashboard/StatsProblem.tsx`: after a 500, each 60 s poll shows the previous numbers for about 3 s, through its retries, before the error comes back.
21. [nit, left] `features/dashboard/FilterBar.tsx`: `document.querySelector('h1')` takes the document's first `<h1>`.
22. [nit, left] `features/dashboard/FilterBar.test.tsx`: the move to the previous chip has no test.

**Reviewer, on items 17-19, 2026-12-09:** 0 must-fix, 1 should-fix, 3 nits.
23. [should-fix, fixed] `features/dashboard/StatsProblem.test.ts`: nothing pinned that the busy hold belongs to its failure; three `renderHook` tests do (holds through the round, never lent to another view, lets go on data). Vitest 207/207.
24. [nit, left] `features/dashboard/StatsProblem.tsx`: `errorUpdatedAt > busySince` compares two queries' times; `!==` would follow the latest busy failure.
25. [nit, left] `features/dashboard/StatsProblem.tsx`: the hold checks `isFetching`, which is false while a fetch is paused offline; `fetchStatus !== 'idle'` covers that.
26. [nit, left] `features/dashboard/VisitorsChart.test.tsx`: the busy test's window rests on timing alone; counting the handler's requests would pin it.
27. [nit, left, from the lab's stand] `features/dashboard/Dashboard.tsx`: with ClickHouse down after a period change, the progress bar and `aria-busy` come back during each retry round, since the previous view's data is placeholder again; the busy text stays steady.

**Verifier, 2026-12-09: NEED_HUMAN.** 1 pass (exit 0) · 2 pass · 3 pass · 4 pass · 5 pass · 6 pass · 7 pass · 8 pass (196.9 KB) · 9 human: not yet confirmed · 10 human: after the push · Scope clean · Test integrity clean. D1, D2 and D6 checks exit 0; D6 stays `passes: false` until T22.

**Done, 2026-12-09:** the developer followed the lab and confirmed 9 (the keyboard and 320 px) with `/task T21`. The tree was unchanged since the verifier, so its verdict stands with 9 confirmed: 1-8 pass. 10 (the PR's `web` check) is confirmed after the push. D1 and D2 pass; D6 waits for T22.
