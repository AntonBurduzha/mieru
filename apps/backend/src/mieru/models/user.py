import uuid
from datetime import datetime

from sqlalchemy import text
from sqlalchemy.orm import Mapped, mapped_column

from mieru.core import clock
from mieru.models.base import Base


class User(Base):
  """A person who logs in. Sites belong to organizations, which users join by memberships."""

  __tablename__ = "users"

  id: Mapped[uuid.UUID] = mapped_column(primary_key=True, server_default=text("gen_random_uuid()"))
  # Stored stripped and lowercased, so the unique key ignores case
  email: Mapped[str] = mapped_column(unique=True)
  password_hash: Mapped[str]
  email_verified_at: Mapped[datetime | None]
  created_at: Mapped[datetime] = mapped_column(default=clock.now)
