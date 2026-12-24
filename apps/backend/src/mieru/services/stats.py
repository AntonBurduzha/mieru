"""Stats for a site the user can read: the membership check, the cache, then ClickHouse."""

import asyncio
from collections.abc import Sequence
from datetime import date
from uuid import UUID
from zoneinfo import ZoneInfo

from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from mieru.core import clock
from mieru.core.clickhouse import ClickHouse
from mieru.models import Site
from mieru.schemas.stats import (
  AggregateOut,
  BreakdownOut,
  MetricValue,
  RealtimeOut,
  StatsRange,
  TimeseriesOut,
  TimeseriesPoint,
)
from mieru.services.sites import site_for
from mieru.stats import queries
from mieru.stats.breakdowns import BreakdownProperty, parse_breakdown_metrics
from mieru.stats.cache import REALTIME_TTL_S, cached, range_ttl, stats_key
from mieru.stats.filters import Filter, parse_filters
from mieru.stats.metrics import AGGREGATE_DEFAULT, TIMESERIES_DEFAULT, Metric, parse_metrics
from mieru.stats.periods import (
  Compare,
  DateRange,
  Interval,
  choose_interval,
  invalid,
  previous_bounds,
  previous_range,
  resolve_period,
  utc_bounds,
)


async def get_aggregate(
  session: AsyncSession,
  redis: Redis,
  ch: ClickHouse,
  user_id: UUID,
  site_id: int,
  stats_range: StatsRange,
  *,
  compare: Compare | None = None,
) -> AggregateOut:
  """The site's headline numbers for a period, in the site's timezone.

  With compare, each metric's change against the previous period; else every change is null.
  """
  site = await readable_site(session, user_id, site_id)
  dates = resolve_dates(stats_range, site.timezone)
  asked = parse_metrics(stats_range.metrics, default=AGGREGATE_DEFAULT)
  parsed = parse_filters(stats_range.filters)

  async def compute() -> AggregateOut:
    previous = previous_bounds(dates, site.timezone, clock.now()) if compare else None
    if previous is None:
      values = await queries.aggregate(
        ch, site.id, timezone=site.timezone, dates=dates, metrics=asked, filters=parsed
      )
      return AggregateOut(results={metric: MetricValue(value=v) for metric, v in values.items()})
    pairs = await queries.compared_aggregate(
      ch,
      site.id,
      timezone=site.timezone,
      dates=dates,
      previous=previous,
      metrics=asked,
      filters=parsed,
    )
    return AggregateOut(
      results={
        metric: MetricValue(value=value, change=delta) for metric, (value, delta) in pairs.items()
      }
    )

  key, ttl_s = range_entry("aggregate", site, dates, metrics=asked, filters=parsed, compare=compare)
  return await cached(redis, key, ttl_s, AggregateOut, compute, kind="aggregate")


async def get_timeseries(
  session: AsyncSession,
  redis: Redis,
  ch: ClickHouse,
  user_id: UUID,
  site_id: int,
  stats_range: StatsRange,
  *,
  interval: Interval | None,
  compare: Compare | None = None,
) -> TimeseriesOut:
  """The site's trend for a period, by hour or by day, in the site's timezone.

  With compare, the previous period's buckets too, whole days at the same interval.
  """
  site = await readable_site(session, user_id, site_id)
  dates = resolve_dates(stats_range, site.timezone)
  chosen = choose_interval(dates, interval)
  asked = parse_metrics(stats_range.metrics, default=TIMESERIES_DEFAULT)
  parsed = parse_filters(stats_range.filters)

  async def points(over: DateRange) -> list[TimeseriesPoint]:
    return await queries.timeseries(
      ch,
      site.id,
      timezone=site.timezone,
      dates=over,
      interval=chosen,
      metrics=asked,
      filters=parsed,
    )

  async def compute() -> TimeseriesOut:
    if compare is None:
      return TimeseriesOut(results=await points(dates))
    previous = previous_range(dates, site_today(site.timezone))
    if previous is None:
      return TimeseriesOut(results=await points(dates), comparison=[])
    # The previous period's pair of queries is in flight with the current pair
    results, comparison = await asyncio.gather(points(dates), points(previous))
    return TimeseriesOut(results=results, comparison=comparison)

  key, ttl_s = range_entry(
    "timeseries", site, dates, metrics=asked, filters=parsed, interval=chosen, compare=compare
  )
  return await cached(redis, key, ttl_s, TimeseriesOut, compute, kind="timeseries")


async def get_breakdown(
  session: AsyncSession,
  redis: Redis,
  ch: ClickHouse,
  user_id: UUID,
  site_id: int,
  stats_range: StatsRange,
  *,
  by: BreakdownProperty | None,
  limit: int,
  page: int,
) -> BreakdownOut:
  """One page of the top values of a property for a period, in the site's timezone."""
  site = await readable_site(session, user_id, site_id)
  # Checked after the membership, as the other parameters are: a foreign site is a 404
  if by is None:
    raise invalid("property_required")
  dates = resolve_dates(stats_range, site.timezone)
  asked = parse_breakdown_metrics(stats_range.metrics, by)
  parsed = parse_filters(stats_range.filters)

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
  compare: Compare | None = None,
) -> tuple[str, int]:
  """The cache key of a query over a range, and how long its answer is kept.

  The key holds the resolved UTC bounds, not the period's name, so "today" gets a new key
  at the site's midnight, and a change of the site's timezone gets new keys too. A compared
  query's key holds the previous range's bounds as well; a plain one's is as it was.
  """
  start, end = utc_bounds(dates, site.timezone)
  parts: dict[str, object] = {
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
  if compare is not None:
    previous = previous_range(dates, site_today(site.timezone))
    bounds = utc_bounds(previous, site.timezone) if previous else None
    parts["compare"] = compare
    parts["previous"] = [moment.isoformat() for moment in bounds] if bounds else None
  return stats_key(kind, site.id, parts), range_ttl(end, clock.now())


async def readable_site(session: AsyncSession, user_id: UUID, site_id: int) -> Site:
  """The site as site_for finds it, with the Postgres transaction ended."""
  site = await site_for(session, user_id, site_id)
  # End the transaction first: a slow ClickHouse must not hold a Postgres connection
  await session.commit()
  return site


def resolve_dates(stats_range: StatsRange, timezone: str) -> DateRange:
  """The dates of the range asked; the periods count from today where the site is."""
  return resolve_period(
    stats_range.period,
    site_today(timezone),
    date_from=stats_range.date_from,
    date_to=stats_range.date_to,
  )


def site_today(timezone: str) -> date:
  """Today's date where the site is."""
  return clock.now().astimezone(ZoneInfo(timezone)).date()
