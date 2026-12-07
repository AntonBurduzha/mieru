import asyncio

import clickhouse_connect
import pytest
from clickhouse_connect.driver.exceptions import DatabaseError, OperationalError
from structlog.testing import capture_logs

from mieru.core import clickhouse, errors
from mieru.core.config import Settings


class FakeClient:
  async def close(self) -> None:
    return None


@pytest.mark.usefixtures("no_settings_env")
async def test_clickhouse_client_retries_after_failure(monkeypatch: pytest.MonkeyPatch) -> None:
  # typed as object: the fake stands in for the driver's AsyncClient
  fake_client: object = FakeClient()
  connects: list[int] = []

  async def fake_get_async_client(*_args: object, **_kwargs: object) -> object:
    connects.append(1)
    if len(connects) == 1:
      raise OperationalError("ClickHouse is not answering")
    return fake_client

  monkeypatch.setattr(clickhouse_connect, "get_async_client", fake_get_async_client)
  settings = Settings.model_validate(
    {
      "env": "test",
      "database_url": "postgresql+asyncpg://mieru:mieru@localhost:1/mieru",
      "redis_url": "redis://localhost:1/15",
      "clickhouse_url": "http://mieru:mieru@localhost:1/mieru",
    }
  )
  ch = clickhouse.ClickHouse(settings)

  with pytest.raises(OperationalError):
    await ch.client()
  assert await ch.client() is fake_client  # tried again after the failure
  assert await ch.client() is fake_client  # and kept the client it made
  assert len(connects) == 2


def settings_for_fake_connect() -> Settings:
  return Settings.model_validate(
    {
      "env": "test",
      "database_url": "postgresql+asyncpg://mieru:mieru@localhost:1/mieru",
      "redis_url": "redis://localhost:1/15",
      "clickhouse_url": "http://mieru:mieru@localhost:1/mieru",
    }
  )


class ClosableClient:
  def __init__(self) -> None:
    self.closed = False

  async def close(self) -> None:
    self.closed = True


@pytest.mark.usefixtures("no_settings_env")
async def test_concurrent_first_calls_connect_once(monkeypatch: pytest.MonkeyPatch) -> None:
  connects: list[int] = []

  async def slow_connect(*_args: object, **_kwargs: object) -> object:
    connects.append(1)
    await asyncio.sleep(0.01)  # both callers arrive while the first connect is running
    return ClosableClient()

  monkeypatch.setattr(clickhouse_connect, "get_async_client", slow_connect)
  ch = clickhouse.ClickHouse(settings_for_fake_connect())

  first, second = await asyncio.gather(ch.client(), ch.client())

  assert first is second
  assert len(connects) == 1


@pytest.mark.usefixtures("no_settings_env")
async def test_close_waits_for_a_connect_in_flight(monkeypatch: pytest.MonkeyPatch) -> None:
  made = ClosableClient()
  started = asyncio.Event()

  async def slow_connect(*_args: object, **_kwargs: object) -> object:
    started.set()
    await asyncio.sleep(0.01)
    return made

  monkeypatch.setattr(clickhouse_connect, "get_async_client", slow_connect)
  ch = clickhouse.ClickHouse(settings_for_fake_connect())

  connecting = asyncio.create_task(ch.client())
  await started.wait()
  await ch.close()  # shutdown arrives while the first request is still connecting
  await connecting

  assert made.closed


# select: a busy or unreachable ClickHouse is StatsUnavailable, anything else goes through


class FailingQueryClient(ClosableClient):
  """A connected client whose every query fails with the given driver error."""

  def __init__(self, error: Exception) -> None:
    super().__init__()
    self.error = error

  async def query(self, *_args: object, **_kwargs: object) -> object:
    raise self.error


def connect_to(monkeypatch: pytest.MonkeyPatch, client: object) -> None:
  async def fake_connect(*_args: object, **_kwargs: object) -> object:
    return client

  monkeypatch.setattr(clickhouse_connect, "get_async_client", fake_connect)


@pytest.mark.usefixtures("no_settings_env")
@pytest.mark.parametrize(
  ("code", "name"),
  [
    (159, "TIMEOUT_EXCEEDED"),
    (241, "MEMORY_LIMIT_EXCEEDED"),
    (202, "TOO_MANY_SIMULTANEOUS_QUERIES"),
  ],
)
async def test_select_turns_a_busy_server_into_stats_unavailable(
  monkeypatch: pytest.MonkeyPatch, code: int, name: str
) -> None:
  error = DatabaseError(f"Code: {code}. DB::Exception: ({name})", code=code, name=name)
  connect_to(monkeypatch, FailingQueryClient(error))
  ch = clickhouse.ClickHouse(settings_for_fake_connect())

  with capture_logs() as logs, pytest.raises(errors.StatsUnavailable):
    await ch.select("SELECT 1", {})

  unavailable = [entry for entry in logs if entry["event"] == "stats_unavailable"]
  assert [entry.get("code") for entry in unavailable] == [code]


@pytest.mark.usefixtures("no_settings_env")
async def test_select_turns_a_failed_connect_into_stats_unavailable(
  monkeypatch: pytest.MonkeyPatch,
) -> None:
  async def refused(*_args: object, **_kwargs: object) -> object:
    raise OperationalError("Error HTTPConnectionPool: connection refused")

  monkeypatch.setattr(clickhouse_connect, "get_async_client", refused)
  ch = clickhouse.ClickHouse(settings_for_fake_connect())

  with capture_logs() as logs, pytest.raises(errors.StatsUnavailable):
    await ch.select("SELECT 1", {})

  unavailable = [entry for entry in logs if entry["event"] == "stats_unavailable"]
  assert [entry.get("code") for entry in unavailable] == [None]


@pytest.mark.usefixtures("no_settings_env")
async def test_select_turns_a_transport_error_into_stats_unavailable(
  monkeypatch: pytest.MonkeyPatch,
) -> None:
  # Connected, then the connection broke mid-query: the driver gives no server code
  connect_to(monkeypatch, FailingQueryClient(OperationalError("Error reading response")))
  ch = clickhouse.ClickHouse(settings_for_fake_connect())

  with pytest.raises(errors.StatsUnavailable):
    await ch.select("SELECT 1", {})


@pytest.mark.usefixtures("no_settings_env")
async def test_select_lets_a_syntax_error_through(monkeypatch: pytest.MonkeyPatch) -> None:
  error = DatabaseError("Code: 62. DB::Exception: Syntax error (SYNTAX_ERROR)", code=62)
  connect_to(monkeypatch, FailingQueryClient(error))
  ch = clickhouse.ClickHouse(settings_for_fake_connect())

  with capture_logs() as logs, pytest.raises(DatabaseError) as raised:
    await ch.select("SELEC 1", {})

  assert raised.value is error
  assert [entry for entry in logs if entry["event"] == "stats_unavailable"] == []


READER_URL = "http://mieru_reader:reader@localhost:1/mieru"
WRITER_URL = "http://mieru:mieru@localhost:1/mieru"


@pytest.mark.usefixtures("no_settings_env")
@pytest.mark.parametrize(
  ("reader", "reader_url", "dsn", "timeout_s"),
  [
    pytest.param(False, READER_URL, WRITER_URL, 30, id="writer"),
    pytest.param(True, READER_URL, READER_URL, 15, id="reader"),
    pytest.param(True, None, WRITER_URL, 15, id="reader_without_its_url"),
  ],
)
async def test_the_reader_connects_with_its_url_and_a_shorter_timeout(
  monkeypatch: pytest.MonkeyPatch,
  reader: bool,
  reader_url: str | None,
  dsn: str,
  timeout_s: int,
) -> None:
  connects: list[dict[str, object]] = []

  async def fake_connect(*_args: object, **kwargs: object) -> object:
    connects.append(kwargs)
    return FakeClient()

  monkeypatch.setattr(clickhouse_connect, "get_async_client", fake_connect)
  settings = Settings.model_validate(
    {
      "env": "test",
      "database_url": "postgresql+asyncpg://mieru:mieru@localhost:1/mieru",
      "redis_url": "redis://localhost:1/15",
      "clickhouse_url": WRITER_URL,
      "clickhouse_reader_url": reader_url,
    }
  )

  await clickhouse.ClickHouse(settings, reader=reader).client()

  assert [(call["dsn"], call["send_receive_timeout"]) for call in connects] == [(dsn, timeout_s)]
