"""The query builder: SQL text from constants and whitelists only, every value a bound parameter.

The site id, the bounds, the timezone and the filter values are chosen so that none of them
can show up in SQL by chance: if one is in the text, the builder put it there.
"""

import re
from collections.abc import Callable, Sequence
from datetime import UTC, datetime

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from mieru.stats import query_builder
from mieru.stats.filters import Filter
from mieru.stats.periods import Interval
from mieru.stats.query_builder import Query, events_query, sessions_query

Builder = Callable[..., Query]

SITE_ID = 987_654_321
TIMEZONE = "America/Argentina/Buenos_Aires"
START = datetime(2026, 11, 1, 3, 17, 29, tzinfo=UTC)
END = datetime(2026, 11, 9, 5, 41, 53, tzinfo=UTC)
HOSTILE = "'); DROP TABLE events; --"

PROPERTIES = [
  "source",
  "utm_source",
  "utm_medium",
  "utm_campaign",
  "country",
  "device",
  "browser",
  "os",
  "page",
]
VALUES = {prop: f"zq{index}-{prop}-value" for index, prop in enumerate(PROPERTIES)}
ALL_FILTERS = [Filter(prop, value) for prop, value in VALUES.items()]

BUILDERS = [
  pytest.param(events_query, id="events"),
  pytest.param(sessions_query, id="sessions"),
]
INTERVALS = [
  pytest.param(None, id="no_interval"),
  pytest.param("day", id="day"),
  pytest.param("hour", id="hour"),
]
TIMEZONES = ["UTC", "Europe/Kyiv", "Asia/Tokyo", TIMEZONE]

# {name:Type}, ClickHouse's server-side parameter
PLACEHOLDER = re.compile(r"\{(\w+):")


def build(
  builder: Builder,
  *,
  site_id: int = SITE_ID,
  start: datetime = START,
  end: datetime = END,
  timezone: str = TIMEZONE,
  filters: Sequence[Filter] = (),
  interval: Interval | None = None,
) -> Query:
  return builder(
    site_id, start=start, end=end, timezone=timezone, filters=list(filters), interval=interval
  )


def renderings_of_values() -> list[str]:
  """Every way the test's values could be written into SQL text."""
  return [
    str(SITE_ID),
    TIMEZONE,
    "Buenos_Aires",
    *VALUES.values(),
    "2026-11-01",
    "2026-11-09",
    "03:17:29",
    "05:41:53",
    str(int(START.timestamp())),
    str(int(END.timestamp())),
  ]


@pytest.mark.parametrize("interval", INTERVALS)
@pytest.mark.parametrize("builder", BUILDERS)
def test_no_value_appears_in_the_sql(builder: Builder, interval: Interval | None) -> None:
  query = build(builder, filters=ALL_FILTERS, interval=interval)
  assert [text for text in renderings_of_values() if text in query.sql] == []


@pytest.mark.parametrize("interval", INTERVALS)
@pytest.mark.parametrize("builder", BUILDERS)
def test_every_value_is_a_bound_parameter(builder: Builder, interval: Interval | None) -> None:
  query = build(builder, filters=ALL_FILTERS, interval=interval)
  bound = list(query.parameters.values())

  assert SITE_ID in bound
  assert START in bound
  assert END in bound
  assert [value for value in VALUES.values() if value not in bound] == []


@pytest.mark.parametrize("interval", ["day", "hour"])
@pytest.mark.parametrize("builder", BUILDERS)
def test_buckets_take_the_timezone_as_a_bound_parameter(
  builder: Builder, interval: Interval
) -> None:
  # Without an interval the UTC bounds are all a query needs, so only buckets must use it
  query = build(builder, filters=ALL_FILTERS, interval=interval)

  assert TIMEZONE in query.parameters.values()
  assert TIMEZONE not in query.sql


@pytest.mark.parametrize("interval", INTERVALS)
@pytest.mark.parametrize("builder", BUILDERS)
def test_every_placeholder_has_a_parameter(builder: Builder, interval: Interval | None) -> None:
  query = build(builder, filters=ALL_FILTERS, interval=interval)
  placeholders = set(PLACEHOLDER.findall(query.sql))

  assert placeholders, query.sql
  assert placeholders <= set(query.parameters)


@pytest.mark.parametrize("interval", INTERVALS)
@pytest.mark.parametrize("builder", BUILDERS)
def test_without_filters_the_values_stay_out_too(
  builder: Builder, interval: Interval | None
) -> None:
  query = build(builder, interval=interval)

  assert [text for text in renderings_of_values() if text in query.sql] == []
  assert set(PLACEHOLDER.findall(query.sql)) <= set(query.parameters)
  assert {SITE_ID, START, END} <= set(query.parameters.values())


@pytest.mark.parametrize("prop", PROPERTIES)
@pytest.mark.parametrize("builder", BUILDERS)
def test_a_hostile_value_stays_out_of_the_sql(builder: Builder, prop: str) -> None:
  query = build(builder, filters=[Filter(prop, HOSTILE)])

  assert HOSTILE not in query.sql
  assert "DROP" not in query.sql.upper()
  assert HOSTILE in query.parameters.values()


@pytest.mark.parametrize("interval", INTERVALS)
@pytest.mark.parametrize("builder", BUILDERS)
def test_every_read_of_a_table_is_scoped_by_the_site_id(
  builder: Builder, interval: Interval | None
) -> None:
  query = build(builder, filters=ALL_FILTERS, interval=interval)
  reads = re.findall(r"\bFROM\s+(?:events|sessions)\b", query.sql, re.IGNORECASE)
  scoped = re.findall(r"\bsite_id\s*=\s*\{(\w+):", query.sql)

  assert reads, query.sql
  assert len(scoped) >= len(reads), query.sql
  assert {query.parameters[name] for name in scoped} == {SITE_ID}


def test_the_sessions_query_keeps_visits_with_the_page_through_a_subquery() -> None:
  query = build(sessions_query, filters=[Filter("page", "/pricing")])

  assert re.search(r"\bsession_id\s+IN\s*\(\s*SELECT\b", query.sql, re.IGNORECASE), query.sql
  assert re.search(r"\bFROM\s+events\b", query.sql, re.IGNORECASE), query.sql
  assert "/pricing" not in query.sql
  assert "/pricing" in query.parameters.values()


def test_the_sessions_query_without_a_page_filter_has_no_subquery() -> None:
  query = build(sessions_query, filters=[Filter("source", "Google")])
  assert not re.search(r"\bsession_id\s+IN\b", query.sql, re.IGNORECASE), query.sql


def test_the_events_query_filters_the_page_on_pathname() -> None:
  query = build(events_query, filters=[Filter("page", "/pricing")])

  assert "pathname" in query.sql
  assert "/pricing" in query.parameters.values()


@pytest.mark.parametrize(
  "prop",
  [
    pytest.param("city", id="city"),
    pytest.param("source; DROP TABLE events; --", id="hostile"),
  ],
)
@pytest.mark.parametrize("builder", BUILDERS)
def test_a_filter_outside_the_whitelist_raises_value_error(builder: Builder, prop: str) -> None:
  with pytest.raises(ValueError):  # noqa: PT011 (the spec fixes the type, not the message)
    build(builder, filters=[Filter(prop, "x")])


@pytest.mark.parametrize("builder", BUILDERS)
def test_the_same_arguments_give_the_same_query(builder: Builder) -> None:
  assert build(builder, filters=ALL_FILTERS, interval="hour") == build(
    builder, filters=ALL_FILTERS, interval="hour"
  )


@settings(derandomize=True)
@given(
  site_id=st.integers(min_value=1, max_value=2**32 - 1),
  prop=st.sampled_from(PROPERTIES),
  value=st.text(max_size=50),
  timezone=st.sampled_from(TIMEZONES),
  # 2020-01-01 to 2030-01-01, whole seconds as ClickHouse keeps them
  start=st.integers(min_value=1_577_836_800, max_value=1_893_456_000).map(
    lambda seconds: datetime.fromtimestamp(seconds, UTC)
  ),
  interval=st.sampled_from([None, "day", "hour"]),
)
def test_the_sql_never_depends_on_the_values(
  site_id: int,
  prop: str,
  value: str,
  timezone: str,
  start: datetime,
  interval: Interval | None,
) -> None:
  for builder in (events_query, sessions_query):
    baseline = build(builder, filters=[Filter(prop, "baseline")], interval=interval)
    query = build(
      builder,
      site_id=site_id,
      start=start,
      end=END,
      timezone=timezone,
      filters=[Filter(prop, value)],
      interval=interval,
    )
    assert query.sql == baseline.sql
    assert value in query.parameters.values()


# T19: the entry and exit page filters, the breakdowns and realtime. The new builders are
# reached through the module, so the T18 tests above still run while they don't exist

ENTRY_EXIT_VALUES = {"entry_page": "zq9-entry-page-value", "exit_page": "zq10-exit-page-value"}
ENTRY_EXIT_FILTERS = [Filter(prop, value) for prop, value in ENTRY_EXIT_VALUES.items()]
ELEVEN_FILTERS = ALL_FILTERS + ENTRY_EXIT_FILTERS
# Paging values no SQL would hold by chance
ROW_LIMIT = 9_173
ROW_OFFSET = 48_611
KEYS = ["zq-key-one", "zq-key-two"]
SINCE = datetime(2026, 11, 9, 5, 36, 53, tzinfo=UTC)

EVENT_BREAKDOWNS = [
  "source",
  "utm_source",
  "utm_medium",
  "utm_campaign",
  "page",
  "country",
  "device",
  "browser",
  "os",
]
SESSION_BREAKDOWNS = [
  "source",
  "utm_source",
  "utm_medium",
  "utm_campaign",
  "entry_page",
  "exit_page",
  "country",
  "device",
  "browser",
  "os",
]


def renderings_of_t19_values() -> list[str]:
  return [
    *renderings_of_values(),
    *ENTRY_EXIT_VALUES.values(),
    str(ROW_LIMIT),
    str(ROW_OFFSET),
    *KEYS,
    "05:36:53",
    str(int(SINCE.timestamp())),
  ]


def events_breakdown(by: str, *, filters: Sequence[Filter] = ELEVEN_FILTERS) -> Query:
  builder: Builder = query_builder.events_breakdown_query
  return builder(
    SITE_ID,
    by=by,
    start=START,
    end=END,
    timezone=TIMEZONE,
    filters=list(filters),
    limit=ROW_LIMIT,
    offset=ROW_OFFSET,
  )


def sessions_breakdown(
  by: str, *, filters: Sequence[Filter] = ELEVEN_FILTERS, keys: list[str] | None = None
) -> Query:
  builder: Builder = query_builder.sessions_breakdown_query
  if keys is not None:
    return builder(
      SITE_ID, by=by, start=START, end=END, timezone=TIMEZONE, filters=list(filters), keys=keys
    )
  return builder(
    SITE_ID,
    by=by,
    start=START,
    end=END,
    timezone=TIMEZONE,
    filters=list(filters),
    limit=ROW_LIMIT,
    offset=ROW_OFFSET,
  )


def assert_values_bound_not_written(query: Query) -> None:
  assert [text for text in renderings_of_t19_values() if text in query.sql] == []
  assert set(PLACEHOLDER.findall(query.sql)) <= set(query.parameters), query.sql


def assert_scoped_by_the_site(query: Query) -> None:
  reads = re.findall(r"\bFROM\s+(?:events|sessions)\b", query.sql, re.IGNORECASE)
  scoped = re.findall(r"\bsite_id\s*=\s*\{(\w+):", query.sql)
  assert reads, query.sql
  assert len(scoped) >= len(reads), query.sql
  assert {query.parameters[name] for name in scoped} == {SITE_ID}


@pytest.mark.parametrize("interval", INTERVALS)
@pytest.mark.parametrize("builder", BUILDERS)
def test_entry_and_exit_page_filters_keep_their_values_out_of_the_sql(
  builder: Builder, interval: Interval | None
) -> None:
  query = build(builder, filters=ELEVEN_FILTERS, interval=interval)

  assert_values_bound_not_written(query)
  bound = query.parameters.values()
  assert [value for value in ENTRY_EXIT_VALUES.values() if value not in bound] == []
  assert_scoped_by_the_site(query)


@pytest.mark.parametrize("prop", ["entry_page", "exit_page"])
def test_the_sessions_query_filters_entry_and_exit_page_on_the_merged_visit(prop: str) -> None:
  query = build(sessions_query, filters=[Filter(prop, "/pricing")])
  merge = "argMinMerge(entry_page)" if prop == "entry_page" else "argMaxMerge(exit_page)"

  assert merge in query.sql, query.sql
  assert "/pricing" not in query.sql
  assert "/pricing" in query.parameters.values()


@pytest.mark.parametrize("prop", ["entry_page", "exit_page"])
def test_the_events_query_keeps_the_events_of_visits_with_that_entry_or_exit_page(
  prop: str,
) -> None:
  query = build(events_query, filters=[Filter(prop, "/pricing")])

  assert re.search(r"\bsession_id\s+IN\s*\(\s*SELECT\b", query.sql, re.IGNORECASE), query.sql
  assert re.search(r"\bFROM\s+sessions\b", query.sql, re.IGNORECASE), query.sql
  assert "/pricing" not in query.sql
  assert "/pricing" in query.parameters.values()
  assert_scoped_by_the_site(query)


@pytest.mark.parametrize("prop", ["entry_page", "exit_page"])
@pytest.mark.parametrize("builder", BUILDERS)
def test_a_hostile_entry_or_exit_page_stays_out_of_the_sql(builder: Builder, prop: str) -> None:
  query = build(builder, filters=[Filter(prop, HOSTILE)])

  assert HOSTILE not in query.sql
  assert "DROP" not in query.sql.upper()
  assert HOSTILE in query.parameters.values()


@pytest.mark.parametrize("by", EVENT_BREAKDOWNS)
def test_the_events_breakdown_keeps_every_value_out_of_the_sql(by: str) -> None:
  query = events_breakdown(by)

  assert_values_bound_not_written(query)
  assert {SITE_ID, START, END, ROW_LIMIT, ROW_OFFSET} <= set(query.parameters.values())
  bound = query.parameters.values()
  assert [f.value for f in ELEVEN_FILTERS if f.value not in bound] == []
  assert_scoped_by_the_site(query)


@pytest.mark.parametrize("by", SESSION_BREAKDOWNS)
def test_the_sessions_breakdown_keeps_every_value_out_of_the_sql(by: str) -> None:
  query = sessions_breakdown(by)

  assert_values_bound_not_written(query)
  assert {SITE_ID, START, END, ROW_LIMIT, ROW_OFFSET} <= set(query.parameters.values())
  bound = query.parameters.values()
  assert [f.value for f in ELEVEN_FILTERS if f.value not in bound] == []
  assert_scoped_by_the_site(query)


@pytest.mark.parametrize("by", EVENT_BREAKDOWNS)
def test_the_events_breakdown_pages_with_row_limit_and_row_offset(by: str) -> None:
  query = events_breakdown(by, filters=[])

  assert "LIMIT {row_limit:UInt32} OFFSET {row_offset:UInt32}" in query.sql, query.sql
  assert query.parameters["row_limit"] == ROW_LIMIT
  assert query.parameters["row_offset"] == ROW_OFFSET


@pytest.mark.parametrize("by", ["entry_page", "exit_page", "source"])
def test_the_sessions_breakdown_pages_with_row_limit_and_row_offset(by: str) -> None:
  query = sessions_breakdown(by, filters=[])

  assert "LIMIT {row_limit:UInt32} OFFSET {row_offset:UInt32}" in query.sql, query.sql
  assert query.parameters["row_limit"] == ROW_LIMIT
  assert query.parameters["row_offset"] == ROW_OFFSET


@pytest.mark.parametrize("by", SESSION_BREAKDOWNS)
def test_the_sessions_breakdown_with_keys_binds_them_as_an_array(by: str) -> None:
  query = sessions_breakdown(by, keys=KEYS)

  assert "{keys:Array(String)}" in query.sql, query.sql
  assert query.parameters["keys"] == KEYS
  assert_values_bound_not_written(query)
  assert_scoped_by_the_site(query)


@pytest.mark.parametrize("by", ["entry_page", "exit_page"])
def test_the_entry_and_exit_breakdowns_read_the_merged_visit(by: str) -> None:
  query = sessions_breakdown(by, filters=[])
  merge = "argMinMerge(entry_page)" if by == "entry_page" else "argMaxMerge(exit_page)"

  assert merge in query.sql, query.sql
  assert re.search(r"\bFROM\s+sessions\b", query.sql, re.IGNORECASE), query.sql


@pytest.mark.parametrize("prop", ["source", "page", "entry_page", "exit_page"])
@pytest.mark.parametrize("by", EVENT_BREAKDOWNS)
def test_a_hostile_filter_value_stays_out_of_the_events_breakdown_sql(by: str, prop: str) -> None:
  query = events_breakdown(by, filters=[Filter(prop, HOSTILE)])

  assert HOSTILE not in query.sql
  assert "DROP" not in query.sql.upper()
  assert HOSTILE in query.parameters.values()


@pytest.mark.parametrize("prop", ["source", "page", "entry_page", "exit_page"])
@pytest.mark.parametrize("by", SESSION_BREAKDOWNS)
def test_a_hostile_filter_value_stays_out_of_the_sessions_breakdown_sql(by: str, prop: str) -> None:
  query = sessions_breakdown(by, filters=[Filter(prop, HOSTILE)])

  assert HOSTILE not in query.sql
  assert "DROP" not in query.sql.upper()
  assert HOSTILE in query.parameters.values()


@pytest.mark.parametrize(
  "by",
  [
    pytest.param("entry_page", id="entry_page"),
    pytest.param("exit_page", id="exit_page"),
    pytest.param("city", id="city"),
    pytest.param("goal", id="goal"),
    pytest.param("source; DROP TABLE events; --", id="hostile"),
  ],
)
def test_an_events_breakdown_outside_its_whitelist_raises_value_error(by: str) -> None:
  with pytest.raises(ValueError):  # noqa: PT011 (the spec fixes the type, not the message)
    events_breakdown(by, filters=[])


@pytest.mark.parametrize(
  "by",
  [
    pytest.param("page", id="page"),
    pytest.param("city", id="city"),
    pytest.param("goal", id="goal"),
    pytest.param("source; DROP TABLE events; --", id="hostile"),
  ],
)
def test_a_sessions_breakdown_outside_its_whitelist_raises_value_error(by: str) -> None:
  with pytest.raises(ValueError):  # noqa: PT011 (the spec fixes the type, not the message)
    sessions_breakdown(by, filters=[])


def test_the_realtime_query_binds_the_site_and_the_moment() -> None:
  realtime: Builder = query_builder.realtime_query
  query = realtime(SITE_ID, since=SINCE)

  assert_values_bound_not_written(query)
  assert {SITE_ID, SINCE} <= set(query.parameters.values())
  assert_scoped_by_the_site(query)
  assert re.search(r"\bFROM\s+events\b", query.sql, re.IGNORECASE), query.sql
  assert "uniq(visitor_id)" in query.sql, query.sql


def test_the_realtime_sql_never_depends_on_the_site_or_the_moment() -> None:
  realtime: Builder = query_builder.realtime_query
  first = realtime(SITE_ID, since=SINCE)
  second = realtime(7, since=START)

  assert first.sql == second.sql
  assert first.parameters != second.parameters


@settings(derandomize=True)
@given(
  site_id=st.integers(min_value=1, max_value=2**32 - 1),
  prop=st.sampled_from([*PROPERTIES, "entry_page", "exit_page"]),
  value=st.text(max_size=50),
  by=st.sampled_from(["source", "country", "os"]),
)
def test_the_breakdown_sql_never_depends_on_the_values(
  site_id: int, prop: str, value: str, by: str
) -> None:
  builders: list[Builder] = [
    query_builder.events_breakdown_query,
    query_builder.sessions_breakdown_query,
  ]
  for builder in builders:
    baseline = builder(
      SITE_ID,
      by=by,
      start=START,
      end=END,
      timezone=TIMEZONE,
      filters=[Filter(prop, "baseline")],
      limit=10,
      offset=0,
    )
    query = builder(
      site_id,
      by=by,
      start=START,
      end=END,
      timezone="UTC",
      filters=[Filter(prop, value)],
      limit=100,
      offset=990,
    )
    assert query.sql == baseline.sql
    assert value in query.parameters.values()
