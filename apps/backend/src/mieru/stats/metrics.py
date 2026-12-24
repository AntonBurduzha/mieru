"""The metrics the stats API knows, and how the ones built from counts are computed. Pure."""

from collections.abc import Sequence
from typing import Final, Literal, get_args

from mieru.stats.periods import invalid

Metric = Literal["visitors", "visits", "pageviews", "events", "bounce_rate", "visit_duration"]

METRICS: Final[tuple[Metric, ...]] = get_args(Metric)
# Counted over events, by each event's time
EVENT_METRICS: Final = frozenset[Metric]({"visitors", "pageviews", "events"})
# Counted over sessions, by each session's start
SESSION_METRICS: Final = frozenset[Metric]({"visits", "bounce_rate", "visit_duration"})
AGGREGATE_DEFAULT: Final[tuple[Metric, ...]] = (
  "visitors",
  "visits",
  "pageviews",
  "bounce_rate",
  "visit_duration",
)
TIMESERIES_DEFAULT: Final[tuple[Metric, ...]] = ("visitors",)
# Compared as a difference, in points or seconds; the other metrics as a percent
DIFFERENCE_METRICS: Final = frozenset[Metric]({"bounce_rate", "visit_duration"})

# A name from the query string to its Metric: a lookup instead of a cast
_BY_NAME: Final[dict[str, Metric]] = {metric: metric for metric in METRICS}


def parse_metrics(raw: str | None, *, default: Sequence[Metric]) -> list[Metric]:
  """The metrics of a comma list, in its order, each once; none given means the default."""
  names = [name.strip() for name in (raw or "").split(",") if name.strip()]
  if not names:
    return list(default)
  metrics: list[Metric] = []
  for name in names:
    metric = _BY_NAME.get(name)
    if metric is None:
      raise invalid("unknown_metric")
    if metric not in metrics:
      metrics.append(metric)
  return metrics


def bounce_rate(visits: int, bounces: int) -> int:
  """The share of visits with one page view, in whole percent; 0 without visits."""
  return round(100 * bounces / visits) if visits else 0


def visit_duration(visits: int, total_s: int) -> int:
  """The mean visit length in whole seconds; 0 without visits."""
  return round(total_s / visits) if visits else 0


def change(metric: Metric, current: int, previous: int, previous_visits: int) -> int | None:
  """How the metric moved since the previous period.

  A count in whole percent of the previous one, None when that was 0. Bounce rate in points
  and visit duration in seconds, None when the previous period had no visits.
  """
  if metric in DIFFERENCE_METRICS:
    return current - previous if previous_visits else None
  return round((current - previous) / previous * 100) if previous else None
