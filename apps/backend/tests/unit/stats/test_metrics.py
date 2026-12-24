"""Metrics: the six names, where each comes from, the defaults, and the comma list."""

import pytest

from mieru.core.errors import ValidationFailed
from mieru.stats import metrics as stat_metrics
from mieru.stats.metrics import (
  AGGREGATE_DEFAULT,
  EVENT_METRICS,
  METRICS,
  SESSION_METRICS,
  TIMESERIES_DEFAULT,
  Metric,
  parse_metrics,
)

SIX = {"visitors", "visits", "pageviews", "events", "bounce_rate", "visit_duration"}


def test_there_are_six_metrics() -> None:
  assert len(METRICS) == 6
  assert set(METRICS) == SIX


def test_visitors_pageviews_and_events_come_from_events() -> None:
  assert set(EVENT_METRICS) == {"visitors", "pageviews", "events"}


def test_visits_bounce_rate_and_visit_duration_come_from_sessions() -> None:
  assert set(SESSION_METRICS) == {"visits", "bounce_rate", "visit_duration"}


def test_aggregate_defaults_to_the_five_headline_metrics_in_order() -> None:
  assert list(AGGREGATE_DEFAULT) == [
    "visitors",
    "visits",
    "pageviews",
    "bounce_rate",
    "visit_duration",
  ]


def test_timeseries_defaults_to_visitors() -> None:
  assert list(TIMESERIES_DEFAULT) == ["visitors"]


def test_the_order_asked_is_kept() -> None:
  assert parse_metrics("pageviews,visit_duration,visitors", default=AGGREGATE_DEFAULT) == [
    "pageviews",
    "visit_duration",
    "visitors",
  ]


def test_all_six_parse() -> None:
  raw = "events,bounce_rate,visits,visitors,visit_duration,pageviews"
  assert parse_metrics(raw, default=AGGREGATE_DEFAULT) == raw.split(",")


def test_repeats_are_dropped_and_the_first_place_kept() -> None:
  assert parse_metrics("visits,visitors,visits,visitors", default=TIMESERIES_DEFAULT) == [
    "visits",
    "visitors",
  ]


@pytest.mark.parametrize(
  "raw",
  [
    pytest.param("visitors,clicks", id="one_unknown"),
    pytest.param("conversion_rate", id="after_the_mvp"),
    pytest.param("visitors);DROP TABLE events;--", id="hostile"),
  ],
)
def test_an_unknown_metric_is_refused_as_unknown_metric(raw: str) -> None:
  with pytest.raises(ValidationFailed) as exc_info:
    parse_metrics(raw, default=AGGREGATE_DEFAULT)
  assert exc_info.value.details == {"reason": "unknown_metric"}


@pytest.mark.parametrize("raw", [None, ""])
def test_none_or_empty_gives_the_default(raw: str | None) -> None:
  assert parse_metrics(raw, default=AGGREGATE_DEFAULT) == list(AGGREGATE_DEFAULT)
  assert parse_metrics(raw, default=TIMESERIES_DEFAULT) == ["visitors"]


# T38: the change against the previous period


@pytest.mark.parametrize(
  ("metric", "current", "previous", "expected"),
  [
    pytest.param("visitors", 112, 100, 12, id="visitors_up"),
    pytest.param("visits", 80, 100, -20, id="visits_down"),
    pytest.param("pageviews", 5, 3, 67, id="pageviews_rounded_up"),
    pytest.param("events", 4, 3, 33, id="events_rounded_down"),
    pytest.param("visitors", 7, 7, 0, id="no_change"),
    pytest.param("pageviews", 0, 40, -100, id="everything_gone"),
    pytest.param("visitors", 300, 100, 200, id="tripled"),
  ],
)
def test_change_of_a_count_is_a_whole_percent_of_the_previous(
  metric: Metric, current: int, previous: int, expected: int
) -> None:
  result = stat_metrics.change(metric, current, previous, 10)

  assert result == expected
  assert type(result) is int


@pytest.mark.parametrize("metric", ["visitors", "visits", "pageviews", "events"])
def test_change_of_a_count_is_none_when_the_previous_is_0(metric: Metric) -> None:
  assert stat_metrics.change(metric, 25, 0, 0) is None
  assert stat_metrics.change(metric, 0, 0, 0) is None


def test_change_of_a_count_does_not_need_the_previous_visits() -> None:
  # With only event metrics asked, no sessions query is sent, so the visits are 0
  assert stat_metrics.change("visitors", 5, 3, 0) == 67


@pytest.mark.parametrize(
  ("current", "previous", "expected"),
  [
    pytest.param(60, 75, -15, id="down"),
    pytest.param(80, 50, 30, id="up"),
    pytest.param(50, 50, 0, id="same"),
    # A previous bounce rate of 0 is a real number when the period had visits
    pytest.param(40, 0, 40, id="from_zero"),
    pytest.param(0, 25, -25, id="to_zero"),
  ],
)
def test_change_of_bounce_rate_is_the_difference_in_points(
  current: int, previous: int, expected: int
) -> None:
  result = stat_metrics.change("bounce_rate", current, previous, 4)

  assert result == expected
  assert type(result) is int


@pytest.mark.parametrize(
  ("current", "previous", "expected"),
  [
    pytest.param(42, 15, 27, id="longer"),
    pytest.param(10, 30, -20, id="shorter"),
    pytest.param(33, 33, 0, id="same"),
    pytest.param(25, 0, 25, id="from_zero"),
  ],
)
def test_change_of_visit_duration_is_the_difference_in_seconds(
  current: int, previous: int, expected: int
) -> None:
  result = stat_metrics.change("visit_duration", current, previous, 2)

  assert result == expected
  assert type(result) is int


@pytest.mark.parametrize("metric", ["bounce_rate", "visit_duration"])
def test_change_of_bounce_rate_and_visit_duration_is_none_without_previous_visits(
  metric: Metric,
) -> None:
  assert stat_metrics.change(metric, 40, 0, 0) is None
