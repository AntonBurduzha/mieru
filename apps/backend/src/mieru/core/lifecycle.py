"""The life of a long-running service (the writer, the worker): start, pause, stop on a signal."""

import asyncio
import signal
from collections.abc import Callable, Coroutine
from contextlib import suppress

from mieru.core.config import Settings, get_settings
from mieru.core.logging import configure_logging
from mieru.core.telemetry import setup_telemetry


def stop_on_signals(stop: asyncio.Event) -> None:
  """SIGTERM and SIGINT set stop. They only ask to stop: the work in hand still finishes."""
  loop = asyncio.get_running_loop()
  for sig in (signal.SIGTERM, signal.SIGINT):
    loop.add_signal_handler(sig, stop.set)


async def wait_stop(stop: asyncio.Event, seconds: float) -> bool:
  """Pause for seconds, or less if stop is set meanwhile. True when stop is set."""
  with suppress(TimeoutError):
    await asyncio.wait_for(stop.wait(), timeout=seconds)
  return stop.is_set()


def run_service(name: str, run: Callable[[Settings], Coroutine[object, object, None]]) -> None:
  """A service's entry point: its logging and telemetry, then run(settings) to the end."""
  settings = get_settings()
  configure_logging(service=name, env=settings.env)
  telemetry = setup_telemetry(settings, service=name)
  try:
    asyncio.run(run(settings))
  finally:
    # Export what is queued; the SDK's atexit hook then shuts the providers down
    telemetry.flush()
