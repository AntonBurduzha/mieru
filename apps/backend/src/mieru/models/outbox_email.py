from datetime import datetime

from sqlalchemy import CheckConstraint, Index, text
from sqlalchemy.orm import Mapped, mapped_column

from mieru.models.base import Base, CreatedAt, UserFk, UuidPk


class OutboxEmail(Base):
  """One email the api queued and the worker delivers; kept as its delivery record.

  The body (text) and the html hold the link, so they live only while the email is pending: a
  row that reaches sent or failed loses both in the same update. It dies with its link: the
  worker fails it unsent once expires_at passes.
  """

  __tablename__ = "outbox_emails"
  __table_args__ = (
    CheckConstraint("status IN ('pending', 'sent', 'failed')", name="status"),
    CheckConstraint(
      "(status = 'pending') = (body IS NOT NULL) AND (status = 'pending') = (html IS NOT NULL)",
      name="body",
    ),
    # Only pending rows are looked up by when they are due
    Index(None, "next_attempt_at", postgresql_where=text("status = 'pending'")),
  )

  id: Mapped[UuidPk]
  user_id: Mapped[UserFk] = mapped_column(index=True)
  to_email: Mapped[str]
  subject: Mapped[str]
  body: Mapped[str | None]
  html: Mapped[str | None]
  status: Mapped[str] = mapped_column(default="pending", server_default="pending")
  attempts: Mapped[int] = mapped_column(default=0, server_default=text("0"))
  next_attempt_at: Mapped[datetime]
  sent_at: Mapped[datetime | None]
  provider_id: Mapped[str | None]
  last_error: Mapped[str | None]
  created_at: Mapped[CreatedAt]
  # The default is for an api of the release before, which inserts without it during a deploy
  expires_at: Mapped[datetime] = mapped_column(server_default=text("now() + interval '24 hours'"))
