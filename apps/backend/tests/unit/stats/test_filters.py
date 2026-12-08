"""Filters: property==value pairs joined by ;, equality only, each property once."""

from typing import Any

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from mieru.core.errors import ValidationFailed
from mieru.stats.filters import FILTER_PROPERTIES, Filter, parse_filters

ELEVEN = [
  "source",
  "utm_source",
  "utm_medium",
  "utm_campaign",
  "country",
  "device",
  "browser",
  "os",
  "page",
  "entry_page",
  "exit_page",
]
FILTER_REASONS = {"malformed_filter", "unknown_filter", "duplicate_filter", "filter_too_long"}
MAX_VALUE = 2000


def reason_of(raw: str) -> object:
  with pytest.raises(ValidationFailed) as exc_info:
    parse_filters(raw)
  return exc_info.value.details


def test_there_are_eleven_filter_properties() -> None:
  assert len(FILTER_PROPERTIES) == 11
  assert set(FILTER_PROPERTIES) == set(ELEVEN)


@pytest.mark.parametrize("prop", ELEVEN)
def test_each_property_parses(prop: str) -> None:
  assert parse_filters(f"{prop}==Some value") == [Filter(prop, "Some value")]


def test_pairs_joined_by_semicolons_parse_in_order() -> None:
  assert parse_filters("source==Google;country==DE;page==/pricing") == [
    Filter("source", "Google"),
    Filter("country", "DE"),
    Filter("page", "/pricing"),
  ]


def test_all_eleven_at_once() -> None:
  raw = ";".join(f"{prop}=={prop}-value" for prop in ELEVEN)
  assert parse_filters(raw) == [Filter(prop, f"{prop}-value") for prop in ELEVEN]


@pytest.mark.parametrize("prop", ["entry_page", "exit_page"])
def test_entry_and_exit_page_parse_as_paths(prop: str) -> None:
  assert parse_filters(f"{prop}==/") == [Filter(prop, "/")]
  assert parse_filters(f"source==Google;{prop}==/pricing") == [
    Filter("source", "Google"),
    Filter(prop, "/pricing"),
  ]


def test_entry_page_twice_is_duplicate_filter() -> None:
  assert reason_of("entry_page==/;exit_page==/;entry_page==/a") == {"reason": "duplicate_filter"}


@pytest.mark.parametrize("raw", [None, ""])
def test_none_or_empty_gives_no_filters(raw: str | None) -> None:
  assert parse_filters(raw) == []


@pytest.mark.parametrize(
  "raw",
  [
    pytest.param(";source==Google", id="leading"),
    pytest.param("source==Google;", id="trailing"),
    pytest.param(";;source==Google;;", id="doubled"),
  ],
)
def test_empty_parts_are_ignored(raw: str) -> None:
  assert parse_filters(raw) == [Filter("source", "Google")]


def test_only_separators_give_no_filters() -> None:
  assert parse_filters(";;") == []


def test_empty_parts_between_pairs_are_ignored() -> None:
  assert parse_filters("source==Google;;country==DE") == [
    Filter("source", "Google"),
    Filter("country", "DE"),
  ]


def test_a_value_with_double_equals_is_kept_whole_after_the_first() -> None:
  assert parse_filters("page==/a==b") == [Filter("page", "/a==b")]


def test_a_value_keeps_its_spaces_quotes_and_symbols() -> None:
  value = 'It\'s "quoted" & spaced = ok'
  assert parse_filters(f"utm_campaign=={value}") == [Filter("utm_campaign", value)]


def test_a_value_of_2000_characters_is_accepted() -> None:
  value = "/" + "a" * (MAX_VALUE - 1)
  assert parse_filters(f"page=={value}") == [Filter("page", value)]


def test_a_value_of_2001_characters_is_filter_too_long() -> None:
  value = "/" + "a" * MAX_VALUE
  assert reason_of(f"page=={value}") == {"reason": "filter_too_long"}


@pytest.mark.parametrize(
  "raw",
  [
    pytest.param("source", id="no_operator"),
    pytest.param("source=Google", id="single_equals"),
    pytest.param("source!=Google", id="not_equals"),
    pytest.param("source==Google;country", id="second_part"),
  ],
)
def test_a_part_without_double_equals_is_malformed_filter(raw: str) -> None:
  assert reason_of(raw) == {"reason": "malformed_filter"}


@pytest.mark.parametrize(
  "raw",
  [
    pytest.param("city==Kyiv", id="not_a_property"),
    pytest.param("goal==1", id="goal_after_the_mvp"),
    pytest.param("prop:plan==pro", id="prop_after_the_mvp"),
    pytest.param("source' OR '1==x", id="hostile_property"),
  ],
)
def test_a_property_outside_the_list_is_unknown_filter(raw: str) -> None:
  assert reason_of(raw) == {"reason": "unknown_filter"}


@pytest.mark.parametrize(
  "raw",
  [
    pytest.param("source==Google;source==Bing", id="different_values"),
    pytest.param("country==DE;device==mobile;country==DE", id="same_value"),
  ],
)
def test_a_property_twice_is_duplicate_filter(raw: str) -> None:
  assert reason_of(raw) == {"reason": "duplicate_filter"}


# Filter-shaped text, so hypothesis reaches every branch, and plain text for the rest
properties = st.sampled_from([*ELEVEN, "city", "goal", "", "Source"]) | st.text(max_size=12)
operators = st.sampled_from(["==", "=", "", "===", "!="])
values = st.text(max_size=30) | st.text(alphabet="ab=;", max_size=30)
parts = st.builds(lambda p, o, v: f"{p}{o}{v}", properties, operators, values)
filter_strings = st.lists(parts, max_size=5).map(";".join) | st.text(max_size=100)


@settings(derandomize=True)
@given(raw=filter_strings)
def test_any_string_parses_or_raises_validation_failed(raw: str) -> None:
  filters: list[Filter] | None = None
  details: dict[str, Any] | None = None
  try:
    filters = parse_filters(raw)
  except ValidationFailed as exc:
    details = exc.details

  if filters is None:
    assert details is not None
    assert details.get("reason") in FILTER_REASONS
  else:
    assert all(isinstance(f, Filter) for f in filters)
    assert all(f.property in FILTER_PROPERTIES for f in filters)
    assert all(len(f.value) <= MAX_VALUE for f in filters)
    assert len({f.property for f in filters}) == len(filters)
