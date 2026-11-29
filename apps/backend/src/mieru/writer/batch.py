from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from mieru.ingest.stream import StreamEntry
from mieru.writer.enrich import EventRow, to_row

# A stream id and the entry's fields, as XREADGROUP returns them
RawEntry = tuple[str, Mapping[str, str]]

MAX_BACKOFF_S = 30.0


@dataclass(frozen=True, slots=True)
class BatchEvent:
  """One entry that parsed: its stream id, yesterday's visitor id, and its row."""

  entry_id: str
  previous_visitor_id: int | None  # the entry's pvid, for sessions across midnight
  row: EventRow  # the session columns are placeholders until assign_sessions


@dataclass(frozen=True, slots=True)
class Batch:
  """What one read from the stream becomes. Never empty."""

  ids: tuple[str, ...]  # every entry read, valid or not, in stream order
  events: tuple[BatchEvent, ...]  # the entries that parsed, in stream order
  invalid: tuple[tuple[str, str], ...]  # (id, error type) of each entry that didn't parse

  @property
  def rows(self) -> tuple[EventRow, ...]:
    """Each event's own row, before sessions."""
    return tuple(event.row for event in self.events)

  @property
  def token(self) -> str:
    """The insert's dedup token. The same entries always give the same token."""
    return f"{self.ids[0]}:{self.ids[-1]}"


def build_batch(entries: Sequence[RawEntry]) -> Batch:
  """Turn the entries into events. One that doesn't parse is set aside instead."""
  events: list[BatchEvent] = []
  invalid: list[tuple[str, str]] = []
  for entry_id, fields in entries:
    try:
      entry = StreamEntry.from_fields(fields)
      events.append(
        BatchEvent(entry_id=entry_id, previous_visitor_id=entry.pvid, row=to_row(entry))
      )
    except Exception as exc:
      # The fields hold the user agent, so only the error's type is kept
      invalid.append((entry_id, type(exc).__name__))
  return Batch(
    ids=tuple(entry_id for entry_id, _fields in entries),
    events=tuple(events),
    invalid=tuple(invalid),
  )


def backoff_s(failures: int) -> float:
  """Seconds to wait after this many failures in a row: 1, 2, 4 ... up to 30."""
  return min(MAX_BACKOFF_S, 2.0 ** (failures - 1))
