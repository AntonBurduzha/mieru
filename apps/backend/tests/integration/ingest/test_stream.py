from datetime import UTC, datetime

import pytest
from redis.asyncio import Redis

from mieru.ingest import stream

pytestmark = pytest.mark.integration

# The pipeline tests' instant (T25), and the same instant in milliseconds
NOON = datetime(2026, 12, 15, 12, 0, tzinfo=UTC)
NOON_MS = 1_797_336_000_000


async def add_entry(redis: Redis, ms: int) -> None:
  """An entry whose id's millisecond part is ms: the age is read from the id"""
  await redis.xadd(stream.STREAM, {"n": "pageview"}, id=f"{ms}-0")


async def test_backlog_of_an_empty_stream_is_zero_long_and_zero_old(redis_db: Redis) -> None:
  assert await stream.backlog(redis_db, now=NOON) == (0, 0)


async def test_backlog_is_the_length_and_the_oldest_entry_age(redis_db: Redis) -> None:
  await add_entry(redis_db, NOON_MS - 31_000)
  await add_entry(redis_db, NOON_MS - 2_000)
  await add_entry(redis_db, NOON_MS - 1_000)

  # The age is the oldest entry's, not the newest's
  assert await stream.backlog(redis_db, now=NOON) == (3, 31)


async def test_backlog_age_of_an_entry_ahead_of_the_clock_is_zero(redis_db: Redis) -> None:
  # Redis's clock and the caller's disagree: never a negative age
  await add_entry(redis_db, NOON_MS + 5_000)

  assert await stream.backlog(redis_db, now=NOON) == (1, 0)
