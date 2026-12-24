"""timeseries: one point per local day or hour, zeros where empty, Kyiv's 23- and 25-hour days.

The expected labels are written out by hand. Kyiv's clocks went forward on 2026-03-29 (03:00
EET became 04:00 EEST) and back on 2026-10-25 (04:00 EEST became 03:00 EET, so 03:00 happened
twice).
"""

from collections import Counter
from collections.abc import AsyncIterator
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import httpx
import pytest
from clickhouse_connect.driver.asyncclient import AsyncClient
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession
from tests.factories import insert_events, make_event, page_view
from tests.integration.api.conftest import (
  DEFAULT_IP,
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
from tests.integration.stats.conftest import KYIV, entry_of, exit_of, expected_metrics, visits_of

from mieru.core.clickhouse import ClickHouse
from mieru.core.config import Settings
from mieru.models import Site
from mieru.schemas.stats import TimeseriesPoint
from mieru.stats.filters import Filter
from mieru.stats.metrics import Metric
from mieru.stats.periods import DateRange
from mieru.stats.queries import aggregate, timeseries
from mieru.writer.enrich import EventRow

pytestmark = pytest.mark.integration

ALL: list[Metric] = ["visitors", "visits", "pageviews", "events", "bounce_rate", "visit_duration"]

FALL_BACK_HOURS = [f"2026-10-25T{hour:02d}:00:00+03:00" for hour in range(4)] + [
  f"2026-10-25T{hour:02d}:00:00+02:00" for hour in range(3, 24)
]
SPRING_FORWARD_HOURS = [f"2026-03-29T{hour:02d}:00:00+02:00" for hour in range(3)] + [
  f"2026-03-29T{hour:02d}:00:00+03:00" for hour in range(4, 24)
]


def series(points: list[TimeseriesPoint], metric: str) -> list[tuple[str, int]]:
  """(date, value) for each point, oldest first."""
  return [(point.date, getattr(point, metric)) for point in points]


def local_days(first: date, last: date) -> list[date]:
  return [first + timedelta(days=n) for n in range((last - first).days + 1)]


def kyiv_day_bounds(day: date) -> tuple[datetime, datetime]:
  """A Kyiv day's UTC bounds, from the standard library: midnight to the next midnight."""
  kyiv = ZoneInfo(KYIV)
  start = datetime.combine(day, time(), kyiv).astimezone(UTC)
  end = datetime.combine(day + timedelta(days=1), time(), kyiv).astimezone(UTC)
  return start, end


async def test_timeseries_gives_one_bucket_per_local_day_with_zeros_where_empty(
  reader: ClickHouse, ch: AsyncClient, site_id: int
) -> None:
  await insert_events(
    ch,
    [
      # 23:30 in Kyiv on 1 November
      page_view(site_id, datetime(2026, 11, 1, 21, 30, tzinfo=UTC)),
      # 00:30 in Kyiv on 2 November, though still 1 November in UTC
      page_view(site_id, datetime(2026, 11, 1, 22, 30, tzinfo=UTC)),
      page_view(site_id, datetime(2026, 11, 3, 12, 0, tzinfo=UTC)),
      page_view(site_id, datetime(2026, 11, 3, 13, 0, tzinfo=UTC)),
    ],
  )

  points = await timeseries(
    reader,
    site_id,
    timezone=KYIV,
    dates=DateRange(date(2026, 10, 31), date(2026, 11, 4)),
    interval="day",
    metrics=["pageviews"],
    filters=[],
  )

  assert series(points, "pageviews") == [
    ("2026-10-31", 0),
    ("2026-11-01", 1),
    ("2026-11-02", 1),
    ("2026-11-03", 2),
    ("2026-11-04", 0),
  ]


async def test_timeseries_gives_24_hourly_buckets_on_a_normal_kyiv_day(
  reader: ClickHouse, ch: AsyncClient, site_id: int
) -> None:
  await insert_events(
    ch,
    [
      page_view(site_id, datetime(2026, 10, 31, 22, 10, tzinfo=UTC)),  # 00:10 local
      page_view(site_id, datetime(2026, 11, 1, 10, 30, tzinfo=UTC)),  # 12:30 local
      page_view(site_id, datetime(2026, 11, 1, 10, 59, 59, tzinfo=UTC)),  # 12:59:59 local
      page_view(site_id, datetime(2026, 11, 1, 21, 59, 59, tzinfo=UTC)),  # 23:59:59 local
      page_view(site_id, datetime(2026, 11, 1, 22, 0, tzinfo=UTC)),  # the next day
    ],
  )

  points = await timeseries(
    reader,
    site_id,
    timezone=KYIV,
    dates=DateRange(date(2026, 11, 1), date(2026, 11, 1)),
    interval="hour",
    metrics=["pageviews"],
    filters=[],
  )

  counts = {0: 1, 12: 2, 23: 1}
  assert series(points, "pageviews") == [
    (f"2026-11-01T{hour:02d}:00:00+02:00", counts.get(hour, 0)) for hour in range(24)
  ]


async def test_timeseries_gives_23_hourly_buckets_on_kyivs_spring_forward_day(
  reader: ClickHouse, ch: AsyncClient, site_id: int
) -> None:
  await insert_events(
    ch,
    [
      page_view(site_id, datetime(2026, 3, 29, 0, 30, tzinfo=UTC)),  # 02:30 EET
      page_view(site_id, datetime(2026, 3, 29, 1, 30, tzinfo=UTC)),  # 04:30 EEST
      page_view(site_id, datetime(2026, 3, 29, 1, 45, tzinfo=UTC)),  # 04:45 EEST
    ],
  )

  points = await timeseries(
    reader,
    site_id,
    timezone=KYIV,
    dates=DateRange(date(2026, 3, 29), date(2026, 3, 29)),
    interval="hour",
    metrics=["pageviews"],
    filters=[],
  )

  expected = dict.fromkeys(SPRING_FORWARD_HOURS, 0) | {
    "2026-03-29T02:00:00+02:00": 1,
    "2026-03-29T04:00:00+03:00": 2,
  }
  assert len(points) == 23
  assert series(points, "pageviews") == list(expected.items())


async def test_timeseries_gives_25_hourly_buckets_on_kyivs_fall_back_day_with_each_03_00_its_own(
  reader: ClickHouse, ch: AsyncClient, site_id: int
) -> None:
  await insert_events(
    ch,
    [
      page_view(site_id, datetime(2026, 10, 25, 0, 30, tzinfo=UTC)),  # 03:30 EEST, the first
      page_view(site_id, datetime(2026, 10, 25, 1, 15, tzinfo=UTC)),  # 03:15 EET, the second
      page_view(site_id, datetime(2026, 10, 25, 1, 45, tzinfo=UTC)),  # 03:45 EET, the second
    ],
  )

  points = await timeseries(
    reader,
    site_id,
    timezone=KYIV,
    dates=DateRange(date(2026, 10, 25), date(2026, 10, 25)),
    interval="hour",
    metrics=["pageviews"],
    filters=[],
  )

  expected = dict.fromkeys(FALL_BACK_HOURS, 0) | {
    "2026-10-25T03:00:00+03:00": 1,
    "2026-10-25T03:00:00+02:00": 2,
  }
  assert len(points) == 25
  assert series(points, "pageviews") == list(expected.items())


async def test_timeseries_gives_zeros_for_every_bucket_of_an_empty_period(
  reader: ClickHouse, ch: AsyncClient, site_id: int
) -> None:
  await insert_events(ch, [page_view(site_id, datetime(2026, 11, 20, 12, tzinfo=UTC))])

  points = await timeseries(
    reader,
    site_id,
    timezone="UTC",
    dates=DateRange(date(2026, 11, 1), date(2026, 11, 3)),
    interval="day",
    metrics=ALL,
    filters=[],
  )

  assert [point.model_dump(exclude_none=True) for point in points] == [
    {"date": day} | dict.fromkeys(ALL, 0) for day in ["2026-11-01", "2026-11-02", "2026-11-03"]
  ]


async def test_timeseries_points_carry_only_the_metrics_asked(
  reader: ClickHouse, ch: AsyncClient, site_id: int
) -> None:
  await insert_events(ch, [page_view(site_id, datetime(2026, 11, 2, 12, tzinfo=UTC))])

  points = await timeseries(
    reader,
    site_id,
    timezone="UTC",
    dates=DateRange(date(2026, 11, 1), date(2026, 11, 3)),
    interval="day",
    metrics=["visits", "pageviews"],
    filters=[],
  )

  assert [point.model_dump(exclude_none=True) for point in points] == [
    {"date": "2026-11-01", "visits": 0, "pageviews": 0},
    {"date": "2026-11-02", "visits": 1, "pageviews": 1},
    {"date": "2026-11-03", "visits": 0, "pageviews": 0},
  ]


async def test_timeseries_daily_page_views_add_up_to_the_aggregate(
  reader: ClickHouse, site_id: int, seeded: list[EventRow]
) -> None:
  # The seed's ten UTC days, as Kyiv sees them: 2026-11-11 02:00 to 2026-11-21 02:00 local
  days = local_days(date(2026, 11, 11), date(2026, 11, 21))
  dates = DateRange(days[0], days[-1])

  points = await timeseries(
    reader,
    site_id,
    timezone=KYIV,
    dates=dates,
    interval="day",
    metrics=["pageviews", "events"],
    filters=[],
  )
  total = await aggregate(
    reader, site_id, timezone=KYIV, dates=dates, metrics=["pageviews", "events"], filters=[]
  )

  per_day = Counter(
    row.timestamp.astimezone(ZoneInfo(KYIV)).date() for row in seeded if row.name == "pageview"
  )
  assert series(points, "pageviews") == [(day.isoformat(), per_day[day]) for day in days]
  assert sum(value for _day, value in series(points, "pageviews")) == total["pageviews"]
  assert sum(value for _day, value in series(points, "events")) == total["events"]
  assert total["events"] == len(seeded)


async def test_timeseries_each_seeded_day_equals_the_answer_from_the_rows(
  reader: ClickHouse, site_id: int, seeded: list[EventRow]
) -> None:
  days = local_days(date(2026, 11, 12), date(2026, 11, 18))

  points = await timeseries(
    reader,
    site_id,
    timezone=KYIV,
    dates=DateRange(days[0], days[-1]),
    interval="day",
    metrics=ALL,
    filters=[],
  )

  expected = [
    {"date": day.isoformat()} | expected_metrics(seeded, *kyiv_day_bounds(day)) for day in days
  ]
  assert [point.model_dump(exclude_none=True) for point in points] == expected


# T19: the entry and exit page filters


@pytest.mark.parametrize("prop", ["entry_page", "exit_page"])
async def test_timeseries_with_an_entry_or_exit_page_filter_equals_the_answer_from_the_rows(
  reader: ClickHouse, site_id: int, seeded: list[EventRow], prop: str
) -> None:
  visits = list(visits_of(seeded).values())
  pages = Counter(entry_of(v) if prop == "entry_page" else exit_of(v) for v in visits)
  value = pages.most_common(1)[0][0]
  days = local_days(date(2026, 11, 12), date(2026, 11, 18))

  points = await timeseries(
    reader,
    site_id,
    timezone=KYIV,
    dates=DateRange(days[0], days[-1]),
    interval="day",
    metrics=ALL,
    filters=[Filter(prop, value)],
  )

  entry_page = value if prop == "entry_page" else None
  exit_page = value if prop == "exit_page" else None
  expected = [
    {"date": day.isoformat()}
    | expected_metrics(seeded, *kyiv_day_bounds(day), entry_page=entry_page, exit_page=exit_page)
    for day in days
  ]
  assert any(point["visits"] for point in expected), expected
  assert [point.model_dump(exclude_none=True) for point in points] == expected


async def test_timeseries_with_an_entry_page_filter_places_each_visit_and_its_events_by_hour(
  reader: ClickHouse, ch: AsyncClient, site_id: int
) -> None:
  start = datetime(2026, 11, 2, 9, 50, tzinfo=UTC)
  await insert_events(
    ch,
    [
      # Enters on /pricing at 09:50 and views / at 10:05: both events count, in their hours
      make_event(
        site_id,
        timestamp=start,
        session_start=start,
        session_id=1,
        visitor_id=1,
        pathname="/pricing",
      ),
      make_event(
        site_id,
        timestamp=start + timedelta(minutes=15),
        session_start=start,
        session_id=1,
        visitor_id=1,
        pathname="/",
      ),
      # Enters on / at 11:00: not kept
      page_view(site_id, datetime(2026, 11, 2, 11, 0, tzinfo=UTC)),
    ],
  )

  points = await timeseries(
    reader,
    site_id,
    timezone="UTC",
    dates=DateRange(date(2026, 11, 2), date(2026, 11, 2)),
    interval="hour",
    metrics=["visits", "pageviews"],
    filters=[Filter("entry_page", "/pricing")],
  )

  counted = {9: {"visits": 1, "pageviews": 1}, 10: {"visits": 0, "pageviews": 1}}
  assert [point.model_dump(exclude_none=True) for point in points] == [
    {"date": f"2026-11-02T{hour:02d}:00:00+00:00"}
    | counted.get(hour, {"visits": 0, "pageviews": 0})
    for hour in range(24)
  ]


# T38: the previous period's buckets, through the API (the one place the comparison is
# specified). Time is frozen at NOW, 2026-11-20 12:00 UTC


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


async def trend(
  api: Api, site: Site, params: dict[str, str], *, compare: bool = True
) -> dict[str, list[dict[str, object]]]:
  """The timeseries answer, asked with compare=previous_period unless told not to."""
  asked = {**params, "compare": "previous_period"} if compare else params
  response = await get_stats(api.client, api.caller, site.id, "timeseries", asked)
  assert response.status_code == 200, response.text
  body: dict[str, list[dict[str, object]]] = response.json()
  return body


def utc(month: int, day: int, hour: int = 10) -> datetime:
  return datetime(2026, month, day, hour, tzinfo=UTC)


async def test_compare_carries_the_previous_7_days_with_their_own_dates_zeros_included(
  api: Api, db_session: AsyncSession, ch: AsyncClient
) -> None:
  site = await site_of(db_session, api.caller)
  await insert_events(
    ch,
    [
      # The previous 7 days, Nov 7 to 13: two visitors on the 9th, one on the 13th, even
      # after 12:00, since the buckets are whole days
      page_view(site.id, utc(11, 9), visitor_id=1),
      page_view(site.id, utc(11, 9, 15), visitor_id=2),
      page_view(site.id, utc(11, 13, 20), visitor_id=3),
      # The 7 days to now: one visitor on the 15th and one on the 20th
      page_view(site.id, utc(11, 15), visitor_id=4),
      page_view(site.id, utc(11, 20, 11), visitor_id=5),
      # Before both
      page_view(site.id, utc(11, 6), visitor_id=6),
    ],
  )

  body = await trend(api, site, {"period": "7d", "metrics": "visitors,pageviews"})

  assert set(body) == {"results", "comparison"}
  current = {"2026-11-15": (1, 1), "2026-11-20": (1, 1)}
  assert body["results"] == [
    {"date": day, "visitors": current.get(day, (0, 0))[0], "pageviews": current.get(day, (0, 0))[1]}
    for day in [f"2026-11-{n}" for n in range(14, 21)]
  ]
  previous = {"2026-11-09": (2, 2), "2026-11-13": (1, 1)}
  assert body["comparison"] == [
    {
      "date": day,
      "visitors": previous.get(day, (0, 0))[0],
      "pageviews": previous.get(day, (0, 0))[1],
    }
    for day in [f"2026-11-{n:02d}" for n in range(7, 14)]
  ]


async def test_compare_is_absent_without_compare(
  api: Api, db_session: AsyncSession, ch: AsyncClient
) -> None:
  site = await site_of(db_session, api.caller)
  await insert_events(ch, [page_view(site.id, utc(11, 9)), page_view(site.id, utc(11, 20, 11))])

  body = await trend(api, site, {"period": "7d"}, compare=False)

  assert set(body) == {"results"}
  assert len(body["results"]) == 7


async def test_compare_month_mid_way_has_fewer_buckets_than_the_results(
  api: Api, db_session: AsyncSession, ch: AsyncClient
) -> None:
  site = await site_of(db_session, api.caller)
  await insert_events(
    ch,
    [
      page_view(site.id, utc(10, 12)),
      page_view(site.id, utc(10, 31)),
      page_view(site.id, utc(11, 2)),
    ],
  )

  body = await trend(api, site, {"period": "month"})

  # Nov 1 to 30 on the chart; compared with Oct 12 to 31, the 20 days before the month's
  # first 20 (today is the 20th)
  assert [point["date"] for point in body["results"]] == [f"2026-11-{n:02d}" for n in range(1, 31)]
  comparison = body["comparison"]
  assert [point["date"] for point in comparison] == [f"2026-10-{n}" for n in range(12, 32)]
  assert {point["date"]: point["visitors"] for point in comparison if point["visitors"]} == {
    "2026-10-12": 1,
    "2026-10-31": 1,
  }


async def test_compare_today_pairs_hour_by_hour_with_the_whole_of_yesterday(
  api: Api, db_session: AsyncSession, ch: AsyncClient
) -> None:
  site = await site_of(db_session, api.caller)
  await insert_events(
    ch,
    [
      # Yesterday at 10:30 and at 18:30, after the time it is now
      page_view(site.id, datetime(2026, 11, 19, 10, 30, tzinfo=UTC), visitor_id=1),
      page_view(site.id, datetime(2026, 11, 19, 18, 30, tzinfo=UTC), visitor_id=2),
      page_view(site.id, datetime(2026, 11, 20, 9, 30, tzinfo=UTC), visitor_id=3),
    ],
  )

  body = await trend(api, site, {"period": "today"})

  assert len(body["results"]) == 24
  assert body["results"][0]["date"] == "2026-11-20T00:00:00+00:00"
  comparison = body["comparison"]
  assert [point["date"] for point in comparison] == [
    f"2026-11-19T{hour:02d}:00:00+00:00" for hour in range(24)
  ]
  assert [point["visitors"] for point in comparison] == [
    1 if hour in (10, 18) else 0 for hour in range(24)
  ]


async def test_compare_a_day_after_a_clock_change_has_its_25_hours_paired_by_index(
  api: Api, db_session: AsyncSession
) -> None:
  # Kyiv's clocks went back on 2026-10-25: that day has 25 hours, 03:00 twice
  site = await site_of(db_session, api.caller, timezone=KYIV)

  body = await trend(
    api, site, {"period": "custom", "from": "2026-10-26", "to": "2026-10-26", "interval": "hour"}
  )

  assert len(body["results"]) == 24
  assert [point["date"] for point in body["comparison"]] == FALL_BACK_HOURS
  assert len(body["comparison"]) == 25
  assert all(point["visitors"] == 0 for point in body["comparison"])
