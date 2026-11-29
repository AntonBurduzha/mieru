"""The sessions table, and the view that fills it from each insert into events."""

from datetime import UTC, datetime, timedelta

import pytest
from clickhouse_connect.driver.asyncclient import AsyncClient
from tests.factories import insert_events, make_event

pytestmark = pytest.mark.integration

COLUMNS = [
  ("site_id", "UInt32"),
  ("session_start", "DateTime('UTC')"),
  ("session_id", "UInt64"),
  ("visitor_id", "SimpleAggregateFunction(any, UInt64)"),
  ("last_seen", "SimpleAggregateFunction(max, DateTime('UTC'))"),
  ("pageviews", "SimpleAggregateFunction(sum, UInt64)"),
  ("events", "SimpleAggregateFunction(sum, UInt64)"),
  ("entry_page", "AggregateFunction(argMin, String, DateTime('UTC'))"),
  ("exit_page", "AggregateFunction(argMax, String, DateTime('UTC'))"),
  ("source", "SimpleAggregateFunction(any, LowCardinality(String))"),
  ("referrer", "SimpleAggregateFunction(any, String)"),
  ("utm_source", "SimpleAggregateFunction(any, LowCardinality(String))"),
  ("utm_medium", "SimpleAggregateFunction(any, LowCardinality(String))"),
  ("utm_campaign", "SimpleAggregateFunction(any, LowCardinality(String))"),
  ("country", "SimpleAggregateFunction(any, LowCardinality(FixedString(2)))"),
  ("device", "SimpleAggregateFunction(any, LowCardinality(String))"),
  ("browser", "SimpleAggregateFunction(any, LowCardinality(String))"),
  ("os", "SimpleAggregateFunction(any, LowCardinality(String))"),
]
START = datetime(2026, 11, 21, 12, 0, tzinfo=UTC)
SESSION_ID = 9_001
VISITOR_ID = 77


def later(seconds: int) -> datetime:
  return START + timedelta(seconds=seconds)


async def test_sessions_has_the_columns_and_types_of_the_spec(ch: AsyncClient) -> None:
  result = await ch.query(
    "SELECT name, type FROM system.columns"
    " WHERE database = currentDatabase() AND table = 'sessions' ORDER BY position"
  )
  assert [tuple(row) for row in result.result_rows] == COLUMNS


async def test_sessions_is_split_by_month_and_sorted_by_site_first(ch: AsyncClient) -> None:
  result = await ch.query(
    "SELECT engine, partition_key, sorting_key, create_table_query FROM system.tables"
    " WHERE database = currentDatabase() AND name = 'sessions'"
  )
  assert len(result.result_rows) == 1, "no sessions table"
  engine, partition_key, sorting_key, create_query = result.result_rows[0]
  assert engine == "AggregatingMergeTree"
  assert partition_key == "toYYYYMM(session_start)"
  assert sorting_key == "site_id, session_start, session_id"
  # A retried insert into events reaches the view again; this window drops it in sessions
  assert "non_replicated_deduplication_window = 1000" in create_query


async def test_a_materialized_view_feeds_sessions_from_events(ch: AsyncClient) -> None:
  result = await ch.query(
    "SELECT name, engine FROM system.tables"
    " WHERE database = currentDatabase() AND name = 'sessions_mv'"
  )
  assert [tuple(row) for row in result.result_rows] == [("sessions_mv", "MaterializedView")]


async def test_a_session_inserted_in_two_blocks_reads_back_as_one(
  ch: AsyncClient, site_id: int
) -> None:
  # Every event of a session carries its id, start and first touch, as the writer copies them
  session: dict[str, object] = {
    "session_id": SESSION_ID,
    "session_start": START,
    "visitor_id": VISITOR_ID,
    "source": "Google",
    "referrer": "https://www.google.com/",
  }
  # The later block first: partial rows merge in any order
  await insert_events(
    ch,
    [
      make_event(site_id, timestamp=later(30), pathname="/docs", **session),
      # A custom event: counted, and the latest event, but no exit page
      make_event(site_id, timestamp=later(40), name="signup", pathname="/signup", **session),
    ],
  )
  await insert_events(
    ch,
    [
      make_event(site_id, timestamp=START, pathname="/", **session),
      make_event(site_id, timestamp=later(10), pathname="/pricing", **session),
    ],
  )

  result = await ch.query(
    "SELECT session_id, any(visitor_id), sum(pageviews), sum(events),"
    " argMinMerge(entry_page), argMaxMerge(exit_page), toUnixTimestamp(max(last_seen)),"
    " any(source) FROM sessions WHERE site_id = {site_id:UInt32}"
    " GROUP BY session_id, session_start",
    parameters={"site_id": site_id},
  )

  assert [tuple(row) for row in result.result_rows] == [
    (SESSION_ID, VISITOR_ID, 3, 4, "/", "/docs", int(later(40).timestamp()), "Google")
  ]


async def test_rows_without_a_session_stay_out_of_sessions(ch: AsyncClient, site_id: int) -> None:
  # session_id 0: rows from a writer older than sessions
  await insert_events(
    ch,
    [
      make_event(site_id, session_id=0),
      make_event(site_id, session_id=0, name="signup"),
      make_event(site_id, session_id=SESSION_ID),
    ],
  )

  in_events = await ch.query(
    "SELECT count() FROM events WHERE site_id = {site_id:UInt32}", parameters={"site_id": site_id}
  )
  in_sessions = await ch.query(
    "SELECT session_id, sum(pageviews), sum(events) FROM sessions"
    " WHERE site_id = {site_id:UInt32} GROUP BY session_id, session_start",
    parameters={"site_id": site_id},
  )
  assert in_events.result_rows[0][0] == 3
  assert [tuple(row) for row in in_sessions.result_rows] == [(SESSION_ID, 1, 1)]
