from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from mieru.models import Membership, Organization


async def insert_membership(
  session: AsyncSession, user_id: UUID, org_id: UUID, role: str
) -> Membership:
  """Add the user to the organization with a role, and flush."""
  membership = Membership(user_id=user_id, organization_id=org_id, role=role)
  session.add(membership)
  await session.flush()
  return membership


async def list_organizations(
  session: AsyncSession, user_id: UUID
) -> list[tuple[Organization, str]]:
  """The user's organizations with their role in each, oldest first."""
  statement = (
    select(Organization, Membership.role)
    .join(Membership, Membership.organization_id == Organization.id)
    .where(Membership.user_id == user_id)
    .order_by(Organization.created_at, Organization.id)
  )
  return [(organization, role) for organization, role in await session.execute(statement)]
