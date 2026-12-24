"""Periods in a site's timezone: local dates in, UTC bounds and bucket labels out. Pure."""

import calendar
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from typing import Literal
from zoneinfo import ZoneInfo

from mieru.core.errors import ValidationFailed

Period = Literal["today", "yesterday", "7d", "30d", "month", "12mo", "custom"]
Interval = Literal["hour", "day"]
Compare = Literal["previous_period"]

# The first day ClickHouse's DateTime holds: no previous period starts before it
EPOCH = date(1970, 1, 1)
# A custom range: one year at most, a leap year's included
MAX_DAYS = 366
# Hourly buckets for a range of up to two days: at most 50 points on the chart
HOURLY_MAX_DAYS = 2
HOUR = timedelta(hours=1)


@dataclass(frozen=True)
class DateRange:
  """Local dates of a site, both ends included."""

  first: date
  last: date

  @property
  def days(self) -> int:
    return (self.last - self.first).days + 1


def invalid(reason: str) -> ValidationFailed:
  """The 422 for a stats query the API refuses; details.reason says why."""
  return ValidationFailed("Invalid stats query", details={"reason": reason})


def resolve_period(
  period: Period, today: date, *, date_from: date | None = None, date_to: date | None = None
) -> DateRange:
  """The dates a period covers, counted from the site's local today."""
  if period == "custom":
    return custom_range(date_from, date_to)
  if date_from is not None or date_to is not None:
    raise invalid("dates_without_custom")
  month_start = today.replace(day=1)
  ranges: dict[Period, DateRange] = {
    "today": DateRange(today, today),
    "yesterday": DateRange(today - timedelta(days=1), today - timedelta(days=1)),
    "7d": DateRange(today - timedelta(days=6), today),
    "30d": DateRange(today - timedelta(days=29), today),
    "month": DateRange(month_start, month_end(today)),
    "12mo": DateRange(months_before(month_start, 11), month_end(today)),
  }
  return ranges[period]


def custom_range(date_from: date | None, date_to: date | None) -> DateRange:
  if date_from is None or date_to is None:
    raise invalid("dates_required")
  if date_from > date_to:
    raise invalid("from_after_to")
  dates = DateRange(date_from, date_to)
  if dates.days > MAX_DAYS:
    raise invalid("range_too_long")
  return dates


def month_end(day: date) -> date:
  """The last day of the day's month."""
  return day.replace(day=calendar.monthrange(day.year, day.month)[1])


def months_before(month_start: date, months: int) -> date:
  """The first day of the month that many months earlier."""
  # Months counted from year 0, so the year carries over by itself
  year, month = divmod(month_start.year * 12 + month_start.month - 1 - months, 12)
  return date(year, month + 1, 1)


def utc_bounds(dates: DateRange, timezone: str) -> tuple[datetime, datetime]:
  """The range as UTC instants: from its first local midnight to the one after its last day."""
  zone = ZoneInfo(timezone)
  start = datetime.combine(dates.first, time(), zone)
  end = datetime.combine(dates.last + timedelta(days=1), time(), zone)
  return start.astimezone(UTC), end.astimezone(UTC)


def compared_until(dates: DateRange, today: date) -> DateRange:
  """The part of the range a comparison measures: the days up to today, the future left out."""
  return DateRange(dates.first, min(dates.last, today))


def previous_range(dates: DateRange, today: date) -> DateRange | None:
  """As many days as compared_until holds, just before the range.

  None when they would start before 1970, or when the range starts after today and so has
  no day to compare yet.
  """
  compared = compared_until(dates, today)
  if compared.days < 1:
    return None
  first = compared.first - timedelta(days=compared.days)
  if first < EPOCH:
    return None
  return DateRange(first, compared.first - timedelta(days=1))


def previous_bounds(
  dates: DateRange, timezone: str, now: datetime
) -> tuple[datetime, datetime] | None:
  """The previous range as UTC instants, for the aggregate.

  When the range runs through today, its last day stops at the time of day it is now, so a
  running day is measured against the same hours of the day before, not a whole day.
  """
  zone = ZoneInfo(timezone)
  local_now = now.astimezone(zone)
  previous = previous_range(dates, local_now.date())
  if previous is None:
    return None
  start, end = utc_bounds(previous, timezone)
  if dates.last >= local_now.date():
    end = datetime.combine(previous.last, local_now.time(), zone).astimezone(UTC)
  return start, end


def choose_interval(dates: DateRange, interval: Interval | None) -> Interval:
  """The interval asked for, or by hour for two days or less and by day beyond."""
  if interval is None:
    return "hour" if dates.days <= HOURLY_MAX_DAYS else "day"
  if interval == "hour" and dates.days > HOURLY_MAX_DAYS:
    raise invalid("interval_too_fine")
  return interval


def buckets(dates: DateRange, timezone: str, interval: Interval) -> list[str]:
  """Every bucket of the range, oldest first, as the timeseries labels them."""
  if interval == "day":
    return [day_label(dates.first + timedelta(days=n)) for n in range(dates.days)]
  return [hour_label(int(moment.timestamp()), timezone) for moment in hours(dates, timezone)]


def hours(dates: DateRange, timezone: str) -> Iterator[datetime]:
  """The start of each local hour of the range, as a UTC instant.

  Steps of one hour in UTC, which has no clock changes: a local day of 23 or 25 hours
  gives 23 or 25 of them.
  """
  moment, end = utc_bounds(dates, timezone)
  while moment < end:
    yield moment
    moment += HOUR


def day_label(day: date) -> str:
  """A day bucket: 2026-11-01."""
  return day.isoformat()


def hour_label(epoch_s: int, timezone: str) -> str:
  """An hour bucket: its local start with the offset, 2026-10-25T03:00:00+03:00.

  The offset keeps the two 03:00 hours of a night when the clocks go back apart.
  """
  return datetime.fromtimestamp(epoch_s, ZoneInfo(timezone)).isoformat()
