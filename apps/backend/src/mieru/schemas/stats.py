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
