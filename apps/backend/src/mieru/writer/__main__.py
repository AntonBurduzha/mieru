import asyncio
from contextlib import AsyncExitStack

import structlog

from mieru.core import redis
from mieru.core.clickhouse import ClickHouse
from mieru.core.config import Settings
from mieru.core.lifecycle import run_service, stop_on_signals
from mieru.writer.consumer import ensure_group, run_forever, watch_stream

log = structlog.get_logger(__name__)


async def run(settings: Settings) -> None:
  """Move events from the stream to ClickHouse until stopped."""
  stop = asyncio.Event()
  # A signal only asks to stop: the batch in hand is still inserted and acknowledged
  stop_on_signals(stop)

  async with AsyncExitStack() as stack:
    client = redis.connect(settings)
    stack.push_async_callback(client.aclose)
    clickhouse = ClickHouse(settings)
    stack.push_async_callback(clickhouse.close)
    # No Redis, no start: the error ends the process, and Docker restarts it
    await ensure_group(client)
    log.info(
      "startup_complete",
      env=settings.env,
      version=settings.git_sha,
      batch_max=settings.writer_batch_max,
      flush_ms=settings.writer_flush_ms,
    )
    # The stream's gauges, beside the batches; the same stop ends both
    async with asyncio.TaskGroup() as tasks:
      tasks.create_task(watch_stream(client, stop=stop))
      tasks.create_task(
        run_forever(
          client,
          clickhouse,
          batch_max=settings.writer_batch_max,
          flush_ms=settings.writer_flush_ms,
          stop=stop,
          # The crash test only; Settings refuses it when ENV=prod
          crash_after_insert=settings.writer_test_crash_after_insert,
        )
      )
  log.info("shutdown_complete")


def main() -> None:
  """The writer's entry point: python -m mieru.writer."""
  run_service("writer", run)


if __name__ == "__main__":
  main()
