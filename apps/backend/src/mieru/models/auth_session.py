from datetime import datetime

from sqlalchemy.orm import Mapped, mapped_column

from mieru.models.base import Base, CreatedAt, UserFk, UuidPk


class AuthSession(Base):
  """A login. Only the SHA-256 of its token is stored; deleting the row ends the session."""

  __tablename__ = "auth_sessions"

  id: Mapped[UuidPk]
  user_id: Mapped[UserFk] = mapped_column(index=True)
  token_hash: Mapped[str] = mapped_column(unique=True)
  expires_at: Mapped[datetime]
  created_at: Mapped[CreatedAt]
