from datetime import datetime

from sqlalchemy.orm import Mapped, mapped_column

from mieru.models.base import Base, CreatedAt, UuidPk


class User(Base):
  """A person who logs in. Sites belong to organizations, which users join by memberships."""

  __tablename__ = "users"

  id: Mapped[UuidPk]
  # Stored stripped and lowercased, so the unique key ignores case
  email: Mapped[str] = mapped_column(unique=True)
  password_hash: Mapped[str]
  email_verified_at: Mapped[datetime | None]
  created_at: Mapped[CreatedAt]
