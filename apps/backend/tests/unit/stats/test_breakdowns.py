"""Breakdowns: the eleven properties, the metrics each supports, and the one that orders rows."""

from typing import Any, get_args

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from mieru.core.errors import ValidationFailed
from mieru.schemas.stats import BreakdownRow
from mieru.stats import breakdowns
from mieru.stats.breakdowns import (
  BREAKDOWN_METRICS,
  BREAKDOWN_PROPERTIES,
  BreakdownProperty,
  order_metric,
  parse_breakdown_metrics,
)
from mieru.stats.filters import FILTER_PROPERTIES
from mieru.stats.metrics import METRICS

# The order of the Stats API's breakdown properties
ELEVEN: list[BreakdownProperty] = [
  "source",
  "utm_source",
  "utm_medium",
  "utm_campaign",
  "page",
  "entry_page",
  "exit_page",
  "country",
  "device",
  "browser",
  "os",
]
SESSION_PROPERTIES: list[BreakdownProperty] = [
  "source",
  "utm_source",
  "utm_medium",
  "utm_campaign",
  "country",
  "device",
  "browser",
  "os",
]
SIX = {"visitors", "visits", "pageviews", "events", "bounce_rate", "visit_duration"}
PAGE_METRICS = {"visitors", "pageviews", "events"}
VISIT_METRICS = {"visits", "bounce_rate", "visit_duration"}
METRIC_REASONS = {"unknown_metric", "unsupported_metric"}


def reason_of(raw: str, by: BreakdownProperty) -> object:
  with pytest.raises(ValidationFailed) as exc_info:
    parse_breakdown_metrics(raw, by)
  return exc_info.value.details


def test_there_are_eleven_breakdown_properties_in_the_conventions_order() -> None:
  assert list(BREAKDOWN_PROPERTIES) == ELEVEN
  assert list(get_args(BreakdownProperty)) == ELEVEN


def test_one_property_list() -> None:
  row_properties = tuple(name for name in BreakdownRow.model_fields if name not in METRICS)

  assert FILTER_PROPERTIES is BREAKDOWN_PROPERTIES
  assert row_properties == BREAKDOWN_PROPERTIES
  assert not hasattr(breakdowns, "SESSION_PROPERTIES")


def test_every_property_has_its_metrics() -> None:
  assert set(BREAKDOWN_METRICS) == set(ELEVEN)


@pytest.mark.parametrize("by", SESSION_PROPERTIES)
def test_a_session_property_breaks_down_all_six_metrics(by: BreakdownProperty) -> None:
  assert set(BREAKDOWN_METRICS[by]) == SIX


def test_page_breaks_down_visitors_pageviews_and_events() -> None:
  assert set(BREAKDOWN_METRICS["page"]) == PAGE_METRICS


@pytest.mark.parametrize("by", ["entry_page", "exit_page"])
def test_entry_and_exit_page_break_down_visits_bounce_rate_and_visit_duration(
  by: BreakdownProperty,
) -> None:
  assert set(BREAKDOWN_METRICS[by]) == VISIT_METRICS


@pytest.mark.parametrize("by", [*SESSION_PROPERTIES, "page"])
def test_visitors_orders_the_rows_of_an_event_property(by: BreakdownProperty) -> None:
  assert order_metric(by) == "visitors"


@pytest.mark.parametrize("by", ["entry_page", "exit_page"])
def test_visits_orders_the_rows_of_entry_and_exit_page(by: BreakdownProperty) -> None:
  assert order_metric(by) == "visits"


@pytest.mark.parametrize("raw", [None, "", " , "])
@pytest.mark.parametrize(
  ("by", "default"),
  [
    ("source", "visitors"),
    ("country", "visitors"),
    ("page", "visitors"),
    ("entry_page", "visits"),
    ("exit_page", "visits"),
  ],
)
def test_no_metrics_give_the_order_metric(
  raw: str | None, by: BreakdownProperty, default: str
) -> None:
  assert parse_breakdown_metrics(raw, by) == [default]


def test_a_session_property_takes_all_six_in_the_order_asked() -> None:
  raw = "visit_duration,events,visitors,bounce_rate,visits,pageviews"
  assert parse_breakdown_metrics(raw, "source") == raw.split(",")


def test_page_takes_its_three_in_the_order_asked_each_once() -> None:
  assert parse_breakdown_metrics("events,visitors,events,pageviews", "page") == [
    "events",
    "visitors",
    "pageviews",
  ]


def test_entry_page_takes_its_three_in_the_order_asked() -> None:
  assert parse_breakdown_metrics("bounce_rate,visits,visit_duration", "entry_page") == [
    "bounce_rate",
    "visits",
    "visit_duration",
  ]


@pytest.mark.parametrize("metric", sorted(VISIT_METRICS))
def test_a_visit_metric_on_page_is_unsupported_metric(metric: str) -> None:
  assert reason_of(f"visitors,{metric}", "page") == {"reason": "unsupported_metric"}


@pytest.mark.parametrize("by", ["entry_page", "exit_page"])
@pytest.mark.parametrize("metric", sorted(PAGE_METRICS))
def test_an_event_metric_on_entry_or_exit_page_is_unsupported_metric(
  by: BreakdownProperty, metric: str
) -> None:
  assert reason_of(f"visits,{metric}", by) == {"reason": "unsupported_metric"}


@pytest.mark.parametrize("by", ["source", "page", "entry_page"])
def test_an_unknown_metric_is_still_unknown_metric(by: BreakdownProperty) -> None:
  assert reason_of("clicks", by) == {"reason": "unknown_metric"}


@settings(derandomize=True)
@given(
  by=st.sampled_from(ELEVEN),
  raw=st.lists(
    st.sampled_from([*sorted(SIX), "clicks", "conversion_rate", "", " "]), max_size=7
  ).map(",".join),
)
def test_any_metric_list_parses_to_supported_metrics_or_raises_a_metric_reason(
  by: BreakdownProperty, raw: str
) -> None:
  metrics: list[str] | None = None
  details: dict[str, Any] | None = None
  try:
    metrics = list(parse_breakdown_metrics(raw, by))
  except ValidationFailed as exc:
    details = exc.details

  if metrics is None:
    assert details is not None
    assert details.get("reason") in METRIC_REASONS
  else:
    assert metrics
    assert set(metrics) <= set(BREAKDOWN_METRICS[by])
    assert len(set(metrics)) == len(metrics)
