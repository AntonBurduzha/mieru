"""aggregate: the headline numbers, against the seed's rows and against small built cases.

The seeded answers come from expected_metrics() in this folder's conftest, which reads the
rows in plain Python. The built cases are small enough to count by hand.
"""

from datetime import UTC, date, datetime, timedelta

import pytest
from clickhouse_connect.driver.asyncclient import AsyncClient
from tests.factories import insert_events, make_event
from tests.integration.stats.conftest import (
  KYIV,
  KYIV_DAYS,
  KYIV_END,
  KYIV_START,
  ONE_DAY,
  SEEDED_DAYS,
  SEEDED_END,
  SEEDED_START,
  T0,
  expected_metrics,
  most_common_value,
  narrowed_by,
  visit,
)

from mieru.core.clickhouse import ClickHouse
from mieru.stats.filters import Filter
from mieru.stats.metrics import Metric
from mieru.stats.periods import DateRange
from mieru.stats.queries import aggregate
from mieru.writer.enrich import EventRow

pytestmark = pytest.mark.integration

ALL: list[Metric] = ["visitors", "visits", "pageviews", "events", "bounce_rate", "visit_duration"]
HOSTILE = "'); DROP TABLE events; --"

PERIODS = {
  "utc": (SEEDED_DAYS, SEEDED_START, SEEDED_END, "UTC"),
  "kyiv": (KYIV_DAYS, KYIV_START, KYIV_END, KYIV),
}


# Seeded traffic


async def test_aggregate_over_the_seeded_days_equals_the_answer_from_the_rows(
  reader: ClickHouse, site_id: int, seeded: list[EventRow]
) -> None:
  expected = expected_metrics(seeded, SEEDED_START, SEEDED_END)
  # Traffic worth checking: some visits bounce and some don't, and some events aren't views
  assert 0 < expected["bounce_rate"] < 100, expected
  assert expected["visit_duration"] > 0, expected
  assert expected["pageviews"] < expected["events"], expected

  result = await aggregate(
    reader, site_id, timezone="UTC", dates=SEEDED_DAYS, metrics=ALL, filters=[]
  )

  assert result == expected
  assert list(result) == ALL


async def test_aggregate_over_a_narrower_kyiv_period_equals_the_answer_from_the_rows(
  reader: ClickHouse, site_id: int, seeded: list[EventRow]
) -> None:
  expected = expected_metrics(seeded, KYIV_START, KYIV_END)
  whole = expected_metrics(seeded, SEEDED_START, SEEDED_END)
  assert 0 < expected["visits"] < whole["visits"]

  result = await aggregate(reader, site_id, timezone=KYIV, dates=KYIV_DAYS, metrics=ALL, filters=[])

  assert result == expected


@pytest.mark.parametrize(
  ("period", "props"),
  [
    pytest.param("kyiv", ["source"], id="source"),
    pytest.param("utc", ["country"], id="country"),
    pytest.param("kyiv", ["page"], id="page"),
    pytest.param("utc", ["source", "device"], id="two_filters_keep_what_matches_both"),
    # T19: the entry and exit page filters
    pytest.param("utc", ["entry_page"], id="entry_page"),
    pytest.param("kyiv", ["exit_page"], id="exit_page_over_kyiv_days"),
    pytest.param("utc", ["source", "entry_page"], id="entry_page_and_a_session_filter"),
    pytest.param("utc", ["entry_page", "exit_page"], id="entry_and_exit_page"),
  ],
)
async def test_aggregate_with_filters_equals_the_answer_from_the_rows(
  reader: ClickHouse, site_id: int, seeded: list[EventRow], period: str, props: list[str]
) -> None:
  dates, start, end, timezone = PERIODS[period]
  filters = [Filter(prop, most_common_value(seeded, prop)) for prop in props]
  expected = expected_metrics(seeded, start, end, **narrowed_by(filters))
  # The filters keep some visits and leave some out, so the answer shows them at work
  assert 0 < expected["visits"] < expected_metrics(seeded, start, end)["visits"]

  result = await aggregate(
    reader, site_id, timezone=timezone, dates=dates, metrics=ALL, filters=filters
  )

  assert result == expected


# Built cases


async def test_aggregate_gives_bounce_rate_50_and_the_mean_duration_for_two_visits(
  reader: ClickHouse, ch: AsyncClient, site_id: int
) -> None:
  await insert_events(
    ch,
    [
      # Three page views over two minutes: not a bounce, 120 s
      *visit(
        site_id, 1, T0, [(0, "pageview", "/"), (40, "pageview", "/a"), (120, "pageview", "/b")]
      ),
      # One page view: a bounce, 0 s
      *visit(site_id, 2, T0 + timedelta(hours=1), [(0, "pageview", "/")]),
    ],
  )

  result = await aggregate(reader, site_id, timezone="UTC", dates=ONE_DAY, metrics=ALL, filters=[])

  assert result == {
    "visitors": 2,
    "visits": 2,
    "pageviews": 4,
    "events": 4,
    "bounce_rate": 50,
    "visit_duration": 60,
  }
  assert all(type(value) is int for value in result.values()), result


async def test_aggregate_counts_one_page_view_and_a_custom_event_as_a_bounce(
  reader: ClickHouse, ch: AsyncClient, site_id: int
) -> None:
  await insert_events(
    ch,
    [
      # Three page views and a signup: not a bounce, 120 s
      *visit(
        site_id,
        1,
        T0,
        [
          (0, "pageview", "/"),
          (40, "pageview", "/a"),
          (60, "signup", "/a"),
          (120, "pageview", "/"),
        ],
      ),
      # One page view: a bounce, 0 s
      *visit(site_id, 2, T0 + timedelta(hours=1), [(0, "pageview", "/")]),
      # One page view and a signup: still exactly one page view, so a bounce; 30 s
      *visit(site_id, 3, T0 + timedelta(hours=2), [(0, "pageview", "/"), (30, "signup", "/")]),
    ],
  )

  result = await aggregate(reader, site_id, timezone="UTC", dates=ONE_DAY, metrics=ALL, filters=[])

  # 2 bounces of 3 visits is 66.7%; (120 + 0 + 30) / 3 is 50 s
  assert result == {
    "visitors": 3,
    "visits": 3,
    "pageviews": 5,
    "events": 7,
    "bounce_rate": 67,
    "visit_duration": 50,
  }


@pytest.mark.parametrize(
  ("timezone", "day", "counted"),
  [
    pytest.param(KYIV, date(2026, 11, 2), 1, id="kyiv_next_day"),
    pytest.param(KYIV, date(2026, 11, 1), 0, id="kyiv_not_the_utc_day"),
    pytest.param("UTC", date(2026, 11, 1), 1, id="utc_same_day"),
    pytest.param("UTC", date(2026, 11, 2), 0, id="utc_not_the_next_day"),
  ],
)
async def test_aggregate_counts_23_30_utc_on_the_sites_local_day(
  reader: ClickHouse, ch: AsyncClient, site_id: int, timezone: str, day: date, counted: int
) -> None:
  # 23:30 UTC on 1 November is 01:30 on 2 November in Kyiv
  late = datetime(2026, 11, 1, 23, 30, tzinfo=UTC)
  await insert_events(ch, [make_event(site_id, timestamp=late, session_start=late)])

  result = await aggregate(
    reader,
    site_id,
    timezone=timezone,
    dates=DateRange(day, day),
    metrics=["visitors", "visits", "pageviews"],
    filters=[],
  )

  assert result == {"visitors": counted, "visits": counted, "pageviews": counted}


async def test_aggregate_gives_zeros_for_an_empty_period(
  reader: ClickHouse, ch: AsyncClient, site_id: int
) -> None:
  # The site has traffic, just not in the period asked
  await insert_events(ch, visit(site_id, 1, T0, [(0, "pageview", "/"), (30, "pageview", "/a")]))

  result = await aggregate(
    reader,
    site_id,
    timezone="UTC",
    dates=DateRange(date(2026, 11, 10), date(2026, 11, 12)),
    metrics=ALL,
    filters=[],
  )

  assert result == dict.fromkeys(ALL, 0)


async def test_aggregate_keys_follow_the_order_of_metrics(
  reader: ClickHouse, ch: AsyncClient, site_id: int
) -> None:
  await insert_events(ch, visit(site_id, 1, T0, [(0, "pageview", "/"), (90, "signup", "/")]))
  metrics: list[Metric] = ["visit_duration", "events", "visitors"]

  result = await aggregate(
    reader, site_id, timezone="UTC", dates=ONE_DAY, metrics=metrics, filters=[]
  )

  assert list(result) == metrics
  assert result == {"visit_duration": 90, "events": 2, "visitors": 1}


@pytest.mark.parametrize(
  ("prop", "wanted", "other"),
  [
    ("source", "Newsletter", "Direct"),
    ("utm_source", "spring", "autumn"),
    ("utm_medium", "email", "cpc"),
    ("utm_campaign", "launch", "sale"),
    ("country", "NL", "DE"),
    ("device", "mobile", "desktop"),
    ("browser", "Safari", "Firefox"),
    ("os", "iOS", "Linux"),
  ],
)
async def test_aggregate_filters_on_each_session_property(
  reader: ClickHouse, ch: AsyncClient, site_id: int, prop: str, wanted: str, other: str
) -> None:
  await insert_events(
    ch,
    [
      *visit(site_id, 1, T0, [(0, "pageview", "/"), (45, "pageview", "/a")], **{prop: wanted}),
      *visit(site_id, 2, T0 + timedelta(hours=1), [(0, "pageview", "/")], **{prop: other}),
    ],
  )

  result = await aggregate(
    reader, site_id, timezone="UTC", dates=ONE_DAY, metrics=ALL, filters=[Filter(prop, wanted)]
  )

  assert result == {
    "visitors": 1,
    "visits": 1,
    "pageviews": 2,
    "events": 2,
    "bounce_rate": 0,
    "visit_duration": 45,
  }


async def test_aggregate_with_a_page_filter_counts_visits_with_a_page_view_of_it(
  reader: ClickHouse, ch: AsyncClient, site_id: int
) -> None:
  await insert_events(
    ch,
    [
      # Viewed /pricing first: counted, 20 s
      *visit(site_id, 1, T0, [(0, "pageview", "/pricing"), (20, "pageview", "/")]),
      # A signup on /pricing but no page view of it: its event counts, its visit doesn't
      *visit(
        site_id, 2, T0 + timedelta(hours=1), [(0, "pageview", "/"), (10, "signup", "/pricing")]
      ),
      # Viewed /pricing second: counted, 50 s
      *visit(
        site_id, 3, T0 + timedelta(hours=2), [(0, "pageview", "/"), (50, "pageview", "/pricing")]
      ),
      # Started in the day, viewed /pricing after midnight: outside the day, so not counted
      *visit(
        site_id,
        4,
        datetime(2026, 11, 5, 23, 50, tzinfo=UTC),
        [(0, "pageview", "/"), (20 * 60, "pageview", "/pricing")],
      ),
    ],
  )

  result = await aggregate(
    reader,
    site_id,
    timezone="UTC",
    dates=ONE_DAY,
    metrics=ALL,
    filters=[Filter("page", "/pricing")],
  )

  assert result == {
    "visitors": 3,
    "visits": 2,
    "pageviews": 2,
    "events": 3,
    "bounce_rate": 0,
    "visit_duration": 35,
  }


async def test_aggregate_treats_a_hostile_filter_value_as_a_plain_value(
  reader: ClickHouse, ch: AsyncClient, site_id: int
) -> None:
  await insert_events(
    ch,
    [
      *visit(site_id, 1, T0, [(0, "pageview", "/")], source=HOSTILE),
      *visit(site_id, 2, T0 + timedelta(hours=1), [(0, "pageview", "/")], source="Direct"),
    ],
  )

  result = await aggregate(
    reader,
    site_id,
    timezone="UTC",
    dates=ONE_DAY,
    metrics=["visitors", "visits"],
    filters=[Filter("source", HOSTILE)],
  )

  assert result == {"visitors": 1, "visits": 1}
  everything = await aggregate(
    reader, site_id, timezone="UTC", dates=ONE_DAY, metrics=["events"], filters=[]
  )
  assert everything == {"events": 2}


# T19: the entry and exit page filters


async def test_aggregate_with_entry_and_exit_page_filters_counts_the_first_and_last_page_view(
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
      # One view of /pricing: enters and leaves there
      *visit(site_id, 2, T0 + timedelta(hours=1), [(0, "pageview", "/pricing")]),
      # Started the day before on /pricing: neither its visit nor its events after midnight
      # count, since the filter keeps the visits started in the period (decision 68)
      *visit(
        site_id,
        3,
        datetime(2026, 11, 4, 23, 50, tzinfo=UTC),
        [(0, "pageview", "/pricing"), (20 * 60, "pageview", "/pricing")],
      ),
    ],
  )

  entry = await aggregate(
    reader,
    site_id,
    timezone="UTC",
    dates=ONE_DAY,
    metrics=ALL,
    filters=[Filter("entry_page", "/pricing")],
  )
  exit_ = await aggregate(
    reader,
    site_id,
    timezone="UTC",
    dates=ONE_DAY,
    metrics=ALL,
    filters=[Filter("exit_page", "/pricing")],
  )
  checkout = await aggregate(
    reader,
    site_id,
    timezone="UTC",
    dates=ONE_DAY,
    metrics=["visits", "events"],
    filters=[Filter("exit_page", "/checkout")],
  )

  assert entry == {
    "visitors": 1,
    "visits": 1,
    "pageviews": 1,
    "events": 1,
    "bounce_rate": 100,
    "visit_duration": 0,
  }
  # Visits 1 (90 s, three events) and 2 (a bounce, 0 s)
  assert exit_ == {
    "visitors": 2,
    "visits": 2,
    "pageviews": 3,
    "events": 4,
    "bounce_rate": 50,
    "visit_duration": 45,
  }
  assert checkout == {"visits": 0, "events": 0}
