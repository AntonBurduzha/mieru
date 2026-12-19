import asyncio
import os
import signal
import time
from collections.abc import Sequence
from contextlib import suppress
from typing import cast

import structlog
from opentelemetry import metrics, trace
from opentelemetry.trace import Status, StatusCode
from redis.asyncio import Redis
from redis.exceptions import ResponseError

from mieru.core import clock, health
from mieru.core.clickhouse import ClickHouse
from mieru.ingest import stream
from mieru.ingest.stream import STREAM
from mieru.writer.batch import RawEntry, backoff_s, build_batch
from mieru.writer.inserter import insert_rows
from mieru.writer.sessions import (
  Assignment,
  assign_sessions,
  load_sessions,
  session_keys,
  store_sessions,
)

log = structlog.get_logger(__name__)

GROUP = "writers"
CONSUMER = "writer-1"
# Under the Redis client's 2 s socket timeout, and the longest a stop request waits
MAX_BLOCK_MS = 1000
WATCH_INTERVAL_S = 15.0

tracer = trace.get_tracer(__name__)
meter = metrics.get_meter(__name__)
# {row} and {entry} are annotations: the Prometheus names gain no unit suffix
batch_size = meter.create_histogram(
  "mieru.writer.batch_size", unit="{row}", description="Stream entries read per batch"
)
insert_duration = meter.create_histogram(
  "mieru.writer.insert.duration", unit="s", description="ClickHouse insert duration per batch"
)
insert_failures = meter.create_counter(
  "mieru.writer.insert.failures", description="Failed writer cycles"
)
stream_length = meter.create_gauge(
  "mieru.stream.length", unit="{entry}", description="Entries in the events stream"
)
stream_oldest_age = meter.create_gauge(
  "mieru.stream.oldest_age", unit="s", description="Age of the stream's oldest entry"
)


async def ensure_group(redis: Redis) -> None:
  """Create the consumer group, and the stream with it, unless the group exists."""
  try:
    await redis.xgroup_create(STREAM, GROUP, id="0", mkstream=True)
  except ResponseError as exc:
    if not str(exc).startswith("BUSYGROUP"):
      raise
    return
  log.info("group_created", stream=STREAM, group=GROUP)


async def read_batch(
  redis: Redis, *, batch_max: int, flush_ms: int, stop: asyncio.Event
) -> list[RawEntry]:
  """The next batch: this consumer's pending entries if it has any, else new ones."""
  # Pending entries come back as they are, never topped up: a retry keeps its token
  pending = await read(redis, "0", count=batch_max)
  if pending:
    return pending
  batch = await read(redis, ">", count=batch_max, block_ms=min(flush_ms, MAX_BLOCK_MS))
  if not batch:
    return []
  deadline = time.monotonic() + flush_ms / 1000
  while len(batch) < batch_max and not stop.is_set():
    left_ms = int((deadline - time.monotonic()) * 1000)
    if left_ms <= 0:
      break
    # BLOCK 0 would wait forever in redis, so left_ms is never 0 here
    batch += await read(
      redis, ">", count=batch_max - len(batch), block_ms=min(left_ms, MAX_BLOCK_MS)
    )
  return batch


async def read(
  redis: Redis, start: str, *, count: int, block_ms: int | None = None
) -> list[RawEntry]:
  """One XREADGROUP: "0" reads this consumer's pending entries, ">" new ones."""
  reply = await redis.xreadgroup(GROUP, CONSUMER, {STREAM: start}, count=count, block=block_ms)
  if not reply:
    return []
  _name, entries = cast(list[tuple[str, list[RawEntry]]], reply)[0]
  return entries


async def acknowledge(redis: Redis, ids: Sequence[str], assignment: Assignment) -> None:
  """Store the batch's sessions, mark its entries as stored and delete them, in one MULTI."""
  async with redis.pipeline(transaction=True) as pipe:
    store_sessions(pipe, assignment)
    pipe.xack(STREAM, GROUP, *ids)
    pipe.xdel(STREAM, *ids)
    await pipe.execute()


def crash(rows: int) -> None:
  """The crash test: die at once after the insert, as the kernel's OOM killer would."""
  log.warning("crash_after_insert", rows=rows)
  # SIGKILL can't be caught: no ack, no session records, no cleanup
  os.kill(os.getpid(), signal.SIGKILL)


async def run_once(
  redis: Redis,
  ch: ClickHouse,
  *,
  batch_max: int,
  flush_ms: int,
  stop: asyncio.Event,
  crash_after_insert: bool = False,
) -> int:
  """One cycle: read a batch, give it sessions, insert it, acknowledge it. Returns the rows."""
  try:
    entries = await read_batch(redis, batch_max=batch_max, flush_ms=flush_ms, stop=stop)
  except ResponseError as exc:
    if not str(exc).startswith("NOGROUP"):
      raise
    await ensure_group(redis)
    entries = await read_batch(redis, batch_max=batch_max, flush_ms=flush_ms, stop=stop)
  if not entries:
    return 0
  batch_size.record(len(entries))
  # No exception event and no description: an error's message can hold an entry's values
  with tracer.start_as_current_span(
    "writer.batch", record_exception=False, set_status_on_exception=False
  ) as span:
    try:
      return await store_batch(redis, ch, entries, span, crash_after_insert=crash_after_insert)
    except Exception:
      span.set_status(Status(StatusCode.ERROR))
      raise


async def store_batch(
  redis: Redis,
  ch: ClickHouse,
  entries: list[RawEntry],
  span: trace.Span,
  *,
  crash_after_insert: bool,
) -> int:
  """Give a non-empty batch sessions, insert it and acknowledge it. Returns the rows."""
  started = time.perf_counter()
  batch = build_batch(entries)
  span.set_attribute("invalid", len(batch.invalid))
  found = await load_sessions(redis, session_keys(batch.events))
  assignment = assign_sessions(batch.events, found)
  span.set_attribute("rows", len(assignment.rows))
  if assignment.rows:
    inserting = time.perf_counter()
    try:
      # The client is made once, on the first insert, so later batches time the insert alone
      await insert_rows(await ch.client(), assignment.rows, token=batch.token)
    finally:
      # A failed insert is timed too: a ClickHouse that hangs shows in the histogram
      insert_duration.record(time.perf_counter() - inserting)
    if crash_after_insert:
      crash(len(assignment.rows))
  # Only after the insert: an entry acknowledged first is lost if the insert fails. The
  # records go in the same MULTI, so a retry starts from the records its first try read
  await acknowledge(redis, batch.ids, assignment)
  for entry_id, error_type in batch.invalid:
    log.warning("entry_invalid", entry_id=entry_id, error_type=error_type)
  log.info(
    "batch_inserted",
    rows=len(assignment.rows),
    invalid=len(batch.invalid),
    new_sessions=assignment.started,
    ms=round((time.perf_counter() - started) * 1000, 1),
  )
  return len(assignment.rows)


async def run_forever(
  redis: Redis,
  ch: ClickHouse,
  *,
  batch_max: int,
  flush_ms: int,
  stop: asyncio.Event,
  crash_after_insert: bool = False,
) -> None:
  """Run cycles until stop is set. A failed cycle is retried after a growing pause."""
  # A zero first, so the first failure is an increase the alert's increase() can see
  insert_failures.add(0)
  failures = 0
  while not stop.is_set():
    try:
      await run_once(
        redis,
        ch,
        batch_max=batch_max,
        flush_ms=flush_ms,
        stop=stop,
        crash_after_insert=crash_after_insert,
      )
    except Exception as exc:
      failures += 1
      insert_failures.add(1)
      delay = backoff_s(failures)
      log.warning("batch_failed", error_type=type(exc).__name__, retry_in_s=delay)
      # A stop ends the pause early; the batch stays pending for the next start
      with suppress(TimeoutError):
        await asyncio.wait_for(stop.wait(), timeout=delay)
    else:
      failures = 0


async def watch_stream(
  redis: Redis, *, stop: asyncio.Event, interval_s: float = WATCH_INTERVAL_S
) -> None:
  """Record the stream's length and its oldest entry's age at once, then every interval_s,
  until stop is set. An empty stream has age 0, as /health says."""
  while not stop.is_set():
    try:
      length = await stream.length(redis)
      oldest = await stream.oldest_ms(redis)
    except Exception as exc:
      # run_forever logs the outage too; the gauges keep their last values meanwhile
      log.warning("stream_watch_failed", error_type=type(exc).__name__)
    else:
      stream_length.set(length)
      stream_oldest_age.set(0 if oldest is None else health.pipeline_age_s(oldest, now=clock.now()))
    with suppress(TimeoutError):
      await asyncio.wait_for(stop.wait(), timeout=interval_s)
