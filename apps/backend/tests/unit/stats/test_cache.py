"""The stats cache's pure parts: the key and the TTLs.

The parts a service hands to stats_key are plain JSON values here: the UTC bounds as ISO
text, the metrics as a list, the filters as [property, value] pairs.
"""

import re
from datetime import UTC, date, datetime, timedelta
from typing import Literal

import pytest
import time_machine

from mieru.models import Site
from mieru.services.stats import range_entry
from mieru.stats import cache
from mieru.stats.cache import REALTIME_TTL_S, range_ttl, stats_key
from mieru.stats.periods import DateRange

KEY = re.compile(r"cache:stats:[0-9a-f]{64}")
SITE_ID = 42
NOW = datetime(2026, 11, 20, 12, 0, tzinfo=UTC)
# Distinctive, so a value in the key could only have been put there
GOOGLE = "zq-Google-value"
GERMANY = "zq-DE-value"


def parts(**overrides: object) -> dict[str, object]:
  """A breakdown's parts, each one set, so a change to any of them can show."""
  base: dict[str, object] = {
    "timezone": "Europe/Kyiv",
    "start": "2026-11-13T22:00:00+00:00",
    "end": "2026-11-20T22:00:00+00:00",
    "interval": "day",
    "metrics": ["visitors", "pageviews"],
    "filters": [["country", GERMANY], ["source", GOOGLE]],
    "property": "page",
    "limit": 10,
    "page": 1,
  }
  return base | overrides


def test_a_key_is_the_prefix_and_a_sha256_hex() -> None:
  assert KEY.fullmatch(stats_key("breakdown", SITE_ID, parts()))


def test_the_same_query_gives_the_same_key() -> None:
  assert stats_key("breakdown", SITE_ID, parts()) == stats_key("breakdown", SITE_ID, parts())


def test_the_order_of_the_parts_mapping_does_not_change_the_key() -> None:
  forwards = parts()
  backwards = dict(reversed(list(forwards.items())))
  assert stats_key("breakdown", SITE_ID, forwards) == stats_key("breakdown", SITE_ID, backwards)


def test_the_filter_order_does_not_change_the_key() -> None:
  sorted_filters = parts(filters=[["country", GERMANY], ["source", GOOGLE]])
  reversed_filters = parts(filters=[["source", GOOGLE], ["country", GERMANY]])
  assert stats_key("aggregate", SITE_ID, sorted_filters) == stats_key(
    "aggregate", SITE_ID, reversed_filters
  )


def test_no_filter_value_is_in_the_key() -> None:
  key = stats_key("breakdown", SITE_ID, parts())
  assert GOOGLE not in key
  assert GERMANY not in key


@pytest.mark.parametrize(
  ("name", "other"),
  [
    ("timezone", "UTC"),
    ("start", "2026-11-12T22:00:00+00:00"),
    ("end", "2026-11-19T22:00:00+00:00"),
    ("interval", "hour"),
    ("metrics", ["pageviews", "visitors"]),
    ("metrics", ["visitors"]),
    ("filters", [["country", GERMANY]]),
    ("filters", [["country", GERMANY], ["source", "Bing"]]),
    ("filters", []),
    ("property", "source"),
    ("limit", 11),
    ("page", 2),
  ],
)
def test_every_part_changes_the_key(name: str, other: object) -> None:
  assert stats_key("breakdown", SITE_ID, parts(**{name: other})) != stats_key(
    "breakdown", SITE_ID, parts()
  )


def test_the_kind_changes_the_key() -> None:
  keys = {stats_key(kind, SITE_ID, parts()) for kind in ("aggregate", "timeseries", "breakdown")}
  assert len(keys) == 3


def test_the_site_changes_the_key() -> None:
  assert stats_key("aggregate", SITE_ID, parts()) != stats_key("aggregate", SITE_ID + 1, parts())


def test_the_cache_version_changes_the_key(monkeypatch: pytest.MonkeyPatch) -> None:
  before = stats_key("aggregate", SITE_ID, parts())
  monkeypatch.setattr(cache, "CACHE_VERSION", f"{cache.CACHE_VERSION}-next")
  assert stats_key("aggregate", SITE_ID, parts()) != before


@pytest.mark.parametrize(
  "end",
  [
    pytest.param(NOW - timedelta(hours=2), id="exactly_2_hours_before"),
    pytest.param(NOW - timedelta(hours=2, seconds=1), id="just_over_2_hours_before"),
    pytest.param(NOW - timedelta(days=40), id="long_ago"),
  ],
)
def test_a_range_that_ended_2_hours_ago_or_more_is_kept_24_hours(end: datetime) -> None:
  assert range_ttl(end, NOW) == 86_400


@pytest.mark.parametrize(
  "end",
  [
    pytest.param(NOW - timedelta(hours=1, minutes=59, seconds=59), id="just_under_2_hours"),
    pytest.param(NOW - timedelta(hours=1), id="an_hour_before"),
    pytest.param(NOW, id="ends_now"),
    pytest.param(NOW + timedelta(hours=12), id="includes_today"),
  ],
)
def test_a_range_that_ended_less_than_2_hours_ago_is_kept_30_seconds(end: datetime) -> None:
  assert range_ttl(end, NOW) == 30


def test_realtime_is_kept_10_seconds() -> None:
  assert REALTIME_TTL_S == 10


# T38: a compared answer and a plain one never share a key

KYIV_SITE = Site(id=SITE_ID, timezone="Europe/Kyiv")
WEEK = DateRange(date(2026, 11, 14), date(2026, 11, 20))
PREVIOUS: Literal["previous_period"] = "previous_period"


def entry(
  dates: DateRange,
  *,
  compare: Literal["previous_period"] | None,
  kind: str = "aggregate",
  at: datetime = NOW,
) -> tuple[str, int]:
  """range_entry for the site, with time held at `at` (NOW is 2026-11-20 12:00 UTC)."""
  with time_machine.travel(at, tick=False):
    return range_entry(kind, KYIV_SITE, dates, metrics=["visitors"], filters=[], compare=compare)


@pytest.mark.parametrize("kind", ["aggregate", "timeseries"])
def test_compare_gives_a_key_apart_from_the_plain_one(kind: str) -> None:
  plain_key, _ = entry(WEEK, compare=None, kind=kind)
  compared_key, _ = entry(WEEK, compare=PREVIOUS, kind=kind)

  assert KEY.fullmatch(plain_key)
  assert KEY.fullmatch(compared_key)
  assert compared_key != plain_key


def test_compare_gives_the_same_key_to_the_same_comparison() -> None:
  assert entry(WEEK, compare=PREVIOUS)[0] == entry(WEEK, compare=PREVIOUS)[0]


def test_compare_keys_follow_the_previous_bounds() -> None:
  # The month is the same range on the 20th and the 25th, but it is compared with the 20
  # days before it, then with the 25
  month = DateRange(date(2026, 11, 1), date(2026, 11, 30))

  on_the_20th = entry(month, compare=PREVIOUS)[0]
  on_the_25th = entry(month, compare=PREVIOUS, at=NOW + timedelta(days=5))[0]

  assert on_the_20th != on_the_25th


@pytest.mark.parametrize(
  ("dates", "ttl_s"),
  [
    pytest.param(WEEK, 30, id="a_range_with_today"),
    pytest.param(DateRange(date(2026, 10, 1), date(2026, 10, 7)), 86_400, id="a_past_range"),
  ],
)
def test_compare_keeps_the_ttl_of_the_current_range(dates: DateRange, ttl_s: int) -> None:
  assert entry(dates, compare=None)[1] == ttl_s
  assert entry(dates, compare=PREVIOUS)[1] == ttl_s
