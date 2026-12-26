import asyncio
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from itertools import count
from pathlib import Path
from typing import TYPE_CHECKING
from uuid import uuid4

from clickhouse_connect.driver.asyncclient import AsyncClient
from mmdb_writer import MMDBWriter
from netaddr import IPSet
from sqlalchemy.ext.asyncio import AsyncSession

from mieru.core import clock
from mieru.core.email import Email
from mieru.ingest.stream import StreamEntry
from mieru.models import Organization, Site
from mieru.repositories.organizations import insert_organization
from mieru.repositories.sites import insert_site

if TYPE_CHECKING:
  from mieru.models import Membership, OutboxEmail, User

# Unique names, domains and ids within a test run
_sequence = count(1)

# The columns of the ClickHouse events table, in the order of clickhouse/0001_events.sql
EVENT_COLUMNS = (
  "site_id",
  "timestamp",
  "name",
  "visitor_id",
  "session_id",
  "session_start",
  "hostname",
  "pathname",
  "source",
  "referrer",
  "utm_source",
  "utm_medium",
  "utm_campaign",
  "country",
  "device",
  "browser",
  "os",
  "props",
)


async def make_organization(session: AsyncSession, *, name: str | None = None) -> Organization:
  """An organization; the name is unique unless given."""
  return await insert_organization(session, name or f"Organization {next(_sequence)}")


async def make_site(
  session: AsyncSession,
  *,
  organization: Organization | None = None,
  domain: str | None = None,
  timezone: str = "UTC",
) -> Site:
  """A site, in a new organization unless one is given; the domain is unique unless given."""
  if organization is None:
    organization = await make_organization(session)
  domain = domain or f"site-{next(_sequence)}.test"
  return await insert_site(session, organization.id, domain, timezone)


async def make_user(
  session: AsyncSession,
  *,
  email: str | None = None,
  password: str = "correct horse battery staple",  # noqa: S107 (a test password)
  verified: bool = True,
) -> "User":
  """A user with the password hashed as login expects; verified unless asked otherwise."""
  # Imported here, not at the top: every integration test imports this module
  from mieru.core.security import hash_password
  from mieru.models import User

  now = clock.now()
  user = User(
    email=email or f"user-{next(_sequence)}@example.com",
    # argon2 is slow on purpose, so it runs off the event loop as the service runs it
    password_hash=await asyncio.to_thread(hash_password, password),
    email_verified_at=now if verified else None,
    created_at=now,
  )
  session.add(user)
  await session.flush()
  return user


async def make_membership(
  session: AsyncSession, *, user: "User", organization: Organization, role: str = "owner"
) -> "Membership":
  """The user's membership in the organization."""
  from mieru.models import Membership

  membership = Membership(
    user_id=user.id, organization_id=organization.id, role=role, created_at=clock.now()
  )
  session.add(membership)
  await session.flush()
  return membership


async def make_outbox_email(
  session: AsyncSession,
  *,
  user: "User | None" = None,
  email: Email | None = None,
  now: datetime | None = None,
  expires_at: datetime | None = None,
) -> "OutboxEmail":
  """A pending outbox row, due at now (the clock's unless given), expiring 24 h after now
  unless expires_at is given, for a new unverified user unless one is given; flushed, never
  committed."""
  from mieru.repositories.outbox_emails import insert_outbox_email

  if user is None:
    user = await make_user(session, verified=False)
  if email is None:
    link = "https://app.mieru.example/verify-email?token=" + "f" * 43
    email = Email(
      to=user.email,
      subject="Confirm your email for Mieru",
      text=f"Open this link: {link}",
      html=f'<p><a href="{link}">Confirm your email</a></p>',
    )
  now = now or clock.now()
  if expires_at is None:
    # A verify link's lifetime, as the api queues its emails
    expires_at = now + timedelta(hours=24)
  return await insert_outbox_email(session, user.id, email, now, expires_at=expires_at)


@dataclass
class CapturingMailer:
  """A Mailer that keeps each email in memory, in send order, with its idempotency key."""

  emails: list[Email] = field(default_factory=list)
  keys: list[str] = field(default_factory=list)

  async def send(self, email: Email, *, idempotency_key: str) -> str:
    self.emails.append(email)
    self.keys.append(idempotency_key)
    return f"captured-{len(self.emails)}"


def make_event(site_id: int, **overrides: object) -> dict[str, object]:
  """A page view for the events table, now, in a new session; overrides replace columns."""
  unknown = overrides.keys() - set(EVENT_COLUMNS)
  if unknown:
    raise KeyError(f"not columns of events: {sorted(unknown)}")
  now = clock.now()
  event: dict[str, object] = {
    "site_id": site_id,
    "timestamp": now,
    "name": "pageview",
    "visitor_id": next(_sequence),
    "session_id": next(_sequence),
    "session_start": now,
    "hostname": "example.com",
    "pathname": "/",
    "source": "Direct",
    "referrer": "",
    "utm_source": "",
    "utm_medium": "",
    "utm_campaign": "",
    "country": "ZZ",
    "device": "desktop",
    "browser": "Firefox",
    "os": "Linux",
    "props": {},
  }
  return event | overrides


def page_view(site_id: int, at: datetime, **overrides: object) -> dict[str, object]:
  """A one-view visit at that instant."""
  return make_event(site_id, timestamp=at, session_start=at, **overrides)


async def insert_events(client: AsyncClient, events: Sequence[dict[str, object]]) -> None:
  """Insert the events into ClickHouse in one block, as the writer will."""
  rows = [[event[column] for column in EVENT_COLUMNS] for event in events]
  await client.insert("events", rows, column_names=EVENT_COLUMNS)


async def count_events(client: AsyncClient, site_id: int) -> int:
  """The site's rows in events."""
  # {site_id:UInt32} is a server-side parameter: the value travels apart from the SQL
  result = await client.command(
    "SELECT count() FROM events WHERE site_id = {site_id:UInt32}", parameters={"site_id": site_id}
  )
  assert isinstance(result, int)
  return result


def make_entry(site_id: int, **overrides: object) -> StreamEntry:
  """A stream entry for a page view, now, by a new visitor; overrides replace fields."""
  fields: dict[str, object] = {
    "site_id": site_id,
    "org_id": uuid4(),
    "ts": int(clock.now().timestamp() * 1000),
    "n": "pageview",
    "u": "https://example.com/",
    "r": "",
    "ua": "Mozilla/5.0 (X11; Linux x86_64; rv:140.0) Gecko/20100101 Firefox/140.0",
    "vid": next(_sequence),
    "pvid": None,
    "cc": "ZZ",
    "p": {},
  }
  return StreamEntry.model_validate(fields | overrides)


def make_geoip_db(path: Path, networks: Mapping[str, str]) -> Path:
  """A country database shaped like DB-IP's: IPv6, with IPv4 inside; returns its path.

  Each CIDR in networks maps to {"country": {"iso_code": code}}. The writer stamps the
  build time from time.time(), so a test that freezes time knows the file's build day.
  """
  writer = MMDBWriter(ip_version=6, database_type="DBIP-Country-Lite", ipv4_compatible=True)
  for cidr, code in networks.items():
    writer.insert_network(IPSet([cidr]), {"country": {"iso_code": code}})
  writer.to_db_file(str(path))
  return path
