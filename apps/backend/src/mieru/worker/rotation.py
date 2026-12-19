import asyncio
from contextlib import suppress
from datetime import datetime, timedelta

import structlog
from opentelemetry import metrics, trace
from opentelemetry.trace import Status, StatusCode

from mieru.core import clock
from mieru.db.session import SessionFactory
from mieru.services.salts import SaltRotation, rotate_salts

log = structlog.get_logger(__name__)

tracer = trace.get_tracer(__name__)
meter = metrics.get_meter(__name__)
job_failures = meter.create_counter("mieru.worker.job.failures", description="Failed jobs, by task")

TASK = "rotate_salts"

ONE_HOUR = timedelta(hours=1)
# A query that hangs gives up long before the next run is due
JOB_TIMEOUT_S = 10.0


def next_hour(now: datetime) -> datetime:
  """The first full hour strictly after now: 23:00:00 gives 00:00, never 23:00 again."""
  return now.replace(minute=0, second=0, microsecond=0) + ONE_HOUR


async def rotate_once(sessions: SessionFactory) -> SaltRotation:
  """Rotate the salts for the current UTC day, in a transaction of its own."""
  today = clock.today()
  async with asyncio.timeout(JOB_TIMEOUT_S), sessions() as session:
    rotation = await rotate_salts(session, today)
    await session.commit()
  log.info(
    "salts_rotated",
    today=today.isoformat(),
    created=rotation.created,
    deleted=rotation.deleted,
  )
  return rotation


async def sleep_until(moment: datetime, stop: asyncio.Event) -> None:
  """Wait until the clock reaches moment, or until stop is set."""
  # asyncio sleeps on the monotonic clock, which can wake a little before the wall clock
  # gets there: check the wall clock after each sleep and sleep what is left
  while not stop.is_set() and (left := (moment - clock.now()).total_seconds()) > 0:
    with suppress(TimeoutError):
      await asyncio.wait_for(stop.wait(), timeout=left)


async def rotate_forever(sessions: SessionFactory, *, stop: asyncio.Event) -> None:
  """Rotate the salts at every full UTC hour until stop is set.

  A failed run is logged and waits for the next hour: the salts it would have deleted stay
  an hour longer, and ingest still creates today's and tomorrow's on its own.
  """
  # A zero first, so the first failure is an increase the alert's increase() can see
  job_failures.add(0, {"task": TASK})
  while True:
    # From the clock after each run, so a slow or failed run never shifts the schedule
    await sleep_until(next_hour(clock.now()), stop)
    if stop.is_set():
      return
    # No exception event and no description: the error's message stays out of the trace
    with tracer.start_as_current_span(
      f"worker.{TASK}", record_exception=False, set_status_on_exception=False
    ) as span:
      try:
        await rotate_once(sessions)
      except Exception as exc:
        span.set_status(Status(StatusCode.ERROR))
        job_failures.add(1, {"task": TASK})
        # Inside the span, so the line carries the job's trace_id
        log.warning("job_failed", task=TASK, error_type=type(exc).__name__)
