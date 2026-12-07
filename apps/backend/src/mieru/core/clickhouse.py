import asyncio
from collections.abc import Mapping
from typing import Any

import clickhouse_connect
import structlog
from clickhouse_connect.driver.asyncclient import AsyncClient
from clickhouse_connect.driver.exceptions import DatabaseError, OperationalError

from mieru.core.config import Settings
from mieru.core.errors import StatsUnavailable

log = structlog.get_logger(__name__)

# Server error codes that mean "busy", not "wrong": a limit of the reader's profile, or a
# full server. TIMEOUT_EXCEEDED, TOO_MANY_SIMULTANEOUS_QUERIES, MEMORY_LIMIT_EXCEEDED
BUSY_CODES = frozenset({159, 202, 241})
# Seconds to wait for an answer. The reader's queries stop at 10 s on the server
TIMEOUT_S = 30
READER_TIMEOUT_S = 15


class ClickHouse:
  """A lazily connected HTTP client.

  The driver queries the server when it builds a client, so building it at startup
  would crash the api while ClickHouse is down. Here the first use connects, and a
  failed connect is tried again on the next use.
  """

  def __init__(self, settings: Settings, *, reader: bool = False) -> None:
    reader_url = settings.clickhouse_reader_url if reader else None
    self._url = reader_url or settings.clickhouse_url
    self._timeout_s = READER_TIMEOUT_S if reader else TIMEOUT_S
    self._client: AsyncClient | None = None
    # concurrent first requests share one connect instead of racing
    self._lock = asyncio.Lock()

  async def client(self) -> AsyncClient:
    """The connected client; raises the driver's error if ClickHouse is unreachable."""
    if self._client is None:
      async with self._lock:
        if self._client is None:
          self._client = await clickhouse_connect.get_async_client(
            # http://user:password@host:8123/database
            dsn=str(self._url.get_secret_value()),
            connect_timeout=2,
            send_receive_timeout=self._timeout_s,
          )
    return self._client

  async def select(self, sql: str, parameters: Mapping[str, object]) -> list[tuple[Any, ...]]:
    """The rows of a read. A busy or unreachable ClickHouse raises StatsUnavailable."""
    try:
      client = await self.client()
      result = await client.query(sql, parameters=dict(parameters))
    except DatabaseError as exc:
      # No code: the request never got an answer (refused, reset, timed out)
      unreachable = isinstance(exc, OperationalError) and exc.code is None
      if not unreachable and exc.code not in BUSY_CODES:
        raise
      log.warning("stats_unavailable", code=exc.code)
      raise StatsUnavailable("Stats are unavailable for a moment, try again") from exc
    return [tuple(row) for row in result.result_rows]

  async def close(self) -> None:
    async with self._lock:
      if self._client is not None:
        client, self._client = self._client, None
        await client.close()


async def ping(ch: ClickHouse) -> None:
  """Raise if ClickHouse cannot run SELECT 1."""
  client = await ch.client()
  await client.command("SELECT 1")
