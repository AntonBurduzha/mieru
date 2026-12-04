import uuid
from datetime import datetime

from sqlalchemy import ForeignKey, text
from sqlalchemy.orm import Mapped, mapped_column

from mieru.core import clock
from mieru.models.base import Base


class AuthSession(Base):
  """A login. Only the SHA-256 of its token is stored; deleting the row ends the session."""

  __tablename__ = "auth_sessions"

  id: Mapped[uuid.UUID] = mapped_column(primary_key=True, server_default=text("gen_random_uuid()"))
  user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="cascade"), index=True)
  token_hash: Mapped[str] = mapped_column(unique=True)
  expires_at: Mapped[datetime]
  created_at: Mapped[datetime] = mapped_column(default=clock.now)
