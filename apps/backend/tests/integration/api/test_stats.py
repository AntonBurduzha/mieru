"""The stats API: aggregate, timeseries, breakdown and realtime for a member of the site's
organization (D1 to D4), and the Redis cache in front of all four.

The app runs on the test's session, Redis 15 and ClickHouse mieru_test; the site's events go
into ClickHouse under the Postgres site's id. Time is frozen at NOW for every stats request,
so "today" is 2026-11-20. A 404 test first shows the route answering for the caller's own
site, so its 404 comes from the tenant check, not from a route that isn't there.
"""

import re
from collections.abc import AsyncIterator, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import UUID
from zoneinfo import ZoneInfo

import httpx
import pytest
import time_machine
from clickhouse_connect.driver.asyncclient import AsyncClient
from fastapi import FastAPI
from pydantic import AnyHttpUrl, Secret
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession
from tests.factories import insert_events, make_event, make_membership, make_organization, make_site
from tests.integration.api.conftest import (
  ME,
  SITES,
  RegisterVerified,
  auth_settings_for,
  build_auth_app,
  cookie,
  fresh_ip,
  log_in,
)
from tests.integration.conftest import serve
from tests.integration.test_tenant_isolation import guarded_calls

from mieru.core.config import Settings
from mieru.models import Organization, Site, User

pytestmark = pytest.mark.integration

NOW = datetime(2026, 11, 20, 12, 0, tzinfo=UTC)
KYIV = "Europe/Kyiv"
# The largest id a sites row can hold (int4): the sequence never gets near it
UNKNOWN_SITE_ID = 2**31 - 1
# Nothing listens on port 1
DEAD_READER_URL = "http://mieru_reader:mieru@127.0.0.1:1/mieru_test"
HEADLINE = ["visitors", "visits", "pageviews", "bounce_rate", "visit_duration"]
ENDPOINTS = [
  pytest.param("aggregate", id="aggregate"),
  pytest.param("timeseries", id="timeseries"),
]


@dataclass(frozen=True)
class Member:
  """A verified user, logged in, who owns the organization they got at signup."""

  token: str
  organization: Organization

  @property
  def headers(self) -> dict[str, str]:
    return cookie(self.token)


@pytest.fixture
async def member(
  auth_client: httpx.AsyncClient, register_verified: RegisterVerified, db_session: AsyncSession
) -> Member:
  return await new_member(auth_client, register_verified, db_session)


async def new_member(
  auth_client: httpx.AsyncClient, register_verified: RegisterVerified, db_session: AsyncSession
) -> Member:
  """A verified user, logged in, with the organization they got at signup."""
  account = await register_verified()
  token = await log_in(auth_client, account.email, account.password, ip=fresh_ip())
  response = await auth_client.get(ME, headers=cookie(token))
  assert response.status_code == 200, response.text
  organization = await db_session.get(Organization, UUID(response.json()["organizations"][0]["id"]))
  assert organization is not None
  return Member(token=token, organization=organization)


async def site_of(session: AsyncSession, member: Member, *, timezone: str = "UTC") -> Site:
  """A committed site of the member's organization."""
  site = await make_site(session, organization=member.organization, timezone=timezone)
  await session.commit()
  return site


def stats_path(site_id: int, endpoint: str) -> str:
  return f"{SITES}/{site_id}/stats/{endpoint}"


async def get_stats(
  client: httpx.AsyncClient,
  member: Member,
  site_id: int,
  endpoint: str,
  params: Mapping[str, str] | None = None,
  *,
  at: datetime = NOW,
) -> httpx.Response:
  """The stats request, with time frozen at NOW, or at another moment when asked."""
  with time_machine.travel(at, tick=False):
    return await client.get(
      stats_path(site_id, endpoint), params=params or {}, headers=member.headers
    )


def page_view(site_id: int, at: datetime, **overrides: object) -> dict[str, object]:
  """A one-view visit at that instant."""
  return make_event(site_id, timestamp=at, session_start=at, **overrides)


def value(number: int) -> dict[str, object]:
  return {"value": number, "change": None}


def error(response: httpx.Response) -> dict[str, object]:
  body = response.json()["error"]
  assert isinstance(body, dict)
  return body


# Both shapes


async def test_aggregate_answers_the_metrics_asked_in_their_order(
  auth_client: httpx.AsyncClient, member: Member, db_session: AsyncSession, ch: AsyncClient
) -> None:
  site = await site_of(db_session, member)
  start = NOW - timedelta(hours=2)
  await insert_events(
    ch,
    [
      # One visit with two page views, and a one-view visit by someone else
      make_event(site.id, timestamp=start, session_id=1, session_start=start, visitor_id=1),
      make_event(
        site.id,
        timestamp=start + timedelta(seconds=30),
        session_id=1,
        session_start=start,
        visitor_id=1,
        pathname="/pricing",
      ),
      page_view(site.id, NOW - timedelta(hours=1), session_id=2, visitor_id=2),
      # Yesterday: outside the period
      page_view(site.id, NOW - timedelta(days=1), session_id=3, visitor_id=3),
    ],
  )

  response = await get_stats(
    auth_client,
    member,
    site.id,
    "aggregate",
    {"period": "today", "metrics": "pageviews,visitors,visits"},
  )

  assert response.status_code == 200, response.text
  assert response.json() == {
    "results": {"pageviews": value(3), "visitors": value(2), "visits": value(2)}
  }
  assert list(response.json()["results"]) == ["pageviews", "visitors", "visits"]


async def test_timeseries_answers_one_point_per_day_with_only_the_metrics_asked(
  auth_client: httpx.AsyncClient, member: Member, db_session: AsyncSession, ch: AsyncClient
) -> None:
  site = await site_of(db_session, member)
  await insert_events(
    ch,
    [
      page_view(site.id, datetime(2026, 11, 15, 9, tzinfo=UTC), visitor_id=1),
      page_view(site.id, datetime(2026, 11, 15, 10, tzinfo=UTC), visitor_id=1),
      page_view(site.id, datetime(2026, 11, 20, 11, tzinfo=UTC), visitor_id=2),
    ],
  )

  response = await get_stats(
    auth_client, member, site.id, "timeseries", {"period": "7d", "metrics": "pageviews,visitors"}
  )

  assert response.status_code == 200, response.text
  empty = {"pageviews": 0, "visitors": 0}
  counted = {
    "2026-11-15": {"pageviews": 2, "visitors": 1},
    "2026-11-20": {"pageviews": 1, "visitors": 1},
  }
  assert response.json() == {
    "results": [
      {"date": day} | counted.get(day, empty) for day in [f"2026-11-{n}" for n in range(14, 21)]
    ]
  }


async def test_aggregate_applies_the_filters(
  auth_client: httpx.AsyncClient, member: Member, db_session: AsyncSession, ch: AsyncClient
) -> None:
  site = await site_of(db_session, member)
  today = NOW - timedelta(hours=1)
  await insert_events(
    ch,
    [
      page_view(site.id, today, source="Google", country="DE", pathname="/pricing"),
      page_view(site.id, today, source="Google", country="NL", pathname="/pricing"),
      page_view(site.id, today, source="Direct", country="DE", pathname="/pricing"),
      page_view(site.id, today, source="Google", country="DE", pathname="/"),
    ],
  )

  response = await get_stats(
    auth_client,
    member,
    site.id,
    "aggregate",
    {
      "period": "today",
      "metrics": "pageviews,visits",
      "filters": "source==Google;country==DE;page==/pricing",
    },
  )

  assert response.status_code == 200, response.text
  assert response.json() == {"results": {"pageviews": value(1), "visits": value(1)}}


async def test_custom_reads_from_and_to_inclusive_in_the_sites_timezone(
  auth_client: httpx.AsyncClient, member: Member, db_session: AsyncSession, ch: AsyncClient
) -> None:
  site = await site_of(db_session, member, timezone=KYIV)
  await insert_events(
    ch,
    [
      page_view(site.id, datetime(2026, 10, 31, 21, 59, tzinfo=UTC)),  # 23:59 on 31 Oct
      page_view(site.id, datetime(2026, 10, 31, 22, 0, tzinfo=UTC)),  # 00:00 on 1 Nov
      page_view(site.id, datetime(2026, 11, 3, 21, 59, tzinfo=UTC)),  # 23:59 on 3 Nov
      page_view(site.id, datetime(2026, 11, 3, 22, 0, tzinfo=UTC)),  # 00:00 on 4 Nov
    ],
  )

  response = await get_stats(
    auth_client,
    member,
    site.id,
    "aggregate",
    {"period": "custom", "from": "2026-11-01", "to": "2026-11-03", "metrics": "pageviews"},
  )

  assert response.status_code == 200, response.text
  assert response.json() == {"results": {"pageviews": value(2)}}


# Defaults


async def test_aggregate_defaults_to_30d_and_the_five_headline_metrics(
  auth_client: httpx.AsyncClient, member: Member, db_session: AsyncSession, ch: AsyncClient
) -> None:
  site = await site_of(db_session, member)
  await insert_events(
    ch,
    [
      # The first of the 30 days, 2026-10-22, is in; the day before is out
      page_view(site.id, datetime(2026, 10, 22, 0, 0, tzinfo=UTC)),
      page_view(site.id, datetime(2026, 10, 21, 23, 59, 59, tzinfo=UTC)),
      page_view(site.id, NOW - timedelta(minutes=5)),
    ],
  )

  response = await get_stats(auth_client, member, site.id, "aggregate")

  assert response.status_code == 200, response.text
  results = response.json()["results"]
  assert list(results) == HEADLINE
  assert results == {
    "visitors": value(2),
    "visits": value(2),
    "pageviews": value(2),
    "bounce_rate": value(100),
    "visit_duration": value(0),
  }


async def test_timeseries_defaults_to_30_days_of_visitors(
  auth_client: httpx.AsyncClient, member: Member, db_session: AsyncSession, ch: AsyncClient
) -> None:
  site = await site_of(db_session, member)
  await insert_events(ch, [page_view(site.id, datetime(2026, 10, 22, 8, tzinfo=UTC))])

  response = await get_stats(auth_client, member, site.id, "timeseries")

  assert response.status_code == 200, response.text
  first = datetime(2026, 10, 22, tzinfo=UTC).date()
  days = [(first + timedelta(days=n)).isoformat() for n in range(30)]
  assert response.json() == {
    "results": [{"date": day, "visitors": 1 if day == "2026-10-22" else 0} for day in days]
  }


async def test_timeseries_for_today_defaults_to_hourly_buckets_in_the_sites_timezone(
  auth_client: httpx.AsyncClient, member: Member, db_session: AsyncSession, ch: AsyncClient
) -> None:
  site = await site_of(db_session, member, timezone=KYIV)
  # 10:15 in Kyiv; NOW is 14:00 there
  await insert_events(ch, [page_view(site.id, datetime(2026, 11, 20, 8, 15, tzinfo=UTC))])

  response = await get_stats(auth_client, member, site.id, "timeseries", {"period": "today"})

  assert response.status_code == 200, response.text
  assert response.json() == {
    "results": [
      {"date": f"2026-11-20T{hour:02d}:00:00+02:00", "visitors": 1 if hour == 10 else 0}
      for hour in range(24)
    ]
  }


async def test_timeseries_for_today_by_day_when_asked(
  auth_client: httpx.AsyncClient, member: Member, db_session: AsyncSession, ch: AsyncClient
) -> None:
  site = await site_of(db_session, member)
  await insert_events(ch, [page_view(site.id, NOW - timedelta(hours=1))])

  response = await get_stats(
    auth_client, member, site.id, "timeseries", {"period": "today", "interval": "day"}
  )

  assert response.status_code == 200, response.text
  assert response.json() == {"results": [{"date": "2026-11-20", "visitors": 1}]}


# Refusals


@pytest.mark.parametrize(
  ("endpoint", "params", "reason"),
  [
    pytest.param(
      "aggregate", {"metrics": "visitors,clicks"}, "unknown_metric", id="unknown_metric"
    ),
    pytest.param(
      "timeseries", {"metrics": "conversion_rate"}, "unknown_metric", id="unknown_metric_series"
    ),
    pytest.param("aggregate", {"filters": "source"}, "malformed_filter", id="malformed_filter"),
    pytest.param("aggregate", {"filters": "city==Kyiv"}, "unknown_filter", id="unknown_filter"),
    pytest.param(
      "timeseries", {"filters": "goal==1"}, "unknown_filter", id="unknown_filter_series"
    ),
    pytest.param(
      "aggregate",
      {"filters": "source==Google;source==Bing"},
      "duplicate_filter",
      id="duplicate_filter",
    ),
    pytest.param(
      "aggregate", {"filters": "page==/" + "a" * 2000}, "filter_too_long", id="filter_too_long"
    ),
    pytest.param(
      "aggregate", {"period": "custom", "from": "2026-11-01"}, "dates_required", id="dates_required"
    ),
    pytest.param(
      "aggregate",
      {"period": "30d", "from": "2026-11-01", "to": "2026-11-02"},
      "dates_without_custom",
      id="dates_without_custom",
    ),
    pytest.param(
      "aggregate",
      {"from": "2026-11-01", "to": "2026-11-02"},
      "dates_without_custom",
      id="dates_without_a_period",
    ),
    pytest.param(
      "aggregate",
      {"period": "custom", "from": "2026-11-03", "to": "2026-11-01"},
      "from_after_to",
      id="from_after_to",
    ),
    pytest.param(
      "timeseries",
      {"period": "custom", "from": "2025-01-01", "to": "2026-11-01"},
      "range_too_long",
      id="range_too_long",
    ),
    pytest.param(
      "timeseries",
      {"period": "30d", "interval": "hour"},
      "interval_too_fine",
      id="interval_too_fine",
    ),
    pytest.param("breakdown", {}, "property_required", id="property_required"),
    pytest.param(
      "breakdown", {"metrics": "visitors"}, "property_required", id="property_required_metrics"
    ),
    pytest.param(
      "breakdown",
      {"property": "page", "metrics": "visitors,visits"},
      "unsupported_metric",
      id="unsupported_metric_page",
    ),
    pytest.param(
      "breakdown",
      {"property": "entry_page", "metrics": "pageviews"},
      "unsupported_metric",
      id="unsupported_metric_entry_page",
    ),
    pytest.param(
      "breakdown",
      {"property": "exit_page", "metrics": "visitors"},
      "unsupported_metric",
      id="unsupported_metric_exit_page",
    ),
    pytest.param(
      "breakdown",
      {"property": "source", "metrics": "clicks"},
      "unknown_metric",
      id="unknown_metric_breakdown",
    ),
    pytest.param(
      "breakdown",
      {"property": "source", "filters": "goal==1"},
      "unknown_filter",
      id="unknown_filter_breakdown",
    ),
    pytest.param(
      "breakdown",
      {"property": "source", "filters": "entry_page==/;entry_page==/a"},
      "duplicate_filter",
      id="duplicate_filter_breakdown",
    ),
    pytest.param(
      "breakdown",
      {"property": "source", "period": "custom", "from": "2026-11-01"},
      "dates_required",
      id="dates_required_breakdown",
    ),
  ],
)
async def test_each_refusal_is_422_validation_failed_with_its_reason(
  auth_client: httpx.AsyncClient,
  member: Member,
  db_session: AsyncSession,
  endpoint: str,
  params: dict[str, str],
  reason: str,
) -> None:
  site = await site_of(db_session, member)

  response = await get_stats(auth_client, member, site.id, endpoint, params)

  assert response.status_code == 422, response.text
  assert error(response)["code"] == "validation_failed"
  assert error(response)["details"] == {"reason": reason}


@pytest.mark.parametrize(
  ("endpoint", "params", "field"),
  [
    pytest.param("aggregate", {"period": "week"}, "period", id="unknown_period"),
    pytest.param("timeseries", {"period": "week"}, "period", id="unknown_period_series"),
    pytest.param(
      "aggregate",
      {"period": "custom", "from": "not-a-date", "to": "2026-11-02"},
      "from",
      id="bad_from",
    ),
    pytest.param(
      "timeseries",
      {"period": "custom", "from": "2026-11-01", "to": "2026-13-01"},
      "to",
      id="bad_to",
    ),
    pytest.param("timeseries", {"interval": "minute"}, "interval", id="unknown_interval"),
    pytest.param("breakdown", {"property": "city"}, "property", id="unknown_property"),
    pytest.param("breakdown", {"property": "goal"}, "property", id="goal_property_after_the_mvp"),
    pytest.param("breakdown", {"property": "source", "limit": "0"}, "limit", id="limit_0"),
    pytest.param("breakdown", {"property": "source", "limit": "101"}, "limit", id="limit_101"),
    pytest.param("breakdown", {"property": "source", "page": "0"}, "page", id="page_0"),
    pytest.param("breakdown", {"property": "source", "page": "1001"}, "page", id="page_1001"),
    pytest.param("breakdown", {"property": "source", "period": "week"}, "period", id="period_bd"),
  ],
)
async def test_an_unknown_period_or_interval_or_a_bad_date_is_fastapis_own_422(
  auth_client: httpx.AsyncClient,
  member: Member,
  db_session: AsyncSession,
  endpoint: str,
  params: dict[str, str],
  field: str,
) -> None:
  site = await site_of(db_session, member)

  response = await get_stats(auth_client, member, site.id, endpoint, params)

  assert response.status_code == 422, response.text
  body = error(response)
  assert body["code"] == "validation_failed"
  details = body["details"]
  assert isinstance(details, dict)
  assert "reason" not in details
  assert [problem["loc"] for problem in details["errors"]] == [["query", field]]


@pytest.mark.parametrize(
  ("dates", "timezone"),
  [
    # The day after 9999-12-31 is past Python's last date
    pytest.param({"from": "9999-12-30", "to": "9999-12-31"}, "UTC", id="year_9999"),
    # Kyiv's midnight of 0001-01-01 is before Python's first UTC instant
    pytest.param({"from": "0001-01-01", "to": "0001-01-02"}, "Europe/Kyiv", id="year_1"),
  ],
)
async def test_dates_outside_1970_to_2105_are_fastapis_own_422(
  auth_client: httpx.AsyncClient,
  member: Member,
  db_session: AsyncSession,
  dates: dict[str, str],
  timezone: str,
) -> None:
  site = await site_of(db_session, member, timezone=timezone)

  response = await get_stats(
    auth_client, member, site.id, "aggregate", {"period": "custom", **dates}
  )

  assert response.status_code == 422, response.text
  body = error(response)
  assert body["code"] == "validation_failed"
  details = body["details"]
  assert isinstance(details, dict)
  assert "reason" not in details
  assert [problem["loc"] for problem in details["errors"]] == [["query", "from"], ["query", "to"]]


# Who may read


async def test_a_member_who_is_not_the_owner_reads_the_stats(
  auth_client: httpx.AsyncClient, member: Member, db_session: AsyncSession, ch: AsyncClient
) -> None:
  user_id = UUID((await auth_client.get(ME, headers=member.headers)).json()["id"])
  organization = await make_organization(db_session)
  user = await db_session.get(User, user_id)
  assert user is not None
  await make_membership(db_session, user=user, organization=organization, role="member")
  site = await make_site(db_session, organization=organization)
  await db_session.commit()
  await insert_events(ch, [page_view(site.id, NOW - timedelta(hours=1))])

  response = await get_stats(
    auth_client, member, site.id, "aggregate", {"period": "today", "metrics": "visitors"}
  )

  assert response.status_code == 200, response.text
  assert response.json() == {"results": {"visitors": value(1)}}


@pytest.mark.parametrize("endpoint", ENDPOINTS)
async def test_stats_of_another_organizations_site_answer_404(
  auth_client: httpx.AsyncClient,
  member: Member,
  db_session: AsyncSession,
  ch: AsyncClient,
  endpoint: str,
) -> None:
  own = await site_of(db_session, member)
  foreign = await make_site(db_session)
  await db_session.commit()
  await insert_events(ch, [page_view(foreign.id, NOW - timedelta(hours=1))])
  control = await get_stats(auth_client, member, own.id, endpoint)
  assert control.status_code == 200, control.text

  response = await get_stats(auth_client, member, foreign.id, endpoint)

  assert response.status_code == 404, response.text
  assert error(response)["code"] == "not_found"


@pytest.mark.parametrize("endpoint", ENDPOINTS)
async def test_stats_of_an_unknown_site_answer_404(
  auth_client: httpx.AsyncClient, member: Member, db_session: AsyncSession, endpoint: str
) -> None:
  own = await site_of(db_session, member)
  control = await get_stats(auth_client, member, own.id, endpoint)
  assert control.status_code == 200, control.text

  response = await get_stats(auth_client, member, UNKNOWN_SITE_ID, endpoint)

  assert response.status_code == 404, response.text
  assert error(response)["code"] == "not_found"


# ClickHouse unavailable


@pytest.fixture
async def dead_reader_client(
  settings: Settings, tmp_path: Path, db_session: AsyncSession, auth_client: httpx.AsyncClient
) -> AsyncIterator[httpx.AsyncClient]:
  """A second api app on the same session and Redis, whose reader points at a dead port."""
  dead = auth_settings_for(
    settings, tmp_path, clickhouse_reader_url=Secret(AnyHttpUrl(DEAD_READER_URL))
  )
  async with serve(build_auth_app(dead, db_session)) as client:
    yield client


@pytest.mark.parametrize("endpoint", ENDPOINTS)
async def test_stats_answer_503_stats_unavailable_when_clickhouse_is_unavailable(
  member: Member,
  db_session: AsyncSession,
  dead_reader_client: httpx.AsyncClient,
  endpoint: str,
) -> None:
  site = await site_of(db_session, member)

  response = await get_stats(dead_reader_client, member, site.id, endpoint)

  assert response.status_code == 503, response.text
  body = error(response)
  assert body["code"] == "stats_unavailable"
  assert set(body) == {"code", "message", "details"}


# T19: breakdown and realtime

BREAKDOWN_AND_REALTIME = [
  pytest.param("breakdown", {"property": "source"}, id="breakdown"),
  pytest.param("realtime", {}, id="realtime"),
]
FOUR_ENDPOINTS = [
  pytest.param("aggregate", {"period": "today"}, id="aggregate"),
  pytest.param("timeseries", {"period": "today"}, id="timeseries"),
  pytest.param("breakdown", {"property": "source", "period": "today"}, id="breakdown"),
  pytest.param("realtime", {}, id="realtime"),
]


def three_visits(site_id: int) -> list[dict[str, object]]:
  """Today: A enters on /pricing and views /, B views /, C views /pricing; all Direct."""
  start = NOW - timedelta(hours=3)
  return [
    make_event(
      site_id, timestamp=start, session_start=start, session_id=1, visitor_id=1, pathname="/pricing"
    ),
    make_event(
      site_id,
      timestamp=start + timedelta(seconds=30),
      session_start=start,
      session_id=1,
      visitor_id=1,
      pathname="/",
    ),
    page_view(site_id, NOW - timedelta(hours=2), session_id=2, visitor_id=2, pathname="/"),
    page_view(site_id, NOW - timedelta(hours=1), session_id=3, visitor_id=3, pathname="/pricing"),
  ]


async def test_breakdown_answers_rows_with_the_property_and_the_metrics_asked(
  auth_client: httpx.AsyncClient, member: Member, db_session: AsyncSession, ch: AsyncClient
) -> None:
  site = await site_of(db_session, member)
  start = NOW - timedelta(hours=2)
  await insert_events(
    ch,
    [
      # Google: two visitors, three page views; Direct: one
      make_event(
        site.id, timestamp=start, session_id=1, session_start=start, visitor_id=1, source="Google"
      ),
      make_event(
        site.id,
        timestamp=start + timedelta(seconds=30),
        session_id=1,
        session_start=start,
        visitor_id=1,
        source="Google",
      ),
      page_view(site.id, NOW - timedelta(hours=1), session_id=2, visitor_id=2, source="Google"),
      page_view(site.id, NOW - timedelta(hours=1), session_id=3, visitor_id=3, source="Direct"),
      # Yesterday: outside the period
      page_view(site.id, NOW - timedelta(days=1), session_id=4, visitor_id=4, source="Bing"),
    ],
  )

  response = await get_stats(
    auth_client,
    member,
    site.id,
    "breakdown",
    {"property": "source", "period": "today", "metrics": "pageviews,visitors"},
  )

  assert response.status_code == 200, response.text
  assert response.json() == {
    "results": [
      {"source": "Google", "pageviews": 3, "visitors": 2},
      {"source": "Direct", "pageviews": 1, "visitors": 1},
    ]
  }


async def test_breakdown_defaults_to_30d_visitors_and_ten_rows(
  auth_client: httpx.AsyncClient, member: Member, db_session: AsyncSession, ch: AsyncClient
) -> None:
  site = await site_of(db_session, member)
  await insert_events(
    ch,
    [
      # One visitor each, so the rows come by value: a-first-day, then s01 to s11
      *[
        page_view(site.id, datetime(2026, 11, 19, 10, n, tzinfo=UTC), source=f"s{n:02d}")
        for n in range(1, 12)
      ],
      # The first of the 30 days, 2026-10-22, is in; the day before is out
      page_view(site.id, datetime(2026, 10, 22, 0, 0, tzinfo=UTC), source="a-first-day"),
      page_view(site.id, datetime(2026, 10, 21, 23, 59, 59, tzinfo=UTC), source="a-outside"),
    ],
  )

  first = await get_stats(auth_client, member, site.id, "breakdown", {"property": "source"})
  second = await get_stats(
    auth_client, member, site.id, "breakdown", {"property": "source", "page": "2"}
  )

  assert first.status_code == 200, first.text
  assert first.json() == {
    "results": [{"source": "a-first-day", "visitors": 1}]
    + [{"source": f"s{n:02d}", "visitors": 1} for n in range(1, 10)],
    "next_page": 2,
  }
  assert second.status_code == 200, second.text
  assert second.json() == {
    "results": [{"source": "s10", "visitors": 1}, {"source": "s11", "visitors": 1}]
  }


@pytest.mark.parametrize(
  ("prop", "expected"),
  [
    pytest.param(
      "entry_page",
      [{"entry_page": "/pricing", "visits": 2}, {"entry_page": "/", "visits": 1}],
      id="entry_page_by_visits",
    ),
    pytest.param(
      "exit_page",
      [{"exit_page": "/", "visits": 2}, {"exit_page": "/pricing", "visits": 1}],
      id="exit_page_by_visits",
    ),
    pytest.param(
      "page",
      [{"page": "/", "visitors": 2}, {"page": "/pricing", "visitors": 2}],
      id="page_by_visitors",
    ),
  ],
)
async def test_breakdown_of_a_page_property_defaults_to_its_order_metric(
  auth_client: httpx.AsyncClient,
  member: Member,
  db_session: AsyncSession,
  ch: AsyncClient,
  prop: str,
  expected: list[dict[str, object]],
) -> None:
  site = await site_of(db_session, member)
  await insert_events(ch, three_visits(site.id))

  response = await get_stats(
    auth_client, member, site.id, "breakdown", {"property": prop, "period": "today"}
  )

  assert response.status_code == 200, response.text
  assert response.json() == {"results": expected}


async def test_breakdown_pages_with_limit_and_page(
  auth_client: httpx.AsyncClient, member: Member, db_session: AsyncSession, ch: AsyncClient
) -> None:
  site = await site_of(db_session, member)
  # A has 5 visitors, B 4, C 3, D 2, E 1
  await insert_events(
    ch,
    [
      page_view(site.id, NOW - timedelta(minutes=10 + n), source=source)
      for count, source in zip(range(5, 0, -1), "ABCDE", strict=True)
      for n in range(count)
    ],
  )

  pages = [
    await get_stats(
      auth_client,
      member,
      site.id,
      "breakdown",
      {"property": "source", "period": "today", "limit": "2", "page": str(number)},
    )
    for number in (1, 2, 3, 4)
  ]

  assert [page.status_code for page in pages] == [200] * 4, [page.text for page in pages]
  assert [page.json() for page in pages] == [
    {"results": [{"source": "A", "visitors": 5}, {"source": "B", "visitors": 4}], "next_page": 2},
    {"results": [{"source": "C", "visitors": 3}, {"source": "D", "visitors": 2}], "next_page": 3},
    {"results": [{"source": "E", "visitors": 1}]},
    {"results": []},
  ]


async def test_breakdown_applies_the_filters(
  auth_client: httpx.AsyncClient, member: Member, db_session: AsyncSession, ch: AsyncClient
) -> None:
  site = await site_of(db_session, member)
  today = NOW - timedelta(hours=1)
  await insert_events(
    ch,
    [
      page_view(site.id, today, source="Google", country="DE", pathname="/pricing"),
      page_view(site.id, today, source="Google", country="NL", pathname="/pricing"),
      page_view(site.id, today, source="Direct", country="DE", pathname="/pricing"),
      page_view(site.id, today, source="Google", country="DE", pathname="/"),
    ],
  )

  response = await get_stats(
    auth_client,
    member,
    site.id,
    "breakdown",
    {
      "property": "source",
      "period": "today",
      "metrics": "visitors,visits",
      "filters": "country==DE;page==/pricing",
    },
  )

  assert response.status_code == 200, response.text
  assert response.json() == {
    "results": [
      {"source": "Direct", "visitors": 1, "visits": 1},
      {"source": "Google", "visitors": 1, "visits": 1},
    ]
  }


@pytest.mark.parametrize(
  ("endpoint", "params", "expected"),
  [
    pytest.param(
      "aggregate",
      {"metrics": "visits,pageviews", "filters": "entry_page==/pricing"},
      {"results": {"visits": value(2), "pageviews": value(3)}},
      id="aggregate_entry_page",
    ),
    pytest.param(
      "aggregate",
      {"metrics": "visits,pageviews", "filters": "exit_page==/"},
      {"results": {"visits": value(2), "pageviews": value(3)}},
      id="aggregate_exit_page",
    ),
    pytest.param(
      "timeseries",
      {"interval": "day", "metrics": "visits,visitors", "filters": "entry_page==/pricing"},
      {"results": [{"date": "2026-11-20", "visits": 2, "visitors": 2}]},
      id="timeseries_entry_page",
    ),
    pytest.param(
      "breakdown",
      {"property": "page", "filters": "exit_page==/pricing"},
      {"results": [{"page": "/pricing", "visitors": 1}]},
      id="breakdown_exit_page",
    ),
  ],
)
async def test_each_endpoint_applies_entry_and_exit_page_filters(
  auth_client: httpx.AsyncClient,
  member: Member,
  db_session: AsyncSession,
  ch: AsyncClient,
  endpoint: str,
  params: dict[str, str],
  expected: dict[str, object],
) -> None:
  site = await site_of(db_session, member)
  await insert_events(ch, three_visits(site.id))

  response = await get_stats(auth_client, member, site.id, endpoint, {"period": "today", **params})

  assert response.status_code == 200, response.text
  assert response.json() == expected


async def test_realtime_answers_the_visitors_of_the_last_5_minutes(
  auth_client: httpx.AsyncClient, member: Member, db_session: AsyncSession, ch: AsyncClient
) -> None:
  site = await site_of(db_session, member)
  await insert_events(
    ch,
    [
      # Visitor 1 twice, visitor 2 once in the window; visitor 3 six minutes ago
      page_view(site.id, NOW - timedelta(minutes=4), visitor_id=1, session_id=1),
      page_view(site.id, NOW - timedelta(minutes=2), visitor_id=1, session_id=1, name="signup"),
      page_view(site.id, NOW - timedelta(minutes=1), visitor_id=2, session_id=2),
      page_view(site.id, NOW - timedelta(minutes=6), visitor_id=3, session_id=3),
    ],
  )

  response = await get_stats(auth_client, member, site.id, "realtime")

  assert response.status_code == 200, response.text
  assert response.json() == {"visitors": 2}


@pytest.mark.parametrize(("endpoint", "params"), BREAKDOWN_AND_REALTIME)
async def test_breakdown_and_realtime_of_another_organizations_site_answer_404(
  auth_client: httpx.AsyncClient,
  member: Member,
  db_session: AsyncSession,
  ch: AsyncClient,
  endpoint: str,
  params: dict[str, str],
) -> None:
  own = await site_of(db_session, member)
  foreign = await make_site(db_session)
  await db_session.commit()
  await insert_events(ch, [page_view(foreign.id, NOW - timedelta(minutes=1))])
  control = await get_stats(auth_client, member, own.id, endpoint, params)
  assert control.status_code == 200, control.text

  response = await get_stats(auth_client, member, foreign.id, endpoint, params)

  assert response.status_code == 404, response.text
  assert error(response)["code"] == "not_found"


@pytest.mark.parametrize(("endpoint", "params"), BREAKDOWN_AND_REALTIME)
async def test_breakdown_and_realtime_of_an_unknown_site_answer_404(
  auth_client: httpx.AsyncClient,
  member: Member,
  db_session: AsyncSession,
  endpoint: str,
  params: dict[str, str],
) -> None:
  own = await site_of(db_session, member)
  control = await get_stats(auth_client, member, own.id, endpoint, params)
  assert control.status_code == 200, control.text

  response = await get_stats(auth_client, member, UNKNOWN_SITE_ID, endpoint, params)

  assert response.status_code == 404, response.text
  assert error(response)["code"] == "not_found"


@pytest.mark.parametrize(("endpoint", "params"), BREAKDOWN_AND_REALTIME)
async def test_breakdown_and_realtime_answer_503_stats_unavailable_when_clickhouse_is_unavailable(
  member: Member,
  db_session: AsyncSession,
  dead_reader_client: httpx.AsyncClient,
  endpoint: str,
  params: dict[str, str],
) -> None:
  site = await site_of(db_session, member)

  response = await get_stats(dead_reader_client, member, site.id, endpoint, params)

  assert response.status_code == 503, response.text
  body = error(response)
  assert body["code"] == "stats_unavailable"
  assert set(body) == {"code", "message", "details"}


async def test_the_tenant_isolation_test_reaches_breakdown_and_realtime(auth_app: FastAPI) -> None:
  calls = {(call.method, call.path, call.params) for call in guarded_calls(auth_app)}

  assert ("GET", f"{SITES}/{{site_id}}/stats/breakdown", ("site_id",)) in calls
  assert ("GET", f"{SITES}/{{site_id}}/stats/realtime", ("site_id",)) in calls


# T19: the stats cache (Redis 15, which auth_client's app uses)

KEY = re.compile(r"cache:stats:[0-9a-f]{64}")
CACHE_CASES = [
  pytest.param(
    "aggregate",
    {"period": "today", "metrics": "visitors"},
    {"period": "today", "metrics": "visitors,pageviews"},
    {"results": {"visitors": value(2), "pageviews": value(2)}},
    id="aggregate",
  ),
  pytest.param(
    "timeseries",
    {"period": "today", "interval": "day"},
    {"period": "today", "interval": "day", "metrics": "visitors,pageviews"},
    {"results": [{"date": "2026-11-20", "visitors": 2, "pageviews": 2}]},
    id="timeseries",
  ),
  pytest.param(
    "breakdown",
    {"property": "source", "period": "today"},
    {"property": "source", "period": "today", "limit": "5"},
    {"results": [{"source": "Google", "visitors": 2}]},
    id="breakdown",
  ),
  pytest.param("realtime", {}, None, None, id="realtime"),
]


def visitors_body(endpoint: str, visitors: int) -> dict[str, object]:
  """What each CACHE_CASES query answers when the site has that many visitors from Google."""
  bodies: dict[str, dict[str, object]] = {
    "aggregate": {"results": {"visitors": value(visitors)}},
    "timeseries": {"results": [{"date": "2026-11-20", "visitors": visitors}]},
    "breakdown": {"results": [{"source": "Google", "visitors": visitors}]},
    "realtime": {"visitors": visitors},
  }
  return bodies[endpoint]


async def cache_keys(redis: Redis) -> list[str]:
  return sorted([key async for key in redis.scan_iter(match="cache:stats:*")])


async def test_the_cache_is_where_the_spec_puts_it(
  auth_client: httpx.AsyncClient, member: Member, db_session: AsyncSession, redis_db: Redis
) -> None:
  site = await site_of(db_session, member)

  response = await get_stats(auth_client, member, site.id, "aggregate", {"period": "today"})

  assert response.status_code == 200, response.text
  keys = await cache_keys(redis_db)
  assert len(keys) == 1, keys
  assert KEY.fullmatch(keys[0]), keys
  assert await redis_db.type(keys[0]) == "string"


@pytest.mark.parametrize(("endpoint", "params", "other", "other_body"), CACHE_CASES)
async def test_a_repeat_within_the_ttl_answers_from_the_cache_and_another_query_does_not(
  auth_client: httpx.AsyncClient,
  member: Member,
  db_session: AsyncSession,
  ch: AsyncClient,
  redis_db: Redis,
  endpoint: str,
  params: dict[str, str],
  other: dict[str, str] | None,
  other_body: dict[str, object] | None,
) -> None:
  site = await site_of(db_session, member)
  await insert_events(ch, [page_view(site.id, NOW - timedelta(minutes=1), source="Google")])
  first = await get_stats(auth_client, member, site.id, endpoint, params)
  assert first.status_code == 200, first.text
  assert first.json() == visitors_body(endpoint, 1)
  keys = await cache_keys(redis_db)
  assert len(keys) == 1, keys
  # A second visitor arrives after the answer was cached
  await insert_events(ch, [page_view(site.id, NOW - timedelta(minutes=1), source="Google")])

  repeat = await get_stats(auth_client, member, site.id, endpoint, params)

  assert repeat.status_code == 200, repeat.text
  assert repeat.json() == visitors_body(endpoint, 1)
  if other is not None:
    fresh = await get_stats(auth_client, member, site.id, endpoint, other)
    assert fresh.status_code == 200, fresh.text
    assert fresh.json() == other_body
  # Without its key, the same query is read from ClickHouse again
  await redis_db.delete(*keys)
  again = await get_stats(auth_client, member, site.id, endpoint, params)
  assert again.json() == visitors_body(endpoint, 2)


async def test_the_cache_key_ignores_the_filter_order_and_holds_no_filter_value(
  auth_client: httpx.AsyncClient,
  member: Member,
  db_session: AsyncSession,
  ch: AsyncClient,
  redis_db: Redis,
) -> None:
  site = await site_of(db_session, member)
  await insert_events(
    ch, [page_view(site.id, NOW - timedelta(minutes=1), source="Google", country="DE")]
  )
  params = {"period": "today", "metrics": "visitors"}
  first = await get_stats(
    auth_client, member, site.id, "aggregate", params | {"filters": "source==Google;country==DE"}
  )
  assert first.json() == {"results": {"visitors": value(1)}}
  await insert_events(
    ch, [page_view(site.id, NOW - timedelta(minutes=1), source="Google", country="DE")]
  )

  swapped = await get_stats(
    auth_client, member, site.id, "aggregate", params | {"filters": "country==DE;source==Google"}
  )

  assert swapped.json() == {"results": {"visitors": value(1)}}
  keys = await cache_keys(redis_db)
  assert len(keys) == 1, keys
  assert "Google" not in keys[0]
  assert "DE" not in keys[0]


KYIV_0100 = datetime(2026, 11, 20, 1, 0, tzinfo=ZoneInfo(KYIV))
KYIV_0159 = datetime(2026, 11, 20, 1, 59, 59, tzinfo=ZoneInfo(KYIV))
KYIV_0200 = datetime(2026, 11, 20, 2, 0, tzinfo=ZoneInfo(KYIV))
OLDER = {"period": "custom", "from": "2026-11-01", "to": "2026-11-03"}
DAY_S = 86_400


@pytest.mark.parametrize(
  ("endpoint", "params", "timezone", "at", "ttl_s"),
  [
    pytest.param("aggregate", {"period": "today"}, "UTC", NOW, 30, id="today"),
    pytest.param("timeseries", {"period": "today"}, KYIV, NOW, 30, id="today_kyiv"),
    pytest.param("aggregate", {"period": "7d"}, "UTC", NOW, 30, id="7d_holds_today"),
    pytest.param(
      "breakdown", {"property": "source", "period": "30d"}, "UTC", NOW, 30, id="30d_holds_today"
    ),
    # Yesterday in Kyiv ended at 22:00 UTC: an hour before 01:00 local, two before 02:00
    pytest.param("aggregate", {"period": "yesterday"}, KYIV, KYIV_0100, 30, id="yesterday_0100"),
    pytest.param(
      "timeseries", {"period": "yesterday"}, KYIV, KYIV_0159, 30, id="yesterday_0159_59"
    ),
    pytest.param("aggregate", {"period": "yesterday"}, KYIV, KYIV_0200, DAY_S, id="yesterday_0200"),
    pytest.param(
      "breakdown",
      {"property": "page", "period": "yesterday"},
      KYIV,
      KYIV_0200,
      DAY_S,
      id="yesterday_0200_breakdown",
    ),
    pytest.param("aggregate", OLDER, "UTC", NOW, DAY_S, id="older_aggregate"),
    pytest.param("timeseries", OLDER, "UTC", NOW, DAY_S, id="older_timeseries"),
    pytest.param(
      "breakdown", OLDER | {"property": "source"}, "UTC", NOW, DAY_S, id="older_breakdown"
    ),
    pytest.param("realtime", {}, "UTC", NOW, 10, id="realtime"),
  ],
)
async def test_the_cache_keeps_each_answer_for_its_ttl(
  auth_client: httpx.AsyncClient,
  member: Member,
  db_session: AsyncSession,
  redis_db: Redis,
  endpoint: str,
  params: dict[str, str],
  timezone: str,
  at: datetime,
  ttl_s: int,
) -> None:
  site = await site_of(db_session, member, timezone=timezone)

  response = await get_stats(auth_client, member, site.id, endpoint, params, at=at)

  assert response.status_code == 200, response.text
  keys = await cache_keys(redis_db)
  assert len(keys) == 1, keys
  # Redis counts the TTL down in real time; a slow machine may have lost a second
  assert ttl_s - 2 <= await redis_db.ttl(keys[0]) <= ttl_s


async def test_a_refused_query_stores_nothing_in_the_cache(
  auth_client: httpx.AsyncClient, member: Member, db_session: AsyncSession, redis_db: Redis
) -> None:
  site = await site_of(db_session, member)
  control = await get_stats(auth_client, member, site.id, "aggregate", {"period": "today"})
  assert control.status_code == 200, control.text
  stored = await cache_keys(redis_db)
  assert len(stored) == 1, stored
  refused = [
    ("aggregate", {"metrics": "clicks"}),
    ("timeseries", {"period": "30d", "interval": "hour"}),
    ("breakdown", {}),
    ("breakdown", {"property": "page", "metrics": "visits"}),
    ("breakdown", {"property": "source", "limit": "0"}),
    ("breakdown", {"property": "city"}),
  ]

  statuses = [
    (await get_stats(auth_client, member, site.id, endpoint, params)).status_code
    for endpoint, params in refused
  ]

  assert statuses == [422] * len(refused)
  assert await cache_keys(redis_db) == stored


@pytest.mark.parametrize(("endpoint", "params"), FOUR_ENDPOINTS)
async def test_a_404_stores_nothing_in_the_cache(
  auth_client: httpx.AsyncClient,
  member: Member,
  db_session: AsyncSession,
  ch: AsyncClient,
  redis_db: Redis,
  endpoint: str,
  params: dict[str, str],
) -> None:
  own = await site_of(db_session, member)
  foreign = await make_site(db_session)
  await db_session.commit()
  await insert_events(ch, [page_view(foreign.id, NOW - timedelta(minutes=1))])
  control = await get_stats(auth_client, member, own.id, endpoint, params)
  assert control.status_code == 200, control.text
  stored = await cache_keys(redis_db)
  assert len(stored) == 1, stored

  foreign_answer = await get_stats(auth_client, member, foreign.id, endpoint, params)
  unknown_answer = await get_stats(auth_client, member, UNKNOWN_SITE_ID, endpoint, params)

  assert foreign_answer.status_code == 404, foreign_answer.text
  assert unknown_answer.status_code == 404, unknown_answer.text
  assert await cache_keys(redis_db) == stored


@pytest.mark.parametrize(("endpoint", "params"), FOUR_ENDPOINTS)
async def test_a_503_stores_nothing_in_the_cache(
  auth_client: httpx.AsyncClient,
  member: Member,
  db_session: AsyncSession,
  redis_db: Redis,
  dead_reader_client: httpx.AsyncClient,
  endpoint: str,
  params: dict[str, str],
) -> None:
  # The control is on another site, so the dead app's query has no answer in the cache
  control_site = await site_of(db_session, member)
  site = await site_of(db_session, member)
  control = await get_stats(auth_client, member, control_site.id, endpoint, params)
  assert control.status_code == 200, control.text
  stored = await cache_keys(redis_db)
  assert len(stored) == 1, stored

  response = await get_stats(dead_reader_client, member, site.id, endpoint, params)

  assert response.status_code == 503, response.text
  assert await cache_keys(redis_db) == stored


@pytest.mark.parametrize(("endpoint", "params"), FOUR_ENDPOINTS)
async def test_another_organizations_member_gets_404_for_a_site_whose_answer_is_cached(
  auth_client: httpx.AsyncClient,
  member: Member,
  register_verified: RegisterVerified,
  db_session: AsyncSession,
  ch: AsyncClient,
  redis_db: Redis,
  endpoint: str,
  params: dict[str, str],
) -> None:
  site = await site_of(db_session, member)
  await insert_events(ch, [page_view(site.id, NOW - timedelta(minutes=1))])
  cached = await get_stats(auth_client, member, site.id, endpoint, params)
  assert cached.status_code == 200, cached.text
  assert len(await cache_keys(redis_db)) == 1
  outsider = await new_member(auth_client, register_verified, db_session)

  response = await get_stats(auth_client, outsider, site.id, endpoint, params)

  assert response.status_code == 404, response.text
  assert error(response)["code"] == "not_found"
