import hashlib
from collections.abc import AsyncIterator
from typing import Annotated

from fastapi import Cookie, Depends, Request
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from mieru.core.clickhouse import ClickHouse
from mieru.core.config import Settings
from mieru.core.email import Mailer
from mieru.services.auth import CurrentSession, authenticate

SESSION_COOKIE = "mieru_session"


async def get_session(request: Request) -> AsyncIterator[AsyncSession]:
  """A database session for one request, closed after it. Tests replace this dependency."""
  async with request.app.state.sessionmaker() as session:
    yield session


def get_redis(request: Request) -> Redis:
  """The app's Redis client."""
  redis: Redis = request.app.state.redis
  return redis


def get_clickhouse(request: Request) -> ClickHouse:
  """The app's ClickHouse client, connected on first use."""
  clickhouse: ClickHouse = request.app.state.clickhouse
  return clickhouse


def get_mailer(request: Request) -> Mailer:
  """The app's mailer: the outbox for now."""
  mailer: Mailer = request.app.state.mailer
  return mailer


def get_app_settings(request: Request) -> Settings:
  """The settings the app was built with."""
  settings: Settings = request.app.state.settings
  return settings


def client_key(request: Request) -> str:
  """A short hash of the caller's IP, for the limiter keys; the raw IP goes no further."""
  # X-Real-IP is set by Caddy; without Caddy (a local run) the TCP peer is the caller
  ip = request.headers.get("x-real-ip") or (request.client.host if request.client else "")
  return hashlib.sha256(ip.encode()).hexdigest()[:16]


DbSession = Annotated[AsyncSession, Depends(get_session)]
RedisClient = Annotated[Redis, Depends(get_redis)]
ClickHouseDep = Annotated[ClickHouse, Depends(get_clickhouse)]
MailerDep = Annotated[Mailer, Depends(get_mailer)]
AppSettings = Annotated[Settings, Depends(get_app_settings)]
ClientKey = Annotated[str, Depends(client_key)]
# Only the cookie: a token in the query string or a header is never read
SessionToken = Annotated[str | None, Cookie(alias=SESSION_COOKIE)]


async def current_session(
  session: DbSession, redis: RedisClient, token: SessionToken = None
) -> CurrentSession:
  """The caller's session; 401 unauthorized without a valid cookie."""
  return await authenticate(session, redis, token)


CurrentUser = Annotated[CurrentSession, Depends(current_session)]
