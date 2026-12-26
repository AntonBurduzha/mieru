"""deliver_one: claim the oldest due outbox row, send it, and settle it in its own commit.

Resend is the only third party: FakeResend stands in for it, recording each call. Postgres is
real. The rows stay as each email's delivery record, and lose their body once final.
"""

import asyncio
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
import time_machine
from sqlalchemy import delete, text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession
from structlog.testing import capture_logs
from structlog.typing import EventDict
from tests.factories import make_outbox_email, make_user

from mieru.core import clock
from mieru.core.email import Email, Mailer
from mieru.core.errors import EmailUnavailable
from mieru.db.session import make_sessionmaker
from mieru.models import User
from mieru.services.emails import EMAIL_MAX_ATTEMPTS, deliver_one, retry_delay

pytestmark = pytest.mark.integration

NOW = datetime(2026, 11, 20, 12, 0, tzinfo=UTC)
ADDRESS = "outbox-probe@example.com"
SUBJECT = "Confirm your email for Mieru (outbox probe)"
TOKEN = "p" * 43
LINK = f"https://app.mieru.example/verify-email?token={TOKEN}"
TEXT = f"Open this link within 24 hours to confirm your email:\n\n{LINK}\n"
HTML = f'<p><a href="{LINK}">Confirm your email</a></p>'
FAILURE = "http_503"


def probe_email(to: str = ADDRESS) -> Email:
  return Email(to=to, subject=SUBJECT, text=TEXT, html=HTML)


@dataclass
class FakeResend:
  """Stands in for Resend: records each send, and fails the first `failures` of them."""

  failures: int = 0
  calls: list[tuple[Email, str]] = field(default_factory=list)

  async def send(self, email: Email, *, idempotency_key: str) -> str:
    self.calls.append((email, idempotency_key))
    if len(self.calls) <= self.failures:
      raise EmailUnavailable(error=FAILURE)
    return f"provider-id-{len(self.calls)}"


async def outbox_row(session: AsyncSession, row_id: UUID) -> dict[str, Any]:
  """The row as stored, read in SQL so nothing cached in the session answers."""
  result = await session.execute(
    text(
      "SELECT status, attempts, body, html, next_attempt_at, sent_at, provider_id, last_error"
      " FROM outbox_emails WHERE id = :id"
    ),
    {"id": row_id},
  )
  return dict(result.mappings().one())


async def deliver_at(session: AsyncSession, mailer: Mailer, at: datetime) -> object:
  """One deliver_one with the clock standing at `at`."""
  with time_machine.travel(at, tick=False):
    return await deliver_one(session, mailer, at)


async def queue(
  session: AsyncSession,
  at: datetime,
  to: str = ADDRESS,
  *,
  expires_at: datetime | None = None,
) -> tuple[UUID, UUID]:
  """A row of the probe email, due at `at` and expiring 24 h later unless expires_at is given;
  returns its id and its user's."""
  user = await make_user(session, email=to, verified=False)
  with time_machine.travel(at, tick=False):
    row = await make_outbox_email(
      session, user=user, email=probe_email(to), now=at, expires_at=expires_at
    )
  return row.id, user.id


def logged(logs: list[EventDict], event: str) -> list[EventDict]:
  return [line for line in logs if line["event"] == event]


async def test_deliver_one_sends_the_oldest_due_row_and_keeps_it_as_sent_without_its_body(
  db_session: AsyncSession,
) -> None:
  # The newer row goes in first, so the order of the inserts can't pick the oldest
  newer_id, _ = await queue(db_session, NOW - timedelta(minutes=1), "newer@example.com")
  oldest_id, user_id = await queue(db_session, NOW - timedelta(minutes=2))
  mailer = FakeResend()

  with capture_logs() as logs:
    result = await deliver_at(db_session, mailer, NOW)

  assert result == "sent"
  [(message, _key)] = mailer.calls
  assert (message.to, message.subject) == (ADDRESS, SUBJECT)
  # Both versions go to the provider as queued
  assert (message.text, message.html) == (TEXT, HTML)
  provider_id = "provider-id-1"
  row = await outbox_row(db_session, oldest_id)
  # The row keeps the provider's id for the email
  assert (row["status"], row["sent_at"], row["provider_id"]) == ("sent", NOW, provider_id)
  # The link lived in Postgres only while the email was pending
  assert row["body"] is None
  assert row["html"] is None
  assert row["last_error"] is None
  newer = await outbox_row(db_session, newer_id)
  assert (newer["status"], newer["body"]) == ("pending", TEXT)
  assert newer["html"] == HTML
  [line] = logged(logs, "email_sent")
  assert (str(line["outbox_id"]), str(line["user_id"]), line["provider_id"]) == (
    str(oldest_id),
    str(user_id),
    provider_id,
  )


async def test_deliver_one_returns_none_when_nothing_is_due(db_session: AsyncSession) -> None:
  later = NOW + timedelta(minutes=1)
  await queue(db_session, later)
  mailer = FakeResend()

  assert await deliver_at(db_session, mailer, NOW) is None
  assert mailer.calls == []
  assert await deliver_at(db_session, mailer, later) == "sent"


async def test_deliver_one_sends_with_the_row_id_as_the_idempotency_key(
  db_session: AsyncSession,
) -> None:
  row_id, _ = await queue(db_session, NOW)
  mailer = FakeResend(failures=1)

  first = await deliver_at(db_session, mailer, NOW)
  again = await deliver_at(db_session, mailer, NOW + retry_delay(1))

  assert (first, again) == ("retry", "sent")
  # The retry carries the same key, so Resend would replay a send that had gone through
  assert mailer.calls == [(probe_email(), str(row_id)), (probe_email(), str(row_id))]


async def test_deliver_one_reschedules_a_failure_by_retry_delay_with_last_error(
  db_session: AsyncSession,
) -> None:
  row_id, _ = await queue(db_session, NOW)
  mailer = FakeResend(failures=1)

  with capture_logs() as logs:
    result = await deliver_at(db_session, mailer, NOW)

  assert result == "retry"
  row = await outbox_row(db_session, row_id)
  assert (row["status"], row["attempts"], row["last_error"]) == ("pending", 1, FAILURE)
  assert row["next_attempt_at"] == NOW + retry_delay(1) == NOW + timedelta(seconds=60)
  # Still pending, so the body stays for the next attempt
  assert row["body"] == TEXT
  assert row["html"] == HTML
  assert (row["sent_at"], row["provider_id"]) == (None, None)
  [line] = logged(logs, "email_retry")
  assert (str(line["outbox_id"]), line["attempts"], line["error"]) == (str(row_id), 1, FAILURE)
  # Not due again before its delay is over
  assert await deliver_at(db_session, mailer, NOW + timedelta(seconds=59)) is None
  assert len(mailer.calls) == 1


async def test_deliver_one_marks_the_8th_failure_failed_without_its_body_and_logs_email_failed(
  db_session: AsyncSession,
) -> None:
  row_id, user_id = await queue(db_session, NOW)
  mailer = FakeResend(failures=1000)
  results: list[object] = []
  at = NOW

  with capture_logs() as logs:
    for _ in range(EMAIL_MAX_ATTEMPTS):
      results.append(await deliver_at(db_session, mailer, at))
      next_attempt_at = (await outbox_row(db_session, row_id))["next_attempt_at"]
      assert isinstance(next_attempt_at, datetime)
      at = max(at, next_attempt_at)

  assert EMAIL_MAX_ATTEMPTS == 8
  assert results == ["retry"] * 7 + ["failed"]
  assert len(mailer.calls) == 8
  row = await outbox_row(db_session, row_id)
  assert (row["status"], row["attempts"], row["last_error"]) == ("failed", 8, FAILURE)
  assert row["body"] is None
  assert row["html"] is None
  assert (row["sent_at"], row["provider_id"]) == (None, None)
  assert len(logged(logs, "email_retry")) == 7
  [line] = logged(logs, "email_failed")
  assert (str(line["outbox_id"]), str(line["user_id"]), line["error"]) == (
    str(row_id),
    str(user_id),
    FAILURE,
  )


async def test_deliver_one_never_sends_a_sent_or_failed_row_again(
  db_session: AsyncSession,
) -> None:
  await queue(db_session, NOW - timedelta(seconds=1), "sent-once@example.com")
  failing_id, _ = await queue(db_session, NOW, "failed-once@example.com")
  # One attempt left before it fails
  await db_session.execute(
    text("UPDATE outbox_emails SET attempts = :attempts WHERE id = :id"),
    {"attempts": EMAIL_MAX_ATTEMPTS - 1, "id": failing_id},
  )
  assert await deliver_at(db_session, FakeResend(), NOW) == "sent"
  assert await deliver_at(db_session, FakeResend(failures=1), NOW) == "failed"
  working = FakeResend()

  # Long after any delay, a working provider still gets neither row
  assert await deliver_at(db_session, working, NOW + timedelta(days=30)) is None
  assert working.calls == []


async def test_deliver_one_fails_a_row_older_than_the_link_as_expired_and_sends_nothing(
  db_session: AsyncSession,
) -> None:
  # A backlog left pending without a key: its link is dead, so a later key must not send it
  row_id, user_id = await queue(db_session, NOW - timedelta(hours=24))
  mailer = FakeResend()

  with capture_logs() as logs:
    result = await deliver_at(db_session, mailer, NOW)

  assert result == "failed"
  assert mailer.calls == []
  row = await outbox_row(db_session, row_id)
  assert (row["status"], row["last_error"]) == ("failed", "expired")
  assert row["body"] is None
  assert row["html"] is None
  assert (row["sent_at"], row["provider_id"]) == (None, None)
  [line] = logged(logs, "email_failed")
  assert (str(line["outbox_id"]), str(line["user_id"]), line["error"]) == (
    str(row_id),
    str(user_id),
    "expired",
  )


async def test_deliver_one_sends_a_row_just_under_the_link_lifetime(
  db_session: AsyncSession,
) -> None:
  row_id, _ = await queue(db_session, NOW - timedelta(hours=24) + timedelta(seconds=1))
  mailer = FakeResend()

  assert await deliver_at(db_session, mailer, NOW) == "sent"
  assert [key for _email, key in mailer.calls] == [str(row_id)]
  assert (await outbox_row(db_session, row_id))["status"] == "sent"


async def test_deliver_one_fails_a_one_hour_row_at_its_expires_at_as_expired_and_sends_nothing(
  db_session: AsyncSession,
) -> None:
  # A reset link lives an hour: its row dies with it, long before a verify email's 24 h
  queued_at = NOW - timedelta(hours=1)
  row_id, user_id = await queue(db_session, queued_at, expires_at=queued_at + timedelta(hours=1))
  mailer = FakeResend()

  with capture_logs() as logs:
    result = await deliver_at(db_session, mailer, NOW)

  assert result == "failed"
  assert mailer.calls == []
  row = await outbox_row(db_session, row_id)
  assert (row["status"], row["last_error"]) == ("failed", "expired")
  assert row["body"] is None
  assert row["html"] is None
  assert (row["sent_at"], row["provider_id"]) == (None, None)
  [line] = logged(logs, "email_failed")
  assert (str(line["outbox_id"]), str(line["user_id"]), line["error"]) == (
    str(row_id),
    str(user_id),
    "expired",
  )


async def test_deliver_one_sends_a_one_hour_row_a_second_before_its_expires_at(
  db_session: AsyncSession,
) -> None:
  queued_at = NOW - timedelta(hours=1) + timedelta(seconds=1)
  row_id, _ = await queue(db_session, queued_at, expires_at=queued_at + timedelta(hours=1))
  mailer = FakeResend()

  assert await deliver_at(db_session, mailer, NOW) == "sent"
  assert [key for _email, key in mailer.calls] == [str(row_id)]
  assert (await outbox_row(db_session, row_id))["status"] == "sent"


async def test_deliver_one_fails_a_retried_one_hour_row_once_its_expires_at_passes(
  db_session: AsyncSession,
) -> None:
  # Failures push the next attempt past the link's hour: that attempt sends nothing
  row_id, _ = await queue(db_session, NOW, expires_at=NOW + timedelta(hours=1))
  await db_session.execute(
    text("UPDATE outbox_emails SET attempts = 6, next_attempt_at = :at WHERE id = :id"),
    {"at": NOW + timedelta(hours=1), "id": row_id},
  )
  mailer = FakeResend()

  assert await deliver_at(db_session, mailer, NOW + timedelta(hours=1)) == "failed"
  assert mailer.calls == []
  row = await outbox_row(db_session, row_id)
  assert (row["status"], row["last_error"], row["body"]) == ("failed", "expired", None)


@pytest.fixture
async def committed_users(db_engine: AsyncEngine) -> AsyncIterator[list[UUID]]:
  """The ids of users the test commits to mieru_test; deleted after it, their emails with them."""
  ids: list[UUID] = []
  yield ids
  async with make_sessionmaker(db_engine)() as session:
    await session.execute(delete(User).where(User.id.in_(ids)))
    await session.commit()


async def test_deliver_one_skips_a_row_locked_by_another_transaction(
  db_engine: AsyncEngine, committed_users: list[UUID]
) -> None:
  sessions = make_sessionmaker(db_engine)
  # Committed, so the other connections see them; the locked row is the older one
  async with sessions() as session:
    # Unique addresses: these users are committed, and only the fixture deletes them
    locked_id, locked_user = await queue(
      session, clock.now() - timedelta(minutes=2), f"locked-{uuid4().hex}@example.com"
    )
    free_id, free_user = await queue(
      session, clock.now() - timedelta(minutes=1), f"free-{uuid4().hex}@example.com"
    )
    await session.commit()
  committed_users.extend([locked_user, free_user])
  mailer = FakeResend()

  async with sessions() as holder, sessions() as worker:
    # Another worker is sending the older row: its transaction holds the row's lock
    await holder.execute(
      text("SELECT id FROM outbox_emails WHERE id = :id FOR UPDATE"), {"id": locked_id}
    )
    # A claim that waited for the lock would hang here instead of moving on
    async with asyncio.timeout(5):
      result = await deliver_one(worker, mailer, clock.now())
    await holder.rollback()

  assert result == "sent"
  assert [key for _email, key in mailer.calls] == [str(free_id)]
  async with sessions() as session:
    assert (await outbox_row(session, locked_id))["status"] == "pending"
    assert (await outbox_row(session, free_id))["status"] == "sent"


async def test_deliver_one_logs_no_address_subject_or_body(db_session: AsyncSession) -> None:
  await queue(db_session, NOW, "sent-probe@example.com")
  retry_id, _ = await queue(db_session, NOW + timedelta(seconds=1), "retry-probe@example.com")
  failed_id, _ = await queue(db_session, NOW + timedelta(seconds=2), "failed-probe@example.com")
  await db_session.execute(
    text("UPDATE outbox_emails SET attempts = :attempts WHERE id = :id"),
    {"attempts": EMAIL_MAX_ATTEMPTS - 1, "id": failed_id},
  )
  at = NOW + timedelta(seconds=2)

  with capture_logs() as logs:
    assert await deliver_at(db_session, FakeResend(), at) == "sent"
    assert await deliver_at(db_session, FakeResend(failures=1), at) == "retry"
    assert await deliver_at(db_session, FakeResend(failures=1), at) == "failed"

  assert (await outbox_row(db_session, retry_id))["status"] == "pending"
  events = {line["event"] for line in logs}
  assert {"email_sent", "email_retry", "email_failed"} <= events
  secrets = {
    "sent-probe@example.com",
    "retry-probe@example.com",
    "failed-probe@example.com",
    SUBJECT,
    TEXT,
    HTML,
    LINK,
    TOKEN,
  }
  leaks = [
    (line["event"], key)
    for line in logs
    for key, value in line.items()
    if any(secret in str(value) for secret in secrets)
  ]
  assert leaks == []
