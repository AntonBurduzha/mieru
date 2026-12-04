"""The dev outbox: one RFC 5322 .eml file per email, and no address in the logs."""

from email import policy
from email.message import EmailMessage
from email.parser import BytesParser
from pathlib import Path

from structlog.testing import capture_logs

from mieru.core.email import Email, Mailer, OutboxMailer

LINK = "https://mieru.example/verify-email?token=" + "t" * 43


def welcome(to: str = "ana@example.com") -> Email:
  return Email(to=to, subject="Confirm your email", text=f"Open this link to confirm:\n{LINK}\n")


def read(path: Path) -> EmailMessage:
  return BytesParser(_class=EmailMessage, policy=policy.default).parsebytes(path.read_bytes())


def files_in(directory: Path) -> list[Path]:
  return sorted(directory.iterdir())


async def test_outbox_mailer_writes_one_eml_with_to_subject_and_body(tmp_path: Path) -> None:
  mailer: Mailer = OutboxMailer(tmp_path)

  await mailer.send(welcome())

  [path] = files_in(tmp_path)
  assert path.suffix == ".eml"
  message = read(path)
  assert message.defects == []
  assert message["To"] == "ana@example.com"
  assert message["Subject"] == "Confirm your email"
  part = message.get_body(preferencelist=("plain",))
  assert isinstance(part, EmailMessage)
  assert part.get_content() == f"Open this link to confirm:\n{LINK}\n"


async def test_outbox_mailer_creates_its_directory(tmp_path: Path) -> None:
  directory = tmp_path / "missing" / "outbox"

  await OutboxMailer(directory).send(welcome())

  assert [path.suffix for path in files_in(directory)] == [".eml"]


async def test_outbox_mailer_keeps_each_email_in_its_own_file(tmp_path: Path) -> None:
  mailer = OutboxMailer(tmp_path)

  await mailer.send(welcome())
  await mailer.send(welcome())
  await mailer.send(welcome("bo@example.com"))

  paths = files_in(tmp_path)
  assert {path.suffix for path in paths} == {".eml"}
  recipients = sorted(str(read(path)["To"]) for path in paths)
  assert recipients == ["ana@example.com", "ana@example.com", "bo@example.com"]


async def test_outbox_mailer_logs_email_written_without_the_address(tmp_path: Path) -> None:
  address = "kateryna.probe@example.com"

  with capture_logs() as logs:
    await OutboxMailer(tmp_path).send(welcome(address))

  assert "email_written" in [entry["event"] for entry in logs]
  assert [entry for entry in logs if any(address in str(value) for value in entry.values())] == []
