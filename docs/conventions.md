# Mieru: conventions

> The rules every task follows: where files live, what things are called, how code is layered, how it is tested, and the security and privacy rules. This is the one place for them. If another doc or a task spec disagrees, this file wins, and the other one gets fixed.
> The reference behind the rules, read when a spec names it: [reference/layout.md](reference/layout.md) (the repository file by file), [reference/backend-names.md](reference/backend-names.md) (the backend's modules, names and data shapes), [reference/backend-tests.md](reference/backend-tests.md) (test databases, fixtures, the pipeline and privacy tests).
> *What* Mieru does: [product.md](product.md). *How* it works: [architecture/](architecture/README.md). The React app: [frontend.md](frontend.md). How a task runs: [workflow.md](workflow.md).

---

## 1. Repository layout

One repository, three apps, one `docs/` folder. A change that touches the API and the dashboard lands in one pull request. The full tree, file by file: [reference/layout.md](reference/layout.md).

| Folder | Holds |
|---|---|
| `apps/backend` | One Python package, `mieru` under `src/`, with four entrypoints (`api`, `ingest`, `writer`, `worker`) and one image (`mieru-app`). Tests in `tests/{unit,integration,e2e}`, shared helpers in `tests/factories.py` |
| `apps/web` | The React dashboard ([frontend.md](frontend.md)). Tests next to the code, test helpers in `src/test/`, Playwright journeys in `e2e/` |
| `apps/tracker` | The tracking script, plain JavaScript; Playwright tests in `test/` |
| `scripts/` | Checks for people and agents alike: `check.sh` (the standard checks, quiet) and `diff-check.sh` (what a branch changes, its scope and test integrity) |
| `ops/` | The server: Compose overrides, Caddy, ClickHouse config, bootstrap, deploy and the drills; the runbook is `ops/README.md` |
| `docs/` | Product, architecture, frontend, these conventions and their reference, the roadmap, the task specs |
| `.claude/` | The shared Claude Code setup: settings, hooks, agents, skills |

**Imports.** Tests import the installed package (`from mieru.core.config import Settings`), not whatever is in the current folder. Test helpers are the exception: tests import them as `tests.factories`, which works because pytest's `pythonpath = ["."]` puts `apps/backend` on the import path.

**Public and private.** The repository is public. Everything in it is project material, including the agent setup in `.claude/` and the task specs. Only `docs/learn/`, `.claude/skills/task/lab.md`, `.claude/skills/task/stand.md`, `.claude/agents/lab-writer.md`, `.claude/agents/qa.md`, `.claude/bench/`, `.claude/worktrees/`, `CLAUDE.local.md` and `.claude/settings.local.json` are private and gitignored. Public files never link to private ones.

**Decisions** go in [architecture/decisions.md](architecture/decisions.md), the index, as a row with the next number, and in full (chosen, main alternative, why) at the end of their topic's table in `architecture/decisions/<topic>.md`. Each file in `docs/architecture/` stays under about 250 lines and describes design (what and why); step-by-step how-to goes to `ops/README.md`, not into comments in the config. A decision that needs more than a row gets an ADR in `docs/adr/NNNN-<slug>.md` with four parts: Context, Decision, Alternatives, Consequences.

---

## 2. Backend layering

```mermaid
flowchart LR
    R["api/routes<br/>HTTP only"] --> S["services<br/>business rules"]
    S --> P["repositories<br/>SQL"]
    P --> M["models<br/>tables"]
    S --> ST["stats<br/>ClickHouse queries"]
    I["ingest/routes"] --> PL["ingest/pipeline<br/>pure steps"]
    PL --> SR["ingest/stream<br/>Redis"]
    W["writer/consumer<br/>loop"] --> B["writer/batch<br/>pure steps"]
    B --> E["writer/enrich<br/>pure steps"]
    W --> IN["writer/inserter<br/>ClickHouse"]
```

1. **Dashboard API:** `routes -> services -> repositories -> models`. A route parses the request, calls one service function and returns a schema. Nothing skips a layer, and nothing imports upwards. Routes never touch SQL.
2. **Pipelines (ingest, writer):** a pure function for each step (validate, classify, hash, enrich) and thin adapters for I/O (Redis, ClickHouse). The pure steps are unit-tested in milliseconds; only the adapters need real databases.
3. **Tenant boundary:** every repository function on tenant data takes `org_id` or `site_id`. Every ClickHouse query gets `site_id` from the server after a membership check, never from the client. The one exception is `repositories.sites.list_all_sites`, which loads every site into the ingest cache; its rows never leave `ingest`, and nothing else may call it.
4. **Time:** code never calls `datetime.now()`. It calls `mieru.core.clock.now()` or `clock.today()`, so tests can freeze time. Salts, sessions and quotas all depend on dates.
5. **Errors:** raise a subclass of `AppError` from `mieru.core.errors`. One handler turns every error into `{"error": {"code", "message", "details"}}` (codes in section 5).
6. **Async everywhere.** A blocking library call runs through `await asyncio.to_thread(...)`.

---

## 3. Names

**Services, entrypoints and ports** (the commands that start them: `CLAUDE.md`, "Commands")

| Service | Entrypoint | Local port |
|---|---|---|
| `api` | `mieru.api.app:create_app` (uvicorn) | 8000 |
| `ingest` | `mieru.ingest.app:create_app` (uvicorn) | 8001 |
| `writer` | `python -m mieru.writer` | none |
| `worker` | `python -m mieru.worker`: an asyncio loop that rotates the salts at startup and every full UTC hour; no task queue in the MVP | none |
| `web` | Vite in `apps/web`; proxies `/api` to port 8000 | 3000 |
| tracker pages | the fixture pages with the unminified script; prints each event. Its tests use their own server on 5180 | 5179 |
| Postgres, Redis, ClickHouse | `docker compose up -d` from the repo root | 5432, 6379, 8123 |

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

**Settings.** Every backend setting is in `.env.example`, with a comment, and is read by `mieru.core.config.Settings`. Add a setting in both places in the same commit. Secrets are `SecretStr`, and URLs that carry a password are `Secret[...]` (for example `Secret[PostgresDsn]`); read them with `.get_secret_value()`.

**Data names**

| Thing | Name |
|---|---|
| Postgres database / test database | `mieru` / `mieru_test` |
| ClickHouse database / test database | `mieru` / `mieru_test` |
| ClickHouse tables | `events`, `sessions`, `sessions_mv`, `schema_migrations` |
| ClickHouse read-only user for stats | `mieru_reader`, in `ops/clickhouse/users.xml`; its password is `CLICKHOUSE_READER_PASSWORD` (the ClickHouse container's), and the api connects with `CLICKHOUSE_READER_URL` |
| Redis stream / consumer group / consumer | `events` / `writers` / `writer-1` |
| Redis keys | [architecture/data-model.md](architecture/data-model.md) "Redis keys" (among them `auth:{token_hash}`, `rl:login:{client_key}:{minute}`, `rl:login-email:{sha256(email)[:16]}:{hour}`, `rl:register:{client_key}:{hour}` and `rl:register-email:{sha256(email)[:16]}:{hour}`), plus `sites:version` (site cache invalidation) |
| Redis database for tests | 15 |
| Drop reasons (header `X-Mieru-Dropped`, log and metric label) | `unknown_site`, `blocked`, `over_quota`, `no_salt`, `bot`, `spam_referrer`, `rate_limited`, `backpressure`, `redis_unavailable`: the `DropReason` literal in `mieru.ingest.pipeline` |
| Session cookie | `mieru_session` |
| Dev email outbox (every email until a Resend sender, not planned yet) | `EMAIL_OUTBOX_DIR`, by default `.outbox` in the working directory: `apps/backend/.outbox/` for the local commands |

**Work items**

| Kind | Pattern | Example |
|---|---|---|
| Task spec (public) | `docs/tasks/T<NN>-<slug>.md` | `docs/tasks/T17-sites-api.md` |
| Debug lab (private) | `docs/learn/T<NN>-<slug>.md` | `docs/learn/T07-ingest-core.md` |
| Branch | `t<nn>-<slug>` | `t17-sites-api` |
| Feature id | as in [features.json](features.json) | `T1`, `I2`, `OPS1` |

Task ids (`T01`) and feature ids (`T1`, tracking) are different things: a task builds one or more features.

---

## 4. Code style

**Python**

- Python 3.13, managed by uv. Type hints everywhere; `mypy --strict` passes.
- Ruff formats and lints. The rules live in `apps/backend/pyproject.toml`, which is the only copy.
- `snake_case` for functions and variables, `PascalCase` for classes, `UPPER_CASE` for constants. Modules are short nouns: `visitor.py`, not `visitor_utils.py`.
- Pydantic models for anything that crosses a boundary (HTTP, a Redis entry, a ClickHouse row). Dataclasses for internal values.
- Structured logs only: `log.info("batch_inserted", rows=n, ms=t)`. No f-strings in log messages. Never an IP address, a user agent or a request body.
- A docstring on every public function: one line on what it does, and one on why if that isn't obvious.
- `#` comments follow "Comments" below.

**TypeScript and React** (design: [frontend.md](frontend.md))

- TypeScript `strict` plus `noUncheckedIndexedAccess`. No `any`: use `unknown` and narrow it.
- oxlint, type-aware through oxlint-tsgolint (the typescript-eslint strict type-checked rules, react-hooks with the React Compiler rules, jsx-a11y, the TanStack Query and Router plugins), Steiger for the layers below, and oxfmt with its Tailwind class sorting ([decision 89](architecture/decisions.md)). `pnpm lint` runs all three, the format check included. knip finds unused files and exports. pnpm, Node LTS.
- After an oxlint or oxfmt bump, run `bash apps/web/scripts/lint-probe.sh` and `bash apps/web/scripts/format-probe.sh`: they prove the kept rules still fire and the classes still sort. CI doesn't run them.
- Files: components are `PascalCase.tsx` with one exported component each; hooks are `useThing.ts`; everything else is `camelCase.ts`. Tests sit next to the code as `Thing.test.tsx`. Route files follow TanStack Router's naming (`__root.tsx`, `_app.tsx`, `$siteId`).
- Named exports only, except a route file's `Route`. Imports use the `@/` alias for `src/`.
- Feature-Sliced Design 2.1, pages first ([decision 88](architecture/decisions.md); layout in [frontend.md](frontend.md) section 8). The layers, top to bottom: `app`, `pages`, `features`, `entities`, `shared`. A slice imports only from layers below it, and another slice only through its `index.ts`; `app` and `shared` have segments, not slices, which import each other freely. Code stays in its page until a second page or `app` needs it. `pnpm lint` runs Steiger, which fails on a wrong import.
- Server data only through `queryOptions` factories. No `fetch` in components, no hand-written response types. Loaders and guards read the cache with `queryClient.query({ ...options, staleTime: 'static' })` (`ensureQueryData` is deprecated).
- Schemas (forms, search params) use `zod/mini`, which tree-shakes; the full `zod` alone would push the login page over its budget.
- Styling with Tailwind classes and the design tokens, never raw colours; `cn()` merges classes.
- Memoize (`useMemo`, `useCallback`, `memo`) only when the profiler shows a need.
- No JSDoc by default: names and types say what a component, hook or query is. Comments follow "Comments" below.

**Comments** (all code, tests, scripts and config)

- Few. A comment earns its place only when the line would look wrong without it, or invite a "simpler" rewrite that breaks something: an ordering that matters, a lock, a privacy or timing reason, a library quirk, a limit's reason. Everything else stays out.
- No comment that repeats a name, a type or the next line, and no section headers.
- One line where possible. The reason, not the story of how the code got there.
- No links from code to docs: no doc paths, section numbers, decision numbers or story ids. The docs point at the code, not the other way.
- Kept as they are: directives (`# syntax=`, `# noqa`, `# type: ignore`, `eslint-disable`, `@ts-expect-error`, `shellcheck`), the shebang, and every setting's comment in `.env.example`.
- They are written for a public repository.

**Tracker:** plain JavaScript, no dependencies. The budget is 1,024 bytes gzipped, and the build fails above it. Commands: `pnpm --dir apps/tracker build`, `test` (builds, then Playwright; extra arguments go to Playwright, for example `test test/spa.spec.js`), `dev`.

---

## 5. Shared interfaces

Fixed here so that tasks written weeks apart fit together. Specs use these names. The backend's modules and functions, the stream entry, the session record and the names reserved for after the MVP: [reference/backend-names.md](reference/backend-names.md).

**Ingest body:** [architecture/api.md](architecture/api.md). **Stats API** (parameters, refusals, response shapes): [architecture/api.md](architecture/api.md), "Stats endpoints".

**Data rules**

- An unknown country is `ZZ`.
- Domains are stripped of spaces and lowercased, and one leading `www.` is removed (`www.www.a.com` becomes `www.a.com`): `mieru.services.sites.normalize_domain`, which ingest applies to every event's `d`.
- A domain a user types goes through `mieru.services.sites.clean_domain` before it is stored: the same steps, plus a pasted `http://` or `https://` and one trailing `/` dropped, and an internationalized name turned into punycode (`xn--`) by the stdlib `idna` codec, as `location.hostname` reports it. The result must be one hostname: at most 253 characters, two labels or more of `a-z`, `0-9` and `-` (1 to 63 each, no `-` at either end), the last starting with a letter. A port, a path, a query, `localhost`, an IP address, `*` or `_` is `422 invalid_domain`.
- A session's id is 63 bits of the BLAKE2b hash of its first entry's stream id (`mieru.writer.sessions.session_id`), so it fits a signed 64-bit integer, and a retried batch gives its sessions the same ids ([decision 54](architecture/decisions.md)).
- A gap of 30 minutes or more between a visitor's event times starts a new session.
- A site's default `rate_limit_per_min` is 6000.

**Error codes.** `mieru.core.errors` defines `not_found` (404), `conflict` (409), `unauthorized` (401), `forbidden` (403), `quota_exceeded` (402), `validation_failed` (422), `rate_limited` (429), `invalid_event` (400, a malformed ingest body), `invalid_token` (400, an unknown, used or expired email link), `bad_origin` (403, the CSRF check), `invalid_domain` (422, a site domain that isn't one hostname), `stats_unavailable` (503, ClickHouse busy or unreachable: [decision 66](architecture/decisions.md)) and `internal_error` (500). In production a 500 never shows internals; the response carries the `X-Request-Id`.

---

## 6. Testing

### 6.1 Principles

1. **Test behaviour, not implementation.** "An event for an unknown site is dropped with `unknown_site`", not "`site_cache.get` was called once". A refactor shouldn't break a test.
2. **Real databases, not mocks.** Postgres, Redis and ClickHouse run in Compose locally and as service containers in CI. Mock only what you don't own and can't run: Stripe, Resend, outside HTTP.
3. **Pure code gets most of the tests.** The pipeline and enrichment steps are pure functions (section 2), so most logic is tested in milliseconds.
4. **Every guarantee in the design has a test.** At-least-once without double counting: the writer crash test. No IP stored: the privacy test (section 7.6, T26). Tenant isolation: the cross-org test (section 7.4).
5. **A test that never failed proves nothing.** Write it, watch it fail for the right reason, then make it pass.

### 6.2 Layers

| Layer | Proves | Tools | Where |
|---|---|---|---|
| Unit | Pure logic: validation, drop rules, visitor id, user-agent mapping, sources, query builder SQL | pytest, hypothesis | `tests/unit/` |
| Integration | One component with its real store: repositories, auth, the rate limit and stream append, writer to ClickHouse, stats queries, worker jobs | pytest + Compose | `tests/integration/` |
| Contract | Two sides agree: OpenAPI and the generated TypeScript types; the stream entry written by ingest and read by writer | CI diff check; `tests/unit/contracts/` | CI, `tests/unit/` |
| Pipeline end to end | Payload -> ingest -> stream -> writer -> ClickHouse; the stats API | pytest marker `e2e` | `tests/e2e/` |
| Privacy | No IP or user agent in any store or log | pytest marker `e2e` | `tests/e2e/test_privacy.py` (T26) |
| Tracker | The right request, only when it should be sent; the size budget | Playwright in Chromium, against the built file ([decision 42](architecture/decisions.md)); `build.mjs` exit code | `apps/tracker/test/` |
| Web | Per [frontend.md](frontend.md) | | `apps/web/` |
| Load and resilience *(after MVP)* | Throughput, latency, no loss under failure | k6 | `ops/k6/` |

**Layout.** Tests mirror the source tree: `tests/{unit,integration}/<area>/test_<module>.py`, for example `tests/unit/ingest/test_bots.py`.

**Markers.** `integration` (needs compose), `e2e` (needs every service), `slow` (over a second). Plain `uv run pytest` runs everything except `e2e`. The fast loop is `uv run pytest -m "not integration and not e2e"`.

### 6.3 Real databases

| Store | Test target | Isolation |
|---|---|---|
| Postgres | database `mieru_test` | Created when missing and migrated to head once per run; each test runs in an outer transaction that is rolled back |
| Redis | database 15 | `FLUSHDB` before each test that asks for Redis |
| ClickHouse | database `mieru_test` | Dropped, created and migrated once per run. Each test gets a fresh `site_id` from a counter starting at 100,000, so tests never see each other's rows |

What each fixture sets up and the limits it brings (an app's own engine can't see a test's rows, the dates salt tests use, the test country file, Redis down, waiting for another process, the stats fixtures), and why ClickHouse is recreated rather than truncated: [reference/backend-tests.md](reference/backend-tests.md).

### 6.4 Time and data

- Tests freeze or move time with `time-machine`. Code reads time only through `mieru.core.clock`.
- Cases worth a test: 23:59:59 to 00:00:00 UTC (salts); a 29- vs 31-minute gap (sessions); a UTC timestamp that falls on another date in the site's timezone (timeseries buckets); a daylight-saving change in `Europe/Kyiv`.
- Factories in `tests/factories.py` build valid objects with overridable defaults, so a test states only what matters to it.
- Stats tests use `mieru.tools.seed` with a fixed seed and small counts, so the answers are known ("300 page views, 100 visitors").
- Property tests (hypothesis) for parsers and the hash: URL and UTM parsing, source classification, domain normalisation, the filter parser, `visitor_id`, and "any request body either parses or raises `InvalidEvent`, never a 500".

### 6.5 The two most important tests

- **The pipeline test** (`tests/e2e/test_pipeline.py`) runs on every PR and proves the backend half of T1-T4 and the stats API; the tracker's Playwright tests prove the browser half.
- **The privacy test** (`tests/e2e/test_privacy.py`, T26) proves the guarantees of section 7.6.

What each one sets up and checks: [reference/backend-tests.md](reference/backend-tests.md).

### 6.6 Flaky tests and coverage

- No `sleep` to wait for something. Poll with a timeout: `await eventually(check, timeout_s=5)`, where `check` is an async function that returns `True` once the state is there ([reference/backend-tests.md](reference/backend-tests.md), "Waiting for another process").
- Fixed seeds for random data and hypothesis. No shared state between tests.
- A flaky test is a bug. Fix it in the same task, or skip it with `reason="flaky: <issue link>"` and an open issue. A skip lives a week at most.
- Coverage is a flashlight, not a goal: aim for 90% in `ingest/`, `writer/` and `stats/`, 85% in `services/`, 80% overall. CI prints the report (`--cov-report=term-missing`); no floor fails the build.

### 6.7 What runs where

| When | What |
|---|---|
| Editor save | ruff format, ruff check |
| pre-commit | ruff format, ruff check, mypy |
| Before a push, and every agent's checks | `scripts/check.sh` (`--full` adds what only CI runs otherwise: the pipeline test, the web build and its budgets, the journeys), and `scripts/diff-check.sh` |
| Every PR (CI) | backend: ruff, format check, mypy, pytest with real databases, then `pytest -m e2e`. tracker: install from the lockfile, the build with its budget, the Playwright tests. image: the `mieru-app` build, which builds the tracker too, then the smoke tests (the apps import, the script is in the image within budget, the country database answers); the `mieru-web` build, then `install.test.sh` against a temporary folder, all in the `.github/actions/images` action. web: the API types regenerated with no diff, typecheck, lint, Vitest, the build within its size budgets, then the Playwright journeys against the real api with Postgres and Redis |
| `main` (CI) | everything above, then `publish` rebuilds both images with their GHCR tags through the same action and pushes them, and the deploy |
| On demand *(after MVP)* | k6 load and resilience scenarios against the server |

### 6.8 Tests written by agents

- Tests come first. The `test-writer` agent writes them from the spec, one slice at a time, and shows they fail for the right reason (an assertion, not an import error) before the slice's implementation exists. The `builder` makes them pass and never edits them.
- Each acceptance criterion maps to at least one test.
- Never delete, skip, `xfail` or weaken an existing test to make a change pass. If a test is wrong, say so and stop.
- Never change an expected value to match new output without explaining why the old value was wrong.
- Never mock the unit under test. Mock only third parties.
- A test file moves with its code, through `git mv`, so `scripts/diff-check.sh` sees a rename and still checks its assertions.

Red flags in a test:

| Smell | Why it proves nothing |
|---|---|
| `assert result is not None`, `assert status in (200, 201, 400)` | Passes for almost any behaviour |
| Expected values copied from the implementation's output | Tests that the code does what it does |
| The function under test is patched | Tests the mock |
| One test covering five behaviours | A failure doesn't say what broke |
| `time.sleep` | Flaky by construction |
| Passes only in a certain order | Shared state |

---

## 7. Security and privacy

Privacy is the product's main promise, so it gets tests like any other feature.

### 7.1 What is protected, from whom

The assets, the actors, and the threats with the control for each: [architecture/security.md](architecture/security.md). The rules below are those controls.

### 7.2 Ingest, the public edge

- **Limits:** body up to 8 KB, name up to 120 characters, domain up to 253, URL up to 2,000 and starting `http://` or `https://`, referrer up to 2,000, up to 30 props, prop keys 1 to 64 and values up to 2,000 characters, and prop values only strings. Anything else gets `400 invalid_event`. `MAX_BODY_BYTES` and `IngestEvent` in `mieru.ingest.pipeline` hold them.
- **Cheap checks first:** unknown or blocked sites, bots and spam are dropped in memory, before any Redis call.
- **Always `202`** for a well-formed request, with `X-Mieru-Dropped` when dropped, so nobody can probe which domains are registered.
- **Client IP** comes only from the `X-Real-IP` header that Caddy sets, or from the TCP peer when there is no Caddy (a local run). `X-Forwarded-For` and `Forwarded` are never read, and in production (`compose.prod.yaml`) uvicorn runs with `--no-proxy-headers`, so it doesn't rewrite the peer from them. The local command in `CLAUDE.md` leaves the flag out, so a local request with `X-Forwarded-For` and no `X-Real-IP` gets the forwarded address as its peer.
- **The IP is used for one request** (visitor id, country) and never stored or logged.
- **Load-test headers** *(after MVP)* work only when `LOADTEST_SECRET` is set, compared with `hmac.compare_digest`.
- **Accepted risk:** anyone can send real-looking events for a registered domain, as with every script-based analytics product. Rate limits and bot filters bound the damage.

### 7.3 Authentication and sessions

| Control | Rule |
|---|---|
| Passwords | 10 to 1,024 characters, and not on the common-password list (`mieru/core/common_passwords.txt`: the 10+ character entries of SecLists' NCSC 100k list, compared without case); argon2id at OWASP's minimum, at most 4 hashes at once ([decision 58](architecture/decisions.md)); rehashed on login when the parameters change |
| Login errors | One message, "Invalid email or password", and the same work for unknown emails (hash a dummy password). Emails are stripped and lowercased everywhere. Login reads the user `FOR SHARE`, so a verify committing meanwhile can't miss the new session or lose its password to a rehash |
| Registration | "Check your inbox" for new and existing emails alike; a verified account gets a "you already have an account" email. A registration never changes an existing account: for an unverified one it sends another link, which carries that registration's password ([decision 61](architecture/decisions.md)) |
| Rate limits | Login: 5 a minute per IP and 10 an hour per email. Registration (and password reset, after the MVP): 5 an hour per IP, and 3 an hour per email from any IP. Checked before the password; over a limit is `429 rate_limited`, except registration's per-email limit, which answers the usual `202` and sends nothing ([decision 62](architecture/decisions.md)). The keys hold a hash of the IP ([decision 59](architecture/decisions.md)) |
| Session token | `secrets.token_urlsafe(32)` in cookie `mieru_session`; only its SHA-256 is stored, in `auth_sessions` |
| Cookie | `HttpOnly; Secure; SameSite=Lax; Path=/`; `Secure` follows `SESSION_COOKIE_SECURE` |
| Lifetime | 30 days (`SESSION_TTL_DAYS`); deleted on logout, all of a user's sessions deleted on a password change (after the MVP). The lookup is cached in Redis for 60 s at most, never past the session's end, and logout deletes the cache too |
| Fixation | A new token on every login; never accepted from a query string |
| Email verification | Single-use link, expires in 24 hours. Opening it sets the password of the registration that sent it, so whoever owns the inbox chooses the password; the user's other links stop working, and every session opened before it ends. An unverified user can log in, with the first registration's password, but adding a site answers `403 forbidden` |

**CSRF**, three layers: `SameSite=Lax` cookies; a middleware (`mieru.api.origin.OriginCheckMiddleware`) that refuses `POST`, `PUT`, `PATCH` and `DELETE` when an `Origin` header is present and isn't `APP_BASE_URL` (`403 bad_origin`, a `null` origin included); and JSON-only endpoints, which a cross-site HTML form can't call. Webhooks are exempt and checked by signature.

### 7.4 Tenant isolation

A site or object the user can't access returns `404`, never `403`, so ids can't be probed.

`tests/integration/test_tenant_isolation.py` keeps this true. It creates org A with a site, then calls every route in `app.routes` that has an id parameter as a user of org B with A's ids, and expects `404` every time. New routes are covered automatically; only routes without tenant data go on an allowlist.

### 7.5 Secrets, server, headers, dependencies

**Secrets**

- Production secrets live in Infisical (`https://eu.infisical.com`, environment `prod`): project `mieru-prod` with the folders `/server`, `/deploy` and `/restore`, and project `mieru-grafana` for Terraform ([ops/README.md](../ops/README.md) section 19). Nobody types one on the server or into a shell; `ops/secrets.sh` runs a command with one folder's values and fills the store.
- On the server, `ops/server-env.sh` writes `/server` into `.env`, readable only by the deploy user, and into the Grafana Cloud token file. Locally, `.env` is gitignored. Never in git, logs, task specs, screenshots or a Claude session.
- A script never puts a value in an argv, a log line or its output: values reach it as environment variables or on stdin, it prints names, and its test greps every output for its dummy values.
- CI holds no secret. A job that needs one asks for `id-token: write` and reads its project from Infisical by OIDC (`Infisical/secrets-action`), as a machine identity whose subject names that job's GitHub environment or event; the project and identity ids are repository variables. Workflows start with `permissions: {}`, and no workflow reads `secrets.` but `GITHUB_TOKEN`.
- `.env.example` and `ops/server.env.example` hold names and comments only. `ops/server.env.example` is the one list of the server's names: `server-env.sh --names` derives the store's from it.
- Claude Code deny rules and `.claude/hooks/protect.sh` block reading `.env`, whatever a prompt says.
- If a secret leaks, rotate it first. Rewriting history is cleanup, not the fix.

**Server and containers**

- SSH keys only, no root login. The provider firewall allows only 22, 80 and 443, because Docker bypasses `ufw` for published ports.
- Only Caddy publishes ports. Databases sit on the internal Compose network.
- Automatic security updates.
- Containers run as a non-root user, from slim images, with a memory limit each, and no secrets baked into the image.

**Headers** (set by Caddy, which also removes `Server` and `Via`)

| Header | Value |
|---|---|
| `Strict-Transport-Security` | `max-age=31536000; includeSubDomains` |
| `X-Content-Type-Options` | `nosniff` |
| `Referrer-Policy` | `strict-origin-when-cross-origin`; `no-referrer` on shared-link pages *(after MVP)* |
| `Content-Security-Policy` | Dashboard only; the policy is in [frontend.md](frontend.md). It includes `frame-ancestors 'none'` |
| `Permissions-Policy` | `camera=(), microphone=(), geolocation=()` |
| `/js/p.js` | `Access-Control-Allow-Origin: *`, `Cache-Control: public, max-age=86400`, no cookies |

**Dependencies**

- Lockfiles are committed. GitHub Actions are pinned to a version or a commit SHA.
- Dependabot opens one PR a month (`.github/dependabot.yml`) that updates the backend packages, the Actions and the base image together, major versions included, with no labels. If a major bump breaks CI, it is dropped from that PR or planned as a task. Security alerts are on, but security-update PRs are off in the repository settings: an advisory shows in the Security tab and is fixed by the next monthly PR, or by hand if it can't wait. Every merge to `main` deploys, so the PR is merged by hand after CI passes.
- In the security pass, CI gains `pip-audit`, `pnpm audit --prod`, Trivy on the images and `gitleaks`, each failing on high severity.
- A new dependency is reviewed in its PR: is it maintained, how big is it, what does it pull in? Prefer the standard library for small things.
- Mieru never fetches a URL a user supplied. The "is it installed?" check queries ClickHouse, not the site.

### 7.6 Privacy guarantees and the privacy test

**Guarantees** (design: [architecture/privacy.md](architecture/privacy.md))

1. The raw IP is used inside `ingest` for one request. It is never written to Redis, ClickHouse, Postgres, logs or traces.
2. The tracker sets no cookies and writes nothing to browser storage.
3. No identifier survives a day or crosses sites: daily salts, the domain in the hash, salts deleted after 48 hours.
4. The user agent is stored only as browser, OS and device. The raw string sits in the stream for about a second.
5. EU hosting, and Cloudflare in DNS-only mode, so no third party sees visitor requests. Faro, which sends the dashboard's own vitals and errors to Grafana Cloud, runs only in the dashboard: the tracker and ingest never load it. In the dashboard it sends no user meta, no console, no raw user agent, no query strings and no site ids in URLs or view names ([frontend.md](frontend.md) section 11).

**The privacy test** (`tests/e2e/test_privacy.py`, T26) sends events with a distinctive IP and user agent, then searches Redis, ClickHouse, Postgres and the logs for them: [reference/backend-tests.md](reference/backend-tests.md). Account deletion, after the MVP: [architecture/security.md](architecture/security.md).

### 7.7 Checklist by area

A task in an area merges only when its rows hold.

| Area | Must be true |
|---|---|
| Config and startup | Secrets are `SecretStr` or `Secret[...]`; no debug or API docs exposure in `ENV=prod`; 500s hide internals in prod |
| Server and deploy | Firewall 22/80/443 (TCP); SSH keys only; only Caddy publishes ports; HTTP redirects to HTTPS; no client IP in any proxy log |
| Auth | argon2id; hashed session tokens; cookie flags; login limiter; generic errors; the Origin check |
| Ingest | Size limits; IP discarded; drop reasons counted; `X-Real-IP` only |
| Stats | Query parameters (`{name:Type}`) for every value and whitelists for metrics and properties, so no SQL text comes from the client; the read-only ClickHouse user (`mieru_reader`, `readonly=1`); its limits: 10 s, 256 MiB, 2 threads per query, and 16 queries and 768 MiB for all of them at once; the cache read only after the membership check, with no filter value in a key; `stats_unavailable` (503) on a timeout, the memory limit, a full server or no answer |
| Security pass | The tenant-isolation test over all routes; the privacy test in CI; scanners in CI; headers checked with `curl -I`; a port scan from outside |
| *(after MVP)* Shared links | Slugs from `secrets`; a rate limit; `no-referrer` and `noindex` |
| *(after MVP)* Billing | Signature checked on the raw body; idempotent webhook handling; live keys refused unless `ENV=prod` |
| *(after MVP)* Alerts and email | Verified addresses; hashed one-time tokens; templates autoescaped |
| Telemetry (T29) | The apps' own spans, no instrumentation package and FastAPI's telemetry off: an HTTP span carries only the method, the route template and the status, so no `client.address` is ever set; no IP, user agent, referrer, query string or body in any span or log line |

---

## 8. Git

- `main` is always deployable. Each task is one short branch (`t17-sites-api`) and one pull request, even when working alone: the PR is where CI runs and the review happens.
- **Conventional commits:** `feat(ingest): drop events for unknown sites`, `fix(writer): ack only after insert`, `test(stats): cover timezone boundaries`, and `chore`, `docs`, `refactor`, `perf`, `ci`, `build`.
- **Every commit builds** and passes tests and linters; pre-commit enforces format, lint and types. Never commit a broken state to fix in the next commit.
- **One task, one pull request,** whatever its size. The spec keeps a task small: its scope, and what it leaves for later tasks.
- **Who does what:** Claude Code never pushes (it's denied in `.claude/settings.json`). The developer pushes, opens the PR and merges once CI is green.
- **Authorship:** the developer is the only author. Commits and PR descriptions carry no AI attribution: no `Co-Authored-By` trailer and no "Generated with" line. `.claude/settings.json` turns Claude Code's own attribution off.
- **`docs/features.json`:** `passes` becomes `true` only after the feature's `check` command was run and passed.
