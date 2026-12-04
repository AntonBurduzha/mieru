from typing import Annotated

from fastapi import APIRouter, Path, Response, status

from mieru.api.deps import AppSettings, ClickHouseDep, CurrentUser, DbSession, RedisClient
from mieru.core.config import Settings
from mieru.schemas.sites import InstallCheck, SiteCreate, SiteOut, SiteUpdate
from mieru.services import sites

router = APIRouter(prefix="/api/v1", tags=["sites"])

# sites.id is a Postgres integer: a larger id answers 422 here instead of failing in the database
SiteId = Annotated[int, Path(ge=1, le=2**31 - 1)]


def _ingest_url(settings: Settings) -> str:
  return str(settings.ingest_base_url).rstrip("/")


@router.get("/sites")
async def list_sites(
  current: CurrentUser, session: DbSession, settings: AppSettings
) -> list[SiteOut]:
  """The sites of the caller's organizations, oldest first."""
  return await sites.list_sites(session, current.user_id, ingest_base_url=_ingest_url(settings))


@router.post("/sites", status_code=status.HTTP_201_CREATED)
async def add_site(
  body: SiteCreate,
  current: CurrentUser,
  session: DbSession,
  redis: RedisClient,
  settings: AppSettings,
) -> SiteOut:
  """Add a site to the caller's organization; the answer carries the snippet."""
  return await sites.add_site(
    session,
    redis,
    current.user_id,
    domain=body.domain,
    timezone=body.timezone,
    ingest_base_url=_ingest_url(settings),
  )


@router.get("/sites/{site_id}")
async def get_site(
  site_id: SiteId, current: CurrentUser, session: DbSession, settings: AppSettings
) -> SiteOut:
  """One site of the caller's organizations."""
  return await sites.get_site(
    session, current.user_id, site_id, ingest_base_url=_ingest_url(settings)
  )


@router.patch("/sites/{site_id}")
async def update_site(
  site_id: SiteId,
  body: SiteUpdate,
  current: CurrentUser,
  session: DbSession,
  redis: RedisClient,
  settings: AppSettings,
) -> SiteOut:
  """Change the domain or the timezone; only the fields given change."""
  return await sites.update_site(
    session,
    redis,
    current.user_id,
    site_id,
    domain=body.domain,
    timezone=body.timezone,
    ingest_base_url=_ingest_url(settings),
  )


@router.delete("/sites/{site_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_site(
  site_id: SiteId, current: CurrentUser, session: DbSession, redis: RedisClient
) -> Response:
  """Delete the site. Ingest stops counting its events within about a second."""
  await sites.delete_site(session, redis, current.user_id, site_id)
  return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/sites/{site_id}/verify")
async def verify_site(
  site_id: SiteId, current: CurrentUser, session: DbSession, clickhouse: ClickHouseDep
) -> InstallCheck:
  """Is it installed? True once any event of the site has reached ClickHouse."""
  return await sites.check_install(session, clickhouse, current.user_id, site_id)
