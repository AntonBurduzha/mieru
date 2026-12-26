"""Register, verify-email, login, /me and logout through the api app (feature A1, the API half).

The app runs on the test's session (rolled back at the end), Redis 15 and an in-memory outbox.
"""

import re
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from typing import Any

import httpx
import pytest
import time_machine
from argon2 import PasswordHasher
from fastapi import FastAPI
from redis.asyncio import Redis
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession
from structlog.testing import capture_logs
from tests.factories import make_user
from tests.integration.api.conftest import (
  DEFAULT_IP,
  LOGIN,
  LOGOUT,
  ME,
  PASSWORD,
  REGISTER,
  VERIFY,
  RegisterVerified,
  auth_settings_for,
  build_auth_app,
  cookie,
  delivered,
  error,
  error_code,
  fresh_email,
  fresh_ip,
  link_tokens,
  log_in,
  session_cookie,
)
from tests.integration.conftest import serve

from mieru.core.config import Settings
from mieru.core.email import Email
from mieru.core.security import verify_password
from mieru.models import AuthSession, User
from mieru.repositories.auth_sessions import get_live_auth_session
from mieru.repositories.users import get_user_by_email
from mieru.services import auth

pytestmark = pytest.mark.integration

NOW = datetime(2026, 11, 20, 12, 0, tzinfo=UTC)
WRONG_PASSWORD = "wrong-password-but-long"  # noqa: S105 (a test password)
OWNERS_PASSWORD = "the-owners-own-password-7"  # noqa: S105 (a test password)
TOKEN_RE = re.compile(r"[A-Za-z0-9_-]{43}")  # secrets.token_urlsafe(32)
UNAUTHORIZED = {
  "error": {"code": "unauthorized", "message": "Invalid email or password", "details": None}
}
RESEND = "/api/v1/auth/resend-verification"

Outbox = Callable[[], Awaitable[list[Email]]]


def digest(value: str) -> str:
  return sha256(value.encode()).hexdigest()


async def register(
  client: httpx.AsyncClient, email: str, password: str = PASSWORD, *, ip: str = DEFAULT_IP
) -> httpx.Response:
  return await client.post(
    REGISTER, json={"email": email, "password": password}, headers={"X-Real-IP": ip}
  )


async def users_with_email(session: AsyncSession, email: str) -> int:
  count = await session.scalar(
    text("SELECT count(*) FROM users WHERE email = :email"), {"email": email}
  )
  return int(count or 0)


async def password_hash_of(session: AsyncSession, email: str) -> str:
  stored = await session.scalar(
    text("SELECT password_hash FROM users WHERE email = :email"), {"email": email}
  )
  assert isinstance(stored, str), f"no user {email}"
  return stored


async def login_status(client: httpx.AsyncClient, email: str, password: str) -> int:
  response = await client.post(
    LOGIN, json={"email": email, "password": password}, headers={"X-Real-IP": fresh_ip()}
  )
  client.cookies.clear()
  return response.status_code


def only_token(message: Email, settings: Settings) -> str:
  tokens = link_tokens(message, settings)
  assert len(tokens) == 1, f"expected one verification link, got {tokens}"
  return tokens[0]


# Register


async def test_register_creates_a_user_an_organization_an_owner_membership_and_sends_a_link(
  auth_client: httpx.AsyncClient, auth_settings: Settings, outbox: Outbox, db_session: AsyncSession
) -> None:
  response = await register(auth_client, "ana@example.com")

  assert response.status_code == 202
  assert response.json() == {"status": "check_inbox"}
  rows = await db_session.execute(
    text(
      "SELECT u.email, u.email_verified_at, m.role, o.name FROM users u"
      " JOIN memberships m ON m.user_id = u.id"
      " JOIN organizations o ON o.id = m.organization_id"
      " WHERE u.email = 'ana@example.com'"
    )
  )
  # The personal organization is named after the email's local part
  assert [tuple(row) for row in rows] == [("ana@example.com", None, "owner", "ana")]
  [message] = await outbox()
  assert message.to == "ana@example.com"
  assert message.subject
  assert TOKEN_RE.fullmatch(only_token(message, auth_settings))


async def test_register_stores_only_the_links_sha256_for_24_hours(
  auth_client: httpx.AsyncClient, auth_settings: Settings, outbox: Outbox, db_session: AsyncSession
) -> None:
  with time_machine.travel(NOW, tick=False):
    response = await register(auth_client, "hashed-link@example.com")
  assert response.status_code == 202
  token = only_token((await outbox())[0], auth_settings)

  rows = await db_session.execute(
    text(
      "SELECT t.token_hash, t.purpose, t.expires_at, t.used_at, t::text AS everything"
      " FROM email_tokens t JOIN users u ON u.id = t.user_id"
      " WHERE u.email = 'hashed-link@example.com'"
    )
  )
  [(token_hash, purpose, expires_at, used_at, everything)] = rows.all()
  assert token_hash == digest(token)
  assert purpose == "verify_email"
  assert expires_at == NOW + timedelta(hours=24)
  assert used_at is None
  assert token not in everything


async def test_register_with_a_verified_email_sends_already_have_an_account_and_no_new_user(
  auth_client: httpx.AsyncClient,
  auth_settings: Settings,
  outbox: Outbox,
  db_session: AsyncSession,
  register_verified: RegisterVerified,
) -> None:
  account = await register_verified()
  hash_before = await password_hash_of(db_session, account.email)
  sent_before = len(await outbox())

  response = await register(auth_client, account.email, "another-long-password-9")

  assert response.status_code == 202
  assert response.json() == {"status": "check_inbox"}
  assert await users_with_email(db_session, account.email) == 1
  # The account keeps its password: a stranger can't take it over by registering again
  assert await password_hash_of(db_session, account.email) == hash_before
  [message] = (await outbox())[sent_before:]
  assert message.to == account.email
  assert "already have an account" in message.text.lower()
  assert link_tokens(message, auth_settings) == []


async def test_register_with_an_unverified_email_sends_a_new_link_and_no_new_user(
  auth_client: httpx.AsyncClient, auth_settings: Settings, outbox: Outbox, db_session: AsyncSession
) -> None:
  first = await register(auth_client, "twice@example.com")
  again = await register(auth_client, "twice@example.com", "another-long-password-9")

  assert (first.status_code, first.json()) == (again.status_code, again.json())
  assert await users_with_email(db_session, "twice@example.com") == 1
  first_email, second_email = await outbox()
  assert second_email.to == "twice@example.com"
  first_token = only_token(first_email, auth_settings)
  second_token = only_token(second_email, auth_settings)
  assert second_token != first_token
  verified = await auth_client.post(VERIFY, json={"token": second_token})
  assert verified.status_code == 200


async def test_register_again_while_unverified_leaves_the_account_and_the_owners_link_wins(
  auth_client: httpx.AsyncClient, auth_settings: Settings, outbox: Outbox
) -> None:
  # Someone registers an address that isn't theirs first, and logs in: unverified users can
  await register(auth_client, "taken-early@example.com", PASSWORD, ip=fresh_ip())
  early = await log_in(auth_client, "taken-early@example.com", PASSWORD, ip=fresh_ip())
  # Cached now, so only deleting auth:{hash} too ends it at once
  assert (await auth_client.get(ME, headers=cookie(early))).status_code == 200

  # The owner of the address registers with their own password and opens their own link
  await register(auth_client, "taken-early@example.com", OWNERS_PASSWORD, ip=fresh_ip())
  # A registration alone changes nothing: only opening a link does
  assert (await auth_client.get(ME, headers=cookie(early))).status_code == 200
  strangers_link, owners_link = [only_token(m, auth_settings) for m in await outbox()]
  opened = await auth_client.post(VERIFY, json={"token": owners_link})

  assert opened.status_code == 200
  assert (await auth_client.get(ME, headers=cookie(early))).status_code == 401
  stale = await auth_client.post(VERIFY, json={"token": strangers_link})
  assert (stale.status_code, stale.json()["error"]["code"]) == (400, "invalid_token")
  assert await login_status(auth_client, "taken-early@example.com", PASSWORD) == 401
  assert await login_status(auth_client, "taken-early@example.com", OWNERS_PASSWORD) == 200


async def test_a_later_registration_cant_replace_the_password_of_the_owners_earlier_link(
  auth_client: httpx.AsyncClient, auth_settings: Settings, outbox: Outbox, db_session: AsyncSession
) -> None:
  # The owner registers first; someone registers the address again before the owner's click
  await register(auth_client, "taken-late@example.com", OWNERS_PASSWORD, ip=fresh_ip())
  owners_hash = await password_hash_of(db_session, "taken-late@example.com")
  await register(auth_client, "taken-late@example.com", PASSWORD, ip=fresh_ip())

  # Before any click the account is as the first registration left it
  assert await password_hash_of(db_session, "taken-late@example.com") == owners_hash
  assert await login_status(auth_client, "taken-late@example.com", PASSWORD) == 401
  assert await login_status(auth_client, "taken-late@example.com", OWNERS_PASSWORD) == 200
  owners_message, strangers_message = await outbox()
  # The link's email warns whoever didn't sign up not to open it
  assert "didn't just sign up" in strangers_message.text
  owners_link = only_token(owners_message, auth_settings)
  strangers_link = only_token(strangers_message, auth_settings)

  opened = await auth_client.post(VERIFY, json={"token": owners_link})

  assert opened.status_code == 200
  stale = await auth_client.post(VERIFY, json={"token": strangers_link})
  assert (stale.status_code, stale.json()["error"]["code"]) == (400, "invalid_token")
  assert await login_status(auth_client, "taken-late@example.com", PASSWORD) == 401
  assert await login_status(auth_client, "taken-late@example.com", OWNERS_PASSWORD) == 200


async def test_a_link_sent_while_the_email_was_being_verified_changes_nothing(
  auth_client: httpx.AsyncClient,
  auth_settings: Settings,
  db_session: AsyncSession,
  outbox: Outbox,
  monkeypatch: pytest.MonkeyPatch,
) -> None:
  # The owner's click lands between register's read of the user and its new link
  await register(auth_client, "clicked@example.com", OWNERS_PASSWORD, ip=fresh_ip())
  owners_hash = await password_hash_of(db_session, "clicked@example.com")

  async def read_then_verified(session: AsyncSession, email: str) -> User | None:
    user = await get_user_by_email(session, email)
    # A plain UPDATE, as another request would commit it: the object read above stays stale
    await session.execute(
      text("UPDATE users SET email_verified_at = now() WHERE email = :email"), {"email": email}
    )
    return user

  monkeypatch.setattr(auth, "get_user_by_email", read_then_verified)
  await register(auth_client, "clicked@example.com", PASSWORD, ip=fresh_ip())
  strangers_link = only_token((await outbox())[-1], auth_settings)

  stale = await auth_client.post(VERIFY, json={"token": strangers_link})

  assert (stale.status_code, stale.json()["error"]["code"]) == (400, "invalid_token")
  assert await password_hash_of(db_session, "clicked@example.com") == owners_hash


async def test_a_logout_committed_while_a_lookup_caches_the_session_still_ends_it(
  auth_client: httpx.AsyncClient,
  db_session: AsyncSession,
  redis_db: Redis,
  monkeypatch: pytest.MonkeyPatch,
) -> None:
  user = await make_user(db_session, password=PASSWORD)
  token = await log_in(auth_client, user.email, PASSWORD)
  real_get_live_auth_session = get_live_auth_session
  raced: list[bool] = []

  async def read_then_logged_out(
    session: AsyncSession, token_hash: str, now: datetime
  ) -> AuthSession | None:
    found = await real_get_live_auth_session(session, token_hash, now)
    if not raced:
      # A logout commits right after this read, before the lookup writes auth:{hash}
      raced.append(True)
      await session.execute(
        text("DELETE FROM auth_sessions WHERE token_hash = :token_hash"),
        {"token_hash": token_hash},
      )
    return found

  monkeypatch.setattr(auth, "get_live_auth_session", read_then_logged_out)

  response = await auth_client.get(ME, headers=cookie(token))

  assert response.status_code == 401
  assert await redis_db.exists(f"auth:{digest(token)}") == 0


async def test_verify_email_ends_the_sessions_opened_before_it(
  auth_client: httpx.AsyncClient, auth_settings: Settings, outbox: Outbox
) -> None:
  await register(auth_client, "verify-ends@example.com", ip=fresh_ip())
  before = await log_in(auth_client, "verify-ends@example.com", PASSWORD, ip=fresh_ip())
  assert (await auth_client.get(ME, headers=cookie(before))).status_code == 200

  verified = await auth_client.post(
    VERIFY, json={"token": only_token((await outbox())[0], auth_settings)}
  )

  assert verified.status_code == 200
  assert (await auth_client.get(ME, headers=cookie(before))).status_code == 401
  after = await log_in(auth_client, "verify-ends@example.com", PASSWORD, ip=fresh_ip())
  me = await auth_client.get(ME, headers=cookie(after))
  assert (me.status_code, me.json()["email_verified"]) == (200, True)


@pytest.mark.parametrize(
  ("payload", "reason"),
  [
    ({"email": "ana@example.com", "password": "nine-char"}, "too_short"),
    ({"email": "ana@example.com", "password": "1234567890"}, "too_common"),
    # The common-password check ignores case
    ({"email": "ana@example.com", "password": "QwertyUiop"}, "too_common"),
    ({"email": "ana@example.com", "password": "x" * 1025}, None),
    ({"email": "not-an-email", "password": PASSWORD}, None),
    ({"email": "ana@example.com"}, None),
    ({"password": PASSWORD}, None),
  ],
  ids=[
    "9 characters",
    "common",
    "common in another case",
    "1025 characters",
    "not an email",
    "no password",
    "no email",
  ],
)
async def test_register_refuses_short_common_and_invalid_input(
  payload: dict[str, str],
  reason: str | None,
  auth_client: httpx.AsyncClient,
  outbox: Outbox,
  db_session: AsyncSession,
) -> None:
  response = await auth_client.post(REGISTER, json=payload)

  assert response.status_code == 422
  error = response.json()["error"]
  assert error["code"] == "validation_failed"
  if reason is not None:
    assert error["details"]["reason"] == reason
  assert await users_with_email(db_session, "ana@example.com") == 0
  assert await outbox() == []


@pytest.mark.parametrize(
  "password", ["tulip-moss", ("tulip-moss-" * 94)[:1024]], ids=["10 characters", "1024 characters"]
)
async def test_register_accepts_a_password_of_10_to_1024_characters(
  password: str, auth_client: httpx.AsyncClient, outbox: Outbox
) -> None:
  response = await register(auth_client, "bounds@example.com", password)

  assert response.status_code == 202
  assert len(await outbox()) == 1


async def test_register_and_login_strip_and_lowercase_the_email(
  auth_client: httpx.AsyncClient, auth_settings: Settings, outbox: Outbox, db_session: AsyncSession
) -> None:
  response = await register(auth_client, "  Ana.Smith@Example.COM ")

  assert response.status_code == 202
  assert await users_with_email(db_session, "ana.smith@example.com") == 1
  [message] = await outbox()
  assert message.to == "ana.smith@example.com"
  verified = await auth_client.post(VERIFY, json={"token": only_token(message, auth_settings)})
  assert verified.status_code == 200
  token = await log_in(auth_client, " ANA.SMITH@example.com", PASSWORD)
  me = await auth_client.get(ME, headers=cookie(token))
  assert me.json()["email"] == "ana.smith@example.com"
  assert [org["name"] for org in me.json()["organizations"]] == ["ana.smith"]


# Register queues its email in the outbox, in the commit of the account and the link


async def committed_outbox_rows(session: AsyncSession, email: str) -> list[tuple[Any, ...]]:
  """The user's outbox rows that a commit kept: what the request left uncommitted is undone."""
  # With the test's session, a commit releases a SAVEPOINT and a rollback undoes the work since
  await session.rollback()
  rows = await session.execute(
    text(
      "SELECT o.status, o.to_email, o.subject, o.body FROM outbox_emails o"
      " JOIN users u ON u.id = o.user_id WHERE u.email = :email"
    ),
    {"email": email},
  )
  return [tuple(row) for row in rows]


async def link_hashes(session: AsyncSession, email: str) -> list[str]:
  rows = await session.scalars(
    text(
      "SELECT t.token_hash FROM email_tokens t JOIN users u ON u.id = t.user_id"
      " WHERE u.email = :email"
    ),
    {"email": email},
  )
  return list(rows)


def link_tokens_in(text_body: str, settings: Settings) -> list[str]:
  """The tokens of every verification link in a queued body."""
  pattern = re.escape(settings.app_origin) + r"/verify-email\?token=([A-Za-z0-9_-]+)"
  return re.findall(pattern, text_body)


def body_link_token(text_body: str, settings: Settings) -> str:
  """The one verification link's token in a queued body."""
  tokens = link_tokens_in(text_body, settings)
  assert len(tokens) == 1, f"expected one verification link, got {tokens}"
  return tokens[0]


async def test_register_enqueues_the_link_with_the_new_account_and_sends_nothing_itself(
  auth_client: httpx.AsyncClient, auth_settings: Settings, outbox: Outbox, db_session: AsyncSession
) -> None:
  email = fresh_email()

  response = await register(auth_client, email, ip=fresh_ip())

  assert response.status_code == 202
  # The api only queues: nothing is written until a delivery runs
  assert delivered(auth_settings) == []
  [(status, to_email, subject, text_body)] = await committed_outbox_rows(db_session, email)
  assert (status, to_email) == ("pending", email)
  assert subject
  token = body_link_token(text_body, auth_settings)
  assert await users_with_email(db_session, email) == 1
  assert await link_hashes(db_session, email) == [digest(token)]
  # Delivery sends the queued row as it is
  [message] = await outbox()
  assert message.to == email
  assert only_token(message, auth_settings) == token


async def test_register_enqueues_a_new_link_for_an_unverified_email(
  auth_client: httpx.AsyncClient, auth_settings: Settings, outbox: Outbox, db_session: AsyncSession
) -> None:
  user = await make_user(db_session, email=fresh_email(), verified=False)
  await db_session.commit()

  response = await register(auth_client, user.email, "another-long-password-9", ip=fresh_ip())

  assert response.status_code == 202
  assert delivered(auth_settings) == []
  [(status, to_email, _subject, text_body)] = await committed_outbox_rows(db_session, user.email)
  assert (status, to_email) == ("pending", user.email)
  token = body_link_token(text_body, auth_settings)
  assert await users_with_email(db_session, user.email) == 1
  assert await link_hashes(db_session, user.email) == [digest(token)]
  [message] = await outbox()
  assert only_token(message, auth_settings) == token


async def test_register_enqueues_already_have_an_account_for_a_verified_email(
  auth_client: httpx.AsyncClient, auth_settings: Settings, outbox: Outbox, db_session: AsyncSession
) -> None:
  user = await make_user(db_session, email=fresh_email(), verified=True)
  await db_session.commit()

  response = await register(auth_client, user.email, "another-long-password-9", ip=fresh_ip())

  assert response.status_code == 202
  assert delivered(auth_settings) == []
  [(status, to_email, _subject, text_body)] = await committed_outbox_rows(db_session, user.email)
  assert (status, to_email) == ("pending", user.email)
  assert "already have an account" in text_body.lower()
  assert link_tokens_in(text_body, auth_settings) == []
  assert await link_hashes(db_session, user.email) == []
  [message] = await outbox()
  assert message.to == user.email
  assert "already have an account" in message.text.lower()


async def test_register_sends_each_email_as_html_too_with_the_same_link(
  auth_client: httpx.AsyncClient, auth_settings: Settings, outbox: Outbox, db_session: AsyncSession
) -> None:
  verified = await make_user(db_session, email=fresh_email(), verified=True)
  await db_session.commit()
  email = fresh_email()

  await register(auth_client, email, ip=fresh_ip())
  await register(auth_client, verified.email, "another-long-password-9", ip=fresh_ip())

  link_email, already_email = await outbox()
  token = only_token(link_email, auth_settings)
  assert f'href="{auth_settings.app_origin}/verify-email?token={token}"' in link_email.html
  assert f'href="{auth_settings.app_origin}/login"' in already_email.html
  assert "verify-email" not in already_email.html


@pytest.mark.parametrize("known", [False, True], ids=["new email", "unverified email"])
@pytest.mark.usefixtures("redis_db")
async def test_register_enqueues_in_the_one_commit_so_a_refused_email_leaves_no_account_or_link(
  known: bool, auth_app: FastAPI, auth_settings: Settings, db_session: AsyncSession
) -> None:
  email = fresh_email()
  if known:
    await make_user(db_session, email=email, verified=False)
    await db_session.commit()
  # The database refuses every outbox row; DDL is transactional, so this ends with the test
  await db_session.execute(
    text(
      "ALTER TABLE outbox_emails ADD CONSTRAINT ck_outbox_emails_refused_by_the_test"
      " CHECK (false) NOT VALID"
    )
  )
  transport = httpx.ASGITransport(app=auth_app, raise_app_exceptions=False)

  async with (
    auth_app.router.lifespan_context(auth_app),
    httpx.AsyncClient(transport=transport, base_url="http://test") as client,
  ):
    response = await register(client, email, ip=fresh_ip())

  assert response.status_code == 500
  # Nothing before the refused row was committed on its own: the account and link go with it
  assert await committed_outbox_rows(db_session, email) == []
  assert await users_with_email(db_session, email) == (1 if known else 0)
  assert await link_hashes(db_session, email) == []
  assert delivered(auth_settings) == []


# Verify


async def test_verify_email_marks_the_user_and_the_link_used(
  auth_client: httpx.AsyncClient, auth_settings: Settings, outbox: Outbox, db_session: AsyncSession
) -> None:
  with time_machine.travel(NOW, tick=False):
    await register(auth_client, "verify-me@example.com")
    token = only_token((await outbox())[0], auth_settings)
    response = await auth_client.post(VERIFY, json={"token": token})

  assert response.status_code == 200
  assert response.json() == {"status": "verified"}
  rows = await db_session.execute(
    text(
      "SELECT u.email_verified_at, t.used_at FROM users u JOIN email_tokens t ON t.user_id = u.id"
      " WHERE u.email = 'verify-me@example.com'"
    )
  )
  assert [tuple(row) for row in rows] == [(NOW, NOW)]


async def test_verify_email_twice_gives_invalid_token(
  auth_client: httpx.AsyncClient, auth_settings: Settings, outbox: Outbox
) -> None:
  await register(auth_client, "reuse@example.com")
  token = only_token((await outbox())[0], auth_settings)

  first = await auth_client.post(VERIFY, json={"token": token})
  second = await auth_client.post(VERIFY, json={"token": token})

  assert first.status_code == 200
  assert second.status_code == 400
  assert second.json()["error"]["code"] == "invalid_token"


async def test_verify_email_with_an_unknown_token_gives_invalid_token(
  auth_client: httpx.AsyncClient,
) -> None:
  response = await auth_client.post(VERIFY, json={"token": "x" * 43})

  assert response.status_code == 400
  assert response.json()["error"]["code"] == "invalid_token"


async def test_verify_email_works_for_24_hours_then_gives_invalid_token(
  auth_client: httpx.AsyncClient, auth_settings: Settings, outbox: Outbox
) -> None:
  with time_machine.travel(NOW, tick=False) as traveller:
    await register(auth_client, "on-time@example.com")
    await register(auth_client, "too-late@example.com")
    on_time, too_late = [only_token(message, auth_settings) for message in await outbox()]
    traveller.move_to(NOW + timedelta(hours=24) - timedelta(seconds=1))
    before = await auth_client.post(VERIFY, json={"token": on_time})
    traveller.move_to(NOW + timedelta(hours=24, seconds=1))
    after = await auth_client.post(VERIFY, json={"token": too_late})

  assert before.status_code == 200
  assert after.status_code == 400
  assert after.json()["error"]["code"] == "invalid_token"


# Login


@pytest.mark.parametrize("secure", [True, False], ids=["secure", "local http"])
async def test_login_sets_the_session_cookie_with_its_flags(
  secure: bool,
  settings: Settings,
  db_session: AsyncSession,
  redis_db: Redis,
) -> None:
  user = await make_user(db_session, password=PASSWORD)
  app = build_auth_app(auth_settings_for(settings, session_cookie_secure=secure), db_session)
  async with serve(app) as client:
    response = await client.post(
      LOGIN, json={"email": user.email, "password": PASSWORD}, headers={"X-Real-IP": DEFAULT_IP}
    )

  assert response.status_code == 200
  morsel = session_cookie(response)
  assert TOKEN_RE.fullmatch(morsel.value)
  assert morsel["httponly"] is True
  assert str(morsel["samesite"]).lower() == "lax"
  assert morsel["path"] == "/"
  assert morsel["max-age"] == "2592000"
  assert bool(morsel["secure"]) is secure


async def test_login_stores_only_the_tokens_sha256_for_30_days(
  auth_client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
  user = await make_user(db_session, password=PASSWORD)
  with time_machine.travel(NOW, tick=False):
    token = await log_in(auth_client, user.email, PASSWORD)

  rows = await db_session.execute(
    text(
      "SELECT s.token_hash, s.expires_at, s::text AS everything FROM auth_sessions s"
      " WHERE s.user_id = :user_id"
    ),
    {"user_id": user.id},
  )
  [(token_hash, expires_at, everything)] = rows.all()
  assert token_hash == digest(token)
  assert expires_at == NOW + timedelta(days=30)
  assert token not in everything


async def test_login_answers_a_wrong_password_and_an_unknown_email_alike(
  auth_client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
  user = await make_user(db_session, password=PASSWORD)

  wrong_password = await auth_client.post(
    LOGIN, json={"email": user.email, "password": WRONG_PASSWORD}
  )
  unknown_email = await auth_client.post(
    LOGIN, json={"email": "nobody@example.com", "password": PASSWORD}
  )

  for response in (wrong_password, unknown_email):
    assert response.status_code == 401
    assert response.json() == UNAUTHORIZED
    assert "set-cookie" not in response.headers


@pytest.mark.parametrize("known", [True, False], ids=["wrong password", "unknown email"])
async def test_login_checks_one_password_hash_for_a_known_and_an_unknown_email(
  known: bool,
  auth_client: httpx.AsyncClient,
  db_session: AsyncSession,
  monkeypatch: pytest.MonkeyPatch,
) -> None:
  # The same argon2 work either way, so the time taken doesn't tell whether an email has an
  # account. The real verify_password runs; the wrapper only counts the calls
  calls: list[str] = []

  def counted(password_hash: str, password: str) -> bool:
    calls.append(password_hash)
    return verify_password(password_hash, password)

  monkeypatch.setattr(auth, "verify_password", counted)
  user = await make_user(db_session, password=PASSWORD)
  email = user.email if known else "nobody@example.com"

  response = await auth_client.post(LOGIN, json={"email": email, "password": WRONG_PASSWORD})

  assert response.status_code == 401
  assert len(calls) == 1
  assert calls[0].startswith("$argon2id$")


async def test_login_works_for_an_unverified_user(
  auth_client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
  user = await make_user(db_session, password=PASSWORD, verified=False)

  response = await auth_client.post(LOGIN, json={"email": user.email, "password": PASSWORD})

  assert response.status_code == 200
  assert response.json()["email_verified"] is False
  assert TOKEN_RE.fullmatch(session_cookie(response).value)


async def test_login_gets_a_new_token_each_time(
  auth_client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
  user = await make_user(db_session, password=PASSWORD)

  first = await log_in(auth_client, user.email, PASSWORD)
  second = await log_in(auth_client, user.email, PASSWORD)

  assert first != second
  sessions = await db_session.scalar(
    text("SELECT count(*) FROM auth_sessions WHERE user_id = :user_id"), {"user_id": user.id}
  )
  assert sessions == 2


async def test_login_rehashes_an_outdated_password_hash(
  auth_client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
  user = await make_user(db_session, password=PASSWORD)
  # Weaker than the spec's time_cost=2, memory_cost=19456, parallelism=1
  outdated = PasswordHasher(time_cost=1, memory_cost=8192, parallelism=1).hash(PASSWORD)
  user.password_hash = outdated
  await db_session.flush()

  await log_in(auth_client, user.email, PASSWORD)

  stored = await password_hash_of(db_session, user.email)
  assert stored != outdated
  assert stored.startswith("$argon2id$v=19$m=19456,t=2,p=1$")
  # The new hash still holds the same password
  await log_in(auth_client, user.email, PASSWORD)


# /me


async def test_me_answers_the_user_and_their_organizations(
  auth_client: httpx.AsyncClient, db_session: AsyncSession, register_verified: RegisterVerified
) -> None:
  account = await register_verified()
  token = await log_in(auth_client, account.email, account.password)

  response = await auth_client.get(ME, headers=cookie(token))

  assert response.status_code == 200
  ids = await db_session.execute(
    text(
      "SELECT u.id, m.organization_id FROM users u JOIN memberships m ON m.user_id = u.id"
      " WHERE u.email = :email"
    ),
    {"email": account.email},
  )
  [(user_id, organization_id)] = ids.all()
  assert response.json() == {
    "id": str(user_id),
    "email": account.email,
    "email_verified": True,
    "organizations": [
      {"id": str(organization_id), "name": account.email.split("@")[0], "role": "owner"}
    ],
  }


def no_cookie(_token: str) -> tuple[dict[str, str], dict[str, str]]:
  return {}, {}


def unknown_cookie(_token: str) -> tuple[dict[str, str], dict[str, str]]:
  return cookie("x" * 43), {}


def cookie_query(token: str) -> tuple[dict[str, str], dict[str, str]]:
  return {}, {"mieru_session": token}


def token_query(token: str) -> tuple[dict[str, str], dict[str, str]]:
  return {}, {"token": token}


def bearer(token: str) -> tuple[dict[str, str], dict[str, str]]:
  return {"Authorization": f"Bearer {token}"}, {}


def other_cookie_name(token: str) -> tuple[dict[str, str], dict[str, str]]:
  return {"Cookie": f"session={token}"}, {}


@pytest.mark.parametrize(
  "carry",
  [no_cookie, unknown_cookie, cookie_query, token_query, bearer, other_cookie_name],
  ids=lambda carry: carry.__name__,
)
async def test_me_without_a_valid_session_cookie_is_unauthorized(
  carry: Callable[[str], tuple[dict[str, str], dict[str, str]]],
  auth_client: httpx.AsyncClient,
  db_session: AsyncSession,
) -> None:
  user = await make_user(db_session, password=PASSWORD)
  # A real, live token, sent anywhere but the mieru_session cookie
  token = await log_in(auth_client, user.email, PASSWORD)
  headers, params = carry(token)

  response = await auth_client.get(ME, headers=headers, params=params)

  assert response.status_code == 401
  assert response.json()["error"]["code"] == "unauthorized"


async def test_me_answers_until_the_session_is_30_days_old(
  auth_client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
  user = await make_user(db_session, password=PASSWORD)
  with time_machine.travel(NOW, tick=False) as traveller:
    # Two sessions, so the lookup cached for the first can't answer for the second
    young = await log_in(auth_client, user.email, PASSWORD)
    old = await log_in(auth_client, user.email, PASSWORD)
    traveller.move_to(NOW + timedelta(days=30) - timedelta(minutes=1))
    before = await auth_client.get(ME, headers=cookie(young))
    traveller.move_to(NOW + timedelta(days=30, seconds=1))
    after = await auth_client.get(ME, headers=cookie(old))

  assert before.status_code == 200
  assert after.status_code == 401


async def test_me_caches_the_session_lookup_for_up_to_60_seconds(
  auth_client: httpx.AsyncClient, db_session: AsyncSession, redis_db: Redis
) -> None:
  user = await make_user(db_session, password=PASSWORD)
  token = await log_in(auth_client, user.email, PASSWORD)

  response = await auth_client.get(ME, headers=cookie(token))

  assert response.status_code == 200
  key = f"auth:{digest(token)}"
  assert await redis_db.get(key) == str(user.id)
  assert 0 < await redis_db.ttl(key) <= 60


async def test_me_caches_the_lookup_no_longer_than_the_session_has_left(
  auth_client: httpx.AsyncClient, db_session: AsyncSession, redis_db: Redis
) -> None:
  user = await make_user(db_session, password=PASSWORD)
  with time_machine.travel(NOW, tick=False) as traveller:
    token = await log_in(auth_client, user.email, PASSWORD)
    traveller.move_to(NOW + timedelta(days=30) - timedelta(seconds=10))
    response = await auth_client.get(ME, headers=cookie(token))

  assert response.status_code == 200
  assert 0 < await redis_db.ttl(f"auth:{digest(token)}") <= 10


# Logout


async def test_logout_ends_the_session_at_once_even_with_the_lookup_cached(
  auth_client: httpx.AsyncClient, db_session: AsyncSession, redis_db: Redis
) -> None:
  user = await make_user(db_session, password=PASSWORD)
  token = await log_in(auth_client, user.email, PASSWORD)
  key = f"auth:{digest(token)}"
  assert (await auth_client.get(ME, headers=cookie(token))).status_code == 200
  assert 0 < await redis_db.ttl(key) <= 60

  response = await auth_client.post(LOGOUT, headers=cookie(token))

  assert response.status_code == 204
  cleared = session_cookie(response)
  assert (cleared.value, cleared["max-age"]) == ("", "0")
  assert await redis_db.exists(key) == 0
  assert (await auth_client.get(ME, headers=cookie(token))).status_code == 401
  rows = await db_session.scalar(
    text("SELECT count(*) FROM auth_sessions WHERE token_hash = :token_hash"),
    {"token_hash": digest(token)},
  )
  assert rows == 0


async def test_logout_leaves_the_users_other_sessions_alive(
  auth_client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
  user = await make_user(db_session, password=PASSWORD)
  laptop = await log_in(auth_client, user.email, PASSWORD)
  phone = await log_in(auth_client, user.email, PASSWORD)

  await auth_client.post(LOGOUT, headers=cookie(laptop))

  assert (await auth_client.get(ME, headers=cookie(phone))).status_code == 200


@pytest.mark.parametrize(
  "headers", [{}, cookie("x" * 43)], ids=["without a cookie", "with an unknown cookie"]
)
async def test_logout_without_a_session_answers_204_and_clears_the_cookie(
  headers: dict[str, str], auth_client: httpx.AsyncClient
) -> None:
  response = await auth_client.post(LOGOUT, headers=headers)

  assert response.status_code == 204
  cleared = session_cookie(response)
  assert (cleared.value, cleared["max-age"]) == ("", "0")


# Resend the verification link


async def resend(client: httpx.AsyncClient, token: str) -> httpx.Response:
  return await client.post(RESEND, headers=cookie(token))


async def outbox_row_count(session: AsyncSession, email: str) -> int:
  """Every outbox row of the email's user, queued or delivered: delivery keeps the rows."""
  found = await session.scalar(
    text(
      "SELECT count(*) FROM outbox_emails o JOIN users u ON u.id = o.user_id WHERE u.email = :email"
    ),
    {"email": email},
  )
  return int(found or 0)


async def test_resend_verification_sends_a_link_that_verifies_and_keeps_the_password(
  auth_client: httpx.AsyncClient, auth_settings: Settings, outbox: Outbox, db_session: AsyncSession
) -> None:
  email = fresh_email()
  with time_machine.travel(NOW, tick=False):
    await register(auth_client, email, ip=fresh_ip())
    first_token = only_token((await outbox())[0], auth_settings)
    stored = await password_hash_of(db_session, email)
    token = await log_in(auth_client, email, PASSWORD, ip=fresh_ip())

    response = await resend(auth_client, token)

    assert response.status_code == 202
    assert response.json() == {"status": "check_inbox"}
    # The api only queues: the first email is still the only one delivered
    assert len(delivered(auth_settings)) == 1
    first, second = await outbox()
    new_token = only_token(second, auth_settings)
    verified = await auth_client.post(VERIFY, json={"token": new_token})

  assert only_token(first, auth_settings) == first_token
  assert second.to == email
  assert new_token != first_token
  assert verified.status_code == 200
  verified_at = await db_session.scalar(
    text("SELECT email_verified_at FROM users WHERE email = :email"), {"email": email}
  )
  assert verified_at == NOW
  # The link carries the account's own password hash, so opening it changes no password
  assert await password_hash_of(db_session, email) == stored
  assert await login_status(auth_client, email, PASSWORD) == 200


async def test_resend_verification_for_a_verified_user_is_a_conflict(
  auth_client: httpx.AsyncClient, register_verified: RegisterVerified, outbox: Outbox
) -> None:
  account = await register_verified()
  token = await log_in(auth_client, account.email, account.password, ip=fresh_ip())
  delivered = len(await outbox())

  response = await resend(auth_client, token)

  assert response.status_code == 409
  assert error(response) == {
    "code": "conflict",
    "message": "Your email is already verified",
    "details": None,
  }
  assert len(await outbox()) == delivered


@pytest.mark.parametrize(
  "headers", [{}, cookie("x" * 43)], ids=["without a cookie", "with an unknown cookie"]
)
async def test_resend_verification_without_a_session_is_unauthorized(
  headers: dict[str, str], auth_client: httpx.AsyncClient, outbox: Outbox
) -> None:
  response = await auth_client.post(RESEND, headers=headers)

  assert response.status_code == 401
  assert error_code(response) == "unauthorized"
  assert await outbox() == []


async def test_resend_verification_counts_the_registration_so_the_fourth_email_is_rate_limited(
  auth_client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
  email = fresh_email()
  with time_machine.travel(NOW, tick=False) as traveller:
    # The registration's link is the address's first email this hour
    await register(auth_client, email, ip=fresh_ip())
    token = await log_in(auth_client, email, PASSWORD, ip=fresh_ip())
    second = await resend(auth_client, token)
    third = await resend(auth_client, token)
    before = (await outbox_row_count(db_session, email), len(await link_hashes(db_session, email)))

    fourth = await resend(auth_client, token)

    after = (await outbox_row_count(db_session, email), len(await link_hashes(db_session, email)))
    traveller.move_to(NOW + timedelta(hours=1))
    next_hour = await resend(auth_client, token)

  assert [second.status_code, third.status_code] == [202, 202]
  assert before == (3, 3)
  assert fourth.status_code == 429
  assert error_code(fourth) == "rate_limited"
  # The limit is counted before any work: the refused request queued no email and no link
  assert after == (3, 3)
  assert next_hour.status_code == 202
  assert await outbox_row_count(db_session, email) == 4


async def test_resend_verification_shares_the_limit_so_a_register_after_three_sends_nothing(
  auth_client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
  user = await make_user(db_session, email=fresh_email(), password=PASSWORD, verified=False)
  await db_session.commit()
  with time_machine.travel(NOW, tick=False):
    token = await log_in(auth_client, user.email, PASSWORD, ip=fresh_ip())
    resent = [await resend(auth_client, token) for _ in range(3)]
    registered = await register(auth_client, user.email, ip=fresh_ip())
    fourth = await resend(auth_client, token)

  assert [response.status_code for response in resent] == [202] * 3
  # Registration over the shared limit keeps its silent 202, and queues nothing
  assert registered.status_code == 202
  assert fourth.status_code == 429
  assert error_code(fourth) == "rate_limited"
  assert await outbox_row_count(db_session, user.email) == 3


async def test_resend_verification_logs_the_user_id_and_no_address(
  auth_client: httpx.AsyncClient, auth_settings: Settings, outbox: Outbox, db_session: AsyncSession
) -> None:
  email = fresh_email()
  login_ip = fresh_ip()
  await register(auth_client, email, ip=fresh_ip())
  token = await log_in(auth_client, email, PASSWORD, ip=login_ip)
  user = await get_user_by_email(db_session, email)
  assert user is not None

  with capture_logs() as logs:
    response = await resend(auth_client, token)

  assert response.status_code == 202
  link_token = only_token((await outbox())[-1], auth_settings)
  resent = [entry for entry in logs if entry["event"] == "verification_resent"]
  assert [entry["user_id"] for entry in resent] == [str(user.id)]
  secrets = {email, PASSWORD, link_token, token, DEFAULT_IP, login_ip}
  leaks: list[tuple[Any, str]] = [
    (entry["event"], field)
    for entry in logs
    for field, value in entry.items()
    if any(secret in str(value) for secret in secrets)
  ]
  assert leaks == []


# The Origin check, through the real app


@pytest.mark.parametrize("origin", ["https://evil.example", "null"])
async def test_origin_from_another_site_on_a_post_gets_bad_origin(
  origin: str, auth_client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
  user = await make_user(db_session, password=PASSWORD)

  response = await auth_client.post(
    LOGIN, json={"email": user.email, "password": PASSWORD}, headers={"Origin": origin}
  )

  assert response.status_code == 403
  assert response.json()["error"]["code"] == "bad_origin"
  assert "x-request-id" in response.headers
  assert "set-cookie" not in response.headers


async def test_origin_of_the_app_itself_passes_to_the_route(
  auth_client: httpx.AsyncClient, auth_settings: Settings, db_session: AsyncSession
) -> None:
  user = await make_user(db_session, password=PASSWORD)

  response = await auth_client.post(
    LOGIN,
    json={"email": user.email, "password": PASSWORD},
    headers={"Origin": auth_settings.app_origin},
  )

  assert response.status_code == 200


async def test_origin_header_missing_on_a_post_passes_to_the_route(
  auth_client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
  user = await make_user(db_session, password=PASSWORD)

  response = await auth_client.post(LOGIN, json={"email": user.email, "password": PASSWORD})

  assert response.status_code == 200


async def test_origin_from_another_site_on_a_get_passes_to_the_route(
  auth_client: httpx.AsyncClient,
) -> None:
  headers = {"Origin": "https://evil.example"}

  me = await auth_client.get(ME, headers=headers)
  health = await auth_client.get("/health", headers=headers)

  # The route itself answers: 401 for no session, not 403 from the Origin check
  assert me.status_code == 401
  assert me.json()["error"]["code"] == "unauthorized"
  assert health.status_code == 200


# Logs


async def test_logs_of_register_verify_login_and_logout_hold_no_email_password_token_or_ip(
  auth_client: httpx.AsyncClient, auth_settings: Settings, outbox: Outbox
) -> None:
  email = "log-probe@example.com"
  with capture_logs() as logs:
    await register(auth_client, email)
    link_token = only_token((await outbox())[0], auth_settings)
    await auth_client.post(VERIFY, json={"token": link_token})
    await auth_client.post(LOGIN, json={"email": email, "password": WRONG_PASSWORD})
    session_token = await log_in(auth_client, email, PASSWORD)
    await auth_client.get(ME, headers=cookie(session_token))
    await auth_client.post(LOGOUT, headers=cookie(session_token))

  events = {entry["event"] for entry in logs}
  expected = {"user_registered", "email_verified", "login_failed", "login_succeeded", "logged_out"}
  assert expected <= events
  secrets = {email, PASSWORD, WRONG_PASSWORD, link_token, session_token, DEFAULT_IP}
  leaks: list[tuple[Any, str]] = [
    (entry["event"], field)
    for entry in logs
    for field, value in entry.items()
    if any(secret in str(value) for secret in secrets)
  ]
  assert leaks == []


# The whole of A1 on the API


async def test_a1_register_verify_login_me_logout(
  auth_client: httpx.AsyncClient, auth_settings: Settings, outbox: Outbox
) -> None:
  email = "a1@example.com"

  registered = await register(auth_client, email)
  verified = await auth_client.post(
    VERIFY, json={"token": only_token((await outbox())[0], auth_settings)}
  )
  login = await auth_client.post(LOGIN, json={"email": email, "password": PASSWORD})
  auth_client.cookies.clear()
  token = session_cookie(login).value
  me = await auth_client.get(ME, headers=cookie(token))
  logout = await auth_client.post(LOGOUT, headers=cookie(token))
  after = await auth_client.get(ME, headers=cookie(token))

  assert registered.status_code == 202
  assert verified.status_code == 200
  assert login.status_code == 200
  assert me.status_code == 200
  assert login.json() == me.json()
  assert me.json()["email"] == email
  assert me.json()["email_verified"] is True
  assert logout.status_code == 204
  assert after.status_code == 401
