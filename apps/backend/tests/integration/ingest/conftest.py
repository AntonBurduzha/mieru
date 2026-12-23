"""Ingest fixtures: the app on Redis 15, its caches loaded from the test's session, and the
helpers the ingest tests share: an event body, a post as the tracker sends it, the stream's
entries, and a Redis that refuses every call."""

import json
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from typing import cast

import httpx
import pytest
from fastapi import FastAPI
from pydantic import RedisDsn, Secret
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession
from tests.integration.conftest import serve

from mieru.core import clock, redis
from mieru.core.config import Settings
from mieru.ingest.app import create_app
from mieru.ingest.delivery import Delivery
from mieru.ingest.refresh import refresh_once
from mieru.ingest.stream import STREAM, StreamEntry

Refresh = Callable[[], Awaitable[None]]

NOON = datetime(2026, 11, 14, 12, 0, tzinfo=UTC)
BROWSER = "Mozilla/5.0 (X11; Linux x86_64; rv:140.0) Gecko/20100101 Firefox/140.0"
CURL = "curl/8.7.1"
EVENT_ROUTE = "/api/event"
# Port 1 has nothing listening: every call is refused at once
DEAD_REDIS_URL = "redis://127.0.0.1:1/0"


@pytest.fixture
def ingest_app(settings: Settings) -> FastAPI:
  return create_app(settings)


@pytest.fixture
async def client(ingest_app: FastAPI, redis_db: Redis) -> AsyncIterator[httpx.AsyncClient]:
  """A client for the ingest app, started after Redis was emptied"""
  async with serve(ingest_app) as client:
    yield client


async def load_caches(app: FastAPI, db_session: AsyncSession) -> None:
  """Reload the app's caches from the test's session.

  The app's own engine can't see rows the test hasn't committed, so a test that adds a
  site loads them before posting.
  """
  await refresh_once(db_session, app.state.sites, app.state.salts, today=clock.today())


@pytest.fixture
def refresh(ingest_app: FastAPI, db_session: AsyncSession) -> Refresh:
  """load_caches() for the ingest_app fixture's app."""
  return lambda: load_caches(ingest_app, db_session)


def event(domain: str, **fields: object) -> bytes:
  return json.dumps({"n": "pageview", "d": domain, "u": f"https://{domain}/"} | fields).encode()


async def post_event(
  client: httpx.AsyncClient,
  body: bytes,
  *,
  ip: str,
  user_agent: str = BROWSER,
  path: str = EVENT_ROUTE,
  **headers: str,
) -> httpx.Response:
  """Post the body as the tracker does; each file binds its own ip with functools.partial."""
  # Content-Type as the tracker sends it: text/plain needs no CORS preflight. X-Real-IP as
  # Caddy sets it
  base = {"Content-Type": "text/plain", "User-Agent": user_agent, "X-Real-IP": ip}
  return await client.post(path, content=body, headers=base | headers)


async def stream_fields(redis_db: Redis) -> list[dict[str, str]]:
  """The fields of every entry in the stream, oldest first"""
  # The client decodes responses, so ids, keys and values are all str
  rows = cast(list[tuple[str, dict[str, str]]], await redis_db.xrange(STREAM))
  return [fields for _id, fields in rows]


async def stream_entries(redis_db: Redis) -> list[StreamEntry]:
  return [StreamEntry.from_fields(fields) for fields in await stream_fields(redis_db)]


def dead_redis(settings: Settings) -> Redis:
  return redis.connect(settings.model_copy(update={"redis_url": Secret(RedisDsn(DEAD_REDIS_URL))}))


@asynccontextmanager
async def redis_down(delivery: Delivery, settings: Settings) -> AsyncIterator[None]:
  """Point the delivery at a Redis that refuses every call; give the working one back after."""
  dead = dead_redis(settings)
  working, delivery.redis = delivery.redis, dead
  try:
    yield
  finally:
    delivery.redis = working
    await dead.aclose()
