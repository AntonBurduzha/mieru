"""Password reset through the api app.

The app runs on the test's session (rolled back at the end), Redis 15 and an in-memory outbox.
Every address is from 203.0.113.0/24 (RFC 5737), as Caddy would set it in X-Real-IP.
"""

import re
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta
from hashlib import sha256

import httpx
import pytest
import time_machine
from fastapi import FastAPI
from redis.asyncio import Redis
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession
from structlog.testing import capture_logs
from tests.factories import make_user
from tests.integration.api.conftest import (
  FORGOT,
  LOGIN,
  ME,
  PASSWORD,
  REGISTER,
  RESET,
  VERIFY,
  RegisterVerified,
  cookie,
  delivered,
  error,
  error_code,
  fresh_email,
  fresh_ip,
  link_tokens,
  log_in,
  reset_link_tokens,
)

from mieru.core.config import Settings
from mieru.core.email import Email
from mieru.core.security import hash_password, short_hash
from mieru.models import EmailToken
from mieru.repositories.email_tokens import get_usable_email_token
from mieru.repositories.users import get_user_by_email
from mieru.services import auth

pytestmark = pytest.mark.integration

NOW = datetime(2026, 11, 20, 12, 0, tzinfo=UTC)
IP_A = "203.0.113.1"
IP_B = "203.0.113.2"
TOKEN_RE = re.compile(r"[A-Za-z0-9_-]{43}")  # secrets.token_urlsafe(32)
CHECK_INBOX = {"status": "check_inbox"}
RESET_SUBJECT = "Reset your Mieru password"

Outbox = Callable[[], Awaitable[list[Email]]]


def digest(value: str) -> str:
  return sha256(value.encode()).hexdigest()


async def forgot(client: httpx.AsyncClient, email: str, *, ip: str) -> httpx.Response:
  return await client.post(FORGOT, json={"email": email}, headers={"X-Real-IP": ip})


async def register(client: httpx.AsyncClient, email: str, *, ip: str) -> httpx.Response:
  return await client.post(
    REGISTER, json={"email": email, "password": PASSWORD}, headers={"X-Real-IP": ip}
  )


def assert_rate_limited(response: httpx.Response) -> None:
  assert response.status_code == 429
  assert error_code(response) == "rate_limited"
  assert "set-cookie" not in response.headers


def only_reset_token(message: Email, settings: Settings) -> str:
  tokens = reset_link_tokens(message, settings)
  assert len(tokens) == 1, f"expected one reset link, got {tokens}"
  return tokens[0]


def reset_emails(messages: list[Email], settings: Settings) -> list[Email]:
  return [message for message in messages if reset_link_tokens(message, settings)]


async def reset_token_count(session: AsyncSession, email: str) -> int:
  """How many reset_password tokens the database holds for the address's user."""
  found = await session.scalar(
    text(
      "SELECT count(*) FROM email_tokens t JOIN users u ON u.id = t.user_id"
      " WHERE u.email = :email AND t.purpose = 'reset_password'"
    ),
    {"email": email},
  )
  assert isinstance(found, int)
  return found


async def all_reset_token_count(session: AsyncSession) -> int:
  found = await session.scalar(
    text("SELECT count(*) FROM email_tokens WHERE purpose = 'reset_password'")
  )
  assert isinstance(found, int)
  return found


async def outbox_count_to(session: AsyncSession, email: str) -> int:
  found = await session.scalar(
    text("SELECT count(*) FROM outbox_emails WHERE to_email = :email"), {"email": email}
  )
  assert isinstance(found, int)
  return found


async def users_with_email(session: AsyncSession, email: str) -> int:
  found = await session.scalar(
    text("SELECT count(*) FROM users WHERE email = :email"), {"email": email}
  )
  return int(found or 0)


async def password_hash_of(session: AsyncSession, email: str) -> str:
  stored = await session.scalar(
    text("SELECT password_hash FROM users WHERE email = :email"), {"email": email}
  )
  assert isinstance(stored, str), f"no user {email}"
  return stored


async def test_request_for_a_known_email_answers_202_and_queues_one_reset_link(
  auth_client: httpx.AsyncClient,
  auth_settings: Settings,
  outbox: Outbox,
  register_verified: RegisterVerified,
) -> None:
  account = await register_verified()
  sent_before = len(await outbox())

  response = await forgot(auth_client, account.email, ip=fresh_ip())

  assert response.status_code == 202
  assert response.json() == CHECK_INBOX
  assert "set-cookie" not in response.headers
  # The api only queues: nothing goes out until a delivery runs
  assert len(delivered(auth_settings)) == sent_before
  [message] = (await outbox())[sent_before:]
  assert (message.to, message.subject) == (account.email, RESET_SUBJECT)
  token = only_reset_token(message, auth_settings)
  assert TOKEN_RE.fullmatch(token)
  assert f'href="{auth_settings.app_origin}/reset-password?token={token}"' in message.html


async def test_request_commits_the_links_sha256_with_the_accounts_hash_for_one_hour(
  auth_client: httpx.AsyncClient,
  auth_settings: Settings,
  register_verified: RegisterVerified,
  db_session: AsyncSession,
) -> None:
  with time_machine.travel(NOW, tick=False):
    account = await register_verified()
    response = await forgot(auth_client, account.email, ip=fresh_ip())
  assert response.status_code == 202
  # With the test's session a commit releases a SAVEPOINT, and a rollback undoes the work since:
  # what is read below was committed
  await db_session.rollback()

  tokens = await db_session.execute(
    text(
      "SELECT t.token_hash, t.password_hash, t.expires_at, t.used_at, t::text AS everything"
      " FROM email_tokens t JOIN users u ON u.id = t.user_id"
      " WHERE u.email = :email AND t.purpose = 'reset_password'"
    ),
    {"email": account.email},
  )
  [(token_hash, password_hash, expires_at, used_at, everything)] = tokens.all()
  emails = await db_session.execute(
    text(
      "SELECT status, body, expires_at FROM outbox_emails"
      " WHERE to_email = :email AND body LIKE '%/reset-password?token=%'"
    ),
    {"email": account.email},
  )
  [(status, body, email_expires_at)] = emails.all()
  [token] = re.findall(
    re.escape(auth_settings.app_origin) + r"/reset-password\?token=([A-Za-z0-9_-]+)", body
  )
  assert token_hash == digest(token)
  assert token not in everything
  # The hash the account had when the link was asked for: any password change kills the link
  assert password_hash == await password_hash_of(db_session, account.email)
  assert expires_at == NOW + timedelta(hours=1)
  assert used_at is None
  # The email dies with its link, not 24 h later
  assert (status, email_expires_at) == ("pending", NOW + timedelta(hours=1))


async def test_request_queues_each_email_to_expire_with_its_link(
  auth_client: httpx.AsyncClient, auth_settings: Settings, db_session: AsyncSession
) -> None:
  verified = await make_user(db_session, email=fresh_email(), verified=True)
  await db_session.commit()
  new_email = fresh_email()

  with time_machine.travel(NOW, tick=False):
    responses = [
      await register(auth_client, new_email, ip=fresh_ip()),
      await register(auth_client, verified.email, ip=fresh_ip()),
      await forgot(auth_client, verified.email, ip=fresh_ip()),
    ]

  assert [response.status_code for response in responses] == [202] * 3
  rows = await db_session.execute(
    text(
      "SELECT to_email, body, expires_at FROM outbox_emails WHERE to_email IN (:new, :verified)"
    ),
    {"new": new_email, "verified": verified.email},
  )

  def kind(body: str) -> str:
    if "/verify-email?token=" in body:
      return "verify_email"
    if "/reset-password?token=" in body:
      return "reset_password"
    return "already_registered"

  assert sorted((kind(body), to, expires_at) for to, body, expires_at in rows) == [
    ("already_registered", verified.email, NOW + timedelta(hours=24)),
    ("reset_password", verified.email, NOW + timedelta(hours=1)),
    ("verify_email", new_email, NOW + timedelta(hours=24)),
  ]


async def test_request_for_an_unknown_email_answers_the_same_and_stores_nothing(
  auth_client: httpx.AsyncClient,
  auth_settings: Settings,
  outbox: Outbox,
  register_verified: RegisterVerified,
  db_session: AsyncSession,
) -> None:
  account = await register_verified()
  unknown_email = fresh_email()
  tokens_before = await all_reset_token_count(db_session)

  unknown = await forgot(auth_client, unknown_email, ip=fresh_ip())
  after_unknown = (
    await all_reset_token_count(db_session),
    await outbox_count_to(db_session, unknown_email),
    await users_with_email(db_session, unknown_email),
  )
  known = await forgot(auth_client, account.email, ip=fresh_ip())

  # Nothing in the answer tells whether the address has an account
  assert (unknown.status_code, unknown.json()) == (known.status_code, known.json())
  assert (unknown.status_code, unknown.json()) == (202, CHECK_INBOX)
  assert "set-cookie" not in unknown.headers
  assert after_unknown == (tokens_before, 0, 0)
  # The known address did store its link, so the count above could have moved
  assert await all_reset_token_count(db_session) == tokens_before + 1
  messages = await outbox()
  assert unknown_email not in [message.to for message in messages]
  assert [message.to for message in reset_emails(messages, auth_settings)] == [account.email]


async def test_request_for_an_unverified_account_queues_a_link_too(
  auth_client: httpx.AsyncClient, auth_settings: Settings, outbox: Outbox, db_session: AsyncSession
) -> None:
  user = await make_user(db_session, email=fresh_email(), verified=False)
  await db_session.commit()

  response = await forgot(auth_client, user.email, ip=fresh_ip())

  assert response.status_code == 202
  [message] = await outbox()
  assert message.to == user.email
  assert TOKEN_RE.fullmatch(only_reset_token(message, auth_settings))
  assert await reset_token_count(db_session, user.email) == 1


async def test_request_strips_and_lowercases_the_address(
  auth_client: httpx.AsyncClient,
  auth_settings: Settings,
  outbox: Outbox,
  register_verified: RegisterVerified,
  db_session: AsyncSession,
) -> None:
  account = await register_verified()
  sent_before = len(await outbox())

  response = await forgot(auth_client, f"  {account.email.upper()} ", ip=fresh_ip())

  assert response.status_code == 202
  [message] = (await outbox())[sent_before:]
  assert message.to == account.email
  assert TOKEN_RE.fullmatch(only_reset_token(message, auth_settings))
  assert await reset_token_count(db_session, account.email) == 1


@pytest.mark.parametrize(
  "payload",
  [{"email": "not-an-email"}, {"email": ""}, {}, {"email": "@example.com"}],
  ids=["not an email", "empty", "no email", "no local part"],
)
async def test_request_with_a_malformed_email_is_a_validation_error(
  payload: dict[str, str], auth_client: httpx.AsyncClient, outbox: Outbox
) -> None:
  response = await auth_client.post(FORGOT, json=payload, headers={"X-Real-IP": fresh_ip()})

  assert response.status_code == 422
  assert error_code(response) == "validation_failed"
  assert await outbox() == []


@pytest.mark.usefixtures("redis_db")
async def test_request_stores_the_link_and_its_email_in_one_commit(
  auth_app: FastAPI, auth_settings: Settings, db_session: AsyncSession
) -> None:
  # Kept apart from the row: the rollback below expires the ORM object
  email = fresh_email()
  await make_user(db_session, email=email, verified=True)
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
    response = await forgot(client, email, ip=fresh_ip())

  assert response.status_code == 500
  # The token was not committed on its own: it goes with its refused email
  await db_session.rollback()
  assert await reset_token_count(db_session, email) == 0
  assert delivered(auth_settings) == []


async def test_request_logs_the_user_id_or_why_it_was_ignored_and_never_the_address(
  auth_client: httpx.AsyncClient,
  auth_settings: Settings,
  outbox: Outbox,
  register_verified: RegisterVerified,
  db_session: AsyncSession,
) -> None:
  account = await register_verified()
  user = await get_user_by_email(db_session, account.email)
  assert user is not None
  unknown_email = fresh_email()
  known_ip, unknown_ip = fresh_ip(), fresh_ip()

  with capture_logs() as logs:
    responses = [
      await forgot(auth_client, account.email, ip=known_ip),
      await forgot(auth_client, unknown_email, ip=unknown_ip),
    ]

  assert [response.status_code for response in responses] == [202] * 2
  [message] = reset_emails(await outbox(), auth_settings)
  token = only_reset_token(message, auth_settings)
  requested = [entry for entry in logs if entry["event"] == "password_reset_requested"]
  assert [entry["user_id"] for entry in requested] == [str(user.id)]
  ignored = [entry for entry in logs if entry["event"] == "password_reset_ignored"]
  assert [entry["reason"] for entry in ignored] == ["unknown_email"]
  secrets = {account.email, unknown_email, known_ip, unknown_ip, token}
  leaks = [
    (entry["event"], field)
    for entry in logs
    for field, value in entry.items()
    if any(secret in str(value) for secret in secrets)
  ]
  assert leaks == []


async def test_limit_request_sixth_from_one_ip_in_an_hour_is_refused(
  auth_client: httpx.AsyncClient, register_verified: RegisterVerified, db_session: AsyncSession
) -> None:
  with time_machine.travel(NOW, tick=False) as traveller:
    account = await register_verified()
    with capture_logs() as logs:
      first_five = [await forgot(auth_client, fresh_email(), ip=IP_A) for _ in range(5)]
      sixth = await forgot(auth_client, account.email, ip=IP_A)
    refused_tokens = await reset_token_count(db_session, account.email)
    other_ip = await forgot(auth_client, fresh_email(), ip=IP_B)
    traveller.move_to(NOW + timedelta(hours=1))
    next_hour = await forgot(auth_client, fresh_email(), ip=IP_A)

  assert [response.status_code for response in first_five] == [202] * 5
  assert_rate_limited(sixth)
  # Refused before anything is looked up or stored
  assert refused_tokens == 0
  assert other_ip.status_code == 202
  assert next_hour.status_code == 202
  limited = [entry for entry in logs if entry["event"] == "reset_rate_limited"]
  assert [entry["scope"] for entry in limited] == ["ip"]


async def test_limit_request_fourth_for_one_address_answers_202_and_stores_nothing(
  auth_client: httpx.AsyncClient,
  auth_settings: Settings,
  outbox: Outbox,
  register_verified: RegisterVerified,
  db_session: AsyncSession,
) -> None:
  with time_machine.travel(NOW, tick=False) as traveller:
    account = await register_verified()
    with capture_logs() as logs:
      # One request from each of four addresses: no IP comes near its own limit
      responses = [
        await forgot(auth_client, account.email, ip=f"203.0.113.{140 + i}") for i in range(4)
      ]
    after_four = (
      await reset_token_count(db_session, account.email),
      len(reset_emails(await outbox(), auth_settings)),
    )
    traveller.move_to(NOW + timedelta(hours=1))
    next_hour = await forgot(auth_client, account.email, ip="203.0.113.150")
    after_next_hour = await reset_token_count(db_session, account.email)

  # The same 202 as always, so the limit tells nobody that the address has an account
  assert [(response.status_code, response.json()) for response in responses] == [
    (202, CHECK_INBOX)
  ] * 4
  assert after_four == (3, 3)
  assert next_hour.status_code == 202
  assert after_next_hour == 4
  limited = [entry for entry in logs if entry["event"] == "reset_rate_limited"]
  assert [entry["scope"] for entry in limited] == ["email"]


async def test_limit_request_counts_an_unknown_address_too_and_still_answers_202(
  auth_client: httpx.AsyncClient, outbox: Outbox, db_session: AsyncSession
) -> None:
  email = fresh_email()

  with time_machine.travel(NOW, tick=False), capture_logs() as logs:
    responses = [await forgot(auth_client, email, ip=f"203.0.113.{160 + i}") for i in range(4)]

  assert [(response.status_code, response.json()) for response in responses] == [
    (202, CHECK_INBOX)
  ] * 4
  # The address is counted before it is looked up, known or not
  outcomes = [
    (entry["event"], entry.get("reason", entry.get("scope")))
    for entry in logs
    if entry["event"] in {"password_reset_ignored", "reset_rate_limited"}
  ]
  assert outcomes == [("password_reset_ignored", "unknown_email")] * 3 + [
    ("reset_rate_limited", "email")
  ]
  assert await users_with_email(db_session, email) == 0
  assert await outbox() == []


async def test_limit_request_registrations_dont_count_toward_it(
  auth_client: httpx.AsyncClient,
  auth_settings: Settings,
  outbox: Outbox,
  register_verified: RegisterVerified,
  db_session: AsyncSession,
) -> None:
  with time_machine.travel(NOW, tick=False):
    account = await register_verified()
    # Registration's own limits fill up: 4 for the address in all, 5 from IP_A
    for _ in range(3):
      await register(auth_client, account.email, ip=IP_A)
    for _ in range(2):
      await register(auth_client, fresh_email(), ip=IP_A)
    sixth_registration = await register(auth_client, fresh_email(), ip=IP_A)

    requests = [await forgot(auth_client, account.email, ip=IP_A) for _ in range(3)]
    requests += [await forgot(auth_client, fresh_email(), ip=IP_A) for _ in range(2)]

  assert_rate_limited(sixth_registration)
  assert [response.status_code for response in requests] == [202] * 5
  assert await reset_token_count(db_session, account.email) == 3
  sent = reset_emails(await outbox(), auth_settings)
  assert [message.to for message in sent] == [account.email] * 3


NEW_PASSWORD = "copper-meadow-whistle-58"  # noqa: S105 (a test password, not on the common list)
OTHER_PASSWORD = "amber-quarry-lighthouse-31"  # noqa: S105 (a test password)
WRONG_PASSWORD = "wrong-password-but-long"  # noqa: S105 (a test password)
UNKNOWN_TOKEN = "x" * 43
PASSWORD_RESET = {"status": "password_reset"}


async def reset(
  client: httpx.AsyncClient, token: str, password: str, *, ip: str | None = None
) -> httpx.Response:
  return await client.post(
    RESET, json={"token": token, "password": password}, headers={"X-Real-IP": ip or fresh_ip()}
  )


async def ask_link(
  client: httpx.AsyncClient,
  outbox: Outbox,
  settings: Settings,
  email: str,
  *,
  ip: str | None = None,
) -> str:
  """Ask for a reset link and return the token of the newest one emailed to the address."""
  response = await forgot(client, email, ip=ip or fresh_ip())
  assert response.status_code == 202, response.text
  sent = [message for message in reset_emails(await outbox(), settings) if message.to == email]
  assert sent, f"no reset link was emailed to {email}"
  return only_reset_token(sent[-1], settings)


def assert_invalid_token(response: httpx.Response) -> None:
  assert response.status_code == 400, response.text
  assert error_code(response) == "invalid_token"
  assert "set-cookie" not in response.headers


async def login_status(client: httpx.AsyncClient, email: str, password: str) -> int:
  response = await client.post(
    LOGIN, json={"email": email, "password": password}, headers={"X-Real-IP": fresh_ip()}
  )
  client.cookies.clear()
  return response.status_code


async def session_count(session: AsyncSession, email: str) -> int:
  found = await session.scalar(
    text(
      "SELECT count(*) FROM auth_sessions s JOIN users u ON u.id = s.user_id WHERE u.email = :email"
    ),
    {"email": email},
  )
  assert isinstance(found, int)
  return found


async def verified_at_of(session: AsyncSession, email: str) -> datetime | None:
  found = await session.scalar(
    text("SELECT email_verified_at FROM users WHERE email = :email"), {"email": email}
  )
  assert found is None or isinstance(found, datetime)
  return found


async def test_confirm_sets_the_new_password_and_the_old_one_stops_working(
  auth_client: httpx.AsyncClient,
  auth_settings: Settings,
  outbox: Outbox,
  register_verified: RegisterVerified,
  db_session: AsyncSession,
) -> None:
  account = await register_verified()
  token = await ask_link(auth_client, outbox, auth_settings, account.email)

  response = await reset(auth_client, token, NEW_PASSWORD)

  assert response.status_code == 200, response.text
  assert response.json() == PASSWORD_RESET
  # A reset opens no session: the user logs in with the new password
  assert "set-cookie" not in response.headers
  assert await session_count(db_session, account.email) == 0
  assert await login_status(auth_client, account.email, account.password) == 401
  assert await login_status(auth_client, account.email, NEW_PASSWORD) == 200


async def test_confirm_ends_every_earlier_session_at_once_even_when_cached(
  auth_client: httpx.AsyncClient,
  auth_settings: Settings,
  outbox: Outbox,
  register_verified: RegisterVerified,
  db_session: AsyncSession,
  redis_db: Redis,
) -> None:
  account = await register_verified()
  laptop = await log_in(auth_client, account.email, account.password, ip=fresh_ip())
  phone = await log_in(auth_client, account.email, account.password, ip=fresh_ip())
  # Each lookup is now cached for up to 60 s
  for token in (laptop, phone):
    assert (await auth_client.get(ME, headers=cookie(token))).status_code == 200
    assert await redis_db.exists(f"auth:{digest(token)}") == 1
  link = await ask_link(auth_client, outbox, auth_settings, account.email)

  response = await reset(auth_client, link, NEW_PASSWORD)

  assert response.status_code == 200, response.text
  for token in (laptop, phone):
    assert await redis_db.exists(f"auth:{digest(token)}") == 0
    assert (await auth_client.get(ME, headers=cookie(token))).status_code == 401
  assert await session_count(db_session, account.email) == 0


async def test_confirm_marks_the_link_used_and_keeps_the_date_the_account_was_verified(
  auth_client: httpx.AsyncClient,
  auth_settings: Settings,
  outbox: Outbox,
  register_verified: RegisterVerified,
  db_session: AsyncSession,
) -> None:
  later = NOW + timedelta(minutes=10)
  with time_machine.travel(NOW, tick=False) as traveller:
    account = await register_verified()
    traveller.move_to(later)
    token = await ask_link(auth_client, outbox, auth_settings, account.email)
    response = await reset(auth_client, token, NEW_PASSWORD)

  assert response.status_code == 200, response.text
  used_at = await db_session.scalar(
    text("SELECT used_at FROM email_tokens WHERE token_hash = :token_hash"),
    {"token_hash": digest(token)},
  )
  assert used_at == later
  # Verified at registration's link, and a reset doesn't move that date
  assert await verified_at_of(db_session, account.email) == NOW


async def test_link_used_once_answers_invalid_token_the_second_time(
  auth_client: httpx.AsyncClient,
  auth_settings: Settings,
  outbox: Outbox,
  register_verified: RegisterVerified,
  db_session: AsyncSession,
) -> None:
  account = await register_verified()
  token = await ask_link(auth_client, outbox, auth_settings, account.email)
  first = await reset(auth_client, token, NEW_PASSWORD)
  assert first.status_code == 200, first.text
  hash_after_first = await password_hash_of(db_session, account.email)

  second = await reset(auth_client, token, OTHER_PASSWORD)

  assert_invalid_token(second)
  assert await password_hash_of(db_session, account.email) == hash_after_first
  assert await login_status(auth_client, account.email, OTHER_PASSWORD) == 401
  assert await login_status(auth_client, account.email, NEW_PASSWORD) == 200


async def test_link_an_hour_old_answers_invalid_token(
  auth_client: httpx.AsyncClient,
  auth_settings: Settings,
  outbox: Outbox,
  register_verified: RegisterVerified,
  db_session: AsyncSession,
) -> None:
  with time_machine.travel(NOW, tick=False) as traveller:
    on_time = await register_verified()
    too_late = await register_verified()
    on_time_token = await ask_link(auth_client, outbox, auth_settings, on_time.email)
    too_late_token = await ask_link(auth_client, outbox, auth_settings, too_late.email)
    too_late_hash = await password_hash_of(db_session, too_late.email)
    session = await log_in(auth_client, too_late.email, too_late.password, ip=fresh_ip())
    traveller.move_to(NOW + timedelta(hours=1) - timedelta(seconds=1))
    before = await reset(auth_client, on_time_token, NEW_PASSWORD)
    traveller.move_to(NOW + timedelta(hours=1))
    after = await reset(auth_client, too_late_token, NEW_PASSWORD)
    still_logged_in = await auth_client.get(ME, headers=cookie(session))

  assert before.status_code == 200, before.text
  assert_invalid_token(after)
  # Nothing changed: the password, and the session opened with it
  assert await password_hash_of(db_session, too_late.email) == too_late_hash
  assert still_logged_in.status_code == 200
  assert await login_status(auth_client, too_late.email, too_late.password) == 200


async def test_link_unknown_answers_invalid_token(auth_client: httpx.AsyncClient) -> None:
  response = await reset(auth_client, UNKNOWN_TOKEN, NEW_PASSWORD)

  assert_invalid_token(response)


async def test_link_older_than_another_password_change_answers_invalid_token(
  auth_client: httpx.AsyncClient,
  auth_settings: Settings,
  outbox: Outbox,
  db_session: AsyncSession,
) -> None:
  # Two registrations of one unverified address: the second one's link carries OTHER_PASSWORD
  email = fresh_email()
  await auth_client.post(
    REGISTER, json={"email": email, "password": PASSWORD}, headers={"X-Real-IP": fresh_ip()}
  )
  await auth_client.post(
    REGISTER, json={"email": email, "password": OTHER_PASSWORD}, headers={"X-Real-IP": fresh_ip()}
  )
  reset_token = await ask_link(auth_client, outbox, auth_settings, email)
  verify_tokens = [
    token
    for message in await outbox()
    if message.to == email
    for token in link_tokens(message, auth_settings)
  ]
  assert len(verify_tokens) == 2
  # Opening the second registration's link changes the password after the reset link was sent
  opened = await auth_client.post(VERIFY, json={"token": verify_tokens[1]})
  assert opened.status_code == 200, opened.text
  hash_after_change = await password_hash_of(db_session, email)

  response = await reset(auth_client, reset_token, NEW_PASSWORD)

  assert_invalid_token(response)
  assert await password_hash_of(db_session, email) == hash_after_change
  assert await login_status(auth_client, email, NEW_PASSWORD) == 401
  assert await login_status(auth_client, email, OTHER_PASSWORD) == 200


async def test_link_of_the_verify_kind_answers_invalid_token(
  auth_client: httpx.AsyncClient,
  auth_settings: Settings,
  outbox: Outbox,
  db_session: AsyncSession,
) -> None:
  email = fresh_email()
  await auth_client.post(
    REGISTER, json={"email": email, "password": PASSWORD}, headers={"X-Real-IP": fresh_ip()}
  )
  [message] = await outbox()
  [verify_token] = link_tokens(message, auth_settings)
  hash_before = await password_hash_of(db_session, email)

  response = await reset(auth_client, verify_token, NEW_PASSWORD)

  assert_invalid_token(response)
  assert await password_hash_of(db_session, email) == hash_before
  assert await verified_at_of(db_session, email) is None
  opened = await auth_client.post(VERIFY, json={"token": verify_token})
  assert opened.status_code == 200, opened.text


async def test_link_of_two_to_one_account_only_the_first_opened_counts(
  auth_client: httpx.AsyncClient,
  auth_settings: Settings,
  outbox: Outbox,
  register_verified: RegisterVerified,
) -> None:
  account = await register_verified()
  asked_first = await ask_link(auth_client, outbox, auth_settings, account.email)
  asked_second = await ask_link(auth_client, outbox, auth_settings, account.email)
  assert asked_first != asked_second

  opened_first = await reset(auth_client, asked_second, NEW_PASSWORD)
  opened_second = await reset(auth_client, asked_first, OTHER_PASSWORD)

  assert opened_first.status_code == 200, opened_first.text
  assert_invalid_token(opened_second)
  assert await login_status(auth_client, account.email, OTHER_PASSWORD) == 401
  assert await login_status(auth_client, account.email, NEW_PASSWORD) == 200


async def test_link_opened_while_another_change_commits_changes_nothing(
  auth_client: httpx.AsyncClient,
  auth_settings: Settings,
  outbox: Outbox,
  register_verified: RegisterVerified,
  db_session: AsyncSession,
  monkeypatch: pytest.MonkeyPatch,
) -> None:
  account = await register_verified()
  token = await ask_link(auth_client, outbox, auth_settings, account.email)
  others_hash = hash_password(OTHER_PASSWORD)
  real_get_usable_email_token = get_usable_email_token
  raced: list[bool] = []

  async def read_then_changed(
    session: AsyncSession, *args: object, **kwargs: object
  ) -> EmailToken | None:
    found = await real_get_usable_email_token(session, *args, **kwargs)  # type: ignore[arg-type]
    if found is not None and not raced:
      # Another link's reset commits right after this read, before this one's UPDATE
      raced.append(True)
      await session.execute(
        text("UPDATE users SET password_hash = :hash WHERE id = :id"),
        {"hash": others_hash, "id": found.user_id},
      )
    return found

  monkeypatch.setattr(auth, "get_usable_email_token", read_then_changed)

  response = await reset(auth_client, token, NEW_PASSWORD)

  assert raced == [True], response.text
  assert_invalid_token(response)
  # The change that committed first stands
  assert await password_hash_of(db_session, account.email) == others_hash


@pytest.mark.parametrize(
  ("password", "reason"),
  [("nine-char", "too_short"), ("1234567890", "too_common"), ("QwertyUiop", "too_common")],
  ids=["9 characters", "common", "common in another case"],
)
async def test_link_with_a_refused_password_answers_422_and_still_works(
  password: str,
  reason: str,
  auth_client: httpx.AsyncClient,
  auth_settings: Settings,
  outbox: Outbox,
  register_verified: RegisterVerified,
  db_session: AsyncSession,
) -> None:
  account = await register_verified()
  token = await ask_link(auth_client, outbox, auth_settings, account.email)
  hash_before = await password_hash_of(db_session, account.email)

  refused = await reset(auth_client, token, password)

  assert refused.status_code == 422, refused.text
  assert error_code(refused) == "validation_failed"
  details = error(refused)["details"]
  assert isinstance(details, dict)
  assert details["reason"] == reason
  assert await password_hash_of(db_session, account.email) == hash_before
  accepted = await reset(auth_client, token, NEW_PASSWORD)
  assert accepted.status_code == 200, accepted.text


@pytest.mark.parametrize(
  "payload",
  [
    {"password": NEW_PASSWORD},
    {"token": UNKNOWN_TOKEN},
    {"token": UNKNOWN_TOKEN, "password": "x" * 1025},
  ],
  ids=["no token", "no password", "1025 characters"],
)
async def test_link_with_a_malformed_body_is_a_validation_error(
  payload: dict[str, str], auth_client: httpx.AsyncClient
) -> None:
  response = await auth_client.post(RESET, json=payload, headers={"X-Real-IP": fresh_ip()})

  assert response.status_code == 422, response.text
  assert error_code(response) == "validation_failed"


async def test_unverified_account_is_verified_by_a_reset(
  auth_client: httpx.AsyncClient,
  auth_settings: Settings,
  outbox: Outbox,
  db_session: AsyncSession,
) -> None:
  email = fresh_email()
  with time_machine.travel(NOW, tick=False):
    await auth_client.post(
      REGISTER, json={"email": email, "password": PASSWORD}, headers={"X-Real-IP": fresh_ip()}
    )
    token = await ask_link(auth_client, outbox, auth_settings, email)
    response = await reset(auth_client, token, NEW_PASSWORD)

  assert response.status_code == 200, response.text
  # The link proved the inbox, as a verify link does
  assert await verified_at_of(db_session, email) == NOW
  session = await log_in(auth_client, email, NEW_PASSWORD, ip=fresh_ip())
  me = await auth_client.get(ME, headers=cookie(session))
  assert (me.status_code, me.json()["email_verified"]) == (200, True)


async def test_unverified_account_verify_link_sent_before_the_reset_opens_nothing(
  auth_client: httpx.AsyncClient,
  auth_settings: Settings,
  outbox: Outbox,
  db_session: AsyncSession,
) -> None:
  email = fresh_email()
  await auth_client.post(
    REGISTER, json={"email": email, "password": PASSWORD}, headers={"X-Real-IP": fresh_ip()}
  )
  [verify_token] = link_tokens((await outbox())[0], auth_settings)
  reset_token = await ask_link(auth_client, outbox, auth_settings, email)
  done = await reset(auth_client, reset_token, NEW_PASSWORD)
  assert done.status_code == 200, done.text
  hash_after_reset = await password_hash_of(db_session, email)

  stale = await auth_client.post(VERIFY, json={"token": verify_token})

  # The registration's password would come back if it opened
  assert_invalid_token(stale)
  assert await password_hash_of(db_session, email) == hash_after_reset
  assert await login_status(auth_client, email, PASSWORD) == 401
  assert await login_status(auth_client, email, NEW_PASSWORD) == 200


async def test_limit_login_counter_is_cleared_by_a_reset_so_the_new_password_gets_in(
  auth_client: httpx.AsyncClient,
  auth_settings: Settings,
  outbox: Outbox,
  register_verified: RegisterVerified,
) -> None:
  with time_machine.travel(NOW, tick=False):
    account = await register_verified()
    # One wrong guess from each of ten addresses fills the address's hour
    wrong = [await login_status(auth_client, account.email, WRONG_PASSWORD) for _ in range(10)]
    refused = await login_status(auth_client, account.email, account.password)
    token = await ask_link(auth_client, outbox, auth_settings, account.email)
    response = await reset(auth_client, token, NEW_PASSWORD)
    new_password = await login_status(auth_client, account.email, NEW_PASSWORD)

  assert wrong == [401] * 10
  assert refused == 429
  assert response.status_code == 200, response.text
  # Within the same hour
  assert new_password == 200


async def test_limit_confirm_sixth_attempt_from_one_ip_in_an_hour_is_refused(
  auth_client: httpx.AsyncClient,
  auth_settings: Settings,
  outbox: Outbox,
  register_verified: RegisterVerified,
) -> None:
  with time_machine.travel(NOW, tick=False) as traveller:
    account = await register_verified()
    token = await ask_link(auth_client, outbox, auth_settings, account.email)
    with capture_logs() as logs:
      first_five = [
        await reset(auth_client, UNKNOWN_TOKEN, NEW_PASSWORD, ip=IP_A) for _ in range(5)
      ]
      sixth = await reset(auth_client, token, NEW_PASSWORD, ip=IP_A)
    # Refused before the link was looked at: it still works from another address
    other_ip = await reset(auth_client, token, NEW_PASSWORD, ip=IP_B)
    traveller.move_to(NOW + timedelta(hours=1))
    next_hour = await reset(auth_client, UNKNOWN_TOKEN, NEW_PASSWORD, ip=IP_A)

  assert [response.status_code for response in first_five] == [400] * 5
  assert_rate_limited(sixth)
  assert other_ip.status_code == 200, other_ip.text
  assert_invalid_token(next_hour)
  limited = [entry for entry in logs if entry["event"] == "reset_rate_limited"]
  assert [entry["scope"] for entry in limited] == ["confirm"]


async def test_limit_confirm_refused_passwords_dont_count_toward_it(
  auth_client: httpx.AsyncClient,
  auth_settings: Settings,
  outbox: Outbox,
  register_verified: RegisterVerified,
) -> None:
  with time_machine.travel(NOW, tick=False):
    account = await register_verified()
    token = await ask_link(auth_client, outbox, auth_settings, account.email)
    refused = [await reset(auth_client, token, "nine-char", ip=IP_A) for _ in range(6)]
    # The 7th request from IP_A, but the first with an acceptable password
    accepted = await reset(auth_client, token, NEW_PASSWORD, ip=IP_A)

  assert [response.status_code for response in refused] == [422] * 6
  assert accepted.status_code == 200, accepted.text


async def test_limit_confirm_requests_for_links_dont_count_toward_it(
  auth_client: httpx.AsyncClient,
  auth_settings: Settings,
  outbox: Outbox,
  register_verified: RegisterVerified,
) -> None:
  with time_machine.travel(NOW, tick=False):
    account = await register_verified()
    # The request limit of IP_A fills up: 5 in this hour
    token = await ask_link(auth_client, outbox, auth_settings, account.email, ip=IP_A)
    others = [await forgot(auth_client, fresh_email(), ip=IP_A) for _ in range(4)]
    sixth_request = await forgot(auth_client, fresh_email(), ip=IP_A)
    response = await reset(auth_client, token, NEW_PASSWORD, ip=IP_A)

  assert [other.status_code for other in others] == [202] * 4
  assert_rate_limited(sixth_request)
  assert response.status_code == 200, response.text


async def test_logs_hold_no_address_password_token_or_ip_through_the_whole_flow(
  auth_client: httpx.AsyncClient,
  auth_settings: Settings,
  outbox: Outbox,
  register_verified: RegisterVerified,
  db_session: AsyncSession,
) -> None:
  account = await register_verified()
  user = await get_user_by_email(db_session, account.email)
  assert user is not None
  user_id = str(user.id)
  unknown_email = fresh_email()
  ip, limited_ip = "203.0.113.5", "203.0.113.6"
  refused_password = "1234567890"  # noqa: S105 (a test password, on the common list)

  with capture_logs() as logs:
    token = await ask_link(auth_client, outbox, auth_settings, account.email, ip=ip)
    await forgot(auth_client, unknown_email, ip=ip)
    await reset(auth_client, token, refused_password, ip=ip)
    done = await reset(auth_client, token, NEW_PASSWORD, ip=ip)
    assert done.status_code == 200, done.text
    await reset(auth_client, token, OTHER_PASSWORD, ip=ip)
    for _ in range(6):
      await reset(auth_client, UNKNOWN_TOKEN, OTHER_PASSWORD, ip=limited_ip)
    await auth_client.post(
      LOGIN, json={"email": account.email, "password": account.password}, headers={"X-Real-IP": ip}
    )
    session = await log_in(auth_client, account.email, NEW_PASSWORD, ip=ip)

  events = [entry["event"] for entry in logs]
  for expected in ("password_reset_requested", "password_reset_ignored", "reset_rate_limited"):
    assert expected in events
  reset_done = [entry for entry in logs if entry["event"] == "password_reset"]
  assert [entry["user_id"] for entry in reset_done] == [user_id]
  secrets = {
    account.email,
    unknown_email,
    account.password,
    NEW_PASSWORD,
    OTHER_PASSWORD,
    refused_password,
    token,
    session,
    ip,
    limited_ip,
  }
  leaks = [
    (entry["event"], field)
    for entry in logs
    for field, value in entry.items()
    if any(secret in str(value) for secret in secrets)
  ]
  assert leaks == []


async def redis_contents(redis: Redis) -> dict[str, str]:
  """Every key in the database and its value, as text (the limiters and the cache use strings)."""
  found: dict[str, str] = {}
  async for key in redis.scan_iter():
    kind = await redis.type(key)
    assert kind == "string", f"key {key!r} has a type this test doesn't read: {kind!r}"
    found[key] = repr(await redis.get(key))
  return found


async def test_redis_keys_hold_no_address_or_ip_after_a_reset(
  auth_client: httpx.AsyncClient,
  auth_settings: Settings,
  outbox: Outbox,
  register_verified: RegisterVerified,
  redis_db: Redis,
) -> None:
  account = await register_verified()
  ip = "203.0.113.7"
  token = await ask_link(auth_client, outbox, auth_settings, account.email, ip=ip)
  done = await reset(auth_client, token, NEW_PASSWORD, ip=ip)
  assert done.status_code == 200, done.text
  session = await log_in(auth_client, account.email, NEW_PASSWORD, ip=ip)
  assert (await auth_client.get(ME, headers=cookie(session))).status_code == 200

  contents = await redis_contents(redis_db)

  # The reset's limiters did write, under the hashed names
  keys = list(contents)
  assert any(key.startswith(f"rl:reset:{short_hash(ip)}:") for key in keys), keys
  assert any(key.startswith(f"rl:reset-email:{short_hash(account.email)}:") for key in keys), keys
  assert any(key.startswith(f"rl:reset-confirm:{short_hash(ip)}:") for key in keys), keys
  held = [
    key
    for key, value in contents.items()
    if any(secret in key or secret in value for secret in (ip, account.email, token))
  ]
  assert held == []
