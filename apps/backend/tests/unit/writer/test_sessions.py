"""Session assignment: the pure rule that groups a visitor's events into sessions."""

import hashlib
from datetime import datetime, timedelta
from itertools import accumulate

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from tests.factories import make_entry

from mieru.ingest.stream import StreamEntry
from mieru.writer.batch import BatchEvent, build_batch
from mieru.writer.enrich import EPOCH, to_row
from mieru.writer.sessions import (
  SESSION_GAP_MS,
  SessionRecord,
  assign_sessions,
  session_id,
  session_key,
  session_keys,
)

SITE_ID = 7
OTHER_SITE_ID = 8
VID = 42
MINUTE_MS = 60_000
T = 1_795_262_400_000  # 2026-11-21 12:00:00 UTC, in milliseconds since the epoch
MIDNIGHT = 1_795_305_600_000  # 2026-11-22 00:00:00 UTC
YESTERDAYS_VID, TODAYS_VID = 101, 202  # one visitor's ids under the two salts
SID = 4_242_424_242  # a session id from an earlier batch
PROBE_UA = "MieruPrivacyProbe/1.0"
IPHONE_SAFARI = (
  "Mozilla/5.0 (iPhone; CPU iPhone OS 18_1 like Mac OS X) AppleWebKit/605.1.15"
  " (KHTML, like Gecko) Version/18.1 Mobile/15E148 Safari/604.1"
)
CHROME_MACOS = (
  "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko)"
  " Chrome/131.0.0.0 Safari/537.36"
)
# Differs from make_record's session in every first-touch column
HN_LAUNCH = "https://example.com/?utm_source=hn&utm_medium=social&utm_campaign=launch"


def at(ms: int) -> datetime:
  """The UTC time ms milliseconds after the epoch, as a row holds it"""
  return EPOCH + timedelta(milliseconds=ms)


def stream_id(ms: int, seq: int = 0) -> str:
  """A stream id as Redis makes them: <milliseconds>-<sequence>"""
  return f"{ms}-{seq}"


def events(*entries: tuple[str, StreamEntry]) -> list[BatchEvent]:
  """The batch's events for (stream id, entry) pairs, through build_batch"""
  batch = build_batch([(entry_id, entry.to_fields()) for entry_id, entry in entries])
  return list(batch.events)


def make_record(**overrides: object) -> SessionRecord:
  """A session from Google on an iPhone in Germany; overrides replace fields"""
  fields: dict[str, object] = {
    "sid": SID,
    "start": T,
    "last": T,
    "source": "Google",
    "referrer": "https://www.google.com/",
    "utm_source": "",
    "utm_medium": "",
    "utm_campaign": "",
    "cc": "DE",
    "device": "mobile",
    "browser": "Safari",
    "os": "iOS",
  }
  return SessionRecord.model_validate(fields | overrides)


def hn_entry(**overrides: object) -> StreamEntry:
  """An entry whose own first-touch columns all differ from make_record's"""
  fields: dict[str, object] = {
    "vid": VID,
    "u": HN_LAUNCH,
    "r": "https://news.ycombinator.com/",
    "cc": "NL",
    "ua": CHROME_MACOS,
  }
  return make_entry(SITE_ID, **(fields | overrides))


def hn_record(entry_id: str, ms: int) -> SessionRecord:
  """The record of a session that hn_entry started at ms"""
  return SessionRecord(
    sid=session_id(entry_id),
    start=ms,
    last=ms,
    source="hn",
    referrer="https://news.ycombinator.com/",
    utm_source="hn",
    utm_medium="social",
    utm_campaign="launch",
    country="NL",
    device="desktop",
    browser="Chrome",
    os="macOS",
  )


# The gap, in milliseconds of event time


@pytest.mark.parametrize(
  "gap_ms",
  [0, 10 * MINUTE_MS, 29 * MINUTE_MS + 59_000, 30 * MINUTE_MS - 1],
  ids=["same_ms", "10m", "29m59s", "30m_less_1ms"],
)
def test_a_gap_under_30_minutes_joins_the_session(gap_ms: int) -> None:
  first_id, second_id = stream_id(T), stream_id(T + gap_ms, 1)
  assignment = assign_sessions(
    events(
      (first_id, make_entry(SITE_ID, vid=VID, ts=T)),
      (second_id, make_entry(SITE_ID, vid=VID, ts=T + gap_ms)),
    ),
    {},
  )

  sid = session_id(first_id)
  assert [(row.session_id, row.session_start) for row in assignment.rows] == [(sid, at(T))] * 2
  assert assignment.started == 1
  record = assignment.records[session_key(SITE_ID, VID)]
  assert (record.sid, record.start, record.last) == (sid, T, T + gap_ms)


@pytest.mark.parametrize("gap_ms", [30 * MINUTE_MS, 31 * MINUTE_MS], ids=["30m", "31m"])
def test_a_gap_of_30_minutes_or_more_starts_a_new_session(gap_ms: int) -> None:
  first_id, second_id = stream_id(T), stream_id(T + gap_ms)
  assignment = assign_sessions(
    events(
      (first_id, make_entry(SITE_ID, vid=VID, ts=T)),
      (second_id, make_entry(SITE_ID, vid=VID, ts=T + gap_ms)),
    ),
    {},
  )

  assert [(row.session_id, row.session_start) for row in assignment.rows] == [
    (session_id(first_id), at(T)),
    (session_id(second_id), at(T + gap_ms)),
  ]
  assert assignment.started == 2
  record = assignment.records[session_key(SITE_ID, VID)]
  assert (record.sid, record.start, record.last) == (session_id(second_id), T + gap_ms, T + gap_ms)


def test_a_record_from_redis_is_joined_within_30_minutes_of_its_last_event() -> None:
  key = session_key(SITE_ID, VID)
  # 39 minutes after the session's start, but 29 after its last event
  found = {key: make_record(start=T, last=T + 10 * MINUTE_MS)}
  entry = hn_entry(ts=T + 39 * MINUTE_MS)

  assignment = assign_sessions(events((stream_id(entry.ts), entry)), found)

  assert assignment.rows == (
    to_row(entry).model_copy(
      update={
        "session_id": SID,
        "session_start": at(T),
        "source": "Google",
        "referrer": "https://www.google.com/",
        "utm_source": "",
        "utm_medium": "",
        "utm_campaign": "",
        "country": "DE",
        "device": "mobile",
        "browser": "Safari",
        "os": "iOS",
      }
    ),
  )
  assert dict(assignment.records) == {key: make_record(start=T, last=T + 39 * MINUTE_MS)}
  assert assignment.moved == ()
  assert assignment.started == 0


def test_a_record_from_redis_30_minutes_old_is_not_joined() -> None:
  key = session_key(SITE_ID, VID)
  found = {key: make_record(start=T, last=T)}
  entry = hn_entry(ts=T + 30 * MINUTE_MS)
  entry_id = stream_id(entry.ts)

  assignment = assign_sessions(events((entry_id, entry)), found)

  # A session of its own, with its own first-touch columns
  assert assignment.rows == (
    to_row(entry).model_copy(
      update={"session_id": session_id(entry_id), "session_start": at(entry.ts)}
    ),
  )
  assert dict(assignment.records) == {key: hn_record(entry_id, entry.ts)}
  assert assignment.started == 1


def test_an_earlier_event_joins_and_the_last_event_time_stays() -> None:
  key = session_key(SITE_ID, VID)
  found = {key: make_record(start=T, last=T + 10 * MINUTE_MS)}
  # Two ingest replicas: an event can reach the stream a little out of time order
  entry = make_entry(SITE_ID, vid=VID, ts=T + 9 * MINUTE_MS)

  assignment = assign_sessions(events((stream_id(entry.ts), entry)), found)

  assert assignment.rows[0].session_id == SID
  assert assignment.records[key].last == T + 10 * MINUTE_MS


# First touch, visitors and sites, stream order


def test_later_events_carry_the_first_events_session_and_first_touch() -> None:
  first = make_entry(
    SITE_ID,
    vid=VID,
    ts=T,
    u="https://www.example.com/?utm_source=hn&utm_medium=social&utm_campaign=launch",
    r="https://news.ycombinator.com/",
    cc="DE",
    ua=IPHONE_SAFARI,
  )
  second = make_entry(
    SITE_ID,
    vid=VID,
    ts=T + 5 * MINUTE_MS,
    u="https://example.com/pricing",
    cc="NL",
    ua=CHROME_MACOS,
  )
  third = make_entry(
    SITE_ID,
    vid=VID,
    ts=T + 9 * MINUTE_MS,
    n="signup",
    u="https://example.com/pricing",
    r="https://www.google.com/",
    p={"plan": "pro"},
  )
  first_id = stream_id(T)

  assignment = assign_sessions(
    events((first_id, first), (stream_id(second.ts), second), (stream_id(third.ts), third)),
    {},
  )

  # The session's columns come from the first event; timestamp, name, visitor, host, path
  # and props stay each event's own
  session: dict[str, object] = {
    "session_id": session_id(first_id),
    "session_start": at(T),
    "source": "hn",
    "referrer": "https://news.ycombinator.com/",
    "utm_source": "hn",
    "utm_medium": "social",
    "utm_campaign": "launch",
    "country": "DE",
    "device": "mobile",
    "browser": "Safari",
    "os": "iOS",
  }
  assert assignment.rows == tuple(
    to_row(entry).model_copy(update=session) for entry in (first, second, third)
  )
  assert dict(assignment.records) == {
    session_key(SITE_ID, VID): SessionRecord(
      sid=session_id(first_id),
      start=T,
      last=T + 9 * MINUTE_MS,
      source="hn",
      referrer="https://news.ycombinator.com/",
      utm_source="hn",
      utm_medium="social",
      utm_campaign="launch",
      country="DE",
      device="mobile",
      browser="Safari",
      os="iOS",
    )
  }
  assert assignment.started == 1


def test_visitors_stay_apart() -> None:
  ids = [stream_id(T), stream_id(T, 1), stream_id(T + MINUTE_MS)]
  assignment = assign_sessions(
    events(
      (ids[0], make_entry(SITE_ID, vid=1, ts=T)),
      (ids[1], make_entry(SITE_ID, vid=2, ts=T)),
      (ids[2], make_entry(SITE_ID, vid=1, ts=T + MINUTE_MS)),
    ),
    {},
  )

  assert [row.session_id for row in assignment.rows] == [
    session_id(ids[0]),
    session_id(ids[1]),
    session_id(ids[0]),
  ]
  assert assignment.started == 2
  assert set(assignment.records) == {session_key(SITE_ID, 1), session_key(SITE_ID, 2)}


def test_sites_stay_apart() -> None:
  # The same visitor id on two sites: the record of one site is no session of the other
  found = {session_key(SITE_ID, VID): make_record(start=T, last=T)}
  other_id = stream_id(T + MINUTE_MS)
  assignment = assign_sessions(
    events(
      (other_id, make_entry(OTHER_SITE_ID, vid=VID, ts=T + MINUTE_MS)),
      (stream_id(T + MINUTE_MS, 1), make_entry(SITE_ID, vid=VID, ts=T + MINUTE_MS)),
    ),
    found,
  )

  assert [row.session_id for row in assignment.rows] == [session_id(other_id), SID]
  assert assignment.started == 1
  assert set(assignment.records) == {session_key(OTHER_SITE_ID, VID), session_key(SITE_ID, VID)}


def test_a_batch_is_assigned_in_stream_order() -> None:
  # 20 and 25 minutes apart: one session, though the third event is 45 minutes after the
  # first; then 45 minutes of silence, and a second session of two events
  times = [T, T + 20 * MINUTE_MS, T + 45 * MINUTE_MS, T + 90 * MINUTE_MS, T + 100 * MINUTE_MS]
  ids = [stream_id(ms) for ms in times]
  assignment = assign_sessions(
    events(
      *[
        (entry_id, make_entry(SITE_ID, vid=VID, ts=ms))
        for entry_id, ms in zip(ids, times, strict=True)
      ]
    ),
    {},
  )

  first, second = session_id(ids[0]), session_id(ids[3])
  assert [(row.session_id, row.session_start) for row in assignment.rows] == [
    (first, at(times[0])),
    (first, at(times[0])),
    (first, at(times[0])),
    (second, at(times[3])),
    (second, at(times[3])),
  ]
  assert [row.timestamp for row in assignment.rows] == [at(ms) for ms in times]
  assert assignment.started == 2
  record = assignment.records[session_key(SITE_ID, VID)]
  assert (record.sid, record.start, record.last) == (second, times[3], times[4])


@settings(derandomize=True)
@given(
  gaps=st.lists(
    st.one_of(
      st.integers(min_value=0, max_value=2 * SESSION_GAP_MS),
      st.sampled_from([SESSION_GAP_MS - 1, SESSION_GAP_MS, SESSION_GAP_MS + 1]),
    ),
    max_size=30,
  )
)
def test_sessions_split_exactly_where_the_gap_is_30_minutes_or_more(gaps: list[int]) -> None:
  times = list(accumulate(gaps, initial=T))
  row = to_row(make_entry(SITE_ID, vid=VID, ts=T))
  batch = [
    BatchEvent(
      entry_id=stream_id(ms, n),
      previous_visitor_id=None,
      row=row.model_copy(update={"timestamp": at(ms)}),
    )
    for n, ms in enumerate(times)
  ]

  assignment = assign_sessions(batch, {})

  # A session starts at the first event and at each one after a gap of 30 minutes or more;
  # every event belongs to the latest session started at or before it
  openers = [0] + [n for n in range(1, len(times)) if times[n] - times[n - 1] >= 30 * MINUTE_MS]
  expected: list[tuple[int, datetime]] = []
  for n in range(len(times)):
    opener = max(start for start in openers if start <= n)
    expected.append((session_id(batch[opener].entry_id), at(times[opener])))
  assert [(row.session_id, row.session_start) for row in assignment.rows] == expected
  assert assignment.started == len(openers)


# Midnight: the visitor's id changes, and pvid carries yesterday's


def test_midnight_an_event_joins_the_live_session_under_yesterdays_id() -> None:
  yesterdays_key, todays_key = (
    session_key(SITE_ID, YESTERDAYS_VID),
    session_key(SITE_ID, TODAYS_VID),
  )
  found = {
    yesterdays_key: make_record(start=MIDNIGHT - 10 * MINUTE_MS, last=MIDNIGHT - 2 * MINUTE_MS)
  }
  entry = hn_entry(vid=TODAYS_VID, pvid=YESTERDAYS_VID, ts=MIDNIGHT + 3 * MINUTE_MS)

  assignment = assign_sessions(events((stream_id(entry.ts), entry)), found)

  row = assignment.rows[0]
  assert (row.session_id, row.session_start, row.visitor_id) == (
    SID,
    at(MIDNIGHT - 10 * MINUTE_MS),
    TODAYS_VID,
  )
  assert (row.source, row.country, row.device) == ("Google", "DE", "mobile")
  # The session moves to today's key, and yesterday's is deleted
  assert dict(assignment.records) == {
    todays_key: make_record(start=MIDNIGHT - 10 * MINUTE_MS, last=MIDNIGHT + 3 * MINUTE_MS)
  }
  assert assignment.moved == (yesterdays_key,)
  assert assignment.started == 0


def test_midnight_a_record_under_todays_id_wins() -> None:
  yesterdays_key, todays_key = (
    session_key(SITE_ID, YESTERDAYS_VID),
    session_key(SITE_ID, TODAYS_VID),
  )
  todays_sid = SID + 1
  found = {
    yesterdays_key: make_record(start=MIDNIGHT - 10 * MINUTE_MS, last=MIDNIGHT - MINUTE_MS),
    todays_key: make_record(sid=todays_sid, start=MIDNIGHT + MINUTE_MS, last=MIDNIGHT + MINUTE_MS),
  }
  entry = make_entry(SITE_ID, vid=TODAYS_VID, pvid=YESTERDAYS_VID, ts=MIDNIGHT + 2 * MINUTE_MS)

  assignment = assign_sessions(events((stream_id(entry.ts), entry)), found)

  assert (assignment.rows[0].session_id, assignment.rows[0].session_start) == (
    todays_sid,
    at(MIDNIGHT + MINUTE_MS),
  )
  assert dict(assignment.records) == {
    todays_key: make_record(
      sid=todays_sid, start=MIDNIGHT + MINUTE_MS, last=MIDNIGHT + 2 * MINUTE_MS
    )
  }
  assert assignment.moved == ()


def test_midnight_without_pvid_a_new_session_starts() -> None:
  # Yesterday's salt was missing, so ingest sent no pvid: yesterday's session can't be found
  found = {session_key(SITE_ID, YESTERDAYS_VID): make_record(last=MIDNIGHT - MINUTE_MS)}
  entry = hn_entry(vid=TODAYS_VID, pvid=None, ts=MIDNIGHT + MINUTE_MS)
  entry_id = stream_id(entry.ts)

  assignment = assign_sessions(events((entry_id, entry)), found)

  assert assignment.rows[0].session_id == session_id(entry_id)
  assert dict(assignment.records) == {
    session_key(SITE_ID, TODAYS_VID): hn_record(entry_id, entry.ts)
  }
  assert assignment.moved == ()
  assert assignment.started == 1


def test_midnight_a_session_under_yesterdays_id_30_minutes_old_is_not_joined() -> None:
  found = {
    session_key(SITE_ID, YESTERDAYS_VID): make_record(
      start=MIDNIGHT - 40 * MINUTE_MS, last=MIDNIGHT - 30 * MINUTE_MS
    )
  }
  entry = hn_entry(vid=TODAYS_VID, pvid=YESTERDAYS_VID, ts=MIDNIGHT)
  entry_id = stream_id(entry.ts)

  assignment = assign_sessions(events((entry_id, entry)), found)

  assert assignment.rows[0].session_id == session_id(entry_id)
  assert assignment.records[session_key(SITE_ID, TODAYS_VID)] == hn_record(entry_id, entry.ts)
  assert assignment.started == 1


def test_midnight_within_one_batch_the_session_carries_over() -> None:
  before_id, after_id = stream_id(MIDNIGHT - MINUTE_MS), stream_id(MIDNIGHT + MINUTE_MS)
  assignment = assign_sessions(
    events(
      (before_id, make_entry(SITE_ID, vid=YESTERDAYS_VID, ts=MIDNIGHT - MINUTE_MS)),
      (
        after_id,
        make_entry(SITE_ID, vid=TODAYS_VID, pvid=YESTERDAYS_VID, ts=MIDNIGHT + MINUTE_MS),
      ),
    ),
    {},
  )

  sid = session_id(before_id)
  assert [(row.session_id, row.session_start) for row in assignment.rows] == [
    (sid, at(MIDNIGHT - MINUTE_MS))
  ] * 2
  record = assignment.records[session_key(SITE_ID, TODAYS_VID)]
  assert (record.sid, record.start, record.last) == (
    sid,
    MIDNIGHT - MINUTE_MS,
    MIDNIGHT + MINUTE_MS,
  )
  assert assignment.started == 1


# Keys, ids and records


def test_session_keys_names_each_vid_and_pvid_key_once_in_order() -> None:
  batch = events(
    ("1-0", make_entry(SITE_ID, vid=1)),
    ("1-1", make_entry(SITE_ID, vid=2, pvid=1)),
    ("1-2", make_entry(SITE_ID, vid=1)),
    ("1-3", make_entry(OTHER_SITE_ID, vid=3, pvid=9)),
  )
  assert session_keys(batch) == ["sess:7:1", "sess:7:2", "sess:8:3", "sess:8:9"]
  assert session_key(SITE_ID, VID) == "sess:7:42"


def test_session_id_is_the_entry_ids_blake2b_digest_in_63_bits() -> None:
  digest = hashlib.blake2b(b"1795264205250-0", digest_size=8).digest()
  assert session_id("1795264205250-0") == int.from_bytes(digest, "big") >> 1


def test_distinct_entry_ids_give_distinct_session_ids() -> None:
  ids = [stream_id(T + n // 4, n % 4) for n in range(1000)]
  assert len({session_id(entry_id) for entry_id in ids}) == 1000


@settings(derandomize=True)
@given(ms=st.integers(min_value=0, max_value=2**48), seq=st.integers(min_value=0, max_value=2**20))
def test_a_session_id_fits_a_signed_64_bit_integer(ms: int, seq: int) -> None:
  entry_id = stream_id(ms, seq)
  assert 0 <= session_id(entry_id) < 2**63
  # Derived, not drawn: a retried batch gets the ids its first try had
  assert session_id(entry_id) == session_id(stream_id(ms, seq))


def test_a_record_round_trips_through_its_fields() -> None:
  record = make_record(
    sid=2**63 - 1,
    start=T,
    last=T + 1,
    referrer="https://www.google.com/search?q=café",
    utm_source="hn",
  )

  fields = record.to_fields()

  assert set(fields) == {
    "sid",
    "start",
    "last",
    "source",
    "referrer",
    "utm_source",
    "utm_medium",
    "utm_campaign",
    "cc",
    "device",
    "browser",
    "os",
  }
  assert (fields["sid"], fields["start"], fields["last"]) == (
    str(2**63 - 1),
    str(T),
    str(T + 1),
  )
  assert SessionRecord.from_fields(fields) == record


def test_a_record_holds_no_user_agent_and_no_org_id() -> None:
  entry = make_entry(SITE_ID, vid=VID, ts=T, ua=PROBE_UA)

  assignment = assign_sessions(events((stream_id(T), entry)), {})

  fields = assignment.records[session_key(SITE_ID, VID)].to_fields()
  assert PROBE_UA not in str(fields)
  assert str(entry.org_id) not in str(fields)
