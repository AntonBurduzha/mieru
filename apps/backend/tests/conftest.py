"""Fixtures for every test: the process's one telemetry provider, in memory, and a spy counter."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass

import pytest
from opentelemetry.sdk.metrics.export import (
  HistogramDataPoint,
  InMemoryMetricReader,
  NumberDataPoint,
)
from opentelemetry.sdk.trace import ReadableSpan
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from opentelemetry.util.types import AttributeValue

from mieru.core.config import Settings
from mieru.core.telemetry import Telemetry, setup_telemetry

TELEMETRY_SERVICE = "tests"

DataPoint = NumberDataPoint | HistogramDataPoint


@dataclass(frozen=True)
class TelemetryProbe:
  """The installed Telemetry and the in-memory exporter and reader behind it.

  The reader is cumulative and shared by the run: read a value before the action and after it.
  """

  telemetry: Telemetry
  exporter: InMemorySpanExporter
  reader: InMemoryMetricReader

  def spans(self) -> list[ReadableSpan]:
    """Every span finished since the test started, after a flush."""
    self.telemetry.flush()
    return list(self.exporter.get_finished_spans())

  def points(self, name: str) -> list[DataPoint]:
    """The data points of one metric, across every scope that records it."""
    data = self.reader.get_metrics_data()
    if data is None:
      return []
    return [
      point
      for resource_metrics in data.resource_metrics
      for scope_metrics in resource_metrics.scope_metrics
      for metric in scope_metrics.metrics
      if metric.name == name
      for point in metric.data.data_points
      if isinstance(point, NumberDataPoint | HistogramDataPoint)
    ]

  def total(self, name: str, attributes: Mapping[str, AttributeValue] | None = None) -> float:
    """A counter's or gauge's value, or a histogram's count, over the points that carry
    every given attribute; 0 when nothing matched."""
    wanted = dict(attributes or {})
    matched: Sequence[DataPoint] = [
      point
      for point in self.points(name)
      if all((point.attributes or {}).get(key) == value for key, value in wanted.items())
    ]
    return sum(
      point.count if isinstance(point, HistogramDataPoint) else point.value for point in matched
    )


@pytest.fixture(scope="session", autouse=True)
def telemetry() -> TelemetryProbe:
  """Installs the global providers once per process, before any app is built.

  Every later setup_telemetry call (each app's, each entry point's) returns this one, so
  every span and metric of the run lands in memory, sampled at ratio 1.0.
  """
  settings = Settings(
    env="test",
    database_url="postgresql+asyncpg://mieru:unused@localhost:5432/mieru_test",
    redis_url="redis://localhost:6379/15",
    clickhouse_url="http://mieru:unused@localhost:8123/mieru_test",
    otel_exporter_otlp_endpoint=None,
    otel_traces_sampler_ratio=1.0,
  )
  exporter = InMemorySpanExporter()
  reader = InMemoryMetricReader()
  installed = setup_telemetry(
    settings, service=TELEMETRY_SERVICE, span_exporter=exporter, metric_reader=reader
  )
  return TelemetryProbe(telemetry=installed, exporter=exporter, reader=reader)


@pytest.fixture(autouse=True)
def clear_spans(telemetry: TelemetryProbe) -> None:
  """Each test sees only its own spans: flush what an earlier test left queued, then clear."""
  telemetry.telemetry.flush()
  telemetry.exporter.clear()


class SpyCounter:
  """Stands in for a counter and keeps every add, so a test sees the ones of one app."""

  def __init__(self) -> None:
    self.adds: list[tuple[float, dict[str, AttributeValue]]] = []

  def add(self, amount: float, attributes: Mapping[str, AttributeValue] | None = None) -> None:
    self.adds.append((amount, dict(attributes or {})))
