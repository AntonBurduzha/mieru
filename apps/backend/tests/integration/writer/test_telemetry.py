"""The writer's telemetry (T29): the batch size, the insert's duration and failures, a
writer.batch span per non-empty batch, and the stream's length and age from watch_stream.

Every test shares the one in-memory provider of tests/conftest.py. Its metrics are
cumulative, so each test reads a value before the action and compares after it.
"""

import asyncio
from collections.abc import AsyncIterator
from contextlib import suppress
from datetime import UTC, datetime

import pytest
import time_machine
from opentelemetry.sdk.metrics.export import HistogramDataPoint
from opentelemetry.sdk.trace import ReadableSpan
from pydantic import AnyHttpUrl, Secret
from redis.asyncio import Redis
from structlog.testing import capture_logs
from tests.conftest import TelemetryProbe
from tests.factories import make_entry
from tests.integration.conftest import eventually

from mieru.core.clickhouse import ClickHouse
from mieru.core.config import Settings
from mieru.core.telemetry import HISTOGRAM_BUCKETS
from mieru.ingest import stream
from mieru.ingest.stream import STREAM
from mieru.writer.consumer import ensure_group, run_forever, run_once, watch_stream

pytestmark = pytest.mark.integration

BATCH_SIZE = "mieru.writer.batch_size"
INSERT_DURATION = "mieru.writer.insert.duration"
INSERT_FAILURES = "mieru.writer.insert.failures"
STREAM_LENGTH = "mieru.stream.length"
STREAM_AGE = "mieru.stream.oldest_age"
# Nothing listens on port 1, so every connection is refused at once
CLICKHOUSE_DOWN = "http://mieru:mieru@127.0.0.1:1/mieru_test"
NOW = datetime(2026, 11, 2, 12, 0, 0, tzinfo=UTC)
NOW_MS = int(NOW.timestamp() * 1000)


@pytest.fixture
async def clickhouse(settings: Settings) -> AsyncIterator[ClickHouse]:
  """The writer's lazy client for mieru_test"""
  client = ClickHouse(settings)
  yield client
  await client.close()


async def cycle(redis_db: Redis, clickhouse: ClickHouse) -> int:
  """One writer cycle with fast settings, and no stop request"""
  return await run_once(redis_db, clickhouse, batch_max=100, flush_ms=100, stop=asyncio.Event())


def histogram_sum(telemetry: TelemetryProbe, name: str) -> float:
  return sum(point.sum for point in telemetry.points(name) if isinstance(point, HistogramDataPoint))


def batch_spans(telemetry: TelemetryProbe) -> list[ReadableSpan]:
  return [span for span in telemetry.spans() if span.name == "writer.batch"]


async def test_batch_metrics_and_span(
  telemetry: TelemetryProbe, redis_db: Redis, clickhouse: ClickHouse, site_id: int
) -> None:
  await ensure_group(redis_db)
  for _ in range(3):
    await stream.append(redis_db, make_entry(site_id))
  sizes, rows, inserts = (
    telemetry.total(BATCH_SIZE),
    histogram_sum(telemetry, BATCH_SIZE),
    telemetry.total(INSERT_DURATION),
  )

  assert await cycle(redis_db, clickhouse) == 3

  assert telemetry.total(BATCH_SIZE) - sizes == 1
  assert histogram_sum(telemetry, BATCH_SIZE) - rows == 3
  assert telemetry.total(INSERT_DURATION) - inserts == 1
  for name in (BATCH_SIZE, INSERT_DURATION):
    bounds = {
      tuple(point.explicit_bounds)
      for point in telemetry.points(name)
      if isinstance(point, HistogramDataPoint)
    }
    assert bounds == {tuple(float(bound) for bound in HISTOGRAM_BUCKETS[name])}
  spans = batch_spans(telemetry)
  assert [(span.attributes or {}).get("rows") for span in spans] == [3]
  assert [(span.attributes or {}).get("invalid") for span in spans] == [0]

  # A batch with an invalid entry: the span counts it apart from the rows
  await stream.append(redis_db, make_entry(site_id))
  await redis_db.xadd(STREAM, {"v": "1", "site_id": str(site_id)})
  await stream.append(redis_db, make_entry(site_id))
  telemetry.exporter.clear()

  assert await cycle(redis_db, clickhouse) == 2

  spans = batch_spans(telemetry)
  assert [dict(span.attributes or {}) for span in spans] == [{"rows": 2, "invalid": 1}]

  # An empty read is no batch: no size, no span
  telemetry.exporter.clear()
  sizes = telemetry.total(BATCH_SIZE)

  assert await cycle(redis_db, clickhouse) == 0

  assert telemetry.total(BATCH_SIZE) == sizes
  assert batch_spans(telemetry) == []


async def test_insert_failure_counted(
  telemetry: TelemetryProbe, redis_db: Redis, settings: Settings, site_id: int
) -> None:
  down = ClickHouse(
    settings.model_copy(update={"clickhouse_url": Secret(AnyHttpUrl(CLICKHOUSE_DOWN))})
  )
  await ensure_group(redis_db)
  for _ in range(2):
    await stream.append(redis_db, make_entry(site_id))
  failures = telemetry.total(INSERT_FAILURES)
  stop = asyncio.Event()

  with capture_logs() as logs:
    task = asyncio.create_task(run_forever(redis_db, down, batch_max=100, flush_ms=100, stop=stop))
    try:

      async def failed() -> bool:
        # The first failed cycle then pauses 1 s, so the stop below lands before a retry
        return task.done() or any(line["event"] == "batch_failed" for line in logs)

      await eventually(failed)
    finally:
      stop.set()
      # The stop ends run_forever's pause before its retry
      async with asyncio.timeout(2):
        await task
  await down.close()

  failed_cycles = [line for line in logs if line["event"] == "batch_failed"]
  assert len(failed_cycles) == 1
  # One count per failed cycle
  assert telemetry.total(INSERT_FAILURES) - failures == 1


async def test_watch_stream_records_length_and_age(
  telemetry: TelemetryProbe, redis_db: Redis, site_id: int
) -> None:
  # Ids of our own, so the oldest entry is a known 42 s older than the frozen clock
  ids = [f"{NOW_MS - 42_000}-0", f"{NOW_MS - 41_000}-0", f"{NOW_MS - 1_000}-0"]
  for entry_id in ids:
    fields = make_entry(site_id).to_fields()
    await redis_db.xadd(STREAM, {key: value for key, value in fields.items()}, id=entry_id)
  stop = asyncio.Event()

  def reading() -> tuple[float, float]:
    return telemetry.total(STREAM_LENGTH), telemetry.total(STREAM_AGE)

  # time-machine freezes the wall clock mieru.core.clock reads; asyncio keeps the monotonic one
  with time_machine.travel(NOW, tick=False):
    task = asyncio.create_task(watch_stream(redis_db, stop=stop, interval_s=0.05))
    try:

      async def recorded(expected: tuple[float, float]) -> bool:
        return task.done() or reading() == expected

      # A wait that times out still reaches the assert, which shows the reading
      with suppress(TimeoutError):
        await eventually(lambda: recorded((3, 42)))
      assert reading() == (3, 42)

      # The writer stores the oldest entry: the next reading follows
      await redis_db.xdel(STREAM, ids[0])
      with suppress(TimeoutError):
        await eventually(lambda: recorded((2, 41)))
      assert reading() == (2, 41)
    finally:
      stop.set()
      # The same stop event as run_forever's ends the watch too
      async with asyncio.timeout(1):
        await task
