"""The SQL of the stats queries. Pure.

The text comes only from the constants below, chosen through fixed dictionaries. Every
value (the site, the bounds, the timezone, each filter's value) is a bound parameter,
{name:Type}, which ClickHouse receives apart from the SQL: nothing a client sends can
change what a query does.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Final

from mieru.stats.filters import Filter
from mieru.stats.periods import Interval


@dataclass(frozen=True)
class Query:
  """SQL with {name:Type} placeholders, and the values that fill them."""

  sql: str
  parameters: dict[str, object]


# One site, one period. The sort key starts with site_id and the date, so ClickHouse
# reads only the site's slice of those days
EVENTS_SCOPE: Final = (
  "site_id = {site_id:UInt32}"
  " AND timestamp >= {start:DateTime('UTC')} AND timestamp < {end:DateTime('UTC')}"
)
SESSIONS_SCOPE: Final = (
  "site_id = {site_id:UInt32}"
  " AND session_start >= {start:DateTime('UTC')} AND session_start < {end:DateTime('UTC')}"
)

# The session properties: the same column in events (copied onto every event) and in
# sessions. Each placeholder is named after its property, which comes from this list
SESSION_FILTERS: Final[dict[str, str]] = {
  "source": "source = {source:String}",
  "utm_source": "utm_source = {utm_source:String}",
  "utm_medium": "utm_medium = {utm_medium:String}",
  "utm_campaign": "utm_campaign = {utm_campaign:String}",
  "country": "country = {country:String}",
  "device": "device = {device:String}",
  "browser": "browser = {browser:String}",
  "os": "os = {os:String}",
}
PAGE_ON_EVENTS: Final = "pathname = {page:String}"
# A visit "has" a page when one of its page views in the period is that path
PAGE_ON_SESSIONS: Final = (
  "session_id IN (SELECT session_id FROM events WHERE "  # noqa: S608 (constants only)
  + EVENTS_SCOPE
  + " AND name = 'pageview' AND pathname = {page:String})"
)

EVENT_COUNTS: Final = (
  "uniq(visitor_id) AS visitors, countIf(name = 'pageview') AS pageviews, count() AS events"
)
# A session's partial rows (one per inserted batch) merged into one row per session
SESSION_ROWS: Final = (
  "SELECT session_id, session_start, sum(pageviews) AS pageviews,"
  " max(last_seen) - session_start AS duration FROM sessions WHERE "
)
SESSION_COUNTS: Final = (
  "count() AS visits, countIf(pageviews = 1) AS bounces, sum(duration) AS duration"
)

# A bucket's key: the Unix time of the local hour's start, or the local date
EVENT_BUCKETS: Final[dict[Interval, str]] = {
  "hour": "toUnixTimestamp(toStartOfHour(timestamp, {tz:String}))",
  "day": "toDate(timestamp, {tz:String})",
}
SESSION_BUCKETS: Final[dict[Interval, str]] = {
  "hour": "toUnixTimestamp(toStartOfHour(session_start, {tz:String}))",
  "day": "toDate(session_start, {tz:String})",
}


def events_query(
  site_id: int,
  *,
  start: datetime,
  end: datetime,
  timezone: str,
  filters: Sequence[Filter],
  interval: Interval | None = None,
) -> Query:
  """Visitors, page views and events in [start, end): one row, or one per bucket."""
  conditions = [EVENTS_SCOPE]
  for item in filters:
    conditions.append(PAGE_ON_EVENTS if item.property == "page" else session_filter(item))
  where = " AND ".join(conditions)
  if interval is None:
    sql = f"SELECT {EVENT_COUNTS} FROM events WHERE {where}"  # noqa: S608 (constants only)
  else:
    bucket = EVENT_BUCKETS[interval]
    sql = f"SELECT {bucket} AS bucket, {EVENT_COUNTS} FROM events WHERE {where} GROUP BY bucket"  # noqa: S608 (constants only)
  return Query(sql, parameters(site_id, start, end, timezone, filters))


def sessions_query(
  site_id: int,
  *,
  start: datetime,
  end: datetime,
  timezone: str,
  filters: Sequence[Filter],
  interval: Interval | None = None,
) -> Query:
  """Visits, bounces and their total length, for sessions started in [start, end)."""
  conditions = [SESSIONS_SCOPE]
  for item in filters:
    conditions.append(PAGE_ON_SESSIONS if item.property == "page" else session_filter(item))
  merged = SESSION_ROWS + " AND ".join(conditions) + " GROUP BY session_id, session_start"
  if interval is None:
    sql = f"SELECT {SESSION_COUNTS} FROM ({merged})"  # noqa: S608 (constants only)
  else:
    bucket = SESSION_BUCKETS[interval]
    sql = f"SELECT {bucket} AS bucket, {SESSION_COUNTS} FROM ({merged}) GROUP BY bucket"  # noqa: S608 (constants only)
  return Query(sql, parameters(site_id, start, end, timezone, filters))


def session_filter(item: Filter) -> str:
  """The condition of a session property; anything else is a bug, not a user error."""
  condition = SESSION_FILTERS.get(item.property)
  if condition is None:
    raise ValueError(f"not a filter property: {item.property!r}")
  return condition


def parameters(
  site_id: int, start: datetime, end: datetime, timezone: str, filters: Sequence[Filter]
) -> dict[str, object]:
  """The values of every placeholder; a filter's goes under its property's name."""
  values: dict[str, object] = {"site_id": site_id, "start": start, "end": end, "tz": timezone}
  for item in filters:
    values[item.property] = item.value
  return values
