"""Breakdowns: what each property can be broken down by, and what orders its rows. Pure.

Each property is broken down over the table that holds it, so a row's numbers are the
aggregate's with that row's filter added (D6: a click on a row shows the same numbers on
the cards). Metrics that would need a join between the tables aren't offered.
"""

from collections.abc import Mapping
from typing import Final, Literal, get_args

from mieru.stats.metrics import METRICS, Metric, parse_metrics
from mieru.stats.periods import invalid

BreakdownProperty = Literal[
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

BREAKDOWN_PROPERTIES: Final[tuple[BreakdownProperty, ...]] = get_args(BreakdownProperty)

# Columns of both tables, copied onto every event of a visit
SESSION_PROPERTIES: Final = frozenset[BreakdownProperty](
  {"source", "utm_source", "utm_medium", "utm_campaign", "country", "device", "browser", "os"}
)
# Only in sessions, as the merged first and last page view of a visit
VISIT_PAGES: Final = frozenset[BreakdownProperty]({"entry_page", "exit_page"})

_ALL: Final = frozenset[Metric](METRICS)
_PAGE: Final = frozenset[Metric]({"visitors", "pageviews", "events"})
_VISIT: Final = frozenset[Metric]({"visits", "bounce_rate", "visit_duration"})

BREAKDOWN_METRICS: Final[Mapping[BreakdownProperty, frozenset[Metric]]] = {
  by: _PAGE if by == "page" else _VISIT if by in VISIT_PAGES else _ALL
  for by in BREAKDOWN_PROPERTIES
}


def order_metric(by: BreakdownProperty) -> Metric:
  """The metric that orders the rows, most first; also the default when none is asked."""
  return "visits" if by in VISIT_PAGES else "visitors"


def parse_breakdown_metrics(raw: str | None, by: BreakdownProperty) -> list[Metric]:
  """The metrics of a comma list that this property supports; none given means its order metric."""
  metrics = parse_metrics(raw, default=(order_metric(by),))
  if any(metric not in BREAKDOWN_METRICS[by] for metric in metrics):
    raise invalid("unsupported_metric")
  return metrics
