---
id: T16
title: Auth
mode: human
status: build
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
  - Tests: new `tests/unit/core/test_{security,email,ratelimit}.py`, `tests/unit/api/test_origin.py`, `tests/integration/api/conftest.py`, `tests/integration/api/test_{auth,limits}.py`, `tests/integration/test_tenant_isolation.py`; changed `tests/factories.py`, `tests/integration/db/test_migrations.py`, new tests only in `tests/unit/core/test_config.py`
  - Docs: `docs/architecture/{api,data-model,decisions,deployment}.md`, `docs/conventions.md` (sections 1, 3, 5, 7.3), `ops/README.md`, `CLAUDE.md` (the IP rule, below)

## Interfaces
- **Tables** (`0002`, constraint names by convention; `created_at` set by the app):
  - `users(id uuid pk default gen_random_uuid(), email text unique, password_hash text, email_verified_at timestamptz null, created_at)`
  - `memberships(user_id fk cascade, organization_id fk cascade, role text check in ('owner','member'), created_at)`, with the pk `(user_id, organization_id)` and an index on `organization_id`
  - `auth_sessions(id uuid pk, user_id fk cascade indexed, token_hash text unique, expires_at, created_at)`
  - `email_tokens(id uuid pk, user_id fk cascade indexed, token_hash text unique, purpose text check in ('verify_email'), expires_at, used_at null, created_at)`
- **`mieru.core.security`** (sync, pure):
  - `new_token() -> str` is `secrets.token_urlsafe(32)`;
  - `hash_token(token) -> str` is the SHA-256 hex;
  - `hash_password(password) -> str` uses argon2id with `time_cost=2`, `memory_cost=19456` (19 MiB) and `parallelism=1` (OWASP's minimum);
  - `verify_password(password_hash, password) -> bool` is False on a mismatch or a malformed hash;
  - `needs_rehash(password_hash) -> bool`;
  - `is_common_password(password) -> bool`, case-insensitive, over `common_passwords.txt`: the 10+ character entries of SecLists' NCSC 100k list (MIT), with a first `#` line naming the source and commit.
- **`mieru.core.email`:** `Email(to, subject, text)` (a dataclass); `Mailer` (a Protocol, `async send(email)`); `OutboxMailer(directory)` writes one RFC 5322 `.eml` per email (stdlib `EmailMessage`) through `asyncio.to_thread` and logs `email_written` (`kind`). It never logs the address.
- **`mieru.core.ratelimit.hit(redis, key, *, window_s) -> int`:** `INCR` and `EXPIRE NX` in one pipeline; returns the count.
- **Settings:** `email_outbox_dir: Path = Path(".outbox")` (`EMAIL_OUTBOX_DIR`). `RESEND_API_KEY` is still unused.
- **Errors:** `BadOrigin` (`bad_origin`, 403) and `InvalidToken` (`invalid_token`, 400) in `mieru.core.errors`.
- **`mieru.services.auth`:**
  - `register(session, redis, mailer, *, email, password, client_key, app_base_url) -> None`
  - `verify_email(session, token) -> None`
  - `login(session, redis, *, email, password, client_key, ttl_days) -> str` (returns the token)
  - `logout(session, redis, token) -> None`
  - `authenticate(session, redis, token) -> CurrentSession(user_id, token_hash)`
  - `get_me(session, user_id) -> Me`

  Each service commits its own work. Argon2 runs through `asyncio.to_thread` behind an `asyncio.Semaphore(4)`, so at most 76 MiB is hashing at once in the 384 MiB api container.
- **Rules:**
  - Emails are stripped and lowercased.
  - A password is 10 to 1,024 characters and not common (`validation_failed`, `details.reason`: `too_short` or `too_common`).
  - Register creates the user, a personal organization (named after the email's local part) and an `owner` membership in one transaction, commits, then sends the link `{APP_BASE_URL}/verify-email?token=<token>` (24 h, single use).
  - An existing verified email gets a "you already have an account" email. An existing unverified one gets a new link. The response is the same either way.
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
  - `rl:register:{client_key}:{hour}`: 5.
- **Logs:**
  - lines: `user_registered`, `email_verified`, `login_succeeded`, `login_failed`, `login_rate_limited` (`scope`: `ip` or `email`), `logged_out`;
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
- `tests/unit/core/test_security.py` (2), `test_email.py` (the `.eml` in `tmp_path`), `test_ratelimit.py`, plus `test_config.py` (the outbox default)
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

## Review
