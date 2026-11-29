"""Sessions through the writer's cycle, on real Redis and ClickHouse: the check of feature I4.

Each entry's ts is set by the test: the writer measures gaps on event time, so no clock
needs freezing.
"""

from collections.abc import AsyncIterator

import pytest
from clickhouse_connect.driver.asyncclient import AsyncClient
from clickhouse_connect.driver.exceptions import OperationalError
from pydantic import AnyHttpUrl, Secret
from redis.asyncio import Redis
from structlog.testing import capture_logs
from tests.factories import make_entry
from tests.integration.writer.test_consumer import CLICKHOUSE_DOWN, cycle, pending

from mieru.core.clickhouse import ClickHouse
from mieru.core.config import Settings
from mieru.ingest import stream
from mieru.ingest.stream import StreamEntry
from mieru.writer.consumer import ensure_group
from mieru.writer.sessions import (
  SESSION_GAP_MS,
  SESSION_TTL_S,
  SessionRecord,
  session_id,
  session_key,
)

pytestmark = pytest.mark.integration

MINUTE_MS = 60_000
T = 1_795_262_400_000  # 2026-11-21 12:00:00 UTC, in milliseconds since the epoch
MIDNIGHT = 1_795_305_600_000  # 2026-11-22 00:00:00 UTC
GOOGLE = "https://www.google.com/"
YESTERDAYS_VID, TODAYS_VID = 601, 602  # one visitor's ids under the two salts


@pytest.fixture
async def clickhouse(settings: Settings) -> AsyncIterator[ClickHouse]:
  """The writer's lazy client for mieru_test"""
  client = ClickHouse(settings)
  yield client
  await client.close()


async def append(redis_db: Redis, entries: list[StreamEntry]) -> list[str]:
  """Add the entries in order and return their stream ids"""
  return [await stream.append(redis_db, entry) for entry in entries]


async def stored_sessions(ch: AsyncClient, site_id: int) -> list[tuple[int, int, int, str]]:
  """(visitor_id, session_id, session_start in seconds, source) of each row, in time order"""
  result = await ch.query(
    "SELECT visitor_id, session_id, toUnixTimestamp(session_start), source FROM events"
    " WHERE site_id = {site_id:UInt32} ORDER BY timestamp, visitor_id",
    parameters={"site_id": site_id},
  )
  return [(int(row[0]), int(row[1]), int(row[2]), str(row[3])) for row in result.result_rows]


async def session_record(redis_db: Redis, site_id: int, visitor_id: int) -> SessionRecord | None:
  """The visitor's record in Redis, or None"""
  fields = await redis_db.hgetall(session_key(site_id, visitor_id))
  return SessionRecord.from_fields(fields) if fields else None


async def test_events_less_than_30_minutes_apart_are_one_session(
  redis_db: Redis, ch: AsyncClient, clickhouse: ClickHouse, site_id: int
) -> None:
  await ensure_group(redis_db)
  ids = await append(
    redis_db,
    [
      make_entry(site_id, vid=501, ts=T, r=GOOGLE),
      make_entry(site_id, vid=501, ts=T + 10 * MINUTE_MS, u="https://example.com/pricing"),
      make_entry(site_id, vid=501, ts=T + 29 * MINUTE_MS + 59_000, u="https://example.com/a"),
    ],
  )

  assert await cycle(redis_db, clickhouse) == 3

  # The first event's id, start and source on all three
  assert await stored_sessions(ch, site_id) == [(501, session_id(ids[0]), T // 1000, "Google")] * 3


async def test_a_31_minute_gap_starts_a_second_session(
  redis_db: Redis, ch: AsyncClient, clickhouse: ClickHouse, site_id: int
) -> None:
  await ensure_group(redis_db)
  ids = await append(
    redis_db,
    [
      make_entry(site_id, vid=501, ts=T, r=GOOGLE),
      make_entry(site_id, vid=501, ts=T + 31 * MINUTE_MS),
    ],
  )

  assert await cycle(redis_db, clickhouse) == 2

  assert await stored_sessions(ch, site_id) == [
    (501, session_id(ids[0]), T // 1000, "Google"),
    (501, session_id(ids[1]), (T + 31 * MINUTE_MS) // 1000, "Direct"),
  ]


async def test_a_session_continues_across_batches(
  redis_db: Redis, ch: AsyncClient, clickhouse: ClickHouse, site_id: int
) -> None:
  await ensure_group(redis_db)
  first = await append(redis_db, [make_entry(site_id, vid=501, ts=T, r=GOOGLE)])
  assert await cycle(redis_db, clickhouse) == 1

  await append(redis_db, [make_entry(site_id, vid=501, ts=T + 20 * MINUTE_MS)])
  assert await cycle(redis_db, clickhouse) == 1

  assert (
    await stored_sessions(ch, site_id) == [(501, session_id(first[0]), T // 1000, "Google")] * 2
  )


async def test_the_record_holds_the_session_and_outlives_the_gap(
  redis_db: Redis, clickhouse: ClickHouse, site_id: int
) -> None:
  await ensure_group(redis_db)
  ids = await append(
    redis_db,
    [
      make_entry(site_id, vid=501, ts=T, r=GOOGLE, cc="DE"),
      make_entry(site_id, vid=501, ts=T + 5 * MINUTE_MS, cc="DE"),
    ],
  )

  await cycle(redis_db, clickhouse)

  assert await session_record(redis_db, site_id, 501) == SessionRecord(
    sid=session_id(ids[0]),
    start=T,
    last=T + 5 * MINUTE_MS,
    source="Google",
    referrer=GOOGLE,
    utm_source="",
    utm_medium="",
    utm_campaign="",
    cc="DE",
    device="desktop",
    browser="Firefox",
    os="Linux",
  )
  ttl = await redis_db.ttl(session_key(site_id, 501))
  # Longer than the gap: a writer behind its stream still finds the record (decision 55)
  assert SESSION_GAP_MS // 1000 < ttl <= SESSION_TTL_S


async def test_midnight_a_session_crossing_midnight_stays_one(
  redis_db: Redis, ch: AsyncClient, clickhouse: ClickHouse, site_id: int
) -> None:
  await ensure_group(redis_db)
  before = await append(
    redis_db, [make_entry(site_id, vid=YESTERDAYS_VID, ts=MIDNIGHT - 10 * MINUTE_MS, r=GOOGLE)]
  )
  assert await cycle(redis_db, clickhouse) == 1

  # After 00:00 the same visitor has a new id, and ingest sends yesterday's as pvid
  await append(
    redis_db,
    [make_entry(site_id, vid=TODAYS_VID, pvid=YESTERDAYS_VID, ts=MIDNIGHT + 5 * MINUTE_MS)],
  )
  assert await cycle(redis_db, clickhouse) == 1

  sid, start_s = session_id(before[0]), (MIDNIGHT - 10 * MINUTE_MS) // 1000
  assert await stored_sessions(ch, site_id) == [
    (YESTERDAYS_VID, sid, start_s, "Google"),
    (TODAYS_VID, sid, start_s, "Google"),
  ]
  # The record moved to today's key, and yesterday's is gone
  record = await session_record(redis_db, site_id, TODAYS_VID)
  assert record is not None
  assert (record.sid, record.start, record.last) == (
    sid,
    MIDNIGHT - 10 * MINUTE_MS,
    MIDNIGHT + 5 * MINUTE_MS,
  )
  ttl = await redis_db.ttl(session_key(site_id, TODAYS_VID))
  assert SESSION_GAP_MS // 1000 < ttl <= SESSION_TTL_S
  assert await redis_db.exists(session_key(site_id, YESTERDAYS_VID)) == 0


async def test_midnight_within_one_batch_the_session_moves_to_todays_id(
  redis_db: Redis, ch: AsyncClient, clickhouse: ClickHouse, site_id: int
) -> None:
  await ensure_group(redis_db)
  ids = await append(
    redis_db,
    [
      make_entry(site_id, vid=YESTERDAYS_VID, ts=MIDNIGHT - MINUTE_MS),
      make_entry(site_id, vid=TODAYS_VID, pvid=YESTERDAYS_VID, ts=MIDNIGHT + MINUTE_MS),
    ],
  )

  assert await cycle(redis_db, clickhouse) == 2

  sid = session_id(ids[0])
  assert [row[1] for row in await stored_sessions(ch, site_id)] == [sid, sid]
  record = await session_record(redis_db, site_id, TODAYS_VID)
  assert record is not None
  assert record.sid == sid
  assert await redis_db.exists(session_key(site_id, YESTERDAYS_VID)) == 0


async def test_a_failed_insert_writes_no_records_and_the_retry_stores_the_sessions(
  redis_db: Redis, ch: AsyncClient, clickhouse: ClickHouse, settings: Settings, site_id: int
) -> None:
  down = ClickHouse(
    settings.model_copy(update={"clickhouse_url": Secret(AnyHttpUrl(CLICKHOUSE_DOWN))})
  )
  await ensure_group(redis_db)
  ids = await append(
    redis_db,
    [
      make_entry(site_id, vid=701, ts=T),
      make_entry(site_id, vid=702, ts=T + 1_000),
      make_entry(site_id, vid=701, ts=T + 2 * MINUTE_MS),
    ],
  )

  try:
    with pytest.raises(OperationalError):
      await cycle(redis_db, down)
  finally:
    await down.close()
  # Records are written only with the acknowledgement
  assert await redis_db.keys("sess:*") == []
  assert await pending(redis_db) == 3

  # ClickHouse is back: the retry stores the rows with their sessions, and the records
  assert await cycle(redis_db, clickhouse) == 3
  assert await stored_sessions(ch, site_id) == [
    (701, session_id(ids[0]), T // 1000, "Direct"),
    (702, session_id(ids[1]), (T + 1_000) // 1000, "Direct"),
    (701, session_id(ids[0]), T // 1000, "Direct"),
  ]
  records = [await session_record(redis_db, site_id, vid) for vid in (701, 702)]
  assert [record.sid if record else None for record in records] == [
    session_id(ids[0]),
    session_id(ids[1]),
  ]
  assert await pending(redis_db) == 0


async def test_the_batch_log_counts_new_sessions(
  redis_db: Redis, clickhouse: ClickHouse, site_id: int
) -> None:
  await ensure_group(redis_db)
  await append(
    redis_db,
    [
      make_entry(site_id, vid=801, ts=T),
      make_entry(site_id, vid=802, ts=T),
      make_entry(site_id, vid=801, ts=T + MINUTE_MS),
    ],
  )
  with capture_logs() as first:
    await cycle(redis_db, clickhouse)

  await append(redis_db, [make_entry(site_id, vid=801, ts=T + 2 * MINUTE_MS)])
  with capture_logs() as second:
    await cycle(redis_db, clickhouse)

  assert [line["new_sessions"] for line in first if line["event"] == "batch_inserted"] == [2]
  assert [line["new_sessions"] for line in second if line["event"] == "batch_inserted"] == [0]
