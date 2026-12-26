import asyncio
from contextlib import AsyncExitStack

import httpx
import structlog

from mieru.core.config import Settings
from mieru.core.email import ResendMailer
from mieru.core.lifecycle import run_service, stop_on_signals
from mieru.db.session import make_engine, make_sessionmaker
from mieru.worker.emails import deliver_forever
from mieru.worker.rotation import rotate_forever, rotate_once

log = structlog.get_logger(__name__)


async def run(settings: Settings) -> None:
  """Rotate the salts now, then at every full UTC hour, and deliver the outbox's emails when
  RESEND_API_KEY is set, until stopped."""
  stop = asyncio.Event()
  # A signal only asks to stop: a rotation or a delivery in progress still commits
  stop_on_signals(stop)

  async with AsyncExitStack() as stack:
    engine = make_engine(settings)
    stack.push_async_callback(engine.dispose)
    sessions = make_sessionmaker(engine)
    # No Postgres, no start: the error ends the process, and Docker restarts it
    await rotate_once(sessions)
    # No key (local, the rehearsal): nothing is sent, and the rows stay pending with their link
    mailer = None
    if settings.resend_api_key is not None:
      # ResendMailer caps a whole send at 10 s, under compose's 15 s stop grace period
      client = await stack.enter_async_context(
        httpx.AsyncClient(base_url=str(settings.resend_base_url), timeout=10)
      )
      mailer = ResendMailer(
        api_key=settings.resend_api_key.get_secret_value(),
        sender=settings.email_from,
        client=client,
      )
    log.info(
      "startup_complete",
      env=settings.env,
      version=settings.git_sha,
      mailer="none" if mailer is None else "resend",
    )
    # One stop ends both loops; an error that escapes one cancels the other
    async with asyncio.TaskGroup() as tasks:
      tasks.create_task(rotate_forever(sessions, stop=stop))
      if mailer is not None:
        tasks.create_task(deliver_forever(sessions, mailer, stop=stop))
  log.info("shutdown_complete")


def main() -> None:
  """The worker's entry point: python -m mieru.worker."""
  run_service("worker", run)


if __name__ == "__main__":
  main()
