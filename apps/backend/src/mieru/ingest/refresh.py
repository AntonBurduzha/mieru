import asyncio
from datetime import date

import structlog
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from mieru.core import clock
from mieru.db.session import SessionFactory
from mieru.ingest.salts import SaltCache
from mieru.ingest.site_cache import CachedSite, SiteCache
from mieru.repositories.sites import list_all_sites
from mieru.services.salts import ensure_salts
from mieru.services.sites import SITES_VERSION

log = structlog.get_logger(__name__)

REFRESH_INTERVAL_S = 30.0
# A query that hangs gives up long before the next refresh is due
REFRESH_TIMEOUT_S = 10.0
# How often ingest looks at sites:version, so a site the api changes counts within a second
VERSION_POLL_S = 1.0


async def refresh_once(
  session: AsyncSession, sites: SiteCache, salts: SaltCache, *, today: date
) -> None:
  """Reload both caches from Postgres, creating today's and tomorrow's salts if missing."""
  day_salts = await ensure_salts(session, today)
  rows = await list_all_sites(session)
  await session.commit()
  sites.replace(
    CachedSite(
      id=row.id,
      org_id=row.organization_id,
      domain=row.domain,
      status=row.status,
      rate_limit_per_min=row.rate_limit_per_min,
    )
    for row in rows
  )
  salts.replace(day_salts)


async def refresh_forever(
  sessions: SessionFactory,
  sites: SiteCache,
  salts: SaltCache,
  *,
  interval_s: float = REFRESH_INTERVAL_S,
  redis: Redis | None = None,
  poll_s: float = VERSION_POLL_S,
) -> None:
  """Refresh the caches every interval_s until cancelled. A failure keeps the old caches.

  With redis, it also reads sites:version every poll_s and reloads as soon as the value
  differs from the last one it saw. No value is seen at the start, so the first poll that
  finds the key reloads once. A failed read counts as no change.
  """
  loop = asyncio.get_running_loop()
  seen: str | None = None
  read_failing = False
  last_reload = loop.time()
  while True:
    changed = False
    if redis is None:
      await asyncio.sleep(interval_s)
    else:
      await asyncio.sleep(poll_s)
      # Read before the reload: a change after this read moves the value again
      try:
        version = await redis.get(SITES_VERSION)
      except Exception as exc:
        # Any error, not only Redis's: an escaped one would end this task silently
        if not read_failing:
          # Once per run of failures, not every second of an outage
          log.warning("sites_version_unavailable", error_type=type(exc).__name__)
        read_failing = True
        version = None
      else:
        read_failing = False
      changed = isinstance(version, str) and version != seen
      if not changed and loop.time() - last_reload < interval_s:
        continue
      if isinstance(version, str):
        seen = version
    # Set before the attempt: a failed reload waits for the interval, not for the next poll
    last_reload = loop.time()
    try:
      async with asyncio.timeout(REFRESH_TIMEOUT_S), sessions() as session:
        await refresh_once(session, sites, salts, today=clock.today())
    except Exception as exc:
      # Ingest keeps serving from memory while Postgres is down
      log.warning("cache_refresh_failed", error_type=type(exc).__name__)
      continue
    if changed:
      log.info("sites_reloaded", sites=len(sites))
