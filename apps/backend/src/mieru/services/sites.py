import asyncio
import re
import zoneinfo
from functools import cache
from typing import TYPE_CHECKING
from uuid import UUID

import structlog
from redis.asyncio import Redis
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from mieru.core.errors import (
  Conflict,
  Forbidden,
  InvalidDomain,
  NotFound,
  Unauthorized,
  ValidationFailed,
)
from mieru.models import Site
from mieru.repositories.memberships import list_organizations
from mieru.repositories.organizations import get_organization
from mieru.repositories.sites import (
  delete_site_by_id,
  get_site_for_user,
  insert_site,
  list_sites_for_user,
  update_site_fields,
)
from mieru.repositories.users import get_user
from mieru.schemas.sites import InstallCheck, SiteOut
from mieru.services.auth import NOT_LOGGED_IN
from mieru.stats.events import has_events

if TYPE_CHECKING:
  # Only for the annotation: ingest imports this module, and needs no ClickHouse driver
  from mieru.core.clickhouse import ClickHouse

log = structlog.get_logger(__name__)

# Raised after every committed change to a site; ingest reloads its cache when it moves
SITES_VERSION = "sites:version"

MAX_DOMAIN_LENGTH = 253
_SCHEME = re.compile(r"^https?://")
_LABEL = r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?"
# Two labels or more, and the last one starts with a letter, so an IP address never matches
_HOSTNAME = re.compile(rf"(?:{_LABEL}\.)+[a-z](?:[a-z0-9-]{{0,61}}[a-z0-9])?")
INVALID_DOMAIN = "Enter a domain such as example.com, without a port or a path"
# The stub queues mieru() calls made before the script loads
_STUB = (
  "<script>window.mieru=window.mieru||function(){(mieru.q=mieru.q||[]).push(arguments)}</script>"
)


def normalize_domain(domain: str) -> str:
  return domain.strip().lower().removeprefix("www.")


def clean_domain(raw: str) -> str:
  """The domain a user typed, as it is stored: one ASCII hostname without www.

  A pasted URL loses its scheme and a trailing slash. Anything else that isn't a hostname
  (a port, a path, localhost, an IP address) raises InvalidDomain.
  """
  name = _SCHEME.sub("", raw.strip().lower(), count=1).removesuffix("/")
  try:
    # A browser reports an internationalized name in this ASCII form (punycode)
    name = name.encode("idna").decode("ascii")
  except UnicodeError as exc:
    raise InvalidDomain(INVALID_DOMAIN) from exc
  name = name.removeprefix("www.")
  if len(name) > MAX_DOMAIN_LENGTH or _HOSTNAME.fullmatch(name) is None:
    raise InvalidDomain(INVALID_DOMAIN)
  return name


def snippet(domain: str, ingest_base_url: str) -> str:
  """The two lines a site owner pastes into every page.

  The domain is a clean hostname, so it is safe inside the attribute as it is.
  """
  script = f'<script defer data-domain="{domain}" src="{ingest_base_url}/js/p.js"></script>'
  return f"{_STUB}\n{script}"


@cache
def _timezones() -> frozenset[str]:
  return frozenset(zoneinfo.available_timezones())


async def _check_timezone(timezone: str) -> None:
  # The first call reads the tz database from disk, so it runs off the event loop
  if timezone not in await asyncio.to_thread(_timezones):
    raise ValidationFailed(f"unknown timezone: {timezone!r}")


async def create_site(session: AsyncSession, org_id: UUID, domain: str, timezone: str) -> Site:
  """Register a domain for an organization; the caller commits."""
  name = clean_domain(domain)
  await _check_timezone(timezone)
  if await get_organization(session, org_id) is None:
    raise NotFound(f"no organization: {org_id}")
  try:
    async with session.begin_nested():
      return await insert_site(session, org_id, name, timezone)
  except IntegrityError as exc:
    raise Conflict(f"{name} is registered already") from exc


def _out(site: Site, ingest_base_url: str) -> SiteOut:
  return SiteOut(
    id=site.id,
    organization_id=site.organization_id,
    domain=site.domain,
    timezone=site.timezone,
    status=site.status,
    created_at=site.created_at,
    snippet=snippet(site.domain, ingest_base_url),
  )


async def site_for(
  session: AsyncSession, user_id: UUID, site_id: int, *, owner: bool = False
) -> Site:
  """A site of one of the user's organizations; with owner, one the user owns."""
  site = await get_site_for_user(session, user_id, site_id, owner=owner)
  if site is None:
    # The same answer whether the site exists or not, so ids can't be probed
    raise NotFound("Site not found")
  return site


async def _announce_change(redis: Redis) -> None:
  """Tell ingest that the sites changed. After the commit, so its reload sees the change."""
  await redis.incr(SITES_VERSION)


async def list_sites(
  session: AsyncSession, user_id: UUID, *, ingest_base_url: str
) -> list[SiteOut]:
  """The sites of every organization the user belongs to, oldest first."""
  return [_out(site, ingest_base_url) for site in await list_sites_for_user(session, user_id)]


async def get_site(
  session: AsyncSession, user_id: UUID, site_id: int, *, ingest_base_url: str
) -> SiteOut:
  """One site of the user's organizations; 404 for any other id."""
  return _out(await site_for(session, user_id, site_id), ingest_base_url)


async def add_site(
  session: AsyncSession,
  redis: Redis,
  user_id: UUID,
  *,
  domain: str,
  timezone: str,
  ingest_base_url: str,
) -> SiteOut:
  """Add a site to the user's own organization, then tell ingest. Verified users only."""
  user = await get_user(session, user_id)
  if user is None:
    raise Unauthorized(NOT_LOGGED_IN)
  if user.email_verified_at is None:
    raise Forbidden("Verify your email to add a site")
  # The organization every user gets at signup: the oldest one they own
  owned = [org for org, role in await list_organizations(session, user_id) if role == "owner"]
  if not owned:
    raise NotFound("No organization to add the site to")
  site = await create_site(session, owned[0].id, domain, timezone)
  await session.commit()
  await _announce_change(redis)
  log.info("site_created", site_id=site.id, organization_id=str(site.organization_id))
  return _out(site, ingest_base_url)


async def update_site(
  session: AsyncSession,
  redis: Redis,
  user_id: UUID,
  site_id: int,
  *,
  domain: str | None,
  timezone: str | None,
  ingest_base_url: str,
) -> SiteOut:
  """Change the domain or the timezone of a site the user owns, then tell ingest."""
  site = await site_for(session, user_id, site_id, owner=True)
  if domain is None and timezone is None:
    return _out(site, ingest_base_url)
  name = clean_domain(domain) if domain is not None else None
  if timezone is not None:
    await _check_timezone(timezone)
  try:
    async with session.begin_nested():
      await update_site_fields(session, site, domain=name, timezone=timezone)
  except IntegrityError as exc:
    raise Conflict(f"{name} is registered already") from exc
  await session.commit()
  await _announce_change(redis)
  log.info("site_updated", site_id=site.id)
  return _out(site, ingest_base_url)


async def delete_site(session: AsyncSession, redis: Redis, user_id: UUID, site_id: int) -> None:
  """Delete a site the user owns, then tell ingest. Its events stay in ClickHouse.

  Site ids are never reused, so no later site can reach those events (decision 64).
  """
  site = await site_for(session, user_id, site_id, owner=True)
  await delete_site_by_id(session, site.id)
  await session.commit()
  await _announce_change(redis)
  log.info("site_deleted", site_id=site_id)


async def check_install(
  session: AsyncSession, ch: "ClickHouse", user_id: UUID, site_id: int
) -> InstallCheck:
  """Whether any event of the site has arrived. The membership check comes first."""
  site = await site_for(session, user_id, site_id)
  # End the transaction first: a slow ClickHouse must not hold a Postgres connection
  await session.commit()
  return InstallCheck(installed=await has_events(ch, site.id))
