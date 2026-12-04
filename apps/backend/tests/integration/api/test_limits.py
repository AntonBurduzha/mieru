"""The login and registration limiters against real Redis (database 15), with time frozen.

Login: 5 a minute per client IP and 10 an hour per email. Registration: 5 an hour per IP, and
3 emails an hour per address (past them, the same 202 and no email).
Every address is from 203.0.113.0/24 (RFC 5737), as Caddy would set it in X-Real-IP.
"""

from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from email.message import EmailMessage
from hashlib import sha256

import httpx
import pytest
import time_machine
from redis.asyncio import Redis
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession
from structlog.testing import capture_logs
from tests.integration.api.conftest import (
  LOGIN,
  ME,
  REGISTER,
  VERIFY,
  RegisterVerified,
  cookie,
  link_tokens,
  log_in,
)

from mieru.core.config import Settings

pytestmark = pytest.mark.integration

NOON = datetime(2026, 11, 20, 12, 0, tzinfo=UTC)
IP_A = "203.0.113.1"
IP_B = "203.0.113.2"
WRONG_PASSWORD = "wrong-password-but-long"  # noqa: S105 (a test password)
NEW_PASSWORD = "violet-harbour-lantern-42"  # noqa: S105 (a test password)


def short_hash(value: str) -> str:
  """sha256(value)[:16], the limiter's key part for an IP or an email."""
  return sha256(value.encode()).hexdigest()[:16]


async def login(client: httpx.AsyncClient, email: str, password: str, ip: str) -> httpx.Response:
  response = await client.post(
    LOGIN, json={"email": email, "password": password}, headers={"X-Real-IP": ip}
  )
  client.cookies.clear()
  return response


async def register(client: httpx.AsyncClient, email: str, ip: str) -> httpx.Response:
  return await client.post(
    REGISTER, json={"email": email, "password": NEW_PASSWORD}, headers={"X-Real-IP": ip}
  )


def assert_rate_limited(response: httpx.Response) -> None:
  assert response.status_code == 429
  assert response.json()["error"]["code"] == "rate_limited"
  assert "set-cookie" not in response.headers


async def test_sixth_login_in_a_minute_from_one_ip_is_refused_even_with_the_right_password(
  auth_client: httpx.AsyncClient, register_verified: RegisterVerified
) -> None:
  with time_machine.travel(NOON, tick=False) as traveller:
    account = await register_verified()
    with capture_logs() as logs:
      wrong = [await login(auth_client, account.email, WRONG_PASSWORD, IP_A) for _ in range(5)]
      sixth = await login(auth_client, account.email, account.password, IP_A)
    other_ip = await login(auth_client, account.email, account.password, IP_B)
    traveller.move_to(NOON + timedelta(minutes=1))
    next_minute = await login(auth_client, account.email, account.password, IP_A)

  assert [response.status_code for response in wrong] == [401] * 5
  assert_rate_limited(sixth)
  assert other_ip.status_code == 200
  assert next_minute.status_code == 200
  limited = [entry for entry in logs if entry["event"] == "login_rate_limited"]
  assert [entry["scope"] for entry in limited] == ["ip"]


async def test_eleventh_login_in_an_hour_for_one_email_is_refused_across_ips(
  auth_client: httpx.AsyncClient, register_verified: RegisterVerified
) -> None:
  with time_machine.travel(NOON, tick=False) as traveller:
    account = await register_verified()
    with capture_logs() as logs:
      # One attempt from each of ten addresses: no IP comes near its own limit
      wrong = [
        await login(auth_client, account.email, WRONG_PASSWORD, f"203.0.113.{100 + i}")
        for i in range(10)
      ]
      eleventh = await login(auth_client, account.email, account.password, "203.0.113.120")
    traveller.move_to(NOON + timedelta(hours=1))
    next_hour = await login(auth_client, account.email, account.password, "203.0.113.121")

  assert [response.status_code for response in wrong] == [401] * 10
  assert_rate_limited(eleventh)
  assert next_hour.status_code == 200
  limited = [entry for entry in logs if entry["event"] == "login_rate_limited"]
  assert [entry["scope"] for entry in limited] == ["email"]


async def test_sixth_register_in_an_hour_from_one_ip_is_refused(
  auth_client: httpx.AsyncClient,
  outbox: Callable[[], list[EmailMessage]],
  db_session: AsyncSession,
) -> None:
  with time_machine.travel(NOON, tick=False):
    first_five = [await register(auth_client, f"limit-{i}@example.com", IP_A) for i in range(5)]
    sixth = await register(auth_client, "limit-6@example.com", IP_A)
    other_ip = await register(auth_client, "limit-7@example.com", IP_B)

  assert [response.status_code for response in first_five] == [202] * 5
  assert_rate_limited(sixth)
  assert other_ip.status_code == 202
  refused = await db_session.scalar(
    text("SELECT count(*) FROM users WHERE email = 'limit-6@example.com'")
  )
  assert refused == 0
  assert "limit-6@example.com" not in [message["To"] for message in outbox()]


async def link_count(db_session: AsyncSession, email: str) -> int:
  """How many verification links the database holds for the email's user."""
  found = await db_session.scalar(
    text(
      "SELECT count(*) FROM email_tokens JOIN users ON users.id = email_tokens.user_id "
      "WHERE users.email = :email"
    ),
    {"email": email},
  )
  assert isinstance(found, int)
  return found


async def test_fourth_register_in_an_hour_for_one_email_sends_nothing_across_ips(
  auth_client: httpx.AsyncClient,
  outbox: Callable[[], list[EmailMessage]],
  db_session: AsyncSession,
) -> None:
  email = "bombed@example.com"
  with time_machine.travel(NOON, tick=False) as traveller:
    with capture_logs() as logs:
      # One registration from each of four addresses: no IP comes near its own limit
      responses = [await register(auth_client, email, f"203.0.113.{140 + i}") for i in range(4)]
    after_four = (len(outbox()), await link_count(db_session, email))
    traveller.move_to(NOON + timedelta(hours=1))
    next_hour = await register(auth_client, email, "203.0.113.150")

  # The same 202 as always, so the limit tells nobody that the address was registered
  assert [response.status_code for response in responses] == [202] * 4
  assert after_four == (3, 3)
  assert next_hour.status_code == 202
  assert len(outbox()) == 4
  limited = [entry for entry in logs if entry["event"] == "register_rate_limited"]
  assert [entry["scope"] for entry in limited] == ["email"]


async def test_fourth_register_in_an_hour_for_a_verified_email_sends_nothing(
  auth_client: httpx.AsyncClient,
  register_verified: RegisterVerified,
  outbox: Callable[[], list[EmailMessage]],
) -> None:
  with time_machine.travel(NOON, tick=False) as traveller:
    account = await register_verified()
    sent_before = len(outbox())
    # A new hour, so the registration above doesn't count
    traveller.move_to(NOON + timedelta(hours=1))
    responses = [
      await register(auth_client, account.email, f"203.0.113.{160 + i}") for i in range(4)
    ]

  assert [response.status_code for response in responses] == [202] * 4
  assert len(outbox()) == sent_before + 3


async def test_sixth_register_from_one_ip_is_logged_with_the_ip_scope(
  auth_client: httpx.AsyncClient,
) -> None:
  with time_machine.travel(NOON, tick=False), capture_logs() as logs:
    for i in range(6):
      await register(auth_client, f"scope-{i}@example.com", "203.0.113.3")

  limited = [entry for entry in logs if entry["event"] == "register_rate_limited"]
  assert [entry["scope"] for entry in limited] == ["ip"]


async def redis_contents(redis: Redis) -> dict[str, str]:
  """Every key in the database and its value, as text."""
  found: dict[str, str] = {}
  async for key in redis.scan_iter():
    kind = await redis.type(key)
    if kind == "string":
      value: object = await redis.get(key)
    elif kind == "hash":
      value = await redis.hgetall(key)
    elif kind == "list":
      value = await redis.lrange(key, 0, -1)
    elif kind == "set":
      value = await redis.smembers(key)
    elif kind == "zset":
      value = await redis.zrange(key, 0, -1, withscores=True)
    elif kind == "stream":
      value = await redis.xrange(key)
    else:
      pytest.fail(f"key {key!r} has a type this test can't read: {kind!r}")
    found[key] = repr(value)
  return found


async def test_no_redis_key_or_value_holds_the_raw_ip(
  auth_client: httpx.AsyncClient,
  auth_settings: Settings,
  outbox: Callable[[], list[EmailMessage]],
  redis_db: Redis,
) -> None:
  ip = "203.0.113.77"
  email = "ip-probe@example.com"
  await register(auth_client, email, ip)
  [token] = link_tokens(outbox()[0], auth_settings)
  await auth_client.post(VERIFY, json={"token": token}, headers={"X-Real-IP": ip})
  await login(auth_client, email, WRONG_PASSWORD, ip)
  session_token = await log_in(auth_client, email, NEW_PASSWORD, ip=ip)
  me = await auth_client.get(ME, headers=cookie(session_token) | {"X-Real-IP": ip})
  assert me.status_code == 200

  contents = await redis_contents(redis_db)

  # The limiters and the session cache did write, under the hashed names
  keys = list(contents)
  assert any(key.startswith(f"rl:login:{short_hash(ip)}:") for key in keys), keys
  assert any(key.startswith(f"rl:login-email:{short_hash(email)}:") for key in keys), keys
  assert any(key.startswith(f"rl:register:{short_hash(ip)}:") for key in keys), keys
  assert any(key.startswith(f"rl:register-email:{short_hash(email)}:") for key in keys), keys
  assert any(key.startswith("auth:") for key in keys), keys
  assert [key for key, value in contents.items() if ip in key or ip in value] == []
