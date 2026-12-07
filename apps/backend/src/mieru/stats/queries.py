"""The stats reads: build the queries, run them as the reader, shape the numbers."""

import asyncio
from collections.abc import Sequence
from datetime import date
from typing import Any

from mieru.core.clickhouse import ClickHouse
from mieru.schemas.stats import TimeseriesPoint
from mieru.stats.filters import Filter
from mieru.stats.metrics import (
  EVENT_METRICS,
  SESSION_METRICS,
  Metric,
  bounce_rate,
  visit_duration,
)
from mieru.stats.periods import DateRange, Interval, buckets, day_label, hour_label, utc_bounds
from mieru.stats.query_builder import Query, events_query, sessions_query

# The counts of an empty period: (visitors, pageviews, events) and (visits, bounces, seconds)
NOTHING = (0, 0, 0)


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
  event_rows, session_rows = await run(
    ch, site_id, timezone=timezone, dates=dates, metrics=metrics, filters=filters
  )
  # A query without GROUP BY answers one row, zeros included
  values = metric_values(
    event_rows[0] if event_rows else NOTHING, session_rows[0] if session_rows else NOTHING
  )
  return {metric: values[metric] for metric in metrics}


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
  event_rows, session_rows = await run(
    ch, site_id, timezone=timezone, dates=dates, metrics=metrics, filters=filters, interval=interval
  )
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


def label(key: int | date, timezone: str) -> str:
  """A bucket key from ClickHouse as buckets() labels it: a date, or an hour's Unix time."""
  return day_label(key) if isinstance(key, date) else hour_label(key, timezone)


async def run(
  ch: ClickHouse,
  site_id: int,
  *,
  timezone: str,
  dates: DateRange,
  metrics: Sequence[Metric],
  filters: Sequence[Filter],
  interval: Interval | None = None,
) -> tuple[list[tuple[Any, ...]], list[tuple[Any, ...]]]:
  """The rows of the events query and of the sessions query, run at the same time."""
  start, end = utc_bounds(dates, timezone)
  events = events_query(
    site_id, start=start, end=end, timezone=timezone, filters=filters, interval=interval
  )
  sessions = sessions_query(
    site_id, start=start, end=end, timezone=timezone, filters=filters, interval=interval
  )
  # Both requests are in flight together: the slower one sets the wait, not their sum
  return await asyncio.gather(
    fetch(ch, events, needed=needs(metrics, EVENT_METRICS)),
    fetch(ch, sessions, needed=needs(metrics, SESSION_METRICS)),
  )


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
