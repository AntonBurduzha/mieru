"""The filters of a stats query: property==value pairs from a fixed list. Pure."""

from dataclasses import dataclass
from typing import Final

from mieru.stats.periods import invalid

# What a dashboard row can filter by: page is a path, entry_page and exit_page a visit's first
# and last page view, the rest are session properties
FILTER_PROPERTIES: Final = (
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
)
# A URL is at most 2,000 characters at ingest, so no stored path or referrer is longer
MAX_VALUE = 2000


@dataclass(frozen=True)
class Filter:
  """One property==value pair. Only parse_filters makes them from user input."""

  property: str
  value: str


def parse_filters(raw: str | None) -> list[Filter]:
  """The filters of source==Google;country==DE; none given means none."""
  filters: list[Filter] = []
  for part in (raw or "").split(";"):
    if not part:
      continue
    # partition splits at the first == only: page==/a==b is the path /a==b
    name, separator, value = part.partition("==")
    if not separator or not name:
      raise invalid("malformed_filter")
    if name not in FILTER_PROPERTIES:
      raise invalid("unknown_filter")
    if any(existing.property == name for existing in filters):
      raise invalid("duplicate_filter")
    if len(value) > MAX_VALUE:
      raise invalid("filter_too_long")
    filters.append(Filter(name, value))
  return filters
