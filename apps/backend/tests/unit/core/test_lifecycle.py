import asyncio

from mieru.core.lifecycle import wait_stop


async def test_wait_stop_is_true_at_once_when_already_stopped() -> None:
  stop = asyncio.Event()
  stop.set()
  loop = asyncio.get_running_loop()
  started = loop.time()

  # A long pause: only the stop can end it in time
  assert await wait_stop(stop, 30) is True
  assert loop.time() - started < 1


async def test_wait_stop_is_false_when_the_pause_ends_first() -> None:
  stop = asyncio.Event()

  assert await wait_stop(stop, 0.01) is False
  assert not stop.is_set()


async def test_wait_stop_ends_the_pause_early_when_stop_is_set_meanwhile() -> None:
  stop = asyncio.Event()
  loop = asyncio.get_running_loop()
  loop.call_soon(stop.set)
  started = loop.time()

  assert await wait_stop(stop, 30) is True
  assert loop.time() - started < 1
