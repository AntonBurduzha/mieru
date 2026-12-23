"""Auth fixtures: the api app on the test's session, Redis 15, an email outbox in tmp_path, a
logged-in caller, and the stats requests' helpers.

The helpers are plain functions too, so tests outside this folder
(tests/integration/test_tenant_isolation.py) can build the same app.
"""

import re
from collections.abc import AsyncIterator, Awaitable, Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from email import policy
from email.message import EmailMessage
from email.parser import BytesParser
from http.cookies import Morsel, SimpleCookie
from itertools import count
from pathlib import Path
from typing import Protocol
from uuid import UUID

import httpx
import pytest
import time_machine
from fastapi import FastAPI
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession
from tests.factories import make_site
from tests.integration.conftest import serve

from mieru.api.app import create_app
from mieru.core.config import Settings
from mieru.models import Organization, Site, User

REGISTER = "/api/v1/auth/register"
VERIFY = "/api/v1/auth/verify-email"
LOGIN = "/api/v1/auth/login"
LOGOUT = "/api/v1/auth/logout"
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


def fresh_email() -> str:
  """An address no other call in the run gave."""
  return f"person-{next(_emails)}@example.com"


def fresh_ip() -> str:
  """An address in 203.0.113.0/24 that no recent call gave, so limits never add up by chance."""
  return f"203.0.113.{next(_hosts) % 200 + 20}"


def auth_settings_for(settings: Settings, tmp_path: Path, **overrides: object) -> Settings:
  """The test settings with the outbox in tmp_path, 30-day sessions and a Secure cookie."""
  update: dict[str, object] = {
    "email_outbox_dir": tmp_path / "outbox",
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
  return app


def read_outbox(directory: Path) -> list[EmailMessage]:
  """Every .eml in the outbox, oldest first."""
  if not directory.exists():
    return []
  paths = sorted(directory.glob("*.eml"), key=lambda path: (path.stat().st_mtime_ns, path.name))
  parser = BytesParser(_class=EmailMessage, policy=policy.default)
  return [parser.parsebytes(path.read_bytes()) for path in paths]


def body(message: EmailMessage) -> str:
  """The plain-text body, decoded."""
  part = message.get_body(preferencelist=("plain",))
  assert isinstance(part, EmailMessage), f"no text/plain part in {message['Subject']!r}"
  content = part.get_content()
  assert isinstance(content, str)
  return content


def link_tokens(message: EmailMessage, settings: Settings) -> list[str]:
  """The tokens of every verification link in the email."""
  pattern = re.escape(settings.app_origin) + r"/verify-email\?token=([A-Za-z0-9_-]+)"
  return re.findall(pattern, body(message))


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
  outbox_dir: Path = settings.email_outbox_dir
  seen = {token for message in read_outbox(outbox_dir) for token in link_tokens(message, settings)}
  response = await client.post(
    REGISTER, json={"email": email, "password": password}, headers={"X-Real-IP": fresh_ip()}
  )
  assert response.status_code == 202, response.text
  new = [
    token
    for message in read_outbox(outbox_dir)
    if message["To"] == email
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
def auth_settings(settings: Settings, tmp_path: Path) -> Settings:
  """The test settings with the outbox in tmp_path (Redis 15 and mieru_test come with them)."""
  return auth_settings_for(settings, tmp_path)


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
def outbox(auth_settings: Settings) -> Callable[[], list[EmailMessage]]:
  """Reads the emails the app has written so far, oldest first."""
  directory: Path = auth_settings.email_outbox_dir
  return lambda: read_outbox(directory)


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
