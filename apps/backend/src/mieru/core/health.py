import asyncio
from collections.abc import Awaitable, Callable, Mapping
from datetime import datetime
from typing import Literal

import structlog
from fastapi import Request, Response

log = structlog.get_logger(__name__)

Probe = Callable[[], Awaitable[None]]
Status = Literal["ok", "error"]

PROBE_TIMEOUT_S = 2.0
# The pipeline is behind when the stream's oldest entry is older than this
PIPELINE_MAX_AGE_S = 30


async def _run(name: str, probe: Probe) -> Status:
  try:
    async with asyncio.timeout(PROBE_TIMEOUT_S):
      await probe()
  except Exception as exc:
    log.warning("dependency_unavailable", dependency=name, error_type=type(exc).__name__)
    return "error"
  return "ok"


async def check(probes: Mapping[str, Probe]) -> dict[str, Status]:
  """Run every probe at the same time and report ok/error per dependency."""
  results = await asyncio.gather(*(_run(name, probe) for name, probe in probes.items()))
  return dict(zip(probes, results, strict=True))


async def ready(response: Response, probes: Mapping[str, Probe]) -> dict[str, Status]:
  """The readiness answer: each dependency's ok/error, and 503 when any is an error."""
  results = await check(probes)
  if "error" in results.values():
    response.status_code = 503
  return results


# The endpoints api and ingest share; each app's router adds them at its own paths
async def liveness() -> dict[str, str]:
  """The process is up and serving"""
  return {"status": "ok"}


async def version(request: Request) -> dict[str, str]:
  """The git commit this process was built from"""
  return {"version": request.app.state.settings.git_sha}


def pipeline_age_s(oldest_ms: int, *, now: datetime) -> int:
  """Whole seconds from a stream id's millisecond part to now, never below 0."""
  now_ms = int(now.timestamp()) * 1000 + now.microsecond // 1000
  return max(0, (now_ms - oldest_ms) // 1000)
