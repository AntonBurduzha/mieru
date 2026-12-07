"""Stats for a site the user can read: the membership check, then ClickHouse."""

from datetime import date
from uuid import UUID
from zoneinfo import ZoneInfo

from sqlalchemy.ext.asyncio import AsyncSession

from mieru.core import clock
from mieru.core.clickhouse import ClickHouse
from mieru.core.errors import NotFound
from mieru.models import Site
from mieru.repositories.sites import get_site_for_user
from mieru.schemas.stats import AggregateOut, MetricValue, TimeseriesOut
from mieru.stats import queries
from mieru.stats.filters import parse_filters
from mieru.stats.metrics import AGGREGATE_DEFAULT, TIMESERIES_DEFAULT, parse_metrics
from mieru.stats.periods import Interval, Period, choose_interval, resolve_period


async def get_aggregate(
  session: AsyncSession,
  ch: ClickHouse,
  user_id: UUID,
  site_id: int,
  *,
  period: Period,
  date_from: date | None,
  date_to: date | None,
  metrics: str | None,
  filters: str | None,
) -> AggregateOut:
  """The site's headline numbers for a period, in the site's timezone."""
  site = await readable_site(session, user_id, site_id)
  dates = resolve_period(period, local_today(site.timezone), date_from=date_from, date_to=date_to)
  values = await queries.aggregate(
    ch,
    site.id,
    timezone=site.timezone,
    dates=dates,
    metrics=parse_metrics(metrics, default=AGGREGATE_DEFAULT),
    filters=parse_filters(filters),
  )
  return AggregateOut(results={metric: MetricValue(value=v) for metric, v in values.items()})


async def get_timeseries(
  session: AsyncSession,
  ch: ClickHouse,
  user_id: UUID,
  site_id: int,
  *,
  period: Period,
  date_from: date | None,
  date_to: date | None,
  metrics: str | None,
  filters: str | None,
  interval: Interval | None,
) -> TimeseriesOut:
  """The site's trend for a period, by hour or by day, in the site's timezone."""
  site = await readable_site(session, user_id, site_id)
  dates = resolve_period(period, local_today(site.timezone), date_from=date_from, date_to=date_to)
  points = await queries.timeseries(
    ch,
    site.id,
    timezone=site.timezone,
    dates=dates,
    interval=choose_interval(dates, interval),
    metrics=parse_metrics(metrics, default=TIMESERIES_DEFAULT),
    filters=parse_filters(filters),
  )
  return TimeseriesOut(results=points)


async def readable_site(session: AsyncSession, user_id: UUID, site_id: int) -> Site:
  """A site of one of the user's organizations; 404 for any other id, so none can be probed."""
  site = await get_site_for_user(session, user_id, site_id)
  if site is None:
    raise NotFound("Site not found")
  # End the transaction first: a slow ClickHouse must not hold a Postgres connection
  await session.commit()
  return site


def local_today(timezone: str) -> date:
  """Today's date where the site is: the periods count from it."""
  return clock.now().astimezone(ZoneInfo(timezone)).date()
