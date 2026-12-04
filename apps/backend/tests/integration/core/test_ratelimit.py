"""hit(): INCR and EXPIRE NX in one pipeline, against real Redis (database 15).

It needs Redis, so it carries the integration marker and stays out of the fast loop.
"""

from collections.abc import AsyncIterator

import pytest
from pydantic import RedisDsn, Secret
from redis.asyncio import Redis

from mieru.core import redis
from mieru.core.config import get_settings
from mieru.core.ratelimit import hit

pytestmark = pytest.mark.integration


@pytest.fixture
async def redis_15() -> AsyncIterator[Redis]:
  """Redis database 15, emptied first: the developer's Redis URL with its database swapped."""
  base = get_settings()
  url = str(base.redis_url.get_secret_value()).rsplit("/", 1)[0] + "/15"
  client = redis.connect(base.model_copy(update={"redis_url": Secret(RedisDsn(url))}))
  await client.flushdb()
  yield client
  await client.aclose()


async def test_hit_returns_the_count_so_far(redis_15: Redis) -> None:
  counts = [await hit(redis_15, "rl:test:counted", window_s=60) for _ in range(3)]

  assert counts == [1, 2, 3]
  assert await redis_15.get("rl:test:counted") == "3"


async def test_hit_sets_the_window_on_the_first_call(redis_15: Redis) -> None:
  await hit(redis_15, "rl:test:window", window_s=60)

  assert 0 < await redis_15.ttl("rl:test:window") <= 60


async def test_hit_never_moves_the_window(redis_15: Redis) -> None:
  await hit(redis_15, "rl:test:fixed", window_s=60)
  # A later call with a longer window must leave the first expiry alone (EXPIRE NX)
  await hit(redis_15, "rl:test:fixed", window_s=3600)

  assert 0 < await redis_15.ttl("rl:test:fixed") <= 60


async def test_hit_counts_each_key_apart(redis_15: Redis) -> None:
  await hit(redis_15, "rl:test:one", window_s=60)
  await hit(redis_15, "rl:test:one", window_s=60)

  assert await hit(redis_15, "rl:test:two", window_s=60) == 1
