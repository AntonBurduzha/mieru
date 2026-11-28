---
id: T14
title: Sessions
mode: agent
status: build
features: [I4]
depends: [T13]
branch: t14-sessions
---

# T14 Sessions

## Goal
The writer groups each visitor's events into sessions: a gap of 30 minutes or more starts a new one, and midnight UTC doesn't split one. Every event carries its session's id, start and first-touch attributes, and ClickHouse keeps one row per session in `sessions`, the basis for visits, bounce rate, duration and entry and exit pages (read in T18). A writer killed between its insert and its acknowledgement loses nothing and counts nothing twice, in `events` or `sessions`.

## Context to read
- `docs/architecture/write-path.md`: "What `writer` does per batch" (step 4), "Delivery guarantees"
- `docs/architecture/data-model.md`: "ClickHouse (events)" (the sessions sketch), "Redis keys"; `docs/architecture/decisions.md` rows 5 (sessions as a materialized view) and 7 (at-least-once and the token)
- `docs/architecture/privacy.md`: "Sessions across midnight", "What is stored where"
- `docs/conventions.md` sections 2, 5 (the session record, session ids), 6.3, 6.4, 6.5
- Patterns, under `apps/backend/`: `src/mieru/ingest/stream.py` (a Redis model with `to_fields`/`from_fields`), `src/mieru/writer/batch.py` and `enrich.py` (pure steps), `src/mieru/writer/consumer.py` (`run_once`, `acknowledge`), `tests/integration/writer/test_main.py` (the writer as a subprocess)

## Scope
- **In:** session assignment in the writer and its Redis records; the midnight hand-over through `pvid`; first-touch attributes on every event of a session; `sessions` and `sessions_mv`; the writer crash test behind `WRITER_TEST_CRASH_AFTER_INSERT`.
- **Out:** reading sessions: visits, bounce rate, duration, entry and exit pages (T18); sessions for rows stored before T14 (`session_id = 0`, no backfill); milliseconds in ClickHouse's `timestamp`, so entry and exit pages tie within one second; the deploy drill (T15); the privacy test (T26).
- **Changed on purpose:**
  - `tests/integration/tools/test_ch_migrate.py`: the expected files, tables and "up to date" line gain `0002_sessions` and `0003_sessions_mv`, because the repo gains them.
  - `tests/integration/writer/test_consumer.py::test_entries_are_stored_and_removed_from_redis`: `session_id` is `session_id(<the entry's stream id>)`, no longer `0`.
  - `tests/unit/contracts/test_stream_entry.py`: the row goes through `assign_sessions` with no records, so its `session_id` is `session_id("1795264205250-0")`.
  - `tests/unit/writer/test_enrich.py::test_no_session_yet` stays: `to_row` still leaves the placeholders, which `assign_sessions` replaces.
- **Files allowed to change:**
  - `apps/backend/clickhouse/`: new `0002_sessions.sql`, `0003_sessions_mv.sql`
  - `apps/backend/src/mieru/writer/`: new `sessions.py`; changed `batch.py`, `consumer.py`, `__main__.py`; comments only in `enrich.py`
  - `.env.example` (the `WRITER_TEST_CRASH_AFTER_INSERT` comment)
  - Tests, under `apps/backend/tests/`: new `unit/writer/test_sessions.py`, `integration/writer/test_sessions.py`, `integration/clickhouse/test_sessions_schema.py`; new tests in `unit/writer/test_batch.py` and `integration/writer/test_main.py`; the changes above; `e2e/test_pipeline.py`; `factories.py`
  - Docs: `docs/architecture/{write-path,data-model,privacy,decisions}.md`, `docs/conventions.md` (sections 1, 5, 6.5)

## Interfaces
- **The rule** (`assign_sessions`, pure), for each event in stream order:
  - The candidate is the record under `sess:{site_id}:{vid}`, else the one under `sess:{site_id}:{pvid}` when `pvid` is set. Records come from Redis and from earlier events of the same batch.
  - The event joins it when `ts - last < SESSION_GAP_MS`, and `last` becomes `max(last, ts)`. Otherwise it starts a session: `sid = session_id(entry_id)`, `start = last = ts`, and the first-touch attributes of its own row.
  - A session found under `pvid` moves to today's key: it is written under `vid`, and the `pvid` key is deleted.
  - Each row takes its session's `session_id`, `session_start`, `source`, `referrer`, `utm_*`, `country`, `device`, `browser` and `os`. `visitor_id`, `timestamp`, `name`, `hostname`, `pathname` and `props` stay the event's own.
- **`mieru.writer.sessions`:**
  - `SESSION_GAP_MS = 30 * 60 * 1000`, `SESSION_TTL_S = 30 * 60`; `session_key(site_id, visitor_id) -> str`.
  - `session_id(entry_id: str) -> int`: the 8-byte BLAKE2b digest of the id, read big-endian, shifted right by 1. It fits a signed 64-bit integer, and the same entry always gives the same id.
  - `SessionRecord` (Pydantic, frozen): `sid: int`, `start: int`, `last: int` (ms since the epoch), and `source`, `referrer`, `utm_source`, `utm_medium`, `utm_campaign`, `cc`, `device`, `browser`, `os` (`str`); `to_fields() -> dict[str, str]`, `from_fields(fields) -> Self`.
  - `Assignment` (frozen dataclass): `rows: tuple[EventRow, ...]`; `records: Mapping[str, SessionRecord]` (every key the batch touched); `moved: tuple[str, ...]` (yesterday's keys to delete); `started: int`.
  - `session_keys(events) -> list[str]`: each event's `vid` and `pvid` key, once each, in order. `assign_sessions(events: Sequence[BatchEvent], found: Mapping[str, SessionRecord]) -> Assignment`.
  - `load_sessions(redis, keys) -> dict[str, SessionRecord]`: one pipeline of `HGETALL` without `MULTI`. An empty hash, or one that doesn't parse, counts as no record and isn't logged: its key holds a visitor id.
  - `store_sessions(pipe, assignment) -> None`: queues `HSET` and `EXPIRE <key> SESSION_TTL_S` for each record, and `DEL` for each moved key.
- **`mieru.writer.batch`:** `BatchEvent(entry_id: str, previous_visitor_id: int | None, row: EventRow)`, frozen. `Batch.events: tuple[BatchEvent, ...]` holds the entries that parsed; `Batch.rows` becomes a property over them.
- **The cycle** (`consumer.run_once`): read, `build_batch`, `load_sessions(redis, session_keys(batch.events))`, `assign_sessions`, insert `assignment.rows` with the batch's token, then `acknowledge(redis, ids, assignment)`: one `MULTI` with `store_sessions`, `XACK` and `XDEL`. The records are read before the insert and written only with the ack, so a retry starts from the state the first try saw and, with ids from entry ids, builds the same rows. `batch_inserted` gains `new_sessions`.
- **Crash test:** `run_once` and `run_forever` take `crash_after_insert: bool = False`; `__main__` passes `settings.writer_test_crash_after_insert` (exists since T01, refused when `ENV=prod`). When set, right after its insert the writer logs a warning `crash_after_insert` (`rows`) and sends itself `SIGKILL`: no ack, no records, no cleanup.
- **ClickHouse**, one statement per file:
  - `0002_sessions.sql`: `CREATE TABLE IF NOT EXISTS sessions` with `site_id UInt32`, `session_start DateTime('UTC')`, `session_id UInt64`, `visitor_id SimpleAggregateFunction(any, UInt64)`, `last_seen SimpleAggregateFunction(max, DateTime('UTC'))`, `pageviews` and `events` as `SimpleAggregateFunction(sum, UInt64)`, `entry_page AggregateFunction(argMin, String, DateTime('UTC'))`, `exit_page AggregateFunction(argMax, String, DateTime('UTC'))`, then `source`, `referrer`, `utm_source`, `utm_medium`, `utm_campaign`, `country`, `device`, `browser`, `os` as `SimpleAggregateFunction(any, <the events type>)`; `ENGINE = AggregatingMergeTree PARTITION BY toYYYYMM(session_start) ORDER BY (site_id, session_start, session_id) SETTINGS non_replicated_deduplication_window = 1000`.
  - `0003_sessions_mv.sql`: `CREATE MATERIALIZED VIEW IF NOT EXISTS sessions_mv TO sessions AS SELECT site_id, session_start, session_id, any(visitor_id) AS visitor_id, max(timestamp) AS last_seen, countIf(name = 'pageview') AS pageviews, count() AS events, argMinStateIf(pathname, timestamp, name = 'pageview') AS entry_page, argMaxStateIf(pathname, timestamp, name = 'pageview') AS exit_page, any(<each attribute>) FROM events WHERE session_id != 0 GROUP BY site_id, session_start, session_id`.
  - The window on `sessions` matters: ClickHouse 26.8 sends a retried block on to the view (`deduplicate_blocks_in_dependent_materialized_views = 1`), and only the target's own window drops it there. The `WHERE` keeps out rows from a writer older than T14 (one still running during a deploy's migration, or a rollback).
- No new settings; the stream entry doesn't change.

## Acceptance criteria
1. Events of one visitor 29:59 apart share a session; 30:00 or 31:00 starts a new one. Later events carry the first event's session id, start and first-touch attributes. Visitors and sites stay apart, and a batch with several events of one visitor is assigned in order. Session ids are 63-bit and stable per entry id; a record round-trips through its fields and holds no user agent. (auto: `uv run --directory apps/backend pytest tests/unit/writer/test_sessions.py tests/unit/writer/test_batch.py tests/unit/contracts`)
2. With no record under today's id, an event joins a live session under yesterday's id. The session moves to today's key, and yesterday's key is deleted. A record under today's id wins, and with no `pvid` a new session starts. (auto: `uv run --directory apps/backend pytest tests/unit/writer/test_sessions.py tests/integration/writer/test_sessions.py -k midnight`)
3. Through `run_once` with real Redis and ClickHouse: events less than 30 minutes apart are one session, a 31-minute gap makes two, and a session crossing midnight stays one. A session continues across batches. A record's `TTL` is between 1 and 1800. A failed insert writes no records, and its retry stores the rows with their sessions. (auto: `uv run --directory apps/backend pytest tests/integration/writer/test_sessions.py tests/integration/writer/test_consumer.py`)
4. `sessions` has the columns, engine, keys and window above. Events of one session inserted in several blocks read back as one session with the right page views, events, entry and exit pages, `last_seen` and source. Rows with `session_id = 0` stay out. The migration runner applies the two new files. (auto: `uv run --directory apps/backend pytest tests/integration/clickhouse tests/integration/tools/test_ch_migrate.py`)
5. With `WRITER_TEST_CRASH_AFTER_INSERT=true` the writer inserts, logs `crash_after_insert` and dies by `SIGKILL`, with its entries pending and no session record. A restarted writer empties the stream; `events` and `sessions` hold each event and each session once; the records' ids match ClickHouse, and a later event joins the same session. (auto: `uv run --directory apps/backend pytest tests/integration/writer/test_main.py -k crash`)
6. The pipeline test's three events share one non-zero `session_id` and `session_start`, and `sessions` holds one session for the site with 2 page views and 3 events. (auto: `uv run --directory apps/backend pytest -m e2e`)
7. The same by hand, against the local app after `python -m mieru.tools.ch_migrate`. (human: two posts with the same identity get one `session_id` in `events` and one session with 2 page views in `sessions`; `HGETALL sess:<site>:<vid>` shows the record and its `TTL` is at most 1800; an entry added with `XADD` and a `ts` 31 minutes later starts a second session; a writer started with the crash flag dies after its insert, and after a restart the counts are unchanged)

## Tests to write
- `tests/unit/writer/test_sessions.py` (1, 2): the gap boundaries in milliseconds; first-touch columns; visitors and sites apart; the midnight move; today's record winning; `session_id`; the record's fields; a hypothesis test that for any non-decreasing times of one visitor, sessions split exactly where the gap to the previous event is at least 30 minutes
- `tests/unit/writer/test_batch.py` (1): events keep their entry id and `pvid`
- `tests/unit/contracts/test_stream_entry.py` (1): the change above
- `tests/integration/writer/test_sessions.py` (2, 3): the feature check
- `tests/integration/clickhouse/test_sessions_schema.py` (4): the schema and the view, through `insert_events`
- `tests/integration/tools/test_ch_migrate.py` (4) and `tests/integration/writer/test_consumer.py` (3): the changes above
- `tests/integration/writer/test_main.py` (5): `test_a_crash_after_the_insert_stores_each_event_once`, two visitors and four events
- `tests/e2e/test_pipeline.py` (6): the session columns and the `sessions` row

## Proof of done
Nothing beyond the standard checks.

## Notes
- Decisions, approved with the spec, 2026-11-28: records are written with the ack after the insert, and session ids come from entry ids (decision 54, replacing `secrets.randbits(63)`); the gap is measured on event time and the key's expiry only cleans up (decision 55). Known limit: a writer more than 30 minutes behind its stream loses the records of the sessions open at that point, and those sessions split.
- The I4 check also runs `tests/unit/writer/test_sessions.py`: more precise, not weaker.

## Review
