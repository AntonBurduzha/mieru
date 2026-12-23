"""Stats fixtures: the reader client on mieru_test, seeded rows, their periods, and their answers
in plain Python.

expected_metrics() and expected_breakdown() follow the spec's definitions directly, row by row,
so they share no code with the queries they check. With 1,500 rows, uniq() is exact (it counts
exactly up to 65,536).
"""

from collections import Counter, defaultdict
from collections.abc import AsyncIterator, Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from typing import Any

import pytest
from clickhouse_connect.driver.asyncclient import AsyncClient
from tests.factories import make_event

from mieru.core.clickhouse import ClickHouse
from mieru.core.config import Settings
from mieru.stats.filters import Filter
from mieru.stats.periods import DateRange
from mieru.writer.enrich import EventRow
from mieru.writer.inserter import insert_rows

# The seeded traffic: 1,500 events in the 10 UTC days before SEED_END, from a fixed seed
SEED_EVENTS = 1500
SEED_DAYS = 10
SEED_END = datetime(2026, 11, 21, tzinfo=UTC)
SEED = 18

KYIV = "Europe/Kyiv"
# The seed's ten UTC days, 2026-11-11 to 2026-11-20
SEEDED_DAYS = DateRange(date(2026, 11, 11), date(2026, 11, 20))
SEEDED_START = datetime(2026, 11, 11, tzinfo=UTC)
SEEDED_END = SEED_END
# Three Kyiv days inside them: local midnight is 22:00 UTC in November
KYIV_DAYS = DateRange(date(2026, 11, 14), date(2026, 11, 16))
KYIV_START = datetime(2026, 11, 13, 22, tzinfo=UTC)
KYIV_END = datetime(2026, 11, 16, 22, tzinfo=UTC)

# The built cases happen on one UTC day
DAY = date(2026, 11, 5)
ONE_DAY = DateRange(DAY, DAY)
T0 = datetime(2026, 11, 5, 10, 0, tzinfo=UTC)
PAGE_PROPERTIES = ("page", "entry_page", "exit_page")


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


def visit(
  site_id: int,
  session_id: int,
  start: datetime,
  steps: Sequence[tuple[int, str, str]],
  **columns: object,
) -> list[dict[str, object]]:
  """A session's rows: each step is (seconds after start, event name, path)."""
  visitor_id = 1_000 + session_id
  return [
    make_event(
      site_id,
      timestamp=start + timedelta(seconds=offset),
      name=name,
      pathname=pathname,
      visitor_id=visitor_id,
      session_id=session_id,
      session_start=start,
      **columns,
    )
    for offset, name, pathname in steps
  ]


def everything(_row: EventRow) -> bool:
  return True


@dataclass(frozen=True)
class Filters:
  """What a query keeps, in plain Python.

  where is a filter on a session column, which every row of a session shares. page keeps the
  events on that path, and the visits with a page view of it in the period. entry_page and
  exit_page keep the visits started in the period whose first or last page view is that
  path, and those visits' events in the period (decision 68).
  """

  where: Callable[[EventRow], bool] = everything
  page: str | None = None
  entry_page: str | None = None
  exit_page: str | None = None


def visits_of(rows: Sequence[EventRow]) -> dict[int, list[EventRow]]:
  """Every session's rows, oldest first, wherever they fall in time."""
  sessions: dict[int, list[EventRow]] = defaultdict(list)
  for row in sorted(rows, key=lambda row: row.timestamp):
    sessions[row.session_id].append(row)
  return sessions


def page_views(visit: Sequence[EventRow]) -> list[EventRow]:
  views = [row for row in visit if row.name == "pageview"]
  # Two page views of a visit in one second would make the first and the last a matter of
  # chance; the seed spaces them 10 s or more apart, and the built cases do too
  assert len({row.timestamp for row in views}) == len(views), "two page views in one second"
  return views


def entry_of(visit: Sequence[EventRow]) -> str:
  """The path of the visit's first page view; '' for a visit without one."""
  views = page_views(visit)
  return min(views, key=lambda row: row.timestamp).pathname if views else ""


def exit_of(visit: Sequence[EventRow]) -> str:
  """The path of the visit's last page view; '' for a visit without one."""
  views = page_views(visit)
  return max(views, key=lambda row: row.timestamp).pathname if views else ""


def most_common(values: Sequence[str]) -> str:
  counts = Counter(values)
  assert len(counts) > 1, f"the seed gives one value only ({counts}): a filter on it proves nothing"
  return counts.most_common(1)[0][0]


def most_common_value(rows: Sequence[EventRow], prop: str) -> str:
  """The property's most common value in the rows: a page view's path, or a visit's entry or
  exit page, or the column's value."""
  visits = list(visits_of(rows).values())
  if prop == "page":
    return most_common([row.pathname for row in rows if row.name == "pageview"])
  if prop == "entry_page":
    return most_common([entry_of(visit) for visit in visits])
  if prop == "exit_page":
    return most_common([exit_of(visit) for visit in visits])
  return most_common([getattr(row, prop) for row in rows])


def narrowed_by(filters: Sequence[Filter]) -> dict[str, Any]:
  """The keyword arguments of expected_metrics() and expected_breakdown() for the filters."""
  narrowing: dict[str, Any] = {
    f.property: f.value for f in filters if f.property in PAGE_PROPERTIES
  }
  columns = [f for f in filters if f.property not in PAGE_PROPERTIES]
  if columns:
    narrowing["where"] = lambda row: all(getattr(row, f.property) == f.value for f in columns)
  return narrowing


def kept_visits(
  rows: Sequence[EventRow], start: datetime, end: datetime, filters: Filters
) -> list[list[EventRow]]:
  """The visits started in [start, end) that the filters keep, each with all its rows."""
  visits = []
  for visit in visits_of(rows).values():
    first = visit[0]
    # A visit is placed by its start; its page views and last event count wherever they fall
    if not start <= first.session_start < end or not filters.where(first):
      continue
    if filters.page is not None and not any(
      row.name == "pageview" and row.pathname == filters.page and start <= row.timestamp < end
      for row in visit
    ):
      continue
    if filters.entry_page is not None and entry_of(visit) != filters.entry_page:
      continue
    if filters.exit_page is not None and exit_of(visit) != filters.exit_page:
      continue
    visits.append(visit)
  return visits


def kept_events(
  rows: Sequence[EventRow], start: datetime, end: datetime, filters: Filters
) -> list[EventRow]:
  """The events in [start, end) that the filters keep."""
  by_visit: set[int] | None = None
  if filters.entry_page is not None or filters.exit_page is not None:
    # Only the entry and exit filters look at the visit; the others look at the event
    visit_filters = Filters(entry_page=filters.entry_page, exit_page=filters.exit_page)
    by_visit = {visit[0].session_id for visit in kept_visits(rows, start, end, visit_filters)}
  return [
    row
    for row in rows
    if start <= row.timestamp < end
    and filters.where(row)
    and (filters.page is None or row.pathname == filters.page)
    and (by_visit is None or row.session_id in by_visit)
  ]


def expected_metrics(
  rows: Sequence[EventRow],
  start: datetime,
  end: datetime,
  *,
  where: Callable[[EventRow], bool] = everything,
  page: str | None = None,
  entry_page: str | None = None,
  exit_page: str | None = None,
) -> dict[str, int]:
  """The six metrics for [start, end), from the rows alone (Filters says what each keeps)."""
  filters = Filters(where=where, page=page, entry_page=entry_page, exit_page=exit_page)
  matching = kept_events(rows, start, end, filters)
  visits = kept_visits(rows, start, end, filters)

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


# The spec's breakdowns table: the metrics each property supports, and what orders its rows
SESSION_COLUMNS = (
  "source",
  "utm_source",
  "utm_medium",
  "utm_campaign",
  "country",
  "device",
  "browser",
  "os",
)
ALL_SIX = ("visitors", "visits", "pageviews", "events", "bounce_rate", "visit_duration")
SUPPORTED: dict[str, tuple[str, ...]] = {
  **dict.fromkeys(SESSION_COLUMNS, ALL_SIX),
  "page": ("visitors", "pageviews", "events"),
  "entry_page": ("visits", "bounce_rate", "visit_duration"),
  "exit_page": ("visits", "bounce_rate", "visit_duration"),
}
ORDERED_BY: dict[str, str] = {
  **dict.fromkeys([*SESSION_COLUMNS, "page"], "visitors"),
  "entry_page": "visits",
  "exit_page": "visits",
}


def expected_breakdown(
  rows: Sequence[EventRow],
  start: datetime,
  end: datetime,
  *,
  by: str,
  metrics: Sequence[str] | None = None,
  where: Callable[[EventRow], bool] = everything,
  page: str | None = None,
  entry_page: str | None = None,
  exit_page: str | None = None,
) -> list[dict[str, object]]:
  """Every row of a breakdown for [start, end), from the rows alone, in the API's order.

  The values are those of what the filters keep: the visits started in the period for entry
  and exit pages, the events in it for the rest. A row's numbers are expected_metrics()'s
  with the row's own filter added. Rows come most first by the property's order metric, then
  by value; an empty value is never a row. metrics default to the order metric alone.
  """
  asked = list(metrics) if metrics is not None else [ORDERED_BY[by]]
  filters = Filters(where=where, page=page, entry_page=entry_page, exit_page=exit_page)

  values: set[str]
  if by == "entry_page":
    values = {entry_of(visit) for visit in kept_visits(rows, start, end, filters)}
  elif by == "exit_page":
    values = {exit_of(visit) for visit in kept_visits(rows, start, end, filters)}
  elif by == "page":
    values = {row.pathname for row in kept_events(rows, start, end, filters)}
  else:
    values = {getattr(row, by) for row in kept_events(rows, start, end, filters)}
  values.discard("")

  table: list[tuple[str, dict[str, int]]] = []
  for value in values:
    if by in SESSION_COLUMNS:

      def narrowed(row: EventRow, value: str = value) -> bool:
        return where(row) and getattr(row, by) == value

      numbers = expected_metrics(
        rows, start, end, where=narrowed, page=page, entry_page=entry_page, exit_page=exit_page
      )
    else:
      own = {"page": page, "entry_page": entry_page, "exit_page": exit_page}
      assert own[by] is None, f"a breakdown by {by} filtered on {by} too"
      own[by] = value
      numbers = expected_metrics(
        rows,
        start,
        end,
        where=where,
        page=own["page"],
        entry_page=own["entry_page"],
        exit_page=own["exit_page"],
      )
    table.append((value, numbers))

  order = ORDERED_BY[by]
  table.sort(key=lambda item: (-item[1][order], item[0]))
  return [{by: value} | {metric: numbers[metric] for metric in asked} for value, numbers in table]
