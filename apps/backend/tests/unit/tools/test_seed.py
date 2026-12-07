"""The seed tool's generator: pure, deterministic, and exactly as many rows as asked."""

from collections import defaultdict
from datetime import UTC, datetime, timedelta

import pytest

from mieru.tools.seed import generate, parse_args
from mieru.writer.enrich import EventRow

SITE_ID = 4242
# Not midnight, so a generator that rounds to whole days shows
END = datetime(2026, 11, 20, 15, 30, 45, tzinfo=UTC)
SESSION_COLUMNS = (
  "session_start",
  "source",
  "referrer",
  "utm_source",
  "utm_medium",
  "utm_campaign",
  "country",
  "device",
  "browser",
  "os",
)


@pytest.fixture(scope="module")
def rows() -> list[EventRow]:
  """1,500 events over 10 days: the size the stats tests use."""
  return generate(SITE_ID, events=1500, days=10, end=END, seed=7)


def by_session(rows: list[EventRow]) -> dict[int, list[EventRow]]:
  sessions: dict[int, list[EventRow]] = defaultdict(list)
  for row in rows:
    sessions[row.session_id].append(row)
  return sessions


@pytest.mark.parametrize(
  ("events", "days"),
  [
    pytest.param(1, 1, id="one"),
    pytest.param(7, 1, id="seven"),
    pytest.param(10, 3, id="ten"),
    pytest.param(1500, 10, id="1500"),
  ],
)
def test_generate_gives_exactly_the_events_asked(events: int, days: int) -> None:
  generated = generate(SITE_ID, events=events, days=days, end=END, seed=1)

  assert len(generated) == events
  assert all(isinstance(row, EventRow) for row in generated)


def test_generate_gives_whole_seconds(rows: list[EventRow]) -> None:
  assert [row for row in rows if row.timestamp.microsecond != 0] == []
  assert [row for row in rows if row.session_start.microsecond != 0] == []


@pytest.mark.parametrize("days", [1, 3, 10])
def test_generate_keeps_every_row_in_the_days_before_end(days: int) -> None:
  generated = generate(SITE_ID, events=300, days=days, end=END, seed=3)
  start = END - timedelta(days=days)

  assert [row.timestamp for row in generated if not start <= row.timestamp < END] == []


def test_generate_gives_every_row_the_site_id(rows: list[EventRow]) -> None:
  assert {row.site_id for row in rows} == {SITE_ID}


def test_the_same_arguments_give_the_same_rows() -> None:
  first = generate(SITE_ID, events=500, days=5, end=END, seed=11)
  second = generate(SITE_ID, events=500, days=5, end=END, seed=11)
  assert first == second


def test_another_seed_gives_other_rows() -> None:
  first = generate(SITE_ID, events=500, days=5, end=END, seed=11)
  other = generate(SITE_ID, events=500, days=5, end=END, seed=12)
  assert first != other


def test_every_row_has_a_session(rows: list[EventRow]) -> None:
  assert [row for row in rows if row.session_id == 0] == []


def test_a_sessions_rows_share_its_start_and_session_columns(rows: list[EventRow]) -> None:
  differing = {
    session_id: column
    for session_id, session_rows in by_session(rows).items()
    for column in SESSION_COLUMNS
    if len({getattr(row, column) for row in session_rows}) > 1
  }
  assert differing == {}


def test_a_session_starts_with_a_page_view_at_its_start(rows: list[EventRow]) -> None:
  wrong = []
  for session_id, session_rows in by_session(rows).items():
    start = session_rows[0].session_start
    first_seen = min(row.timestamp for row in session_rows)
    opened = any(row.name == "pageview" and row.timestamp == start for row in session_rows)
    if first_seen != start or not opened:
      wrong.append(session_id)
  assert wrong == []


def test_a_session_has_1_to_6_page_views(rows: list[EventRow]) -> None:
  counts = [
    sum(row.name == "pageview" for row in session_rows)
    for session_rows in by_session(rows).values()
  ]
  assert [count for count in counts if not 1 <= count <= 6] == []


def test_some_rows_are_signup_events(rows: list[EventRow]) -> None:
  assert any(row.name == "signup" for row in rows)
  assert any(row.name == "pageview" for row in rows)


def test_a_visitor_id_belongs_to_one_utc_day(rows: list[EventRow]) -> None:
  # The id changes with the UTC day, as the real daily salt makes it
  days: dict[int, set[object]] = defaultdict(set)
  for row in rows:
    days[row.visitor_id].add(row.timestamp.astimezone(UTC).date())
  assert {visitor: seen for visitor, seen in days.items() if len(seen) > 1} == {}


def test_parse_args_defaults() -> None:
  args = parse_args(["--site-id", "5"])
  assert (args.site_id, args.events, args.days, args.seed) == (5, 1000, 30, 1)


def test_parse_args_reads_every_option() -> None:
  args = parse_args(
    [
      "--site-id",
      "7",
      "--events",
      "250",
      "--days",
      "4",
      "--seed",
      "9",
      "--end",
      "2026-11-20T15:30:45+00:00",
    ]
  )
  assert (args.site_id, args.events, args.days, args.seed) == (7, 250, 4, 9)
  assert args.end == END


@pytest.mark.parametrize(
  "text",
  [
    pytest.param("2026-11-20T15:30:45", id="no_offset_is_utc"),
    pytest.param("2026-11-20T17:30:45+02:00", id="with_offset"),
  ],
)
def test_parse_args_reads_end_as_an_aware_instant(text: str) -> None:
  args = parse_args(["--site-id", "7", "--end", text])
  assert args.end.tzinfo is not None
  assert args.end == END
