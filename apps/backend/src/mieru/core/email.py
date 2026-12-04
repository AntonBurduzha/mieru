import asyncio
import secrets
from dataclasses import dataclass
from email.message import EmailMessage
from pathlib import Path
from typing import Protocol

import structlog

from mieru.core import clock

log = structlog.get_logger(__name__)


@dataclass(frozen=True)
class Email:
  """One plain-text email to one address."""

  to: str
  subject: str
  text: str


class Mailer(Protocol):
  """Anything that can send an Email: the outbox now, a real provider later."""

  async def send(self, email: Email) -> None: ...


class OutboxMailer:
  """Writes each email to a directory as an .eml file, for local runs and tests."""

  def __init__(self, directory: Path) -> None:
    self.directory = directory

  async def send(self, email: Email) -> None:
    """Write the email as one RFC 5322 file; never log the address."""
    message = EmailMessage()
    message["To"] = email.to
    message["Subject"] = email.subject
    # 8bit, not quoted-printable: the file stays readable, links included
    message.set_content(email.text, cte="8bit")
    # Time first, so a listing is in send order; random last, so two names never clash
    name = f"{clock.now():%Y%m%dT%H%M%S%f}-{secrets.token_hex(4)}.eml"
    await asyncio.to_thread(self._write, name, message.as_bytes())
    log.info("email_written", file=name)

  def _write(self, name: str, content: bytes) -> None:
    self.directory.mkdir(parents=True, exist_ok=True)
    (self.directory / name).write_bytes(content)
