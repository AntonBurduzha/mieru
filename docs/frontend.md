# Mieru: frontend

> The design of the dashboard app in `apps/web`: how it is built, served, structured and tested, and the quality bar it must meet. The backend it talks to is in [architecture/](architecture/README.md). Names and code style are in [conventions.md](conventions.md), "Names" and "Code style"; the folders are in [reference/layout.md](reference/layout.md).

## Stack

A React single-page app built with Vite, served as static files by Caddy on the same origin as the API. Same origin means no CORS and first-party cookies.

| Concern | Choice | Why, where it matters |
|---|---|---|
| Rendering | Vite SPA, static files | Everything is behind login and live, so server rendering (Next.js) buys nothing. No Node container, one build for every environment |
| Router | TanStack Router, file-based | Typed routes and schema-validated search params: the view lives in the URL |
| Server state | TanStack Query | Caching, polling, deduplication and background refresh |
| API client | `openapi-typescript` + `openapi-fetch` | Types come from the backend's real schema, and CI fails when they drift |
| UI | shadcn/ui on Radix, Tailwind v4 | Accessible primitives, components owned in the repo, theming by CSS variables |
| Chart | visx (`@visx/shape`, `scale`, `axis`, `curve`, `responsive`) | About 30 KB gzipped against Recharts' 100 KB, and SVG that the CSS tokens theme. Canvas libraries (uPlot, Chart.js) are out of reach of the tokens and of a screen reader. Cost: the axes, tooltip and keyboard reading are the app's own code |
| Icons | `lucide-react` for the interface, svg-logos (CC0, through `@iconify-json/logos`) for brand logos, `simple-icons` (CC0) for the three brands svg-logos lacks, `flag-icons` (MIT) for flags | All ship in the build, tree-shaken or as files, so nothing is fetched from another origin. svg-logos draws each brand in its own colours, where `simple-icons` has one colour a mark. Cost: the brands with no square logo (Yahoo, Yandex, Samsung Internet, Yandex Browser, ChromeOS) get a generic glyph |
| Forms | React Hook Form + Zod | shadcn's form fields are built for it |
| Lint and format | oxlint (type-aware through `oxlint-tsgolint`), oxfmt, Steiger, knip | See [conventions.md](conventions.md), "Code style". The TanStack plugins run as alpha JS plugins without type information, so Query's `no-void-query-fn` doesn't run. ESLint stays in the lockfile as their peer |

## Quality bar

Each target is checked in CI or before launch.

| Metric | Budget | Checked by |
|---|---|---|
| JS on first load, login page | ≤ 150 KB gzipped | CI size check (`pnpm --dir apps/web size`) |
| JS on first load, dashboard | ≤ 250 KB gzipped, the chart included | CI size check |
| CSS | ≤ 30 KB gzipped | CI size check |
| LCP, dashboard with data | ≤ 2.0 s at p75 | Lighthouse CI on every PR, on five pages; real users through Faro, with a Grafana alert past the budget |
| INP | ≤ 100 ms at p75 | Faro. In the lab, Lighthouse's Total Blocking Time ≤ 200 ms stands in, since INP needs a real user's input |
| CLS | ≤ 0.05 | As LCP; skeletons have fixed sizes |

A budget may go down. It goes up only through a reviewed change to this doc.

**Last measured.** `pnpm --dir apps/web size` counts the entry chunk, the route's lazy chunks and those of its layouts, and their static imports, gzipped at level 9: `/login` 144.0 KB, `/sites/$siteId` 219.8 KB, CSS 10.9 KB (T40).
- Most of the login page is React, the router and the query client, plus the dashboard's search schema, which the router keeps in the entry chunk with the route tree. Schemas use `zod/mini`, because the full `zod` adds about 18 KB.
- The dashboard's own chunk is about 44 KB: visx, the URL maps of the logos and flags (about 3 KB) and the three `simple-icons` marks. The 28 logos (about 99 KB raw; Safari's 35 KB) and the 278 flags are separate SVG files, never in a chunk.
- Not first-load JS, so no budget row: `/sites/new` (its own 1.4 KB chunk), the custom range's calendar (about 22 KB, loaded when its popover opens) and the Faro SDK (`faro-start-*.js`, about 41 KB, loaded after the first render).
- Lighthouse, desktop preset on a Mac, median of three runs: LCP and FCP 0.25 s on every page, TBT 0 ms, CLS 0 (the dashboard 0.01). The preset simulates a fast network and CPU, so this says the budgets hold with room; Faro measures what real users see.

**Accessibility:** WCAG 2.2 AA. Every page works with the keyboard alone, at 320 px width, at 200% zoom, with `prefers-reduced-motion` and in both themes. Zero axe violations in the end-to-end tests.

**Reliability:** no blank screens. Every request has a loading, empty and error state, and a failed panel never takes down the page.

## Rendering and deploy

**Build.** `vite build` writes `apps/web/dist/`: `index.html` plus content-hashed files in `dist/assets/`. `scripts/precompress.mjs` then writes a level-9 `.gz` copy beside every `.html`, `.js`, `.css` and `.svg` file outside `dist/.vite/`, which Caddy serves directly (`file_server { precompressed gzip }`). `pnpm build:dist` runs both; `pnpm build` checks the types first.

**One build for every environment.** Anything that differs between local and production (such as the ingest URL in the snippet) comes from the API at run time, or from the page's origin. The one build-time value is `VITE_GIT_SHA`, the commit Faro reports as the app's version (`dev` when unset). It goes into `index.html` only, as `<meta name="mieru-version" content="%VITE_GIT_SHA%">`, which `shared/lib/faro-start.ts` reads at run time (`dev` when the tag is missing, empty or still the placeholder).

Never put it in the JS: a chunk holding it changes its hash with every commit, and the entry names its lazy chunks by hash, so every chunk would follow. As it is, two builds of different commits differ in `index.html` alone, so a backend-only deploy leaves every cached asset valid. The Faro collector URL is a constant in `shared/lib/faro.ts`; it is public in every browser anyway.

**Serving** (Caddy):

| Path | Served | Cache |
|---|---|---|
| `/api/*` | proxied to `api` | per response |
| `/assets/*` | static, hashed names | `public, max-age=31536000, immutable` |
| `/theme-init.js`, `/favicon.svg` | static | `public, max-age=3600` |
| anything else | `try_files {path} /index.html` (client-side routes) | `no-cache` on `index.html`, so every load picks up a new deploy |

**Deploy.** CI builds a small `mieru-web` image that carries `dist/`. Each deploy runs it once as a one-off container that installs the release into `/opt/mieru/web`: hashed assets go into one shared folder and are never overwritten, the release switches with one atomic rename of `current`, and files over 30 days old are pruned. Details: [architecture/deployment.md](architecture/deployment.md), "The web install" and "The web image".

Old assets stay on purpose, so a tab opened before a deploy still loads its old lazy chunks. If a chunk is missing anyway, the app listens for Vite's `vite:preloadError` and reloads the page once.

**Headers** on the dashboard host, set by Caddy (the full list is in [conventions.md](conventions.md), "Secrets, server, headers, dependencies"):

```text
Content-Security-Policy: default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline';
  img-src 'self' data:; font-src 'self';
  connect-src 'self' https://faro-collector-prod-eu-west-8.aws-eu-west-3-0.grafana.net;
  object-src 'none'; base-uri 'self'; form-action 'self'; frame-ancestors 'none'
```

- `script-src 'self'` with no exceptions: the build has no inline scripts, and the theme script is a file.
- `style-src 'unsafe-inline'`: Radix positions its menus and popovers with inline styles, and so does the chart's tooltip. Injected CSS is a much smaller risk than injected script.
- `connect-src` adds Grafana Cloud's Faro collector, the only other origin the dashboard sends to. It is the host of Terraform's `faro_collector_url`; when it changes, follow [ops/docs/monitoring.md](../ops/docs/monitoring.md), "If the Faro collector URL changes". Faro's code is a chunk of the build, so `script-src` stays `'self'`. A blocked send fails quietly.
- `ops/caddy/Caddyfile` is the CSP's one source. `vite preview` sends the same header: `vite.config.ts` reads it from the Caddyfile through `scripts/caddy-csp.mjs` (`readCsp`). `pnpm dev` sends none. The journey `e2e/csp.spec.ts` checks the header, goes through login, the sites page and a dashboard with no `securitypolicyviolation` event, and sees Geist and Geist Mono loaded, so a CSP change that breaks the dashboard fails in CI before it reaches Caddy.

**Browsers:** Vite's default target, the "widely available" web baseline. No polyfills.

**Local development.** `pnpm --dir apps/web dev` starts Vite on port 3000 (the `APP_BASE_URL` in `.env.example`) and proxies `/api` to `localhost:8000`. The browser sees one origin, as in production, so cookies and the API's Origin check behave the same.

## Routes

Routes are files in `src/app/routes/`, turned into a typed tree (`src/app/routeTree.gen.ts`) by the TanStack Router Vite plugin. A route file holds the route's options (`beforeLoad`, `loader`, `validateSearch`) and renders one component from a page's `index.ts`; the page reads its params and loader data through `getRouteApi`. `autoCodeSplitting` gives each route its own chunk, so the login page never downloads the chart. Links preload on hover and focus (`defaultPreload: 'intent'`).

| Path | Page | Access |
|---|---|---|
| `/login` | Log in | public |
| `/register` | Sign up | public |
| `/verify-email?token=` | Confirms the email, then goes on to log in | public |
| `/forgot-password` | Asks for a reset link by email, then "Check your inbox" | public |
| `/reset-password?token=` | Sets a new password, then goes on to log in | public |
| `/` | Redirects to the only site's dashboard, or to `/sites` | logged in |
| `/sites` | The sites as a table, each with its 30-day trend, visitors and change, a callout per site still waiting for its first event, and "Add a site" next to the `<h1>` and in the empty state | logged in |
| `/sites/new` | Add a site: domain and timezone, then on to the site's page. An unverified user sees "Verify your email to add a site" and no form | logged in; the form only when verified |
| `/sites/$siteId` | The dashboard, or, for a site without events, the install guide | member of the site |
| `/settings` | Account: email, verification status, log out | logged in |

Reserved for after the MVP: `/sites/$siteId/settings`, `/sites/$siteId/goals`, `/share/$slug` (public), `/settings/billing`, `/settings/notifications`. Changing the password comes after the MVP too.

A pathless layout route `_app` wraps every logged-in page: it checks the session and renders the app shell (header, site switcher, account menu). Each route sets `document.title`. After a navigation, focus moves to the page's `<h1>`, so screen readers announce the new page.

## Auth flow

The session is the cookie `mieru_session` (`HttpOnly`, `Secure`, `SameSite=Lax`), which JavaScript never sees ([architecture/api.md](architecture/api.md), "Auth model"). The app only asks the API "who am I?".

```mermaid
sequenceDiagram
    actor U as User
    participant B as Browser
    participant A as api
    U->>B: open /sites/12?period=7d
    B->>A: GET /api/v1/me (with the cookie)
    alt valid session
        A-->>B: 200, user, org, verified flag
        B-->>U: the dashboard
    else no session or expired
        A-->>B: 401
        B-->>U: /login?redirect=...
        U->>B: email and password
        B->>A: POST /api/v1/auth/login
        A-->>B: 200, the /me body, Set-Cookie mieru_session
        B-->>U: back to /sites/12?period=7d
    end
```

- **Guard.** `_app`'s `beforeLoad` reads `meQuery` through `queryClient.query({ ...meQuery, staleTime: 'static' })`: the cached user, or a fetch when there is none. On a 401 it throws `redirect({ to: '/login', search: { redirect: location.href } })`. Login puts its answer, the `/me` body, into the cache, so the guard asks nothing after it.
- **Redirect target.** Used only if it starts with `/` and not `//`, so the login page can't become an open redirect.
- **Session ends elsewhere** (logout in another tab, expiry). The API client's middleware sees a 401 on any request except `/api/v1/auth/*` (a wrong password is the login form's to show), and calls the `sessionExpired` handler `main.tsx` registers: it clears the query cache and goes to `/login` with the current page as the redirect.
- **Logout:** `POST /auth/logout`, then `queryClient.clear()`, then `/login`.
- **Unverified users** can use the app but can't add sites: `/sites/new` reads `email_verified` from `meQuery` and shows "Verify your email to add a site" instead of the form (the API would answer 403). A banner says to verify by the emailed link; `UnverifiedBanner` takes an `action`, and `AppShell` passes `features/resend-verification`'s `ResendVerificationButton`. It posts `/auth/resend-verification` once (disabled while pending), then shows "Sent. Check your inbox." in its place; a `429` (the address's 3 emails an hour, registrations included) shows "Too many emails, try again later", and other failures the usual message, with the button kept.
- **Verifying.** `/verify-email?token=` posts the token only when "Confirm" is clicked, never on load. Mail scanners and link previews open every link in an email, so a post on load would verify the account, and set the password of the registration that sent the link, without its owner. Verifying ends every session, so the page goes on to `/login?verified=1`.
- **Sign-up** always ends on "Check your inbox", whether or not the email already had an account, so emails can't be enumerated.
- **Password reset.** "Forgot password?", under "Sign in" so Tab from the password reaches the button first, opens `/forgot-password`. It posts the email to `/auth/forgot-password` and always ends on "Check your inbox" ("If <email> has an account, we sent it a link. It works for 1 hour."), for the same reason as sign-up. `/reset-password?token=` posts the token with the new password only on "Save the password", never on load, as verifying does. Success clears the query cache, since the reset ends every session, and goes on to `/login?reset=1`, which says "Your password is changed. Sign in with the new one." No token says "This link is incomplete", and `invalid_token` (used, expired or superseded) "This link is invalid or has expired." in place of the form, each with a link to `/forgot-password`. A refused password (`too_short`, `too_common`) shows under the field and the link still works. Both endpoints limit by the hour, so a `429` says "Too many attempts, try again later", not `formMessage`'s "in a minute". `shared/lib/newPassword.ts` holds the new-password check and `PASSWORD_REASONS` that sign-up and the reset share.

## Data layer

**Types from the API.** `pnpm --dir apps/web api:types` runs `python -m mieru.tools.openapi`, which prints the api's schema without starting it or connecting to anything, and `openapi-typescript` turns it into `src/shared/api/schema.d.ts`. The file is committed and never edited by hand. CI regenerates it and fails on any difference, so a backend change without an updated client can't merge.

**Client.** `src/shared/api/client.ts` creates one `openapi-fetch` client with base URL `""` (same origin). Its middleware turns any non-2xx response into an `ApiError` (`status`, `code`, `message`, `details`, and `requestId` from the `X-Request-Id` header), using the error shape from [conventions.md](conventions.md), "Shared interfaces", and handles a 401 as "Auth flow" says.

**Queries.** The slices' `api` segments export `queryOptions` factories (`meQuery` in `entities/session`, `sitesQuery`, `siteQuery` and `verifyQuery` in `entities/site`, the dashboard's stats in `pages/site`, a row's `siteSummaryQuery` and `siteTrendQuery` in `pages/sites`). They are the only way components read server data, and they keep the keys in one place:

| Data | Query key | Fresh for | Polling |
|---|---|---|---|
| Current user | `['me']` | 5 min | no |
| Sites | `['sites']`, `['sites', siteId]` | 1 min | no |
| Stats | `['stats', siteId, kind, params]` | 30 s, the API's cache time | every 60 s when the period includes today |
| Current visitors | `['realtime', siteId]` | 0 | every 30 s, whatever the period |
| A breakdown's "Show more" | `['stats', siteId, 'breakdown', params, property, 'all']`, an infinite query of 100-row pages | 30 s | no |
| "+ Add filter"'s values (`filterValuesQuery`) | `['stats', siteId, 'breakdown', params, property, 'values']`, the property's first 100 values under the view | 30 s | no |
| A site's row on `/sites` | `['stats', siteId, 'aggregate', { period: '30d', metrics: 'visitors', compare: 'previous_period' }]` (visitors and change) and `['stats', siteId, 'timeseries', { period: '30d', metrics: 'visitors' }]` (the trend) | 30 s | no |
| Install check | `['sites', siteId, 'verify']`, the answer's `installed` | 0 while `false`, `'static'` once `true`; 30 s on `/sites` | every 5 s while `false` (`VERIFY_POLL_MS`); the guide stops after 10 minutes (`VERIFY_TIMEOUT_MS`) until "Check again". `/sites` asks once, for a site with 0 visitors, and never polls |

**Rules**

- Route loaders call `queryClient.query({ ...options, staleTime: 'static' })` (not `ensureQueryData`, deprecated since TanStack Query 5.108) for the data a page can't render without: the user and the site.
- The dashboard's loader starts the top stats, the four panels' first tabs and the current visitors without waiting (`void queryClient.query(...)`), so they load in parallel with the route's code and there is no fetch waterfall after render. It asks for the current visitors with `staleTime: 'static'`, since they don't depend on the view; the badge's own query polls them.
- The site's loader awaits the site and the install check together (`Promise.all`), the check with `retry: false`. A failed check counts as unknown and shows the dashboard at once: only `false` shows the guide, and only `false` stops the loader from starting the stats prefetches. The page keeps the guide until "Open the dashboard", even once it turns green.
- Stats queries use `placeholderData: keepPreviousData`: when a filter changes, the old numbers stay on screen, dimmed, until the new ones arrive.
- Polling stops while the tab is hidden (TanStack Query's default) and resumes when it is visible.
- **Retries:** network errors and 5xx twice with backoff, `stats_unavailable` (503) up to three times, 4xx never.
- After a mutation, the affected keys are invalidated. Optimistic updates only where a rollback is trivial.
- `useCreateSite` invalidates `['sites']` first, then sets `['sites', id]` to the API's answer, so the new site's page opens without asking for it; the other order would mark the fresh answer stale too. It also appends the new site to the cached `['sites']`, because the `/` redirect and the `/sites` loader read the list with `staleTime: 'static'`, which ignores an invalidation.
- Each breakdown panel fetches only its visible tab, so a dashboard view costs seven requests: aggregate, timeseries, realtime and the four active tabs. The aggregate and the timeseries both ask `compare=previous_period` (same keys): `aggregateQuery` returns `{ totals, changes }`, `timeseriesQuery` `{ points, comparison }`, `comparison` empty with none. "Show more" asks for its pages only while its dialog is open, and "+ Add filter" for a property's values only while its submenu is open.

## State

Every piece of state has one home:

| State | Home | Example |
|---|---|---|
| Server data | TanStack Query cache | stats, sites, the current user |
| The view a link should reproduce | URL search params | period, dates, filters, chart metric |
| Local UI | `useState` in the component, or Radix's own | an open dialog or menu, the active panel tab |
| User preference | `localStorage` behind a small hook | theme |
| Form input | React Hook Form | login, add site |

There is no global store library. Server data is never copied into `useState` or context. If something seems to need a store, it probably belongs in the URL or the query cache.

**Dashboard search params**, validated on the `/sites/$siteId` route by `dashboardSearch` in `pages/site/model/search.ts` (`zod/mini`):

| Param | Values | Default |
|---|---|---|
| `period` | `today`, `yesterday`, `7d`, `30d`, `month`, `12mo`, `custom` | `30d` |
| `from`, `to` | `YYYY-MM-DD`, only with `period=custom` | - |
| `metric` | the stat card driving the chart: `visitors`, `visits`, `pageviews`, `bounce_rate`, `visit_duration` | `visitors` |
| `source`, `utm_source`, `utm_medium`, `utm_campaign`, `page`, `entry_page`, `exit_page`, `country`, `device`, `browser`, `os` | one value each, meaning "equals" | none |

- One plain param per filter keeps URLs readable: `/sites/12?period=7d&source=Google&country=DE`. `toApiFilters` turns them into the API's `filters` string (`source==Google;country==DE`) in the order of `FILTER_PARAMS`. `statsParams` gives the parameters every stats request of the view shares: `period`, `from` and `to` for a custom range, and `filters`. The chart metric isn't one of them, so a card click asks for nothing.
- Defaults are stripped from the URL (`stripSearchParams`). Invalid values fall back to the default (`.catch()`), so an edited or old link never crashes the page.
- A broken custom range (a missing or impossible date, `from` after `to`, over 366 days) becomes the last 30 days. A filter value containing `;`, or longer than 2,000 characters, is dropped: the API's `filters` has no escape for `;`. A value the router reads as a number (`?utm_campaign=2024`) is kept as text.
- Dates and hours are shown exactly as the API returns them, already in the site's timezone. The browser's timezone is never used to compute "today" or a bucket.

**Theme.** Light, dark or system. A class on `<html>` holds it and `localStorage` remembers the choice. `public/theme-init.js`, a few lines loaded in `<head>` before the CSS and the app, sets the class before the first paint. It is a file, not an inline script, because of the CSP.

## Code layout

Feature-Sliced Design 2.1, pages first: code stays in its page until a second page or `app` needs it, so most changes touch one slice. The import rules are in [conventions.md](conventions.md), "Code style". Steiger checks them in `pnpm lint` (`steiger.config.ts`) and fails a wrong import; knip (`knip.json`) finds unused files and exports. Steiger and its FSD plugin are pre-1.0 and pinned exactly. A slice has segments (`ui` for components, `api` for query factories and mutations, `model` for state and schemas, `lib` for helpers) and exports its public API from `index.ts`. There is no `widgets` layer. Under `src/`:

| Layer | Holds |
|---|---|
| `app/` | `main.tsx`, `router.tsx`, `styles.css`, the generated `routeTree.gen.ts`, `routes/` (every route file), `fonts/` (Geist), `icons/` (the favicon's PNG fallbacks) and `layout/` (`AppShell`, `AccountMenu`, `AuthLayout`, `Footer`, `Logo`, `SitesMenu`, `Toaster`, `ErrorState`) |
| `pages/` | One slice per page: `login` (`LoginForm`, `safeRedirect`, `useLogin`), `register`, `verify-email`, `forgot-password` (`ForgotPasswordForm`), `reset-password` (`ResetPasswordForm`), `sites` (`SitesList`, `siteSummaryQuery`, `siteTrendQuery`), `new-site` (`AddSiteForm`, `useCreateSite`), `settings`, and `site`: the dashboard, the install guide (`InstallCheck`) and `SitePage`, which picks one of them |
| `features/` | `logout` (`useLogout`, for the account menu and the settings page), `resend-verification` (`ResendVerificationButton`, for the unverified banner) and `theme` (`ThemeToggle`, `useTheme`) |
| `entities/` | `session` (`meQuery`, `UnverifiedBanner`) and `site` (`Site`, `sitesQuery`, `siteQuery`, `verifyQuery` and `VERIFY_TIMEOUT_MS` for the guide and `/sites`, and `Change`, the change against the previous period that the stat cards and the sites table share) |
| `shared/` | `ui` (the shadcn components, `FormField`, `NotFound`, `ShellSlot`, and `Sparkline`, a series' decorative line at a given size, one polyline per run between its nulls and none when every value is 0, drawn by the sites table and the stat cards), `api` (the client, `ApiError`, `data`, the generated `schema.d.ts`) and `lib` (`cn`, `format`, `formErrors`, `newPassword`, `queryClient`, `useDocumentTitle`, `useFocusHeadingOnNavigation`, Faro) |
| `test/` | The Vitest helpers, outside the layers |

`shared/ui` holds the shadcn components, added with the shadcn CLI (`components.json` points it there) and owned by the repo. They are edited only to change the design system, never for one feature, and keep the exports the app doesn't use yet. Import them file by file (`@/shared/ui/button`).

**Design tokens.** Colours, radii and chart colours are CSS variables in `src/app/styles.css`, with light and dark values (Tailwind v4 `@theme`). Components use the tokens, never raw colours; a brand's colours live in its logo file, or come from the `simple-icons` data (`hex`) for the three marks drawn inline. The small caps label is the `label-caps` utility there. The values, the fonts and the rules are in "Visual design" below. Numbers use `tabular-nums`, so digits don't shift as values update.

**Formatting** (`src/shared/lib/format.ts`, all through `Intl`): compact numbers (`12.3k`) with the exact value in the tooltip, percentages, durations (`2m 31s`) and country names through `Intl.DisplayNames`. `flagCode` turns the API's country code into the name of its flag file. Flags, browser, OS and source icons ship in the build ("Visual design", "Icons"). The app never loads images from outside: Mieru never fetches URLs that users supply.

## Visual design

A calm, dense instrument with one hot accent: neutral greys carry the page, and amber marks what is primary or selected. Chosen on 2026-12-23 from four mockup directions (calm, warm, editorial, dense technical): the calm base, with the dense direction's logo and accent.

### Colour

The tokens keep shadcn's names, so the components need no renaming. shadcn's `--accent` stays the neutral hover surface; the brand colour is `--primary`.

| Token | Light | Dark | For |
|---|---|---|---|
| `--background` | `#f6f7f9` | `#0b0c0f` | The page |
| `--card`, `--popover` | `#ffffff` | `#121419` | Panels, the header, popovers |
| `--border`, `--input` | `#e3e6ea` | `#23272e` | Hairlines, field borders |
| `--grid` | `#eceef1` | `#1b1e24` | Chart gridlines |
| `--foreground` | `#0e1014` | `#eceef2` | Text |
| `--muted-foreground` | `#5b626d` | `#9aa1ad` | Labels, secondary text, the previous period |
| `--accent` | `#f1f3f6` | `#181b21` | Hover surface |
| `--primary` | `oklch(73.3% 0.158 68.6)` (`#e8930c`) | `oklch(78.2% 0.158 72.3)` (`#f5a524`) | The primary button, the selected metric's underline, the chart series |
| `--primary-hover` | `oklch(66.9% 0.148 65.8)` | `oklch(82.3% 0.141 76.9)` | The primary button's hover and press |
| `--primary-foreground` | `#0d1117` | `#0b0c0f` | Text on `--primary`, never white |
| `--primary-text` | `oklch(53.6% 0.128 58.1)` | as `--primary` | Links and accent text: 5.4:1 on white, where `--primary` is 2.4:1 |
| `--tint` | `oklch(96% 0.03 78.8)` | `oklch(25.5% 0.03 70)` | Breakdown bars, a selected row |
| `--ring` | as `--primary-text` | as `--primary` | The focus ring: 2 px, offset 2 px |
| `--up`, `--down` | `#16794a`, `#c0352b` | `#4cc38a`, `#ff7b70` | A change that is good, bad |
| `--live` | `#1f9d5a` | `#4cc38a` | The realtime dot |
| `--chart-1`, `--chart-2` | `--primary`, `--muted-foreground` | the same | The period (area at 12% in light, 7% in dark), the previous period (dashed) |

- Amber is rare: one primary button a screen, the selected metric, the chart series, the logo's dot, the calendar's selected day, and links ("Create one", "Cancel"). Text in amber on a light ground uses `--primary-text`. A link inside a sentence is underlined too, since its colour is close to the text around it (WCAG 1.4.1); a link standing alone ("Cancel") is not.
- A change shows an arrow for its direction and a colour for good or bad: bounce rate down 3 pts is a down arrow in `--up`. The arrow keeps it readable without colour.
- Live is green, and waiting ("Waiting for the first event") is grey: amber means primary, never a warning.
- Every pair passes WCAG AA in both themes, the 11 px labels included.
- shadcn's other names map onto the palette in `@theme inline`: `card-foreground`, `popover-foreground`, `accent-foreground` and `secondary-foreground` are `--foreground`, `muted` and `secondary` are `--accent`, and `--destructive` is `--down`. There is no warning colour: a notice, such as "Verify your email", sits on `--accent`.

### Type

Geist for the interface, Geist Mono for numbers, paths, axis labels and deltas. Both are SIL OFL, self-hosted as variable `woff2` with the Latin subset, `font-display: swap`, and Geist preloaded, so the LCP budget holds. Weights 400, 500 and 600.

| Role | Style |
|---|---|
| Label (stat names, column heads, "Filters"), `label-caps` | 11 px, 500, uppercase, letter-spacing 0.06em, `--muted-foreground` |
| Small (footer, hints, legend, field labels at 13 px, 500) | 12 to 13 px |
| Body, rows, controls | 14 px, line height 1.4 |
| The domain in the header | 15 px, 600, letter-spacing -0.01em |
| Page heading (form titles, "Sites") | 24 px, 600, letter-spacing -0.02em |
| Stat value | 28 px, 600, letter-spacing -0.02em |

### Shape and space

- Radius: 4 px for controls, chips, rows and the focus ring; 6 px for panels, cards, popovers and menus; 3 px for bars; 2 px for flags.
- The focus ring is a 2 px `--ring` outline, 2 px outside the element; a text field draws it over its own border instead (offset -1 px, the border hidden), and a stat card, flush against its panel's clipping edges, inside itself (offset -2 px). It shows at once: no transition animates the outline.
- 1 px hairlines in `--border`; no shadows, except on popovers and the tooltip.
- A 4 px spacing grid. The shell's rows are at most 1296 px wide, with 32 px side padding from 1024 px up (24 px from 640 px, 12 px below): 1216 px of content at 1280 px, 1232 px from 1296 px up.
- Controls and breakdown rows are 32 px tall (a 26 px icon button beside the domain), form fields 38 px, a form's primary button 40 px, the header at least 56 px.
- Tabs are 40 px tall and 18 px apart, the label in `--muted-foreground`, the selected one in `--foreground` with a 2 px `--foreground` underline. A tab's text is short where the panel's name says the rest (Pages, Entry, Exit); the "Show more" dialog keeps the full name ("Entry pages").

### Pieces

- **Header:** one header on every logged-in page, on `--card`. The logo on the left and, on the right, `ThemeToggle` (a 32 px bordered button with a half-filled circle, opening the Light / Dark / System menu) and the account menu (a 32 px icon button). The dashboard adds, through `ShellSlot`, a `/` (hidden under 640 px), the domain as the `<h1>` with `SiteSwitcher`'s chevron, and `RealtimeBadge` after the logo, and `DateRangePicker` before the theme toggle. The other pages but the sites list, the install guide included, show, after the logo, a `/` and "All sites" with a chevron (15 px, 600): a menu of the user's sites and "All sites" (`SitesMenu`, in the shell, which leaves when a page fills `header-start`, as the dashboard does); they keep their own `<h1>` in the page. A page with nothing of its own on the right shows the user's email there as muted 13 px text from 640 px up. The two groups sit at the ends of one line and start a line each when they wrap at phone width.
- **Stat cards** share one panel with the chart, as many to a row as fit at 136 px or more, divided by hairlines. Each has its label above, and the value (28 px) with its change against the previous period beside it on one baseline, in 12 px Geist Mono: a 12 px arrow for the direction and the size unsigned (`12%`, `3 pts` for bounce rate, `8s` or `1m 15s` for visit duration), in `--up` when good and `--down` when bad; `0%` is muted with no arrow, and no previous period shows nothing. The change drops below the value when the card is narrow; a card is 110 px tall, room for both lines. The selected card has a 2 px `--primary` underline and a `--foreground` label. In its bottom-right corner, at its padding and the change row's height, each card draws its metric's trend over the period, a 48 x 18 sparkline (`Sparkline`, `aria-hidden`) with one point per bucket of the timeseries, in `--primary` on the selected card and `--muted-foreground` on the others; a bucket with no visits draws as 0 on every line, bounce rate and visit duration included, as the chart draws it. The line shows only on a card at least 160 px wide (a container query on its 124 px content box) and hides on a narrower one, so it never covers the label, the number or the change. Under 640 px the cards go two a row, the first across both.
- **Chart:** below the cards in the same panel, under a 13 px `--muted-foreground` heading ("Unique visitors per day", or "per hour", then " · compared with the previous 30 days" in `--foreground`) with, at its right, the legend in 12 px `--muted-foreground` ("This period" after a 14 px solid `--chart-1` swatch, "Previous period" after a dashed `--chart-2` one; chart mode only) and "Show as table" (a 26 px bordered button). The period as a 2 px `--primary` line of straight segments over an area at 12% (7% in dark), the previous period as a 1.25 px dashed (4 4) `--chart-2` line at 70% under it, the y scale covering both, gridlines in `--grid` at each y label (the top one included), the baseline in `--border`, axis labels in 11 px Geist Mono: the y labels in a 34 px column, the x labels in a 26 px row, the first at the left edge and the last at the right one. The hovered bucket has a faint vertical line and a ringed dot. The tooltip inverts the theme (`--foreground` ground, `--card` text, dark on the light theme and light on the dark one) and sits clear of the line; with a comparison it adds the previous bucket's value, muted ("· prev 330").
- **Breakdown panels** go two a row while each can be 520 px wide, else one. A panel's top strip, over a hairline, holds its tabs (or the Countries `<h2>`) and, at the right, the metric's label ("Visitors", or "Visits" for entry and exit pages); the tabs stay on one row, which scrolls sideways inside the panel when it is too narrow (no scrollbar shown; a focused tab scrolls into view, its ring inside the row's 4 px padding). A tab panel shows the focus ring when it takes focus. "Show more" sits at the bottom left, a muted 13 px ghost button with a chevron; the DB-IP credit at the bottom right.
- **Breakdown rows:** 32 px rows with no gap, each with the 16 px icon, the name (cut with an ellipsis; pages in 13 px Geist Mono), a `--tint` bar behind the row (3 px in from its top and bottom, radius 3 px) sized against the largest value, and the compact count on the right in Geist Mono. A hovered row takes `--accent`. A direct visit reads "Direct / None", while its filter and the API keep `Direct`.
- **Sites table:** under the `<h1>` "Sites" and the muted "Visitors in the last 30 days", with the primary "Add a site" (a plus before it) at the right, one bordered `--card` panel holding a `<table>`: a 36 px header row of `label-caps` (Site, Trend, Visitors, Change), then 60 px rows over hairlines, `--accent` on hover. A row: a 24 px letter avatar (the domain's first letter, uppercase, in `--primary-text` on `--tint`), the domain at 500 (cut with an ellipsis), an 88 x 24 sparkline of the 30 days (a 1.5 px polyline in `--chart-1`, `--chart-2` when the change is down, `aria-hidden`), the visitors compact in Geist Mono with the exact count in `title`, the change as on the stat cards (`Change`), and a muted chevron. The domain's link stretches over the row (its `::after` covers it), so a press anywhere opens the dashboard; the visitors' `title` sits under it, so the link carries the exact count in its own `title` ("8,412 visitors in the last 30 days"), shown anywhere on the row; a waiting or failed row has none. A site whose 30 days have 0 visitors and whose install check says `false` reads "Waiting for the first event" in muted 13 px after a dashed dot, across the visitors and change, with a dashed globe instead of the avatar and no sparkline; under the table it gets a dashed callout: "<domain> hasn't sent an event yet", "Add the snippet to the site's `<head>`, then open a page." and an outline "Install the snippet" link to its page. Under 640 px the trend and chevron columns hide. The footer's end slot reads "4 sites · each counted in its own timezone" ("1 site"), in the footer's sans.
- **Filters:** the "Filters" label, then a 28 px chip per filter on `--card` with its × button: the property and operator ("Country is") in `--muted-foreground`, the value ("Germany") in `--foreground` at 500.
- **Realtime badge:** a 26 px bordered chip: a 7 px `--live` dot in a faint `--live` ring, the count in Geist Mono and `--foreground`, then "current visitors" in 12.5 px `--muted-foreground`.
- **Forms** (login, register, verify email, password reset, add site): a centred column 360 to 400 px wide, its heading and subheading centred above it; labels and fields stay left-aligned, a 13 px label 6 px above its field (line height 1.4, like the body), a hint under a field in 12.5 px `--muted-foreground`, the primary button (40 px) spans the column, and secondary links (13 px, `--primary-text`) sit centred below it. The logged-out pages sit on `--card`, with the large logo above the heading and the footer at the bottom; login ends with a note that signing in sets a first-party session cookie and visitors get none. In-app forms keep the app header above and sit in a bordered `--card` panel (24 px padding), centred between the header and the footer, with "Cancel" below it.
- **Footer** on every page: a hairline above, the 16 px mark and `© <year> Mieru` in 12.5 px `--muted-foreground`; no links until the pages exist (Docs, Privacy, Terms, Contact come with the landing page). The dashboard adds "Times in <site timezone>" in Geist Mono on the right, and the sites table the site count, through `ShellSlot`, below the © line at phone width. On a short page it stays at the bottom of the window.

### Logo

A viewfinder mark (four corner brackets in `--foreground` around a `--primary` dot) beside the wordmark "mieru" in Geist Mono 600, letter-spacing -0.02em: a 20 px mark with a 15 px wordmark in the header, 28 px with 19 px above the auth forms, and the 16 px mark alone before the footer's `© <year> Mieru`. The mark alone is the favicon and reads at 16 px: the SVG follows the browser's light or dark scheme, and the PNG fallbacks (32 px, and the 180 px Apple touch icon) are the mark on a dark tile.

### Icons

- **Interface:** `lucide-react` stroke icons, at 16 px.
- **Brand logos** are svg-logos' coloured logos (CC0, from `@iconify-json/logos` 1.2.21): 28 files in `pages/site/ui/icons/`, each one icon's body in its own viewBox, with the licence in `NOTICE.txt`. Each is its own hashed asset (imported with `?url&no-inline`, so never in a chunk or a data URL), an `<img>` the browser fetches only when its row renders. The three brands svg-logos lacks (Baidu, Ecosia, Wikipedia) are `simple-icons` marks, imported one by one and drawn inline in their `hex`. A black logo (Apple, GitHub, Instagram, OpenAI, TikTok, X, Wikipedia) is inverted on the dark theme (`dark:invert`), so it reads there with no tile or ring. `pages/site/lib/icons.ts` maps a value to its logo, `pages/site/ui/icons/marks.ts` holds the logo URLs and the three marks, and `BreakdownIcon` draws them.
- **Sources:** the writer's names (Google, Bing, DuckDuckGo, Baidu, Ecosia, Brave Search, Facebook, Instagram, X, LinkedIn, Reddit, Hacker News, YouTube, GitHub, Pinterest, TikTok, Telegram, ChatGPT with OpenAI's logo, Perplexity, Wikipedia), and a bare host by its domain or any subdomain of it (`gist.github.com` is GitHub, `t.co` is X, `notgithub.com` is not). "Direct / None" gets a link glyph, and any other source a globe, Yahoo and Yandex too (svg-logos has only their wordmarks). Nothing is fetched, so the set grows by a code change.
- **Browsers and OS:** Chrome, Edge, Firefox, Safari, Opera, Vivaldi, Facebook and Instagram; Windows, macOS and iOS (Apple's logo), Android and Linux (Tux). The rest, Samsung Internet, Yandex Browser and ChromeOS among them, get a generic glyph (a window, a monitor).
- **Countries:** `flag-icons` (MIT) 4:3 SVG flags at 16 × 12 px with radius 2 px and a faint inner outline. Each is its own hashed asset file (imported with `?url&no-inline`, so Vite never inlines one as a data URL), and the browser fetches it only when its row renders. `ZZ` (unknown), or a code with no flag, gets a blank `--border` flag.
- The generic glyphs are `lucide-react` icons in `--muted-foreground`. Every icon is decorative next to its name (`aria-hidden`), and the URLs of the logos and flags load with the dashboard's chunk, never on the login page.

## The dashboard

```text
┌────────────────────────────────────────────────────────────┐
│ mieru / example.com ▾ ● 7 current visitors [30 days ▾] ◐ ☺ │
├────────────────────────────────────────────────────────────┤
│ Filters: [ Source is Google × ]  + Add filter              │
├────────────────────────────────────────────────────────────┤
│ Visitors │ Visits │ Pageviews │ Bounce rate │ Duration     │
│   1.2k   │  1.5k  │   4.1k    │    41%      │  2m 31s      │
├────────────────────────────────────────────────────────────┤
│ chart of the metric, by hour (up to 2 days) or by day      │
├─────────────────────────────┬──────────────────────────────┤
│ Sources | UTM               │ Pages | Entry | Exit         │
│ ▇▇▇▇▇▇▇▇ Google        430  │ ▇▇▇▇▇▇▇ /pricing        310  │
│ ▇▇▇▇ news.ycombinator  210  │ ...              Show more   │
├─────────────────────────────┼──────────────────────────────┤
│ Countries                   │ Devices | Browsers | OS      │
└─────────────────────────────┴──────────────────────────────┘
```

| Component | Behaviour |
|---|---|
| `DashboardHeader` | The dashboard's part of the app header, put there through `ShellSlot` (`header-start`, `header-end`): the domain as the `<h1>`, `SiteSwitcher` (the user's sites, the current one marked, and "All sites"), `RealtimeBadge`, `DateRangePicker`. The page body has no header row of its own |
| `DateRangePicker` | Presets (Today, Yesterday, Last 7 days, Last 30 days, This month, Last 12 months) and "Custom range…": shadcn's Calendar (react-day-picker) in a popover, a lazy chunk loaded on open, since few users need it (native date inputs can't show a range). No day after the site's today; Apply writes `period=custom&from&to`, at most 366 days |
| `RealtimeBadge` | A chip: "7 current visitors" ("1 current visitor"), polled every 30 s, updated silently (no live region). A skeleton while it loads; a failed first load shows nothing, a failed poll keeps the last number |
| `FilterBar` | Always shown: the "Filters" label (which names the list), one chip per filter ("Source is Google"), its × button ("Remove filter: Source is Google") removing the URL param, then "+ Add filter" (a ghost button, its plus `aria-hidden`). That opens a menu of the properties not yet filtered, by `FILTER_LABELS`, each a submenu that loads the property's first 100 values under the current view when opened: "Loading…", "No values" or "Couldn't load values" (no retry; reopening asks again) as disabled items, else one item per value, a country by its name (its code goes to the URL). Picking one adds its filter through `withFilter` and closes the menu; nothing reaches the URL before. A value holding `;` is a disabled item. A submenu is as wide as the room beside the menu (20rem at most), since a 320 px screen has none on either side; a long value is cut with an ellipsis, whole in its `title`. With all eleven filtered, the button is gone: a pick that removes it moves focus to the new chip's ×, and a page opened fully filtered keeps its focus |
| `StatCards` | Five toggle buttons (`aria-pressed`) that set `metric`, in one panel with `VisitorsChart`. Compact counts, the exact value in `title`. Each card's change from the aggregate's `compare=previous_period`, its arrow `aria-hidden`; the button's name ends with it in words ("Unique visitors 845, up 12% on the previous period", "down 3 points", "unchanged"), and says nothing of it for a `null`. Each card's trend line reads the timeseries `Dashboard` already runs (its `timeseries` prop, no request of its own): `cardTrend` gives one value per bucket of `points`, never `comparison`, `?? 0` for every metric, so a bucket with no visits is 0 on every line, as the chart draws it; the line is decorative and leaves the name as it is. The name's comma is an unseen (0 px) character in the number's own box, since a browser joins the flex items' text with a space; `Change` alone reads "up 12% on the previous period" (`changeWords`), as in a `/sites` cell |
| `VisitorsChart` | A visx area chart of `metric` in `--chart-1`, no animation. Hover, or the arrow keys once focused, shows a bucket's exact value in a tooltip a screen reader hears too. "Show as table" (`aria-pressed`, local state) swaps in a table of the same points. The timeseries asks `compare=previous_period`; its `comparison`, paired with the points by index, is the dashed line, the tooltip's "prev" (the live region's "previous"), and the table's last column "Previous", blank past the comparison's end. The heading names it by `comparisonPhrase`: "yesterday" for today, "the day before" for yesterday or one day, else "the previous N days", N the comparison's days. An empty `comparison` shows no suffix, legend, line or column. Day buckets labelled by day and month, hour buckets by the API's local hour (`03:00`, or `Nov 3, 03:00` across two days), never the browser's zone. Switching sites remounts the dashboard, so one site's numbers never show under another's name |
| `BreakdownPanel` | Sources (with UTM tabs), Pages (entry, exit), Countries (one tab, so an `<h2>` and no tablist, with the DB-IP credit), Devices (browsers, OS). The visible tab's top 10 as rows: a button ("Add filter: Source is Google") with the row's icon (`BreakdownIcon`), over a bar sized against the largest count, the compact count beside it, described by the count and the strip's metric label (the column's name, such as "Source", is there for a screen reader only). A click adds the filter. A value holding `;` is plain text, since `filters` can't carry it. "Show more" when the tab has over 10 values |
| `BreakdownDialog` | "Show more"'s dialog, titled by the tab: 100 rows a page, "Load more" while there is a next page. A row adds its filter and closes it; focus goes to the panel's active tab (or the Countries heading), since "Show more" can vanish under the filter. Escape returns focus to "Show more" |
| `InstallCheck` | Replaces the dashboard on a site without events: the domain as `<h1>`, the `<h2>` "Install the snippet", the API's snippet as text in a `<pre>` (a named, focusable region, since it scrolls sideways at 320 px) and "Copy snippet" with a toast either way. A `role="status"` line goes from "Waiting for the first event…" to "Installed" with "Open the dashboard". After 10 minutes it stops and offers "Check again", which asks at once and waits 10 more |
| `AddSiteForm` | "Domain": the client checks only non-empty and at most 253 characters; the server's `clean_domain` does the rest. "Timezone": a native `<select>` of `Intl.supportedValuesOf('timeZone')` plus `UTC`, preset to the browser's zone (Chromium's legacy names like `Europe/Kiev` are fine: the server's `zoneinfo` knows them). `invalid_domain` (422) and `conflict` (409) show under Domain, other errors at the top. Success toasts and opens the site's page |

**Text from visitors** (page paths, referrers, UTM values) is rendered as text, never as HTML. A link to a referrer opens only `http(s)` URLs, with `rel="noopener noreferrer nofollow"`. `dangerouslySetInnerHTML` is blocked by lint (`react/no-danger`), with no exception.

## Loading, empty and error states

| Situation | What the user sees |
|---|---|
| First load of a page | Skeletons with the final dimensions (no layout shift) |
| Filter or period change | Previous data, dimmed, with a thin progress bar; no skeletons. The stat cards keep the previous period's trend lines, dimmed with their numbers. A breakdown panel dims its own list (`aria-busy`), only while its tab stays the same |
| Breakdown tab switch | A skeleton under the column headers, never the previous tab's rows |
| Site has no events yet | The install guide instead of empty charts. A failed install check (a 503, say) shows the dashboard, never the guide |
| No sites yet | "No sites yet" with an "Add a site" link to `/sites/new`; no table and no site count in the footer |
| A row of `/sites` fails | Its visitors summary failed: "Visitors unavailable" with "Retry" on that row only; the other rows load as usual. A failed trend alone just leaves the sparkline out |
| Period without visitors | The chart says "No visitors <periodPhrase>"; a breakdown tab says "No <noun> <periodPhrase>" ("No operating systems in the last 7 days"), no full stop |
| One panel fails | That panel shows "Couldn't load <what>." (a breakdown names its noun: "Couldn't load sources.") and "Retry"; the rest of the page works. While the timeseries loads, is busy or fails, the stat cards show their numbers with no trend line, no skeleton and no error: the chart reports it. A failure after a view change shows the error, never the previous view's rows |
| `stats_unavailable` (503) | "Stats are busy. Retrying…", then automatic retries; no "Retry" button |
| 401 | Back to login, then back to the same page and view |
| Site not found or not yours (404) | A not-found page with a link to `/sites` |
| Form errors (`validation_failed`) | Messages under the fields named in `details`; others at the top of the form |
| 429 | "Too many attempts. Try again in a minute." |
| Network down | "Can't reach Mieru" with "Retry"; polling resumes by itself |
| Anything unexpected | The route's error boundary: a short message, "Reload", and the request id to quote |

Mutations also report success or failure with a toast (shadcn's `sonner`), always in addition to the inline state.

## Testing

| Layer | Tool | What it covers | Where |
|---|---|---|---|
| Unit | Vitest | Pure logic: the search-param schema, filters to the API string, formatting | next to the code, `*.test.ts` |
| Component | Vitest + Testing Library, MSW | Behaviour: a row click adds a filter, removing a chip, empty and error states, form validation | next to the code, `*.test.tsx` |
| Contract | CI diff of `schema.d.ts` | The client matches the API | CI |
| End to end | Playwright + `@axe-core/playwright` | User journeys on the real stack with seeded data | `apps/web/e2e/` |
| Size | `pnpm --dir apps/web size` | The budgets of "Quality bar" | CI |
| Lab vitals | Lighthouse CI (`pnpm --dir apps/web lighthouse`) | LCP, CLS and TBT on five pages, FCP reported | `apps/web/lighthouserc.mjs`, CI after the journeys |

The rules for tests written by agents ([conventions.md](conventions.md), "Tests written by agents") apply here too.

**Component tests**
- Query by role and name (`getByRole('button', { name: 'Remove filter: Source is Google' })`), which doubles as an accessibility check. `data-testid` only where nothing accessible exists.
- The network is mocked at the edge with MSW, with handlers typed from `schema.d.ts`. Never mock a component's own hooks.
- Dashboard tests render the whole app at `/sites/1?...` (`renderDashboard` in `src/test/dashboard.ts`), with MSW handlers for the stats endpoints that answer 422 unless all five card metrics are asked for. jsdom has no `ResizeObserver`; `src/test/setup.ts` stubs it, so the chart stays at width 0 and the tests read its table.
- `format.test.ts` runs in `Pacific/Kiritimati`, so a label moved into the browser's zone shows.

**End-to-end journeys**

| Journey | What it does |
|---|---|
| `auth` | Register, verify through the link the worker posts to the Resend stub, log in, log out |
| `password reset` | "Forgot password?", the reset link the worker posts to the stub, no post on opening it, a new password, the notice, a login with it; another browser logged in to the account is sent to `/login`; axe in both themes, the two pages at 320 px |
| `onboarding` | Add a site through the form, see the snippet, copy it, seed one event, watch "Installed" turn green within 15 s, open the dashboard |
| `dashboard` | The cards, the realtime badge, the 7-day and today's buckets in the table, a trend line in each card on Last 7 days with one Visitors point per bucket of the API's timeseries, the Visitors line in `stroke-primary`, the Pageviews card, a reload |
| `dashboard comparison` | On Last 7 days: each card's change against the API's `compare=previous_period`, the heading's days, the legend, the dashed line, the tooltip's "prev", the table's "Previous" column, axe in both themes |
| `sites` | A stood-up site's visitors and change against the API's `compare=previous_period`, its letter and sparkline, a second site (`addSite`) waiting with its callout and "Install the snippet", the footer's count, axe in both themes, 320 px with the trend hidden, a press on the visitors opening the dashboard |
| `dashboard panels` | Each panel's first tab, UTM campaigns, the countries and their credit, the badge, at 320 px |
| `filter` | A source row, then a country row, a reload, then removing the chips; "+ Add filter": the eleven properties, a source's values, a pick that filters the cards, ten properties left; at 320 px the Source submenu and each value inside the screen |
| `focus` | Focus lands on the new page's `<h1>` after a navigation |

- `auth`, `password reset`, `dashboard`, `dashboard panels` and `onboarding` run axe on every page they visit, in both themes; `filter` runs it after its row clicks and after "+ Add filter"; `focus` doesn't.
- The stand, `e2e/stand.ts`, holds what the journeys share: `logInNewUser` (register and verify through the API, log in through the page), `seed` (runs `mieru.tools.seed`), `standUp` (a new user and a site created by `POST /api/v1/sites` with 400 events over 20 days), `addSite` (one more site for the logged-in user, without events), and the checks `logIn`, `useTheme`, `checkPage` (theme plus `expectNoAxeViolations`), `expectNoSidewaysScroll`, `expectInside` and `CARDS`.
- Expected numbers come from the API through `page.request`, never hard-coded, so old rows in a developer's ClickHouse can't break a test. The seed has no list over 10 values, so "Show more" is proven by component tests only.
- `onboarding` runs once per theme, reads the copied snippet back from the clipboard, and emulates `prefers-reduced-motion` so axe never sees a toast mid-fade. The tracker refuses to send under `navigator.webdriver` ([architecture/tracker.md](architecture/tracker.md)), so the first event comes from `mieru.tools.seed --events 1 --days 1`. It checks `/sites/new` and the guide at 320 px, and picks `Asia/Tokyo`, a zone name Chromium and the server share.

**Lighthouse CI** is its own command, never part of `pnpm test:e2e` (the Playwright project `lighthouse-setup` exists only under `LIGHTHOUSE=1`). It needs `docker compose up -d` and the api already running on :8000, because lhci measures after Playwright's servers have exited; CI starts the api in the background after the journeys. Playwright starts the Resend stub and the worker itself, as for the journeys, because the setup's sign-up reads its verify link from the stub.
1. `e2e/lighthouse.setup.ts` runs `standUp` and writes the site's id and the session cookie to `.lighthouseci/stand.json` (gitignored).
2. `lhci collect` runs three times on `/login` and `/register`, then again with `--additive` and `LIGHTHOUSE_PAGES=app` on `/sites`, `/sites/new` and `/sites/<id>` with the cookie in `extraHeaders`. Each serves the build through `vite preview` on `localhost`, where Faro never starts.
3. `lhci upload` writes `.lighthouseci/report/` before `lhci assert` checks each page's median, so a failing run still leaves its report; CI uploads it as the `lighthouse-report` artifact.

The assertions, in `lighthouserc.mjs` with the desktop preset: LCP ≤ 2000 ms, CLS ≤ 0.05, Total Blocking Time ≤ 200 ms. FCP is reported, not asserted.

## Watching in production

Real users' browsers report to Grafana Cloud Frontend Observability through the Faro Web SDK (no tracing, no replay). It needs no backend work, and the server's monitoring already lives in Grafana Cloud. Cost: a third party sees the dashboard's own users' page loads, never a tracked site's visitors. The tracker and ingest never load Faro ([conventions.md](conventions.md), "Privacy guarantees and the privacy test").

`src/shared/lib/faro.ts` holds the start rules and the reports. `src/shared/lib/faro-start.ts` holds the SDK, its config, `beforeSend`, the views and the version from `index.html`; only `faro.ts`'s dynamic `import()` reaches it.

- **Sends:** web vitals (FCP, LCP, INP, CLS, TTFB), page loads, the app's `fetch` timings, uncaught errors and rejections minus the noise in `ignoreErrors` (`ResizeObserver` loop messages, the opaque `Script error.`, `chrome-extension://` and `moz-extension://` scripts). The app pushes two more: the error the root route's `errorComponent` shows (`reportError`, once per error), and an `api_error` event from the API client's `errors` middleware with the route template (`/api/v1/sites/{site_id}`) and the status, or `network` when `fetch` failed (`reportApiError`). A 4xx is the app working and isn't reported, nor is `network` while the page is going away (`beforeunload` or `pagehide`, cleared by `pageshow`), since a reload aborts fetches in flight.
- **Starts** once per page, after the first render, when the browser is idle (`requestIdleCallback`, else a 2 s timeout). The root route starts it, and so does its `errorComponent` when a page's first load fails, reporting its error once Faro runs. Only on an `https:` origin whose host isn't `localhost`, or anywhere with `localStorage.mieru_faro` set to `"on"`; never while `FARO_COLLECTOR_URL` is empty. The environment reported is `location.hostname`.
- **Never sends:** user meta, email or user id; persistent sessions (a new one per tab); geolocation; the console. `beforeSend` strips the query string from every URL in every item (page, resource timings, stack frames, messages), templates site ids (`/sites/$siteId`, `/api/v1/sites/{site_id}`), and drops the raw user agent (`meta.browser.userAgent`), keeping Faro's parsed browser fields. Views are route patterns, never real ids.
- **Failure** of a load, start or send never breaks or slows the app and is never shown; reports before the start or after a failed load are dropped. A failed load of the `faro-start` chunk fires `vite:preloadError` like a missing route chunk. While that import is in flight `isLoadingFaro()` is true, so the root route's reload-once listener leaves the event alone and Faro's start drops the error. It is a flag, not a listener of Faro's own, because Chrome runs a window's listeners in the order they were added. A route chunk failing in that same moment reloads on the next page load.

## Not in the MVP

- Site settings (`/sites/$siteId/settings`): the API's update and delete exist, the page doesn't.
- Shared public dashboards, goals and conversions, comparison with the previous period (with arrows that use text as well as colour), CSV export, billing and notification settings. Their routes are reserved (see "Routes"); the stories are in [product.md](product.md).
- More languages: the UI is English, and formatting already follows the browser's locale through `Intl`. An i18n library comes with the second language.
- Installing as an app, offline mode, push notifications.
- Visual regression tests, once the design settles.
