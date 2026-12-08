"""The SQL of the stats queries. Pure.

The text comes only from the constants below, chosen through fixed dictionaries. Every
value (the site, the bounds, the timezone, each filter's value, the paging) is a bound
parameter, {name:Type}, which ClickHouse receives apart from the SQL: nothing a client
sends can change what a query does.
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

# A visit's entry and exit page live only in sessions, as states merged per session. The
# merged value gets its own alias, so it can't be mistaken for the stored state
VISIT_PAGE_MERGES: Final[dict[str, str]] = {
  "entry_page": "argMinMerge(entry_page) AS entry_path",
  "exit_page": "argMaxMerge(exit_page) AS exit_path",
}
VISIT_PAGE_ALIASES: Final[dict[str, str]] = {"entry_page": "entry_path", "exit_page": "exit_path"}
# On merged visits: the visits with that entry or exit page
VISIT_PAGE_ON_SESSIONS: Final[dict[str, str]] = {
  "entry_page": "entry_path = {entry_page:String}",
  "exit_page": "exit_path = {exit_page:String}",
}
# On events: the events of those visits, among the visits started in the range (decision 68)
VISIT_PAGE_ON_EVENTS: Final[dict[str, str]] = {
  "entry_page": (
    "session_id IN (SELECT session_id FROM sessions WHERE "  # noqa: S608 (constants only)
    + SESSIONS_SCOPE
    + " GROUP BY session_id HAVING argMinMerge(entry_page) = {entry_page:String})"
  ),
  "exit_page": (
    "session_id IN (SELECT session_id FROM sessions WHERE "  # noqa: S608 (constants only)
    + SESSIONS_SCOPE
    + " GROUP BY session_id HAVING argMaxMerge(exit_page) = {exit_page:String})"
  ),
}

EVENT_COUNTS: Final = (
  "uniq(visitor_id) AS visitors, countIf(name = 'pageview') AS pageviews, count() AS events"
)
# A session's partial rows (one per inserted batch) merge into one row per session
SESSION_COLUMNS: Final = (
  "session_id, session_start, sum(pageviews) AS pageviews,"
  " max(last_seen) - session_start AS duration"
)
SESSION_GROUP: Final = " GROUP BY session_id, session_start"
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

# What a breakdown groups by, as text. country is a FixedString(2), read as a String
SESSION_COLUMN_VALUES: Final[dict[str, str]] = {
  "source": "source",
  "utm_source": "utm_source",
  "utm_medium": "utm_medium",
  "utm_campaign": "utm_campaign",
  "country": "toString(country)",
  "device": "device",
  "browser": "browser",
  "os": "os",
}
EVENT_BREAKDOWN_VALUES: Final[dict[str, str]] = {**SESSION_COLUMN_VALUES, "page": "pathname"}
# Rows most first, then by value, so a page always holds the same rows
EVENTS_ORDER: Final = " ORDER BY visitors DESC, value ASC"
SESSIONS_ORDER: Final = " ORDER BY visits DESC, value ASC"
# Not {limit:...}: ClickHouse can read a parameter named after a setting as that setting
PAGING: Final = " LIMIT {row_limit:UInt32} OFFSET {row_offset:UInt32}"
# Only the values of one page of rows, for the second query of a breakdown
IN_KEYS: Final = " IN {keys:Array(String)}"

REALTIME: Final = (
  "SELECT uniq(visitor_id) AS visitors FROM events"
  " WHERE site_id = {site_id:UInt32} AND timestamp >= {since:DateTime('UTC')}"
)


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
  where = " AND ".join(event_conditions(filters))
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
  merged, outer = merged_sessions(filters)
  where = f" WHERE {' AND '.join(outer)}" if outer else ""
  if interval is None:
    sql = f"SELECT {SESSION_COUNTS} FROM ({merged}){where}"  # noqa: S608 (constants only)
  else:
    bucket = SESSION_BUCKETS[interval]
    sql = f"SELECT {bucket} AS bucket, {SESSION_COUNTS} FROM ({merged}){where} GROUP BY bucket"  # noqa: S608 (constants only)
  return Query(sql, parameters(site_id, start, end, timezone, filters))


def events_breakdown_query(
  site_id: int,
  *,
  by: str,
  start: datetime,
  end: datetime,
  timezone: str,
  filters: Sequence[Filter],
  limit: int,
  offset: int,
) -> Query:
  """One page of (value, visitors, pageviews, events) rows, most visitors first."""
  value = EVENT_BREAKDOWN_VALUES.get(by)
  if value is None:
    raise ValueError(f"not an events breakdown: {by!r}")
  # An empty value (no UTM tag) is no row
  where = " AND ".join([*event_conditions(filters), f"{value} != ''"])
  sql = (
    f"SELECT {value} AS value, {EVENT_COUNTS} FROM events WHERE {where}"  # noqa: S608 (constants only)
    f" GROUP BY value{EVENTS_ORDER}{PAGING}"
  )
  values = parameters(site_id, start, end, timezone, filters)
  values.update(row_limit=limit, row_offset=offset)
  return Query(sql, values)


def sessions_breakdown_query(
  site_id: int,
  *,
  by: str,
  start: datetime,
  end: datetime,
  timezone: str,
  filters: Sequence[Filter],
  limit: int | None = None,
  offset: int | None = None,
  keys: Sequence[str] | None = None,
) -> Query:
  """(value, visits, bounces, duration) rows: one page, most visits first, or only the keys."""
  inner: list[str] = []
  outer: list[str] = []
  if by in SESSION_COLUMN_VALUES:
    column = SESSION_COLUMN_VALUES[by]
    # Every partial row of a visit holds the same value, so any() is exact
    value = f"any({column}) AS value"
    if keys is not None:
      inner.append(column + IN_KEYS)
  elif by in VISIT_PAGE_MERGES:
    value = f"{VISIT_PAGE_ALIASES[by]} AS value"
    if keys is not None:
      outer.append(VISIT_PAGE_ALIASES[by] + IN_KEYS)
  else:
    raise ValueError(f"not a sessions breakdown: {by!r}")
  merged, conditions = merged_sessions(filters, extra=inner, value=value, by=by)
  # A visit without a page view has no entry page: no row
  where = " AND ".join([*conditions, *outer, "value != ''"])
  sql = f"SELECT value, {SESSION_COUNTS} FROM ({merged}) WHERE {where} GROUP BY value"  # noqa: S608 (constants only)
  values = parameters(site_id, start, end, timezone, filters)
  if keys is not None:
    values["keys"] = list(keys)
  elif limit is None or offset is None:
    raise ValueError("a sessions breakdown needs a page (limit and offset) or keys")
  else:
    sql += SESSIONS_ORDER + PAGING
    values.update(row_limit=limit, row_offset=offset)
  return Query(sql, values)


def realtime_query(site_id: int, *, since: datetime) -> Query:
  """The unique visitors with an event at or after since."""
  return Query(REALTIME, {"site_id": site_id, "since": since})


def event_conditions(filters: Sequence[Filter]) -> list[str]:
  """The WHERE conditions of an events query: its scope, then one per filter."""
  conditions = [EVENTS_SCOPE]
  for item in filters:
    if item.property == "page":
      conditions.append(PAGE_ON_EVENTS)
    elif item.property in VISIT_PAGE_ON_EVENTS:
      conditions.append(VISIT_PAGE_ON_EVENTS[item.property])
    else:
      conditions.append(session_filter(item))
  return conditions


def merged_sessions(
  filters: Sequence[Filter],
  *,
  extra: Sequence[str] = (),
  value: str | None = None,
  by: str | None = None,
) -> tuple[str, list[str]]:
  """The visits started in the range, one row each, and the conditions on the merged rows.

  A filter on a stored column goes into the WHERE of the partial rows. An entry or exit
  page exists only once a visit's rows are merged, so its filter is returned for the
  query around this one.
  """
  conditions = [SESSIONS_SCOPE]
  outer: list[str] = []
  pages: set[str] = {by} if by in VISIT_PAGE_MERGES else set()
  for item in filters:
    if item.property == "page":
      conditions.append(PAGE_ON_SESSIONS)
    elif item.property in VISIT_PAGE_ON_SESSIONS:
      outer.append(VISIT_PAGE_ON_SESSIONS[item.property])
      pages.add(item.property)
    else:
      conditions.append(session_filter(item))
  conditions.extend(extra)
  columns = [SESSION_COLUMNS, *(VISIT_PAGE_MERGES[page] for page in sorted(pages))]
  if value is not None:
    columns.append(value)
  sql = f"SELECT {', '.join(columns)} FROM sessions WHERE {' AND '.join(conditions)}{SESSION_GROUP}"  # noqa: S608 (constants only)
  return sql, outer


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
