"""The read-only user: who the reader connects as, its limits, and what select lets through.

The limit tests need the reader's own URL: CLICKHOUSE_READER_URL in the repo's .env (see
.env.example), and ClickHouse recreated with the users file (docker compose up -d clickhouse).
Without it they fail and say so, rather than pass against the developer's own user.
"""

from collections.abc import AsyncIterator

import pytest
from clickhouse_connect.driver.asyncclient import AsyncClient
from clickhouse_connect.driver.exceptions import DatabaseError
from pydantic import AnyHttpUrl, Secret
from tests.factories import insert_events, make_event

from mieru.core.clickhouse import ClickHouse
from mieru.core.config import Settings
from mieru.core.errors import StatsUnavailable

pytestmark = pytest.mark.integration

READER = "mieru_reader"
# Nothing listens on port 1
DEAD_READER_URL = "http://mieru_reader:mieru@127.0.0.1:1/mieru_test"
# Refused by the server for the right reason: readonly mode (164), a missing grant (497),
# or a settings constraint (452); never a syntax error (62)
REFUSED = {164, 452, 497}


def require_reader_url(settings: Settings) -> None:
  """Fail, naming the fix, when the developer's .env has no reader URL."""
  if settings.clickhouse_reader_url is None:
    pytest.fail(
      "set CLICKHOUSE_READER_URL in .env"
      " (http://mieru_reader:mieru@localhost:8123/mieru, as .env.example has it),"
      " then run docker compose up -d clickhouse so ClickHouse loads the users file"
    )


async def count_events(ch: AsyncClient, site_id: int) -> int:
  result = await ch.query(
    "SELECT count() FROM events WHERE site_id = {site_id:UInt32}", parameters={"site_id": site_id}
  )
  return int(result.result_rows[0][0])


@pytest.fixture
async def without_reader_url(settings: Settings) -> AsyncIterator[ClickHouse]:
  """ClickHouse(..., reader=True) on settings that have no reader URL: unit tests, an old .env."""
  clickhouse = ClickHouse(settings.model_copy(update={"clickhouse_reader_url": None}), reader=True)
  yield clickhouse
  await clickhouse.close()


@pytest.fixture
async def dead_reader(settings: Settings) -> AsyncIterator[ClickHouse]:
  """The reader pointed at a port where nothing listens."""
  dead = settings.model_copy(update={"clickhouse_reader_url": Secret(AnyHttpUrl(DEAD_READER_URL))})
  clickhouse = ClickHouse(dead, reader=True)
  yield clickhouse
  await clickhouse.close()


async def test_the_reader_connects_as_mieru_reader(settings: Settings, reader: ClickHouse) -> None:
  require_reader_url(settings)
  assert await reader.select("SELECT currentUser(), currentDatabase()", {}) == [
    (READER, "mieru_test")
  ]


async def test_the_reader_runs_under_its_limits(settings: Settings, reader: ClickHouse) -> None:
  require_reader_url(settings)
  client = await reader.client()

  result = await client.query(
    "SELECT getSetting('readonly'), getSetting('max_execution_time'),"
    " getSetting('max_memory_usage'), getSetting('max_threads')"
  )

  assert result.result_rows == [(1, 10, 268_435_456, 2)]


async def test_the_reader_has_a_total_limit_across_its_queries(
  settings: Settings, reader: ClickHouse
) -> None:
  # Two dashboard loads at once, and three queries at their 256 MiB limit (768 MiB)
  require_reader_url(settings)
  client = await reader.client()

  result = await client.query(
    "SELECT getSetting('max_concurrent_queries_for_user'), getSetting('max_memory_usage_for_user')"
  )

  assert result.result_rows == [(16, 805_306_368)]


async def test_the_reader_cannot_insert(
  settings: Settings, reader: ClickHouse, ch: AsyncClient, site_id: int
) -> None:
  require_reader_url(settings)
  client = await reader.client()

  with pytest.raises(DatabaseError) as raised:
    await insert_events(client, [make_event(site_id)])

  assert raised.value.code in REFUSED, raised.value
  assert await count_events(ch, site_id) == 0


async def test_the_reader_cannot_raise_its_time_limit(
  settings: Settings, reader: ClickHouse
) -> None:
  require_reader_url(settings)
  client = await reader.client()

  with pytest.raises(DatabaseError) as raised:
    await client.query("SELECT 1 SETTINGS max_execution_time = 60")

  assert raised.value.code in REFUSED, raised.value


async def test_select_returns_the_rows_of_a_real_query_as_tuples(
  reader: ClickHouse, ch: AsyncClient, site_id: int
) -> None:
  await insert_events(
    ch,
    [
      make_event(site_id, pathname="/a"),
      make_event(site_id, pathname="/b"),
      make_event(site_id, pathname="/a"),
    ],
  )

  rows = await reader.select(
    "SELECT pathname, count() FROM events WHERE site_id = {site_id:UInt32}"
    " GROUP BY pathname ORDER BY pathname",
    {"site_id": site_id},
  )

  assert rows == [("/a", 2), ("/b", 1)]


async def test_select_lets_a_syntax_error_through(reader: ClickHouse) -> None:
  # Not StatsUnavailable: a bad query is a bug, and the api answers 500
  with pytest.raises(DatabaseError) as raised:
    await reader.select("SELEC 1", {})

  assert raised.value.code == 62


async def test_select_on_a_dead_port_raises_stats_unavailable(dead_reader: ClickHouse) -> None:
  with pytest.raises(StatsUnavailable):
    await dead_reader.select("SELECT 1", {})


async def test_without_a_reader_url_the_reader_uses_clickhouse_url(
  settings: Settings, without_reader_url: ClickHouse
) -> None:
  user = settings.clickhouse_url.get_secret_value().username
  assert await without_reader_url.select("SELECT currentUser()", {}) == [(user,)]
