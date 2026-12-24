from datetime import date

from pydantic import BaseModel, Field

from mieru.stats.metrics import Metric
from mieru.stats.periods import Period

# The dates ClickHouse's DateTime can hold (1970 to early 2106). Outside them a date is
# FastAPI's own 422; at year 1 or 9999 the period arithmetic would overflow into a 500
FIRST_DATE = date(1970, 1, 1)
LAST_DATE = date(2105, 12, 31)


class StatsRange(BaseModel):
  """The query parameters of every ranged stats route."""

  period: Period = "30d"
  # from is a Python keyword, so the field has another name and from as its alias
  date_from: date | None = Field(None, alias="from", ge=FIRST_DATE, le=LAST_DATE)
  date_to: date | None = Field(None, alias="to", ge=FIRST_DATE, le=LAST_DATE)
  metrics: str | None = None
  filters: str | None = None


class MetricValue(BaseModel):
  value: int
  # Since the previous period: percent for counts, points for bounce_rate, seconds for
  # visit_duration. null unless compare is asked, or when there is nothing to compare with
  change: int | None = None


class AggregateOut(BaseModel):
  results: dict[Metric, MetricValue]


class MetricFields(BaseModel):
  visitors: int | None = None
  visits: int | None = None
  pageviews: int | None = None
  events: int | None = None
  bounce_rate: int | None = None
  visit_duration: int | None = None


class BucketField(BaseModel):
  date: str


class PropertyFields(BaseModel):
  source: str | None = None
  utm_source: str | None = None
  utm_medium: str | None = None
  utm_campaign: str | None = None
  page: str | None = None
  entry_page: str | None = None
  exit_page: str | None = None
  country: str | None = None
  device: str | None = None
  browser: str | None = None
  os: str | None = None


# Fields come from the last base first, so the metrics stay after the date or the property
class TimeseriesPoint(MetricFields, BucketField):
  """One bucket. Only the metrics asked for are set; the route leaves out the rest."""


class TimeseriesOut(BaseModel):
  results: list[TimeseriesPoint]
  # Only with compare: the previous period's buckets, paired with results by index
  comparison: list[TimeseriesPoint] | None = None


class BreakdownRow(MetricFields, PropertyFields):
  """One value of the property broken down by, and the metrics asked for.

  Only those are set; the route leaves out the rest.
  """


class BreakdownOut(BaseModel):
  results: list[BreakdownRow]
  # Set only when more rows follow this page
  next_page: int | None = None


class RealtimeOut(BaseModel):
  # Unique visitors with an event in the last 5 minutes
  visitors: int
