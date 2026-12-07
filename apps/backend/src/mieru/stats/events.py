from typing import TYPE_CHECKING

if TYPE_CHECKING:
  # Only for the annotation: ingest imports the sites service, and needs no ClickHouse driver
  from mieru.core.clickhouse import ClickHouse


async def has_events(ch: "ClickHouse", site_id: int) -> bool:
  """Whether any event of the site has reached ClickHouse: the "is it installed?" check."""
  # {site_id:UInt32} is a server-side parameter: the value travels apart from the SQL
  rows = await ch.select(
    "SELECT 1 FROM events WHERE site_id = {site_id:UInt32} LIMIT 1", {"site_id": site_id}
  )
  return bool(rows)
