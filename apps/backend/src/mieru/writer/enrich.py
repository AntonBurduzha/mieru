from datetime import UTC, datetime, timedelta
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict

from mieru.ingest.stream import StreamEntry
from mieru.writer.sources import classify_source
from mieru.writer.useragent import parse_user_agent

EPOCH = datetime(1970, 1, 1, tzinfo=UTC)


class EventRow(BaseModel):
  """One row of the ClickHouse events table: the fields are its columns, in table order."""

  model_config = ConfigDict(frozen=True)

  site_id: int
  timestamp: datetime
  name: str
  visitor_id: int
  session_id: int
  session_start: datetime
  hostname: str
  pathname: str
  source: str
  referrer: str
  utm_source: str
  utm_medium: str
  utm_campaign: str
  country: str
  device: str
  browser: str
  os: str
  props: dict[str, str]


def to_row(entry: StreamEntry) -> EventRow:
  """The events row for one stream entry. The user agent and the org id stay behind."""
  # Whole milliseconds, added as an integer: no float rounding
  timestamp = EPOCH + timedelta(milliseconds=entry.ts)
  hostname, pathname = split_url(entry.u)
  # The event's own; assign_sessions replaces it with its session's first event's
  source = classify_source(entry.u, entry.r)
  agent = parse_user_agent(entry.ua)
  return EventRow(
    site_id=entry.site_id,
    timestamp=timestamp,
    name=entry.n,
    visitor_id=entry.vid,
    # Placeholders: assign_sessions gives the row its session's id and start
    session_id=0,
    session_start=timestamp,
    hostname=hostname,
    pathname=pathname,
    source=source.source,
    referrer=entry.r,
    utm_source=source.utm_source,
    utm_medium=source.utm_medium,
    utm_campaign=source.utm_campaign,
    # Looked up by ingest, the one process that sees the IP
    country=entry.cc,
    device=agent.device,
    browser=agent.browser,
    os=agent.os,
    props=entry.p,
  )


def split_url(url: str) -> tuple[str, str]:
  """The host (lowercase, no port, "www." kept) and the path (no query or fragment) of a URL."""
  # Not core.urls.host: the hostname column keeps "www."
  try:
    parsed = urlsplit(url)
  except ValueError:
    return "", "/"
  # hostname lowercases all but an IPv6 zone after "%"
  return (parsed.hostname or "").lower(), parsed.path or "/"
