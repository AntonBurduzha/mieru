import asyncio
from contextlib import AsyncExitStack

import structlog

from mieru.core.config import Settings
from mieru.core.lifecycle import run_service, stop_on_signals
from mieru.db.session import make_engine, make_sessionmaker
from mieru.worker.rotation import rotate_forever, rotate_once

log = structlog.get_logger(__name__)


async def run(settings: Settings) -> None:
  """Rotate the salts now, then at every full UTC hour until stopped."""
  stop = asyncio.Event()
  # A signal only asks to stop: a rotation in progress still commits
  stop_on_signals(stop)

  async with AsyncExitStack() as stack:
    engine = make_engine(settings)
    stack.push_async_callback(engine.dispose)
    sessions = make_sessionmaker(engine)
    # No Postgres, no start: the error ends the process, and Docker restarts it
    await rotate_once(sessions)
    log.info("startup_complete", env=settings.env, version=settings.git_sha)
    await rotate_forever(sessions, stop=stop)
  log.info("shutdown_complete")


def main() -> None:
  """The worker's entry point: python -m mieru.worker."""
  run_service("worker", run)


if __name__ == "__main__":
  main()
