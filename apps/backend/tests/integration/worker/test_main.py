"""python -m mieru.worker as Docker runs it: a process of its own, stopped by a signal."""

import asyncio
import json
import threading
from collections.abc import AsyncIterator, Iterator
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass, field
from datetime import date
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import pytest
import tests.integration.conftest as integration
from sqlalchemy import delete, text
from sqlalchemy.ext.asyncio import AsyncEngine
from tests.factories import make_outbox_email, make_user
from tests.integration.conftest import entry_point, eventually, stop

from mieru.core.config import Settings
from mieru.db.session import SessionFactory, make_sessionmaker
from mieru.models import Salt, User
from mieru.repositories.salts import get_salts, insert_salt
from mieru.worker.emails import EMAIL_POLL_S

pytestmark = [pytest.mark.integration, pytest.mark.slow]

# Long before yesterday, whatever the real date is
OLD_DAY = date(2000, 1, 1)


# Fake, and too short for the repo's leaked-key grep
FAKE_KEY = "re_fake"
SENDER = "Mieru <hello@worker-test.example>"


@dataclass
class StubResend:
  """Resend's POST /emails on 127.0.0.1, served from a thread: keeps each request's headers
  and body, and answers an id."""

  url: str = ""
  requests: list[tuple[dict[str, str], dict[str, Any]]] = field(default_factory=list)


@pytest.fixture
def stub_resend() -> Iterator[StubResend]:
  stub = StubResend()

  class Handler(BaseHTTPRequestHandler):
    def do_POST(self) -> None:
      body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
      headers = {name.lower(): value for name, value in self.headers.items()}
      stub.requests.append((headers, body))
      answer = json.dumps({"id": f"stub-{len(stub.requests)}"}).encode()
      self.send_response(200 if self.path == "/emails" else 404)
      self.send_header("Content-Type", "application/json")
      self.send_header("Content-Length", str(len(answer)))
      self.end_headers()
      self.wfile.write(answer)

    def log_message(self, format: str, *args: object) -> None:
      """Quiet: the default prints each request to stderr."""

  # Port 0: the system picks a free one
  server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
  stub.url = f"http://127.0.0.1:{server.server_address[1]}"
  threading.Thread(target=server.serve_forever, daemon=True).start()
  yield stub
  server.shutdown()
  server.server_close()


def worker(
  settings: Settings, stub: StubResend, **env: str
) -> AbstractAsyncContextManager[asyncio.subprocess.Process]:
  """The worker with a dummy key and RESEND_BASE_URL at the stub. Variables win over the
  local env file, so a real key there never sends from these runs."""
  return entry_point(
    "mieru.worker",
    settings,
    RESEND_API_KEY=FAKE_KEY,
    RESEND_BASE_URL=stub.url,
    EMAIL_FROM=SENDER,
    **env,
  )


@pytest.fixture
async def old_salt(db_engine: AsyncEngine) -> AsyncIterator[None]:
  """A committed salt for OLD_DAY, which the worker's own process can see"""
  sessions = make_sessionmaker(db_engine)
  async with sessions() as session:
    await insert_salt(session, OLD_DAY, b"o" * 16)
    await session.commit()
  yield
  # The worker deletes it; this only cleans up after a failed run, so that a leftover row
  # can't add to what other tests' rotations delete
  async with sessions() as session:
    await session.execute(delete(Salt).where(Salt.day == OLD_DAY))
    await session.commit()


@pytest.mark.usefixtures("old_salt")
async def test_the_worker_deletes_an_old_salt_at_startup_and_stops_on_sigterm(
  settings: Settings, db_engine: AsyncEngine, stub_resend: StubResend
) -> None:
  sessions = make_sessionmaker(db_engine)

  async with worker(settings, stub_resend) as process:

    async def old_salt_gone() -> bool:
      if process.returncode is not None:
        _stdout, stderr = await process.communicate()
        pytest.fail(f"the worker exited with {process.returncode}:\n{stderr.decode()}")
      # A new session for each poll, so it sees what the worker committed since the last one
      async with sessions() as session:
        return not await get_salts(session, [OLD_DAY])

    await eventually(old_salt_gone, timeout_s=15)
    log = await stop(process)

  assert process.returncode == 0, log
  assert "startup_complete" in log
  assert "shutdown_complete" in log


async def test_no_postgres_no_start(settings: Settings, stub_resend: StubResend) -> None:
  # Port 1 has nothing listening: the connection is refused at once
  url = "postgresql+asyncpg://mieru:mieru@127.0.0.1:1/mieru"
  async with worker(settings, stub_resend, DATABASE_URL=url) as process:
    async with asyncio.timeout(30):
      _stdout, stderr = await process.communicate()

  log = stderr.decode()
  assert process.returncode == 1, log
  assert "startup_complete" not in log
  # The exit comes from Postgres, not from some other error at startup
  assert "ConnectionRefusedError" in log


@pytest.fixture
async def committed_users(db_engine: AsyncEngine) -> AsyncIterator[list[UUID]]:
  """The ids of users the test commits to mieru_test; deleted after it, their emails with them,
  so no row is left for another test's delivery to pick up."""
  ids: list[UUID] = []
  yield ids
  async with make_sessionmaker(db_engine)() as session:
    await session.execute(delete(User).where(User.id.in_(ids)))
    await session.commit()


async def read_until(process: asyncio.subprocess.Process, event: str) -> list[str]:
  """The log lines up to and including the first that holds event."""
  assert process.stderr is not None
  lines: list[str] = []
  async with asyncio.timeout(15):
    while line := (await process.stderr.readline()).decode():
      lines.append(line)
      if event in line:
        return lines
  pytest.fail(f"the worker exited before {event}:\n{''.join(lines)}")


async def queue_after_startup(sessions: SessionFactory, committed_users: list[UUID]) -> UUID:
  """Commit a new user's pending email, so its delivery can't come from the startup itself."""
  async with sessions() as session:
    user = await make_user(session, email=f"worker-{uuid4().hex}@example.com", verified=False)
    row = await make_outbox_email(session, user=user)
    await session.commit()
  committed_users.append(user.id)
  return row.id


async def test_the_worker_delivers_an_email_queued_after_startup_and_sigterm_stops_both_loops(
  settings: Settings,
  db_engine: AsyncEngine,
  stub_resend: StubResend,
  committed_users: list[UUID],
) -> None:
  sessions = make_sessionmaker(db_engine)

  async with worker(settings, stub_resend) as process:
    started = await read_until(process, "startup_complete")
    row_id = await queue_after_startup(sessions, committed_users)
    async with sessions() as session:
      address = await session.scalar(
        text("SELECT to_email FROM outbox_emails WHERE id = :id"), {"id": row_id}
      )

    async def sent() -> bool:
      if process.returncode is not None:
        _stdout, stderr = await process.communicate()
        pytest.fail(f"the worker exited with {process.returncode}:\n{stderr.decode()}")
      async with sessions() as session:
        status = await session.scalar(
          text("SELECT status FROM outbox_emails WHERE id = :id"), {"id": row_id}
        )
      return bool(status == "sent")

    # The loop polls every 2 s
    await eventually(sent, timeout_s=5)
    log = "".join(started) + await stop(process)

  assert process.returncode == 0, log
  [startup] = [json.loads(line) for line in started if "startup_complete" in line]
  assert startup.get("mailer") == "resend"
  # The salt rotation ran beside the delivery, and both loops ended on the one signal
  assert "salts_rotated" in "".join(started)
  assert "shutdown_complete" in log
  [(headers, body)] = stub_resend.requests
  assert body["to"] == [address]
  assert body["from"] == SENDER
  assert headers["authorization"] == f"Bearer {FAKE_KEY}"
  assert headers["idempotency-key"] == str(row_id)
  assert address not in log


async def test_the_worker_without_a_key_rotates_the_salts_and_leaves_the_emails_pending(
  settings: Settings,
  db_engine: AsyncEngine,
  stub_resend: StubResend,
  committed_users: list[UUID],
  tmp_path: Path,
  monkeypatch: pytest.MonkeyPatch,
) -> None:
  sessions = make_sessionmaker(db_engine)
  # A cwd outside the repo, so the worker reads no local env file, and with it no real key
  monkeypatch.setattr(integration, "BACKEND_DIR", tmp_path)
  monkeypatch.delenv("RESEND_API_KEY", raising=False)

  # The stub's URL all the same: a key that slipped in would reach the stub, never Resend
  async with entry_point("mieru.worker", settings, RESEND_BASE_URL=stub_resend.url) as process:
    started = await read_until(process, "startup_complete")
    row_id = await queue_after_startup(sessions, committed_users)
    # Longer than one poll of a delivery loop, had one started
    await asyncio.sleep(EMAIL_POLL_S + 1)
    log = "".join(started) + await stop(process)

  assert process.returncode == 0, log
  [startup] = [json.loads(line) for line in started if "startup_complete" in line]
  assert startup.get("mailer") == "none"
  assert "salts_rotated" in "".join(started)
  assert "shutdown_complete" in log
  assert stub_resend.requests == []
  async with sessions() as session:
    row = (
      await session.execute(
        text("SELECT status, attempts, body FROM outbox_emails WHERE id = :id"), {"id": row_id}
      )
    ).one()
  # The link stays readable in Postgres while the row is pending
  assert (row.status, row.attempts) == ("pending", 0)
  assert row.body is not None
