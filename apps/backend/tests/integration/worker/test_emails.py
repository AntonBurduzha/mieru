"""The worker's delivery loop: deliver_due sends every due row, deliver_forever polls until
stopped, and a failed run is counted, logged and followed by the next one.
"""

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, suppress
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

import pytest
import time_machine
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession
from structlog.testing import capture_logs
from structlog.typing import EventDict
from tests.conftest import TelemetryProbe
from tests.factories import CapturingMailer, make_outbox_email
from tests.integration.conftest import eventually

from mieru.core.email import Email, Mailer
from mieru.core.errors import EmailUnavailable
from mieru.db.session import SessionFactory
from mieru.models import OutboxEmail
from mieru.worker.emails import deliver_due, deliver_forever

pytestmark = [pytest.mark.integration, pytest.mark.slow]

NOW = datetime(2026, 11, 20, 12, 0, tzinfo=UTC)
EMAILS = "mieru.worker.emails"
FAILURES = "mieru.worker.job.failures"


@dataclass
class FakeResend:
  """Stands in for Resend: sends to every address except those listed in `refused`."""

  refused: set[str] = field(default_factory=set)
  sent: list[str] = field(default_factory=list)

  async def send(self, email: Email, *, idempotency_key: str) -> str:
    if email.to in self.refused:
      raise EmailUnavailable(error="http_503")
    self.sent.append(idempotency_key)
    return f"provider-id-{idempotency_key}"


def on(session: AsyncSession) -> SessionFactory:
  """A session factory that hands out the test's session, rolled back when the test ends."""

  @asynccontextmanager
  async def sessions() -> AsyncIterator[AsyncSession]:
    yield session

  return sessions


@asynccontextmanager
async def running(
  sessions: SessionFactory, mailer: Mailer, stop: asyncio.Event
) -> AsyncIterator[asyncio.Task[None]]:
  """deliver_forever in a background task, cancelled if the test leaves it running."""
  task = asyncio.create_task(deliver_forever(sessions, mailer, stop=stop))
  try:
    yield task
  finally:
    task.cancel()
    with suppress(asyncio.CancelledError):
      await task


def logged(logs: list[EventDict], event: str) -> list[EventDict]:
  return [line for line in logs if line["event"] == event]


async def statuses(session: AsyncSession, rows: list[OutboxEmail]) -> dict[str, str]:
  """The status of each of the test's own rows, by address: rows other tests committed stay out."""
  found = await session.execute(
    text("SELECT to_email, status FROM outbox_emails WHERE id = ANY(:ids)"),
    {"ids": [row.id for row in rows]},
  )
  return {to_email: status for to_email, status in found}


async def test_deliver_due_sends_every_due_row_and_leaves_the_rest(
  db_session: AsyncSession,
) -> None:
  due = [
    await make_outbox_email(db_session, now=NOW - timedelta(minutes=minutes))
    for minutes in (3, 2, 1)
  ]
  later = await make_outbox_email(db_session, now=NOW + timedelta(minutes=5))
  mailer = CapturingMailer()

  with time_machine.travel(NOW, tick=False):
    delivered = await deliver_due(on(db_session), mailer)

  assert delivered == 3
  assert len(mailer.emails) == 3
  found = await statuses(db_session, [*due, later])
  assert found.pop(later.to_email) == "pending"
  assert sorted(found.values()) == ["sent"] * 3


async def test_deliver_due_counts_each_result(
  db_session: AsyncSession, telemetry: TelemetryProbe
) -> None:
  sent = await make_outbox_email(db_session, now=NOW - timedelta(minutes=2))
  refused = await make_outbox_email(db_session, now=NOW - timedelta(minutes=1))
  before = {result: telemetry.total(EMAILS, {"result": result}) for result in ("sent", "retry")}

  with time_machine.travel(NOW, tick=False):
    await deliver_due(on(db_session), FakeResend(refused={refused.to_email}))

  after = {result: telemetry.total(EMAILS, {"result": result}) for result in ("sent", "retry")}
  assert {result: after[result] - before[result] for result in before} == {"sent": 1, "retry": 1}
  assert await statuses(db_session, [sent, refused]) == {
    sent.to_email: "sent",
    refused.to_email: "pending",
  }


async def test_deliver_due_stops_between_rows_once_stop_is_set(db_session: AsyncSession) -> None:
  rows = [
    await make_outbox_email(db_session, now=NOW - timedelta(minutes=minutes))
    for minutes in (3, 2, 1)
  ]
  stop = asyncio.Event()

  class StoppedMidQueue(FakeResend):
    """SIGTERM arrives while the first row is being sent."""

    async def send(self, email: Email, *, idempotency_key: str) -> str:
      stop.set()
      return await super().send(email, idempotency_key=idempotency_key)

  with time_machine.travel(NOW, tick=False):
    delivered = await deliver_due(on(db_session), StoppedMidQueue(), stop=stop)

  # The row in flight is settled; the rest wait for the next start
  assert delivered == 1
  assert await statuses(db_session, rows) == {
    rows[0].to_email: "sent",
    rows[1].to_email: "pending",
    rows[2].to_email: "pending",
  }


async def test_deliver_forever_delivers_a_queued_email_within_seconds(
  db_session: AsyncSession,
) -> None:
  row = await make_outbox_email(db_session)
  mailer = CapturingMailer()
  stop = asyncio.Event()

  async with running(on(db_session), mailer, stop) as task:

    async def delivered() -> bool:
      # A loop that died ends the wait too: awaiting it below raises its error
      return task.done() or bool(mailer.emails)

    await eventually(delivered, timeout_s=5)
    stop.set()
    async with asyncio.timeout(3):
      await task

  [message] = mailer.emails
  assert message.to == row.to_email


async def test_deliver_forever_stops_mid_wait_when_stop_is_set(db_session: AsyncSession) -> None:
  await make_outbox_email(db_session)
  mailer = FakeResend()
  stop = asyncio.Event()

  async with running(on(db_session), mailer, stop) as task:

    async def first_run_done() -> bool:
      return task.done() or bool(mailer.sent)

    await eventually(first_run_done, timeout_s=5)
    # The loop now waits for its next poll, 2 s away: stop must cut the wait short
    stop.set()
    async with asyncio.timeout(1):
      await task

  assert task.exception() is None
  assert len(mailer.sent) == 1


async def test_a_failed_run_is_counted_and_logged_and_deliver_forever_goes_on(
  db_session: AsyncSession, telemetry: TelemetryProbe
) -> None:
  row = await make_outbox_email(db_session)
  mailer = CapturingMailer()
  stop = asyncio.Event()
  failures = telemetry.total(FAILURES, {"task": "deliver_emails"})
  calls: list[int] = []

  @asynccontextmanager
  async def flaky_sessions() -> AsyncIterator[AsyncSession]:
    """Postgres is down for the first run and back for the next one."""
    calls.append(1)
    if len(calls) == 1:
      raise ConnectionRefusedError("postgres is down")
    yield db_session

  with capture_logs() as logs:
    async with running(flaky_sessions, mailer, stop) as task:

      async def delivered() -> bool:
        return task.done() or bool(mailer.emails)

      await eventually(delivered, timeout_s=10)
      stop.set()
      async with asyncio.timeout(3):
        await task

  [message] = mailer.emails
  assert message.to == row.to_email
  failed = logged(logs, "job_failed")
  assert [(line.get("task"), line.get("error_type"), line.get("log_level")) for line in failed] == [
    ("deliver_emails", "ConnectionRefusedError", "warning")
  ]
  assert telemetry.total(FAILURES, {"task": "deliver_emails"}) - failures == 1
