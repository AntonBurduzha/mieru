"""breakdown: the top values of each property, against the seed's rows and small built cases.

The seeded answers come from expected_breakdown() in this folder's conftest, which reads the
rows in plain Python. A row's numbers are also checked against aggregate() with the row's
filter added, since aggregate is itself checked against the rows (test_aggregate.py).
"""

from collections import Counter
from collections.abc import Sequence
from datetime import UTC, date, datetime, timedelta
from typing import Any, cast

import pytest
from clickhouse_connect.driver.asyncclient import AsyncClient
from mieru.stats.breakdowns import BreakdownProperty
from tests.factories import insert_events, make_event
from tests.integration.stats.conftest import (
  ORDERED_BY,
  SUPPORTED,
  entry_of,
  exit_of,
  expected_breakdown,
  visits_of,
)

from mieru.core.clickhouse import ClickHouse
from mieru.stats.filters import Filter
from mieru.stats.metrics import Metric
from mieru.stats.periods import DateRange
from mieru.stats.queries import aggregate, breakdown
from mieru.writer.enrich import EventRow

pytestmark = pytest.mark.integration

KYIV = "Europe/Kyiv"
ELEVEN = [
  "source",
  "utm_source",
  "utm_medium",
  "utm_campaign",
  "page",
  "entry_page",
  "exit_page",
  "country",
  "device",
  "browser",
  "os",
]

# The seed's ten UTC days, 2026-11-11 to 2026-11-20 (conftest's SEED_END is 2026-11-21)
SEEDED_DAYS = DateRange(date(2026, 11, 11), date(2026, 11, 20))
SEEDED_START = datetime(2026, 11, 11, tzinfo=UTC)
SEEDED_END = datetime(2026, 11, 21, tzinfo=UTC)
# Three Kyiv days inside them: local midnight is 22:00 UTC in November
KYIV_DAYS = DateRange(date(2026, 11, 14), date(2026, 11, 16))
KYIV_START = datetime(2026, 11, 13, 22, tzinfo=UTC)
KYIV_END = datetime(2026, 11, 16, 22, tzinfo=UTC)

# The built cases happen on one UTC day
DAY = date(2026, 11, 5)
ONE_DAY = DateRange(DAY, DAY)
T0 = datetime(2026, 11, 5, 10, 0, tzinfo=UTC)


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


def rows_of(out: Any) -> list[dict[str, object]]:
  """The breakdown's rows as the API sends them: only the fields that are set."""
  return [row.model_dump(exclude_none=True) for row in out.results]


def most_common(values: Sequence[str]) -> str:
  counts = Counter(values)
  assert len(counts) > 1, f"the seed gives one value only ({counts}): a filter on it proves nothing"
  return counts.most_common(1)[0][0]


async def run_breakdown(
  reader: ClickHouse,
  site_id: int,
  *,
  by: str,
  metrics: Sequence[str] | None = None,
  filters: Sequence[Filter] = (),
  limit: int = 10,
  page: int = 1,
  timezone: str = "UTC",
  dates: DateRange = SEEDED_DAYS,
) -> Any:
  return await breakdown(
    reader,
    site_id,
    timezone=timezone,
    dates=dates,
    by=cast(BreakdownProperty, by),
    metrics=[cast(Metric, metric) for metric in metrics or [ORDERED_BY[by]]],
    filters=list(filters),
    limit=limit,
    page=page,
  )


# Seeded traffic


@pytest.mark.parametrize("by", ELEVEN)
async def test_each_default_breakdown_equals_the_answer_from_the_rows(
  reader: ClickHouse, site_id: int, seeded: list[EventRow], by: str
) -> None:
  expected = expected_breakdown(seeded, SEEDED_START, SEEDED_END, by=by)
  assert expected, f"the seed gives no {by} values"

  out = await run_breakdown(reader, site_id, by=by)

  assert rows_of(out) == expected[:10]
  assert out.next_page == (2 if len(expected) > 10 else None)


@pytest.mark.parametrize("by", ["source", "page", "entry_page", "exit_page", "country"])
async def test_a_breakdown_over_a_narrower_kyiv_period_equals_the_answer_from_the_rows(
  reader: ClickHouse, site_id: int, seeded: list[EventRow], by: str
) -> None:
  expected = expected_breakdown(seeded, KYIV_START, KYIV_END, by=by, metrics=SUPPORTED[by])
  whole = expected_breakdown(seeded, SEEDED_START, SEEDED_END, by=by, metrics=SUPPORTED[by])
  assert expected
  assert expected != whole

  out = await run_breakdown(
    reader, site_id, by=by, metrics=SUPPORTED[by], limit=100, timezone=KYIV, dates=KYIV_DAYS
  )

  assert rows_of(out) == expected


@pytest.mark.parametrize("by", ELEVEN)
async def test_a_breakdown_with_every_supported_metric_equals_the_answer_from_the_rows(
  reader: ClickHouse, site_id: int, seeded: list[EventRow], by: str
) -> None:
  expected = expected_breakdown(seeded, SEEDED_START, SEEDED_END, by=by, metrics=SUPPORTED[by])

  out = await run_breakdown(reader, site_id, by=by, metrics=SUPPORTED[by], limit=100)

  assert rows_of(out) == expected
  assert out.next_page is None


@pytest.mark.parametrize("by", ELEVEN)
async def test_every_metric_of_a_breakdown_row_equals_aggregate_with_the_rows_filter(
  reader: ClickHouse, site_id: int, seeded: list[EventRow], by: str
) -> None:
  metrics = SUPPORTED[by]

  out = await run_breakdown(reader, site_id, by=by, metrics=metrics, limit=100)

  rows = rows_of(out)
  assert rows
  for row in rows:
    value = row[by]
    assert isinstance(value, str)
    card = await aggregate(
      reader,
      site_id,
      timezone="UTC",
      dates=SEEDED_DAYS,
      metrics=[cast(Metric, metric) for metric in metrics],
      filters=[Filter(by, value)],
    )
    assert {metric: row[metric] for metric in metrics} == card, value


@pytest.mark.parametrize("by", ELEVEN)
async def test_no_breakdown_row_has_an_empty_value(
  reader: ClickHouse, site_id: int, seeded: list[EventRow], by: str
) -> None:
  out = await run_breakdown(reader, site_id, by=by, limit=100)

  assert rows_of(out)
  assert [row for row in rows_of(out) if row.get(by) in ("", None)] == []


@pytest.mark.parametrize(
  ("by", "metrics", "limit"),
  [
    pytest.param("country", ["visitors"], 2, id="country"),
    pytest.param("page", ["visitors", "events"], 2, id="page"),
    pytest.param("entry_page", ["visits", "bounce_rate"], 2, id="entry_page"),
    # A session metric of a session property: each page's visits come from its own values
    pytest.param("source", ["visitors", "visits", "visit_duration"], 1, id="source_with_visits"),
  ],
)
async def test_breakdown_pages_put_together_give_the_whole_list(
  reader: ClickHouse,
  site_id: int,
  seeded: list[EventRow],
  by: str,
  metrics: list[str],
  limit: int,
) -> None:
  expected = expected_breakdown(seeded, SEEDED_START, SEEDED_END, by=by, metrics=metrics)
  assert len(expected) > 2 * limit, "too few values for three pages"

  pages = []
  number: int | None = 1
  while number is not None:
    out = await run_breakdown(reader, site_id, by=by, metrics=metrics, limit=limit, page=number)
    pages.append((number, rows_of(out), out.next_page))
    number = out.next_page
    assert len(pages) <= len(expected), "next_page never ends"

  count = -(-len(expected) // limit)
  assert [page for page, _rows, _next in pages] == list(range(1, count + 1))
  assert [next_page for _page, _rows, next_page in pages] == [*range(2, count + 1), None]
  assert [row for _page, rows, _next in pages for row in rows] == expected


async def test_a_breakdown_page_past_the_end_is_empty_with_no_next_page(
  reader: ClickHouse, site_id: int, seeded: list[EventRow]
) -> None:
  expected = expected_breakdown(seeded, SEEDED_START, SEEDED_END, by="country")
  past = -(-len(expected) // 2) + 1

  out = await run_breakdown(reader, site_id, by="country", limit=2, page=past)

  assert out.results == []
  assert out.next_page is None


async def test_a_breakdown_whose_rows_fill_the_limit_exactly_has_no_next_page(
  reader: ClickHouse, site_id: int, seeded: list[EventRow]
) -> None:
  expected = expected_breakdown(seeded, SEEDED_START, SEEDED_END, by="page")

  exact = await run_breakdown(reader, site_id, by="page", limit=len(expected))
  one_short = await run_breakdown(reader, site_id, by="page", limit=len(expected) - 1)

  assert rows_of(exact) == expected
  assert exact.next_page is None
  assert rows_of(one_short) == expected[:-1]
  assert one_short.next_page == 2


@pytest.mark.parametrize(
  ("by", "metrics", "prop"),
  [
    pytest.param("country", ["visitors", "visits", "pageviews"], "source", id="country_by_source"),
    pytest.param("page", ["visitors", "events"], "device", id="page_by_device"),
    pytest.param("entry_page", ["visits", "visit_duration"], "browser", id="entry_by_browser"),
    pytest.param("source", list(SUPPORTED["source"]), "page", id="source_by_page"),
    pytest.param("os", ["visitors", "visits", "events"], "entry_page", id="os_by_entry_page"),
    pytest.param("page", ["visitors", "pageviews"], "exit_page", id="page_by_exit_page"),
    pytest.param("exit_page", ["visits", "bounce_rate"], "entry_page", id="exit_by_entry_page"),
  ],
)
async def test_a_breakdown_with_a_filter_equals_the_answer_from_the_rows(
  reader: ClickHouse,
  site_id: int,
  seeded: list[EventRow],
  by: str,
  metrics: list[str],
  prop: str,
) -> None:
  visits = list(visits_of(seeded).values())
  if prop == "page":
    value = most_common([row.pathname for row in seeded if row.name == "pageview"])
  elif prop == "entry_page":
    value = most_common([entry_of(visit) for visit in visits])
  elif prop == "exit_page":
    value = most_common([exit_of(visit) for visit in visits])
  else:
    value = most_common([getattr(row, prop) for row in seeded])
  narrowing: dict[str, Any] = (
    {prop: value}
    if prop in ("page", "entry_page", "exit_page")
    else {"where": lambda row: getattr(row, prop) == value}
  )
  expected = expected_breakdown(
    seeded, SEEDED_START, SEEDED_END, by=by, metrics=metrics, **narrowing
  )
  unfiltered = expected_breakdown(seeded, SEEDED_START, SEEDED_END, by=by, metrics=metrics)
  assert expected
  assert expected != unfiltered

  out = await run_breakdown(
    reader, site_id, by=by, metrics=metrics, filters=[Filter(prop, value)], limit=100
  )

  assert rows_of(out) == expected


# Built cases


async def test_breakdown_rows_come_most_visitors_first_then_by_value(
  reader: ClickHouse, ch: AsyncClient, site_id: int
) -> None:
  await insert_events(
    ch,
    [
      # Bing and Ecosia tie on 2 visitors; Google has 3, Yandex 1
      *visit(site_id, 1, T0, [(0, "pageview", "/")], source="Google"),
      *visit(site_id, 2, T0 + timedelta(minutes=1), [(0, "pageview", "/")], source="Google"),
      *visit(site_id, 3, T0 + timedelta(minutes=2), [(0, "pageview", "/")], source="Google"),
      *visit(site_id, 4, T0 + timedelta(minutes=3), [(0, "pageview", "/")], source="Ecosia"),
      *visit(site_id, 5, T0 + timedelta(minutes=4), [(0, "pageview", "/")], source="Ecosia"),
      *visit(site_id, 6, T0 + timedelta(minutes=5), [(0, "pageview", "/")], source="Bing"),
      *visit(site_id, 7, T0 + timedelta(minutes=6), [(0, "pageview", "/")], source="Bing"),
      *visit(site_id, 8, T0 + timedelta(minutes=7), [(0, "pageview", "/")], source="Yandex"),
    ],
  )

  out = await run_breakdown(reader, site_id, by="source", dates=ONE_DAY)

  assert rows_of(out) == [
    {"source": "Google", "visitors": 3},
    {"source": "Bing", "visitors": 2},
    {"source": "Ecosia", "visitors": 2},
    {"source": "Yandex", "visitors": 1},
  ]
  assert out.next_page is None


async def test_a_page_breakdown_counts_every_event_on_the_path(
  reader: ClickHouse, ch: AsyncClient, site_id: int
) -> None:
  await insert_events(
    ch,
    [
      # A page view of /pricing and a signup on it, by one visitor
      *visit(site_id, 1, T0, [(0, "pageview", "/pricing"), (30, "signup", "/pricing")]),
      *visit(site_id, 2, T0 + timedelta(hours=1), [(0, "pageview", "/")]),
    ],
  )

  out = await run_breakdown(
    reader, site_id, by="page", metrics=["visitors", "pageviews", "events"], dates=ONE_DAY
  )

  assert rows_of(out) == [
    {"page": "/", "visitors": 1, "pageviews": 1, "events": 1},
    {"page": "/pricing", "visitors": 1, "pageviews": 1, "events": 2},
  ]


async def test_entry_and_exit_page_breakdowns_take_the_first_and_last_page_view(
  reader: ClickHouse, ch: AsyncClient, site_id: int
) -> None:
  await insert_events(
    ch,
    [
      # Enters on /, leaves from /pricing; the signup on /checkout after it isn't a page view
      *visit(
        site_id,
        1,
        T0,
        [(0, "pageview", "/"), (40, "pageview", "/pricing"), (90, "signup", "/checkout")],
      ),
      # One view of /pricing: enters and leaves there, a bounce
      *visit(site_id, 2, T0 + timedelta(hours=1), [(0, "pageview", "/pricing")]),
      # Enters on /docs, leaves from /, 60 s
      *visit(
        site_id, 3, T0 + timedelta(hours=2), [(0, "pageview", "/docs"), (60, "pageview", "/")]
      ),
    ],
  )
  metrics = ["visits", "bounce_rate", "visit_duration"]

  entries = await run_breakdown(reader, site_id, by="entry_page", metrics=metrics, dates=ONE_DAY)
  exits = await run_breakdown(reader, site_id, by="exit_page", metrics=metrics, dates=ONE_DAY)

  assert rows_of(entries) == [
    {"entry_page": "/", "visits": 1, "bounce_rate": 0, "visit_duration": 90},
    {"entry_page": "/docs", "visits": 1, "bounce_rate": 0, "visit_duration": 60},
    {"entry_page": "/pricing", "visits": 1, "bounce_rate": 100, "visit_duration": 0},
  ]
  # /pricing: visit 1 (90 s) and visit 2 (a bounce, 0 s)
  assert rows_of(exits) == [
    {"exit_page": "/pricing", "visits": 2, "bounce_rate": 50, "visit_duration": 45},
    {"exit_page": "/", "visits": 1, "bounce_rate": 0, "visit_duration": 60},
  ]


async def test_an_entry_page_breakdown_leaves_out_a_visit_without_a_page_view(
  reader: ClickHouse, ch: AsyncClient, site_id: int
) -> None:
  await insert_events(
    ch,
    [
      *visit(site_id, 1, T0, [(0, "pageview", "/")]),
      # Only a custom event: no entry or exit page
      *visit(site_id, 2, T0 + timedelta(hours=1), [(0, "signup", "/")]),
    ],
  )

  entries = await run_breakdown(reader, site_id, by="entry_page", dates=ONE_DAY)
  exits = await run_breakdown(reader, site_id, by="exit_page", dates=ONE_DAY)

  assert rows_of(entries) == [{"entry_page": "/", "visits": 1}]
  assert rows_of(exits) == [{"exit_page": "/", "visits": 1}]


async def test_a_utm_breakdown_leaves_out_visits_without_the_tag(
  reader: ClickHouse, ch: AsyncClient, site_id: int
) -> None:
  await insert_events(
    ch,
    [
      *visit(site_id, 1, T0, [(0, "pageview", "/")], utm_source="spring"),
      *visit(site_id, 2, T0 + timedelta(hours=1), [(0, "pageview", "/")]),
      *visit(site_id, 3, T0 + timedelta(hours=2), [(0, "pageview", "/")]),
    ],
  )

  out = await run_breakdown(reader, site_id, by="utm_source", dates=ONE_DAY)

  assert rows_of(out) == [{"utm_source": "spring", "visitors": 1}]


async def test_a_breakdown_value_with_events_but_no_visit_started_in_the_period_gets_0_visits(
  reader: ClickHouse, ch: AsyncClient, site_id: int
) -> None:
  late = datetime(2026, 11, 4, 23, 50, tzinfo=UTC)
  await insert_events(
    ch,
    [
      # Started the day before, viewed a page after midnight: its event counts, its visit doesn't
      *visit(site_id, 1, late, [(0, "pageview", "/"), (20 * 60, "pageview", "/a")], source="Old"),
      *visit(site_id, 2, T0, [(0, "pageview", "/")], source="New"),
    ],
  )

  out = await run_breakdown(
    reader, site_id, by="source", metrics=["visitors", "visits", "pageviews"], dates=ONE_DAY
  )

  assert rows_of(out) == [
    {"source": "New", "visitors": 1, "visits": 1, "pageviews": 1},
    {"source": "Old", "visitors": 1, "visits": 0, "pageviews": 1},
  ]


async def test_a_breakdown_reads_only_its_own_site(
  reader: ClickHouse, ch: AsyncClient, site_id: int
) -> None:
  # No test's own site: their ids count up from 100,000
  other = site_id + 1_000_000_000
  await insert_events(
    ch,
    [
      *visit(site_id, 1, T0, [(0, "pageview", "/")], source="Google"),
      *visit(other, 2, T0, [(0, "pageview", "/")], source="Bing"),
    ],
  )

  out = await run_breakdown(reader, site_id, by="source", dates=ONE_DAY)

  assert rows_of(out) == [{"source": "Google", "visitors": 1}]
