from pydantic import BaseModel

from mieru.stats.metrics import Metric


class MetricValue(BaseModel):
  value: int
  # null until the comparison with the previous period (after the MVP)
  change: float | None = None


class AggregateOut(BaseModel):
  results: dict[Metric, MetricValue]


class TimeseriesPoint(BaseModel):
  """One bucket. Only the metrics asked for are set; the route leaves out the rest."""

  date: str
  visitors: int | None = None
  visits: int | None = None
  pageviews: int | None = None
  events: int | None = None
  bounce_rate: int | None = None
  visit_duration: int | None = None


class TimeseriesOut(BaseModel):
  results: list[TimeseriesPoint]


class BreakdownRow(BaseModel):
  """One value of the property broken down by, and the metrics asked for.

  Only those are set; the route leaves out the rest.
  """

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
  visitors: int | None = None
  visits: int | None = None
  pageviews: int | None = None
  events: int | None = None
  bounce_rate: int | None = None
  visit_duration: int | None = None


class BreakdownOut(BaseModel):
  results: list[BreakdownRow]
  # Set only when more rows follow this page
  next_page: int | None = None


class RealtimeOut(BaseModel):
  # Unique visitors with an event in the last 5 minutes
  visitors: int
