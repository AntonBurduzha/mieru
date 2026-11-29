"""Sessions: a visitor's events less than 30 minutes apart share one id.

The design: docs/architecture/write-path.md, "What `writer` does per batch", step 4.
"""

import hashlib
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import timedelta
from typing import Self

from pydantic import BaseModel, ConfigDict, ValidationError
from redis.asyncio import Redis
from redis.asyncio.client import Pipeline
from redis.typing import EncodableT, FieldT

from mieru.writer.batch import BatchEvent
from mieru.writer.enrich import EPOCH, EventRow

# A gap of this much event time or more ends a session
SESSION_GAP_MS = 30 * 60 * 1000
# Wall-clock time from the write. Four times the gap, so the expiry only cleans up: a
# writer up to 90 minutes behind its stream still finds the records it needs
SESSION_TTL_S = 2 * 60 * 60

MILLISECOND = timedelta(milliseconds=1)


class SessionRecord(BaseModel):
  """A live session as Redis keeps it: its id, its times and its first-touch attributes."""

  model_config = ConfigDict(frozen=True)

  sid: int
  start: int  # the first event's time, in milliseconds since the epoch
  last: int  # the latest event's time, in milliseconds since the epoch
  source: str
  referrer: str
  utm_source: str
  utm_medium: str
  utm_campaign: str
  cc: str
  device: str
  browser: str
  os: str

  def to_fields(self) -> dict[str, str]:
    """The record as a Redis hash stores it: every value a string."""
    return {name: str(value) for name, value in self.model_dump().items()}

  @classmethod
  def from_fields(cls, fields: Mapping[str, str] | Mapping[bytes | str, bytes | str]) -> Self:
    """The inverse of to_fields: Pydantic turns the numbers back into ints."""
    # The second type is how redis types HGETALL; with decode_responses every value is a str
    return cls.model_validate(fields)


@dataclass(frozen=True, slots=True)
class Assignment:
  """A batch with its sessions: the rows to insert, and the records to store with the ack."""

  rows: tuple[EventRow, ...]
  records: Mapping[str, SessionRecord]  # key to record: every session the batch wrote to
  moved: tuple[str, ...]  # yesterday's keys whose sessions moved to today's id, to delete
  started: int  # the sessions this batch started


def session_key(site_id: int, visitor_id: int) -> str:
  """The Redis key of a visitor's live session on a site."""
  return f"sess:{site_id}:{visitor_id}"


def session_id(entry_id: str) -> int:
  """The id of the session that this stream entry starts: 63 bits of its BLAKE2b digest.

  Derived, not random, so a retried batch gives its new sessions the ids of its first try.
  """
  digest = hashlib.blake2b(entry_id.encode(), digest_size=8).digest()
  # One bit less, so the id fits a signed 64-bit integer too
  return int.from_bytes(digest, "big") >> 1


def session_keys(events: Sequence[BatchEvent]) -> list[str]:
  """Every key the batch may read: each event's today's and yesterday's, once, in order."""
  keys: dict[str, None] = {}  # a dict keeps insertion order, a set doesn't
  for event in events:
    keys[session_key(event.row.site_id, event.row.visitor_id)] = None
    if event.previous_visitor_id is not None:
      keys[session_key(event.row.site_id, event.previous_visitor_id)] = None
  return list(keys)


def assign_sessions(events: Sequence[BatchEvent], found: Mapping[str, SessionRecord]) -> Assignment:
  """Give each event its session, from the records found in Redis and earlier events."""
  live = dict(found)
  written: dict[str, None] = {}
  moved: dict[str, None] = {}
  rows: list[EventRow] = []
  started = 0
  for event in events:
    row = event.row
    ts = (row.timestamp - EPOCH) // MILLISECOND
    key = session_key(row.site_id, row.visitor_id)
    # Today's id first; after midnight the session may still be under yesterday's
    candidate_key = key
    if key not in live and event.previous_visitor_id is not None:
      candidate_key = session_key(row.site_id, event.previous_visitor_id)
    candidate = live.get(candidate_key)
    if candidate is not None and ts - candidate.last < SESSION_GAP_MS:
      record = candidate.model_copy(update={"last": max(candidate.last, ts)})
      if candidate_key != key:
        # The session moves to today's id; yesterday's key goes
        del live[candidate_key]
        written.pop(candidate_key, None)
        moved[candidate_key] = None
    else:
      record = start_session(event.entry_id, row, ts)
      started += 1
    live[key] = record
    written[key] = None
    moved.pop(key, None)
    rows.append(with_session(row, record))
  return Assignment(
    rows=tuple(rows),
    records={key: live[key] for key in written},
    moved=tuple(moved),
    started=started,
  )


def start_session(entry_id: str, row: EventRow, ts: int) -> SessionRecord:
  """A new session at this event, with the event's own first-touch attributes."""
  return SessionRecord(
    sid=session_id(entry_id),
    start=ts,
    last=ts,
    source=row.source,
    referrer=row.referrer,
    utm_source=row.utm_source,
    utm_medium=row.utm_medium,
    utm_campaign=row.utm_campaign,
    cc=row.country,
    device=row.device,
    browser=row.browser,
    os=row.os,
  )


def with_session(row: EventRow, record: SessionRecord) -> EventRow:
  """The row with its session's id, start and first-touch attributes."""
  return row.model_copy(
    update={
      "session_id": record.sid,
      "session_start": EPOCH + timedelta(milliseconds=record.start),
      "source": record.source,
      "referrer": record.referrer,
      "utm_source": record.utm_source,
      "utm_medium": record.utm_medium,
      "utm_campaign": record.utm_campaign,
      "country": record.cc,
      "device": record.device,
      "browser": record.browser,
      "os": record.os,
    }
  )


async def load_sessions(redis: Redis, keys: Sequence[str]) -> dict[str, SessionRecord]:
  """The records under the keys, read in one round trip. A missing key is left out."""
  if not keys:
    return {}
  async with redis.pipeline(transaction=False) as pipe:
    for key in keys:
      pipe.hgetall(key)
    replies = await pipe.execute()
  found: dict[str, SessionRecord] = {}
  for key, fields in zip(keys, replies, strict=True):
    if not fields:
      continue
    try:
      found[key] = SessionRecord.from_fields(fields)
    except ValidationError:
      # Counts as no record, so a new session starts. Not logged: the key holds a visitor id
      continue
  return found


def store_sessions(pipe: Pipeline, assignment: Assignment) -> None:
  """Queue the batch's records, each with a fresh expiry, and delete the moved keys."""
  for key, record in assignment.records.items():
    # hset is typed for a mapping of its own key and value types, so copy into one
    mapping: dict[FieldT, EncodableT] = {name: value for name, value in record.to_fields().items()}
    pipe.hset(key, mapping=mapping)
    pipe.expire(key, SESSION_TTL_S)
  if assignment.moved:
    pipe.delete(*assignment.moved)
