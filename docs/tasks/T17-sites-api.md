---
id: T17
title: Sites API
mode: agent
status: done
features: [A2]
depends: [T16]
branch: t17-sites-api
---

# T17 Sites API

## Goal
A verified user can add a site through the dashboard API, list, change and delete their sites, get the snippet to paste, and ask "is it installed?". Ingest counts a new or changed site's events within about a second, not after its 30 s reload. The web half of A2 is T23.

## Context to read
- `docs/architecture/api.md`: "Dashboard API" (the Sites row), "Auth endpoints" (the shape to follow)
- `docs/architecture/data-model.md`: Postgres items 2, 5 and 9, "Redis keys"; `write-path.md`: "The caches"; `decisions.md` rows 38 and 39
- `docs/conventions.md` sections 2, 5 (data rules, error codes, backend names), 7.1, 7.4, and 7.5 (Mieru never fetches a customer's URL)
- `docs/architecture/tracker.md`: "The snippet"; `docs/frontend.md` section 2 (the ingest URL comes from the API at run time)
- Patterns, under `apps/backend/`: `services/auth.py` (each service commits its own work; `get_me` returns a schema), `services/sites.py` (`begin_nested` with `IntegrityError` mapped to `Conflict`), `api/routes/auth.py`, `api/deps.py`, `ingest/refresh.py`, `tests/integration/api/conftest.py`, `tests/integration/test_tenant_isolation.py`

## Scope
- **In:** the six site endpoints; the domain rules; the snippet; the install check against ClickHouse; `sites:version` and ingest's reload on a change; `invalid_domain`.
- **Out:**
  - the web pages and the install-check polling (T20, T23);
  - deleting a deleted site's ClickHouse rows (after the MVP, with account deletion; decision 64);
  - a limit on sites per organization (A3, after the MVP);
  - `stats_unavailable` when ClickHouse is down (T18; until then `verify` answers `500`);
  - choosing the organization in `POST /sites` (teams, after the MVP);
  - the `create_site` tool bumping `sites:version` (a site it adds counts after ingest's next 30 s reload).
- **Changed on purpose:** none of the existing tests.
- **Files allowed to change** (code under `apps/backend/`):
  - `src/mieru/core/errors.py`
  - `src/mieru/schemas/sites.py` (new)
  - `src/mieru/repositories/sites.py`
  - `src/mieru/stats/__init__.py`, `src/mieru/stats/events.py` (new)
  - `src/mieru/services/sites.py`
  - `src/mieru/api/deps.py`, `src/mieru/api/app.py`, `src/mieru/api/routes/sites.py` (new)
  - `src/mieru/ingest/refresh.py`, `src/mieru/ingest/app.py`
  - Tests: new `tests/integration/api/test_sites.py`; changed `tests/integration/api/conftest.py` (paths and helpers); new tests only in `tests/unit/services/test_sites.py`, `tests/unit/core/test_errors.py`, `tests/integration/services/test_sites.py`, `tests/integration/ingest/test_refresh.py`, `tests/integration/tools/test_create_site.py`
  - Docs: `docs/architecture/{api,data-model,decisions,write-path,tracker}.md`, `docs/conventions.md` (sections 1, 5, 7.3)

## Interfaces
- **Error:** `InvalidDomain` (`invalid_domain`, 422) in `mieru.core.errors`.
- **Domain rules** (`mieru.services.sites.clean_domain(raw) -> str`, for anything a user types; `normalize_domain` stays as it is for ingest's per-event lookup):
  1. strip spaces and lowercase; drop a leading `http://` or `https://` and one trailing `/`;
  2. encode an internationalized name to ASCII with the stdlib `idna` codec (`bücher.example` becomes `xn--bcher-kva.example`, what `location.hostname` reports); a `UnicodeError` is `InvalidDomain`;
  3. drop one leading `www.`;
  4. the result must be a hostname: at most 253 characters, two labels or more, each label 1 to 63 of `a-z`, `0-9` and `-`, not starting or ending with `-`, and a last label that starts with a letter. So no `localhost`, IP address, port, path, query, `*` or `_`.
- **Snippet** (`snippet(domain, ingest_base_url) -> str`), two lines joined by `\n`, with `ingest_base_url` as `str(INGEST_BASE_URL).rstrip("/")`:

  ```html
  <script>window.mieru=window.mieru||function(){(mieru.q=mieru.q||[]).push(arguments)}</script>
  <script defer data-domain="{domain}" src="{ingest_base_url}/js/p.js"></script>
  ```
- **Schemas** (`mieru.schemas.sites`):
  - `SiteCreate`: `domain` (str, at most 300), `timezone` (str, at most 64, default `"UTC"`);
  - `SiteUpdate`: `domain` and `timezone`, each `str | None = None`; only the fields given change, and `{}` changes nothing;
  - `SiteOut`: `id`, `organization_id`, `domain`, `timezone`, `status`, `created_at`, `snippet`;
  - `InstallCheck`: `installed` (bool).
- **Repositories** (`mieru.repositories.sites`; `insert_site` and `list_all_sites` stay):
  - `list_sites_for_user(session, user_id) -> Sequence[Site]`: the sites of every organization the user belongs to, oldest first;
  - `get_site_for_user(session, user_id, site_id, *, owner=False) -> Site | None`: None when the user isn't a member of the site's organization, or with `owner=True`, isn't its owner;
  - `update_site_fields(session, site, *, domain=None, timezone=None) -> None` (flush; a taken domain raises `IntegrityError`);
  - `delete_site_by_id(session, site_id) -> None`.
- **`mieru.stats.events.has_events(ch: ClickHouse, site_id: int) -> bool`:** `SELECT 1 FROM events WHERE site_id = {site_id:UInt32} LIMIT 1`, with a bound parameter.
- **`mieru.services.sites`:**
  - `SITES_VERSION = "sites:version"`;
  - `create_site(session, org_id, domain, timezone) -> Site` keeps its signature (the tool uses it), and now cleans the domain with `clean_domain`;
  - `list_sites(session, user_id, *, ingest_base_url) -> list[SiteOut]`;
  - `get_site(session, user_id, site_id, *, ingest_base_url) -> SiteOut`;
  - `add_site(session, redis, user_id, *, domain, timezone, ingest_base_url) -> SiteOut`: `403 forbidden` "Verify your email to add a site" for an unverified user; the site goes to the oldest organization the user owns (each user gets one at signup);
  - `update_site(session, redis, user_id, site_id, *, domain, timezone, ingest_base_url) -> SiteOut`;
  - `delete_site(session, redis, user_id, site_id) -> None`;
  - `check_install(session, ch, user_id, site_id) -> InstallCheck`: the membership check comes before any ClickHouse query.

  Each commits its own work. A write needs the `owner` role, a read any membership; anything else is `404 not_found`, so ids can't be probed. After a write commits, `INCR sites:version`. If that fails, the request answers `500` as any Redis failure does, the change stands, and ingest sees it on its 30 s reload.
- **Endpoints** (under `/api/v1`, all with a session; `api/routes/sites.py`; `get_clickhouse` and `ClickHouseDep` in `api/deps.py`):

  | Request | Response |
  |---|---|
  | `GET /sites` | `200 [SiteOut]` |
  | `POST /sites {domain, timezone?}` | `201 SiteOut`; `422 invalid_domain`; `422 validation_failed` (unknown timezone); `409 conflict` (domain taken, by any organization); `403 forbidden` (email not verified) |
  | `GET /sites/{site_id}` | `200 SiteOut`; `404` |
  | `PATCH /sites/{site_id} {domain?, timezone?}` | `200 SiteOut`; the same `422` and `409`; `404` |
  | `DELETE /sites/{site_id}` | `204`; `404`. The site's ClickHouse rows stay (decision 64) |
  | `GET /sites/{site_id}/verify` | `200 {"installed": bool}`: has any event of the site reached ClickHouse; `404` |
- **Ingest** (`mieru.ingest.refresh.refresh_forever(sessions, sites, salts, *, interval_s=REFRESH_INTERVAL_S, redis=None, poll_s=VERSION_POLL_S)`, `VERSION_POLL_S = 1.0`):
  - with `redis`, it reads `sites:version` every `poll_s`, and reloads when the value differs from the one it last saw, or when `interval_s` has passed since the last reload. A failed read counts as no change. It starts with no value seen, so its first poll reloads once when the key exists;
  - a reload a change caused logs `sites_reloaded` (`sites`: the count);
  - without `redis` it works as before. `ingest/app.py` passes `app.state.redis`.
- **Logs:** `site_created` (`site_id`, `organization_id`), `site_updated` and `site_deleted` (`site_id`). Ids only.

## Acceptance criteria
1. `clean_domain` accepts a bare domain, `www.`, capitals, spaces, a pasted `https://.../`, and an internationalized name (to punycode), and refuses `localhost`, an IPv4 address, a port, a path, a query, `*.`, `_`, an empty label, a 64-character label, a name over 253 characters and an empty string, each with `InvalidDomain`. `snippet` gives exactly the two lines above. (auto: `uv run --directory apps/backend pytest tests/unit/services/test_sites.py tests/unit/core/test_errors.py`)
2. A verified user's `POST /sites` gives `201` with the cleaned domain, their own organization, `status` `active`, the snippet with `INGEST_BASE_URL`, a stored row, and `sites:version` one higher. An invalid domain, an unknown timezone, a domain taken by any organization (with `www.` or capitals too) and an unverified user each get their error, store nothing, and leave `sites:version` as it was. (auto: `uv run --directory apps/backend pytest tests/integration/api/test_sites.py -k create`)
3. `GET /sites` lists only the sites of the caller's organizations, oldest first. `GET /sites/{id}` answers `200` for one of them, and `404` for another organization's site and for an unknown id. (auto: `... test_sites.py -k "list or get"`)
4. `PATCH` changes the domain or the timezone under the same rules and raises `sites:version`. A member who isn't the owner and an outsider get `404`, and nothing changes. (auto: `... test_sites.py -k update`)
5. `DELETE` answers `204`, removes the row, raises `sites:version`, and a later `GET` is `404`. A member who isn't the owner and an outsider get `404`, and the site stays. (auto: `... test_sites.py -k delete`)
6. `verify` answers `{"installed": false}` for a site with no events, `true` after one event of the site in ClickHouse, and `404` to an outsider. (auto: `... test_sites.py -k verify`)
7. With `redis`, `refresh_forever` loads a new site within a few polls after `sites:version` changes, and doesn't reload before `interval_s` when it doesn't. The existing loop test still passes. (auto: `uv run --directory apps/backend pytest tests/integration/ingest/test_refresh.py`)
8. The tenant-isolation test, unchanged, covers the new routes: `401` without a session and `404` to another organization. (auto: `uv run --directory apps/backend pytest tests/integration/test_tenant_isolation.py`)
9. The `create_site` tool and service refuse an invalid domain with `invalid_domain` (the tool exits 1) and write nothing. (auto: `uv run --directory apps/backend pytest tests/integration/tools/test_create_site.py tests/integration/services/test_sites.py`)
10. Against the running api, ingest and writer: a site added in Bruno gets its first event accepted at once (no `unknown_site`), and `verify` turns `true` once the writer stores it. (human: the private flow walkthrough)

## Tests to write
- `tests/unit/services/test_sites.py` (1): `clean_domain` cases, `snippet`; `tests/unit/core/test_errors.py`: `InvalidDomain` is 422 `invalid_domain`
- `tests/integration/api/test_sites.py` (2-6, and the A2 check): through `auth_client` with `register_verified` and `log_in`; other organizations from the factories (`make_site`, `make_user`, `make_membership`); `sites:version` read from `redis_db`; events through `insert_events(ch, [make_event(site.id)])`
- `tests/integration/ingest/test_refresh.py` (7), `tests/integration/services/test_sites.py` and `tests/integration/tools/test_create_site.py` (9)

## Proof of done
- `uv run --directory apps/backend pytest -m e2e` still passes.
- A2 stays `passes: false`: its check also needs `apps/web` (T23).

## Notes
- Domain squatting is an accepted risk: domains are unique across organizations, as in Plausible, so whoever adds a domain first holds it. A dispute is settled by hand.
- Tests first (`test-writer`): 76 new tests. Before the build each failed on a missing name (`clean_domain`, `snippet`, `InvalidDomain`), the 404 of a route that wasn't there, or `refresh_forever`'s missing `redis` keyword; the existing 736 passed.
- Build: an empty `PATCH` answers the site and leaves `sites:version` alone. A path id outside 1 to 2^31-1 answers `422`, before Postgres would fail on it. `stats.events` and `services.sites` import `ClickHouse` only for type checking, so ingest, which imports the sites service, still loads no ClickHouse driver. Checks: pytest 812 passed, e2e 1 passed, ruff, format and mypy clean.
- Review fixes: one new test (an unreadable `sites:version`), so 77 new tests in all; pytest 813 passed, e2e 1 passed.
- The flow walkthrough was proven on a stand: a scratch worktree with these changes, api, ingest and writer on `mieru_test` and Redis 13. Its rows were deleted afterwards. The developer's local `mieru` holds no organizations, users or sites now, so the walkthrough starts with a registration.

## Review
**Reviewer, 2026-12-04:** 0 must-fix, 2 should-fix, 4 nits.
1. [should-fix, fixed] `services/sites.py` `check_install`: the request held a pooled Postgres connection, in an open transaction, while it waited on ClickHouse (up to 30 s), so a hung ClickHouse and a few polling tabs could drain the pool. It commits before the ClickHouse query now.
2. [should-fix, fixed] `ingest/refresh.py`: an error other than `RedisError` while reading `sites:version` (a value that isn't UTF-8 raises `UnicodeDecodeError`) ended the refresh task silently, and with it the salt refresh. Any error now counts as no change and logs `sites_version_unavailable` once per run of failures. Its new test failed before the fix.
3. [nit, left] `services/sites.py`: `site_created`, `site_updated` and `site_deleted` are logged after the `INCR`, so a failed `INCR` leaves a committed change unlogged.
4. [nit, left] `services/sites.py` `clean_domain`: the stdlib `idna` codec follows IDNA 2003, so `straße.de` becomes `strasse.de`, and `ς` and the zero-width joiners differ from what browsers report (UTS 46).
5. [nit, left] tests: no test checks the log lines `site_created`, `site_updated`, `site_deleted` and `sites_reloaded`, or that they carry ids only.
6. [nit, fixed] `data-model.md`: a lost `sites:version` may repeat a value ingest has seen; the row says so now.

**Verifier, 2026-12-04: NEED_HUMAN.** 1-9 pass (exit 0) · 10 human: for run 2 · pytest 813 passed · e2e 1 passed · A2 stays false (its check needs `apps/web`, T23) · Scope clean · Test integrity clean.

**Done, 2026-12-04:** the developer ran the lab against the running api, ingest and writer, and confirmed criterion 10 with `/task T17`; final verdict DONE. A2 stays `passes: false` until T23 adds the web half.
