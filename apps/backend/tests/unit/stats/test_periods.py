"""Periods: the MVP periods as local dates, a day's UTC bounds, the interval and the buckets.

Expected values are written out by hand, never computed with zoneinfo here: Kyiv's
daylight-saving days of 2026 are 2026-03-29 (23 hours) and 2026-10-25 (25 hours).
"""

from datetime import UTC, date, datetime, timedelta
from itertools import pairwise

import pytest

from mieru.core.errors import ValidationFailed
from mieru.stats import periods
from mieru.stats.periods import (
  DateRange,
  Interval,
  Period,
  buckets,
  choose_interval,
  resolve_period,
  utc_bounds,
)

KYIV = "Europe/Kyiv"
TODAY = date(2026, 11, 15)

# Kyiv's hours, as the spec labels them: the local start with its offset
FALL_BACK_HOURS = [f"2026-10-25T{hour:02d}:00:00+03:00" for hour in range(4)] + [
  f"2026-10-25T{hour:02d}:00:00+02:00" for hour in range(3, 24)
]
SPRING_FORWARD_HOURS = [f"2026-03-29T{hour:02d}:00:00+02:00" for hour in range(3)] + [
  f"2026-03-29T{hour:02d}:00:00+03:00" for hour in range(4, 24)
]


def refusal(exc_info: pytest.ExceptionInfo[ValidationFailed]) -> object:
  return exc_info.value.details


# resolve_period: the table, row by row


@pytest.mark.parametrize(
  ("period", "first", "last"),
  [
    pytest.param("today", date(2026, 11, 15), date(2026, 11, 15), id="today"),
    pytest.param("yesterday", date(2026, 11, 14), date(2026, 11, 14), id="yesterday"),
    pytest.param("7d", date(2026, 11, 9), date(2026, 11, 15), id="7d"),
    pytest.param("30d", date(2026, 10, 17), date(2026, 11, 15), id="30d"),
    pytest.param("month", date(2026, 11, 1), date(2026, 11, 30), id="month"),
    pytest.param("12mo", date(2025, 12, 1), date(2026, 11, 30), id="12mo"),
  ],
)
def test_each_period_resolves_to_its_local_dates(period: Period, first: date, last: date) -> None:
  assert resolve_period(period, TODAY) == DateRange(first, last)


@pytest.mark.parametrize(
  ("period", "today", "first", "last"),
  [
    pytest.param("month", date(2026, 10, 15), date(2026, 10, 1), date(2026, 10, 31), id="31_days"),
    pytest.param(
      "month", date(2026, 12, 31), date(2026, 12, 1), date(2026, 12, 31), id="last_day_of_month"
    ),
    pytest.param("month", date(2026, 1, 1), date(2026, 1, 1), date(2026, 1, 31), id="january"),
    pytest.param(
      "month", date(2028, 2, 10), date(2028, 2, 1), date(2028, 2, 29), id="leap_february"
    ),
    pytest.param(
      "month", date(2026, 2, 10), date(2026, 2, 1), date(2026, 2, 28), id="common_february"
    ),
    pytest.param("12mo", date(2026, 1, 10), date(2025, 2, 1), date(2026, 1, 31), id="12mo_january"),
    pytest.param(
      "12mo", date(2028, 2, 10), date(2027, 3, 1), date(2028, 2, 29), id="12mo_leap_february"
    ),
    pytest.param(
      "12mo", date(2026, 12, 5), date(2026, 1, 1), date(2026, 12, 31), id="12mo_december"
    ),
    pytest.param(
      "yesterday", date(2026, 1, 1), date(2025, 12, 31), date(2025, 12, 31), id="new_year"
    ),
    pytest.param(
      "yesterday", date(2028, 3, 1), date(2028, 2, 29), date(2028, 2, 29), id="after_leap_day"
    ),
    pytest.param("7d", date(2026, 1, 3), date(2025, 12, 28), date(2026, 1, 3), id="7d_new_year"),
  ],
)
def test_periods_at_month_and_year_edges(
  period: Period, today: date, first: date, last: date
) -> None:
  assert resolve_period(period, today) == DateRange(first, last)


def test_custom_is_from_to_to_inclusive() -> None:
  dates = resolve_period("custom", TODAY, date_from=date(2026, 11, 1), date_to=date(2026, 11, 10))
  assert dates == DateRange(date(2026, 11, 1), date(2026, 11, 10))


def test_custom_may_be_one_day() -> None:
  day = date(2026, 6, 1)
  assert resolve_period("custom", TODAY, date_from=day, date_to=day) == DateRange(day, day)


@pytest.mark.parametrize(
  ("date_from", "date_to"),
  [
    pytest.param(date(2025, 11, 16), date(2026, 11, 16), id="366_days"),
    pytest.param(date(2028, 1, 1), date(2028, 12, 31), id="a_leap_year"),
  ],
)
def test_custom_allows_366_days(date_from: date, date_to: date) -> None:
  assert (date_to - date_from).days + 1 == 366
  dates = resolve_period("custom", TODAY, date_from=date_from, date_to=date_to)
  assert dates == DateRange(date_from, date_to)


def test_custom_refuses_367_days_as_range_too_long() -> None:
  date_from, date_to = date(2025, 11, 15), date(2026, 11, 16)
  assert (date_to - date_from).days + 1 == 367
  with pytest.raises(ValidationFailed) as exc_info:
    resolve_period("custom", TODAY, date_from=date_from, date_to=date_to)
  assert refusal(exc_info) == {"reason": "range_too_long"}


@pytest.mark.parametrize(
  ("date_from", "date_to"),
  [
    pytest.param(None, None, id="neither"),
    pytest.param(date(2026, 11, 1), None, id="only_from"),
    pytest.param(None, date(2026, 11, 10), id="only_to"),
  ],
)
def test_custom_without_both_dates_is_dates_required(
  date_from: date | None, date_to: date | None
) -> None:
  with pytest.raises(ValidationFailed) as exc_info:
    resolve_period("custom", TODAY, date_from=date_from, date_to=date_to)
  assert refusal(exc_info) == {"reason": "dates_required"}


@pytest.mark.parametrize("period", ["today", "yesterday", "7d", "30d", "month", "12mo"])
@pytest.mark.parametrize(
  ("date_from", "date_to"),
  [
    pytest.param(date(2026, 11, 1), date(2026, 11, 10), id="both"),
    pytest.param(date(2026, 11, 1), None, id="only_from"),
    pytest.param(None, date(2026, 11, 10), id="only_to"),
  ],
)
def test_dates_with_another_period_are_dates_without_custom(
  period: Period, date_from: date | None, date_to: date | None
) -> None:
  with pytest.raises(ValidationFailed) as exc_info:
    resolve_period(period, TODAY, date_from=date_from, date_to=date_to)
  assert refusal(exc_info) == {"reason": "dates_without_custom"}


def test_custom_from_after_to_is_from_after_to() -> None:
  with pytest.raises(ValidationFailed) as exc_info:
    resolve_period("custom", TODAY, date_from=date(2026, 11, 10), date_to=date(2026, 11, 9))
  assert refusal(exc_info) == {"reason": "from_after_to"}


# utc_bounds: local midnight to the next local midnight, in UTC


@pytest.mark.parametrize(
  ("dates", "timezone", "start", "end"),
  [
    pytest.param(
      DateRange(date(2026, 11, 1), date(2026, 11, 1)),
      KYIV,
      datetime(2026, 10, 31, 22, tzinfo=UTC),
      datetime(2026, 11, 1, 22, tzinfo=UTC),
      id="kyiv_winter_day",
    ),
    pytest.param(
      DateRange(date(2026, 3, 29), date(2026, 3, 29)),
      KYIV,
      datetime(2026, 3, 28, 22, tzinfo=UTC),
      datetime(2026, 3, 29, 21, tzinfo=UTC),
      id="kyiv_spring_forward",
    ),
    pytest.param(
      DateRange(date(2026, 10, 25), date(2026, 10, 25)),
      KYIV,
      datetime(2026, 10, 24, 21, tzinfo=UTC),
      datetime(2026, 10, 25, 22, tzinfo=UTC),
      id="kyiv_fall_back",
    ),
    pytest.param(
      DateRange(date(2026, 7, 1), date(2026, 7, 3)),
      KYIV,
      datetime(2026, 6, 30, 21, tzinfo=UTC),
      datetime(2026, 7, 3, 21, tzinfo=UTC),
      id="kyiv_summer_days",
    ),
    pytest.param(
      DateRange(date(2026, 11, 1), date(2026, 11, 7)),
      "UTC",
      datetime(2026, 11, 1, tzinfo=UTC),
      datetime(2026, 11, 8, tzinfo=UTC),
      id="utc_week",
    ),
  ],
)
def test_utc_bounds_run_from_local_midnight_to_the_next(
  dates: DateRange, timezone: str, start: datetime, end: datetime
) -> None:
  bounds = utc_bounds(dates, timezone)

  assert bounds == (start, end)
  assert [bound.utcoffset() for bound in bounds] == [timedelta(0), timedelta(0)]


def test_kyivs_spring_forward_day_has_23_hours() -> None:
  start, end = utc_bounds(DateRange(date(2026, 3, 29), date(2026, 3, 29)), KYIV)
  assert end - start == timedelta(hours=23)


def test_kyivs_fall_back_day_has_25_hours() -> None:
  start, end = utc_bounds(DateRange(date(2026, 10, 25), date(2026, 10, 25)), KYIV)
  assert end - start == timedelta(hours=25)


# choose_interval


@pytest.mark.parametrize(
  ("dates", "expected"),
  [
    pytest.param(DateRange(date(2026, 11, 15), date(2026, 11, 15)), "hour", id="one_day"),
    pytest.param(DateRange(date(2026, 11, 14), date(2026, 11, 15)), "hour", id="two_days"),
    pytest.param(DateRange(date(2026, 11, 13), date(2026, 11, 15)), "day", id="three_days"),
    pytest.param(DateRange(date(2025, 12, 1), date(2026, 11, 30)), "day", id="a_year"),
  ],
)
def test_the_default_interval_is_hour_up_to_two_days_and_day_beyond(
  dates: DateRange, expected: Interval
) -> None:
  assert choose_interval(dates, None) == expected


@pytest.mark.parametrize(
  ("dates", "interval"),
  [
    pytest.param(DateRange(date(2026, 11, 15), date(2026, 11, 15)), "day", id="day_on_one_day"),
    pytest.param(DateRange(date(2026, 11, 14), date(2026, 11, 15)), "hour", id="hour_on_two_days"),
    pytest.param(DateRange(date(2026, 11, 1), date(2026, 11, 30)), "day", id="day_on_a_month"),
  ],
)
def test_an_interval_asked_for_is_kept(dates: DateRange, interval: Interval) -> None:
  assert choose_interval(dates, interval) == interval


def test_hour_over_more_than_two_days_is_interval_too_fine() -> None:
  with pytest.raises(ValidationFailed) as exc_info:
    choose_interval(DateRange(date(2026, 11, 13), date(2026, 11, 15)), "hour")
  assert refusal(exc_info) == {"reason": "interval_too_fine"}


# buckets


def test_day_buckets_are_the_local_dates_oldest_first() -> None:
  dates = DateRange(date(2026, 10, 30), date(2026, 11, 2))
  assert buckets(dates, KYIV, "day") == ["2026-10-30", "2026-10-31", "2026-11-01", "2026-11-02"]


def test_day_buckets_cross_a_year_and_a_leap_day() -> None:
  assert buckets(DateRange(date(2027, 12, 31), date(2028, 1, 1)), "UTC", "day") == [
    "2027-12-31",
    "2028-01-01",
  ]
  assert buckets(DateRange(date(2028, 2, 28), date(2028, 3, 1)), "UTC", "day") == [
    "2028-02-28",
    "2028-02-29",
    "2028-03-01",
  ]


def test_a_normal_kyiv_day_has_24_hour_buckets_with_its_offset() -> None:
  labels = buckets(DateRange(date(2026, 11, 1), date(2026, 11, 1)), KYIV, "hour")
  assert labels == [f"2026-11-01T{hour:02d}:00:00+02:00" for hour in range(24)]


def test_kyivs_spring_forward_day_has_23_hour_buckets() -> None:
  labels = buckets(DateRange(date(2026, 3, 29), date(2026, 3, 29)), KYIV, "hour")

  assert len(labels) == 23
  assert labels == SPRING_FORWARD_HOURS
  # 03:00 never happens: the clocks jump from 03:00 EET to 04:00 EEST
  assert labels[2:4] == ["2026-03-29T02:00:00+02:00", "2026-03-29T04:00:00+03:00"]


def test_kyivs_fall_back_day_has_25_hour_buckets_with_03_00_twice() -> None:
  labels = buckets(DateRange(date(2026, 10, 25), date(2026, 10, 25)), KYIV, "hour")

  assert len(labels) == 25
  assert labels == FALL_BACK_HOURS
  # 03:00 happens twice, once in summer time and once in winter time
  assert labels[3:5] == ["2026-10-25T03:00:00+03:00", "2026-10-25T03:00:00+02:00"]
  assert len(set(labels)) == 25


def test_hour_buckets_over_two_days_run_on_across_midnight() -> None:
  labels = buckets(DateRange(date(2026, 10, 24), date(2026, 10, 25)), KYIV, "hour")

  assert labels == [
    *(f"2026-10-24T{hour:02d}:00:00+03:00" for hour in range(24)),
    *FALL_BACK_HOURS,
  ]
  # Oldest first: each label is a later instant than the one before
  instants = [datetime.fromisoformat(label) for label in labels]
  assert all(later - earlier == timedelta(hours=1) for earlier, later in pairwise(instants))


def test_utc_hour_buckets_carry_a_zero_offset() -> None:
  labels = buckets(DateRange(date(2026, 11, 1), date(2026, 11, 1)), "UTC", "hour")
  assert labels == [f"2026-11-01T{hour:02d}:00:00+00:00" for hour in range(24)]


# T38: the previous period, for the comparison. Dates are written out by hand.


@pytest.mark.parametrize(
  ("period", "first", "last"),
  [
    pytest.param("today", date(2026, 11, 14), date(2026, 11, 14), id="today_against_yesterday"),
    pytest.param("yesterday", date(2026, 11, 13), date(2026, 11, 13), id="yesterday"),
    pytest.param("7d", date(2026, 11, 2), date(2026, 11, 8), id="7d"),
    pytest.param("30d", date(2026, 9, 17), date(2026, 10, 16), id="30d"),
    # The month is 15 days old: its first 15 days are compared with the 15 days before them
    pytest.param("month", date(2026, 10, 17), date(2026, 10, 31), id="month_mid_way"),
    # 12mo is 350 days old (Dec 1 2025 to Nov 15 2026)
    pytest.param("12mo", date(2024, 12, 16), date(2025, 11, 30), id="12mo_to_date"),
  ],
)
def test_previous_range_of_each_period_is_the_same_days_just_before_it(
  period: Period, first: date, last: date
) -> None:
  dates = resolve_period(period, TODAY)

  assert periods.previous_range(dates, TODAY) == DateRange(first, last)


def test_previous_range_of_a_month_on_dec_23_is_nov_8_to_30() -> None:
  today = date(2026, 12, 23)
  dates = resolve_period("month", today)

  assert periods.previous_range(dates, today) == DateRange(date(2026, 11, 8), date(2026, 11, 30))


@pytest.mark.parametrize(
  ("today", "first", "last"),
  [
    pytest.param(date(2026, 11, 20), date(2026, 10, 12), date(2026, 10, 31), id="the_20th"),
    pytest.param(date(2026, 11, 25), date(2026, 10, 7), date(2026, 10, 31), id="the_25th"),
  ],
)
def test_previous_range_of_a_month_grows_with_the_days_gone(
  today: date, first: date, last: date
) -> None:
  dates = resolve_period("month", today)

  assert periods.previous_range(dates, today) == DateRange(first, last)


def test_previous_range_of_a_past_custom_range_is_as_long_and_just_before_it() -> None:
  dates = DateRange(date(2026, 11, 1), date(2026, 11, 3))

  assert periods.previous_range(dates, TODAY) == DateRange(date(2026, 10, 29), date(2026, 10, 31))


def test_previous_range_of_a_past_range_ignores_today() -> None:
  # A whole past 12 months is compared with the whole 12 months before it
  dates = resolve_period("12mo", date(2026, 11, 15))
  later = date(2027, 3, 1)

  assert periods.previous_range(dates, later) == DateRange(date(2024, 12, 1), date(2025, 11, 30))


def test_previous_range_crosses_a_leap_day() -> None:
  dates = DateRange(date(2028, 3, 1), date(2028, 3, 3))

  assert periods.previous_range(dates, date(2028, 6, 1)) == DateRange(
    date(2028, 2, 27), date(2028, 2, 29)
  )


def test_previous_range_may_start_on_the_first_day_of_1970() -> None:
  dates = DateRange(date(1970, 1, 4), date(1970, 1, 6))
  one_day = DateRange(date(1970, 1, 2), date(1970, 1, 2))

  assert periods.previous_range(dates, TODAY) == DateRange(date(1970, 1, 1), date(1970, 1, 3))
  assert periods.previous_range(one_day, TODAY) == DateRange(date(1970, 1, 1), date(1970, 1, 1))


@pytest.mark.parametrize(
  "dates",
  [
    pytest.param(DateRange(date(1970, 1, 1), date(1970, 1, 7)), id="starts_on_the_first_day"),
    pytest.param(DateRange(date(1970, 1, 3), date(1970, 1, 5)), id="would_start_in_1969"),
    pytest.param(DateRange(date(1970, 1, 1), date(1970, 1, 1)), id="the_first_day_alone"),
  ],
)
def test_previous_range_is_none_when_it_would_start_before_1970(dates: DateRange) -> None:
  assert periods.previous_range(dates, TODAY) is None


@pytest.mark.parametrize(
  ("dates", "until"),
  [
    pytest.param(
      DateRange(date(2026, 11, 1), date(2026, 11, 30)),
      DateRange(date(2026, 11, 1), date(2026, 11, 15)),
      id="a_month_to_today",
    ),
    pytest.param(
      DateRange(date(2025, 12, 1), date(2026, 11, 30)),
      DateRange(date(2025, 12, 1), date(2026, 11, 15)),
      id="12mo_to_today",
    ),
    pytest.param(
      DateRange(date(2026, 11, 9), date(2026, 11, 15)),
      DateRange(date(2026, 11, 9), date(2026, 11, 15)),
      id="a_range_ending_today",
    ),
    pytest.param(
      DateRange(date(2026, 11, 1), date(2026, 11, 3)),
      DateRange(date(2026, 11, 1), date(2026, 11, 3)),
      id="a_past_range",
    ),
  ],
)
def test_previous_period_compares_a_range_only_up_to_today(
  dates: DateRange, until: DateRange
) -> None:
  assert periods.compared_until(dates, TODAY) == until
