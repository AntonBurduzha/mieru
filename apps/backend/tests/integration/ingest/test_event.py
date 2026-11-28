import json
from datetime import UTC, datetime
from pathlib import Path

import httpx
import pytest
import time_machine
from fastapi import FastAPI
from pydantic import RedisDsn, Secret
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession
from structlog.testing import capture_logs
from tests.factories import make_site
from tests.integration.conftest import serve
from tests.integration.ingest.conftest import Refresh, stream_fields

from mieru.core import clock, redis
from mieru.core.config import Settings
from mieru.ingest.app import create_app
from mieru.ingest.pipeline import MAX_BODY_BYTES
from mieru.ingest.refresh import refresh_once
from mieru.ingest.stream import StreamEntry

pytestmark = pytest.mark.integration

NOON = datetime(2026, 11, 14, 12, 0, tzinfo=UTC)
PRIVACY_IP = "203.0.113.77"  # a documentation range, never a real visitor


def event(domain: str, **fields: object) -> bytes:
  return json.dumps({"n": "pageview", "d": domain, "u": f"https://{domain}/"} | fields).encode()


async def post(
  client: httpx.AsyncClient, body: bytes, ip: str = PRIVACY_IP, **headers: str
) -> httpx.Response:
  # Content-Type as the tracker sends it: text/plain needs no CORS preflight
  base = {"Content-Type": "text/plain", "User-Agent": "MieruTest/1.0", "X-Real-IP": ip}
  return await client.post("/api/event", content=body, headers=base | headers)


async def entries(redis_db: Redis) -> list[StreamEntry]:
  return [StreamEntry.from_fields(fields) for fields in await stream_fields(redis_db)]


async def test_accepted_event_is_appended_to_the_stream(
  client: httpx.AsyncClient, redis_db: Redis, db_session: AsyncSession, refresh: Refresh
) -> None:
  site = await make_site(db_session, domain="accepted.example")
  with time_machine.travel(NOON, tick=False):
    await refresh()
    body = event("accepted.example", n="signup", r="https://news.example/", p={"plan": "pro"})
    response = await post(client, body)

  assert response.status_code == 202
  assert "x-mieru-dropped" not in response.headers
  [entry] = await entries(redis_db)
  assert (entry.v, entry.site_id, entry.org_id) == (1, site.id, site.organization_id)
  assert entry.ts == 1_794_657_600_000  # NOON in milliseconds
  assert (entry.n, entry.u, entry.r, entry.p) == (
    "signup",
    "https://accepted.example/",
    "https://news.example/",
    {"plan": "pro"},
  )
  assert (entry.ua, entry.cc) == ("MieruTest/1.0", "ZZ")


@pytest.mark.parametrize(
  "body",
  [
    b"not json",
    event("x.example", u="ftp://x.example/"),
    b'{"n": "pageview"}',
    # Valid JSON with an ignored key: only the size cap refuses it
    event("x.example", pad="x" * MAX_BODY_BYTES),
  ],
  ids=["not_json", "ftp_url", "missing_fields", "over_8_kb"],
)
async def test_invalid_body_is_400_and_nothing_is_stored(
  client: httpx.AsyncClient, redis_db: Redis, body: bytes
) -> None:
  response = await post(client, body)
  assert response.status_code == 400
  assert response.json()["error"] == {
    "code": "invalid_event",
    "message": "Malformed event",
    "details": None,
  }
  assert await stream_fields(redis_db) == []


async def test_unknown_site_gets_202_and_nothing_is_stored(
  client: httpx.AsyncClient, redis_db: Redis
) -> None:
  response = await post(client, event("unregistered.example"))
  assert response.status_code == 202
  assert response.headers["x-mieru-dropped"] == "unknown_site"
  assert response.content == b""
  assert await stream_fields(redis_db) == []


async def test_unknown_site_check_matches_www_and_capitals(
  client: httpx.AsyncClient, redis_db: Redis, db_session: AsyncSession, refresh: Refresh
) -> None:
  await make_site(db_session, domain="spelled.example")
  await refresh()
  response = await post(client, event("WWW.Spelled.EXAMPLE"))
  assert "x-mieru-dropped" not in response.headers
  assert len(await entries(redis_db)) == 1


async def test_ip_from_x_real_ip_decides_the_visitor_and_forwarded_headers_do_not(
  client: httpx.AsyncClient, redis_db: Redis, db_session: AsyncSession, refresh: Refresh
) -> None:
  await make_site(db_session, domain="ip.example")
  await refresh()
  body = event("ip.example")
  await post(client, body)
  await post(client, body, **{"X-Forwarded-For": "198.51.100.1", "Forwarded": "for=198.51.100.1"})
  await post(client, body, ip="198.51.100.2")

  first, forwarded, other_ip = await entries(redis_db)
  assert forwarded.vid == first.vid
  assert other_ip.vid != first.vid


async def test_ip_never_reaches_the_stream(
  client: httpx.AsyncClient, redis_db: Redis, db_session: AsyncSession, refresh: Refresh
) -> None:
  await make_site(db_session, domain="private.example")
  await refresh()
  await post(client, event("private.example", p={"note": "hello"}))

  [fields] = await stream_fields(redis_db)
  assert all(PRIVACY_IP not in f"{key}={value}" for key, value in fields.items())


async def test_redis_unavailable_still_answers_202(
  client: httpx.AsyncClient,
  ingest_app: FastAPI,
  settings: Settings,
  redis_db: Redis,
  db_session: AsyncSession,
  refresh: Refresh,
) -> None:
  await make_site(db_session, domain="redis-down.example")
  await refresh()
  delivery = ingest_app.state.delivery
  # Port 1 has nothing listening: the connection is refused at once
  down = settings.model_copy(update={"redis_url": Secret(RedisDsn("redis://127.0.0.1:1/0"))})
  working, delivery.redis = delivery.redis, redis.connect(down)
  try:
    with capture_logs() as logs:
      response = await post(client, event("redis-down.example"))
    # Checked before Redis comes back, so the background drain can't have run yet
    held = list(delivery.queue.oldest(10))
    stored = await stream_fields(redis_db)
  finally:
    dead, delivery.redis = delivery.redis, working
    await dead.aclose()
  # Held, not dropped: the answer is the same as for a kept event
  assert response.status_code == 202
  assert "x-mieru-dropped" not in response.headers
  assert [entry.u for entry in held] == ["https://redis-down.example/"]
  assert stored == []
  [outage] = [log for log in logs if log["event"] == "redis_unavailable"]
  assert outage["error_type"] == "ConnectionError"


# The country, from the test country file (tests/integration/conftest.py: geoip_db)

NL_IP = "198.51.100.7"  # in 198.51.100.0/24, which the test file maps to NL
DE_IP = "2001:db8::1"  # in 2001:db8::/32, which it maps to DE
CURL = "curl/8.7.1"


async def load_caches(app: FastAPI, db_session: AsyncSession) -> None:
  """What the refresh fixture does, for an app the test built with its own settings"""
  await refresh_once(db_session, app.state.sites, app.state.salts, today=clock.today())


@pytest.mark.parametrize(("ip", "country"), [(NL_IP, "NL"), (DE_IP, "DE")], ids=["ipv4", "ipv6"])
async def test_country_of_an_event_comes_from_its_ip(
  client: httpx.AsyncClient,
  redis_db: Redis,
  db_session: AsyncSession,
  refresh: Refresh,
  ip: str,
  country: str,
) -> None:
  site = await make_site(db_session)
  await refresh()
  response = await post(client, event(site.domain), ip=ip)

  assert response.status_code == 202
  assert "x-mieru-dropped" not in response.headers
  [entry] = await entries(redis_db)
  assert entry.cc == country


@pytest.mark.parametrize(
  ("registered", "user_agent", "reason"),
  [(True, CURL, "bot"), (False, "MieruTest/1.0", "unknown_site")],
  ids=["bot", "unknown_site"],
)
async def test_country_ip_does_not_keep_a_bot_or_an_unknown_site(
  client: httpx.AsyncClient,
  redis_db: Redis,
  db_session: AsyncSession,
  refresh: Refresh,
  registered: bool,
  user_agent: str,
  reason: str,
) -> None:
  domain = (await make_site(db_session)).domain if registered else "unregistered.example"
  await refresh()
  response = await post(client, event(domain), ip=NL_IP, **{"User-Agent": user_agent})

  assert response.status_code == 202
  assert response.headers["x-mieru-dropped"] == reason
  assert await stream_fields(redis_db) == []


async def test_country_file_build_date_is_logged_at_startup(
  settings: Settings, redis_db: Redis
) -> None:
  # Built outside capture_logs: create_app configures logging, which would end the capture
  app = create_app(settings)
  with capture_logs() as logs:
    async with serve(app):
      pass
  [startup] = [log for log in logs if log["event"] == "startup_complete"]
  # The day the geoip_db fixture wrote the file, as time-machine held it
  assert startup.get("geoip") == "2026-11-02"
  assert [log for log in logs if log["event"] == "geoip_unavailable"] == []


@pytest.mark.parametrize(
  ("content", "error_type"),
  [(None, "FileNotFoundError"), (b"not a database\n" * 100, "InvalidDatabaseError")],
  ids=["missing", "not_a_database"],
)
async def test_country_file_unavailable_is_logged_and_events_get_zz(
  settings: Settings,
  redis_db: Redis,
  db_session: AsyncSession,
  tmp_path: Path,
  content: bytes | None,
  error_type: str,
) -> None:
  path = tmp_path / "country.mmdb"
  if content is not None:
    path.write_bytes(content)
  app = create_app(settings.model_copy(update={"geoip_db_path": path}))
  site = await make_site(db_session)
  with capture_logs() as logs:
    async with serve(app) as client:
      await load_caches(app, db_session)
      response = await post(client, event(site.domain), ip=NL_IP)

  # Events don't need the country: ingest starts and keeps them, with ZZ
  unavailable = [log for log in logs if log["event"] == "geoip_unavailable"]
  assert [(log["log_level"], str(log["path"]), log["error_type"]) for log in unavailable] == [
    ("warning", str(path), error_type)
  ]
  [startup] = [log for log in logs if log["event"] == "startup_complete"]
  assert "geoip" in startup
  assert startup["geoip"] is None
  assert response.status_code == 202
  assert "x-mieru-dropped" not in response.headers
  [entry] = await entries(redis_db)
  assert entry.cc == "ZZ"
