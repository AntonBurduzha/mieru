import socket
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass

import structlog
from fastapi.telemetry import TelemetryConfig
from opentelemetry import metrics, trace
from opentelemetry.exporter.otlp.proto.http.metric_exporter import OTLPMetricExporter
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.metrics import Counter, Histogram, NoOpMeterProvider
from opentelemetry.sdk.metrics import MeterProvider
from opentelemetry.sdk.metrics.export import MetricReader, PeriodicExportingMetricReader
from opentelemetry.sdk.metrics.view import ExplicitBucketHistogramAggregation, View
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor, SpanExporter
from opentelemetry.sdk.trace.sampling import ParentBased, TraceIdRatioBased
from opentelemetry.trace import Span, SpanKind, Status, StatusCode
from opentelemetry.util.types import Attributes, AttributeValue
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from mieru.core.config import Settings

METRIC_EXPORT_INTERVAL_MS = 60_000

# FastAPI's own OpenTelemetry turns on once a provider is installed, and its spans carry
# url.path, url.query and server.address. The apps make their own spans and metrics instead
FASTAPI_TELEMETRY_OFF: TelemetryConfig = {
  "tracing": False,
  "metrics": False,
  "logs": False,
  "operation_spans": False,
  "auto_configure": False,
}

# Explicit buckets keep each histogram's series countable
HISTOGRAM_BUCKETS: dict[str, tuple[float, ...]] = {
  "mieru.ingest.duration": (0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2.5),
  "mieru.stats.query.duration": (0.05, 0.1, 0.25, 0.5, 1, 2.5, 5, 15),
  "mieru.writer.insert.duration": (0.01, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5),
  "mieru.writer.batch_size": (1, 10, 50, 100, 500, 1000, 5000),
}


@dataclass(frozen=True)
class Telemetry:
  """The process's installed tracer and meter providers."""

  tracer_provider: TracerProvider
  meter_provider: MeterProvider

  def flush(self) -> None:
    """Export what is queued now. Shutdown is the SDK's atexit hook, so tests can reuse these."""
    self.tracer_provider.force_flush()
    self.meter_provider.force_flush()


_installed: Telemetry | None = None


def setup_telemetry(
  settings: Settings,
  *,
  service: str,
  span_exporter: SpanExporter | None = None,
  metric_reader: MetricReader | None = None,
) -> Telemetry:
  """Install the global providers once per process; a later call returns the installed ones.

  With no endpoint and nothing injected, spans still get ids (the logs carry them) but
  nothing is exported. span_exporter and metric_reader are for tests.
  """
  # The global providers can be set only once per process
  global _installed
  if _installed is not None:
    return _installed

  # Resource(...), not Resource.create(): no OTEL_* variable can rename the service.
  # The instance tells the two ingest replicas' counters apart; Compose names each host
  resource = Resource(
    {
      "service.name": service,
      "service.instance.id": socket.gethostname(),
      "service.version": settings.git_sha,
      "deployment.environment": settings.env,
    }
  )
  base = settings.otlp_base
  # The SDK's own metrics about its exporters stay out of the app's series
  quiet = NoOpMeterProvider()

  tracer_provider = TracerProvider(
    resource=resource,
    sampler=ParentBased(TraceIdRatioBased(settings.otel_traces_sampler_ratio)),
  )
  if span_exporter is None and base is not None:
    # Always given an endpoint: without one, the exporter would read OTEL_EXPORTER_OTLP_*
    span_exporter = OTLPSpanExporter(endpoint=f"{base}/v1/traces", meter_provider=quiet)
  if span_exporter is not None:
    tracer_provider.add_span_processor(BatchSpanProcessor(span_exporter, meter_provider=quiet))

  if metric_reader is None and base is not None:
    metric_reader = PeriodicExportingMetricReader(
      OTLPMetricExporter(endpoint=f"{base}/v1/metrics", meter_provider=quiet),
      export_interval_millis=METRIC_EXPORT_INTERVAL_MS,
    )
  meter_provider = MeterProvider(
    metric_readers=[metric_reader] if metric_reader is not None else [],
    resource=resource,
    views=[
      View(instrument_name=name, aggregation=ExplicitBucketHistogramAggregation(list(bounds)))
      for name, bounds in HISTOGRAM_BUCKETS.items()
    ],
  )

  trace.set_tracer_provider(tracer_provider)
  metrics.set_meter_provider(meter_provider)
  _installed = Telemetry(tracer_provider=tracer_provider, meter_provider=meter_provider)
  return _installed


_tracer = trace.get_tracer(__name__)


@contextmanager
def error_span(
  name: str,
  *,
  tracer: trace.Tracer | None = None,
  kind: SpanKind = SpanKind.INTERNAL,
  attributes: Attributes = None,
) -> Iterator[Span]:
  """The current span of work that may fail: ERROR when it raises, the error re-raised.
  Given the caller's tracer, the span keeps the caller's module as its scope."""
  # No exception event and no description: an error's message can hold a visitor's values
  with (tracer or _tracer).start_as_current_span(
    name,
    kind=kind,
    attributes=attributes,
    record_exception=False,
    set_status_on_exception=False,
  ) as span:
    try:
      yield span
    except Exception:
      span.set_status(Status(StatusCode.ERROR))
      raise


def start_at_zero(counter: Counter, *attribute_sets: Attributes) -> None:
  """Export the counter from startup, once per attribute set: its first increase is then one
  that an alert's increase() or rate() sees, never a series that appears out of nothing."""
  for attributes in attribute_sets or (None,):
    counter.add(0, attributes)


class TelemetryMiddleware:
  """One server span per HTTP request, named by its method and route template.

  The span holds only the method, the template and the status: never the raw path, the
  query, a header or the client's address. Given instruments, it counts requests by route
  and status and times them by route. An unmatched path gets no route at all.
  """

  def __init__(
    self, app: ASGIApp, *, requests: Counter | None = None, duration: Histogram | None = None
  ) -> None:
    self.app = app
    self.requests = requests
    self.duration = duration

  async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
    if scope["type"] != "http":
      await self.app(scope, receive, send)
      return

    method: str = scope["method"]
    # stays 500 if the app raises before sending a response
    status = 500
    started = time.perf_counter()

    async def send_with_status(message: Message) -> None:
      nonlocal status
      if message["type"] == "http.response.start":
        status = message["status"]
      await send(message)

    # No exception event: its message and stack trace can hold a request's values. Not
    # error_span: the status comes from the response's, set below
    with _tracer.start_as_current_span(
      method,
      kind=SpanKind.SERVER,
      attributes={"http.request.method": method},
      record_exception=False,
      set_status_on_exception=False,
    ) as span:
      try:
        await self.app(scope, receive, send_with_status)
      except Exception:
        # Starlette logs an unhandled error outside every middleware, after this span has
        # closed: the log context carries its ids there, as it carries the request_id
        context = span.get_span_context()
        if context.is_valid:
          structlog.contextvars.bind_contextvars(
            trace_id=trace.format_trace_id(context.trace_id),
            span_id=trace.format_span_id(context.span_id),
          )
        raise
      finally:
        elapsed = time.perf_counter() - started
        # The router sets the matched route on the scope while the app runs
        route: str | None = getattr(scope.get("route"), "path", None)
        labels: dict[str, AttributeValue] = {} if route is None else {"http.route": route}
        if route is not None:
          span.update_name(f"{method} {route}")
        span.set_attributes(labels | {"http.response.status_code": status})
        if status >= 500:
          span.set_status(Status(StatusCode.ERROR))
        if self.requests is not None:
          self.requests.add(1, labels | {"http.response.status_code": status})
        if self.duration is not None:
          self.duration.record(elapsed, labels)
