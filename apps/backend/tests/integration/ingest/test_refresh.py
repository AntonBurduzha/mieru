import asyncio
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager, suppress
from datetime import date

import pytest
from pydantic import PostgresDsn, RedisDsn, Secret
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession
from structlog.testing import capture_logs
from tests.factories import make_site
from tests.integration.conftest import eventually, serve

from mieru.core import redis
from mieru.core.config import Settings
from mieru.db.session import SessionFactory
from mieru.ingest.app import create_app
from mieru.ingest.refresh import refresh_forever, refresh_once
from mieru.ingest.salts import SaltCache
from mieru.ingest.site_cache import SiteCache

pytestmark = pytest.mark.integration

DAY = date(2031, 3, 10)

SITES_VERSION = "sites:version"
POLL_S = 0.05
# Far beyond any test: in these tests only a change of sites:version can cause a reload
NEVER_S = 3600.0
# Port 1 has nothing listening: every call is refused at once
DEAD_REDIS_URL = "redis://127.0.0.1:1/0"


async def test_refresh_loads_sites_and_salts(db_session: AsyncSession) -> None:
  site = await make_site(db_session, domain="cached.example")
  sites, salts = SiteCache(), SaltCache()
  await refresh_once(db_session, sites, salts, today=DAY)

  cached = sites.get("cached.example")
  assert cached is not None
  assert (cached.id, cached.org_id, cached.status) == (site.id, site.organization_id, "active")
  assert salts.get(DAY) is not None
  assert salts.get(date(2031, 3, 11)) is not None


async def test_refresh_again_keeps_the_salts_and_finds_new_sites(db_session: AsyncSession) -> None:
  sites, salts = SiteCache(), SaltCache()
  await refresh_once(db_session, sites, salts, today=DAY)
  salt = salts.get(DAY)
  await make_site(db_session, domain="later.example")
  assert sites.get("later.example") is None

  await refresh_once(db_session, sites, salts, today=DAY)
  assert sites.get("later.example") is not None
  assert salts.get(DAY) == salt


async def test_startup_fails_without_postgres(settings: Settings) -> None:
  # Port 1 has nothing listening: the connection is refused at once
  url = "postgresql+asyncpg://mieru:mieru@127.0.0.1:1/mieru"
  down = settings.model_copy(update={"database_url": Secret(PostgresDsn(url))})
  with pytest.raises(ConnectionRefusedError):
    async with serve(create_app(down)):
      pass


async def test_refresh_forever_survives_a_failed_refresh(db_session: AsyncSession) -> None:
  await make_site(db_session, domain="retried.example")
  sites, salts = SiteCache(), SaltCache()
  refreshed = asyncio.Event()
  calls = 0

  @asynccontextmanager
  async def flaky_sessions() -> AsyncIterator[AsyncSession]:
    """Postgres is down for the first refresh and back for the second"""
    nonlocal calls
    calls += 1
    if calls == 1:
      raise ConnectionRefusedError("postgres is down")
    if calls > 2:
      # Park the loop here, away from the session, until the test cancels it
      await asyncio.Event().wait()
    yield db_session
    refreshed.set()

  with capture_logs() as logs:
    task = asyncio.create_task(refresh_forever(flaky_sessions, sites, salts, interval_s=0))
    try:
      async with asyncio.timeout(5):
        await refreshed.wait()
    finally:
      task.cancel()
      with suppress(asyncio.CancelledError):
        await task

  assert sites.get("retried.example") is not None

  failures = [log for log in logs if log["event"] == "cache_refresh_failed"]
  assert failures[0]["error_type"] == "ConnectionRefusedError"


async def test_refresh_puts_each_rate_limit_per_min_in_the_cache(db_session: AsyncSession) -> None:
  limited = await make_site(db_session, domain="limited.example")
  limited.rate_limit_per_min = 3
  await make_site(db_session, domain="default-limit.example")
  await db_session.flush()
  sites, salts = SiteCache(), SaltCache()
  await refresh_once(db_session, sites, salts, today=DAY)

  cached = sites.get("limited.example")
  assert cached is not None
  assert cached.rate_limit_per_min == 3
  default = sites.get("default-limit.example")
  assert default is not None
  assert default.rate_limit_per_min == 6000


def the_tests_session(session: AsyncSession, *, reloads: int) -> SessionFactory:
  """Serves the test's session to the first `reloads` reloads.

  A later one parks the loop away from the session until the test cancels it, so a cancel
  never lands in the middle of a query.
  """
  served = 0

  @asynccontextmanager
  async def sessions() -> AsyncIterator[AsyncSession]:
    nonlocal served
    served += 1
    if served > reloads:
      await asyncio.Event().wait()
    yield session

  return sessions


def cached(sites: SiteCache, domain: str) -> Callable[[], Awaitable[bool]]:
  """A check for eventually(): is the domain in the cache yet?"""

  async def check() -> bool:
    return sites.get(domain) is not None

  return check


async def stop(task: asyncio.Task[None]) -> None:
  task.cancel()
  with suppress(asyncio.CancelledError):
    await task


async def test_refresh_forever_loads_a_new_site_within_a_few_polls_after_sites_version_changes(
  db_session: AsyncSession, redis_db: Redis
) -> None:
  await make_site(db_session, domain="first-load.example")
  await db_session.commit()
  await redis_db.set(SITES_VERSION, 1)
  sites, salts = SiteCache(), SaltCache()
  task = asyncio.create_task(
    refresh_forever(
      the_tests_session(db_session, reloads=2),
      sites,
      salts,
      interval_s=NEVER_S,
      redis=redis_db,
      poll_s=POLL_S,
    )
  )
  try:
    # No value seen yet, so the first poll that finds the key reloads
    await eventually(cached(sites, "first-load.example"), timeout_s=5)
    # The loop is between polls and holds no session: add a site, then announce it
    await make_site(db_session, domain="announced.example")
    await db_session.commit()
    assert sites.get("announced.example") is None

    await redis_db.incr(SITES_VERSION)

    await eventually(cached(sites, "announced.example"), timeout_s=POLL_S * 20)
  finally:
    await stop(task)


async def test_refresh_forever_does_not_reload_before_interval_s_without_a_change(
  db_session: AsyncSession, redis_db: Redis
) -> None:
  await make_site(db_session, domain="first-load.example")
  await db_session.commit()
  await redis_db.set(SITES_VERSION, 7)
  sites, salts = SiteCache(), SaltCache()
  task = asyncio.create_task(
    refresh_forever(
      the_tests_session(db_session, reloads=2),
      sites,
      salts,
      interval_s=NEVER_S,
      redis=redis_db,
      poll_s=POLL_S,
    )
  )
  try:
    await eventually(cached(sites, "first-load.example"), timeout_s=5)
    await make_site(db_session, domain="unannounced.example")
    await db_session.commit()

    # Ten polls of an unchanged sites:version, far from interval_s: no reload sees the new site
    with pytest.raises(TimeoutError):
      await eventually(cached(sites, "unannounced.example"), timeout_s=POLL_S * 10)
    assert not task.done()
  finally:
    await stop(task)


async def test_refresh_forever_still_reloads_every_interval_s_while_redis_is_down(
  db_session: AsyncSession, settings: Settings
) -> None:
  await make_site(db_session, domain="redis-down.example")
  await db_session.commit()
  dead = redis.connect(settings.model_copy(update={"redis_url": Secret(RedisDsn(DEAD_REDIS_URL))}))
  sites, salts = SiteCache(), SaltCache()
  task = asyncio.create_task(
    refresh_forever(
      the_tests_session(db_session, reloads=1),
      sites,
      salts,
      interval_s=POLL_S * 4,
      redis=dead,
      poll_s=POLL_S,
    )
  )
  try:
    # A failed read counts as no change: the interval still reloads, and the loop lives on
    await eventually(cached(sites, "redis-down.example"), timeout_s=5)
    assert not task.done()
  finally:
    await stop(task)
    await dead.aclose()


async def test_refresh_forever_survives_a_version_it_cannot_read_and_logs_it_once(
  db_session: AsyncSession, redis_db: Redis, settings: Settings
) -> None:
  await make_site(db_session, domain="unreadable-version.example")
  await db_session.commit()
  # Bytes that aren't UTF-8: the app's client decodes replies, so its GET raises on them
  raw = Redis.from_url(str(settings.redis_url.get_secret_value()))
  try:
    await raw.set(SITES_VERSION, b"\xff\xfe")
  finally:
    await raw.aclose()
  sites, salts = SiteCache(), SaltCache()
  with capture_logs() as logs:
    task = asyncio.create_task(
      refresh_forever(
        the_tests_session(db_session, reloads=1),
        sites,
        salts,
        interval_s=POLL_S * 4,
        redis=redis_db,
        poll_s=POLL_S,
      )
    )
    try:
      # The failed reads count as no change: the interval still reloads, and the loop lives on
      await eventually(cached(sites, "unreadable-version.example"), timeout_s=5)
      assert not task.done()
    finally:
      await stop(task)

  warnings = [log for log in logs if log["event"] == "sites_version_unavailable"]
  assert [log["error_type"] for log in warnings] == ["UnicodeDecodeError"]
