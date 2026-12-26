from datetime import datetime

from sqlalchemy import CheckConstraint
from sqlalchemy.orm import Mapped, mapped_column

from mieru.models.base import Base, CreatedAt, UserFk, UuidPk


class EmailToken(Base):
  """A single-use link sent by email. Only the SHA-256 of its token is stored.

  A verify_email link carries the password hash of the registration that sent it, and opening
  it sets that password: whoever proves the address chooses the password. A reset_password link
  carries the account's hash when it was asked for, so any password change since kills it.
  """

  __tablename__ = "email_tokens"
  __table_args__ = (
    CheckConstraint("purpose IN ('verify_email', 'reset_password')", name="purpose"),
  )

  id: Mapped[UuidPk]
  user_id: Mapped[UserFk] = mapped_column(index=True)
  token_hash: Mapped[str] = mapped_column(unique=True)
  purpose: Mapped[str]
  password_hash: Mapped[str]
  expires_at: Mapped[datetime]
  used_at: Mapped[datetime | None]
  created_at: Mapped[CreatedAt]
