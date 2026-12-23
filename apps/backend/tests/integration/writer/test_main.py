"""python -m mieru.writer as Docker runs it: a process of its own, stopped by a signal."""

import asyncio
import signal
from functools import partial

import pytest
from clickhouse_connect.driver.asyncclient import AsyncClient
from redis.asyncio import Redis
from tests.factories import count_events, make_entry
from tests.integration.conftest import entry_point, eventually, stop
from tests.integration.writer.conftest import T, cycle, pending

from mieru.core.clickhouse import ClickHouse
from mieru.core.config import Settings
from mieru.ingest import stream
from mieru.ingest.stream import STREAM
from mieru.writer.consumer import GROUP, ensure_group
from mieru.writer.sessions import SessionRecord, session_id, session_key

pytestmark = [pytest.mark.integration, pytest.mark.slow]

writer = partial(entry_point, "mieru.writer")


async def sessions_of(ch: AsyncClient, site_id: int) -> list[tuple[int, int, int, int]]:
  """(visitor_id, session_id, page views, events) per session, its partial rows combined"""
  result = await ch.query(
    "SELECT any(visitor_id), session_id, sum(pageviews), sum(events) FROM sessions"
    " WHERE site_id = {site_id:UInt32} GROUP BY session_id, session_start",
    parameters={"site_id": site_id},
  )
  return sorted((int(row[0]), int(row[1]), int(row[2]), int(row[3])) for row in result.result_rows)


async def session_ids_in_events(ch: AsyncClient, site_id: int) -> dict[int, list[int]]:
  """Each visitor's distinct session ids in events"""
  result = await ch.query(
    "SELECT visitor_id, arraySort(groupUniqArray(session_id)) FROM events"
    " WHERE site_id = {site_id:UInt32} GROUP BY visitor_id",
    parameters={"site_id": site_id},
  )
  return {int(row[0]): [int(sid) for sid in row[1]] for row in result.result_rows}


async def test_sigterm_stores_the_batch_being_collected(
  settings: Settings, redis_db: Redis, ch: AsyncClient, site_id: int
) -> None:
  await ensure_group(redis_db)
  for _ in range(3):
    await stream.append(redis_db, make_entry(site_id))

  # A 10 s flush: the batch is still being collected when the signal comes
  async with writer(settings, WRITER_FLUSH_MS="10000") as process:

    async def batch_read() -> bool:
      summary = await redis_db.xpending(STREAM, GROUP)
      return int(summary["pending"]) == 3

    await eventually(batch_read, timeout_s=15)
    log = await stop(process)

  assert process.returncode == 0, log
  assert "shutdown_complete" in log
  assert await count_events(ch, site_id) == 3
  assert await redis_db.xlen(STREAM) == 0


async def test_an_idle_writer_stops_on_sigterm(settings: Settings, redis_db: Redis) -> None:
  async with writer(settings) as process:

    async def started() -> bool:
      # The writer creates the group just after it starts handling signals
      return bool(await redis_db.exists(STREAM))

    await eventually(started, timeout_s=15)
    log = await stop(process)

  assert process.returncode == 0, log
  assert "shutdown_complete" in log


async def test_no_redis_no_start(settings: Settings) -> None:
  async with writer(settings, REDIS_URL="redis://127.0.0.1:1/15") as process:
    async with asyncio.timeout(30):
      _stdout, stderr = await process.communicate()

  assert process.returncode == 1
  assert "startup_complete" not in stderr.decode()


async def test_a_crash_after_the_insert_stores_each_event_once(
  settings: Settings, redis_db: Redis, ch: AsyncClient, site_id: int
) -> None:
  await ensure_group(redis_db)
  # Two visitors and four events in one batch: three page views and a custom event
  first, second = make_entry(site_id, ts=T), make_entry(site_id, ts=T + 1_000)
  ids = [
    await stream.append(redis_db, entry)
    for entry in [
      first,
      second,
      make_entry(site_id, vid=first.vid, ts=T + 60_000, u="https://example.com/pricing"),
      make_entry(
        site_id, vid=first.vid, ts=T + 90_000, n="signup", u="https://example.com/pricing"
      ),
    ]
  ]

  # The writer inserts the batch, then kills itself before the acknowledgement
  async with writer(
    settings, WRITER_TEST_CRASH_AFTER_INSERT="true", WRITER_FLUSH_MS="200"
  ) as process:
    async with asyncio.timeout(30):
      _stdout, stderr = await process.communicate()
  log = stderr.decode()
  assert process.returncode == -signal.SIGKILL, log
  assert "crash_after_insert" in log
  assert await count_events(ch, site_id) == 4
  assert await pending(redis_db) == 4
  assert await redis_db.keys("sess:*") == []

  # A restarted writer reads the pending batch first and inserts it again, same token
  async with writer(settings, WRITER_FLUSH_MS="200") as process:

    async def stream_empty() -> bool:
      return int(await redis_db.xlen(STREAM)) == 0

    await eventually(stream_empty, timeout_s=15)
    log = await stop(process)
  assert process.returncode == 0, log

  # Each event once, and each session once: page views and events are not doubled
  first_sid, second_sid = session_id(ids[0]), session_id(ids[1])
  assert await count_events(ch, site_id) == 4
  assert await sessions_of(ch, site_id) == sorted(
    [(first.vid, first_sid, 2, 3), (second.vid, second_sid, 1, 1)]
  )
  assert await session_ids_in_events(ch, site_id) == {
    first.vid: [first_sid],
    second.vid: [second_sid],
  }
  # The records written with the acknowledgement hold the ids ClickHouse holds
  for vid, sid in [(first.vid, first_sid), (second.vid, second_sid)]:
    fields = await redis_db.hgetall(session_key(site_id, vid))
    assert fields, vid
    assert SessionRecord.from_fields(fields).sid == sid

  # A later event of the first visitor joins its session
  await stream.append(redis_db, make_entry(site_id, vid=first.vid, ts=T + 5 * 60_000))
  clickhouse = ClickHouse(settings)
  try:
    assert await cycle(redis_db, clickhouse) == 1
  finally:
    await clickhouse.close()
  assert await session_ids_in_events(ch, site_id) == {
    first.vid: [first_sid],
    second.vid: [second_sid],
  }
  assert await sessions_of(ch, site_id) == sorted(
    [(first.vid, first_sid, 3, 4), (second.vid, second_sid, 1, 1)]
  )
