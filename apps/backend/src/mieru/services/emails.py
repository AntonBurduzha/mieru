from datetime import datetime, timedelta
from enum import StrEnum

import structlog
from sqlalchemy.ext.asyncio import AsyncSession

from mieru.core.email import Email, Mailer
from mieru.core.errors import EmailUnavailable
from mieru.repositories.outbox_emails import (
  claim_due_outbox_email,
  mark_outbox_email_failed,
  mark_outbox_email_sent,
  reschedule_outbox_email,
)
from mieru.services.auth import VERIFY_LINK_TTL

log = structlog.get_logger(__name__)

# 60 s after the first failure, doubling after each, at most 1 h: about 2 h in all before a row
# fails, well inside Resend's 24 h idempotency window and the link's 24 h
EMAIL_MAX_ATTEMPTS = 8
FIRST_RETRY_S = 30
MAX_RETRY_S = 3600


class DeliveryResult(StrEnum):
  SENT = "sent"
  RETRY = "retry"
  FAILED = "failed"


def retry_delay(attempts: int) -> timedelta:
  """How long a row waits after its attempts-th failed attempt."""
  # min on ints first: Python's ints don't overflow, a timedelta of 30 x 2**1000 s would
  return timedelta(seconds=min(FIRST_RETRY_S * 2**attempts, MAX_RETRY_S))


async def deliver_one(
  session: AsyncSession, mailer: Mailer, now: datetime
) -> DeliveryResult | None:
  """Send the oldest due outbox row and settle it in its own commit; None when none is due.

  The row stays locked from the claim to the commit, so no other worker sends it meanwhile.
  It goes with its id as the idempotency key: a crash between the send and the commit sends
  it again with the same key, and the provider replays its first answer. A row as old as the
  link's lifetime is failed as expired unsent: a backlog queued without a key never goes out
  with dead links once a key is set.
  """
  row = await claim_due_outbox_email(session, now)
  if row is None:
    return None
  outbox_id, user_id = str(row.id), str(row.user_id)
  if now - row.created_at >= VERIFY_LINK_TTL:
    await mark_outbox_email_failed(session, row, "expired")
    await session.commit()
    log.warning("email_failed", outbox_id=outbox_id, user_id=user_id, error="expired")
    return DeliveryResult.FAILED
  # The CHECK keeps a body and an html on every pending row
  assert row.body is not None
  assert row.html is not None
  email = Email(to=row.to_email, subject=row.subject, text=row.body, html=row.html)
  try:
    provider_id = await mailer.send(email, idempotency_key=outbox_id)
  except EmailUnavailable as exc:
    attempts = row.attempts + 1
    if attempts >= EMAIL_MAX_ATTEMPTS:
      await mark_outbox_email_failed(session, row, exc.error)
      await session.commit()
      log.warning("email_failed", outbox_id=outbox_id, user_id=user_id, error=exc.error)
      return DeliveryResult.FAILED
    await reschedule_outbox_email(session, row, now + retry_delay(attempts), exc.error)
    await session.commit()
    log.info("email_retry", outbox_id=outbox_id, attempts=attempts, error=exc.error)
    return DeliveryResult.RETRY
  await mark_outbox_email_sent(session, row, provider_id, now)
  await session.commit()
  log.info("email_sent", outbox_id=outbox_id, user_id=user_id, provider_id=provider_id)
  return DeliveryResult.SENT
