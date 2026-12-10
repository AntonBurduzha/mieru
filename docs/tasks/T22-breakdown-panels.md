---
id: T22
title: Breakdown panels
status: build
features: [D3, D4, D6]
depends: [T21]
branch: t22-breakdown-panels
---

# T22 Breakdown panels

## Goal
A site owner sees what drives traffic: top sources, UTM tags, pages, entry and exit pages, countries, devices, browsers and OS, with 10 rows each and "Show more". They see how many visitors are on the site now, refreshed every 30 s. Clicking any row filters the whole dashboard through the URL.

## Context pack
- **Docs:**
  - `docs/frontend.md` section 6: queries, polling and retries, with the T22 rows.
  - Section 7: where state lives, and the search params.
  - Section 8: the dashboard diagram, `BreakdownPanel`, `RealtimeBadge`, formatting, visitor text.
  - Section 9: the states.
  - Section 10: testing, the stand, the journeys.
  - `docs/architecture/api.md` "Stats endpoints": the breakdown and realtime shapes, and the paging.
  - `docs/architecture/read-path.md` "Built in T19": the ordering metric per property, and the reader's total.
  - `docs/conventions.md` section 4 (TS and React style) and 6.8 (tests by agents).
- **Code to follow** (paths under `apps/web/src/`):
  - `features/dashboard/queries.ts`: the `queryOptions` factories, `refetchInterval`, `keepPreviousData`.
  - `features/dashboard/StatsProblem.tsx`: `useStatsProblem` and `StatsProblem`, for the busy and error states.
  - `features/dashboard/VisitorsChart.tsx`: the skeleton, the empty "No visitors <periodPhrase>", the problem branches.
  - `features/dashboard/FilterBar.tsx`: `filterLabel`, and how focus moves when a chip goes.
  - `features/dashboard/search.ts`: `withFilter`, `statsParams`, `FILTER_PARAMS`.
  - `features/dashboard/labels.ts`: `FILTER_LABELS`, `periodPhrase`.
  - `lib/format.ts`: `countryName`, `formatCompact`, `formatNumber`.
  - `routes/_app/sites/$siteId/index.tsx`: the loader starts queries without awaiting them.
  - `test/handlers.ts` (`aggregateHandler`, `StatsAnswer`), `test/dashboard.ts` (`renderDashboard`), `features/dashboard/polling.test.ts` (fake timers).
  - `apps/web/e2e/stand.ts` (`standUp`, `stats`, `checkPage`) and `apps/web/e2e/dashboard.spec.ts`.
- **Rules for this task:**
  - Server data comes only through the `queryOptions` factories in `queries.ts`. Response types come from `schema.d.ts`; none are written by hand.
  - A breakdown request takes `statsParams(search)`, plus `property` and `limit`. It sends no `metrics`, so the API answers with the metric that orders the rows: `visitors`, or `visits` for `entry_page` and `exit_page`.
  - Each panel fetches only its visible tab. The active tab is local `useState`, never in the URL.
  - A panel keeps its previous rows (dimmed, `aria-busy`) only when the view changes and the tab stays the same. A tab switch never shows the old tab's rows: `placeholderData` keeps the previous data only when the previous query asked for the same property.
  - Panels poll like the other stats (`refetchInterval` as in `queries.ts`).
  - Realtime polls every 30 s whatever the period, with `staleTime` 0 and no live region.
  - Text from visitors is rendered as text.
  - Panels are lists (`ul`/`li`), never `role="table"`: the chart's tests and journeys find its table by role.
  - A country's flag emoji is `aria-hidden`. `ZZ` shows "Unknown", with no flag.
  - The credit link goes to `https://db-ip.com`, with `rel="noopener noreferrer"` and `target="_blank"`.
  - `tabs.tsx` and `dialog.tsx` come from the shadcn CLI. `radix-ui` 1.8.4 already holds Tabs and Dialog, so the task adds no dependency; if the CLI wants one, stop and ask.
  - `renderDashboard` answers breakdown and realtime by default, so the existing dashboard tests keep passing: MSW fails any unhandled request.
  - The dashboard's size budget is 250 KB gzipped; it measured 196.9 KB at T21.

## Scope
- **In:**
  - the four panels with tabs, their loading, empty, error and busy states;
  - a row click that filters, and "Show more" in a dialog with paging;
  - the realtime badge;
  - country names and flags, and the "IP Geolocation by DB-IP" credit (CC BY 4.0) under the Countries panel;
  - the e2e journeys.

  Two decisions:
  - **Four panels**, as the diagram in frontend.md section 8 draws them: Sources, Pages, Countries, Devices. Sections 6 and read-path.md, which say three, are fixed to match.
  - **Axe** runs in the new `dashboard panels` journey, in both themes, and in `filter` after a row click. `focus` stays without it.
- **Out:**
  - a search box in the dialog: the API has none;
  - custom-property breakdowns (D5, after the MVP);
  - comparison with the previous period (D8);
  - the install guide for a site without data (T23);
  - links to referrers, and favicons (never).
- **Files allowed to change** (paths under `apps/web/` unless they start with `docs/`):
  - `src/features/dashboard/`: `queries.ts`, `queries.test.ts`, `polling.test.ts`, `Dashboard.tsx`, `DashboardHeader.tsx`, `index.ts`, `labels.ts`.
  - New in `src/features/dashboard/`: `panels.ts`, `RealtimeBadge.tsx`, `RealtimeBadge.test.tsx`, `BreakdownPanel.tsx`, `BreakdownPanel.test.tsx`, `BreakdownDialog.tsx`, `BreakdownDialog.test.tsx`.
  - `src/components/ui/tabs.tsx` and `src/components/ui/dialog.tsx` (new, from the shadcn CLI).
  - `src/lib/format.ts`, `src/lib/format.test.ts`.
  - `src/routes/_app/sites/$siteId/index.tsx`.
  - `src/test/handlers.ts`, `src/test/dashboard.ts`.
  - `e2e/dashboard.spec.ts`, `e2e/stand.ts`.
  - `docs/frontend.md`, `docs/architecture/read-path.md`, this spec, `docs/roadmap.md`, `docs/features.json`.

## Interfaces
- **`realtimeQuery(siteId)`:** the key `['realtime', siteId]`, `staleTime` 0, `refetchInterval` 30_000. It returns a number: the answer's `visitors`.
- **`breakdownQuery(siteId, params, property, timezone?)`:**
  - the key `['stats', siteId, 'breakdown', params, property]`;
  - `GET /api/v1/sites/{site_id}/stats/breakdown` with `{...params, property, limit: 10}`;
  - it returns `{ rows: { value: string; count: number }[]; nextPage: number | null }`;
  - `staleTime` 30 s, and it polls as the other stats do.
- **`breakdownPagesQuery(siteId, params, property)`:**
  - `infiniteQueryOptions` with the key `[...breakdownQuery's key, 'all']` and `limit: 100`;
  - `initialPageParam` 1, the next page from `nextPage`;
  - no polling.
- **`breakdownMetric(property)`:** `'visits'` for `entry_page` and `exit_page`, otherwise `'visitors'`.
- **`PANELS` in `panels.ts`:** the four panels, each `{ name, tabs: { property, label, noun }[] }`. The noun is the label in lower case unless given:
  - **Sources:** `source` "Sources"; `utm_source` "UTM sources"; `utm_medium` "UTM mediums"; `utm_campaign` "UTM campaigns". The tabs wrap at 320 px.
  - **Pages:** `page` "Pages"; `entry_page` "Entry pages"; `exit_page` "Exit pages".
  - **Countries:** `country` "Countries". It has one tab, so it shows an `<h2>` and no tablist.
  - **Devices:** `device` "Devices"; `browser` "Browsers"; `os` "OS", noun "operating systems".
- **`flagEmoji(code)` in `lib/format.ts`:** the pair of regional-indicator symbols, or `''` for `ZZ` and for anything that isn't two letters A-Z.
- **Components:**
  - `RealtimeBadge({ siteId })`, inside `DashboardHeader`.
  - `BreakdownPanel({ siteId, params, timezone, panel, periodPhrase, onFilter })`, where `onFilter` is `(property: FilterParam, value: string) => void`.
  - `BreakdownDialog`: its tab, the view's params, `onFilter`, and the open state.
- **Accessible names and text:**
  - A panel is a `section` named by its `name`.
  - A row is one button named `Add filter: <filterLabel(property, value)>`, with its count as the description (`aria-describedby`).
  - The column headers are `FILTER_LABELS[property]` and "Visitors", or "Visits" for entry and exit pages.
  - A bar's width is its count against the list's largest count, set through the `style` prop. The CSP allows that: `style-src` has `'unsafe-inline'`.
  - The badge reads "7 current visitors", or "1 current visitor".
  - The dialog's title is the tab's label.

## Acceptance criteria
The `test -- …` commands run `pnpm --dir apps/web test -- …`.

1. The header shows "N current visitors" from `/stats/realtime`, "1 current visitor" in the singular.
   - It asks again every 30 s, for every period, yesterday included.
   - A skeleton of the badge's size shows while it loads.
   - A failed first load shows no badge, and a failed poll keeps the last number.

   (auto: `test -- RealtimeBadge`)
2. The four panels and their tabs are those of `PANELS`. A tab shows up to 10 rows. Each row has its value, a bar sized against the largest row, and its count: compact, with the exact value in `title`. The column headers name the property and the metric. (auto: `test -- BreakdownPanel -t rows`)
3. Each panel asks only for its visible tab: `property`, the view's `period`, `from`, `to` and `filters`, `limit=10`, and no `metrics`.
   - A tab switch asks for the new property and shows a skeleton, never the old tab's rows.
   - A view change keeps the same tab's rows, dimmed, until the new ones arrive.
   - Panels poll every 60 s while the period includes today.

   (auto: `test -- BreakdownPanel -t requests`)
4. A panel's states:
   - an empty tab shows "No <noun> <periodPhrase>";
   - a failure shows "Couldn't load <noun>." with Retry;
   - a 503 shows "Stats are busy. Retrying…".

   A failed panel leaves the cards, the chart and the other panels working. (auto: `test -- BreakdownPanel -t states`)
5. Countries show the name from `countryName`, with an `aria-hidden` flag; `ZZ` is "Unknown", with no flag. Under the panel, "IP Geolocation by DB-IP" links to `https://db-ip.com`. (auto: `test -- BreakdownPanel -t countries && pnpm --dir apps/web test -- format`)
6. A row click sets its property's filter in the URL. It replaces any value the property had and keeps the other params, and the filter's chip appears. The next requests of the cards, the chart and every panel carry the filter. (auto: `test -- BreakdownPanel -t filter`)
7. "Show more" appears only when the first page has `next_page`. It opens a dialog titled by the tab's label: 100 rows a page, with "Load more" while `next_page` is set.
   - A row click in the dialog adds its filter and closes the dialog. Focus goes to the panel's active tab; on Countries, to its heading.
   - Escape closes the dialog and gives focus back to "Show more".

   (auto: `test -- BreakdownDialog`)
8. On a seeded site, the journey `dashboard panels` runs in both themes:
   - each panel's first tab shows the API's breakdown rows and counts;
   - the UTM campaigns tab shows "launch";
   - Countries shows the API's countries by name, and the credit link;
   - the badge shows the API's realtime count;
   - axe finds nothing;
   - at 320 px wide the page doesn't scroll sideways.

   (auto: `pnpm --dir apps/web test:e2e --grep "dashboard panels"`)
9. In the `filter` journey, a click on "Add filter: Source is Google" in the Sources panel sets `?source=Google`. The cards and the Countries panel then show the API's numbers with that filter. A country row adds a second chip, a reload keeps both, and axe finds nothing. (auto: `pnpm --dir apps/web test:e2e --grep filter`)
10. The size budgets hold, and frontend.md section 2 records "Measured at T22". (auto: `pnpm --dir apps/web build && pnpm --dir apps/web size`)

## Slices
1. **Realtime badge:** the header shows the live count. Criterion 1, and a realtime check in the `dashboard` journey.
   - Files: `queries.ts`, `RealtimeBadge.tsx`, `DashboardHeader.tsx`, `index.ts`, the route's loader, `handlers.ts` (`realtimeHandler`), `dashboard.ts` (the default), `stand.ts` (the `realtime` kind), `dashboard.spec.ts`, and the section 6 and 8 rows of `docs/frontend.md`.
   - About 220 lines.
2. **Panels and tabs:** the four panels show their rows. Criteria 2 and 3, and the `dashboard panels` journey for Sources, Pages and Devices.
   - Files: `queries.ts` (`breakdownQuery`, `breakdownMetric`), `panels.ts`, `BreakdownPanel.tsx`, `tabs.tsx`, `Dashboard.tsx`, the loader (it starts the four first tabs), `handlers.ts` (`breakdownHandler`), `dashboard.ts`, `stand.ts` (the `breakdown` kind), `dashboard.spec.ts`.
   - About 450 lines.
3. **States, countries and drill-down:** criteria 4, 5 and 6, and 9; also the journey's Countries check.
   - Files: `BreakdownPanel.tsx`, `format.ts` (`flagEmoji`), `Dashboard.tsx` (`onFilter`), `dashboard.spec.ts`, and `docs/frontend.md` section 9.
   - About 330 lines.
4. **Show more:** criteria 7 and 10.
   - Files: `queries.ts` (`breakdownPagesQuery`), `BreakdownDialog.tsx`, `dialog.tsx`, `BreakdownPanel.tsx`.
   - Docs: `docs/frontend.md` sections 2 (the measured sizes), 6, 8 and 10 (four panels, axe); `docs/architecture/read-path.md` ("four panels", 8 to 12 queries).
   - About 380 lines.

## Tests to write
- **Slice 1:** `RealtimeBadge.test.tsx` (fake timers, as in `polling.test.ts`), which proves criterion 1. In `e2e/dashboard.spec.ts`, the `dashboard` journey checks the badge against the API's realtime count.
- **Slice 2:**
  - `BreakdownPanel.test.tsx`, the groups `rows` and `requests`: criteria 2 and 3.
  - `e2e/dashboard.spec.ts`, the `dashboard panels` journey: criterion 8 without Countries.
- **Slice 3:**
  - `BreakdownPanel.test.tsx`, the groups `states`, `countries` and `filter`: criteria 4, 5 and 6.
  - `format.test.ts`, the `flagEmoji` cases.
  - The journey's Countries check, and the `filter` journey's row clicks: criteria 8 and 9.
- **Slice 4:** `BreakdownDialog.test.tsx`: criterion 7.

## Proof of done
- `scripts/check.sh web --full`: the journeys and the size budgets run only with `--full`. Every step passes.
- The D3, D4 and D6 feature checks exit 0. The D3 and D4 check runs the backend's `pytest -k "breakdown or realtime"` too; it needs `docker compose up -d`.

## Notes
**At gate 1:**
- **The seed** (`mieru.tools.seed`) makes:
  - 4 sources: `Direct`, `Google`, `news.example`, `newsletter`;
  - one set of UTM tags: `newsletter`, `email`, `launch`;
  - 6 pages;
  - the countries `NL`, `DE`, `US`, `UA` and `ZZ`;
  - 3 browsers, 5 OS and 3 devices.

  No list passes 10 rows, so "Show more" is proven by component tests only. Seeding more values would change a backend tool.
- **`BreakdownRow` in `schema.d.ts`** holds every property and metric as optional and nullable. Read `row[property]` and `row[breakdownMetric(property)]`.
- **The loader** starts realtime and the four panels' first tabs, so the page waits for nothing after its code loads. On a view change while a panel shows another tab, one request goes unused.
- **`--grep`:** Playwright matches it against the title path, so a test titled `dashboard panels: …` runs under D3's `--grep dashboard` as well.
- **shadcn:** `pnpm dlx shadcn add tabs dialog`, run in `apps/web` (`components.json`: style `radix-vega`, ui alias `@/components/ui`).
- **Bars and focus:**
  - Bars follow Plausible's list report: they are sized against the largest value. The panel then needs nothing from the aggregate, so a failed aggregate never breaks it.
  - A row click in the dialog moves focus by hand, as `FilterBar` does. The "Show more" button can vanish once the filtered list has 10 rows or fewer.

**Build progress**

## Review
