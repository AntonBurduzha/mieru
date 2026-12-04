from typing import TYPE_CHECKING

if TYPE_CHECKING:
  # Only for the annotation: ingest imports the sites service, and needs no ClickHouse driver
  from mieru.core.clickhouse import ClickHouse


async def has_events(ch: "ClickHouse", site_id: int) -> bool:
  """Whether any event of the site has reached ClickHouse: the "is it installed?" check.

  The sort key starts with site_id, so the query reads one granule of one site at most.
  """
  client = await ch.client()
  # {site_id:UInt32} is a server-side parameter: the value travels apart from the SQL
  result = await client.query(
    "SELECT 1 FROM events WHERE site_id = {site_id:UInt32} LIMIT 1",
    parameters={"site_id": site_id},
  )
  return result.row_count > 0
