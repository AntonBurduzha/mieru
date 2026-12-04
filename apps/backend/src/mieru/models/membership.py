import uuid
from datetime import datetime

from sqlalchemy import CheckConstraint, ForeignKey
from sqlalchemy.orm import Mapped, mapped_column

from mieru.core import clock
from mieru.models.base import Base


class Membership(Base):
  """A user's place in an organization: owner or member."""

  __tablename__ = "memberships"
  __table_args__ = (CheckConstraint("role IN ('owner', 'member')", name="role"),)

  user_id: Mapped[uuid.UUID] = mapped_column(
    ForeignKey("users.id", ondelete="cascade"), primary_key=True
  )
  # The primary key starts with user_id, so "the members of an org" needs its own index
  organization_id: Mapped[uuid.UUID] = mapped_column(
    ForeignKey("organizations.id", ondelete="cascade"), primary_key=True, index=True
  )
  role: Mapped[str]
  created_at: Mapped[datetime] = mapped_column(default=clock.now)
