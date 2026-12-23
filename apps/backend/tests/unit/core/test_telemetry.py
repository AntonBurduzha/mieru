import json
import os
import socket
import subprocess
import sys
from pathlib import Path

import pytest
from opentelemetry import trace
from opentelemetry.sdk.metrics.export import InMemoryMetricReader
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from opentelemetry.trace import SpanKind, StatusCode
from tests.conftest import TelemetryProbe
from tests.unit.conftest import SETTINGS_ENV_VARS

from mieru.core.config import Settings
from mieru.core.telemetry import error_span, setup_telemetry

# A fresh interpreter for each setup: the test process's providers are installed already
SETTINGS = """
import sys

from mieru.core.config import Settings

def settings(**overrides):
  values = {
    "env": "test",
    "database_url": "postgresql+asyncpg://mieru:unused@localhost:5432/mieru",
    "redis_url": "redis://localhost:6379/0",
    "clickhouse_url": "http://mieru:unused@localhost:8123/mieru",
  }
  return Settings.model_validate(values | overrides)
"""

# Records each OTLP exporter built and the URL it posts to; the exporters are a third party
EXPORTERS_SCRIPT = (
  SETTINGS
  + """
import json
import os

from opentelemetry.exporter.otlp.proto.http.metric_exporter import OTLPMetricExporter
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter

built = []

def record(cls):
  original = cls.__init__

  def init(self, *args, **kwargs):
    built.append([cls.__name__, kwargs.get("endpoint", args[0] if args else None)])
    original(self, *args, **kwargs)

  cls.__init__ = init

record(OTLPSpanExporter)
record(OTLPMetricExporter)

from mieru.core.telemetry import setup_telemetry

setup_telemetry(settings(otel_exporter_otlp_endpoint=sys.argv[1] or None), service="ingest")
print(json.dumps(built), flush=True)
if built:
  os._exit(0)  # skip the export at exit: nothing listens on the endpoint
"""
)

RESOURCE_SCRIPT = (
  SETTINGS
  + """
import json

from opentelemetry import trace
from opentelemetry.sdk.metrics.export import InMemoryMetricReader
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from mieru.core.telemetry import setup_telemetry

exporter = InMemorySpanExporter()
telemetry = setup_telemetry(
  settings(env="prod", git_sha="abc1234", otel_traces_sampler_ratio=1.0),
  service="writer",
  span_exporter=exporter,
  metric_reader=InMemoryMetricReader(),
)
with trace.get_tracer("probe").start_as_current_span("probe"):
  pass
telemetry.flush()
print(json.dumps([dict(span.resource.attributes) for span in exporter.get_finished_spans()]))
"""
)


def run(
  script: str, *args: str, cwd: Path, env: dict[str, str] | None = None
) -> subprocess.CompletedProcess[str]:
  """Runs a script in a new Python, with no setting or OTEL_* variable but those given."""
  clean = {
    k: v for k, v in os.environ.items() if k not in SETTINGS_ENV_VARS and not k.startswith("OTEL_")
  }
  return subprocess.run(  # noqa: S603 (fixed interpreter and script, no shell)
    [sys.executable, "-c", script, *args],
    cwd=cwd,
    env=clean | (env or {}),
    capture_output=True,
    text=True,
    timeout=60,
    check=False,
  )


def test_no_endpoint_no_exporter(tmp_path: Path) -> None:
  result = run(EXPORTERS_SCRIPT, "", cwd=tmp_path)

  assert result.returncode == 0, result.stderr
  assert json.loads(result.stdout) == []
  # nothing is logged about the missing endpoint, at setup or at exit
  assert result.stderr == ""


def test_endpoint_builds_exporters_on_signal_paths(tmp_path: Path) -> None:
  # the base URL as the settings hold it, with pydantic's trailing slash
  result = run(EXPORTERS_SCRIPT, "http://127.0.0.1:1", cwd=tmp_path)

  assert result.returncode == 0, result.stderr
  assert sorted(map(tuple, json.loads(result.stdout))) == [
    ("OTLPMetricExporter", "http://127.0.0.1:1/v1/metrics"),
    ("OTLPSpanExporter", "http://127.0.0.1:1/v1/traces"),
  ]


def test_setup_twice_returns_the_first(telemetry: TelemetryProbe) -> None:
  # the session fixture made the process's first call
  ignored = InMemorySpanExporter()
  settings = Settings(
    env="test",
    database_url="postgresql+asyncpg://mieru:unused@localhost:5432/mieru",
    redis_url="redis://localhost:6379/0",
    clickhouse_url="http://mieru:unused@localhost:8123/mieru",
    otel_exporter_otlp_endpoint=None,
  )

  again = setup_telemetry(
    settings, service="worker", span_exporter=ignored, metric_reader=InMemoryMetricReader()
  )
  with trace.get_tracer("probe").start_as_current_span("after_second_setup"):
    pass

  assert again is telemetry.telemetry
  assert [span.name for span in telemetry.spans()] == ["after_second_setup"]
  assert ignored.get_finished_spans() == ()


def test_resource_names_the_service(tmp_path: Path) -> None:
  # Resource(...) reads no OTEL_* variable, so these never reach the spans
  intruder = {
    "OTEL_SERVICE_NAME": "intruder",
    "OTEL_RESOURCE_ATTRIBUTES": (
      "service.name=intruder,service.version=intruder,deployment.environment=intruder"
    ),
  }

  result = run(RESOURCE_SCRIPT, cwd=tmp_path, env=intruder)

  assert result.returncode == 0, result.stderr
  resources = json.loads(result.stdout)
  assert len(resources) == 1
  assert {
    key: resources[0].get(key)
    for key in ("service.name", "service.version", "deployment.environment")
  } == {"service.name": "writer", "service.version": "abc1234", "deployment.environment": "prod"}
  assert "intruder" not in result.stdout


def test_resource_names_the_instance(tmp_path: Path) -> None:
  # Two replicas of one service must not write the same series
  result = run(RESOURCE_SCRIPT, cwd=tmp_path)

  assert result.returncode == 0, result.stderr
  assert json.loads(result.stdout)[0]["service.instance.id"] == socket.gethostname()


# error_span (T33): the span of a unit of work that may fail, marked ERROR with no details
ENTRY_VALUE = "a-value-from-an-entry"


def test_error_span_marks_the_span_error_without_exception_details(
  telemetry: TelemetryProbe,
) -> None:
  with pytest.raises(ValueError, match=ENTRY_VALUE), error_span("probe.batch"):
    raise ValueError(ENTRY_VALUE)

  [span] = telemetry.spans()
  assert span.name == "probe.batch"
  assert span.status.status_code is StatusCode.ERROR
  # No description and no exception event: an error's message can hold a visitor's values
  assert span.status.description is None
  assert span.events == ()
  assert ENTRY_VALUE not in str(dict(span.attributes or {}))


def test_error_span_leaves_a_span_that_succeeds_unset(telemetry: TelemetryProbe) -> None:
  with error_span("probe.batch") as span:
    span.set_attribute("rows", 3)

  [finished] = telemetry.spans()
  assert finished.status.status_code is StatusCode.UNSET
  assert dict(finished.attributes or {}) == {"rows": 3}


def test_error_span_passes_its_options_to_the_span(telemetry: TelemetryProbe) -> None:
  with (
    pytest.raises(RuntimeError),
    error_span("GET", kind=SpanKind.SERVER, attributes={"http.request.method": "GET"}),
  ):
    raise RuntimeError(ENTRY_VALUE)

  [span] = telemetry.spans()
  assert span.kind is SpanKind.SERVER
  assert dict(span.attributes or {}) == {"http.request.method": "GET"}
  assert span.status.status_code is StatusCode.ERROR
  assert span.events == ()
