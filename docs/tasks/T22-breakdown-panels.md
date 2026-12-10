---
id: T22
title: Breakdown panels
status: done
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
  - `src/features/dashboard/`: `queries.ts`, `queries.test.ts`, `polling.test.ts`, `Dashboard.tsx`, `DashboardHeader.tsx`, `index.ts`, `labels.ts`, and for the Fast Refresh split (developer's request at the test) `StatsProblem.tsx`, `StatCards.tsx`, `VisitorsChart.tsx`, `StatsProblem.test.ts` (renamed to `useStatsProblem.test.ts`).
  - New in `src/features/dashboard/`: `useStatsProblem.ts`.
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
  - **Sources:** `source` "Sources"; `utm_source` "UTM sources"; `utm_medium` "UTM mediums"; `utm_campaign` "UTM campaigns". Their nouns keep the capitals: "UTM sources", "UTM mediums", "UTM campaigns". The tabs wrap at 320 px.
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
The `test …` commands run `pnpm --dir apps/web test …`.

1. The header shows "N current visitors" from `/stats/realtime`, "1 current visitor" in the singular.
   - It asks again every 30 s, for every period, yesterday included.
   - A skeleton of the badge's size shows while it loads.
   - A failed first load shows no badge, and a failed poll keeps the last number.

   (auto: `test RealtimeBadge`)
2. The four panels and their tabs are those of `PANELS`. A tab shows up to 10 rows. Each row has its value, a bar sized against the largest row, and its count: compact, with the exact value in `title`. The column headers name the property and the metric. (auto: `test BreakdownPanel -t rows`)
3. Each panel asks only for its visible tab: `property`, the view's `period`, `from`, `to` and `filters`, `limit=10`, and no `metrics`.
   - A tab switch asks for the new property and shows a skeleton, never the old tab's rows.
   - A view change keeps the same tab's rows, dimmed, until the new ones arrive.
   - Panels poll every 60 s while the period includes today.

   (auto: `test BreakdownPanel -t requests`)
4. A panel's states:
   - an empty tab shows "No <noun> <periodPhrase>";
   - a failure shows "Couldn't load <noun>." with Retry;
   - a 503 shows "Stats are busy. Retrying…".

   A failed panel leaves the cards, the chart and the other panels working. (auto: `test BreakdownPanel -t states`)
5. Countries show the name from `countryName`, with an `aria-hidden` flag; `ZZ` is "Unknown", with no flag. Under the panel, "IP Geolocation by DB-IP" links to `https://db-ip.com`. (auto: `test BreakdownPanel -t countries && pnpm --dir apps/web test format`)
6. A row click sets its property's filter in the URL. It replaces any value the property had and keeps the other params, and the filter's chip appears. The next requests of the cards, the chart and every panel carry the filter. (auto: `test BreakdownPanel -t filter`)
7. "Show more" appears only when the first page has `next_page`. It opens a dialog titled by the tab's label: 100 rows a page, with "Load more" while `next_page` is set.
   - A row click in the dialog adds its filter and closes the dialog. Focus goes to the panel's active tab; on Countries, to its heading.
   - Escape closes the dialog and gives focus back to "Show more".

   (auto: `test BreakdownDialog`)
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
- Slice 1 tests: `RealtimeBadge.test.tsx` (10 tests, criterion 1, all red), the `dashboard` journey's `expectRealtime` (red). Helpers: `realtimeHandler` (422 on any query param), `renderDashboard`'s `realtime` option (default 7) and `realtimes`, the stand's `realtime` kind. The skeleton is found by `data-slot="skeleton"`; its size isn't testable in jsdom.
- Slice 1 code: `realtimeQuery` in `queries.ts` (+24), `RealtimeBadge.tsx` (25, a `<p>` with an `aria-hidden` dot in `bg-chart-2` and the text, `Skeleton h-5 w-36` while pending, nothing on a first-load error), `DashboardHeader.tsx` (badge between the domain and the date picker), `index.ts`, the loader starts realtime, frontend.md sections 6 and 8. Default retries. Checks: `check.sh web` green (217 tests), all 6 journeys pass.
- Slice 2 tests: `BreakdownPanel.test.tsx` (13 red: `rows` 7 for criterion 2, `requests` 6 for criterion 3; through `renderDashboard`, no imports of new source), the `dashboard panels` journey (red on the Sources rows). Helpers: `breakdownHandler` (pages by `limit`/`page`, count under `visits` for entry/exit pages, 422 on unknown property, any `metrics`, limit outside 1-100; async answers), `BREAKDOWN_ROWS` default and `breakdowns` in `renderDashboard`, the stand's `breakdown` kind. Builder contract: `section` (role region), row `li` > one button, `aria-describedby` text holds the compact count, `title` the exact one; one inline `style.width` % per row; `[data-slot="skeleton"]` and `aria-busy` inside the section; request keys exactly `statsParams` + `property`, `limit`.
- Slice 2 code: `breakdownQuery`, `breakdownMetric`, `Breakdown` types in `queries.ts` (~+52), `panels.ts` (45), `BreakdownPanel.tsx` (183), `tabs.tsx` (77, shadcn), `Dashboard.tsx` (+19, a `md:grid-cols-2` grid outside the cards' dimmed wrapper), `index.ts`, the loader starts the four first tabs. Checks: `check.sh web` green (230), all 8 journeys pass, `/sites/$siteId` 199.5 KB of 250. Decisions: tabbed panel `<section aria-label>`, Countries `aria-labelledby` + `<h2>`; the count span sits beside the button with `title`, the button's `aria-describedby` is `"<countId> <metricHeaderId>"`; skeleton = 5 `Skeleton`s in `div aria-busy`; placeholder list `ul aria-busy opacity-60`, kept only when `previousQuery?.queryKey[4] === property`. **shadcn CLI 4.24.1 misreads the utils alias `@/lib/cn`**: it writes `import { cn } from "cn"` and adds the npm package `cn` to package.json and the lockfile; the builder restored both and fixed the import. Left for slice 3: `onFilter` is a no-op, `periodPhrase` unused, no error/busy/empty branch (a failed query shows the skeleton), flags. Docs: section 6 still says three panels (slice 4).
- Slice 3 tests: `BreakdownPanel.test.tsx` +13 red (`states` 6, `countries` 3, `filter` 4; each `-t` selects only its group), `format.test.ts` +18 `flagEmoji` cases (uppercase A-Z only; red as "not a function", typecheck red on that file until the export exists), the `dashboard panels` Countries check (`expectCountries`, names from the browser's `Intl.DisplayNames`; red at the credit link) and the `filter` journey's row clicks (Google, then the first non-ZZ country, reload, axe; red at the first `toHaveURL`). No helper changes. Contract: empty text exactly `No ${noun} ${periodPhrase}`; failure through `useStatsProblem` + `StatsProblem`; the flag in its own element under an `aria-hidden` wrapper in the `li`, the name inside the button; the credit inside the Countries section, after the list (whole sentence or "DB-IP" as the link). The panels journey title had lost the space after `dashboard panels:` (not the test-writer's edit); slice 3's builder restores it.
- Slice 3 code: `BreakdownPanel.tsx` (+~50: in `TabRows` problem before empty before skeleton/list; empty `<p>` `h-40`; the flag a `<span aria-hidden>` inside the button before the name; `GeoCredit` `<p>` with "DB-IP" linked, in every state of the Countries branch), `flagEmoji` in `format.ts` (+14, `^[A-Z]{2}$`, not `ZZ`), `Dashboard.tsx` `onFilter` = `navigate({ search: prev => withFilter(prev, property, value) })`, the journey title's space back, frontend.md section 9. Checks: `check.sh web` green (261), `--grep "dashboard panels|filter"` 3 passed. For slice 4: the panel has no ref to its active tab; the Countries `<h2>` has a `useId` id; focus after a dialog row click needs a ref or `[role=tab][data-state=active]` inside the section, never "Show more".
- Slice 4 tests: `BreakdownDialog.test.tsx` (7 red in `show more`, criterion 7, red on the missing "Show more"; no helper changes). Contract: "Show more" only when the first page's `nextPage` is set; the dialog named by the tab's label; dialog requests send `limit=100` and always `page`, `page=1` included (the interface's `initialPageParam` 1); a row click focuses the active tab, or the Countries `<h2>` (needs `tabIndex={-1}`), through `onCloseAutoFocus` preventDefault; Escape keeps Radix's return to "Show more"; a filter must not remount the panel.
- Slice 4 code: `fetchBreakdown` + `breakdownPagesQuery` in `queries.ts` (~+45; `staleTime` 30 s, no polling, `enabled: open`), `BreakdownDialog.tsx` (145), `dialog.tsx` (140, shadcn; the CLI also wanted to overwrite `button.tsx` and add `cn`: both restored), `BreakdownPanel.tsx` (293: `useStatsProblem` lifted to the panel, a shared `BreakdownList` passed to the dialog as `renderRows`, refs, `<h2 tabIndex={-1}>`), frontend.md sections 2, 6, 8, 10, read-path.md. The dialog root is always mounted, only the trigger depends on `nextPage`; a row click closes, then calls `onFilter`; a failed "Load more" shows "Couldn't load more <noun>." Checks: `check.sh web` green (268), `/sites/$siteId` 202.0 KB of 250, `/login` 140.9 of 150, CSS 10.2 of 30; `--grep "dashboard panels|filter"` 3 passed.
- Full checks: `scripts/check.sh web --full` 5 ok (268 tests, sizes as above, 8 journeys).
- QA (`docs/learn/T22-qa.md`, scenarios S1-S8): no bugs against the spec. Criteria 1-7 and 9 proven on a stand in a worktree (api :8010, Vite :8011, `mieru_test`, Redis db 13); "Show more" through 120 pages inserted by SQL; a real 503 through a closed ClickHouse port; three breaks each turned a test red. Journeys and sizes not rerun there (they write to the dev database). Spec fixes after QA: the `test -- X` commands ran all 268 tests, now `test X`; the UTM tabs' nouns read "utm campaigns", now they keep the capitals (to the builder with the review). Open for review: realtime is re-asked on every view change (the loader reruns, `staleTime` 0; the API's 10 s cache absorbs it).
- Review: 1 must-fix (UTM nouns lower-cased), 2 should-fix (the loader re-asks realtime on every view change and on link hover, fix `staleTime: 'static'` in the loader; a row value with `;` can't filter, so render it as plain text), 2 nits (frontend.md:170's "seven requests" leaves out unused first-tab requests; the dialog can repeat a value across pages under a duplicate key). The three fixes went to one builder.
- Review fixes: each test-first. `panels.ts` (+4 −3, UTM nouns), the loader asks realtime with `staleTime: 'static'` (+4 −1; the badge keeps 0 and polls), `Row` renders a value with `;` as text titled `Can't filter by a value with ";"` (+17, panel and dialog), 3 new tests (271), frontend.md sections 6 and 8. Checks: `check.sh web` green, `--grep "dashboard panels|filter"` 3 passed.
- QA second pass: the three fixes proven again (S4 UTM texts, S1 realtime only on its poll and not on a view change or hover, S6 a `;` value as text in the panel and the dialog); breaks 4 and 5 each turn a test red. No new bugs. The reviewer isn't rerun: no fix was `(design)`.
- Verify: DONE. Criteria 1-10 pass; `check.sh web --full` 5 ok (271 tests, 8 journeys); D3, D4, D6 checks exit 0 (backend 75 passed). `diff-check.sh` flags every file as outside the list: it misreads the spec's nested list (paths under `apps/web/`); all are allowed. The `filter` journey was renamed and extended, not weakened.
- At the developer's test: Vite logged `Could not Fast Refresh ("problemOf" export is incompatible)` for `StatsProblem.tsx`, a T21 file that exported a component next to `problemOf` and `useStatsProblem`. Both moved, unchanged, to `useStatsProblem.ts` (conventions: one component per `PascalCase.tsx`, hooks in `useThing.ts`), the test renamed with them; `StatsProblem.tsx` keeps only the component.

## Review
- Lab: `docs/learn/T22-breakdown-panels.md`, scenarios 3.1-3.8; five proofs filled in from QA's third pass (Chrome request blocking and 3G through CDP).

**Reviewer, 2026-12-10:** 1 must-fix, 2 should-fix, 2 nits.
1. [must-fix, fixed] `apps/web/src/features/dashboard/panels.ts:27-29`: the UTM tabs' nouns were lower-cased ("No utm campaigns …"); they now pass "UTM sources", "UTM mediums", "UTM campaigns". A `states` test holds it.
2. [should-fix, fixed] `apps/web/src/routes/_app/sites/$siteId/index.tsx:50`: the loader re-asked `/stats/realtime` on every view change and on link hover; it now asks with `staleTime: 'static'`, and the badge keeps its 30 s poll. A RealtimeBadge test holds it.
3. [should-fix, fixed] `apps/web/src/features/dashboard/BreakdownPanel.tsx:262-268`: a value with `;` gave a filter button that did nothing (the API's `filters` can't escape `;`); such a row is now plain text titled `Can't filter by a value with ";"`, in the panel and the dialog. A `filter` test holds it.
4. [nit, left] `docs/frontend.md:170`: "seven requests" per view change leaves out the unused first-tab request of each panel left on another tab (up to four).
5. [nit, left] `apps/web/src/features/dashboard/BreakdownDialog.tsx:118`: on a period with today, a value can move from page 1 to page 2 between "Load more" clicks and show twice under a duplicate React key; fix by dropping repeated values when flattening.

**Verifier, 2026-12-10: DONE.** 1-7 pass (exit 0) · 8 pass (`dashboard panels`, both themes) · 9 pass (`filter`) · 10 pass (`/sites/$siteId` 202.0 KB of 250) · `check.sh web --full` 5 ok · D3, D4, D6 exit 0 · Scope clean (diff-check's flags misread the nested list) · Test integrity clean.

**Done, 2026-12-10.** The developer tested the app through the lab and confirmed the `human:` criteria. The verifier was not rerun after the `useStatsProblem.ts` move (the developer's call); its DONE above stands. D3, D4, D6 flipped to passing.
