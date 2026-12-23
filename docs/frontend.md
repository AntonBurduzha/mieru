# Mieru: frontend

> The design of the dashboard app: how it is built, served, structured and tested, and the quality bar it must meet. The backend it talks to is in [architecture/](architecture/README.md); names and code style are in [conventions.md](conventions.md) sections 3 and 4, and the folders in [reference/layout.md](reference/layout.md).

---

## 1. Summary

A **React single-page app built with Vite**, served as static files by Caddy on the same origin as the API. Routing and URL state come from **TanStack Router**, server data from **TanStack Query** over a client typed from the API's OpenAPI schema, UI from **shadcn/ui** (Radix primitives, Tailwind), and the chart from **visx**, SVG primitives over d3's scales and shapes.

| Decision | Choice | Main alternative | Why |
|---|---|---|---|
| Rendering | Vite SPA, static files | Next.js | Everything is behind login and live, so server rendering buys nothing. No Node container, the simplest deploy, one build for every environment |
| Router | TanStack Router, file-based | React Router | Typed routes and schema-validated search params. Filters and period live in the URL (D6), so URL parsing must be typed, not hand-written |
| Server state | TanStack Query | Router loaders only | Caching, polling, deduplication and background refresh, all needed by a live dashboard |
| API client | `openapi-typescript` + `openapi-fetch` | Hand-written types; a generated SDK | Types come from the backend's real schema, and CI fails when they drift. A thin `fetch` wrapper, no runtime code generator |
| UI | shadcn/ui on Radix, Tailwind v4 | Mantine | Accessible primitives, components owned in the repo, small bundle, theming by CSS variables |
| Charts | visx (`shape`, `scale`, `axis`, `curve`, `responsive`) | Recharts via shadcn `chart`; uPlot; Chart.js | One area chart: about 30 KB gzipped against Recharts' 100 KB, SVG that the CSS tokens theme, and a canvas (uPlot, Chart.js) that the tokens and a screen reader can't reach ([decision 75](architecture/decisions.md)) |
| Forms | React Hook Form + Zod | TanStack Form | A handful of forms; the most common pairing, and shadcn's form fields are built for it |

---

## 2. Quality bar

Top bar means measurable targets. Each one is checked in CI or before launch.

**Performance**

| Metric | Target | Checked by |
|---|---|---|
| JS on first load, login page | ≤ 150 KB gzipped | CI size check (`pnpm --dir apps/web size`) |
| JS on first load, dashboard | ≤ 250 KB gzipped, the chart included | CI size check |
| CSS | ≤ 30 KB gzipped | CI size check |
| LCP, dashboard with data | ≤ 2.0 s at p75 | Lighthouse CI on every PR, on five pages (`pnpm --dir apps/web lighthouse`, section 10); real users' browsers through Faro, with a Grafana alert past the target (section 11) |
| INP | ≤ 100 ms at p75 | Faro, as above; in the lab, Lighthouse's Total Blocking Time ≤ 200 ms stands in for it, since INP needs a real user's input |
| CLS | ≤ 0.05 | as LCP; skeletons have fixed sizes |

These are starting budgets. A budget may go down, and it goes up only through a reviewed decision.

**Measured at T21** (`pnpm --dir apps/web size`: the entry chunk, the route's lazy chunks and those of its layouts, and their static imports, gzipped at level 9): `/login` 140.3 KB, `/sites/$siteId` 196.9 KB, CSS 9.1 KB. Most of the login page is React, the router and the query client, plus the dashboard's search schema, which the router keeps in the entry chunk with the route tree; the full `zod` would add about 18 KB, so schemas use `zod/mini` ([conventions.md](conventions.md) section 4). The dashboard's own chunk, visx included, is about 29 KB. The custom range's calendar (react-day-picker, about 22 KB) is a lazy chunk that loads when its popover opens, so it isn't first-load JS.

**Measured at T22**: `/login` 140.9 KB, `/sites/$siteId` 202.0 KB, CSS 10.2 KB. The four breakdown panels, their tabs, the realtime badge and the "Show more" dialog added about 5 KB to the dashboard.

**Measured at T23**: `/login` 141.3 KB, `/sites/$siteId` 203.1 KB, CSS 10.2 KB. The install guide (`InstallCheck`) lands in the dashboard's budget and added about 1 KB. `/sites/new` is its own lazy chunk (1.4 KB gzipped, the form's libraries shared with the auth pages) and has no budget row.

**Measured at T30**: `/login` 141.8 KB, `/sites/$siteId` 203.6 KB, CSS 10.2 KB. `shared/lib/faro.ts` and its start in the root route and the error page added about 0.5 KB to every page. The Faro Web SDK itself, with `shared/lib/faro-start.ts` (its config and `beforeSend`), is one lazy chunk, `faro-start-*.js`, of about 41 KB gzipped (122 KB raw), reached only through a dynamic `import()` after the first render, so it isn't first-load JS and has no budget row (section 11).

**Lighthouse at T30** (`pnpm --dir apps/web lighthouse` on a Mac, the desktop preset, each page's median of three runs): LCP and FCP 0.25 s on every page (`/login`, `/register`, `/sites`, `/sites/new`, and `/sites/$siteId` with its 400 seeded events, where the LCP element is the site's heading), TBT 0 ms, CLS 0 except the dashboard's 0.01. The desktop preset simulates a fast network and an unthrottled CPU against the local preview, so these numbers say the budgets hold with room, not what real users see; Faro measures that.

**Accessibility:** WCAG 2.2 AA. Every page works with the keyboard alone, at 320 px width, at 200% zoom, with `prefers-reduced-motion` and in both themes. Zero axe violations in the end-to-end tests.

**Reliability:** no blank screens. Every request has a loading, empty and error state (section 8), and a failed panel never takes down the page.

---

## 3. Rendering and deploy

**Build.** `vite build` writes `apps/web/dist/`: `index.html` plus content-hashed files in `dist/assets/`. Then `scripts/precompress.mjs` writes a `.gz` copy, at level 9, beside every `.html`, `.js`, `.css` and `.svg` file outside `dist/.vite/` (`pnpm build:dist` runs both; `pnpm build` checks the types first). Caddy serves the copies directly (`file_server { precompressed gzip }`).

**One build for every environment.** Anything that differs between local and production (the ingest URL shown in the snippet, for example) comes from the API at run time, or from the page's own origin. The one build-time value is `VITE_GIT_SHA`, the commit Faro reports as the app's version (`dev` when unset); it differs between commits, never between environments. It goes into `index.html` only, as `<meta name="mieru-version" content="%VITE_GIT_SHA%">`, which `vite build` fills in, and `shared/lib/faro-start.ts` reads at run time (`dev` when the tag is missing, empty or still the placeholder). Never into the JS: a chunk holding it would change its hash with every commit, and the entry names its lazy chunks by their hashes, so the entry and every route chunk would follow. As built, two builds with different `VITE_GIT_SHA` differ in `index.html` alone, which is served `no-cache`, so a backend-only deploy leaves every cached asset valid. The Faro collector URL is a constant in `shared/lib/faro.ts`: it is public in every browser anyway.

**Serving** (Caddy, `mieru.example`)

| Path | Served | Cache |
|---|---|---|
| `/api/*` | proxied to `api` | per response |
| `/assets/*` | static, hashed names | `public, max-age=31536000, immutable` |
| `/theme-init.js`, `/favicon.svg` | static | `public, max-age=3600` |
| anything else | `try_files {path} /index.html` (client-side routes) | `no-cache` on `index.html`, so every load picks up a new deploy |

**Deploy.** CI builds a small `mieru-web` image that carries `dist/`. Each deploy runs it once as a one-off container that installs the release into `/opt/mieru/web`: hashed assets into one shared folder, never overwritten, and the release switched with one atomic rename of `current`; files over 30 days old are pruned. The details: [architecture/deployment.md](architecture/deployment.md), "The web install" and "The web image" ([decisions 73 and 74](architecture/decisions.md)).

Old assets stay around on purpose: a tab opened before a deploy still loads its old lazy chunks. If a chunk is missing anyway, the app listens for Vite's `vite:preloadError` event and reloads the page once.

**Headers** on the dashboard host (set by Caddy; the rest of the list is in [conventions.md](conventions.md) section 7.5):

```text
Content-Security-Policy: default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline';
  img-src 'self' data:; font-src 'self';
  connect-src 'self' https://faro-collector-prod-eu-west-8.aws-eu-west-3-0.grafana.net;
  object-src 'none'; base-uri 'self'; form-action 'self'; frame-ancestors 'none'
```

- `script-src 'self'` with no exceptions: the Vite build has no inline scripts, and the theme script (section 7) is a file. Scripts are where the real risk is.
- `style-src` allows `'unsafe-inline'` because Radix positions its menus and popovers with inline styles, and the chart's tooltip is placed the same way. Injected CSS is a much smaller risk than injected script.
- `connect-src` adds the host of Grafana Cloud's Faro collector, the one origin besides the app's own that the dashboard sends to (section 11). It is the host of Terraform's `faro_collector_url`; until the first apply prints that, it is worked out from the stack's region (`ops/README.md` section 18, "The collector URL"). Faro's code is a chunk of the build, so `script-src` stays `'self'`. A blocked send fails quietly.

**Browsers:** Vite's default target, the "widely available" web baseline. No polyfills.

**Local development.** `pnpm --dir apps/web dev` starts Vite on port 3000 (the `APP_BASE_URL` in `.env.example`) and proxies `/api` to `localhost:8000`. The browser sees one origin, as it does in production, so cookies and the API's Origin check behave the same.

---

## 4. Routes

File-based routes (`src/app/routes/`), turned into a typed route tree (`src/app/routeTree.gen.ts`) by the TanStack Router Vite plugin. A route file holds the route's options (`beforeLoad`, `loader`, `validateSearch`) and renders one component from a page's `index.ts` (section 8); a page reads its route's params and loader data through `getRouteApi`. `autoCodeSplitting` gives each route its own chunk, so the login page never downloads the chart. Links preload on hover and focus (`defaultPreload: 'intent'`).

| Path | Page | Access | Scope |
|---|---|---|---|
| `/login` | Log in | public | MVP |
| `/register` | Sign up | public | MVP |
| `/verify-email?token=` | Confirms the email, then continues to the app | public | MVP |
| `/` | Redirects to the only site's dashboard, or to `/sites` | logged in | MVP |
| `/sites` | List of sites, with a visitor count for each | logged in | MVP |
| `/sites/new` | Add a site: domain and timezone, then on to the site's page. "Add a site" links to it from `/sites`, next to the `<h1>` and in the empty state. An unverified user sees "Verify your email to add a site" and no form | logged in; the form only when verified | MVP (T23) |
| `/sites/$siteId` | The dashboard, or, for a site without events, the install guide: the snippet and the "is it installed?" check (T23) | member of the site | MVP |
| `/sites/$siteId/settings` | Domain, timezone, snippet, delete | member of the site | after MVP |
| `/settings` | Account: email, verification status, log out; changing the password comes after the MVP | logged in | MVP |
| `/share/$slug` | Public read-only dashboard | public | after MVP |
| `/settings/billing`, `/settings/notifications`, `/sites/$siteId/goals` | | logged in | after MVP |

A pathless layout route `_app` wraps every logged-in page: it checks the session and renders the app shell (header, site switcher, account menu). Each route sets `document.title`. After a navigation, focus moves to the page's `<h1>` so screen readers announce the new page.

---

## 5. Auth flow

The session is an `HttpOnly` cookie that JavaScript never sees (design: [architecture/api.md](architecture/api.md), "Auth model"). The app only ever asks the API "who am I?".

```mermaid
sequenceDiagram
    autonumber
    actor U as User
    participant B as Browser (React app)
    participant A as api (same origin, via Caddy)
    U->>B: open /sites/12?period=7d
    B->>A: GET /api/v1/me (the browser adds the cookie)
    alt valid session
        A-->>B: 200 with user, organization, verified flag
        B-->>U: the dashboard
    else no session or expired
        A-->>B: 401 unauthorized
        B-->>U: /login?redirect=/sites/12?period=7d
        U->>B: email and password
        B->>A: POST /api/v1/auth/login
        A-->>B: 200 with the /me body, and Set-Cookie mieru_session (HttpOnly, Secure, SameSite=Lax)
        B-->>U: back to /sites/12?period=7d
    end
```

- **Guard.** `_app`'s `beforeLoad` reads `meQuery` through `queryClient.query({ ...meQuery, staleTime: 'static' })`: the cached user, or a fetch when there is none. On a 401 it throws `redirect({ to: '/login', search: { redirect: location.href } })`. Login puts its answer, the `/me` body, into the cache, so the guard asks nothing after it.
- **Redirect target.** It is used only if it starts with `/` and not `//`, so the login page can't become an open redirect.
- **Session ends elsewhere** (logout in another tab, expiry): the API client's middleware sees a 401 on any request but `/api/v1/auth/*` (a wrong password is the login form's to show), and calls the handler `main.tsx` registers (`sessionExpired`): it clears the query cache and goes to `/login` with the current page as the redirect.
- **Logout:** `POST /auth/logout`, then `queryClient.clear()`, then `/login`.
- **Unverified users** can use the app but can't add sites: `/sites/new` reads `email_verified` from `meQuery` and shows "Verify your email to add a site" instead of the form (the API would answer 403). A banner says to verify by the emailed link; a "resend the email" button needs an endpoint the API doesn't have yet (after the MVP).
- **Verifying.** The emailed link opens `/verify-email?token=`, which posts the token only when "Confirm" is clicked, never on load: mail scanners open links to check them, and would verify the account for whoever got the link ([decision 72](architecture/decisions.md)). Verifying ends every session, so the page goes on to `/login?verified=1`.
- **Sign-up** always ends on "Check your inbox", whether or not the email already had an account, so emails can't be enumerated.

---

## 6. Data layer

**Types from the API.** `pnpm --dir apps/web api:types` runs `python -m mieru.tools.openapi`, which prints the api's schema without starting the api or connecting to anything, and `openapi-typescript` turns it into `src/shared/api/schema.d.ts`. The file is committed and never edited by hand. CI regenerates it and fails on any difference, so a backend change without an updated client can't merge.

**Client.** `src/shared/api/client.ts` creates one `openapi-fetch` client with base URL `""` (same origin). Its middleware:
- turns any non-2xx response into an `ApiError` (`status`, `code`, `message`, `details`, `requestId` from the `X-Request-Id` header), using the error shape from [conventions.md](conventions.md) section 5;
- handles 401 as described in section 5.

**Queries.** The `api` segments of the slices export `queryOptions` factories (`meQuery` in `entities/session`, `sitesQuery` and `siteQuery` in `entities/site`, the stats in `pages/site`), which are the only way components read server data. They keep keys in one place:

| Data | Query key | Fresh for | Polling |
|---|---|---|---|
| Current user | `['me']` | 5 min | no |
| Sites | `['sites']`, `['sites', siteId]` | 1 min | no |
| Stats | `['stats', siteId, kind, params]` | 30 s, the API's cache time | every 60 s when the period includes today |
| Current visitors | `['realtime', siteId]` | 0 | every 30 s whatever the period, yesterday included (D4) |
| A breakdown's "Show more" | `['stats', siteId, 'breakdown', params, property, 'all']`, an infinite query of 100-row pages | 30 s | no |
| Install check (T23) | `['sites', siteId, 'verify']`, the answer's `installed` | 0 while `false`, `'static'` once `true` | every 5 s while `false` (`VERIFY_POLL_MS`), none once `true`; the guide stops it after 10 minutes (`VERIFY_TIMEOUT_MS`) until "Check again" |

**Rules**

- Route loaders call `queryClient.query({ ...options, staleTime: 'static' })` (`ensureQueryData`, deprecated in TanStack Query 5.108) for the data a page can't render without: the user and the site. The dashboard's loader starts the top stats, the four panels' first tabs and the current visitors without waiting for them (`void queryClient.query(...)`), so they load in parallel with the route's code, and a period change never waits: there is no fetch waterfall after render. The current visitors don't depend on the view, so the loader asks for them with `staleTime: 'static'`: only when nothing is cached, never again on a view change or a link's preload; the badge's own query polls them.
- (T23) The site's loader awaits the site and the install check together (`Promise.all`). It asks the check with `retry: false` and a `staleTime` that is `'static'` once the answer is `true`, so a site seen as installed isn't asked again in the session. A failed check counts as unknown and shows the dashboard at once: only `false` shows the guide, and it alone keeps the loader from starting the stats prefetches. The guide's own query polls the check; the page keeps the guide until "Open the dashboard", even once it turns green.
- Stats queries use `placeholderData: keepPreviousData`. When a filter changes, the old numbers stay on screen, dimmed, until the new ones arrive, with no flash of skeletons.
- Polling stops while the tab is hidden (TanStack Query's default) and resumes when it is visible again.
- **Retries:** network errors and 5xx are retried twice with backoff, and `stats_unavailable` (503) up to three times. 4xx errors are never retried.
- After a mutation, the affected keys are invalidated. Optimistic updates are used only where a rollback is trivial. (T23) `useCreateSite` invalidates `['sites']` first, then sets `['sites', id]` to the API's answer, so the new site's page opens without asking for it; in the other order the invalidation would mark the fresh answer stale too. It also appends the new site to the cached `['sites']`, since the `/` redirect and the `/sites` loader read the list with `staleTime: 'static'`, which ignores an invalidation.
- (T22) Each breakdown panel fetches only its visible tab. A dashboard view costs seven requests: aggregate, timeseries, realtime and the four panels' active tabs. The "Show more" dialog asks for its pages only while it is open.

---

## 7. State

Every piece of state has exactly one home:

| State | Home | Example |
|---|---|---|
| Server data | TanStack Query cache | stats, sites, the current user |
| The view a link should reproduce | URL search params | period, dates, filters, chart metric |
| Local UI | `useState` in the component | an open dialog, the active panel tab |
| User preference | `localStorage` behind a small hook | theme |
| Form input | React Hook Form | login, add site |

There is no global store library. Server data is never copied into `useState` or context. If something seems to need a store, it probably belongs in the URL or the query cache.

**Dashboard search params** (validated by a Zod schema on the `/sites/$siteId` route):

| Param | Values | Default |
|---|---|---|
| `period` | `today`, `yesterday`, `7d`, `30d`, `month`, `12mo`, `custom` | `30d` |
| `from`, `to` | `YYYY-MM-DD`, only with `period=custom` | - |
| `metric` | the stat card driving the chart: `visitors`, `visits`, `pageviews`, `bounce_rate`, `visit_duration` | `visitors` |
| `source`, `utm_source`, `utm_medium`, `utm_campaign`, `page`, `entry_page`, `exit_page`, `country`, `device`, `browser`, `os` | one value each, meaning "equals" | none |

- One plain param per filter keeps URLs readable and shareable: `/sites/12?period=7d&source=Google&country=DE`. `toApiFilters` turns them into the API's `filters` string (`source==Google;country==DE`), in the order of `FILTER_PARAMS`, and `statsParams` gives the parameters every stats request of the view shares: `period`, `from` and `to` with a custom range, and `filters`. The chart metric isn't one of them, so a card click asks for nothing.
- The schema is `dashboardSearch` in `pages/site/model/search.ts`, written with `zod/mini`. Default values are stripped from the URL (`stripSearchParams`). Invalid values fall back to the default (`.catch()`), so an edited or old link never crashes the page.
- A broken custom range (a date missing or not a real day, `from` after `to`, over 366 days) is the last 30 days. A filter value containing `;`, or longer than 2,000 characters, is dropped: the API's `filters` has no escape for `;`. A value the router reads as a number (`?utm_campaign=2024`) is kept as text.
- Dates and hours are shown exactly as the API returns them, already in the site's timezone. The browser's timezone is never used to compute "today" or a bucket.

**Theme.** Light, dark or system. A class on `<html>` holds the theme, and `localStorage` remembers the choice. `public/theme-init.js` is a few lines loaded in `<head>` before the CSS and the app, and sets the class before the first paint (it's a file, not an inline script, because of the CSP).

---

## 8. Components and the dashboard

**Layers**

Feature-Sliced Design 2.1, pages first ([decision 88](architecture/decisions.md)); the import rules are in [conventions.md](conventions.md) section 4. Steiger checks them in `pnpm lint` (`steiger.config.ts`), and knip (`knip.json`) finds unused files and exports. A slice has segments (`ui` for components, `api` for query factories and mutations, `model` for state and schemas, `lib` for helpers) and exports its public API from `index.ts`. Under `src/`:

- `app/`: `main.tsx`, `router.tsx`, `styles.css`, the generated `routeTree.gen.ts`, `routes/` (every route file) and `layout/` (`AppShell`, `AccountMenu`, `AuthLayout`, `Toaster`, `ErrorState`).
- `pages/`: one slice per page. `login` (`LoginForm`, `safeRedirect`, `useLogin`), `register`, `verify-email`, `sites` (`SitesList`, `siteVisitorsQuery`), `new-site` (`AddSiteForm`, `useCreateSite`), `settings`, and `site`: the dashboard, the install guide (`InstallCheck`, `verifyQuery`) and `SitePage`, which picks one of them.
- `features/`: `logout` (`useLogout`, used by the account menu and the settings page) and `theme` (`ThemeToggle`, `useTheme`).
- `entities/`: `session` (`meQuery`, `UnverifiedBanner`) and `site` (`Site`, `sitesQuery`, `siteQuery`).
- `shared/`: `ui` (the shadcn components, `FormField`, `NotFound`), `api` (the client, `ApiError`, `data`, the generated `schema.d.ts`) and `lib` (`cn`, `format`, `formErrors`, `queryClient`, `useDocumentTitle`, `useFocusHeadingOnNavigation`, Faro).
- `test/`: the Vitest helpers, outside the layers.

`shared/ui` holds the shadcn components, added with the shadcn CLI (`components.json` points it there) and owned by the repo. They're edited only to change the design system, never for one feature, and keep the exports the app doesn't use yet; the files are imported one by one (`@/shared/ui/button`).

**Design tokens.** Colours, radii and chart colours are CSS variables in `src/app/styles.css`, with light and dark values (Tailwind v4 `@theme`). Components use the tokens, never raw colours. Text uses the system font stack, with no web-font download. Numbers use `tabular-nums`, so digits don't shift as values update.

**Formatting** (`src/shared/lib/format.ts`, all through `Intl`): compact numbers (`12.3k`) with the exact value in the tooltip, percentages, durations (`2m 31s`), country names through `Intl.DisplayNames`, and (T22, with the countries panel) flags as emoji from the country code. The app never loads images from outside: no favicons of referring sites, because Mieru never fetches URLs that users supply.

**The dashboard**

```text
┌──────────────────────────────────────────────────────────────────────────┐
│ example.com ▾      ● 7 current visitors        [ Last 30 days ▾ ]  ◐  👤 │
├──────────────────────────────────────────────────────────────────────────┤
│ Filters: [ Source is Google × ] [ Country is Germany × ]                 │
├──────────────────────────────────────────────────────────────────────────┤
│ Unique visitors │ Visits │ Pageviews │ Bounce rate │ Visit duration      │
│      1.2k       │  1.5k  │   4.1k    │    41%      │     2m 31s          │
├──────────────────────────────────────────────────────────────────────────┤
│  chart of the selected metric, by hour (ranges up to 2 days) or by day   │
├────────────────────────────────────┬─────────────────────────────────────┤
│ Sources | UTM                      │ Pages | Entry | Exit                │
│ ▇▇▇▇▇▇▇▇▇▇ Google           430    │ ▇▇▇▇▇▇▇▇▇ /pricing            310   │
│ ▇▇▇▇▇ news.ycombinator.com  210    │ ...                   Show more     │
├────────────────────────────────────┼─────────────────────────────────────┤
│ Countries                          │ Devices | Browsers | OS             │
└────────────────────────────────────┴─────────────────────────────────────┘
```

| Component | Behaviour |
|---|---|
| `DashboardHeader` | The domain as the page's `<h1>`, the `SiteSwitcher` (a menu of the user's sites, the current one marked, and "All sites"), the `RealtimeBadge`, and the `DateRangePicker` |
| `DateRangePicker` | A menu of presets (Today, Yesterday, Last 7 days, Last 30 days, This month, Last 12 months) and "Custom range…", which opens shadcn's Calendar in a popover. The calendar is a lazy chunk, loaded when the popover opens ([decision 76](architecture/decisions.md)); it offers no day after the site's today, and Apply writes `period=custom&from&to` for a range of at most 366 days |
| `RealtimeBadge` | In the header: "7 current visitors" ("1 current visitor"), polled every 30 s. Updates silently, with no live region. A skeleton of its size while it loads; a failed first load shows no badge and no error, and a failed poll keeps the last number |
| `FilterBar` | One chip per active filter ("Source is Google", "Country is Germany"); its × button, "Remove filter: Source is Google", removes the URL param |
| `StatCards` | The five headline numbers, each a toggle button (`aria-pressed`); clicking one sets `metric`. Counts are compact, with the exact value in `title`. Comparison arrows come after the MVP (D8), shown with text as well as colour |
| `VisitorsChart` | An area chart of `metric`, drawn with visx in `--chart-1`, without animation. Hovering, or the arrow keys once it has focus, shows a bucket and its exact value in a tooltip, which a screen reader hears too. "Show as table" (`aria-pressed`, local state) swaps in a table of the same points. Day buckets are labelled by their day and month, hour buckets by the API's local hour (`03:00`, or `Nov 3, 03:00` when the hours span two days), never moved to the browser's zone. Switching sites remounts the dashboard, so one site's numbers never stand under another's name |
| `BreakdownPanel` (T22) | Four panels: Sources (with the UTM tabs), Pages (entry and exit pages), Countries (one tab, so an `<h2>` and no tablist, with the DB-IP credit) and Devices (browsers, OS). Each shows its visible tab's top 10 values as a list: a button per row, "Add filter: Source is Google", over a bar sized against the largest count, and the compact count beside it. Clicking a row adds its filter (D6); a value holding `;` shows as plain text with no button, since the API's `filters` can't carry it. "Show more" shows when the tab has more than 10 values |
| `BreakdownDialog` (T22) | "Show more"'s dialog, titled by the tab's label: 100 rows a page, with "Load more" while the API has a next page. A row adds its filter and closes the dialog; focus goes to the panel's active tab, or to the Countries heading, since "Show more" can vanish under the filter. Escape gives focus back to "Show more" |
| `InstallCheck` (T23) | On a site without events, instead of the dashboard: the domain as the `<h1>`, then a section under the `<h2>` "Install the snippet" with the API's snippet as text in a `<pre>` (a named region, "Snippet", in the tab order, since it scrolls sideways at 320 px) and "Copy snippet" (toasts "Snippet copied", or "Couldn't copy. Select the snippet and copy it."). A `role="status"` line says "Waiting for the first event…", then "Installed: Mieru received the first event" with "Open the dashboard". After 10 minutes from the guide's mount it stops asking and says "No event yet…" with "Check again", which asks at once and waits 10 more minutes (A2) |
| `AddSiteForm` (T23) | `/sites/new`'s form: "Domain" (placeholder `example.com`; the client checks only that it isn't empty and has at most 253 characters, `clean_domain` on the server does the rest) and "Timezone", a native `<select>` of `Intl.supportedValuesOf('timeZone')` plus `UTC`, preselected with the browser's zone. Chromium's list uses legacy names (`Europe/Kiev`, not `Europe/Kyiv`); the server's `zoneinfo` knows both. `invalid_domain` (422) and `conflict` (409) show their message under Domain, other errors at the top. Success toasts "Site added" and opens the site's page |

**Text from visitors** (page paths, referrers, UTM values) is rendered as text, never as HTML. A link to a referrer opens only `http(s)` URLs, with `rel="noopener noreferrer nofollow"`. `dangerouslySetInnerHTML` is blocked by lint, with no exception.

---

## 9. Loading, empty and error states

| Situation | What the user sees |
|---|---|
| First load of a page | Skeletons with the final dimensions (no layout shift) |
| Filter or period change | Previous data, dimmed, with a thin progress bar; no skeletons. A breakdown panel dims its own list (`aria-busy`), and only while its tab stays the same |
| Breakdown tab switch | A skeleton under the column headers, never the previous tab's rows |
| Site has no events yet | The install guide (`InstallCheck`, T23) instead of empty charts. A failed install check (a 503, say) shows the dashboard, never the guide |
| No sites yet | "No sites yet" with an "Add a site" link to `/sites/new` (T23) |
| Period without visitors | The chart says "No visitors <periodPhrase>"; a breakdown tab says "No <noun> <periodPhrase>" with its tab's noun ("No operating systems in the last 7 days"), no full stop |
| One panel fails | That panel shows "Couldn't load <what>." and a "Retry" button (a breakdown tab names its noun: "Couldn't load sources."); the rest of the page works. A failure after a view change shows the error, never the previous view's rows |
| `stats_unavailable` (503) | "Stats are busy. Retrying…", then automatic retries; no "Retry" button |
| 401 | Back to login, then back to the same page and view after logging in |
| Site not found or not yours (404) | A not-found page with a link to `/sites` |
| Form errors (`validation_failed`) | Messages under the fields named in `details`; others at the top of the form |
| 429 | "Too many attempts. Try again in a minute." |
| Network down | "Can't reach Mieru" with "Retry"; polling resumes by itself |
| Anything unexpected | The route's error boundary: a short message, a "Reload" button, and the request id to quote |

Mutations report success or failure with a toast (shadcn's `sonner`), always in addition to the inline state.

---

## 10. Testing

| Layer | Tool | What it covers | Where |
|---|---|---|---|
| Unit | Vitest | Pure logic: the search-param schema (round trips, bad values), filters to the API string, formatting | next to the code, `*.test.ts` |
| Component | Vitest + Testing Library, MSW | Components with behaviour: a row click adds a filter, removing a chip, empty/error states, form validation | next to the code, `*.test.tsx` |
| Contract | CI diff of `schema.d.ts` | The client matches the API | CI |
| End to end | Playwright + `@axe-core/playwright` | User journeys on the real stack with seeded data | `apps/web/e2e/` |
| Size | `pnpm --dir apps/web size` | The budgets in section 2 | CI |
| Lab vitals | Lighthouse CI (`pnpm --dir apps/web lighthouse`) | LCP, CLS and TBT against section 2 on five pages, FCP reported | `apps/web/lighthouserc.mjs`, CI after the journeys |

- **Queries by role and name** (`getByRole('button', { name: 'Remove filter: Source is Google' })`). That doubles as an accessibility check. `data-testid` only where nothing accessible exists.
- **The network is mocked at the edge with MSW**, with handlers typed from `schema.d.ts`. Never mock a component's own hooks.
- **End-to-end journeys:**
  - register, verify via the dev email outbox, log in;
  - (T23) `onboarding`: add a site through the form, see the snippet, copy it, seed one event, watch "Installed" turn green within 15 s, then open the dashboard;
  - open the dashboard, change the period, click a source (the panels: T22): every panel filters, the URL changes, and a reload keeps the view;
  - log out.

  The `auth`, `dashboard`, `dashboard panels` and `onboarding` journeys run axe on every page they visit, in both themes, and `filter` runs it after its row clicks; `focus` doesn't.
- **The onboarding journey** (`e2e/onboarding.spec.ts`, T23) runs once per theme. It grants `clipboard-read` and `clipboard-write` and reads the clipboard back through `navigator.clipboard.readText()`. It emulates `prefers-reduced-motion`, so axe never sees a toast mid-fade. The tracker refuses under `navigator.webdriver` ([architecture/tracker.md](architecture/tracker.md), "As built (T09)"), so the first event comes from `mieru.tools.seed --events 1 --days 1`, not from a page; the real path through ingest is the developer's check. It checks `/sites/new` and the guide at 320 px, and picks `Asia/Tokyo`, a zone whose name Chromium and the server share.
- **The dashboard's stand** (`e2e/stand.ts`): `logInNewUser(page, prefix)` registers and verifies a new user through the API and logs in through the page, and `seed(siteId, events, days)` runs `mieru.tools.seed`. It also holds the checks the journeys share, and every journey imports them from `stand.ts`: `logIn(page, email, password)`, `useTheme` (the saved theme, before the page loads) and `checkPage` (the page is in that theme, and `expectNoAxeViolations` finds nothing), `expectNoSidewaysScroll` (no sideways scroll at a width), `expectInside` (an element inside the width) and `CARDS` (the metric cards' name patterns). Each dashboard journey (`standUp`) uses both: it logs in a new user, creates a site with `POST /api/v1/sites`, and seeds it with `mieru.tools.seed` (400 events over 20 days). The expected numbers come from the API through `page.request`, never hard-coded, so old rows in a developer's ClickHouse can't break a test. `dashboard.spec.ts` holds three journeys: `dashboard` (the cards, the realtime badge, the 7-day and today's buckets in the table, the Pageviews card, a reload), `dashboard panels` (each panel's first tab, UTM campaigns, the countries and their credit, the badge, 320 px wide) and `filter` (a source row, then a country row, a reload, then removing the chips). The seed has no list over 10 values, so "Show more" is proven by component tests only.
- **Lighthouse CI** (`pnpm --dir apps/web lighthouse`, T30) is its own command and never runs inside `pnpm test:e2e`: the Playwright project `lighthouse-setup` exists only when the command sets `LIGHTHOUSE=1`. It needs the stack up (`docker compose up -d`) and the api already running on :8000, because lhci measures after Playwright and its servers have exited. Steps:
  1. `e2e/lighthouse.setup.ts` stands up a new user and a site seeded with 400 events over 20 days (`standUp`), and writes the site's id and the session's Cookie header to `.lighthouseci/stand.json`. The root `.gitignore` keeps the folder out of git.
  2. `lhci collect` runs Lighthouse 3 times on `/login` and `/register` without a cookie, then `lhci collect --additive` with `LIGHTHOUSE_PAGES=app` on `/sites`, `/sites/new` and `/sites/<id>` with the cookie in `extraHeaders`. Each collect serves the build through its own `vite preview`, on `localhost`, where Faro never starts.
  3. `lhci upload` writes the reports to `.lighthouseci/report/` before `lhci assert` checks each page's median run, so a failing run still leaves its report. CI uploads that folder as the `lighthouse-report` artifact.

  The assertions, in `lighthouserc.mjs` with the desktop preset, are LCP ≤ 2000 ms, CLS ≤ 0.05 and Total Blocking Time ≤ 200 ms (standing in for INP). FCP is in each report but not asserted. In CI the web job starts the api in the background after the journeys, then runs the command.
- **Component tests of the dashboard** render the whole app at `/sites/1?...` (`renderDashboard` in `src/test/dashboard.ts`), with MSW handlers for the stats endpoints that answer 422 unless all five card metrics are asked for. jsdom has no `ResizeObserver`; `src/test/setup.ts` stubs it, so the chart stays at width 0 and the tests read its table. `format.test.ts` runs in `Pacific/Kiritimati`, so a label moved into the browser's zone shows.
- The rules for tests written by agents are in [conventions.md](conventions.md) section 6.8, and they apply here too.

---

## 11. Watching the frontend in production

Real users' browsers report to Grafana Cloud Frontend Observability through the Faro Web SDK ([decision 87](architecture/decisions.md)); no backend is involved. The code is `src/shared/lib/faro.ts` (the start rules, the reports) and `src/shared/lib/faro-start.ts` (the SDK, its config, `beforeSend`, the views, and the version from `index.html`), which only `faro.ts`'s dynamic `import()` reaches.

- **What it sends:** the web vitals (FCP, LCP, INP, CLS, TTFB), page loads and the timings of the app's `fetch` calls, uncaught errors and rejections (but the browser noise Faro's docs list, in `ignoreErrors`: the `ResizeObserver` loop messages, the opaque `Script error.` of a cross-origin script, and errors from `chrome-extension://` and `moz-extension://` scripts), and two pushes from the app: the error the root route's `errorComponent` shows (`reportError`, once per error), and an `api_error` event from the API client's `errors` middleware, with the route template (`/api/v1/sites/{site_id}`) and the status, or `network` when `fetch` itself failed (`reportApiError`). A 4xx is the app working and is not reported. Nor is `network` once the page is going away (`beforeunload` or `pagehide`, cleared by `pageshow`): a reload or a link out aborts the fetches in flight, each a `TypeError` like a real network failure; a 5xx still is.
- **When it starts:** once per page, after the first render, when the browser is idle (`requestIdleCallback`, a 2 s timeout where it's missing), through a dynamic `import()`, so none of the SDK is first-load JS (section 2). The root route starts it, and so does its `errorComponent`, which renders in the root route's place when a page's first load fails; the error page reports its error once Faro has started, or at once when it already has. It starts only on an `https:` origin whose host isn't `localhost`, or anywhere when `localStorage.mieru_faro` is `"on"`; the environment it reports is `location.hostname`, so one build serves every environment. While `FARO_COLLECTOR_URL` is empty, nothing starts.
- **What it never sends:** no user meta, email or user id; sessions are not persistent (a new one per tab); geolocation is off; no console capture, no session replay, no tracing package. `beforeSend` strips the query string from every URL in every item (the page, resource timings, stack frames, messages) and turns a site id in it into its template (`/sites/$siteId`, `/api/v1/sites/{site_id}`); it drops the raw user agent (`meta.browser.userAgent`) and keeps Faro's parsed browser fields (name, version, OS, mobile). The view is the route pattern (`/sites/$siteId`), never a real id.
- **Failure:** a blocked or failed load, start or send never breaks or slows the app and is never shown; reports before the start, or after a failed load, are dropped. A failed load of the `faro-start` chunk fires Vite's `vite:preloadError`, as a missing route chunk does: while its import is in flight, `faro.ts`'s `isLoadingFaro()` is true and the root route's reload for a missing chunk (section 3) leaves the event alone, so the import throws into Faro's start, which drops it. A flag rather than a listener of Faro's own, as Chrome runs a window's listeners in the order they were added. A route chunk failing in that same moment gets its reload on the next page load.
- **Only the dashboard:** the tracker and ingest never load Faro, so visitors of tracked sites stay unseen by any third party ([conventions.md](conventions.md) section 7.6).
- **Lab checks:** the size budgets and Lighthouse CI (section 10) run on every PR.

---

## 12. Not in the MVP

- Site settings (`/sites/$siteId/settings`): the API's update and delete exist (T17), the page doesn't.
- Shared public dashboards (D7), goals and conversions (D5), comparison and CSV (D8), billing and notification settings: the routes are reserved in section 4.
- More languages: the UI is English, and formatting already follows the browser's locale through `Intl`. An i18n library comes with the second language.
- Installing as an app, offline mode, push notifications.
- Visual regression tests: considered once the design settles.
