from datetime import UTC, datetime

import httpx
import pytest
import time_machine
from pydantic import AnyHttpUrl, RedisDsn, Secret
from redis.asyncio import Redis

from mieru.api.app import create_app
from mieru.core.config import Settings

pytestmark = pytest.mark.integration

# The pipeline tests' frozen clock (T25), and the same instant in milliseconds
NOON = datetime(2026, 12, 15, 12, 0, tzinfo=UTC)
NOON_MS = 1_797_336_000_000


async def test_liveness(api_client: httpx.AsyncClient) -> None:
  response = await api_client.get("/health")
  assert response.status_code == 200
  assert response.json() == {"status": "ok"}


async def test_ready_when_all_dependencies_answer(api_client: httpx.AsyncClient) -> None:
  response = await api_client.get("/health/ready")
  assert response.status_code == 200
  assert response.json() == {"postgres": "ok", "redis": "ok", "clickhouse": "ok"}


async def test_not_ready_when_redis_is_down(settings: Settings) -> None:
  # Port 1 has nothing listening: same effect as a stopped Redis, without touching compose
  broken = settings.model_copy(update={"redis_url": Secret(RedisDsn("redis://localhost:1/15"))})
  app = create_app(broken)
  async with app.router.lifespan_context(app):
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
      response = await client.get("/health/ready")
  assert response.status_code == 503
  assert response.json() == {"postgres": "ok", "redis": "error", "clickhouse": "ok"}


async def test_starts_and_not_ready_when_clickhouse_is_down(settings: Settings) -> None:
  # Port 1 has nothing listening; the api must still start and report the outage
  down = Secret(AnyHttpUrl("http://mieru:mieru@localhost:1/mieru"))
  # The api reads through the reader's URL when it's set (T18), so both point at port 1
  broken = settings.model_copy(update={"clickhouse_url": down, "clickhouse_reader_url": down})
  app = create_app(broken)
  async with app.router.lifespan_context(app):
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
      response = await client.get("/health/ready")
  assert response.status_code == 503
  assert response.json() == {"postgres": "ok", "redis": "ok", "clickhouse": "error"}


async def test_version(api_client: httpx.AsyncClient, settings: Settings) -> None:
  response = await api_client.get("/api/v1/version")
  assert response.json() == {"version": settings.git_sha}


async def test_unknown_route_uses_error_shape(api_client: httpx.AsyncClient) -> None:
  response = await api_client.get("/api/v1/nope")
  assert response.status_code == 404
  assert response.json()["error"]["code"] == "not_found"
  assert "x-request-id" in response.headers


async def test_openapi_is_under_api_prefix(api_client: httpx.AsyncClient) -> None:
  response = await api_client.get("/api/v1/openapi.json")
  assert response.status_code == 200
  assert "/health/ready" in response.json()["paths"]


# /health/pipeline (T25): the stream's length and the age of its oldest entry, whose id's
# millisecond part is set with XADD events <ms>-0 and read against the frozen clock


async def add_entry(redis: Redis, ms: int) -> None:
  await redis.xadd("events", {"n": "pageview"}, id=f"{ms}-0")


async def test_pipeline_empty_stream_is_ok(api_client: httpx.AsyncClient, redis_db: Redis) -> None:
  with time_machine.travel(NOON, tick=False):
    response = await api_client.get("/health/pipeline")
  assert response.status_code == 200
  assert response.json() == {"status": "ok", "stream_length": 0, "oldest_age_s": 0}


async def test_pipeline_fresh_entry_is_ok_with_its_age(
  api_client: httpx.AsyncClient, redis_db: Redis
) -> None:
  await add_entry(redis_db, NOON_MS - 2_000)
  await add_entry(redis_db, NOON_MS - 1_000)
  with time_machine.travel(NOON, tick=False):
    response = await api_client.get("/health/pipeline")
  assert response.status_code == 200
  # The age is the oldest entry's, not the newest's
  assert response.json() == {"status": "ok", "stream_length": 2, "oldest_age_s": 2}


async def test_pipeline_entry_30_s_old_is_ok(
  api_client: httpx.AsyncClient, redis_db: Redis
) -> None:
  # The limit itself is still ok: behind starts past PIPELINE_MAX_AGE_S, not at it
  await add_entry(redis_db, NOON_MS - 30_000)
  with time_machine.travel(NOON, tick=False):
    response = await api_client.get("/health/pipeline")
  assert response.status_code == 200
  assert response.json() == {"status": "ok", "stream_length": 1, "oldest_age_s": 30}


async def test_pipeline_entry_31_s_old_is_behind(
  api_client: httpx.AsyncClient, redis_db: Redis
) -> None:
  await add_entry(redis_db, NOON_MS - 31_000)
  with time_machine.travel(NOON, tick=False):
    response = await api_client.get("/health/pipeline")
  assert response.status_code == 503
  assert response.json() == {"status": "behind", "stream_length": 1, "oldest_age_s": 31}


async def test_pipeline_behind_leaves_ready_ok(
  api_client: httpx.AsyncClient, redis_db: Redis
) -> None:
  # A writer that is behind must not fail a deploy, which waits on /health/ready
  await add_entry(redis_db, NOON_MS - 60_000)
  with time_machine.travel(NOON, tick=False):
    pipeline = await api_client.get("/health/pipeline")
    ready = await api_client.get("/health/ready")
  assert pipeline.status_code == 503
  assert pipeline.json()["status"] == "behind"
  assert ready.status_code == 200


async def test_pipeline_redis_down_is_error(settings: Settings) -> None:
  # Port 1 has nothing listening: same effect as a stopped Redis
  broken = settings.model_copy(update={"redis_url": Secret(RedisDsn("redis://localhost:1/15"))})
  app = create_app(broken)
  async with app.router.lifespan_context(app):
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
      response = await client.get("/health/pipeline")
  assert response.status_code == 503
  assert response.json() == {"status": "error", "stream_length": None, "oldest_age_s": None}


async def test_pipeline_is_in_the_openapi_schema(api_client: httpx.AsyncClient) -> None:
  response = await api_client.get("/api/v1/openapi.json")
  assert "/health/pipeline" in response.json()["paths"]
