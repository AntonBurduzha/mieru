---
id: T16
title: Auth
mode: human
status: done
features: [A1]
depends: [T05]
branch: t16-auth
---

# T16 Auth

## Goal
A person can sign up, verify their email by a link, log in, and log out through the dashboard API. A session lasts 30 days and ends at once on logout. Every route outside a short public list refuses anyone without a session. The web half of A1 is T20.

## Context to read
- `docs/architecture/api.md`: "Dashboard API", "Auth model"; `docs/architecture/data-model.md`: Postgres (`users`, `memberships`, `auth_sessions`), "Redis keys"; `decisions.md` row 12
- `docs/conventions.md` sections 2, 3 (Redis keys, cookie, outbox), 5 (names, `email_tokens`, error codes), 6.3 (Postgres and Redis fixtures), 7.3, 7.4
- `docs/architecture/deployment.md` and `ops/README.md` section 10 (rollback)
- Patterns, under `apps/backend/`: `services/sites.py` (`begin_nested` + `IntegrityError` to `Conflict`), `ingest/stream.py` (`count_event`: `INCR` + `EXPIRE NX`), `ingest/routes.py` (`client_ip`), `api/app.py` (`lifespan`), `migrations/versions/0001_*.py`, `tests/integration/conftest.py` (`db_session`, `serve`, `redis_db`)

## Scope
- **In:** migration `0002` (`users`, `memberships`, `auth_sessions`, `email_tokens`); argon2id passwords; register, verify-email, login, logout, `/me`; the session cookie and its 60 s Redis cache; the login and registration limiters; the Origin check; the dev outbox; the tenant-isolation test; deploy.sh going on when the database is ahead of the image.
- **Out:**
  - the web pages (T20);
  - sites and "unverified users can't add sites" (T17);
  - the Resend sender (T27);
  - password reset and change, and resending a link outside registration (after the MVP);
  - deleting expired `auth_sessions` and `email_tokens` rows (T25);
  - special handling while Redis is down (auth requests answer 500, `/health/ready` shows it).
- **Changed on purpose:** `tests/integration/db/test_migrations.py` gains the new tables and their keys. Nothing in it is loosened.
- **Files allowed to change** (code under `apps/backend/`):
  - `pyproject.toml`, `uv.lock` (`argon2-cffi`); `.env.example`
  - `migrations/versions/0002_users_auth.py`
  - `src/mieru/models/`: new `user.py`, `membership.py`, `auth_session.py`, `email_token.py`; `__init__.py`
  - `src/mieru/core/`: new `security.py`, `common_passwords.txt`, `email.py`, `ratelimit.py`; changed `errors.py`, `config.py`
  - `src/mieru/repositories/`: new `users.py`, `memberships.py`, `auth_sessions.py`, `email_tokens.py`
  - `src/mieru/services/auth.py`; `src/mieru/schemas/__init__.py`, `schemas/auth.py`
  - `src/mieru/api/`: `app.py`, new `deps.py`, `origin.py`, `routes/auth.py`
  - `ops/deploy.sh`
  - Tests: new `tests/unit/core/test_{security,email}.py`, `tests/integration/core/test_ratelimit.py`, `tests/unit/api/test_origin.py`, `tests/integration/api/conftest.py`, `tests/integration/api/test_{auth,limits}.py`, `tests/integration/test_tenant_isolation.py`; changed `tests/factories.py`, `tests/integration/db/test_migrations.py`, new tests only in `tests/unit/core/test_config.py`
  - Docs: `docs/architecture/{api,data-model,decisions,deployment}.md`, `docs/conventions.md` (sections 1, 3, 5, 7.3), `ops/README.md`, `CLAUDE.md` (the IP rule, below)

## Interfaces
- **Tables** (`0002`, constraint names by convention; `created_at` set by the app):
  - `users(id uuid pk default gen_random_uuid(), email text unique, password_hash text, email_verified_at timestamptz null, created_at)`
  - `memberships(user_id fk cascade, organization_id fk cascade, role text check in ('owner','member'), created_at)`, with the pk `(user_id, organization_id)` and an index on `organization_id`
  - `auth_sessions(id uuid pk, user_id fk cascade indexed, token_hash text unique, expires_at, created_at)`
  - `email_tokens(id uuid pk, user_id fk cascade indexed, token_hash text unique, purpose text check in ('verify_email'), password_hash text, expires_at, used_at null, created_at)` (`password_hash` since run 2, decision 61)
- **`mieru.core.security`** (sync, pure):
  - `new_token() -> str` is `secrets.token_urlsafe(32)`;
  - `hash_token(token) -> str` is the SHA-256 hex;
  - `hash_password(password) -> str` uses argon2id with `time_cost=2`, `memory_cost=19456` (19 MiB) and `parallelism=1` (OWASP's minimum);
  - `verify_password(password_hash, password) -> bool` is False on a mismatch or a malformed hash;
  - `needs_rehash(password_hash) -> bool`;
  - `is_common_password(password) -> bool`, case-insensitive, over `common_passwords.txt`: the 10+ character entries of SecLists' NCSC 100k list (MIT), with a first `#` line naming the source and commit.
- **`mieru.core.email`:** `Email(to, subject, text)` (a dataclass); `Mailer` (a Protocol, `async send(email)`); `OutboxMailer(directory)` writes one RFC 5322 `.eml` per email (stdlib `EmailMessage`) through `asyncio.to_thread` and logs `email_written` (`file`, the file's name). It never logs the address.
- **`mieru.core.ratelimit.hit(redis, key, *, window_s) -> int`:** `INCR` and `EXPIRE NX` in one pipeline; returns the count.
- **Settings:** `email_outbox_dir: Path = Path(".outbox")` (`EMAIL_OUTBOX_DIR`). `RESEND_API_KEY` is still unused.
- **Errors:** `BadOrigin` (`bad_origin`, 403) and `InvalidToken` (`invalid_token`, 400) in `mieru.core.errors`.
- **`mieru.services.auth`:**
  - `register(session, redis, mailer, *, email, password, client_key, app_base_url) -> None`
  - `verify_email(session, redis, token) -> None` (`redis` since run 2: verifying ends the user's earlier sessions)
  - `login(session, redis, *, email, password, client_key, ttl_days) -> NewSession(token, user_id)`
  - `logout(session, redis, token) -> None`
  - `authenticate(session, redis, token) -> CurrentSession(user_id, token_hash)`
  - `get_me(session, user_id) -> Me`

  Each service commits its own work. Argon2 runs through `asyncio.to_thread` behind an `asyncio.Semaphore(4)`, so at most 76 MiB is hashing at once in the 384 MiB api container.
- **Rules:**
  - Emails are stripped and lowercased.
  - A password is 10 to 1,024 characters and not common (`validation_failed`, `details.reason`: `too_short` or `too_common`).
  - Register creates the user, a personal organization (named after the email's local part) and an `owner` membership in one transaction, commits, then sends the link `{APP_BASE_URL}/verify-email?token=<token>` (24 h, single use).
  - An existing verified email gets a "you already have an account" email. An existing unverified one gets a new link, and the account doesn't change: each link carries its registration's password, and opening it sets that password, ends the user's other links and every session (since run 2, decision 61). The response is the same either way.
  - Login checks the limits first, then hashes a dummy password for an unknown email.
- **Endpoints** (under `/api/v1`):

  | Request | Response |
  |---|---|
  | `POST /auth/register {email, password}` | `202 {"status": "check_inbox"}` |
  | `POST /auth/verify-email {token}` | `200 {"status": "verified"}`; `400 invalid_token` when unknown, used or expired |
  | `POST /auth/login {email, password}` | `200` with the `Me` body and `Set-Cookie: mieru_session=<token>; HttpOnly; SameSite=Lax; Path=/; Max-Age=2592000` (`Secure` per `SESSION_COOKIE_SECURE`); `401 unauthorized` "Invalid email or password" |
  | `POST /auth/logout` | `204`, and the cookie is cleared, with or without a session |
  | `GET /me` | `200 {"id", "email", "email_verified", "organizations": [{"id", "name", "role"}]}`; `401` without a valid session |

  A limit exceeded is `429 rate_limited`, and then the password isn't checked.
- **`mieru.api.deps`:**
  - `get_session` (tests override it with `db_session`), `get_redis`, `get_mailer`;
  - `client_key(request)` is `sha256(X-Real-IP or the peer)[:16]`, so the raw IP goes no further than the dependency;
  - `current_session` reads only the cookie `mieru_session`. `CurrentUser` is its `Annotated` alias.
- **`mieru.api.origin.OriginCheckMiddleware`** (pure ASGI): it refuses `POST`, `PUT`, `PATCH` and `DELETE` with `403 bad_origin` when an `Origin` header is present and isn't `str(APP_BASE_URL).rstrip("/")`. It sits inside `RequestContextMiddleware`, so the 403 carries `X-Request-Id`.
- **Redis keys:**
  - `auth:{token_hash}` holds the user id, for `min(60 s, the time left)`, and logout deletes it;
  - `rl:login:{client_key}:{minute}`: 5;
  - `rl:login-email:{sha256(email)[:16]}:{hour}`: 10;
  - `rl:register:{client_key}:{hour}`: 5;
  - `rl:register-email:{sha256(email)[:16]}:{hour}`: 3, and past it the usual `202` with nothing sent (since the security follow-up, decision 62).
- **Logs:**
  - lines: `user_registered`, `email_verified`, `login_succeeded`, `login_failed`, `login_rate_limited` (`scope`: `ip` or `email`), `register_rate_limited` (`scope`: `ip` or `email`), `logged_out`;
  - ids only: never an email address, a password, a token or an IP.
- **`ops/deploy.sh` `migrate`:** when `alembic upgrade head` fails with `Can't locate revision`, it logs `Postgres is ahead of this image (a rollback): migrations skipped` and goes on. Any other failure still stops the deploy.

## Acceptance criteria
1. Migration 0002 creates the four tables with their keys, checks and cascades. Down and up again work, and the models match. (auto: `uv run --directory apps/backend pytest tests/integration/db/test_migrations.py`)
2. `security`: token shape and hash, an argon2id round trip with the fixed parameters, False on a mismatch or garbage, `needs_rehash` for other parameters, and the common-password check. (auto: `uv run --directory apps/backend pytest tests/unit/core/test_security.py`)
3. Register gives `202`, a user, an organization, an owner membership and one `.eml` with a link. A known email gets the same `202` and no new user: verified gets "already have an account", unverified gets a new link. Short, common and invalid input gets `422`. (auto: `uv run --directory apps/backend pytest tests/integration/api/test_auth.py -k register`)
4. The link verifies once. Reuse, an unknown token, and a token after 24 h each give `400 invalid_token`. (auto: `... test_auth.py -k verify`)
5. Login sets the cookie with the flags above, and the stored row holds only the token's SHA-256. A wrong password and an unknown email give the same `401` body. An unverified user can log in. Each login gets a new token. An outdated hash is rehashed. (auto: `... test_auth.py -k login`)
6. `/me` answers with a cookie, and `401` without one, with a bad one, after 30 days, or with the token in the query string. After logout, the same cookie gets `401` at once, even with `auth:{hash}` cached (its TTL ≤ 60). (auto: `... test_auth.py -k "me or logout"`)
7. The 6th login in a minute from one IP gets `429`, even with the right password. Another IP passes, and so does the next minute. The 11th login in an hour for one email gets `429` across IPs. The 6th register in an hour from one IP gets `429`. No Redis key holds the raw IP. (auto: `uv run --directory apps/backend pytest tests/integration/api/test_limits.py`)
8. A cross-site `Origin` (or `null`) on a `POST` gets `403 bad_origin` with `X-Request-Id`. The app's own origin, no `Origin` header, and a `GET` pass. (auto: `uv run --directory apps/backend pytest tests/unit/api/test_origin.py tests/integration/api -k origin`)
9. Every route outside the public list (health, version, docs, `/auth/*`) answers an anonymous request with `401`. Every route with an id parameter answers `404` to a member of another organization (none yet; T17's are covered automatically). (auto: `uv run --directory apps/backend pytest tests/integration/test_tenant_isolation.py`)
10. Captured logs of a register, verify, login and logout hold no email, password, token or IP. (auto: `... test_auth.py -k logs`)
11. In a T15 checkout, `alembic upgrade head` against a database at `0002` prints `Can't locate revision identified by '0002'`, the string `deploy.sh` matches, and `bash -n ops/deploy.sh` exits 0. (human: the tutorial's deploy step)

## Tests to write
- `tests/unit/core/test_security.py` (2), `test_email.py` (the `.eml` in `tmp_path`), plus `test_config.py` (the outbox default); `tests/integration/core/test_ratelimit.py` (needs Redis 15)
- `tests/unit/api/test_origin.py` (8), over a tiny Starlette app
- `tests/integration/api/conftest.py`:
  - `auth_app` and `auth_client`: the api app with `get_session` set to `db_session`, the outbox in `tmp_path`, and Redis 15;
  - `outbox()`, which reads the emails;
  - `register_verified(...)`.
- `tests/integration/api/test_auth.py` (3-6, 10, and the A1 check), `test_limits.py` (7; `time_machine`, `X-Real-IP` from 203.0.113.0/24)
- `tests/integration/test_tenant_isolation.py` (9); `tests/integration/db/test_migrations.py` extended (1)
- `tests/factories.py`: `make_user(session, *, email=None, password=..., verified=True)`, `make_membership`

## Proof of done
- `uv run --directory apps/backend pytest -m e2e` still passes.
- `cd apps/backend && uv build --wheel && unzip -l dist/*.whl | grep common_passwords.txt`
- A1 stays `passes: false`: its check also needs `apps/web` (T20).

## Notes
- The api reads a dashboard user's IP only to hash it for the limiter keys (conventions 3). `CLAUDE.md`'s rule then reads: "A visitor's raw IP never leaves `mieru.ingest`; the api keeps only a hash of a user's IP, for the login limiter."
- Rollback across a migration (closes the roadmap's open question): deploy.sh goes on when the database is ahead. This works for rollbacks to T16 or later. T15's deploy.sh still stops.
- Claude wrote the tests before the build, in human mode (`test-writer`, uncommitted): 601 existing tests pass; the new ones fail only on missing modules, tables and settings. `hit`'s test needs Redis, so it lives in `tests/integration/core/`, and `email_written` carries the file name, since `Email` has no kind (both fixed in the spec at the time).
- Test fix during the prototype: since FastAPI 0.162, `app.routes` holds an included router as one `_IncludedRouter` entry, so `test_tenant_isolation.py` walks the routes with `fastapi.routing.iter_route_contexts`, which FastAPI's own OpenAPI generation uses. Its meaning is unchanged. The first build found it vacuous (no routes seen), and its own assertion on `/api/v1/me` caught it.
- The prototype (a scratch worktree, test databases only) passed the full suite as written: 726 passed, e2e 1 passed, ruff, format and mypy clean, `common_passwords.txt` in the wheel.
- 2026-12-03: the developer typed tutorial steps 3.1-3.3 and asked Claude to build the rest. Claude wrote 3.4-3.11 from the tutorial's proven code: the four repositories, `core/ratelimit.py`, the service, `api/origin.py`, the middleware in `app.py` and `ops/deploy.sh`. The suite matches the prototype: 726 passed, e2e 1 passed, ruff, format and mypy clean. The tutorial gained a section that walks the whole flow through Bruno and SQL, proven on a stand against `mieru_test`. The mode stays human, so run 2 is the human check.
- 2026-12-04, run 2 (human check): Claude wrote the docs from the code. The reviewer found a must-fix that sits outside the allowed files: in the image, uid 10001 can't create `/app/.outbox` (checked on `mieru-app:local`), so a registration in production commits the user and answers `500`. The developer chose to leave it until the Resend sender (T27); decision 60, `ops/README.md` section 12 and T27's roadmap row say so. The developer also chose to mitigate the pre-registration takeover now (Виправ 3, with Claude's two tests red for it first). The prototype on a stand passed 730. The developer then asked Claude to apply it: 730 passed in the tree. With it in, `api.md`, `data-model.md` and conventions 7.3 get the new rule. T21's mode change in the roadmap (human to agent) is the developer's, and it is kept.

## Review
**Reviewer, 2026-12-04:** 1 must-fix, 3 should-fix, 7 nits.
1. [must-fix, left until T27 (developer's choice)] `core/email.py:48`: `.outbox` under the root-owned `/app` in the image, so production registration answers `500` after the commit. Documented in decision 60 and `ops/README.md` section 12.
2. [should-fix, design, fixed by Claude at the developer's request, Виправ 3] `services/auth.py:167`: re-registering an unverified email kept the first password, so whoever registered first could keep the account. The fix: the newest password wins, unused links and sessions end, and `verify_email` ends earlier sessions. Open: the password isn't tied to the link, so a re-registration between the owner's registration and their click still wins (a pending hash on `email_tokens`, after the MVP).
3. [should-fix, fixed by Claude, Виправ 1] `services/auth.py:158`: an `IntegrityError` not about the email answered `202` with no user. It's re-raised now.
4. [should-fix, fixed by Claude, Виправ 2] `tests/integration/api/test_auth.py`: nothing checked the dummy hash for an unknown email. A new test counts the `verify_password` calls, and it fails without that line.
5. [nit, left] `services/auth.py:81`: the dummy hash is computed on the first unknown-email login, outside the semaphore.
6. [nit, left] `api/origin.py:25`: `403` and `bad_origin` are literals; `BadOrigin` is unused.
7. [nit, left] `api/routes/auth.py:64`: login calls two service functions.
8. [nit, left] `services/auth.py:213`: login holds its transaction open while it waits for argon2.
9. [nit, left] `schemas/auth.py:15`: register normalizes the email through email-validator (a punycode domain becomes Unicode), login only lowercases it.
10. [nit, left] `tests/integration/core/test_ratelimit.py:20`: builds Redis 15 by hand instead of using `redis_db`.
11. [nit, kept] `docs/roadmap.md`: T21's mode change is the developer's.

**Verifier, 2026-12-04: DONE** (before Виправ 1-3). 1-10 pass (exit 0) · 11 human: confirmed in run 2 (`bash -n` exit 0, the matched string checked against Alembic's source) · e2e 1 passed · `common_passwords.txt` in the wheel · A1 stays false · Scope clean · Test integrity clean.

**Reviewer, 2026-12-04 (after Виправ 1-3):** 0 must-fix, 2 should-fix, 2 nits.
1. [should-fix, fixed by Claude, Виправ 4] `services/auth.py:182`: register's password overwrite ran on a stale read, so a verify committed in between could leave a verified account with the second registrant's password. It's now `UPDATE ... WHERE email_verified_at IS NULL` (`set_unverified_password_hash`); when that matches nothing, the "already have an account" email goes out.
2. [should-fix, fixed by Claude, Виправ 5] `services/auth.py:188`: the cache keys were deleted after the email, so a failed send left the deleted sessions cached. `_send_link` is split into `_new_link` and `_send_link`, and the keys are now deleted between the commit and the send.
3. [nit, fixed] spec Interfaces: `verify_email` takes `redis` now.
4. [nit, fixed] `data-model.md`: the `auth:{token_hash}` row names every place that deletes it.
Left: a verify and a re-registration of the same user can deadlock (token, then user, against user, then token). Postgres aborts one, and it answers 500.

**Verifier, 2026-12-04 (after Виправ 1-3): DONE.** 1-10 pass (exit 0) · 11 human: confirmed in run 2 · e2e 1 passed · wheel holds `common_passwords.txt` · A1 stays false · Scope clean · Test integrity clean.

**Verifier, 2026-12-04 (after Виправ 4-5): DONE.** 1-10 pass (exit 0) · 11 human: confirmed in run 2 · pytest 732 passed · e2e 1 passed · wheel holds `common_passwords.txt` · A1 stays false · Scope clean · Test integrity clean.

**Done, 2026-12-04:** the developer tested the flow from the tutorial, confirmed criterion 11, and asked Claude to apply Виправ 3; final verdict DONE. Open: production registration answers 500 until T27 (decision 60), and the password isn't tied to the link (roadmap open questions).

**Security review of the commit, 2026-12-04:** 2 findings; the developer asked Claude to fix both and amend.
1. [fixed, Виправ 6] `services/auth.py`: a registration could still set an unverified account's password, and a stranger's re-registration between the owner's and their click won. Each link now carries its registration's password (`email_tokens.password_hash`, added to `0002`, which was never deployed). `verify_email` sets it through `verify_user`, `UPDATE ... WHERE email_verified_at IS NULL`, and then ends the other links and every session. A registration never changes an existing account. This replaces the Виправ 3-5 rule (decision 61).
2. [fixed, Виправ 7] `services/auth.py`: a logout committed between `authenticate`'s read and its cache write left the revoked session cached for up to 60 s. `authenticate` now reads the row again after the write and deletes the key if it's gone.
Tests: two of today's takeover tests were rewritten for the new rule, and one was added for a registration after the owner's. The email-failure test went, since a registration no longer ends sessions. A race test for item 2 was added. `test_migrations.py` lists the new column, and its raw inserts supply it, so each still fails only on its own CHECK. pytest 733 passed, e2e 1 passed.

**Reviewer, 2026-12-04 (after Виправ 6-7):** 0 must-fix, 5 should-fix, 2 nits; all applied (Виправ 8).
1. [should-fix, fixed] `repositories/email_tokens.py:47`: the token's `FOR UPDATE` deadlocked two links opened at once (reproduced 3/3 on `mieru_test`). Removed: `verify_user` already serializes on the user row. The same script now gives `ok` and `InvalidToken` in 0.01 s.
2. [should-fix, fixed] `tests/integration/api/test_auth.py`: nothing proved that a registration alone leaves the account unchanged. Both takeover tests now assert the hash, both passwords and the early session before the click.
3. [should-fix, fixed] `services/auth.py` `login`: a login racing the owner's verify could commit a session after the verify's delete, or rehash the old password over the new one. Login now reads the user `FOR SHARE` (`get_user_by_email(..., lock=True)`, fresh from the database).
4. [should-fix, fixed] `services/auth.py` `_send_link`: the link email now warns whoever didn't sign up not to open it. A roadmap open question tells T20 to verify only on an explicit click.
5. [should-fix, noted] `0002` changed in place, so a local database at the old `0002` needs `uv run alembic downgrade 0001 && uv run alembic upgrade head` (it deletes local users); `mieru_test` was rebuilt the same way.
6. [nit, fixed] `delete_unused_email_tokens`'s docstring.
7. [nit, documented] used links keep a hash copy until T25 (`data-model.md` item 11).
pytest 733 passed.

**Verifier, 2026-12-04 (after Виправ 6-8): DONE.** 1-10 pass (exit 0) · 11 human: confirmed in run 2 · pytest 733 passed · e2e 1 passed · wheel holds `common_passwords.txt` · A1 stays false · Scope clean · Test integrity clean.

**Done, amended 2026-12-04:** Виправ 6-8 went into the T16 commit before the push; final verdict DONE. Open: production registration answers 500 until T27 (decision 60); T20's verify page must post only on a click (roadmap).

**Security follow-up, 2026-12-04:** the developer asked for a per-email registration limit, since the per-IP one alone let many addresses flood an inbox with links. Three tests in `test_limits.py` came first and failed (a 4th email went out, `register_rate_limited` had no `scope`, no `rl:register-email` key); the IP-probe test now also expects the new key. Past 3 registrations of one email in an hour, `register` answers `202` and does nothing (decision 62). pytest 736 passed, e2e 1 passed, ruff and mypy clean.
