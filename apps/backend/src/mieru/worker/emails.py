import asyncio
from contextlib import suppress

import structlog
from opentelemetry import metrics, trace

from mieru.core import clock
from mieru.core.email import Mailer
from mieru.core.lifecycle import wait_stop
from mieru.core.telemetry import error_span, start_at_zero
from mieru.db.session import SessionFactory
from mieru.services.emails import DeliveryResult, deliver_one
from mieru.worker.rotation import job_failures

log = structlog.get_logger(__name__)

tracer = trace.get_tracer(__name__)
meter = metrics.get_meter(__name__)
deliveries = meter.create_counter("mieru.worker.emails", description="Outbox deliveries, by result")

TASK = "deliver_emails"
EMAIL_POLL_S = 2
# One send times out at 10 s in all; this backstop covers the database part too: a row that
# hangs past it rolls back and is claimed again later
DELIVERY_TIMEOUT_S = 15.0


async def deliver_due(
  sessions: SessionFactory, mailer: Mailer, *, stop: asyncio.Event | None = None
) -> int:
  """Deliver due outbox rows, each in a transaction of its own, until none is due or stop is
  set; how many.

  stop is checked between rows, so a SIGTERM over a long queue ends after the row in flight,
  inside compose's stop grace period.
  """
  delivered = 0
  while stop is None or not stop.is_set():
    async with asyncio.timeout(DELIVERY_TIMEOUT_S), sessions() as session:
      result = await deliver_one(session, mailer, clock.now())
    if result is None:
      break
    deliveries.add(1, {"result": result.value})
    delivered += 1
  return delivered


async def deliver_forever(sessions: SessionFactory, mailer: Mailer, *, stop: asyncio.Event) -> None:
  """Deliver the due rows every EMAIL_POLL_S seconds until stop is set.

  A failed run is counted and logged, and the next poll tries again: its row rolled back to
  pending, or was rescheduled.
  """
  start_at_zero(job_failures, {"task": TASK})
  start_at_zero(deliveries, *({"result": result.value} for result in DeliveryResult))
  while not stop.is_set():
    # error_span marks the failure and re-raises it; suppress then ends it here
    with suppress(Exception), error_span(f"worker.{TASK}", tracer=tracer):
      try:
        await deliver_due(sessions, mailer, stop=stop)
      except Exception as exc:
        job_failures.add(1, {"task": TASK})
        # Inside the span, so the line carries the job's trace_id
        log.warning("job_failed", task=TASK, error_type=type(exc).__name__)
        raise
    await wait_stop(stop, EMAIL_POLL_S)
