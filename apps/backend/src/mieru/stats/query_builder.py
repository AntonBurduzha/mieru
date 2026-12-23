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


@dataclass(frozen=True)
class Scope:
  """What every stats query reads: one site, [start, end) in UTC, its timezone, the filters."""

  site_id: int
  timezone: str
  start: datetime
  end: datetime
  filters: tuple[Filter, ...]

  def parameters(self) -> dict[str, object]:
    """The values of every placeholder; a filter's goes under its property's name."""
    values: dict[str, object] = {
      "site_id": self.site_id,
      "start": self.start,
      "end": self.end,
      "tz": self.timezone,
    }
    values.update((item.property, item.value) for item in self.filters)
    return values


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
# sessions, read as text by a breakdown. country is a FixedString(2), read as a String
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
# Each placeholder is named after its property, which comes from the table above
SESSION_FILTERS: Final[dict[str, str]] = {
  prop: prop + " = {" + prop + ":String}" for prop in SESSION_COLUMN_VALUES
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
VISIT_PAGE_MERGES: Final[dict[str, tuple[str, str]]] = {
  "entry_page": ("argMinMerge", "entry_path"),
  "exit_page": ("argMaxMerge", "exit_path"),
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


def events_query(scope: Scope, *, interval: Interval | None = None) -> Query:
  """Visitors, page views and events in [start, end): one row, or one per bucket."""
  where = " AND ".join(event_conditions(scope.filters))
  return counts_query(EVENT_COUNTS, f"events WHERE {where}", "timestamp", scope, interval)


def sessions_query(scope: Scope, *, interval: Interval | None = None) -> Query:
  """Visits, bounces and their total length, for sessions started in [start, end)."""
  merged, outer = merged_sessions(scope.filters)
  where = f" WHERE {' AND '.join(outer)}" if outer else ""
  return counts_query(SESSION_COUNTS, f"({merged}){where}", "session_start", scope, interval)


def counts_query(
  counts: str, source: str, time: str, scope: Scope, interval: Interval | None
) -> Query:
  """The counts over a source: one row, or one per bucket of its time column.

  A bucket's key is the Unix time of the local hour's start, or the local date.
  """
  if interval is None:
    return Query(f"SELECT {counts} FROM {source}", scope.parameters())  # noqa: S608 (constants only)
  local = time + ", {tz:String}"
  bucket = f"toUnixTimestamp(toStartOfHour({local}))" if interval == "hour" else f"toDate({local})"
  sql = f"SELECT {bucket} AS bucket, {counts} FROM {source} GROUP BY bucket"  # noqa: S608 (constants only)
  return Query(sql, scope.parameters())


def events_breakdown_query(scope: Scope, *, by: str, limit: int, offset: int) -> Query:
  """One page of (value, visitors, pageviews, events) rows, most visitors first."""
  value = EVENT_BREAKDOWN_VALUES.get(by)
  if value is None:
    raise ValueError(f"not an events breakdown: {by!r}")
  # An empty value (no UTM tag) is no row
  where = " AND ".join([*event_conditions(scope.filters), f"{value} != ''"])
  sql = (
    f"SELECT {value} AS value, {EVENT_COUNTS} FROM events WHERE {where}"  # noqa: S608 (constants only)
    f" GROUP BY value{EVENTS_ORDER}{PAGING}"
  )
  return Query(sql, {**scope.parameters(), "row_limit": limit, "row_offset": offset})


def sessions_breakdown_query(
  scope: Scope,
  *,
  by: str,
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
    alias = VISIT_PAGE_MERGES[by][1]
    value = f"{alias} AS value"
    if keys is not None:
      outer.append(alias + IN_KEYS)
  else:
    raise ValueError(f"not a sessions breakdown: {by!r}")
  merged, conditions = merged_sessions(scope.filters, extra=inner, value=value, by=by)
  # A visit without a page view has no entry page: no row
  where = " AND ".join([*conditions, *outer, "value != ''"])
  sql = f"SELECT value, {SESSION_COUNTS} FROM ({merged}) WHERE {where} GROUP BY value"  # noqa: S608 (constants only)
  values = scope.parameters()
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
  """The WHERE conditions of an events query: its scope, then one per filter.

  An entry or exit page keeps the events of the visits started in the range with that page.
  """
  conditions = [EVENTS_SCOPE]
  for item in filters:
    if item.property == "page":
      conditions.append(PAGE_ON_EVENTS)
    elif item.property in VISIT_PAGE_MERGES:
      page, (merge, _) = item.property, VISIT_PAGE_MERGES[item.property]
      conditions.append(
        "session_id IN (SELECT session_id FROM sessions WHERE "  # noqa: S608 (constants only)
        f"{SESSIONS_SCOPE} GROUP BY session_id HAVING {merge}({page}) = {{{page}:String}})"
      )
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
    elif item.property in VISIT_PAGE_MERGES:
      outer.append(VISIT_PAGE_MERGES[item.property][1] + " = {" + item.property + ":String}")
      pages.add(item.property)
    else:
      conditions.append(session_filter(item))
  conditions.extend(extra)
  columns = [SESSION_COLUMNS]
  for page in sorted(pages):
    merge, alias = VISIT_PAGE_MERGES[page]
    columns.append(f"{merge}({page}) AS {alias}")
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
