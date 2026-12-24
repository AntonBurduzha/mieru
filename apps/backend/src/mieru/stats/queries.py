"""The stats reads: build the queries, run them as the reader, shape the numbers."""

import asyncio
from collections.abc import Sequence
from dataclasses import replace
from datetime import date, datetime, timedelta
from typing import Any, Final

from mieru.core.clickhouse import ClickHouse
from mieru.schemas.stats import BreakdownOut, BreakdownRow, TimeseriesPoint
from mieru.stats.breakdowns import VISIT_PAGES, BreakdownProperty
from mieru.stats.filters import Filter
from mieru.stats.metrics import (
  EVENT_METRICS,
  SESSION_METRICS,
  Metric,
  bounce_rate,
  change,
  visit_duration,
)
from mieru.stats.periods import DateRange, Interval, buckets, day_label, hour_label, utc_bounds
from mieru.stats.query_builder import (
  Query,
  Scope,
  events_breakdown_query,
  events_query,
  realtime_query,
  sessions_breakdown_query,
  sessions_query,
)

# The counts of an empty period: (visitors, pageviews, events) and (visits, bounces, seconds)
NOTHING = (0, 0, 0)
REALTIME_WINDOW: Final = timedelta(minutes=5)


async def aggregate(
  ch: ClickHouse,
  site_id: int,
  *,
  timezone: str,
  dates: DateRange,
  metrics: Sequence[Metric],
  filters: Sequence[Filter],
) -> dict[Metric, int]:
  """Each metric over the whole range, in the order asked."""
  values = await totals(ch, make_scope(site_id, timezone, dates, filters), metrics)
  return {metric: values[metric] for metric in metrics}


async def compared_aggregate(
  ch: ClickHouse,
  site_id: int,
  *,
  timezone: str,
  dates: DateRange,
  previous: tuple[datetime, datetime],
  metrics: Sequence[Metric],
  filters: Sequence[Filter],
) -> dict[Metric, tuple[int, int | None]]:
  """Each metric over the range and its change since the previous UTC bounds, in the order asked."""
  scope = make_scope(site_id, timezone, dates, filters)
  start, end = previous
  # The previous period's pair of queries is in flight with the current pair
  current, before = await asyncio.gather(
    totals(ch, scope, metrics), totals(ch, replace(scope, start=start, end=end), metrics)
  )
  return {
    metric: (current[metric], change(metric, current[metric], before[metric], before["visits"]))
    for metric in metrics
  }


async def timeseries(
  ch: ClickHouse,
  site_id: int,
  *,
  timezone: str,
  dates: DateRange,
  interval: Interval,
  metrics: Sequence[Metric],
  filters: Sequence[Filter],
) -> list[TimeseriesPoint]:
  """One point per bucket of the range, oldest first, zeros where nothing happened."""
  scope = make_scope(site_id, timezone, dates, filters)
  event_rows, session_rows = await run(ch, scope, metrics, interval=interval)
  # ClickHouse returns only the buckets that have rows; the labels find them again
  by_events = {label(row[0], timezone): row[1:] for row in event_rows}
  by_sessions = {label(row[0], timezone): row[1:] for row in session_rows}
  points = []
  for bucket in buckets(dates, timezone, interval):
    values = metric_values(by_events.get(bucket, NOTHING), by_sessions.get(bucket, NOTHING))
    point: dict[str, object] = {"date": bucket}
    point.update((metric, values[metric]) for metric in metrics)
    points.append(TimeseriesPoint.model_validate(point))
  return points


async def breakdown(
  ch: ClickHouse,
  site_id: int,
  *,
  timezone: str,
  dates: DateRange,
  by: BreakdownProperty,
  metrics: Sequence[Metric],
  filters: Sequence[Filter],
  limit: int,
  page: int,
) -> BreakdownOut:
  """One page of the property's values, most first, each with the metrics asked."""
  scope = make_scope(site_id, timezone, dates, filters)
  counts: dict[str, tuple[Sequence[int], Sequence[int]]]
  # One row more than the page holds: if it comes back, another page follows
  fetch_rows, offset = limit + 1, (page - 1) * limit
  if by in VISIT_PAGES:
    query = sessions_breakdown_query(scope, by=by, limit=fetch_rows, offset=offset)
    rows = await ch.select(query.sql, query.parameters)
    counts = {row[0]: (NOTHING, row[1:]) for row in rows[:limit]}
  else:
    query = events_breakdown_query(scope, by=by, limit=fetch_rows, offset=offset)
    rows = await ch.select(query.sql, query.parameters)
    visits: dict[str, Sequence[int]] = {}
    if rows and needs(metrics, SESSION_METRICS):
      # The visits of this page's values only, so the page's order comes from one query
      query = sessions_breakdown_query(scope, by=by, keys=[row[0] for row in rows[:limit]])
      visits = {row[0]: row[1:] for row in await ch.select(query.sql, query.parameters)}
    counts = {row[0]: (row[1:], visits.get(row[0], NOTHING)) for row in rows[:limit]}
  results = []
  for value, (event_counts, session_counts) in counts.items():
    values = metric_values(event_counts, session_counts)
    row: dict[str, object] = {by: value}
    row.update((metric, values[metric]) for metric in metrics)
    results.append(BreakdownRow.model_validate(row))
  return BreakdownOut(results=results, next_page=page + 1 if len(rows) > limit else None)


async def current_visitors(ch: ClickHouse, site_id: int, *, now: datetime) -> int:
  """The unique visitors with an event in the 5 minutes before now."""
  query = realtime_query(site_id, since=now - REALTIME_WINDOW)
  rows = await ch.select(query.sql, query.parameters)
  return int(rows[0][0]) if rows else 0


def label(key: int | date, timezone: str) -> str:
  """A bucket key from ClickHouse as buckets() labels it: a date, or an hour's Unix time."""
  return day_label(key) if isinstance(key, date) else hour_label(key, timezone)


async def totals(ch: ClickHouse, scope: Scope, metrics: Sequence[Metric]) -> dict[Metric, int]:
  """Every metric over the scope; those from a query no metric asked needs stay 0."""
  event_rows, session_rows = await run(ch, scope, metrics)
  # A query without GROUP BY answers one row, zeros included
  return metric_values(
    event_rows[0] if event_rows else NOTHING, session_rows[0] if session_rows else NOTHING
  )


async def run(
  ch: ClickHouse, scope: Scope, metrics: Sequence[Metric], *, interval: Interval | None = None
) -> tuple[list[tuple[Any, ...]], list[tuple[Any, ...]]]:
  """The rows of the events query and of the sessions query, run at the same time."""
  # Both requests are in flight together: the slower one sets the wait, not their sum
  return await asyncio.gather(
    fetch(ch, events_query(scope, interval=interval), needed=needs(metrics, EVENT_METRICS)),
    fetch(ch, sessions_query(scope, interval=interval), needed=needs(metrics, SESSION_METRICS)),
  )


def make_scope(site_id: int, timezone: str, dates: DateRange, filters: Sequence[Filter]) -> Scope:
  """The scope of a call's queries: the range's UTC bounds, worked out once."""
  start, end = utc_bounds(dates, timezone)
  return Scope(site_id, timezone, start, end, tuple(filters))


def needs(metrics: Sequence[Metric], kind: frozenset[Metric]) -> bool:
  """Whether any metric asked for comes from this kind of query."""
  return any(metric in kind for metric in metrics)


async def fetch(ch: ClickHouse, query: Query, *, needed: bool) -> list[tuple[Any, ...]]:
  """The query's rows; no rows, and no query, when no metric asked needs them."""
  if not needed:
    return []
  return await ch.select(query.sql, query.parameters)


def metric_values(event_counts: Sequence[int], session_counts: Sequence[int]) -> dict[Metric, int]:
  """Every metric from the two queries' counts."""
  visitors, pageviews, events = event_counts
  visits, bounces, total_s = session_counts
  return {
    "visitors": visitors,
    "visits": visits,
    "pageviews": pageviews,
    "events": events,
    "bounce_rate": bounce_rate(visits, bounces),
    "visit_duration": visit_duration(visits, total_s),
  }
