"""aggregate: the headline numbers, against the seed's rows and against small built cases.

The seeded answers come from expected_metrics() in this folder's conftest, which reads the
rows in plain Python. The built cases are small enough to count by hand.
"""

from collections.abc import AsyncIterator
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import httpx
import pytest
from clickhouse_connect.driver.asyncclient import AsyncClient
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession
from tests.factories import insert_events, make_event, page_view
from tests.integration.api.conftest import (
  DEFAULT_IP,
  NOW,
  PASSWORD,
  Account,
  Caller,
  auth_settings_for,
  build_auth_app,
  get_stats,
  logged_in,
  register_and_verify,
  site_of,
)
from tests.integration.conftest import serve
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
from mieru.core.config import Settings
from mieru.models import Site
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
      # count, since the filter keeps the visits started in the period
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


# T38: the change against the previous period, through the API (the one place the comparison
# is specified). Time is frozen at NOW, 2026-11-20 12:00 UTC, and the site is in UTC


@dataclass(frozen=True)
class Api:
  client: httpx.AsyncClient
  caller: Caller


@pytest.fixture
async def api(
  settings: Settings, tmp_path: Path, db_session: AsyncSession, redis_db: Redis
) -> AsyncIterator[Api]:
  """The api app on the test's session and a logged-in owner, as tests/integration/api has."""
  auth_settings = auth_settings_for(settings, tmp_path)
  async with serve(build_auth_app(auth_settings, db_session)) as client:
    client.headers["X-Real-IP"] = DEFAULT_IP

    async def register(*, email: str | None = None, password: str = PASSWORD) -> Account:
      return await register_and_verify(client, auth_settings, email=email, password=password)

    yield Api(client, await logged_in(client, register, db_session))


async def compared(
  api: Api, site: Site, params: dict[str, str], *, at: datetime = NOW
) -> dict[str, dict[str, int | None]]:
  """The aggregate's results, asked with compare=previous_period."""
  response = await get_stats(
    api.client, api.caller, site.id, "aggregate", {**params, "compare": "previous_period"}, at=at
  )
  assert response.status_code == 200, response.text
  assert set(response.json()) == {"results"}
  results: dict[str, dict[str, int | None]] = response.json()["results"]
  return results


def at_utc(day: int, hour: int, minute: int = 0) -> datetime:
  return datetime(2026, 11, day, hour, minute, tzinfo=UTC)


async def seed_two_weeks(ch: AsyncClient, site: Site) -> None:
  """Traffic in the 7 days to NOW (Nov 14-20) and in the 7 days before them (Nov 7-13).

  Current: 5 visitors, 5 visits, 7 page views, 8 events, 60 % bounces (3 of 5), 42 s.
  Previous, up to Nov 13 12:00: 3 visitors, 4 visits, 5 page views, 6 events, 75 % bounces
  (3 of 4), 15 s. Visitor 1003 has two visits. Two more visits are outside: one on Nov 13 after
  12:00, past the time of day the comparison stops at, and one on Nov 6.
  """
  id_ = site.id
  await insert_events(
    ch,
    [
      *visit(
        id_, 1, at_utc(9, 10), [(0, "pageview", "/"), (30, "signup", "/"), (60, "pageview", "/a")]
      ),
      *visit(id_, 2, at_utc(10, 10), [(0, "pageview", "/")]),
      *visit(id_, 3, at_utc(11, 10), [(0, "pageview", "/")]),
      make_event(
        id_, timestamp=at_utc(12, 10), session_id=6, session_start=at_utc(12, 10), visitor_id=1003
      ),
      *visit(id_, 4, at_utc(13, 13), [(0, "pageview", "/")]),
      *visit(id_, 5, at_utc(6, 10), [(0, "pageview", "/")]),
      *visit(id_, 11, at_utc(15, 10), [(0, "pageview", "/"), (120, "pageview", "/a")]),
      *visit(
        id_,
        12,
        at_utc(16, 10),
        [(0, "pageview", "/"), (60, "pageview", "/a"), (90, "signup", "/a")],
      ),
      *visit(id_, 13, at_utc(17, 10), [(0, "pageview", "/")]),
      *visit(id_, 14, at_utc(18, 10), [(0, "pageview", "/")]),
      *visit(id_, 15, at_utc(19, 10), [(0, "pageview", "/")]),
    ],
  )


def headline(change: bool) -> dict[str, dict[str, int | None]]:
  """The six metrics of seed_two_weeks' 7 days, with their change or with null."""
  numbers = {
    "visitors": (5, 67),
    "visits": (5, 25),
    "pageviews": (7, 40),
    "events": (8, 33),
    "bounce_rate": (60, -15),
    "visit_duration": (42, 27),
  }
  return {
    metric: {"value": value, "change": delta if change else None}
    for metric, (value, delta) in numbers.items()
  }


SIX = "visitors,visits,pageviews,events,bounce_rate,visit_duration"


async def test_compare_fills_the_change_of_each_metric_against_the_previous_7_days(
  api: Api, db_session: AsyncSession, ch: AsyncClient
) -> None:
  site = await site_of(db_session, api.caller)
  await seed_two_weeks(ch, site)

  results = await compared(api, site, {"period": "7d", "metrics": SIX})

  assert results == headline(change=True)
  assert list(results) == SIX.split(",")


@pytest.mark.parametrize(
  ("metrics", "expected"),
  [
    pytest.param("visitors,pageviews", {"visitors": 67, "pageviews": 40}, id="event_metrics_only"),
    pytest.param("visit_duration", {"visit_duration": 27}, id="a_session_metric_alone"),
    pytest.param("bounce_rate,visits", {"bounce_rate": -15, "visits": 25}, id="session_metrics"),
  ],
)
async def test_compare_changes_do_not_depend_on_which_other_metrics_are_asked(
  api: Api, db_session: AsyncSession, ch: AsyncClient, metrics: str, expected: dict[str, int]
) -> None:
  site = await site_of(db_session, api.caller)
  await seed_two_weeks(ch, site)

  results = await compared(api, site, {"period": "7d", "metrics": metrics})

  assert {metric: result["change"] for metric, result in results.items()} == expected


async def test_compare_leaves_every_change_null_without_it(
  api: Api, db_session: AsyncSession, ch: AsyncClient
) -> None:
  site = await site_of(db_session, api.caller)
  await seed_two_weeks(ch, site)

  response = await get_stats(
    api.client, api.caller, site.id, "aggregate", {"period": "7d", "metrics": SIX}
  )

  assert response.status_code == 200, response.text
  assert response.json() == {"results": headline(change=False)}


async def test_compare_today_against_yesterday_up_to_the_same_time_of_day(
  api: Api, db_session: AsyncSession, ch: AsyncClient
) -> None:
  site = await site_of(db_session, api.caller)
  await insert_events(
    ch,
    [
      # Today up to 14:37: four visitors
      *(
        page_view(site.id, at_utc(20, hour, minute))
        for hour, minute in [(3, 0), (9, 0), (11, 0), (14, 30)]
      ),
      # Yesterday up to 14:37: three; the two after it are left out
      *(page_view(site.id, at_utc(19, hour)) for hour in (2, 11, 14)),
      *(page_view(site.id, at_utc(19, hour)) for hour in (15, 23)),
      # The day before yesterday is no part of it
      page_view(site.id, at_utc(18, 10)),
    ],
  )

  results = await compared(
    api, site, {"period": "today", "metrics": "visitors,pageviews"}, at=at_utc(20, 14, 37)
  )

  # A whole yesterday would be 5, and -20 %
  assert results == {
    "visitors": {"value": 4, "change": 33},
    "pageviews": {"value": 4, "change": 33},
  }


async def test_compare_has_no_change_when_the_previous_period_had_nothing(
  api: Api, db_session: AsyncSession, ch: AsyncClient
) -> None:
  site = await site_of(db_session, api.caller)
  await insert_events(
    ch,
    [
      *visit(site.id, 11, at_utc(15, 10), [(0, "pageview", "/"), (120, "pageview", "/a")]),
      *visit(site.id, 12, at_utc(16, 10), [(0, "pageview", "/")]),
    ],
  )

  results = await compared(api, site, {"period": "7d", "metrics": SIX})

  assert {metric: result["change"] for metric, result in results.items()} == dict.fromkeys(
    SIX.split(","), None
  )
  assert results["visitors"]["value"] == 2
  assert results["visits"]["value"] == 2


async def test_compare_has_no_bounce_rate_or_duration_change_without_previous_visits(
  api: Api, db_session: AsyncSession, ch: AsyncClient
) -> None:
  site = await site_of(db_session, api.caller)
  await insert_events(
    ch,
    [
      # The week to now: one visit
      *visit(site.id, 1, at_utc(19, 9), [(0, "pageview", "/")]),
      # The week before: an event of a visit that started on Nov 1, so no visit started in it
      make_event(
        site.id, timestamp=at_utc(12, 9), session_id=2, session_start=at_utc(1, 9), visitor_id=7
      ),
    ],
  )

  results = await compared(
    api, site, {"period": "7d", "metrics": "visitors,bounce_rate,visit_duration"}
  )

  # The previous week has a visitor, but no visit that started in it
  assert results["visitors"] == {"value": 1, "change": 0}
  assert results["bounce_rate"]["change"] is None
  assert results["visit_duration"]["change"] is None


async def test_compare_reaches_back_to_the_first_day_of_1970(
  api: Api, db_session: AsyncSession, ch: AsyncClient
) -> None:
  site = await site_of(db_session, api.caller)
  await insert_events(
    ch,
    [
      page_view(site.id, datetime(1970, 1, 1, 10, tzinfo=UTC)),
      page_view(site.id, datetime(1970, 1, 2, 10, tzinfo=UTC)),
      page_view(site.id, datetime(1970, 1, 2, 11, tzinfo=UTC)),
    ],
  )

  results = await compared(
    api, site, {"period": "custom", "from": "1970-01-02", "to": "1970-01-02", "metrics": "visitors"}
  )

  assert results == {"visitors": {"value": 2, "change": 100}}


async def test_compare_has_no_change_for_a_range_starting_at_1970_01_01(
  api: Api, db_session: AsyncSession, ch: AsyncClient
) -> None:
  site = await site_of(db_session, api.caller)
  await insert_events(ch, [page_view(site.id, datetime(1970, 1, 1, 10, tzinfo=UTC))])

  results = await compared(
    api,
    site,
    {
      "period": "custom",
      "from": "1970-01-01",
      "to": "1970-01-07",
      "metrics": "visitors,bounce_rate",
    },
  )

  assert results == {
    "visitors": {"value": 1, "change": None},
    "bounce_rate": {"value": 100, "change": None},
  }
