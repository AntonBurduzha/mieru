from redis.asyncio import Redis


async def hit(redis: Redis, key: str, *, window_s: int) -> int:
  """Count one attempt under key, and return the count so far in its window.

  The first call sets the window's expiry; NX keeps later calls from moving it.
  """
  async with redis.pipeline(transaction=False) as pipe:
    pipe.incr(key)
    pipe.expire(key, window_s, nx=True)
    count, _ = await pipe.execute()
  return int(count)
