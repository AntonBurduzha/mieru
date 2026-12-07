"""Stats fixtures: the reader client on mieru_test, seeded rows, and their answers in plain Python.

expected_metrics() follows the spec's definitions directly, row by row, so it shares no code
with the queries it checks. With 1,500 rows, uniq() is exact (it counts exactly up to 65,536).
"""

from collections import defaultdict
from collections.abc import AsyncIterator, Callable, Sequence
from datetime import UTC, datetime

import pytest
from clickhouse_connect.driver.asyncclient import AsyncClient

from mieru.core.clickhouse import ClickHouse
from mieru.core.config import Settings
from mieru.writer.enrich import EventRow
from mieru.writer.inserter import insert_rows

# The seeded traffic: 1,500 events in the 10 UTC days before SEED_END, from a fixed seed
SEED_EVENTS = 1500
SEED_DAYS = 10
SEED_END = datetime(2026, 11, 21, tzinfo=UTC)
SEED = 18


@pytest.fixture
async def reader(settings: Settings, ch_test_database: datetime) -> AsyncIterator[ClickHouse]:
  """The client the stats code and the api read through: ClickHouse(settings, reader=True)."""
  clickhouse = ClickHouse(settings, reader=True)
  yield clickhouse
  await clickhouse.close()


@pytest.fixture
async def seeded(ch: AsyncClient, site_id: int) -> list[EventRow]:
  """The seed's rows for this test's site, stored in mieru_test; returns them."""
  # Imported here, so test_reader.py still collects while the seed tool doesn't exist
  from mieru.tools.seed import generate

  rows = generate(site_id, events=SEED_EVENTS, days=SEED_DAYS, end=SEED_END, seed=SEED)
  await insert_rows(ch, rows, token=f"stats-seeded-{site_id}")
  return rows


def everything(_row: EventRow) -> bool:
  return True


def expected_metrics(
  rows: Sequence[EventRow],
  start: datetime,
  end: datetime,
  *,
  where: Callable[[EventRow], bool] = everything,
  page: str | None = None,
) -> dict[str, int]:
  """The six metrics for [start, end), from the rows alone.

  where is a filter on a session column, which every row of a session shares. page keeps the
  events on that path, and the visits with a page view of it in [start, end).
  """
  in_bounds = [row for row in rows if start <= row.timestamp < end]
  matching = [row for row in in_bounds if where(row) and (page is None or row.pathname == page)]

  sessions: dict[int, list[EventRow]] = defaultdict(list)
  for row in rows:
    sessions[row.session_id].append(row)
  visits = []
  for session_rows in sessions.values():
    first = session_rows[0]
    # A visit is placed by its start; its page views and last event count wherever they fall
    if not start <= first.session_start < end or not where(first):
      continue
    if page is not None and not any(
      row.name == "pageview" and row.pathname == page and start <= row.timestamp < end
      for row in session_rows
    ):
      continue
    visits.append(session_rows)

  bounces = sum(1 for visit in visits if sum(row.name == "pageview" for row in visit) == 1)
  durations = [
    (max(row.timestamp for row in visit) - visit[0].session_start).total_seconds()
    for visit in visits
  ]
  return {
    "visitors": len({row.visitor_id for row in matching}),
    "visits": len(visits),
    "pageviews": sum(row.name == "pageview" for row in matching),
    "events": len(matching),
    "bounce_rate": round(100 * bounces / len(visits)) if visits else 0,
    "visit_duration": round(sum(durations) / len(durations)) if visits else 0,
  }
