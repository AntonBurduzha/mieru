import asyncio
from datetime import UTC, datetime

import pytest

from mieru.core import health


async def ok() -> None:
  return None


async def broken() -> None:
  raise ConnectionError("refused")


async def hangs() -> None:
  await asyncio.sleep(10)


async def test_reports_each_dependency() -> None:
  assert await health.check({"redis": ok, "postgres": broken}) == {
    "redis": "ok",
    "postgres": "error",
  }


async def test_slow_probe_times_out(monkeypatch: pytest.MonkeyPatch) -> None:
  monkeypatch.setattr(health, "PROBE_TIMEOUT_S", 0.05)
  assert await health.check({"clickhouse": hangs}) == {"clickhouse": "error"}


async def test_probes_run_concurrently(monkeypatch: pytest.MonkeyPatch) -> None:
  monkeypatch.setattr(health, "PROBE_TIMEOUT_S", 0.2)
  loop = asyncio.get_running_loop()
  started = loop.time()
  await health.check({"a": hangs, "b": hangs, "c": hangs})
  assert loop.time() - started < 0.5


# The pipeline's age (T25): clock.now() minus the millisecond part of the oldest entry's id
NOON = datetime(2026, 12, 15, 12, 0, tzinfo=UTC)
NOON_MS = 1_797_336_000_000  # NOON in milliseconds since the epoch


def test_pipeline_age_is_the_seconds_since_the_entry_id() -> None:
  assert health.pipeline_age_s(NOON_MS - 2_000, now=NOON) == 2
  assert health.pipeline_age_s(NOON_MS - 31_000, now=NOON) == 31


def test_pipeline_age_of_an_entry_added_now_is_zero() -> None:
  assert health.pipeline_age_s(NOON_MS, now=NOON) == 0


def test_pipeline_age_from_a_future_id_is_floored_at_zero() -> None:
  # An id ahead of the clock (Redis's clock and the api's disagree) is never a negative age
  assert health.pipeline_age_s(NOON_MS + 5_000, now=NOON) == 0


def test_pipeline_age_limit_is_30_seconds() -> None:
  assert health.PIPELINE_MAX_AGE_S == 30
