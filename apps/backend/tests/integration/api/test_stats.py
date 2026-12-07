"""The stats API: aggregate and timeseries for a member of the site's organization (D1, D2).

The app runs on the test's session, Redis 15 and ClickHouse mieru_test; the site's events go
into ClickHouse under the Postgres site's id. Time is frozen at NOW for every stats request,
so "today" is 2026-11-20. A 404 test first shows the route answering for the caller's own
site, so its 404 comes from the tenant check, not from a route that isn't there.
"""

from collections.abc import AsyncIterator, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import UUID

import httpx
import pytest
import time_machine
from clickhouse_connect.driver.asyncclient import AsyncClient
from pydantic import AnyHttpUrl, Secret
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
) -> httpx.Response:
  """The stats request, with time frozen at NOW."""
  with time_machine.travel(NOW, tick=False):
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
      "timeseries", {"filters": "entry_page==/"}, "unknown_filter", id="unknown_filter_series"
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
