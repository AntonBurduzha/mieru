"""The seed CLI: generate's rows into mieru_test, once per set of arguments, never in prod."""

from collections.abc import AsyncIterator
from datetime import UTC, datetime

import pytest
from clickhouse_connect.driver.asyncclient import AsyncClient

from mieru.core.clickhouse import ClickHouse
from mieru.core.config import Settings
from mieru.tools.seed import generate, parse_args, run

pytestmark = pytest.mark.integration

END = "2026-11-20T15:30:00+00:00"
END_AT = datetime(2026, 11, 20, 15, 30, tzinfo=UTC)


@pytest.fixture
async def clickhouse(settings: Settings, ch_test_database: datetime) -> AsyncIterator[ClickHouse]:
  """The client the tool's main() would build, on mieru_test."""
  client = ClickHouse(settings)
  yield client
  await client.close()


def argv(site_id: int, *, events: int, days: int = 5, seed: int = 3) -> list[str]:
  return [
    "--site-id",
    str(site_id),
    "--events",
    str(events),
    "--days",
    str(days),
    "--seed",
    str(seed),
    "--end",
    END,
  ]


async def count_rows(ch: AsyncClient, site_id: int) -> int:
  result = await ch.query(
    "SELECT count() FROM events WHERE site_id = {site_id:UInt32}", parameters={"site_id": site_id}
  )
  return int(result.result_rows[0][0])


async def stored_rows(ch: AsyncClient, site_id: int) -> list[tuple[object, ...]]:
  result = await ch.query(
    "SELECT toUnixTimestamp(timestamp), name, pathname, visitor_id, session_id"
    " FROM events WHERE site_id = {site_id:UInt32}",
    parameters={"site_id": site_id},
  )
  return sorted(tuple(row) for row in result.result_rows)


async def test_seed_stores_the_generated_rows_and_prints_the_count(
  clickhouse: ClickHouse, ch: AsyncClient, site_id: int, capsys: pytest.CaptureFixture[str]
) -> None:
  code = await run(parse_args(argv(site_id, events=300)), clickhouse, env="test")

  assert code == 0
  assert capsys.readouterr().out == f"inserted 300 events for site {site_id}\n"
  expected = generate(site_id, events=300, days=5, end=END_AT, seed=3)
  assert await stored_rows(ch, site_id) == sorted(
    (int(row.timestamp.timestamp()), row.name, row.pathname, row.visitor_id, row.session_id)
    for row in expected
  )


async def test_seed_stores_more_than_one_block_in_full(
  clickhouse: ClickHouse, ch: AsyncClient, site_id: int, capsys: pytest.CaptureFixture[str]
) -> None:
  # Blocks of 10,000: three of them, each stored, none mistaken for another
  code = await run(parse_args(argv(site_id, events=25_000, days=30)), clickhouse, env="test")

  assert code == 0
  assert capsys.readouterr().out == f"inserted 25000 events for site {site_id}\n"
  assert await count_rows(ch, site_id) == 25_000


async def test_a_second_identical_run_stores_nothing_new(
  clickhouse: ClickHouse, ch: AsyncClient, site_id: int
) -> None:
  args = argv(site_id, events=12_000, days=10)

  assert await run(parse_args(args), clickhouse, env="test") == 0
  assert await run(parse_args(args), clickhouse, env="test") == 0

  assert await count_rows(ch, site_id) == 12_000


async def test_another_seed_is_another_set_of_rows(
  clickhouse: ClickHouse, ch: AsyncClient, site_id: int
) -> None:
  assert await run(parse_args(argv(site_id, events=200, seed=1)), clickhouse, env="test") == 0
  assert await run(parse_args(argv(site_id, events=200, seed=2)), clickhouse, env="test") == 0

  assert await count_rows(ch, site_id) == 400


async def test_in_prod_the_seed_exits_1_and_stores_nothing(
  clickhouse: ClickHouse, ch: AsyncClient, site_id: int, capsys: pytest.CaptureFixture[str]
) -> None:
  code = await run(parse_args(argv(site_id, events=300)), clickhouse, env="prod")

  assert code == 1
  assert "inserted" not in capsys.readouterr().out
  assert await count_rows(ch, site_id) == 0
