import asyncio

import structlog
from fastapi import APIRouter, Request, Response

from mieru.core import clickhouse, clock, health, redis
from mieru.db import session as db
from mieru.ingest import stream
from mieru.schemas.health import PipelineHealth

log = structlog.get_logger(__name__)

router = APIRouter(tags=["health"])


@router.get("/health")
async def liveness() -> dict[str, str]:
  """The process is up and serving"""
  return {"status": "ok"}


@router.get("/health/ready")
async def readiness(request: Request, response: Response) -> dict[str, health.Status]:
  """Postgres, Redis and ClickHouse all answer; 503 lists the ones that do not"""
  state = request.app.state
  results = await health.check(
    {
      "postgres": lambda: db.ping(state.engine),
      "redis": lambda: redis.ping(state.redis),
      "clickhouse": lambda: clickhouse.ping(state.clickhouse),
    }
  )
  if "error" in results.values():
    response.status_code = 503
  return results


@router.get("/health/pipeline", responses={503: {"model": PipelineHealth}})
async def pipeline(request: Request, response: Response) -> PipelineHealth:
  """The stream's length and its oldest entry's age; 503 when that age passes 30 s or Redis
  doesn't answer. Apart from /health/ready, so a writer that is behind never fails a deploy"""
  client = request.app.state.redis
  try:
    async with asyncio.timeout(health.PROBE_TIMEOUT_S):
      length = await stream.length(client)
      oldest = await stream.oldest_ms(client)
  except Exception as exc:
    log.warning("dependency_unavailable", dependency="redis", error_type=type(exc).__name__)
    response.status_code = 503
    return PipelineHealth(status="error", stream_length=None, oldest_age_s=None)
  age = 0 if oldest is None else health.pipeline_age_s(oldest, now=clock.now())
  if age > health.PIPELINE_MAX_AGE_S:
    response.status_code = 503
    return PipelineHealth(status="behind", stream_length=length, oldest_age_s=age)
  return PipelineHealth(status="ok", stream_length=length, oldest_age_s=age)


@router.get("/api/v1/version")
async def version(request: Request) -> dict[str, str]:
  """The git commit this process was built from"""
  return {"version": request.app.state.settings.git_sha}
