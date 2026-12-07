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
    pytest.param("entry_page", id="entry_page"),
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
