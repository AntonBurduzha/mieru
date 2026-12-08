"""The stats cache's pure parts: the key and the TTLs.

The parts a service hands to stats_key are plain JSON values here: the UTC bounds as ISO
text, the metrics as a list, the filters as [property, value] pairs.
"""

import re
from datetime import UTC, datetime, timedelta

import pytest
from mieru.stats.cache import REALTIME_TTL_S, range_ttl, stats_key

from mieru.stats import cache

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
