"""The stats cache: one Redis string per answer, under a hash of the query that made it.

A range still receiving data is kept 30 s, as the dashboard polls; one that ended long
enough ago is kept a day, since nothing can change it any more (decision 70).
"""

import hashlib
import json
import time
from collections.abc import Awaitable, Callable, Mapping
from datetime import datetime, timedelta
from typing import Final, Literal

from opentelemetry import metrics
from pydantic import BaseModel
from redis.asyncio import Redis

PREFIX: Final = "cache:stats:"
# Part of every key: raise it when an answer's shape changes, so a deploy never reads an
# answer the old code stored
CACHE_VERSION = 1

RECENT_TTL_S: Final = 30
PAST_TTL_S: Final = 86_400
REALTIME_TTL_S: Final = 10
# A range counts as past this long after its end. Visits that started in it have ended by
# then (the writer keeps a visit 2 h), and a lagging writer has caught up
SETTLED: Final = timedelta(hours=2)

# The query's label: four values, so the series stay countable
type StatsKind = Literal["aggregate", "timeseries", "breakdown", "realtime"]

meter = metrics.get_meter(__name__)
cache_counter = meter.create_counter("mieru.stats.cache", description="Stats answers, hit or miss")
query_duration = meter.create_histogram(
  "mieru.stats.query.duration", unit="s", description="Stats query duration on a miss, by kind"
)


def start_cache_counter() -> None:
  """Export both results from startup, so the first hit and the first miss are increases."""
  for result in ("hit", "miss"):
    cache_counter.add(0, {"result": result})


def stats_key(kind: str, site_id: int, parts: Mapping[str, object]) -> str:
  """The key of one answer: the prefix and a SHA-256 of the query, so no value shows in it."""
  query = dict(parts)
  filters = query.get("filters")
  if isinstance(filters, list):
    # source==A;country==B and country==B;source==A are one query
    query["filters"] = sorted(filters)
  text = json.dumps(
    {"v": CACHE_VERSION, "kind": kind, "site_id": site_id, "parts": query},
    sort_keys=True,
    separators=(",", ":"),
    default=str,
  )
  return PREFIX + hashlib.sha256(text.encode()).hexdigest()


def range_ttl(end: datetime, now: datetime) -> int:
  """Seconds to keep the answer for a range ending (exclusive) at end."""
  return PAST_TTL_S if end <= now - SETTLED else RECENT_TTL_S


async def cached[M: BaseModel](
  redis: Redis,
  key: str,
  ttl_s: int,
  model: type[M],
  compute: Callable[[], Awaitable[M]],
  *,
  kind: StatsKind,
) -> M:
  """The stored answer, or a fresh one, stored for ttl_s seconds.

  A failed compute stores nothing, so a 503 is never served from the cache. A Redis error
  propagates, as it does everywhere in the api. Counts the hit or the miss, and times
  compute under kind on a miss.
  """
  stored = await redis.get(key)
  if stored is not None:
    cache_counter.add(1, {"result": "hit"})
    return model.model_validate_json(stored)
  cache_counter.add(1, {"result": "miss"})
  started = time.perf_counter()
  try:
    answer = await compute()
  finally:
    # A failed or timed-out query is timed too: it is the slow answer the alert is for
    query_duration.record(time.perf_counter() - started, {"kind": kind})
  await redis.set(key, answer.model_dump_json(), ex=ttl_s)
  return answer
