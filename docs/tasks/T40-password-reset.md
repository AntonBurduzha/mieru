---
id: T40
title: Password reset
status: build          # spec | build | test | done
features: [A7]
depends: [T39]
branch: t40-password-reset
tier: critical
---

# T40 Password reset

## Goal
A user who forgot their password gets back in alone: "Forgot password?" on the login page emails a one-hour, single-use link, and the page it opens sets a new password and ends every session of the account.

## Context pack
- **Docs:** `docs/architecture/api.md` "Auth endpoints" (the answers, "Why the register rules", Email, Logs); `docs/architecture/data-model.md` "Conventions for every table", "Users and authentication", "Outbox emails", "Redis keys"; `docs/architecture/deployment.md`, the "Migrations are expand-only" line; `docs/conventions.md` "Authentication and sessions", "Tests written by agents"; `docs/reference/backend-names.md` "Core", "Auth", "Worker", "Postgres"; `docs/reference/backend-tests.md` "API"; `docs/frontend.md` "Routes", "Auth flow", "Code layout", "Pieces" (Forms), "Testing".
- **Code to follow:**
  - `apps/backend/src/mieru/services/auth.py`: `register` (limits, then the row, the link and the email in one commit), `_limited`, `_new_link`, `verify_email` (conditional UPDATE, `used_at`, flush, delete the unused links, delete the sessions, commit, `_forget_sessions`).
  - `apps/backend/src/mieru/repositories/users.py` `verify_user`: the conditional `UPDATE ... RETURNING` that `reset_user_password` copies.
  - `apps/backend/src/mieru/services/emails.py` `deliver_one`: the expiry check this task moves onto the row.
  - `apps/backend/migrations/versions/0003_outbox_emails.py`: names through `op.f`. `apps/backend/src/mieru/templates/email/verify_email.{html,txt}`.
  - `apps/backend/tests/integration/api/{conftest,test_auth,test_limits}.py`: `outbox`, `register_verified`, `log_in`, `fresh_ip`, the log-leak test.
  - Web: `apps/web/src/pages/register/ui/RegisterForm.tsx` (form, "Check your inbox"), `src/pages/verify-email/` (token page, mutation that clears the cache), `src/app/routes/verify-email.tsx`, `src/app/router.tsx` `PUBLIC_PATHS`, `src/features/resend-verification/ui/ResendVerificationButton.tsx` (its own 429 wording), `e2e/auth.spec.ts`, `e2e/outbox.ts`.
- **Rules for this task:**
  - Asking for a link answers the same `202` for a known, an unknown and an over-the-address-limit email; only the per-IP limit answers `429`. Nothing in the answer, the page or its wording says whether an account exists.
  - The api never sends: the token row and the `outbox_emails` row go in one commit; the worker delivers.
  - Only the token's SHA-256 is stored. A reset token's `password_hash` is the account's hash when the link was asked for, and the reset is one `UPDATE users ... WHERE id = :id AND password_hash = :that_hash`. So a link works once, of two opened at once only the first counts, and any password change kills the older links. No other lock.
  - The user row is written before the token rows, as `verify_email` does, so the two can't deadlock.
  - argon2 runs only after the token is found usable, through `_argon2`.
  - A refused password (`too_short`, `too_common`) is answered before the limit and the token: it uses up neither.
  - Every session of the user ends: rows in the commit, `auth:` cache keys after it. A reset opens no session.
  - Never log an address, a password, a token or an IP; ids, scopes and reasons only.
  - The migration only expands: the old api (no `expires_at` in its INSERT) and the old worker keep working on the new schema.
  - The page posts the token only on submit, never on load, and the token goes nowhere but that request.
  - Time from `mieru.core.clock`; `AppError` subclasses; schemas in `zod/mini`.

## Scope
- **In:** both endpoints with their limits; migration 0004 (the new purpose, `outbox_emails.expires_at`); the reset email; "Forgot password?" on login, `/forgot-password`, `/reset-password`; the story A7 and the docs.
- **Out:** changing the password while logged in (after the MVP); a "your password was changed" email (not planned: only a reader of the inbox can reset); the cleanup job for old tokens and emails (not planned yet); logging in straight from the link.
- **Files allowed to change:**
  - Backend: `apps/backend/migrations/versions/0004_password_reset.py` (new), `apps/backend/src/mieru/models/email_token.py`, `apps/backend/src/mieru/models/outbox_email.py`, `apps/backend/src/mieru/repositories/users.py`, `apps/backend/src/mieru/repositories/email_tokens.py`, `apps/backend/src/mieru/repositories/outbox_emails.py`, `apps/backend/src/mieru/services/auth.py`, `apps/backend/src/mieru/services/emails.py`, `apps/backend/src/mieru/schemas/auth.py`, `apps/backend/src/mieru/api/routes/auth.py`, `apps/backend/src/mieru/templates/email/reset_password.html`, `apps/backend/src/mieru/templates/email/reset_password.txt` (new)
  - Backend tests: `apps/backend/tests/integration/api/test_password_reset.py` (new), `apps/backend/tests/integration/api/conftest.py`, `apps/backend/tests/integration/db/test_migrations.py`, `apps/backend/tests/integration/services/test_emails.py`, `apps/backend/tests/unit/core/test_email_templates.py`, `apps/backend/tests/factories.py`
  - Web: `apps/web/src/pages/forgot-password/**`, `apps/web/src/pages/reset-password/**` (new), `apps/web/src/app/routes/forgot-password.tsx`, `apps/web/src/app/routes/reset-password.tsx` (new), `apps/web/src/app/routes/login.tsx`, `apps/web/src/app/router.tsx`, `apps/web/src/app/routeTree.gen.ts` (generated), `apps/web/src/pages/login/ui/LoginForm.tsx`, `apps/web/src/pages/login/ui/LoginForm.test.tsx`, `apps/web/src/pages/register/ui/RegisterForm.tsx`, `apps/web/src/shared/lib/newPassword.ts` (new), `apps/web/src/shared/api/schema.d.ts` (generated), `apps/web/src/test/handlers.ts`, `apps/web/e2e/outbox.ts`, `apps/web/e2e/password-reset.spec.ts` (new)
  - Docs: `docs/product.md`, `docs/architecture/README.md`, `docs/architecture/api.md`, `docs/architecture/data-model.md`, `docs/architecture/privacy.md`, `docs/conventions.md`, `docs/frontend.md`, `docs/reference/backend-names.md`, `docs/reference/backend-tests.md`, `docs/reference/layout.md`, `ops/docs/email.md`; this spec, `docs/roadmap.md`, `docs/features.json`

## Interfaces
- `POST /api/v1/auth/forgot-password {email}` (`ForgotPasswordRequest`, the email as in `RegisterRequest`): `202 {"status": "check_inbox"}`; `429 rate_limited` from the 6th request in an hour from one IP; `422 validation_failed` for a malformed email.
- `POST /api/v1/auth/reset-password {token, password}` (`ResetPasswordRequest`): `200 {"status": "password_reset"}` (new in `StatusResponse`), no cookie; `422 validation_failed` with `details.reason` as in registration; `429 rate_limited` from the 6th attempt with an acceptable password in an hour from one IP; `400 invalid_token` for an unknown, used, expired or superseded link, or another purpose's token.
- `mieru.services.auth`: `RESET_PASSWORD = "reset_password"`, `RESET_LINK_TTL = timedelta(hours=1)`, `RESET_PER_IP_PER_HOUR = 5`, `RESET_PER_EMAIL_PER_HOUR = 3`; `request_password_reset(session, redis, *, email, client_key, app_base_url) -> None`; `reset_password(session, redis, *, token, password, client_key) -> None`. The link: `{APP_BASE_URL}/reset-password?token=<token>`.
- `mieru.repositories.users.reset_user_password(session, user_id, *, old_hash, new_hash, at) -> bool`: sets `password_hash = new_hash` and `email_verified_at = coalesce(email_verified_at, at)` where the id and `old_hash` match; whether it did.
- After a reset's commit: `_forget_sessions`, and the address's `rl:login-email` counter of the current hour is deleted, so 10 wrong guesses before the reset don't refuse the new password.
- Redis: `rl:reset:{client_key}:{hour}`, `rl:reset-email:{short_hash(email)}:{hour}`, `rl:reset-confirm:{client_key}:{hour}`, 1 h each. Separate from registration's keys, so sign-ups for an address never block its reset.
- Logs: `password_reset_requested` (`user_id`), `password_reset_ignored` (`reason="unknown_email"`), `reset_rate_limited` (`scope`: `ip`, `email` or `confirm`), `password_reset` (`user_id`).
- Migration `0004`: `ck_email_tokens_purpose` becomes `purpose IN ('verify_email', 'reset_password')`; `outbox_emails.expires_at` (timestamptz, NOT NULL, server default `now() + interval '24 hours'`), existing rows set to `created_at + interval '24 hours'`. Downgrade: drop the column, delete the `reset_password` tokens, restore the CHECK.
- `insert_outbox_email(session, user_id, email, now, *, expires_at)`: the link's expiry for both link emails, `now + VERIFY_LINK_TTL` for `already_registered`. `deliver_one` fails a row as `expired` when `now >= row.expires_at`, and `services.emails` no longer imports `VERIFY_LINK_TTL`.
- Email `reset_password` (`link`), subject "Reset your Mieru password": open the link within 1 hour to choose a new password; "If you didn't ask for this, ignore this email: your password stays as it is."
- Web: `/forgot-password` ("Reset your password": the email field, "Send the link", then "Check your inbox" with "If <email> has an account, we sent it a link. It works for 1 hour.", and a link back to login); `/reset-password?token=` ("Choose a new password": one "New password" field, `autocomplete="new-password"`, "Save the password"). Success clears the query cache and goes to `/login?reset=1`, which says "Your password is changed. Sign in with the new one." No token: "This link is incomplete", with a link to `/forgot-password`; `invalid_token`: "This link is invalid or has expired." with the same link. A 429 says "Too many attempts, try again later".
- `LoginForm` takes `notice?: 'verified' | 'reset'` in place of `verified`; "Forgot password?" sits under the "Sign in" button, so Tab from the password still reaches the button first.
- `shared/lib/newPassword.ts`: `newPasswordSchema` (10 to 1,024 characters) and `PASSWORD_REASONS`, moved out of `RegisterForm`, now that a second page needs them.
- `e2e/outbox.ts`: `resetLink(email)` beside `verifyLink(email)`: the newest email to the address that holds that kind of link, waiting up to 10 s. `verifyLink` keeps its signature.
- `features.json` A7: "A forgotten password is reset by an emailed link that works once, for an hour; the reset ends every session", `scope` `mvp`, `task` `T40`, `check` `uv run --directory apps/backend pytest tests/integration/api/test_password_reset.py && pnpm --dir apps/web test:e2e --grep "password reset"`, `passes` `false`. `product.md`: story A7 and "In".

## Acceptance criteria
1. `forgot-password` for a known email answers `202` and commits one `reset_password` token (its SHA-256, the account's current hash, 1 h) and one `outbox_emails` row with the same expiry; an unknown email gets the same status and body, and stores nothing (auto: `uv run --directory apps/backend pytest tests/integration/api/test_password_reset.py -k request`)
2. The 6th request in an hour from one IP answers `429`; the 4th for one address from other IPs answers `202` and stores nothing, for an unknown address too; registrations don't count toward it (auto: `uv run --directory apps/backend pytest tests/integration/api/test_password_reset.py -k limit`)
3. Migration 0004 upgrades and downgrades with a reset token present; existing outbox rows get `created_at` + 24 h; an INSERT without `expires_at` still works; an unknown purpose is refused (auto: `uv run --directory apps/backend pytest tests/integration/db/test_migrations.py`)
4. The worker fails a row at its `expires_at` as `expired`, unsent, and sends it a second before; a verify email still expires at 24 h (auto: `uv run --directory apps/backend pytest tests/integration/services/test_emails.py`)
5. The link sets the new password: the old one stops working, the new one logs in, every earlier session gets `401` at once even when cached, and no cookie is set (auto: `uv run --directory apps/backend pytest tests/integration/api/test_password_reset.py -k confirm`)
6. A link used, an hour old, unknown, older than another password change, or of the verify kind answers `400 invalid_token` and changes nothing; of two links to one account only the first opened counts; a refused password answers `422` and the link still works (auto: `uv run --directory apps/backend pytest tests/integration/api/test_password_reset.py -k link`)
7. Resetting an unverified account verifies it, and a verify link sent before opens nothing (auto: `uv run --directory apps/backend pytest tests/integration/api/test_password_reset.py -k unverified`)
8. After 10 wrong logins for the address, a reset lets the new password in within the same hour; the 6th reset attempt in an hour from one IP answers `429` (auto: same command as 2)
9. No log line of the whole flow holds the address, a password, the token or the IP, and no Redis key holds the address or the IP (auto: `uv run --directory apps/backend pytest tests/integration/api/test_password_reset.py -k hold_no`)
10. The two pages and the login notice behave as in Interfaces; nothing is posted before the submit; each error shows in its place (auto: `pnpm --dir apps/web exec vitest run src/pages/forgot-password src/pages/reset-password src/pages/login src/pages/register`)
11. On the real stack, in both themes and at 320 px, with no axe violation: "Forgot password?", the emailed link, a new password, the notice, a login with it; another logged-in browser is sent to `/login` (auto: `pnpm --dir apps/web test:e2e --grep "password reset"`)
12. The reset email reads well in a real mail client and its link opens the form (human: `ops/docs/email.md` "Check it" > "Locally", with the stub or a real key: ask for a reset, open the email, set a password)

## Slices
1. **Ask for the link:** migration 0004, both models, `expires_at` through the outbox, `request_password_reset`, its endpoint and template, `schema.d.ts`. Criteria 1-4. Docs: `data-model.md`, `api.md`, `backend-names.md`, `ops/docs/email.md` (two kinds of link, `expired`), `product.md` and `architecture/README.md` (A7), `features.json`. About 400 lines.
2. **Set the password:** `reset_user_password`, `reset_password`, its endpoint, the counters, `schema.d.ts`. Criteria 5-9. Docs: `api.md`, `data-model.md` (Redis keys), `privacy.md` (the limiters an IP feeds), `conventions.md` "Authentication and sessions" (the limits and "Lifetime" lose "after the MVP" for the reset), `backend-names.md`, `backend-tests.md`. About 380 lines.
3. **The pages:** `newPassword.ts`, the two pages and routes, the login link and notice, the journey. Criteria 10-12. Docs: `frontend.md` ("Routes", "Auth flow", "Code layout", the journeys table, the measured sizes), `layout.md`. About 400 lines.

## Tests to write
- **Slice 1:** `test_password_reset.py::test_request_*` (known, unknown, the address stripped and lowercased, a malformed one, the stored hash and expiry, one commit), `::test_limit_request_*` (per IP, per address, unknown address, registrations apart); `test_migrations.py` for 0004; `services/test_emails.py::test_deliver_one_*` for a one-hour row; `test_email_templates.py` for `reset_password` (wording, button and plain link, inline styles, escaping).
- **Slice 2:** `test_password_reset.py::test_confirm_*`, `::test_link_*` (one per case of criterion 6), `::test_unverified_*`, `::test_limit_confirm_*`, `::test_limit_login_counter_*`, `::test_logs_hold_no_*`, `::test_redis_keys_hold_no_*`.
- **Slice 3:** `ForgotPasswordForm.test.tsx`, `ResetPasswordForm.test.tsx` (no post on load, no token, `invalid_token`, `too_common` under the field, 429, the cache cleared), `LoginForm.test.tsx` (the link, the `reset=1` notice), `e2e/password-reset.spec.ts`. `RegisterForm.test.tsx` passes unchanged.
- **Existing tests that describe the old schema.** `test-writer` changes exactly these, and no assertion gets weaker:
  - `test_migrations.py` `TABLES`: `outbox_emails` gains `expires_at`.
  - `test_0003_downgrades_to_0002_and_upgrades_again`: its first upgrade goes to `0003`, not `head`, since head is now 0004.
  - `test_the_database_refuses_a_bad_role_and_a_bad_purpose`: its unknown purpose is `reset_password`, now a valid one; it becomes `change_email`.
  - `factories.make_outbox_email`: passes `expires_at`, 24 h after `now` unless given, so the 24 h expiry tests stay as they are.

## Proof of done
- `scripts/check.sh all --full` passes (the pipeline test, the journeys, the size budgets: `/login` was 143.7 of 150 KB at T38).

## Notes
Decisions (2026-12-26, the developer): a one-hour link with the expiry on the outbox row; a reset verifies an unverified account; no "password changed" email.

- **Written during T41's build, approved after its merge** (2026-12-26, `main` at `e657081`). T41 changed `docs/frontend.md` and `apps/web/src/test/handlers.ts`: find sections by heading, don't trust line numbers. `frontend.md` "Last measured" still gives `/login` 143.7 KB (T38); T41 didn't measure it, so slice 3 measures `/login` before and after its change, with 6.3 KB of headroom under the 150 KB budget.
- **Why `expires_at`:** a delivery retries for about 2 h, and `deliver_one` failed rows only at 24 h, so a one-hour link could arrive dead. The server default is for the old api, which inserts without the column while a deploy rolls; the new code always passes it.
- **Why a reset verifies:** the link proves the inbox as a verify link does. Without it, a later click on an old verify link would put back that registration's password.
- **A login's rehash** (only after the argon2 parameters change) changes the stored hash, so a link asked for before it answers `invalid_token`. Accepted: the user has just logged in.
- **Races with login:** login holds the user row `FOR SHARE` until its commit, so a reset waits for it and then deletes the session it opened; a login that comes second reads the new hash.
- **Timing:** a known address costs two INSERTs more than an unknown one. Accepted, as in registration: 3 tries an hour per address and 5 per IP leave nothing to average.
- **Tests:** `Outbox.deliver` in `conftest.py` sends each row at the moment it fell due, so a one-hour row queued inside time travel isn't expired; `link_tokens` finds only `/verify-email` links, so add a helper for reset links beside it. `test_tenant_isolation.py` already treats `/api/v1/auth/` as public. The journey sends a random `X-Real-IP`, as `auth.spec.ts` does, to stay under the per-IP limits.
- **Web:** `formMessage` says "Try again in a minute" on a 429, wrong for an hourly limit, hence the pages' own wording. `faro-start.ts` already strips query strings, so the token never reaches Faro.

## Review
