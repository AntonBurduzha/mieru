"""Auth fixtures: the api app on the test's session, Redis 15, an in-memory email outbox, a
logged-in caller, and the stats requests' helpers.

The api only queues its emails in outbox_emails; reading the outbox first delivers the queued
rows through the real services.emails.deliver_one into a CapturingMailer, as the worker would
into Resend.

The helpers are plain functions too, so tests outside this folder
(tests/integration/test_tenant_isolation.py) can build the same app.
"""

import re
from collections.abc import AsyncIterator, Awaitable, Callable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from http.cookies import Morsel, SimpleCookie
from itertools import count
from typing import Protocol
from uuid import UUID
from weakref import WeakValueDictionary

import httpx
import pytest
import time_machine
from fastapi import FastAPI
from redis.asyncio import Redis
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from tests.factories import CapturingMailer, make_site
from tests.integration.conftest import serve

from mieru.api.app import create_app
from mieru.core import clock
from mieru.core.config import Settings
from mieru.core.email import Email
from mieru.models import Organization, OutboxEmail, Site, User
from mieru.services.emails import deliver_one

REGISTER = "/api/v1/auth/register"
VERIFY = "/api/v1/auth/verify-email"
LOGIN = "/api/v1/auth/login"
LOGOUT = "/api/v1/auth/logout"
FORGOT = "/api/v1/auth/forgot-password"
RESET = "/api/v1/auth/reset-password"
ME = "/api/v1/me"
SITES = "/api/v1/sites"

COOKIE = "mieru_session"
SESSION_TTL_DAYS = 30
PASSWORD = "violet-harbour-lantern-42"  # noqa: S105 (a test password, not on the common list)
# Documentation range (RFC 5737), as Caddy would set it. .1 to .19 are left for tests that
# pick their own; fresh_ip() hands out .20 to .219
DEFAULT_IP = "203.0.113.10"
# The largest id a sites row can hold (int4): the sequence never gets near it
UNKNOWN_SITE_ID = 2**31 - 1
# Stats requests run with time frozen here, so "today" is 2026-11-20
NOW = datetime(2026, 11, 20, 12, 0, tzinfo=UTC)

_emails = count(1)
_hosts = count(0)

# More rows than any test queues: a loop past it means delivery never ends
_MAX_DELIVERIES = 100


def fresh_email() -> str:
  """An address no other call in the run gave."""
  return f"person-{next(_emails)}@example.com"


def fresh_ip() -> str:
  """An address in 203.0.113.0/24 that no recent call gave, so limits never add up by chance."""
  return f"203.0.113.{next(_hosts) % 200 + 20}"


def auth_settings_for(settings: Settings, **overrides: object) -> Settings:
  """A copy of the test settings, with 30-day sessions and a Secure cookie.

  A new object per call, so its outbox (outbox_for) is the test's own.
  """
  update: dict[str, object] = {
    "session_ttl_days": SESSION_TTL_DAYS,
    "session_cookie_secure": True,
  }
  return settings.model_copy(update=update | overrides)


def build_auth_app(settings: Settings, db_session: AsyncSession) -> FastAPI:
  """The api app, with every route's database session replaced by the test's."""
  # Imported here, so the other tests in this folder still collect without the auth code
  from mieru.api.deps import get_session

  app = create_app(settings)

  async def the_tests_session() -> AsyncIterator[AsyncSession]:
    yield db_session

  app.dependency_overrides[get_session] = the_tests_session
  # The app keeps its outbox alive, so register_and_verify finds it from the settings alone
  app.state.test_outbox = outbox_for(settings, db_session)
  return app


@dataclass
class Outbox:
  """The emails an app on these settings has queued, delivered into memory as the worker would
  deliver them to Resend."""

  # Held, so no other Settings object can take its id while this outbox lives
  settings: Settings
  session: AsyncSession
  mailer: CapturingMailer = field(default_factory=CapturingMailer)

  async def deliver(self) -> list[Email]:
    """Deliver every due row through the real deliver_one, then every email delivered so far,
    oldest first.

    Each row goes at the moment it fell due, as a worker running beside the app would send it,
    so a row a test queued inside time travel isn't 24 h old, and expired, once the travel ends.
    """
    for _ in range(_MAX_DELIVERIES):
      due_at = await self.session.scalar(
        select(func.min(OutboxEmail.next_attempt_at)).where(
          OutboxEmail.status == "pending", OutboxEmail.next_attempt_at <= clock.now()
        )
      )
      if due_at is None or await deliver_one(self.session, self.mailer, due_at) is None:
        return list(self.mailer.emails)
    pytest.fail(f"still delivering after {_MAX_DELIVERIES} rows")


# id(settings) -> its outbox, kept alive by its app or the outbox fixture. register_and_verify
# gets only a client and the settings, so this is how it finds the session that holds the rows
_outboxes: "WeakValueDictionary[int, Outbox]" = WeakValueDictionary()


def outbox_for(settings: Settings, session: AsyncSession) -> Outbox:
  """The outbox of the apps built on these settings, made on the first call."""
  outbox = _outboxes.get(id(settings))
  if outbox is None:
    outbox = _outboxes[id(settings)] = Outbox(settings, session)
  assert outbox.session is session, "two sessions for one outbox"
  return outbox


def delivered(settings: Settings) -> list[Email]:
  """The emails delivered so far for these settings, with no new delivery: the api's queue is
  not an inbox."""
  outbox = _outboxes.get(id(settings))
  return [] if outbox is None else list(outbox.mailer.emails)


async def deliver_and_read(settings: Settings) -> list[Email]:
  """Deliver what the app built on these settings has queued, then every email delivered."""
  outbox = _outboxes.get(id(settings))
  assert outbox is not None, "no app was built on these settings"
  return await outbox.deliver()


def link_tokens(message: Email, settings: Settings) -> list[str]:
  """The tokens of every verification link in the email."""
  pattern = re.escape(settings.app_origin) + r"/verify-email\?token=([A-Za-z0-9_-]+)"
  return re.findall(pattern, message.text)


def reset_link_tokens(message: Email, settings: Settings) -> list[str]:
  """The tokens of every password reset link in the email."""
  pattern = re.escape(settings.app_origin) + r"/reset-password\?token=([A-Za-z0-9_-]+)"
  return re.findall(pattern, message.text)


def session_cookie(response: httpx.Response) -> Morsel[str]:
  """The mieru_session cookie the response sets; fails the test when there is none."""
  headers = response.headers.get_list("set-cookie")
  for header in headers:
    parsed = SimpleCookie()
    parsed.load(header)
    if COOKIE in parsed:
      return parsed[COOKIE]
  pytest.fail(f"no {COOKIE} cookie in {headers}")


def cookie(token: str) -> dict[str, str]:
  """Headers that carry the session token as the browser would."""
  return {"Cookie": f"{COOKIE}={token}"}


def error(response: httpx.Response) -> dict[str, object]:
  body = response.json()["error"]
  assert isinstance(body, dict)
  return body


def error_code(response: httpx.Response) -> str:
  code = response.json()["error"]["code"]
  assert isinstance(code, str)
  return code


async def log_in(
  client: httpx.AsyncClient, email: str, password: str, *, ip: str = DEFAULT_IP
) -> str:
  """Log in, expect 200, and return the session token from the cookie."""
  response = await client.post(
    LOGIN, json={"email": email, "password": password}, headers={"X-Real-IP": ip}
  )
  assert response.status_code == 200, response.text
  # Tests send the cookie by hand, so a request without one really has none
  client.cookies.clear()
  return session_cookie(response).value


@dataclass(frozen=True)
class Account:
  email: str
  password: str


async def register_and_verify(
  client: httpx.AsyncClient,
  settings: Settings,
  *,
  email: str | None = None,
  password: str = PASSWORD,
) -> Account:
  """Register through the API, open the emailed link, and return the account."""
  email = email or fresh_email()
  seen = {
    token
    for message in await deliver_and_read(settings)
    for token in link_tokens(message, settings)
  }
  response = await client.post(
    REGISTER, json={"email": email, "password": password}, headers={"X-Real-IP": fresh_ip()}
  )
  assert response.status_code == 202, response.text
  new = [
    token
    for message in await deliver_and_read(settings)
    if message.to == email
    for token in link_tokens(message, settings)
    if token not in seen
  ]
  assert len(new) == 1, f"expected one new verification link for {email}, got {len(new)}"
  response = await client.post(VERIFY, json={"token": new[0]})
  assert response.status_code == 200, response.text
  return Account(email=email, password=password)


class RegisterVerified(Protocol):
  def __call__(self, *, email: str | None = None, password: str = PASSWORD) -> Awaitable[Account]:
    """Register and verify an account through the API."""
    ...


@pytest.fixture
def auth_settings(settings: Settings) -> Settings:
  """The test's own copy of the settings (Redis 15 and mieru_test come with them)."""
  return auth_settings_for(settings)


@pytest.fixture
def auth_app(auth_settings: Settings, db_session: AsyncSession) -> FastAPI:
  """The api app on the test's session; built here, outside any capture_logs in the test."""
  return build_auth_app(auth_settings, db_session)


@pytest.fixture
async def auth_client(auth_app: FastAPI, redis_db: Redis) -> AsyncIterator[httpx.AsyncClient]:
  """A client for auth_app, on an emptied Redis 15, sending X-Real-IP as Caddy would."""
  async with serve(auth_app) as client:
    client.headers["X-Real-IP"] = DEFAULT_IP
    yield client


@pytest.fixture
def outbox(
  auth_settings: Settings, db_session: AsyncSession
) -> Callable[[], Awaitable[list[Email]]]:
  """Delivers the emails the app has queued, then gives every one delivered, oldest first."""
  return outbox_for(auth_settings, db_session).deliver


@pytest.fixture
def register_verified(auth_client: httpx.AsyncClient, auth_settings: Settings) -> RegisterVerified:
  """Registers and verifies an account through the API, each from its own IP."""

  def register(*, email: str | None = None, password: str = PASSWORD) -> Awaitable[Account]:
    return register_and_verify(auth_client, auth_settings, email=email, password=password)

  return register


@dataclass(frozen=True)
class Caller:
  """A verified user, logged in, who owns the organization they got at signup."""

  token: str
  user: User
  organization: Organization

  @property
  def headers(self) -> dict[str, str]:
    return cookie(self.token)


async def logged_in(
  client: httpx.AsyncClient, register_verified: RegisterVerified, db_session: AsyncSession
) -> Caller:
  """A new verified user, logged in from an IP of their own."""
  account = await register_verified()
  token = await log_in(client, account.email, account.password, ip=fresh_ip())
  response = await client.get(ME, headers=cookie(token))
  assert response.status_code == 200, response.text
  me = response.json()
  assert [organization["role"] for organization in me["organizations"]] == ["owner"]
  user = await db_session.get(User, UUID(me["id"]))
  organization = await db_session.get(Organization, UUID(me["organizations"][0]["id"]))
  assert user is not None
  assert organization is not None
  return Caller(token=token, user=user, organization=organization)


@pytest.fixture
async def caller(
  auth_client: httpx.AsyncClient, register_verified: RegisterVerified, db_session: AsyncSession
) -> Caller:
  return await logged_in(auth_client, register_verified, db_session)


async def site_of(session: AsyncSession, caller: Caller, *, timezone: str = "UTC") -> Site:
  """A committed site of the caller's organization."""
  site = await make_site(session, organization=caller.organization, timezone=timezone)
  await session.commit()
  return site


def stats_path(site_id: int, endpoint: str) -> str:
  return f"{SITES}/{site_id}/stats/{endpoint}"


async def get_stats(
  client: httpx.AsyncClient,
  caller: Caller,
  site_id: int,
  endpoint: str,
  params: Mapping[str, str] | None = None,
  *,
  at: datetime = NOW,
) -> httpx.Response:
  """The stats request, with time frozen at NOW, or at another moment when asked."""
  with time_machine.travel(at, tick=False):
    return await client.get(
      stats_path(site_id, endpoint), params=params or {}, headers=caller.headers
    )
