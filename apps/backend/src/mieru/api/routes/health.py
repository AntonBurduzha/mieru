import asyncio

import structlog
from fastapi import APIRouter, Request, Response

from mieru.core import clickhouse, clock, health, redis
from mieru.db import session as db
from mieru.ingest import stream
from mieru.schemas.health import PipelineHealth

log = structlog.get_logger(__name__)

router = APIRouter(tags=["health"])
# Registered in this order, the OpenAPI schema's order
router.add_api_route("/health", health.liveness, methods=["GET"])


@router.get("/health/ready")
async def readiness(request: Request, response: Response) -> dict[str, health.Status]:
  """Postgres, Redis and ClickHouse all answer; 503 lists the ones that do not"""
  state = request.app.state
  return await health.ready(
    response,
    {
      "postgres": lambda: db.ping(state.engine),
      "redis": lambda: redis.ping(state.redis),
      "clickhouse": lambda: clickhouse.ping(state.clickhouse),
    },
  )


@router.get("/health/pipeline", responses={503: {"model": PipelineHealth}})
async def pipeline(request: Request, response: Response) -> PipelineHealth:
  """The stream's length and its oldest entry's age; 503 when that age passes 30 s or Redis
  doesn't answer. Apart from /health/ready, so a writer that is behind never fails a deploy"""
  client = request.app.state.redis
  try:
    async with asyncio.timeout(health.PROBE_TIMEOUT_S):
      length, age = await stream.backlog(client, now=clock.now())
  except Exception as exc:
    log.warning("dependency_unavailable", dependency="redis", error_type=type(exc).__name__)
    response.status_code = 503
    return PipelineHealth(status="error", stream_length=None, oldest_age_s=None)
  if age > health.PIPELINE_MAX_AGE_S:
    response.status_code = 503
    return PipelineHealth(status="behind", stream_length=length, oldest_age_s=age)
  return PipelineHealth(status="ok", stream_length=length, oldest_age_s=age)


router.add_api_route("/api/v1/version", health.version, methods=["GET"])
