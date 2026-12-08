---
id: T20
title: Web foundation
mode: agent
status: build
features: [A1]
depends: [T16, T17]
branch: t20-web-foundation
---

# T20 Web foundation

## Goal
A person signs up, verifies their email by clicking the emailed link, logs in, sees their sites and logs out, in the React app on the API's origin. Every PR type-checks, lints, tests and sizes the app, diffs its API types against the backend, and runs the auth journey in CI. Serving it in production is T28.

## Context to read
- `docs/frontend.md` sections 1-7, 9 and 10 (section 8's dashboard parts are T21-T23)
- `docs/architecture/api.md` "Auth endpoints" and "Sites endpoints"; `decisions.md` rows 59 (the IP hash for the limiter) and 61 (who sets an unverified account's password)
- `docs/conventions.md` sections 1 (the `apps/web` tree), 4 (TypeScript and React), 5 (error codes), 7.3
- Patterns: `apps/tracker/package.json` and the `tracker` job in `.github/workflows/ci.yml` (pnpm from `packageManager`, Node 24, pinned actions); `apps/backend/src/mieru/api/app.py` `create_app` (builds the app and its OpenAPI schema without connecting); `core/email.py` `OutboxMailer` (one 8bit `.eml` per email, names sort by time); `core/errors.py` `_validation_error` (`details.errors[].loc`) next to the services' `details.reason`

## Scope
- **In:**
  - The app in `apps/web/`: Vite, React, TypeScript (`strict`, `noUncheckedIndexedAccess`), the `@/` alias, Tailwind v4 tokens in `src/styles.css` (light and dark), the shadcn components the pages use, ESLint and Prettier per conventions section 4. `dev` on port 3000 proxies `/api` to `localhost:8000`, and `preview` proxies the same.
  - Routes: `__root.tsx` (error boundary with the request id, not-found page, one reload on `vite:preloadError`), `login.tsx`, `register.tsx`, `verify-email.tsx`, `_app.tsx` (the session guard and the shell), `_app/index.tsx` (redirect), `_app/sites/index.tsx`, `_app/sites/$siteId/index.tsx` (a stub: loads the site, its domain as `<h1>`, the not-found page on `404`; T21 builds the dashboard), `_app/settings.tsx` (the email, verified or not, and "Log out"). `autoCodeSplitting`, `defaultPreload: 'intent'`, `document.title` per route, focus on the `<h1>` after a navigation.
  - The typed client, the query setup (retries per frontend.md section 6), the auth and sites query factories.
  - Auth pages: login (safe redirect, the messages of frontend.md section 9, a notice after verifying), register (always "Check your inbox"), verify-email (posts the token only when "Confirm" is clicked, never on load, so a mail scanner opening the link can't verify; then `/login?verified=1`), logout from the account menu and `/settings`. A banner for unverified users says to verify by the emailed link.
  - The shell: a home link, `ThemeToggle` (light, dark, system), the account menu (email, Settings, Log out). `public/theme-init.js` sets the theme before the first paint.
  - Sites list: each domain links to its dashboard, with visitors in the last 30 days (compact, through `src/lib/format.ts`); "No sites yet" when empty. `/` goes to the only site's dashboard, else to `/sites`.
  - Tests (Vitest, Testing Library, MSW; Playwright with axe), the size script, the CI `web` job, the backend tool `mieru.tools.openapi`.
- **Out:** the dashboard, date range, chart, URL filters and the site switcher (T21); panels and the realtime badge (T22); `/sites/new`, the snippet, the install check and site settings (T23); the `mieru-web` image, `.gz` copies, the deploy and Caddy serving the files (T28); a "resend the email" button, which needs an endpoint the API lacks, and password change (after the MVP); Lighthouse (before launch).
- **Files allowed to change:**
  - `apps/web/**` (new: config files, `index.html`, `public/`, `src/`, `e2e/`, `scripts/size.mjs`, `pnpm-lock.yaml`; `.gitkeep` removed)
  - `apps/backend/src/mieru/tools/openapi.py`, `apps/backend/tests/unit/tools/test_openapi.py` (new)
  - `.github/workflows/ci.yml`, `.gitignore`, `ops/caddy/Caddyfile` (only the comment that names T20, now T28)
  - Docs: `docs/frontend.md`, `docs/conventions.md` (sections 1, 4, 6.7), `docs/architecture/decisions.md`, `CLAUDE.md` (Commands), `README.md` (the `apps/web` row)

## Interfaces
- **`apps/web/package.json`:** `packageManager: pnpm@12.11.2`, `engines.node: >=24`, exact versions. Scripts: `dev`, `build`, `preview`, `typecheck`, `lint`, `format`, `test` (Vitest, once), `test:e2e` (Playwright), `size`, `api:types`.
- **Schema:** `python -m mieru.tools.openapi` prints the api's OpenAPI JSON (`create_app(settings).openapi()`) to stdout, connecting to nothing. `api:types` runs it from `apps/backend` with `ENV=test`, then `openapi-typescript` writes `src/api/schema.d.ts` (committed, never edited).
- **Client:** `src/api/errors.ts`: `class ApiError extends Error` with `status`, `code`, `details`, `requestId` (from `X-Request-Id`), and `isApiError(e)`. `src/api/client.ts`: `api`, one `openapi-fetch` client with base URL `""`; its middleware turns a non-2xx answer into an `ApiError`, and a `401` calls the handler `main.tsx` registers (clear the query cache, go to `/login?redirect=<current page>`). A network failure is an `ApiError` with status `0` and code `network_error`.
- **Auth** (`src/features/auth/`, exported through `index.ts`): `meQuery` (`['me']`, fresh 5 min), `useLogin`, `useRegister`, `useVerifyEmail`, `useLogout` (then `queryClient.clear()` and `/login`), `safeRedirect(target: unknown): string` (the target when it starts with `/` and not `//` or `/\`, else `/`). `_app`'s `beforeLoad` runs `ensureQueryData(meQuery)` and on a `401` redirects to `/login` with `redirect: location.href`.
- **Sites** (`src/features/sites/`, `index.ts`): `sitesQuery` (`['sites']`, 1 min), `siteQuery(id)` (`['sites', id]`, 1 min), `siteVisitorsQuery(id)` (`['stats', id, 'aggregate', {period: '30d', metrics: 'visitors'}]`, 30 s).
- **Search params** (Zod): `/login` `{redirect?: string, verified?: 1}`; `/verify-email` `{token?: string}`. Bad values fall back (`.catch()`).
- **Form errors:** `422` FastAPI errors go under the field named by the last `loc` item; register's `too_short` and `too_common` under the password; anything else at the top of the form. `401` on login is "Invalid email or password"; `429` is "Too many attempts. Try again in a minute."
- **Theme:** `localStorage['mieru-theme']` is `light`, `dark` or `system` (the default); the class `dark` on `<html>`. `theme-init.js` loads in `<head>` before the CSS and the app.
- **Size** (`scripts/size.mjs`, `build.manifest: true`): for the `/login` route and the `/sites/$siteId` route, the gzipped size of the entry chunk plus the route's chunk and their static imports; the gzipped total of the CSS. Budgets 150 KB, 250 KB and 30 KB (frontend.md section 2). Prints one line each; exit 1 over a budget.
- **E2E:** `e2e/auth.spec.ts` (every title starts with `auth`); `e2e/outbox.ts` `verifyLink(email)` reads the newest `.eml` addressed to `email` in `apps/backend/.outbox/` and returns its `/verify-email?token=` path. Each test sends a random `X-Real-IP` from `203.0.113.0/24`, so reruns never meet the per-IP register limit. `playwright.config.ts` starts the api (`uv run --directory ../backend uvicorn --factory mieru.api.app:create_app --port 8000`) and `vite preview --port 3000`, and reuses running servers outside CI.
- **CI** job `web`: Postgres and Redis service containers as in `backend`; uv and `uv run alembic upgrade head`; pnpm install from the lockfile; `api:types` with `git diff --exit-code`; `typecheck`, `lint`, `test`, `build`, `size`; Playwright's Chromium; `test:e2e`. Actions pinned by SHA.

## Acceptance criteria
1. The client's types match the API: regenerating changes nothing, and the tool prints the schema without a database (auto: `pnpm --dir apps/web api:types && git diff --exit-code apps/web/src/api/schema.d.ts && uv run --directory apps/backend pytest tests/unit/tools/test_openapi.py`).
2. Strict types and lint are clean (auto: `pnpm --dir apps/web typecheck && pnpm --dir apps/web lint`).
3. The auth journey: registering a new email ends on "Check your inbox"; opening the outbox link sends no verify request until "Confirm" is clicked; after it, logging in lands on `/sites` with "No sites yet" and no banner; logging out goes to `/login`; `/sites` then redirects to `/login?redirect=...`, and logging in returns to `/sites`. Axe finds no violation on any page visited, in light and dark (auto: `pnpm --dir apps/web test:e2e --grep auth`).
4. Redirects stay on the site: `safeRedirect` keeps `/sites/1?period=7d` and turns `//evil.example`, `/\evil.example`, `https://evil.example` and a non-string into `/` (auto: `pnpm --dir apps/web test`).
5. Form errors as in Interfaces, for login and register (auto: `pnpm --dir apps/web test`).
6. A `401` on any request clears the cache and goes to `/login` with the current page as `redirect`; an error answer becomes an `ApiError` with status, code, message, details and request id (auto: `pnpm --dir apps/web test`).
7. Sites: the list shows each domain, its link and its visitor count; the empty state; a failed count shows on its row only; `/` goes to the only site, else to `/sites`; the banner shows only when `email_verified` is false (auto: `pnpm --dir apps/web test`).
8. Theme: the toggle sets the class and `localStorage`, and a reload keeps it (auto: `pnpm --dir apps/web test`, and the e2e dark pass).
9. The budgets hold, and frontend.md section 2 records the measured numbers (auto: `pnpm --dir apps/web build && pnpm --dir apps/web size`).
10. Login, register, the sites list and the account menu work with the keyboard alone and at 320 px width, and focus lands on the `<h1>` after a navigation (human: tab through them in the browser, then again at 320 px).
11. The `web` job passes in CI (human: after the push, the PR's `web` check is green).

## Tests to write
- `src/features/auth/redirect.test.ts`: criterion 4
- `src/api/client.test.ts`: criterion 6 (MSW)
- `src/features/auth/LoginForm.test.tsx`, `RegisterForm.test.tsx`: criterion 5; `VerifyEmail.test.tsx`: no request on render, one on "Confirm", the `invalid_token` message
- `src/features/sites/SitesList.test.tsx`, `UnverifiedBanner.test.tsx`, and the `/` redirect: criterion 7
- `src/lib/useTheme.test.ts` (or the component's): criterion 8
- `e2e/auth.spec.ts`: criterion 3
- `apps/backend/tests/unit/tools/test_openapi.py`: the output parses and holds `/api/v1/auth/login` and `/api/v1/sites`
- MSW handlers typed from `schema.d.ts`, a render helper with the router and a fresh query client, in `src/test/`

## Proof of done
- `pnpm --dir apps/web install --frozen-lockfile` exits 0.
- `pnpm --dir apps/web build && pnpm --dir apps/web size` prints three sizes, each under its budget.
- `docker compose up -d`, then `pnpm --dir apps/web test:e2e` passes with no server running beforehand (Playwright starts both).
- The backend's standard checks (the new tool).

## Notes
- **For the build (from spec time, 2026-12-08).** Latest on npm then: vite 8.4.2, react 19.3.1, @vitejs/plugin-react 6.3.1, @tanstack/react-router 1.171.0, @tanstack/router-plugin 1.170.1, @tanstack/react-query 5.108.7, openapi-fetch 0.17.0, openapi-typescript 7.13.0, tailwindcss and @tailwindcss/vite 4.3.5, zod 4.6.7, react-hook-form 7.93.0, @hookform/resolvers 7.0.12, vitest 5.1.2, @testing-library/react 16.3.3, msw 3.0.10, @playwright/test 1.65.2 (the tracker pins 1.65.1), @axe-core/playwright 4.14.1, eslint 10.16.0, typescript-eslint 8.75.0, prettier 3.10.2, prettier-plugin-tailwindcss 0.8.1, shadcn 4.24.1, sonner 2.0.8. Check each library's API in Context7 before using it (Zod 4 vs the router's validators; whether `@tanstack/zod-adapter` is still needed).
- **TypeScript:** 7.0.2 is the latest, but typescript-eslint's type-checked rules may not support it. Pin the newest TypeScript its peer range accepts, and say which in Notes.
- **Login answers `200` with the `/me` body**, not `204` as frontend.md section 5's diagram says: fix the diagram.
- **Verifying ends every older session**, and register doesn't log in, so the journey logs in after verifying.
- **Validation errors have two shapes:** FastAPI's `details.errors[{loc, msg, type}]` (`loc` like `["body", "email"]`), and the services' `details.reason` (register: `too_short`, `too_common`).
- **The api takes `X-Real-IP` as the caller** when present (`mieru.api.deps.client_key`); with no Caddy locally, the e2e header reaches it through the Vite proxy. The Origin check compares with `APP_BASE_URL` (default `http://localhost:3000`), so keep port 3000 and don't rewrite `Origin` in the proxy.
- **The outbox:** the api, run with `uv run --directory apps/backend`, writes to `apps/backend/.outbox/` (gitignored). Files are `<UTC time>-<hex>.eml` with an 8bit body, so the link isn't wrapped or encoded.
- **E2E env** for the api: `ENV=test`, `SESSION_COOKIE_SECURE=false`, the compose `DATABASE_URL` and `REDIS_URL`; locally `.env` supplies them. ClickHouse isn't needed: the api connects lazily, and the journey's user has no sites. CI must run `uv run alembic upgrade head` before Playwright.
- **`create_app` needs `ENV`** (Settings has no default) but opens no connection until the lifespan runs, so `app.openapi()` works offline. The tool must print the same schema in every env, since the docs URL is off only in `prod`.
- **Generated files:** `src/routeTree.gen.ts` is committed (conventions section 1); ignore `.tanstack/` and any Playwright output that `.gitignore` doesn't already cover.
- **PR size:** larger than the 300-line agent guideline, because of shadcn components, configs and `schema.d.ts`. Keep hand-written code lean.

## Review
