"""The api's telemetry (T29): the stats cache's hits and misses, the query duration by kind,
a server span per request named by its route template, the ids on an unhandled 500's line,
and the cache counter's zeros at startup.

Every app of the run shares the one in-memory provider of tests/conftest.py. Its metrics
are cumulative, so each test reads a value before the action and compares after it.
"""

import httpx
import pytest
import structlog
from opentelemetry.sdk.metrics.export import HistogramDataPoint
from opentelemetry.trace import SpanKind
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession
from structlog.testing import capture_logs
from tests.conftest import SpyCounter, TelemetryProbe
from tests.integration.api.conftest import (
  DEFAULT_IP,
  PASSWORD,
  REGISTER,
  Caller,
  auth_settings_for,
  build_auth_app,
  fresh_email,
  get_stats,
  site_of,
  stats_path,
)
from tests.integration.conftest import serve

from mieru.core.config import Settings
from mieru.core.logging import add_trace_context
from mieru.core.telemetry import HISTOGRAM_BUCKETS
from mieru.services import auth
from mieru.stats import cache

pytestmark = pytest.mark.integration

CACHE = "mieru.stats.cache"
QUERY_DURATION = "mieru.stats.query.duration"
STATS_QUERIES = [
  pytest.param("aggregate", {"period": "today", "metrics": "visitors"}, id="aggregate"),
  pytest.param("timeseries", {"period": "today", "interval": "day"}, id="timeseries"),
  pytest.param("breakdown", {"property": "source", "period": "today"}, id="breakdown"),
  pytest.param("realtime", {}, id="realtime"),
]
KINDS = ("aggregate", "timeseries", "breakdown", "realtime")


def readings(telemetry: TelemetryProbe) -> dict[str, float]:
  """The cache counts and every kind's query count, as of now."""
  values = {
    "hit": telemetry.total(CACHE, {"result": "hit"}),
    "miss": telemetry.total(CACHE, {"result": "miss"}),
  }
  for kind in KINDS:
    values[kind] = telemetry.total(QUERY_DURATION, {"kind": kind})
  return values


def change(before: dict[str, float], after: dict[str, float]) -> dict[str, float]:
  return {key: after[key] - before[key] for key in before}


@pytest.mark.parametrize(("endpoint", "params"), STATS_QUERIES)
async def test_cache_miss_then_hit_and_query_duration_by_kind(
  telemetry: TelemetryProbe,
  auth_client: httpx.AsyncClient,
  caller: Caller,
  db_session: AsyncSession,
  endpoint: str,
  params: dict[str, str],
) -> None:
  site = await site_of(db_session, caller)
  nothing = dict.fromkeys(["hit", "miss", *KINDS], 0.0)

  before = readings(telemetry)
  first = await get_stats(auth_client, caller, site.id, endpoint, params)
  after_first = readings(telemetry)
  repeat = await get_stats(auth_client, caller, site.id, endpoint, params)
  after_repeat = readings(telemetry)

  assert (first.status_code, repeat.status_code) == (200, 200), (first.text, repeat.text)
  # A miss runs the query once, under its kind
  assert change(before, after_first) == nothing | {"miss": 1, endpoint: 1}
  # The same request again is a hit, and no query runs
  assert change(after_first, after_repeat) == nothing | {"hit": 1}
  # The cache counter's only label is the result, and the histogram's only label the kind
  assert all(set(point.attributes or {}) == {"result"} for point in telemetry.points(CACHE))
  durations = telemetry.points(QUERY_DURATION)
  assert durations
  for point in durations:
    assert isinstance(point, HistogramDataPoint)
    assert set(point.attributes or {}) == {"kind"}
    assert tuple(point.explicit_bounds) == HISTOGRAM_BUCKETS[QUERY_DURATION]


async def test_api_span_uses_route_template(
  telemetry: TelemetryProbe,
  auth_client: httpx.AsyncClient,
  caller: Caller,
  db_session: AsyncSession,
) -> None:
  site = await site_of(db_session, caller)
  template = "/api/v1/sites/{site_id}/stats/aggregate"
  raw_path = stats_path(site.id, "aggregate")

  response = await get_stats(auth_client, caller, site.id, "aggregate", {"period": "today"})

  assert response.status_code == 200, response.text
  spans = telemetry.spans()
  [request_span] = [span for span in spans if span.name == f"GET {template}"]
  assert request_span.kind is SpanKind.SERVER
  assert dict(request_span.attributes or {}) == {
    "http.request.method": "GET",
    "http.route": template,
    "http.response.status_code": 200,
  }
  # The raw path holds the site's id: no span's name or attribute carries it
  exported = [
    text
    for span in spans
    for text in (span.name, *(str(value) for value in (span.attributes or {}).values()))
  ]
  assert [text for text in exported if raw_path in text] == []


async def test_unhandled_error_line_carries_the_request_span_ids(
  telemetry: TelemetryProbe,
  settings: Settings,
  db_session: AsyncSession,
  redis_db: Redis,
  monkeypatch: pytest.MonkeyPatch,
) -> None:
  # A bug in the service: the route calls auth.register through the module, so this is the one
  # it gets, and the request ends in an unhandled RuntimeError
  async def broken_register(*args: object, **kwargs: object) -> None:
    raise RuntimeError("a bug in register")

  monkeypatch.setattr(auth, "register", broken_register)
  app = build_auth_app(auth_settings_for(settings), db_session)
  transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)

  # The shared chain's context processors run before the capture, so a line shows the ids
  context_processors = [structlog.contextvars.merge_contextvars, add_trace_context]
  with capture_logs(processors=context_processors) as logs:
    async with (
      app.router.lifespan_context(app),
      httpx.AsyncClient(transport=transport, base_url="http://test") as client,
    ):
      response = await client.post(
        REGISTER,
        json={"email": fresh_email(), "password": PASSWORD},
        headers={"X-Real-IP": DEFAULT_IP},
      )

  assert response.status_code == 500, response.text
  [request_span] = [span for span in telemetry.spans() if span.name == f"POST {REGISTER}"]
  context = request_span.get_span_context()
  assert context is not None
  [line] = [entry for entry in logs if entry["event"] == "unhandled_error"]
  assert line.get("trace_id") == f"{context.trace_id:032x}"
  assert line.get("span_id") == f"{context.span_id:016x}"
  # The span stays free of the exception: no event carries its message or stack
  assert request_span.events == ()


async def test_cache_counter_starts_at_zero_for_hit_and_miss(
  monkeypatch: pytest.MonkeyPatch, settings: Settings, db_session: AsyncSession
) -> None:
  # The shared reader already holds earlier tests' hits, so a spy shows this app's adds
  spy = SpyCounter()
  monkeypatch.setattr(cache, "cache_counter", spy)
  app = build_auth_app(auth_settings_for(settings), db_session)

  async with serve(app):
    started = list(spy.adds)

  # Both results exist from the start, so the first hit and miss are increases the ratio sees
  assert sorted(started, key=str) == [(0, {"result": "hit"}), (0, {"result": "miss"})]
