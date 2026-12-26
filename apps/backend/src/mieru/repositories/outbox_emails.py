from datetime import datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from mieru.core.email import Email
from mieru.models import OutboxEmail


async def insert_outbox_email(
  session: AsyncSession, user_id: UUID, email: Email, now: datetime, *, expires_at: datetime
) -> OutboxEmail:
  """Queue an email for the user, due now and sent only before expires_at, and flush; the
  caller commits."""
  row = OutboxEmail(
    user_id=user_id,
    to_email=email.to,
    subject=email.subject,
    body=email.text,
    html=email.html,
    next_attempt_at=now,
    created_at=now,
    expires_at=expires_at,
  )
  session.add(row)
  await session.flush()
  return row


async def claim_due_outbox_email(session: AsyncSession, now: datetime) -> OutboxEmail | None:
  """The oldest pending row due by now, locked until the commit; a row locked elsewhere is
  skipped, so two workers never send one row and a slow send never holds the others."""
  statement = (
    select(OutboxEmail)
    .where(OutboxEmail.status == "pending", OutboxEmail.next_attempt_at <= now)
    .order_by(OutboxEmail.next_attempt_at, OutboxEmail.created_at)
    .limit(1)
    .with_for_update(skip_locked=True)
    # The row as locked now, never a copy the session read earlier
    .execution_options(populate_existing=True)
  )
  return await session.scalar(statement)


async def mark_outbox_email_sent(
  session: AsyncSession, row: OutboxEmail, provider_id: str, now: datetime
) -> None:
  """Keep the row as sent, without its body and html, and flush."""
  row.status = "sent"
  row.attempts += 1
  row.sent_at = now
  row.provider_id = provider_id
  row.body = None
  row.html = None
  await session.flush()


async def reschedule_outbox_email(
  session: AsyncSession, row: OutboxEmail, next_attempt_at: datetime, error: str
) -> None:
  """Count a failed attempt and make the row due again at next_attempt_at, and flush."""
  row.attempts += 1
  row.next_attempt_at = next_attempt_at
  row.last_error = error
  await session.flush()


async def mark_outbox_email_failed(session: AsyncSession, row: OutboxEmail, error: str) -> None:
  """Count the last failed attempt and keep the row as failed, without its body and html, and
  flush."""
  row.status = "failed"
  row.attempts += 1
  row.last_error = error
  row.body = None
  row.html = None
  await session.flush()
