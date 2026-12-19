"""Stats for a site the user can read: the membership check, the cache, then ClickHouse."""

from collections.abc import Sequence
from datetime import date
from uuid import UUID
from zoneinfo import ZoneInfo

from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from mieru.core import clock
from mieru.core.clickhouse import ClickHouse
from mieru.core.errors import NotFound
from mieru.models import Site
from mieru.repositories.sites import get_site_for_user
from mieru.schemas.stats import (
  AggregateOut,
  BreakdownOut,
  MetricValue,
  RealtimeOut,
  TimeseriesOut,
)
from mieru.stats import queries
from mieru.stats.breakdowns import BreakdownProperty, parse_breakdown_metrics
from mieru.stats.cache import REALTIME_TTL_S, cached, range_ttl, stats_key
from mieru.stats.filters import Filter, parse_filters
from mieru.stats.metrics import AGGREGATE_DEFAULT, TIMESERIES_DEFAULT, Metric, parse_metrics
from mieru.stats.periods import (
  DateRange,
  Interval,
  Period,
  choose_interval,
  invalid,
  resolve_period,
  utc_bounds,
)


async def get_aggregate(
  session: AsyncSession,
  redis: Redis,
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
  asked = parse_metrics(metrics, default=AGGREGATE_DEFAULT)
  parsed = parse_filters(filters)

  async def compute() -> AggregateOut:
    values = await queries.aggregate(
      ch, site.id, timezone=site.timezone, dates=dates, metrics=asked, filters=parsed
    )
    return AggregateOut(results={metric: MetricValue(value=v) for metric, v in values.items()})

  key, ttl_s = range_entry("aggregate", site, dates, metrics=asked, filters=parsed)
  return await cached(redis, key, ttl_s, AggregateOut, compute, kind="aggregate")


async def get_timeseries(
  session: AsyncSession,
  redis: Redis,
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
  chosen = choose_interval(dates, interval)
  asked = parse_metrics(metrics, default=TIMESERIES_DEFAULT)
  parsed = parse_filters(filters)

  async def compute() -> TimeseriesOut:
    points = await queries.timeseries(
      ch,
      site.id,
      timezone=site.timezone,
      dates=dates,
      interval=chosen,
      metrics=asked,
      filters=parsed,
    )
    return TimeseriesOut(results=points)

  key, ttl_s = range_entry(
    "timeseries", site, dates, metrics=asked, filters=parsed, interval=chosen
  )
  return await cached(redis, key, ttl_s, TimeseriesOut, compute, kind="timeseries")


async def get_breakdown(
  session: AsyncSession,
  redis: Redis,
  ch: ClickHouse,
  user_id: UUID,
  site_id: int,
  *,
  period: Period,
  date_from: date | None,
  date_to: date | None,
  by: BreakdownProperty | None,
  metrics: str | None,
  filters: str | None,
  limit: int,
  page: int,
) -> BreakdownOut:
  """One page of the top values of a property for a period, in the site's timezone."""
  site = await readable_site(session, user_id, site_id)
  # Checked after the membership, as the other parameters are: a foreign site is a 404
  if by is None:
    raise invalid("property_required")
  dates = resolve_period(period, local_today(site.timezone), date_from=date_from, date_to=date_to)
  asked = parse_breakdown_metrics(metrics, by)
  parsed = parse_filters(filters)

  async def compute() -> BreakdownOut:
    return await queries.breakdown(
      ch,
      site.id,
      timezone=site.timezone,
      dates=dates,
      by=by,
      metrics=asked,
      filters=parsed,
      limit=limit,
      page=page,
    )

  key, ttl_s = range_entry(
    "breakdown", site, dates, metrics=asked, filters=parsed, by=by, limit=limit, page=page
  )
  return await cached(redis, key, ttl_s, BreakdownOut, compute, kind="breakdown")


async def get_realtime(
  session: AsyncSession, redis: Redis, ch: ClickHouse, user_id: UUID, site_id: int
) -> RealtimeOut:
  """The site's current visitors: anyone with an event in the last 5 minutes."""
  site = await readable_site(session, user_id, site_id)

  async def compute() -> RealtimeOut:
    return RealtimeOut(visitors=await queries.current_visitors(ch, site.id, now=clock.now()))

  key = stats_key("realtime", site.id, {})
  return await cached(redis, key, REALTIME_TTL_S, RealtimeOut, compute, kind="realtime")


def range_entry(
  kind: str,
  site: Site,
  dates: DateRange,
  *,
  metrics: Sequence[Metric],
  filters: Sequence[Filter],
  interval: Interval | None = None,
  by: BreakdownProperty | None = None,
  limit: int | None = None,
  page: int | None = None,
) -> tuple[str, int]:
  """The cache key of a query over a range, and how long its answer is kept.

  The key holds the resolved UTC bounds, not the period's name, so "today" gets a new key
  at the site's midnight, and a change of the site's timezone gets new keys too.
  """
  start, end = utc_bounds(dates, site.timezone)
  parts = {
    "timezone": site.timezone,
    "start": start.isoformat(),
    "end": end.isoformat(),
    "interval": interval,
    "metrics": list(metrics),
    "filters": [[item.property, item.value] for item in filters],
    "property": by,
    "limit": limit,
    "page": page,
  }
  return stats_key(kind, site.id, parts), range_ttl(end, clock.now())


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
