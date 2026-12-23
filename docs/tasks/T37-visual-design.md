---
id: T37
title: Visual design
status: build
features: []
depends: [T34, T36]
branch: t37-visual-design
tier: standard
---

# T37 Visual design

## Goal
The dashboard, the forms and the shell look like `docs/frontend.md` "Visual design" in both themes: the amber-on-grey tokens, self-hosted Geist, the logo and favicon, the merged header, the footer, the stat cards, chart and breakdown rows with bundled icons and SVG flags. Screenshot tests lock the dashboard, login and add-site pages, so a later change can't drift from the design unnoticed.

## Context pack
- **Docs:** `docs/frontend.md` "Visual design" (all of it: the design to build), "Code layout" (where the code goes, design tokens), "Quality bar" (budgets, WCAG 2.2 AA), "Rendering and deploy" (CSP `font-src 'self'`, `img-src 'self' data:`; the Caddy cache table), "Testing" (journeys, axe in both themes, the stand); `docs/conventions.md` "Code style" (TypeScript and React), "Tests written by agents".
- **Code to follow:** `apps/web/src/app/styles.css` (tokens as CSS variables mapped through `@theme inline`); `apps/web/src/app/layout/AppShell.tsx`, `AuthLayout.tsx` (the shells); `apps/web/src/pages/site/ui/DashboardHeader.tsx` (what moves into the app header); `BreakdownList.tsx:62` (the row, today with `flagEmoji`); `StatCards.tsx`, `AreaChart.tsx` (classes on the visx marks); `apps/web/playwright.config.ts` (the `LIGHTHOUSE` project pattern the visual project copies); `apps/web/e2e/stand.ts` (`useTheme`, `checkPage`); `src/test/dashboard.ts` (`renderDashboard` renders the whole app).
- **Rules for this task:**
  - Components use tokens through Tailwind classes, never raw colours; the only literal colours are the token values in `styles.css` and the favicon files.
  - Amber appears only where "Visual design" lists it. `--warning`, `--destructive`, `--muted`, `--secondary` take palette values (`--destructive` is `--down`; `--warning` is a neutral surface, never amber). A token no code uses is removed.
  - The app fetches nothing from another origin: fonts, icons and flags are files of the build. CSP stays as it is.
  - Flags are separate asset files fetched when their row renders, never inlined into a JS chunk. Brand marks come from `simple-icons` (CC0) and are tree-shaken, imported one by one.
  - Every budget of "Quality bar" holds; update "Last measured" with the new numbers.
  - Every page keeps zero axe violations in both themes, works at 320 px with no sideways scroll, and keeps its `<h1>` (focus after navigation looks for the first `h1`).
  - `shared/ui` components change only as design-system edits (heights, radii, tokens), keeping their exports.
  - Existing tests are never weakened. A test whose locator breaks because an element moved may get a new locator, never a looser assertion; report each such edit. `flagEmoji` and its tests in `format.test.ts` go together, replaced by the flag helper and its tests (approved at gate 1).
  - Screenshots compare against Linux baselines rendered by Playwright's pinned Docker image, locally and in CI; never against a host browser.

## Scope
- **In:** the tokens and radii; Geist and Geist Mono; the logo (`Logo`), the favicon SVG with PNG fallbacks; the header (logo, `/`, domain, `SiteSwitcher`, `RealtimeBadge` left; `DateRangePicker`, `ThemeToggle`, `AccountMenu` right); the footer; the centred forms (login, register, verify email, add site); stat cards, chart, breakdown rows, tabs; source, browser and OS icons and SVG flags; the screenshot tests and their CI step.
- **Out:** the stat-card delta and the chart's previous-period line: the API's `change` is always null until comparison (D8, after the launch); the layout keeps room for them. Footer links: no Docs, Privacy, Terms or Contact pages exist yet (the landing page, after the launch). Password reset: not built. A brand `simple-icons` lacks (Bing, Yahoo, Yandex, LinkedIn, Edge, Samsung Internet, Windows, ChromeOS) gets the generic glyph.
- **Files allowed to change:**
  - `apps/web/src/app/styles.css`, `apps/web/src/app/styles.test.ts`, `apps/web/src/app/fonts/*` (two `woff2` and `OFL.txt`), `apps/web/src/app/icons/*` (favicon PNGs)
  - `apps/web/index.html`, `apps/web/public/favicon.svg`
  - `apps/web/src/app/layout/*` (new `Logo.tsx`, `Footer.tsx`, `AppShell.test.tsx`, `Footer.test.tsx`)
  - `apps/web/src/shared/ui/*` (new `ShellSlot.tsx` and its test), `apps/web/src/shared/lib/format.ts`, `format.test.ts`
  - `apps/web/src/features/theme/ui/ThemeToggle.tsx`, `apps/web/src/entities/session/ui/UnverifiedBanner.tsx`
  - `apps/web/src/pages/{login,register,verify-email,new-site,sites,settings}/ui/*`
  - `apps/web/src/pages/site/ui/*` (new `BreakdownIcon.tsx`, `ui/icons/*`), `apps/web/src/pages/site/lib/icons.ts`, `icons.test.ts`, `apps/web/src/pages/site/index.ts`
  - `apps/web/src/test/*`
  - `apps/web/e2e/visual.spec.ts`, `apps/web/e2e/visual/*` (fixtures), `apps/web/e2e/visual.spec.ts-snapshots/*`, `apps/web/e2e/*.spec.ts` and `stand.ts` (locators only)
  - `apps/web/playwright.config.ts`, `apps/web/scripts/visual.sh`, `apps/web/package.json`, `apps/web/pnpm-lock.yaml`, `apps/web/vite.config.ts`, `apps/web/knip.json`, `apps/web/.gitignore`
  - `.github/workflows/ci.yml`, `scripts/check.sh`
  - `docs/frontend.md`, `docs/reference/layout.md`, `docs/conventions.md` ("What runs where"), `CLAUDE.md` ("Commands")

## Interfaces
- **Tokens** in `styles.css`, `:root` and `.dark`, with the values of "Visual design" "Colour": `--background`, `--card`, `--popover`, `--border`, `--input`, `--grid`, `--foreground`, `--muted-foreground`, `--accent`, `--primary`, `--primary-hover`, `--primary-foreground`, `--primary-text`, `--tint`, `--ring`, `--up`, `--down`, `--live`, `--chart-1`, `--chart-2`; each mapped in `@theme inline` as `--color-<name>`. Radii: `--radius-xs: 2px` (flags), `--radius-sm: 3px` (bars), `--radius-md: 4px` (controls, chips, rows, focus ring), `--radius-lg: 6px` (panels, cards). `--font-sans: 'Geist', <system stack>`, `--font-mono: 'Geist Mono', <mono stack>`.
- **Fonts:** `src/app/fonts/geist-latin-wght-normal.woff2` and `geist-mono-latin-wght-normal.woff2`, copied from `@fontsource-variable/geist` and `@fontsource-variable/geist-mono` 5.3.1 (OFL-1.1), `@font-face` with `font-weight: 400 600` (or the variable range), `font-display: swap`. `index.html`: `<link rel="preload" as="font" type="font/woff2" crossorigin href="/src/app/fonts/geist-latin-wght-normal.woff2">`, which Vite rewrites to the hashed `/assets/` file.
- **Favicon:** `public/favicon.svg` (the mark, theme-safe), `src/app/icons/favicon-32.png` and `apple-touch-icon.png` (180 × 180) linked from `index.html`, so they ship hashed under `/assets/` and need no Caddy change.
- **`Logo`** (`app/layout/Logo.tsx`): `<Link to="/">` with the inline SVG mark (`aria-hidden`) and the wordmark "mieru"; accessible name "Mieru".
- **`ShellSlot`** (`shared/ui/ShellSlot.tsx`): `ShellSlotsProvider` (in `AppShell`) holds three targets, `'header-start' | 'header-end' | 'footer-end'`; `<ShellSlot name="header-start">…</ShellSlot>` portals its children there, and renders them in place when no provider is mounted.
- **`Footer`** (`app/layout/Footer.tsx`): `<footer>` with `© <year> Mieru` and the `footer-end` target; in `AppShell` and `AuthLayout`. The dashboard fills `footer-end` with "Times in <site timezone>".
- **Icons:** `pages/site/lib/icons.ts`: `sourceIcon(value)`, `browserIcon(value)`, `osIcon(value)` return an icon key (a `simple-icons` mark, or `'globe' | 'link' | 'browser' | 'os'`), matching the API's names (`Google`, `Direct`, `Hacker News`, `Chrome`, `macOS`…) and, for sources, a bare host by domain suffix (`gitlab.com` → GitLab). `flagUrl(code)` returns the flag's asset URL, `null` for `ZZ` or a malformed code. `BreakdownIcon` (`pages/site/ui/BreakdownIcon.tsx`) takes `property` and `value`, renders 16 px (flags 16 × 12, `--radius-xs`), `aria-hidden`; sources, browsers, OS and countries get one, pages and UTM values none.
- **Scripts:** `pnpm --dir apps/web test:visual` runs `scripts/visual.sh`: it starts `mcr.microsoft.com/playwright:v1.65.2-noble` (pinned by digest, `--platform linux/amd64`) as a `playwright run-server`, runs `VISUAL=1 playwright test --project=visual` against it with `connectOptions.exposeNetwork: '<loopback>'`, and stops the container; extra arguments pass through (`--update-snapshots`).
- **Visual project:** only under `VISUAL=1`; `webServer` is the preview alone; every `/api/**` request is answered by `page.route` from `e2e/visual/fixtures.ts` (typed from `schema.d.ts`), the clock fixed with `page.clock.setFixedTime`, the viewport 1280 × 800. The `chromium` project ignores `visual.spec.ts`.

## Acceptance criteria
1. `styles.css` declares every token of "Colour" with its light and dark value, the four radii and the two font families. (auto: `pnpm --dir apps/web exec vitest run src/app/styles.test.ts`)
2. Geist and Geist Mono load from the page's own origin, Geist is preloaded, and no request of the three pages leaves `localhost`. (auto: `pnpm --dir apps/web test:visual`, whose spec asserts `document.fonts.check` for both families and every request's origin)
3. Every logged-in page's header holds the logo link "Mieru", the theme toggle and the account menu; on the dashboard it also holds the domain as the `<h1>`, the site switcher, the realtime badge and the date range picker, and the page body no longer has its own header row. (auto: `pnpm --dir apps/web exec vitest run src/app/layout src/pages/site/ui/SitePage.test.tsx`)
4. Every page has a footer with `© <current year> Mieru`; the dashboard's adds "Times in <site timezone>". (auto: `pnpm --dir apps/web exec vitest run src/app/layout src/pages/site`)
5. Source, browser, OS and country rows show their icon: a known name its mark, `Direct` the link glyph, an unknown source the globe, an unknown browser or OS the generic glyph, a country its SVG flag, `ZZ` the neutral glyph; pages and UTM rows none; every icon is `aria-hidden`. (auto: `pnpm --dir apps/web exec vitest run src/pages/site/lib/icons.test.ts src/pages/site/ui/BreakdownPanel.test.tsx`)
6. The size budgets hold with the fonts, icons and flags in the build, and no flag is inlined into a chunk. (auto: `pnpm --dir apps/web build:dist && pnpm --dir apps/web size && ! grep -l 'data:image/svg+xml' apps/web/dist/assets/*.js`)
7. The journeys pass with zero axe violations in both themes and no sideways scroll at 320 px. (auto: `pnpm --dir apps/web test:e2e`)
8. The screenshot tests match their baselines: the dashboard (seeded fixtures, filters and the selected Visitors card), login and add site, each in light and dark at 1280 × 800, and the dashboard in light at 390 × 844. (auto: `pnpm --dir apps/web test:visual`)
9. The app looks like "Visual design" in both themes: the amber only where listed, the logo and favicon in the browser tab, the centred forms, the footer at the bottom of a short page. (human: run the stack and the dashboard, open login, register, `/sites`, `/sites/new` and a seeded site's dashboard in both themes and at phone width)
10. CI's web job runs the screenshot tests and passes on the first push. (human: after the push, the `web` job's "Screenshot tests" step is green)

## Slices
1. **Tokens, fonts, logo, favicon:** the palette, radii and Geist across the app, `shared/ui` heights (controls 32 px, tabs 40 px), the logo in both shells, the new favicon. Criteria 1, 6. Files: `styles.css` and its test, `fonts/*`, `icons/*`, `index.html`, `favicon.svg`, `Logo.tsx`, `AppShell.tsx`, `AuthLayout.tsx`, `shared/ui/*`, `UnverifiedBanner.tsx`, `ThemeToggle.tsx`. About 300 lines.
2. **Shell and forms:** `ShellSlot`, the merged header, the footer, the centred forms. Criteria 3, 4. Files: `ShellSlot.tsx` and test, `app/layout/*` and tests, `DashboardHeader.tsx`, `Dashboard.tsx`, `SitePage.tsx`, the form pages' `ui/*`, journey locators if any break. About 350 lines.
3. **Dashboard pieces:** stat cards, chart, breakdown rows with icons and flags. Criteria 5, 6, 7. Files: `pages/site/ui/*`, `lib/icons.ts` and test, `BreakdownIcon.tsx`, `ui/icons/*`, `format.ts` and test, `package.json` (`simple-icons`, `flag-icons`), `vite.config.ts` if the flags need it. About 400 lines.
4. **Screenshot tests:** the visual project, `visual.sh`, fixtures, baselines, the CI step, `check.sh --full`, the docs. Criteria 2, 8, 10. Files: `e2e/visual*`, `playwright.config.ts`, `scripts/visual.sh`, `package.json`, `ci.yml`, `scripts/check.sh`, `docs/frontend.md`, `docs/reference/layout.md`, `docs/conventions.md`, `CLAUDE.md`. About 300 lines plus the baseline PNGs.

## Tests to write
- **Slice 1:** `src/app/styles.test.ts`: reads `styles.css` and checks each token's light and dark value, the radii and the font families (criterion 1).
- **Slice 2:** `src/shared/ui/ShellSlot.test.tsx`: portals into a provider's target, renders in place without one. `src/app/layout/AppShell.test.tsx`: the banner's logo link, theme toggle and account menu. `src/app/layout/Footer.test.tsx`: `© <year> Mieru` under a fake clock. `src/pages/site/ui/SitePage.test.tsx` (additions): the banner holds the `<h1>` domain, switcher, badge and picker; the footer says "Times in Asia/Tokyo" (criteria 3, 4).
- **Slice 3:** `src/pages/site/lib/icons.test.ts`: each mapping of criterion 5, a source host by suffix, `flagUrl` for `DE`, `ZZ` and `zz`. `BreakdownPanel.test.tsx` (additions): a country row has an `aria-hidden` flag image, a source row its mark, a page row no icon. `format.test.ts`: the flag helper's cases replace `flagEmoji`'s.
- **Slice 4:** `e2e/visual.spec.ts`: the seven screenshots, the fonts and same-origin checks (criteria 2, 8).

## Proof of done
- `pnpm --dir apps/web test:visual`: 7 screenshots and the font check pass, against baselines committed in `e2e/visual.spec.ts-snapshots/`.
- `pnpm --dir apps/web size`: every page within budget; the numbers match frontend.md "Last measured".

## Notes
- **Findings from the code (2026-12-23).** The API's `MetricValue.change` exists in `schema.d.ts` but the backend never fills it (`schemas/stats.py:28`), hence no deltas. Source values are the writer's names (`writer/sources.py` `KNOWN_SOURCES`: Bing, DuckDuckGo, Yahoo, Yandex, Baidu, Ecosia, Brave Search, Facebook, Instagram, X, LinkedIn, Reddit, Hacker News, YouTube, GitHub, Pinterest, TikTok, Telegram, ChatGPT, Perplexity, Wikipedia; Google for every `google.*`), `Direct`, a bare host, or a raw `utm_source`. Browsers: Edge, Opera, Samsung Internet, Yandex Browser, Vivaldi, Facebook, Instagram, Firefox, Chrome, Safari; OS: Windows, iOS, macOS, Android, ChromeOS, Linux (`writer/useragent.py`); anything else arrives as the writer's fallback.
- **simple-icons 16.41.0** has google, duckduckgo, baidu, ecosia, brave, x, facebook, instagram, reddit, ycombinator, github, gitlab, youtube, pinterest, tiktok, telegram, googlechrome, firefox, safari, opera, vivaldi, apple/macos/ios, android, linux; it lacks bing, yahoo, yandex, linkedin, microsoftedge, samsunginternet, windows, chromeos (checked in the tarball). Check openai/perplexity/wikipedia before mapping them. Marks render monochrome in `currentColor` (`--muted-foreground`), the calm look; flags keep their colours.
- **flag-icons 7.9.0** (MIT): `flags/4x3/<code>.svg`, lowercase codes. Vite inlines assets under 4 KB as data URLs; flags need `?no-inline` or an `assetsInlineLimit` function, and whether `import.meta.glob` reaches into `node_modules` must be checked through Context7 (Vite 8.4). If it can't, copying the SVGs into `pages/site/ui/icons/flags/` is the fallback and needs the developer's OK (a new path).
- **Fonts:** `@fontsource-variable/geist` and `geist-mono` 5.3.1 hold `files/geist-latin-wght-normal.woff2` and `files/geist-mono-latin-wght-normal.woff2`; copy them (`npm pack` into the scratchpad) with the OFL text. Vite rewrites `<link href>` in `index.html` to the hashed asset, and the same file referenced from `@font-face` gets the same hash; confirm both point at one file in `dist/`.
- **Budgets today:** `/login` 141.8 KB of 150, `/sites/$siteId` 203.6 of 250, CSS 10.2 of 30. The login page has 8 KB of room: the logo and footer must stay small and must not pull lucide or simple-icons into the entry chunk.
- **Header:** `useFocusHeadingOnNavigation` focuses `document.querySelector('h1')`, so the domain `<h1>` may live in the header. `renderDashboard` renders the whole app with `AppShell`, so the slot tests see the real portal. `DashboardHeader` may become the slot content or go; `InstallCheck` keeps its own `<h1>` in the page.
- **Screenshots:** `@playwright/test` is 1.65.2, so the image is `mcr.microsoft.com/playwright:v1.65.2-noble`. Remote browser through `npx playwright run-server --port <p> --host 0.0.0.0` in the container and `use.connectOptions: { wsEndpoint, exposeNetwork: '<loopback>' }` (check the option names through Context7). The visual project mocks every `/api/**` call, so it needs no api or databases; `webServer` is the preview alone, built first locally as the journeys do. Fixtures: a verified user, one site `example.com` in `Europe/Berlin`, period 7 days, numbers chosen by hand, a fixed clock (2026-12-15 12:00 UTC). Disable the realtime pulse and any animation (`toHaveScreenshot` defaults to `animations: 'disabled'`). CI: the web job starts the container itself; upload the diff images with the Playwright report on failure.
- **Fonts and determinism:** wait for `document.fonts.ready` before each screenshot.
- **Risk:** the first push is the real proof of criterion 10. If CI's amd64 render differs from the local emulated one, regenerate the baselines from CI's report and amend.

## Review
