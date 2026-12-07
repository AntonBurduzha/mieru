"""Metrics: the six names, where each comes from, the defaults, and the comma list."""

import pytest

from mieru.core.errors import ValidationFailed
from mieru.stats.metrics import (
  AGGREGATE_DEFAULT,
  EVENT_METRICS,
  METRICS,
  SESSION_METRICS,
  TIMESERIES_DEFAULT,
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
