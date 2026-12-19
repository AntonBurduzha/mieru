"""Ingest's telemetry (T29): one server span per request with no private value in it, the
request counter and duration by route, a drop counter by reason beside events_counted, and
the accepted counter's zero at startup.

Every app of the run shares the one in-memory provider of tests/conftest.py. Its metrics
are cumulative, so each test reads a value before the action and compares after it.
"""

import json
from collections import Counter
from collections.abc import Mapping
from datetime import UTC, datetime
from typing import get_args

import httpx
import pytest
import time_machine
from fastapi import FastAPI
from opentelemetry.sdk.metrics.export import HistogramDataPoint
from opentelemetry.sdk.trace import ReadableSpan
from opentelemetry.trace import SpanKind
from opentelemetry.util.types import AttributeValue
from pydantic import RedisDsn, Secret
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession
from tests.conftest import TelemetryProbe
from tests.factories import make_site
from tests.integration.conftest import serve
from tests.integration.ingest.conftest import Refresh

from mieru.core import clock, redis
from mieru.core.config import Settings
from mieru.core.telemetry import HISTOGRAM_BUCKETS
from mieru.ingest import routes
from mieru.ingest.app import create_app
from mieru.ingest.pipeline import DropReason
from mieru.ingest.refresh import refresh_once
from mieru.ingest.stream import STREAM

pytestmark = pytest.mark.integration

NOON = datetime(2026, 11, 14, 12, 0, tzinfo=UTC)
REQUESTS = "mieru.ingest.requests"
DURATION = "mieru.ingest.duration"
DROPPED = "mieru.ingest.dropped"
ACCEPTED = "mieru.ingest.accepted"
EVENT_ROUTE = "/api/event"

# Distinctive values, so a match anywhere in a span can only be a leak
PROBE_IP = "203.0.113.197"  # a documentation range, never a real visitor
PROBE_USER_AGENT = "Mozilla/5.0 (Macintosh; Intel Mac OS X 14_5) TelemetryProbe/7.7 Firefox/140.0"
PROBE_REFERRER = "https://referrer-probe.example/a-private-referrer-path"
PROBE_QUERY = "probe=query-secret-4242"
PROBE_PAGE_QUERY = "utm_source=page-query-secret-4343"

BROWSER = "Mozilla/5.0 (X11; Linux x86_64; rv:140.0) Gecko/20100101 Firefox/140.0"
CURL = "curl/8.7.1"
SPAM_REFERRER = "https://www.0-0.fr/"
# Port 1 has nothing listening: every call is refused at once
DEAD_REDIS_URL = "redis://127.0.0.1:1/0"

Attributes = dict[str, AttributeValue]


class SpyCounter:
  """Stands in for a counter and keeps every add, so a test sees the ones of one app."""

  def __init__(self) -> None:
    self.adds: list[tuple[float, Attributes]] = []

  def add(self, amount: float, attributes: Mapping[str, AttributeValue] | None = None) -> None:
    self.adds.append((amount, dict(attributes or {})))


def event(domain: str, **fields: object) -> bytes:
  return json.dumps({"n": "pageview", "d": domain, "u": f"https://{domain}/"} | fields).encode()


async def post(
  client: httpx.AsyncClient,
  body: bytes,
  *,
  user_agent: str = BROWSER,
  ip: str = PROBE_IP,
  path: str = EVENT_ROUTE,
) -> httpx.Response:
  # Content-Type as the tracker sends it; X-Real-IP as Caddy sets it
  headers = {"Content-Type": "text/plain", "User-Agent": user_agent, "X-Real-IP": ip}
  return await client.post(path, content=body, headers=headers)


def span_texts(span: ReadableSpan) -> list[str]:
  """Every string a span exports: its name, attribute keys and values, events and status."""
  texts = [span.name, span.status.description or ""]
  for key, value in (span.attributes or {}).items():
    texts += [key, str(value)]
  for span_event in span.events:
    texts.append(span_event.name)
    for key, value in (span_event.attributes or {}).items():
      texts += [key, str(value)]
  return texts


def metric_texts(telemetry: TelemetryProbe, *names: str) -> list[str]:
  """Every attribute key and value of the named metrics' points."""
  return [
    text
    for name in names
    for point in telemetry.points(name)
    for key, value in (point.attributes or {}).items()
    for text in (key, str(value))
  ]


# Criterion 3: no private value in a span


async def test_privacy_no_ip_user_agent_referrer_or_query_in_spans(
  telemetry: TelemetryProbe,
  client: httpx.AsyncClient,
  redis_db: Redis,
  db_session: AsyncSession,
  refresh: Refresh,
) -> None:
  await make_site(db_session, domain="privacy-span.example")
  await refresh()
  body = event(
    "privacy-span.example",
    u=f"https://privacy-span.example/pricing?{PROBE_PAGE_QUERY}",
    r=PROBE_REFERRER,
  )

  response = await post(
    client, body, user_agent=PROBE_USER_AGENT, path=f"{EVENT_ROUTE}?{PROBE_QUERY}"
  )

  # Kept, so the IP and the user agent were really read for the visitor id
  assert response.status_code == 202
  assert "x-mieru-dropped" not in response.headers
  spans = telemetry.spans()
  [request_span] = [span for span in spans if span.name == f"POST {EVENT_ROUTE}"]
  assert request_span.kind is SpanKind.SERVER
  assert dict(request_span.attributes or {}) == {
    "http.request.method": "POST",
    "http.route": EVENT_ROUTE,
    "http.response.status_code": 202,
  }
  private = (
    PROBE_IP,
    PROBE_USER_AGENT,
    "TelemetryProbe",
    PROBE_REFERRER,
    "referrer-probe.example",
    PROBE_QUERY,
    "query-secret-4242",
    PROBE_PAGE_QUERY,
    "page-query-secret-4343",
  )
  leaks = [
    (span.name, value)
    for span in spans
    for text in span_texts(span)
    for value in private
    if value in text
  ]
  assert leaks == []


# Criterion 4: requests by route and status, drops by reason


async def test_requests_and_duration_by_route(
  telemetry: TelemetryProbe,
  client: httpx.AsyncClient,
  redis_db: Redis,
  db_session: AsyncSession,
  refresh: Refresh,
) -> None:
  await make_site(db_session, domain="requests-metric.example")
  await refresh()
  kept: Attributes = {"http.route": EVENT_ROUTE, "http.response.status_code": 202}
  refused: Attributes = {"http.route": EVENT_ROUTE, "http.response.status_code": 400}
  health: Attributes = {"http.route": "/health", "http.response.status_code": 200}
  unmatched_path = "/no-such-route-probe-5151"
  before = {
    "kept": telemetry.total(REQUESTS, kept),
    "refused": telemetry.total(REQUESTS, refused),
    "health": telemetry.total(REQUESTS, health),
    "event_duration": telemetry.total(DURATION, {"http.route": EVENT_ROUTE}),
    "health_duration": telemetry.total(DURATION, {"http.route": "/health"}),
  }

  assert (await post(client, event("requests-metric.example"))).status_code == 202
  assert (await post(client, event("requests-metric.example"))).status_code == 202
  assert (await post(client, b"not json")).status_code == 400
  assert (await client.get("/health")).status_code == 200
  assert (await client.get(unmatched_path)).status_code == 404

  after = {
    "kept": telemetry.total(REQUESTS, kept),
    "refused": telemetry.total(REQUESTS, refused),
    "health": telemetry.total(REQUESTS, health),
    "event_duration": telemetry.total(DURATION, {"http.route": EVENT_ROUTE}),
    "health_duration": telemetry.total(DURATION, {"http.route": "/health"}),
  }
  assert {key: after[key] - before[key] for key in before} == {
    "kept": 2,
    "refused": 1,
    "health": 1,
    "event_duration": 3,
    "health_duration": 1,
  }
  # The histogram is by route only, on the ingest buckets
  event_durations = [
    point
    for point in telemetry.points(DURATION)
    if (point.attributes or {}).get("http.route") == EVENT_ROUTE
  ]
  assert event_durations
  for point in event_durations:
    assert isinstance(point, HistogramDataPoint)
    assert set(point.attributes or {}) == {"http.route"}
    assert tuple(point.explicit_bounds) == HISTOGRAM_BUCKETS[DURATION]
  # An unmatched path never becomes a label or a span name
  assert all(unmatched_path not in text for text in metric_texts(telemetry, REQUESTS, DURATION))
  assert all(unmatched_path not in text for span in telemetry.spans() for text in span_texts(span))


async def test_drops_counted_by_reason(
  telemetry: TelemetryProbe, settings: Settings, redis_db: Redis, db_session: AsyncSession
) -> None:
  reasons: tuple[DropReason, ...] = get_args(DropReason)
  limited = await make_site(db_session, domain="drops-metric.example")
  limited.rate_limit_per_min = 1
  blocked = await make_site(db_session, domain="drops-blocked.example")
  blocked.status = "blocked"
  over_quota = await make_site(db_session, domain="drops-quota.example")
  over_quota.status = "over_quota"
  await db_session.flush()
  # A small high-water mark for backpressure, no fallback queue for redis_unavailable
  app: FastAPI = create_app(
    settings.model_copy(update={"stream_high_water": 2, "ingest_fallback_queue": 0})
  )
  before_dropped = {reason: telemetry.total(DROPPED, {"reason": reason}) for reason in reasons}
  before_accepted = telemetry.total(ACCEPTED)

  async with serve(app) as client:
    with time_machine.travel(NOON, tick=False):
      state = app.state
      await refresh_once(db_session, state.sites, state.salts, today=clock.today())
      seen = [
        await post(client, event("unregistered-drops.example")),
        await post(client, event("drops-blocked.example")),
        await post(client, event("drops-quota.example")),
        await post(client, event("drops-metric.example"), user_agent=CURL),
        await post(client, event("drops-metric.example", r=SPAM_REFERRER)),
        # The first is kept, the second is over the site's limit of 1 a minute
        await post(client, event("drops-metric.example")),
        await post(client, event("drops-metric.example")),
      ]
      dead_url = Secret(RedisDsn(DEAD_REDIS_URL))
      dead = redis.connect(settings.model_copy(update={"redis_url": dead_url}))
      working, state.delivery.redis = state.delivery.redis, dead
      try:
        seen.append(await post(client, event("drops-metric.example")))
      finally:
        state.delivery.redis = working
        await dead.aclose()
      for filler in range(3):
        await redis_db.xadd(STREAM, {"filler": str(filler)})
      await state.delivery.check_stream()
      seen.append(await post(client, event("drops-metric.example")))
      state.salts.replace({})
      seen.append(await post(client, event("drops-metric.example")))
    counted = state.counters.take()

  # Each scenario really gave its reason, so the counts below are about telemetry only
  assert [response.headers.get("x-mieru-dropped") for response in seen] == [
    "unknown_site",
    "blocked",
    "over_quota",
    "bot",
    "spam_referrer",
    None,
    "rate_limited",
    "redis_unavailable",
    "backpressure",
    "no_salt",
  ]
  dropped = {
    reason: telemetry.total(DROPPED, {"reason": reason}) - before_dropped[reason]
    for reason in reasons
  }
  assert dropped == dict.fromkeys(reasons, 1)
  assert telemetry.total(ACCEPTED) - before_accepted == 1
  # The reason is the counter's only label
  assert all(set(point.attributes or {}) == {"reason"} for point in telemetry.points(DROPPED))
  # events_counted's counters are unchanged beside the new metric
  assert counted == (1, Counter(dict.fromkeys(reasons, 1)))


async def test_accepted_starts_at_zero(
  monkeypatch: pytest.MonkeyPatch, settings: Settings, redis_db: Redis
) -> None:
  # The shared reader already holds earlier tests' accepts, so a spy shows this app's adds
  spy = SpyCounter()
  monkeypatch.setattr(routes, "accepted_counter", spy)

  async with serve(create_app(settings)):
    started = list(spy.adds)

  # A zero before any event: with nothing accepted, the drops alert divides by a 0 rate
  # (+Inf, firing) instead of by a missing series (no data, OK)
  assert started == [(0, {})]
