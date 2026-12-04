from collections.abc import Sequence
from uuid import UUID

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from mieru.models import Membership, Site


async def insert_site(session: AsyncSession, org_id: UUID, domain: str, timezone: str) -> Site:
  """Add a site to an organization and flush. A taken domain raises IntegrityError."""
  site = Site(organization_id=org_id, domain=domain, timezone=timezone)
  session.add(site)
  await session.flush()
  return site


async def list_all_sites(session: AsyncSession) -> Sequence[Site]:
  """Every site of every organization, for the ingest cache only.

  The one query not scoped by org: its rows stay inside ingest.
  """
  return (await session.scalars(select(Site).order_by(Site.id))).all()


async def list_sites_for_user(session: AsyncSession, user_id: UUID) -> Sequence[Site]:
  """The sites of every organization the user belongs to, oldest first."""
  statement = (
    select(Site)
    .join(Membership, Membership.organization_id == Site.organization_id)
    .where(Membership.user_id == user_id)
    .order_by(Site.created_at, Site.id)
  )
  return (await session.scalars(statement)).all()


async def get_site_for_user(
  session: AsyncSession, user_id: UUID, site_id: int, *, owner: bool = False
) -> Site | None:
  """The site, if the user is a member of its organization (its owner, with owner=True)."""
  statement = (
    select(Site)
    .join(Membership, Membership.organization_id == Site.organization_id)
    .where(Site.id == site_id, Membership.user_id == user_id)
  )
  if owner:
    statement = statement.where(Membership.role == "owner")
  return await session.scalar(statement)


async def update_site_fields(
  session: AsyncSession, site: Site, *, domain: str | None = None, timezone: str | None = None
) -> None:
  """Change the fields given and flush. A taken domain raises IntegrityError."""
  if domain is not None:
    site.domain = domain
  if timezone is not None:
    site.timezone = timezone
  await session.flush()


async def delete_site_by_id(session: AsyncSession, site_id: int) -> None:
  """Delete the site's row. Its events in ClickHouse are left as they are."""
  await session.execute(delete(Site).where(Site.id == site_id))
