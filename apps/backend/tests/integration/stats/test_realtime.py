"""current_visitors: the unique visitors with an event in the 5 minutes before now."""

from datetime import UTC, datetime, timedelta

import pytest
from clickhouse_connect.driver.asyncclient import AsyncClient
from tests.factories import insert_events, make_event

from mieru.core.clickhouse import ClickHouse
from mieru.stats.queries import current_visitors

pytestmark = pytest.mark.integration

NOW = datetime(2026, 11, 20, 12, 0, tzinfo=UTC)


def event_at(site_id: int, before: timedelta, **overrides: object) -> dict[str, object]:
  at = NOW - before
  return make_event(site_id, timestamp=at, session_start=at, **overrides)


async def test_realtime_counts_an_event_4_59_before_now(
  reader: ClickHouse, ch: AsyncClient, site_id: int
) -> None:
  await insert_events(ch, [event_at(site_id, timedelta(minutes=4, seconds=59))])

  assert await current_visitors(reader, site_id, now=NOW) == 1


async def test_realtime_does_not_count_an_event_5_01_before_now(
  reader: ClickHouse, ch: AsyncClient, site_id: int
) -> None:
  await insert_events(ch, [event_at(site_id, timedelta(minutes=5, seconds=1))])

  assert await current_visitors(reader, site_id, now=NOW) == 0


async def test_realtime_counts_an_event_exactly_5_minutes_before_now(
  reader: ClickHouse, ch: AsyncClient, site_id: int
) -> None:
  await insert_events(ch, [event_at(site_id, timedelta(minutes=5))])

  assert await current_visitors(reader, site_id, now=NOW) == 1


async def test_realtime_counts_one_visitors_two_events_once(
  reader: ClickHouse, ch: AsyncClient, site_id: int
) -> None:
  await insert_events(
    ch,
    [
      event_at(site_id, timedelta(minutes=3), visitor_id=7, session_id=70),
      event_at(site_id, timedelta(minutes=1), visitor_id=7, session_id=70, name="signup"),
      event_at(site_id, timedelta(minutes=2), visitor_id=8, session_id=80),
      # The same visitor before the window: still one
      event_at(site_id, timedelta(minutes=9), visitor_id=8, session_id=81),
    ],
  )

  assert await current_visitors(reader, site_id, now=NOW) == 2


async def test_realtime_counts_nothing_of_another_site(
  reader: ClickHouse, ch: AsyncClient, site_id: int
) -> None:
  # No test's own site: their ids count up from 100,000
  other = site_id + 1_000_000_000
  await insert_events(
    ch,
    [
      event_at(other, timedelta(minutes=1)),
      event_at(other, timedelta(minutes=2)),
      event_at(site_id, timedelta(minutes=1)),
    ],
  )

  assert await current_visitors(reader, site_id, now=NOW) == 1
  assert await current_visitors(reader, other, now=NOW) == 2


async def test_realtime_is_0_for_a_site_without_events(reader: ClickHouse, site_id: int) -> None:
  assert await current_visitors(reader, site_id, now=NOW) == 0
