"""Writer fixtures: the writer's own ClickHouse client, one that can't connect, and one cycle."""

import asyncio
from collections.abc import AsyncIterator

import pytest
from pydantic import AnyHttpUrl, Secret
from redis.asyncio import Redis

from mieru.core.clickhouse import ClickHouse
from mieru.core.config import Settings
from mieru.ingest import stream
from mieru.ingest.stream import STREAM, StreamEntry
from mieru.writer.consumer import GROUP, run_once

T = 1_795_262_400_000  # 2026-11-21 12:00:00 UTC, in milliseconds since the epoch
# Nothing listens on port 1, so every connection is refused at once
CLICKHOUSE_DOWN = "http://mieru:mieru@127.0.0.1:1/mieru_test"


@pytest.fixture
async def clickhouse(settings: Settings) -> AsyncIterator[ClickHouse]:
  """The writer's lazy client for mieru_test"""
  client = ClickHouse(settings)
  yield client
  await client.close()


def clickhouse_down(settings: Settings) -> ClickHouse:
  """A writer's client whose every insert is refused"""
  return ClickHouse(
    settings.model_copy(update={"clickhouse_url": Secret(AnyHttpUrl(CLICKHOUSE_DOWN))})
  )


async def cycle(
  redis_db: Redis, clickhouse: ClickHouse, *, batch_max: int = 100, flush_ms: int = 100
) -> int:
  """One writer cycle with fast settings, and no stop request"""
  return await run_once(
    redis_db, clickhouse, batch_max=batch_max, flush_ms=flush_ms, stop=asyncio.Event()
  )


async def append(redis_db: Redis, entries: list[StreamEntry]) -> list[str]:
  """Add the entries in order and return their stream ids"""
  return [await stream.append(redis_db, entry) for entry in entries]


async def pending(redis_db: Redis) -> int:
  summary = await redis_db.xpending(STREAM, GROUP)
  return int(summary["pending"])
