import uuid
from datetime import datetime

from sqlalchemy import CheckConstraint, ForeignKey, text
from sqlalchemy.orm import Mapped, mapped_column

from mieru.core import clock
from mieru.models.base import Base


class EmailToken(Base):
  """A single-use link sent by email. Only the SHA-256 of its token is stored.

  A verify_email link carries the password hash of the registration that sent it, and opening
  it sets that password: whoever proves the address chooses the password.
  """

  __tablename__ = "email_tokens"
  __table_args__ = (CheckConstraint("purpose IN ('verify_email')", name="purpose"),)

  id: Mapped[uuid.UUID] = mapped_column(primary_key=True, server_default=text("gen_random_uuid()"))
  user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="cascade"), index=True)
  token_hash: Mapped[str] = mapped_column(unique=True)
  purpose: Mapped[str]
  password_hash: Mapped[str]
  expires_at: Mapped[datetime]
  used_at: Mapped[datetime | None]
  created_at: Mapped[datetime] = mapped_column(default=clock.now)
