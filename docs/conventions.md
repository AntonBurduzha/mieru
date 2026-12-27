# Mieru: conventions

> The rules every task follows: layout, names, layering, code style, tests, security and privacy. If another doc or a task spec disagrees, this file wins and the other one gets fixed. Reference behind the rules, read when a spec names it: [layout](reference/layout.md), [backend names](reference/backend-names.md), [backend tests](reference/backend-tests.md). Product: [product.md](product.md). Design: [architecture/](architecture/README.md), [frontend.md](frontend.md). How a task runs: [workflow.md](workflow.md).

---

## Repository layout

One repository, three apps, one `docs/` folder, so a change to the API and the dashboard lands in one pull request. File by file: [reference/layout.md](reference/layout.md).

| Folder | Holds |
|---|---|
| `apps/backend` | Package `mieru` under `src/`: four entrypoints (`api`, `ingest`, `writer`, `worker`), one image (`mieru-app`). Tests in `tests/{unit,integration,e2e}`, helpers in `tests/factories.py` |
| `apps/web` | The React dashboard. Tests next to the code, helpers in `src/test/`, Playwright journeys in `e2e/` |
| `apps/tracker` | The tracking script; Playwright tests in `test/` |
| `scripts/` | `check.sh` (the standard checks, quiet) and `diff-check.sh` (a branch's changes, scope and test integrity) |
| `ops/` | The server: Compose overrides, Caddy, ClickHouse config, bootstrap, deploy, drills. Operator guides in `ops/docs/` |
| `docs/` | Product, design, these conventions and their reference, roadmap, task specs |
| `.claude/` | The shared Claude Code setup: settings, hooks, agents, skills |

**Imports.** Tests import the installed package (`from mieru.core.config import Settings`), and their helpers as `tests.factories` (pytest's `pythonpath = ["."]` puts `apps/backend` on the path).

**Public and private.** The repository is public, the agent setup and task specs included. Private and gitignored: `docs/learn/`, `.claude/skills/task/lab.md`, `.claude/skills/task/stand.md`, `.claude/agents/lab-writer.md`, `.claude/agents/qa.md`, `.claude/bench/`, `.claude/worktrees/`, `CLAUDE.local.md`, `.claude/settings.local.json`. Public files never link to private ones.

**Decisions** live in the design doc of their topic (`docs/architecture/<topic>.md`, `docs/frontend.md`), written as the current design, with a sentence or two of why only where someone might otherwise undo it. No decision numbers, no history: git keeps that. Each file in `docs/architecture/` stays under about 250 lines and describes design (what and why). Step-by-step how-to goes to `ops/docs/`, not into comments in config.

---

## Backend layering

1. **Dashboard API:** `api/routes -> services -> repositories -> models`, with `services -> stats` for ClickHouse queries. A route parses the request, calls one service function and returns a schema. Nothing skips a layer or imports upwards. Routes never touch SQL.
2. **Pipelines:** a pure function per step and thin adapters for I/O. Ingest: `ingest/routes -> ingest/pipeline` (pure steps) `-> ingest/stream` (Redis). Writer: `writer/consumer` (the loop) runs `writer/batch` and `writer/enrich` (pure steps) and `writer/inserter` (ClickHouse). Only adapters need real databases.
3. **Tenant boundary:** every repository function on tenant data takes `org_id` or `site_id`. Every ClickHouse query gets `site_id` from the server after a membership check, never from the client. The one exception is `repositories.sites.list_all_sites`, which fills the ingest site cache; its rows never leave `ingest`, and nothing else calls it.
4. **Time:** never `datetime.now()`. Call `mieru.core.clock.now()` or `clock.today()`, so tests can freeze time; salts, sessions and quotas depend on dates.
5. **Errors:** raise a subclass of `AppError` from `mieru.core.errors`. One handler turns every error into `{"error": {"code", "message", "details"}}` (codes in "Shared interfaces").
6. **Async everywhere.** A blocking call runs through `await asyncio.to_thread(...)`.

---

## Names

**Services, entrypoints and ports** (start commands: `CLAUDE.md`, "Commands")

| Service | Entrypoint | Local port |
|---|---|---|
| `api` | `mieru.api.app:create_app` (uvicorn) | 8000 |
| `ingest` | `mieru.ingest.app:create_app` (uvicorn) | 8001 |
| `writer` | `python -m mieru.writer` | none |
| `worker` | `python -m mieru.worker`: an asyncio loop that rotates the salts at startup and every full UTC hour; no task queue | none |
| `web` | Vite in `apps/web`; proxies `/api` to 8000 | 3000 |
| tracker pages | fixture pages with the unminified script, printing each event. The tests use their own server on 5180 | 5179 |
| Postgres, Redis, ClickHouse | `docker compose up -d` | 5432, 6379, 8123 |

**URLs**

| Path | Served by |
|---|---|
| `https://mieru.example/` | `web` |
| `https://mieru.example/api/v1/...` | `api` |
| `https://in.mieru.example/api/event` | `ingest` |
| `https://in.mieru.example/js/p.js` | `ingest` (the built tracker) |
| `/health`, `/health/ready` | every HTTP service |
| `/api/v1/version` (api), `/version` (ingest) | `{"version": GIT_SHA}` |
| `/api/v1/openapi.json`, `/api/v1/docs` | `api` only; ingest has no OpenAPI |

**Settings.** Every backend setting is in `.env.example` with a comment, and is read by `mieru.core.config.Settings`. Add a setting to both in the same commit. Secrets are `SecretStr`; URLs that carry a password are `Secret[...]` (for example `Secret[PostgresDsn]`). Read them with `.get_secret_value()`.

**Data names**

| Thing | Name |
|---|---|
| Postgres database / test database | `mieru` / `mieru_test` |
| ClickHouse database / test database | `mieru` / `mieru_test` |
| ClickHouse tables | `events`, `sessions`, `sessions_mv`, `schema_migrations` |
| ClickHouse read-only user for stats | `mieru_reader` in `ops/clickhouse/users.xml`; password `CLICKHOUSE_READER_PASSWORD`; the api connects with `CLICKHOUSE_READER_URL` |
| Redis stream / consumer group / consumer | `events` / `writers` / `writer-1` |
| Redis keys | [architecture/data-model.md](architecture/data-model.md), "Redis keys" |
| Redis database for tests | 15 |
| Drop reasons (header `X-Mieru-Dropped`, log and metric label) | `unknown_site`, `blocked`, `over_quota`, `no_salt`, `bot`, `spam_referrer`, `rate_limited`, `backpressure`, `redis_unavailable`: the `DropReason` literal in `mieru.ingest.pipeline` |
| Session cookie | `mieru_session` |
| Email delivery | The api queues every email in Postgres `outbox_emails`; the worker sends it through Resend when `RESEND_API_KEY` is set, and otherwise sends nothing, so the row stays pending with its link. Tests never reach Resend: pytest delivers into an in-memory mailer, and the worker subprocess and Playwright's worker post to a stub through `RESEND_BASE_URL` |

**Work items**

| Kind | Pattern | Example |
|---|---|---|
| Task spec (public) | `docs/tasks/T<NN>-<slug>.md` | `docs/tasks/T17-sites-api.md` |
| Debug lab (private) | `docs/learn/T<NN>-<slug>.md` | `docs/learn/T07-ingest-core.md` |
| Branch | `t<nn>-<slug>` | `t17-sites-api` |
| Feature id | as in [features.json](features.json) | `T1`, `I2`, `OPS1` |

Task ids (`T01`) and feature ids (`T1`, tracking) are different things: a task builds one or more features.

---

## Code style

**Python**

- Python 3.13, managed by uv. Type hints everywhere; `mypy --strict` passes.
- Ruff formats and lints, with its rules only in `apps/backend/pyproject.toml`.
- `snake_case` functions and variables, `PascalCase` classes, `UPPER_CASE` constants. Modules are short nouns: `visitor.py`, not `visitor_utils.py`.
- Pydantic models for anything that crosses a boundary (HTTP, a Redis entry, a ClickHouse row); dataclasses for internal values.
- Structured logs only: `log.info("batch_inserted", rows=n, ms=t)`. No f-strings in log messages. Never an IP, a user agent or a request body.
- A docstring on every public function: one line on what it does, one on why if that isn't obvious.

**TypeScript and React** (design: [frontend.md](frontend.md))

- TypeScript `strict` plus `noUncheckedIndexedAccess`. No `any`: use `unknown` and narrow it.
- `pnpm lint` runs oxlint, Steiger and the oxfmt format check. oxlint is type-aware through oxlint-tsgolint, with the typescript-eslint strict type-checked rules, react-hooks with the React Compiler rules, jsx-a11y and the TanStack Query and Router plugins. oxfmt sorts Tailwind classes. knip finds unused files and exports. pnpm, Node LTS.
- After an oxlint or oxfmt bump, run `bash apps/web/scripts/lint-probe.sh` and `bash apps/web/scripts/format-probe.sh`: they prove the kept rules still fire and classes still sort. CI doesn't run them.
- Files: components `PascalCase.tsx`, one exported component each; hooks `useThing.ts`; everything else `camelCase.ts`. Tests sit next to the code as `Thing.test.tsx`. Route files follow TanStack Router's naming (`__root.tsx`, `_app.tsx`, `$siteId`).
- Named exports only, except a route file's `Route`. Imports use the `@/` alias for `src/`.
- Feature-Sliced Design 2.1, pages first. Layers, top to bottom: `app`, `pages`, `features`, `entities`, `shared`. A slice imports only from layers below it, and another slice only through its `index.ts`. `app` and `shared` have segments, not slices, which import each other freely. Code stays in its page until a second page or `app` needs it. Steiger, in `pnpm lint`, fails on a wrong import.
- Server data only through `queryOptions` factories: no `fetch` in components, no hand-written response types. Loaders and guards use `queryClient.query({ ...options, staleTime: 'static' })`, not the deprecated `ensureQueryData` ([frontend.md](frontend.md), "Data layer").
- Schemas (forms, search params) use `zod/mini`; the full `zod` would break the login page's budget.
- Tailwind classes and the design tokens, never raw colours; `cn()` merges classes.
- Memoize (`useMemo`, `useCallback`, `memo`) only when the profiler shows a need.
- No JSDoc by default: names and types say what a component, hook or query is.

**Comments** (all code, tests, scripts and config)

- Few. A comment earns its place only when the line would look wrong without it, or invite a "simpler" rewrite that breaks something: an ordering that matters, a lock, a privacy or timing reason, a library quirk, a limit's reason.
- Nothing that repeats a name, a type or the next line; no section headers.
- One line where possible: the reason, not the story of how the code got there.
- No links from code to docs: no doc paths, section numbers, decision numbers or story ids. Docs point at code, not the other way.
- Kept as they are: directives (`# syntax=`, `# noqa`, `# type: ignore`, `eslint-disable`, `@ts-expect-error`, `shellcheck`), the shebang, and every setting's comment in `.env.example`.
- Written for a public repository.

**Tracker:** plain JavaScript, no dependencies, at most 1,024 bytes gzipped (the build fails above it). `pnpm --dir apps/tracker test` passes extra arguments to Playwright, for example `test test/spa.spec.js`.

---

## Shared interfaces

Fixed here so that tasks written weeks apart fit together; specs use these names. The backend's modules and functions, the stream entry, the session record and the names reserved for later: [reference/backend-names.md](reference/backend-names.md). The ingest body and the stats API (parameters, refusals, response shapes): [architecture/api.md](architecture/api.md).

**Data rules**

- An unknown country is `ZZ`.
- `mieru.services.sites.normalize_domain`, which ingest applies to every event's `d`: strip spaces, lowercase, remove one leading `www.` (`www.www.a.com` becomes `www.a.com`).
- `mieru.services.sites.clean_domain`, applied to a domain a user types before it is stored: the same steps, plus dropping a pasted `http://` or `https://` and one trailing `/`, and punycode (`xn--`, the stdlib `idna` codec) for an internationalized name, as `location.hostname` reports it. The result must be one hostname: at most 253 characters, two or more labels of `a-z`, `0-9` and `-` (1 to 63 each, no `-` at either end), the last starting with a letter. A port, path, query, `localhost`, IP address, `*` or `_` is `422 invalid_domain`.
- A session's id is 63 bits of the BLAKE2b hash of its first entry's stream id (`mieru.writer.sessions.session_id`): it fits a signed 64-bit integer, and a retried batch gives its sessions the same ids.
- A gap of 30 minutes or more between a visitor's events starts a new session.
- A site's default `rate_limit_per_min` is 6000.

**Error codes** in `mieru.core.errors`: `not_found` (404), `conflict` (409), `unauthorized` (401), `forbidden` (403), `quota_exceeded` (402), `validation_failed` (422), `rate_limited` (429), `invalid_event` (400, a malformed ingest body), `invalid_token` (400, an unknown, used or expired email link), `bad_origin` (403, the CSRF check), `invalid_domain` (422, a site domain that isn't one hostname), `stats_unavailable` (503, ClickHouse busy or unreachable), `internal_error` (500). In production a 500 never shows internals; the response carries `X-Request-Id`.

---

## Testing

### Principles

1. **Test behaviour, not implementation.** "An event for an unknown site is dropped with `unknown_site`", not "`site_cache.get` was called once". A refactor shouldn't break a test.
2. **Real databases, not mocks.** Postgres, Redis and ClickHouse run in Compose locally. In CI, Postgres and Redis are service containers and ClickHouse comes from `compose.yaml`. Mock only what you don't own and can't run: Stripe, Resend, outside HTTP.
3. **Pure code gets most of the tests.** The pipeline and enrichment steps are pure functions ("Backend layering"), so most logic is tested in milliseconds.
4. **Every guarantee in the design has a test.** At-least-once without double counting: the writer crash test. Tenant isolation: the cross-org test ("Tenant isolation"). No IP stored: the privacy test ("Privacy guarantees and the privacy test").
5. **A test that never failed proves nothing.** Write it, watch it fail for the right reason, then make it pass.

### Layers

| Layer | Proves | Tools | Where |
|---|---|---|---|
| Unit | Pure logic: validation, drop rules, visitor id, user-agent mapping, sources, query builder SQL | pytest, hypothesis | `tests/unit/` |
| Integration | One component with its real store: repositories, auth, rate limit and stream append, writer to ClickHouse, stats queries, worker jobs | pytest + Compose | `tests/integration/` |
| Contract | Two sides agree: OpenAPI and the generated TypeScript types; the stream entry ingest writes and the writer reads | CI diff check; pytest | CI, `tests/unit/contracts/` |
| Pipeline end to end | Payload -> ingest -> stream -> writer -> ClickHouse; the stats API | pytest marker `e2e` | `tests/e2e/` |
| Privacy | No IP or user agent in any store, log or span | pytest marker `e2e` | `tests/e2e/test_privacy.py` |
| Tracker | The right request, only when it should be sent; the size budget | Playwright in Chromium against the built file; `build.mjs` exit code | `apps/tracker/test/` |
| Web | Per [frontend.md](frontend.md), "Testing" | | `apps/web/` |
| Load and resilience *(after MVP)* | Throughput, latency, no loss under failure | k6 | `ops/k6/` |

**Layout.** Tests mirror the source tree: `tests/{unit,integration}/<area>/test_<module>.py`, for example `tests/unit/ingest/test_bots.py`.

**Markers.** `integration` (needs Compose), `e2e` (needs every service), `slow` (over a second). Plain `uv run pytest` runs everything except `e2e`. The fast loop is `uv run pytest -m "not integration and not e2e"`.

### Real databases

| Store | Test target | Isolation |
|---|---|---|
| Postgres | database `mieru_test` | Created when missing and migrated to head once per run; each test runs in an outer transaction that is rolled back |
| Redis | database 15 | `FLUSHDB` before each test that asks for Redis |
| ClickHouse | database `mieru_test` | Dropped, created and migrated once per run. Each test gets a fresh `site_id` from a counter starting at 100,000, so tests never see each other's rows |

What each fixture sets up, its limits, and why ClickHouse is recreated rather than truncated: [reference/backend-tests.md](reference/backend-tests.md).

### Time and data

- Tests freeze or move time with `time-machine`; code reads time only through `mieru.core.clock`.
- Cases worth a test: 23:59:59 to 00:00:00 UTC (salts); a 29- vs 31-minute gap (sessions); a UTC timestamp that falls on another date in the site's timezone (timeseries buckets); a daylight-saving change in `Europe/Kyiv`.
- Factories in `tests/factories.py` build valid objects with overridable defaults, so a test states only what matters to it.
- Stats tests use `mieru.tools.seed` with a fixed seed and small counts, so the answers are known ("300 page views, 100 visitors").
- Property tests (hypothesis) for parsers and the hash: URL and UTM parsing, source classification, domain normalisation, the filter parser, `visitor_id`, and "any request body either parses or raises `InvalidEvent`, never a 500".

### The two most important tests

- **The pipeline test** (`tests/e2e/test_pipeline.py`), on every PR, proves the backend half of features T1-T4 and the stats API; the tracker's Playwright tests prove the browser half.
- **The privacy test** (`tests/e2e/test_privacy.py`), on every PR, proves the guarantees in "Privacy guarantees and the privacy test".

Both in detail: [reference/backend-tests.md](reference/backend-tests.md).

### Flaky tests and coverage

- No `sleep` to wait for something: poll with `await eventually(check, timeout_s=5)` ([reference/backend-tests.md](reference/backend-tests.md), "Databases and fixtures").
- Fixed seeds for random data and hypothesis. No shared state between tests.
- A flaky test is a bug. Fix it in the same task, or skip it with `reason="flaky: <issue link>"` and an open issue; the skip lives a week at most.
- Coverage is a flashlight, not a goal: aim for 90% in `ingest/`, `writer/` and `stats/`, 85% in `services/`, 80% overall. CI prints the report (`--cov-report=term-missing`); no floor fails the build.

### What runs where

| When | What |
|---|---|
| Editor save | ruff format, ruff check |
| pre-commit | ruff format, ruff check, mypy |
| Before a push, and every agent's checks | `scripts/check.sh` (`--full` adds the pipeline test, the web build with its budgets and the journeys) and `scripts/diff-check.sh` |
| Every PR (CI) | **backend:** ruff, format check, mypy, pytest with real databases, `pytest -m e2e`. **tracker:** lockfile install, build within budget, Playwright. **image** (`.github/actions/images`): `mieru-app` build with smoke tests (apps import, script within budget, country database answers); `mieru-web` build, then `install.test.sh`. **web:** API types regenerated with no diff, typecheck, lint, Vitest, build within budgets, journeys against the real api |
| `main` (CI) | everything above, then `publish` pushes both images to GHCR through the same action, then the deploy |
| On demand *(after MVP)* | k6 load and resilience scenarios against the server |

### Tests written by agents

- Tests come first. The `test-writer` agent writes them from the spec, one slice at a time, and shows they fail for the right reason (an assertion, not an import error) before the implementation exists. The `builder` makes them pass and never edits them.
- Each acceptance criterion maps to at least one test.
- Never delete, skip, `xfail` or weaken an existing test to make a change pass. If a test is wrong, say so and stop.
- Never change an expected value to match new output without explaining why the old value was wrong.
- Never mock the unit under test; mock only third parties.
- A test file moves with its code through `git mv`, so `scripts/diff-check.sh` sees a rename and still checks its assertions.

| Red flag in a test | Why it proves nothing |
|---|---|
| `assert result is not None`, `assert status in (200, 201, 400)` | Passes for almost any behaviour |
| Expected values copied from the implementation's output | Tests that the code does what it does |
| The function under test is patched | Tests the mock |
| One test covering five behaviours | A failure doesn't say what broke |
| `time.sleep` | Flaky by construction |
| Passes only in a certain order | Shared state |

---

## Security and privacy

### What is protected, from whom

Assets, actors, and threats with their controls: [architecture/security.md](architecture/security.md). The rules below put those controls in place.

### Ingest, the public edge

- **Limits:** body up to 8 KB; name up to 120 characters; domain up to 253; URL up to 2,000, starting `http://` or `https://`; referrer up to 2,000; up to 30 props, keys 1 to 64 characters, values strings of up to 2,000. Anything else is `400 invalid_event`. `MAX_BODY_BYTES` and `IngestEvent` in `mieru.ingest.pipeline` hold them.
- **Cheap checks first:** unknown or blocked sites, bots and spam are dropped in memory, before any Redis call.
- **Always `202`** for a well-formed request, with `X-Mieru-Dropped` when dropped, so nobody can probe which domains are registered.
- **Client IP** comes only from Caddy's `X-Real-IP`, or from the TCP peer when there is no Caddy (a local run). `X-Forwarded-For` and `Forwarded` are never read; in production (`compose.prod.yaml`) uvicorn runs with `--no-proxy-headers`, so it doesn't rewrite the peer from them. The local command leaves the flag out, so locally `X-Forwarded-For` without `X-Real-IP` becomes the peer.
- **The IP is used for one request** (visitor id, country) and never stored or logged.
- **Load-test headers** *(after MVP)* work only when `LOADTEST_SECRET` is set, compared with `hmac.compare_digest`.
- **Accepted risk:** anyone can send real-looking events for a registered domain, as with every script-based analytics product. Rate limits and bot filters bound the damage.

### Authentication and sessions

The endpoints and their answers: [architecture/api.md](architecture/api.md), "Auth endpoints".

| Control | Rule |
|---|---|
| Passwords | 10 to 1,024 characters, not in `mieru/core/common_passwords.txt` (SecLists' NCSC 100k entries of 10+ characters, compared without case). argon2id at OWASP's minimum, at most 4 hashes at once; rehashed on login when the parameters change |
| Login errors | One message, "Invalid email or password", and the same work for unknown emails (a dummy hash). Emails are stripped and lowercased everywhere. Login reads the user `FOR SHARE`, so a verify committing meanwhile can't miss the new session or lose its password to a rehash |
| Registration | The same "check your inbox" for new and existing emails. A registration never changes an existing account; an unverified one gets another link, carrying that registration's password |
| Rate limits | Login: 5 a minute per IP, 10 an hour per email. Registration and asking for a reset link: 5 an hour per IP, 3 an hour per email from any IP, each under its own keys. Setting a password with a reset link: 5 an hour per IP, counted only for an acceptable password. Checked before the password hash. Over a limit is `429 rate_limited`, except the per-email limits of registration and of asking for a reset link, which answer the usual `202` and send nothing. The keys hold a hash of the IP |
| Session token | `secrets.token_urlsafe(32)` in cookie `mieru_session`; only its SHA-256 is stored, in `auth_sessions` |
| Cookie | `HttpOnly; Secure; SameSite=Lax; Path=/`; `Secure` follows `SESSION_COOKIE_SECURE` |
| Lifetime | 30 days (`SESSION_TTL_DAYS`). Deleted on logout; all of a user's sessions deleted when a verify link or a reset link changes the password. The lookup is cached in Redis for 60 s at most, never past the session's end, and logout deletes the cache too |
| Fixation | A new token on every login; never accepted from a query string |
| Email verification | Single-use link, 24 hours. Opening it sets the password of the registration that sent it, so the inbox owner chooses the password; the user's other links and earlier sessions end. An unverified user can log in, but adding a site answers `403 forbidden` |
| Password reset | Single-use link, 1 hour, carrying the account's password hash: it sets the new password only while the hash is unchanged, verifies an unverified account, and ends every session; it opens none. The address's login counter of the hour is cleared |

**CSRF**, three layers: `SameSite=Lax` cookies; `mieru.api.origin.OriginCheckMiddleware`, which refuses `POST`, `PUT`, `PATCH` and `DELETE` when an `Origin` header is present and isn't `APP_BASE_URL` (`403 bad_origin`, a `null` origin included); and JSON-only endpoints, which a cross-site HTML form can't call. Webhooks are exempt and checked by signature.

### Tenant isolation

A site or object the user can't access returns `404`, never `403`, so ids can't be probed.

`tests/integration/test_tenant_isolation.py` keeps this true. It creates org A with a site, then calls every route in `app.routes` with an id parameter as a user of org B with A's ids, and expects `404` every time. New routes are covered automatically; only routes without tenant data go on an allowlist.

### Secrets, server, headers, dependencies

**Secrets** (the store and how values reach the server: [architecture/deployment.md](architecture/deployment.md), "Secrets"; operating it: [ops/docs/secrets.md](../ops/docs/secrets.md))

- Production secrets live in Infisical, and nobody types one on the server or into a shell: `ops/secrets.sh` runs a command with one folder's values and fills the store.
- On the server, `ops/server-env.sh` writes them into `.env` and the Grafana Cloud token file, readable only by the deploy user. Locally `.env` is gitignored. Never in git, logs, task specs, screenshots or a Claude session.
- A script never puts a value in an argv, a log line or its output: values arrive as environment variables or on stdin, it prints names, and its test greps every output for its dummy values.
- CI holds no secret. A job that needs one asks for `id-token: write` and reads Infisical by OIDC (`Infisical/secrets-action`); project and identity ids are repository variables. Workflows start with `permissions: {}`; none reads `secrets.` except `GITHUB_TOKEN`.
- `.env.example` and `ops/server.env.example` hold names and comments only. `ops/server.env.example` is the one list of the server's names; `server-env.sh --names` derives the store's from it.
- Claude Code deny rules and `.claude/hooks/protect.sh` block reading `.env`, whatever a prompt says.
- If a secret leaks, rotate it first. Rewriting history is cleanup, not the fix.

**Server and containers** (design: [architecture/deployment.md](architecture/deployment.md), "Network and access")

- SSH keys only, no root login. The provider firewall allows only TCP 22, 80 and 443, because Docker bypasses `ufw` for published ports.
- Only Caddy publishes ports; databases sit on the internal Compose network.
- Automatic security updates.
- Containers run as a non-root user, from slim images, each with a memory limit, and no secrets baked into the image.

**Headers** (set by Caddy, which also removes `Server` and `Via`)

| Header | Value |
|---|---|
| `Strict-Transport-Security` | `max-age=31536000; includeSubDomains` |
| `X-Content-Type-Options` | `nosniff` |
| `Referrer-Policy` | `strict-origin-when-cross-origin`; `no-referrer` on shared-link pages *(after MVP)* |
| `Content-Security-Policy` | Dashboard only, with `frame-ancestors 'none'`; the policy is in [frontend.md](frontend.md) |
| `Permissions-Policy` | `camera=(), microphone=(), geolocation=()` |
| `/js/p.js` | `Access-Control-Allow-Origin: *`, `Cache-Control: public, max-age=86400`, no cookies |

**Dependencies**

- Lockfiles are committed. GitHub Actions are pinned to a version or a commit SHA.
- Dependabot (`.github/dependabot.yml`) opens one unlabelled PR a month with the backend packages, the Actions and the base image, majors included. A major bump that breaks CI is dropped from it or planned as a task. Every merge to `main` deploys, so the PR is merged by hand after CI passes.
- Security alerts are on, security-update PRs off: an advisory is fixed by the next monthly PR, or by hand if it can't wait.
- Scanners in CI: the `security` job runs `pip-audit` over the locked backend packages (the dev group too, since it runs in CI), `pnpm audit --prod --audit-level high` for the web and the tracker, and `gitleaks` over the full history; the `image` job runs Trivy on both images, `HIGH,CRITICAL` with a fix available (on `mieru-web`, a `busybox` image Trivy can't look inside, it catches secrets but not a vulnerable busybox). pip-audit and gitleaks have no severity, so any finding fails them. Each tool is an image pinned by version and digest, or a pinned `uvx` version with `--exclude-newer` (so its own dependencies are pinned too), never a third-party action. Every scanner blocks a deploy: `deploy` needs `security`, and Trivy fails `image`, which `publish` needs. The way out is the fix, not a skip: bump the package (or its parent that pins it), or rebuild on a base image with the fix. When no fixed release exists yet, ignore that one advisory with a comment saying why and until when: `--ignore-vuln <ID>` on the pip-audit line in `ci.yml`, or the GHSA under `audit.ignore` in the app's `pnpm-workspace.yaml` (which `pnpm audit --ignore <GHSA>` writes, creating the file if needed); an urgent hotfix that can't wait for that goes out by hand through `deploy.yml`'s `workflow_dispatch` with the commit's full sha. A test dummy that gitleaks flags goes in `.gitleaksignore` by its fingerprint (`<commit>:<file>:<rule>:<line>`, from `--report-format json`).
- The scanners locally, from the repo root (`ci.yml` holds the pinned versions and digests):
  ```bash
  uv export --directory apps/backend --locked --no-emit-project --format requirements-txt > /tmp/req.txt
  uvx --exclude-newer <date> pip-audit@<version> --strict --disable-pip -r /tmp/req.txt
  pnpm --dir apps/web audit --prod --audit-level high
  pnpm --dir apps/tracker audit --prod --audit-level high
  docker run --rm -v "$PWD:/repo:ro" <gitleaks image> git /repo --redact
  # after building mieru-app:ci and mieru-web:ci as the image job does
  docker run --rm -v /var/run/docker.sock:/var/run/docker.sock <trivy image> \
    image --severity HIGH,CRITICAL --ignore-unfixed --exit-code 1 mieru-app:ci
  ```
- A new dependency is reviewed in its PR: maintained? how big? what does it pull in? Prefer the standard library for small things.
- Mieru never fetches a URL a user supplied. The "is it installed?" check queries ClickHouse, not the site.

### Privacy guarantees and the privacy test

**Guarantees** (design: [architecture/privacy.md](architecture/privacy.md))

1. The raw IP is used inside `ingest` for one request. It is never written to Redis, ClickHouse, Postgres, logs or traces.
2. The tracker sets no cookies and writes nothing to browser storage.
3. No identifier survives a day or crosses sites: daily salts, the domain in the hash, salts deleted after 48 hours.
4. The user agent is stored only as browser, OS and device. The raw string sits in the stream for about a second.
5. EU hosting and Cloudflare in DNS-only mode, so no third party sees visitor requests. Faro reports the dashboard's own users to Grafana Cloud; the tracker and ingest never load it, and it sends no user meta, console, raw user agent, query string or site id ([frontend.md](frontend.md), "Watching in production").

**The privacy test** (`tests/e2e/test_privacy.py`) sends events and a dashboard login with a distinctive IP and user agent, then finds no trace of them in Redis, ClickHouse, Postgres, the logs or the spans. It also proves guarantee 3: a new visitor id each day, and the day-before-yesterday salt gone after a rotation. Its steps: [reference/backend-tests.md](reference/backend-tests.md). Account deletion, after the MVP: [architecture/security.md](architecture/security.md).

### Checklist by area

A task in an area merges only when its rows hold.

| Area | Must be true |
|---|---|
| Config and startup | Secrets are `SecretStr` or `Secret[...]`; no debug or API docs exposure in `ENV=prod`; 500s hide internals in prod |
| Server and deploy | Firewall 22/80/443 (TCP); SSH keys only; only Caddy publishes ports; HTTP redirects to HTTPS; no client IP in any proxy log |
| Auth | argon2id; hashed session tokens; cookie flags; login limiter; generic errors; the Origin check |
| Ingest | Size limits; IP discarded; drop reasons counted; `X-Real-IP` only |
| Stats | Query parameters (`{name:Type}`) for every value and whitelists for metrics and properties, so no SQL text comes from the client; `mieru_reader` (`readonly=1`) with its query limits ([architecture/read-path.md](architecture/read-path.md)); the cache read only after the membership check, no filter value in a key; `stats_unavailable` (503) on a timeout, the memory limit, a full server or no answer |
| Telemetry | The apps' own spans, no instrumentation package, FastAPI's telemetry off; an HTTP span holds only method, route template and status; no IP, user agent, referrer, query string or body in any span or log line ([architecture/security.md](architecture/security.md), "Traces") |
| Security pass | The tenant-isolation test over all routes; the privacy test and the scanners in CI; headers checked with `curl -I`; a port scan from outside |
| *(after MVP)* Shared links | Slugs from `secrets`; a rate limit; `no-referrer` and `noindex` |
| *(after MVP)* Billing | Signature checked on the raw body; idempotent webhook handling; live keys refused unless `ENV=prod` |
| *(after MVP)* Alerts and email | Verified addresses; hashed one-time tokens; templates autoescaped |

---

## Git

- `main` is always deployable. One task is one short branch (`t17-sites-api`) and one pull request, whatever its size and even when working alone: the PR is where CI runs and the review happens. The spec keeps a task small: its scope, and what it leaves for later tasks.
- **Conventional commits:** `feat(ingest): drop events for unknown sites`, `fix(writer): ack only after insert`, `test(stats): cover timezone boundaries`, and `chore`, `docs`, `refactor`, `perf`, `ci`, `build`.
- **Every commit builds** and passes tests and linters; pre-commit enforces format, lint and types. Never commit a broken state to fix in the next commit.
- **Who does what:** Claude Code never pushes (denied in `.claude/settings.json`). The developer pushes, opens the PR and merges once CI is green.
- **Authorship:** the developer is the only author. Commits and PR descriptions carry no AI attribution: no `Co-Authored-By` trailer, no "Generated with" line. `.claude/settings.json` turns Claude Code's own attribution off.
- **`docs/features.json`:** `passes` becomes `true` only after the feature's `check` command ran and passed.
