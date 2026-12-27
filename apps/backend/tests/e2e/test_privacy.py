"""The privacy test: a visitor's IP and user agent leave no trace in any store, log or span.

It proves conventions.md "Privacy guarantees and the privacy test": events and a failed
login carry a distinctive IP and user agent through the real ingest and api apps, then a
writer cycle runs, and every store is searched for the raw strings. Each search first shows
it reads real rows, so an empty search can't pass for a clean one.
"""

import asyncio
import ipaddress
import json
from datetime import UTC, date, datetime, time, timedelta

import httpx
import pytest
import time_machine
from redis.asyncio import Redis
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession
from tests.conftest import TelemetryProbe
from tests.integration.api.conftest import LOGIN, ME, Account, cookie, session_cookie
from tests.integration.conftest import serve
from tests.integration.ingest.conftest import load_caches
from tests.integration.ingest.test_telemetry import span_texts

from mieru.api.app import create_app as create_api_app
from mieru.core import clock
from mieru.core.clickhouse import ClickHouse
from mieru.core.config import Settings
from mieru.ingest.app import create_app as create_ingest_app
from mieru.ingest.stream import STREAM
from mieru.models import Site
from mieru.repositories.salts import get_salts
from mieru.services.salts import rotate_salts
from mieru.writer.consumer import run_once

pytestmark = pytest.mark.e2e

# Documentation ranges and a made-up product, so a match anywhere can only be a leak
PROBE_IP = "203.0.113.77"
PROBE_USER_AGENT = "MieruPrivacyProbe/1.0"
# The IP also as a truncated prefix and as the integer it packs into (3405803853)
PROBES = (
  PROBE_IP,
  "203.0.113.",
  str(int(ipaddress.ip_address(PROBE_IP))),
  PROBE_USER_AGENT,
  "MieruPrivacyProbe",
)
WRONG_PASSWORD = "wrong-password-but-long"  # noqa: S105 (a test password)
EVENT_ROUTE = "/api/event"

# Far from today, so the days' salts never meet the ones the apps commit at startup; every
# salt write below goes through the test's rolled-back session
DAY_ONE = date(2031, 3, 10)
DAY_TWO = DAY_ONE + timedelta(days=1)
DAY_THREE = DAY_TWO + timedelta(days=1)
DAY_FOUR = DAY_THREE + timedelta(days=1)

# (where, text): a store's place, and one string found there
Found = list[tuple[str, str]]


def tracker_body(name: str, url: str, *, domain: str, props: dict[str, str] | None = None) -> bytes:
  """The JSON the tracker posts, compact like JSON.stringify"""
  event = {"n": name, "d": domain, "u": url, "r": "https://news.example/", "p": props or {}}
  return json.dumps(event, separators=(",", ":")).encode()


async def post_probe(client: httpx.AsyncClient, body: bytes) -> httpx.Response:
  # X-Real-IP as Caddy sets it, and the probe as the browser's user agent
  headers = {"Content-Type": "text/plain", "User-Agent": PROBE_USER_AGENT, "X-Real-IP": PROBE_IP}
  return await client.post(EVENT_ROUTE, content=body, headers=headers)


async def write_cycle(redis_db: Redis, settings: Settings) -> int:
  """One writer cycle from the stream into ClickHouse; returns the rows it stored."""
  clickhouse = ClickHouse(settings)
  try:
    return await run_once(redis_db, clickhouse, batch_max=100, flush_ms=200, stop=asyncio.Event())
  finally:
    await clickhouse.close()


def leaks(found: Found) -> list[tuple[str, str]]:
  """Every (where, probe) pair where a probe string sits inside a found string."""
  return [(where, probe) for where, value in found for probe in PROBES if probe in value]


def as_text(value: object) -> str:
  """A Redis reply as text; the client decodes replies, but bytes would still be searched."""
  return value.decode(errors="backslashreplace") if isinstance(value, bytes) else str(value)


async def redis_texts(redis_db: Redis) -> Found:
  """Every key name and every value of every key in the test's Redis database."""
  found: Found = []
  async for raw_key in redis_db.scan_iter(count=1000):
    key = as_text(raw_key)
    found.append(("redis key", key))
    kind = as_text(await redis_db.type(key))
    values: list[object]
    if kind == "string":
      values = [await redis_db.get(key)]
    elif kind == "hash":
      mapping = await redis_db.hgetall(key)
      values = [item for pair in mapping.items() for item in pair]
    elif kind == "stream":
      entries = await redis_db.xrange(key) or []
      values = []
      for entry_id, fields in entries:
        values += [entry_id, *(fields or {}).items()]
      # A group's and its consumers' names are stored too
      for group in await redis_db.xinfo_groups(key):
        values.append(group)
        values += await redis_db.xinfo_consumers(key, group["name"])
    elif kind == "zset":
      values = list(await redis_db.zrange(key, 0, -1, withscores=True))
    elif kind == "set":
      values = list(await redis_db.smembers(key))
    elif kind == "list":
      values = list(await redis_db.lrange(key, 0, -1))
    else:
      pytest.fail(f"Redis key {key} has a type the search doesn't read: {kind}")
    found += [(f"redis {kind} {key}", as_text(value)) for value in values]
  return found


async def clickhouse_texts(settings: Settings) -> Found:
  """Every row of every table in the test database, each formatted by ClickHouse as one line.

  Views are left out: a view stores nothing, and a materialized view writes into a table that
  is searched itself.
  """
  clickhouse = ClickHouse(settings)
  try:
    client = await clickhouse.client()
    tables = await client.query(
      "SELECT name FROM system.tables"
      " WHERE database = currentDatabase() AND engine NOT LIKE '%View' ORDER BY name"
    )
    names = [row[0] for row in tables.result_rows]
    assert {"events", "sessions"} <= set(names), names
    found: Found = []
    for table in names:
      # Every column, aggregate states included, as the server prints the row
      result = await client.query(f"SELECT formatRow('TabSeparated', *) FROM {table}")  # noqa: S608
      found += [(f"clickhouse {table}", row[0]) for row in result.result_rows]
    return found
  finally:
    await clickhouse.close()


async def postgres_texts(db_engine: AsyncEngine) -> Found:
  """Every row of every table in mieru_test outside the system catalogs, as row_to_json text.

  A public table is named bare (`postgres sites`), any other with its schema.
  """
  async with db_engine.connect() as connection:
    tables = await connection.execute(
      text(
        "SELECT table_schema, table_name FROM information_schema.tables"
        " WHERE table_schema NOT IN ('pg_catalog', 'information_schema')"
        " AND table_type = 'BASE TABLE' ORDER BY table_schema, table_name"
      )
    )
    found: Found = []
    for schema, table in tables.all():
      rows = await connection.scalars(
        text(f'SELECT row_to_json(t)::text FROM "{schema}"."{table}" AS t')  # noqa: S608 (catalog names)
      )
      where = f"postgres {table}" if schema == "public" else f"postgres {schema}.{table}"
      found += [(where, row) for row in rows.all()]
  return found


# Criterion 1: no trace of the probe in Redis, ClickHouse, Postgres, the logs or a span


async def test_no_probe_ip_or_user_agent_anywhere(
  settings: Settings,
  live_site: Site,
  live_owner: Account,
  redis_db: Redis,
  db_engine: AsyncEngine,
  telemetry: TelemetryProbe,
  capfd: pytest.CaptureFixture[str],
) -> None:
  domain = live_site.domain
  bodies = [
    tracker_body("pageview", f"https://{domain}/", domain=domain),
    tracker_body("pageview", f"https://{domain}/pricing?tab=2", domain=domain),
    tracker_body("signup", f"https://{domain}/pricing", domain=domain, props={"plan": "pro"}),
  ]

  # The real ingest app: its startup loads the committed site and today's salts
  async with serve(create_ingest_app(settings)) as client:
    responses = [await post_probe(client, body) for body in bodies]
  # Kept, so the IP and the user agent were really read for the visitor id
  assert [response.status_code for response in responses] == [202, 202, 202]
  assert [response.headers.get("x-mieru-dropped") for response in responses] == [None] * 3

  # The same browser on the dashboard: a failed login, which the login limiter counts in
  # Redis, then the right password, which stores a session in Postgres, and one request on it
  probe_headers = {"X-Real-IP": PROBE_IP, "User-Agent": PROBE_USER_AGENT}
  async with serve(create_api_app(settings)) as api:
    failed = await api.post(
      LOGIN, json={"email": live_owner.email, "password": WRONG_PASSWORD}, headers=probe_headers
    )
    logged_in = await api.post(
      LOGIN,
      json={"email": live_owner.email, "password": live_owner.password},
      headers=probe_headers,
    )
    # The cookie is sent by hand, so the request carries exactly the probe's headers
    api.cookies.clear()
    me = await api.get(ME, headers=probe_headers | cookie(session_cookie(logged_in).value))
  assert failed.status_code == 401, failed.text
  assert logged_in.status_code == 200, logged_in.text
  assert me.status_code == 200, me.text
  assert me.json()["email"] == live_owner.email

  # Before the writer, the raw user agent waits in the stream (conventions.md, guarantee 4):
  # the Redis search reads stream values, and the IP was never written at all
  before_writer = await redis_texts(redis_db)
  assert await redis_db.xlen(STREAM) == 3
  assert {probe for _, probe in leaks(before_writer)} == {PROBE_USER_AGENT, "MieruPrivacyProbe"}

  assert await write_cycle(redis_db, settings) == 3

  in_redis = await redis_texts(redis_db)
  in_clickhouse = await clickhouse_texts(settings)
  in_postgres = await postgres_texts(db_engine)
  spans = telemetry.spans()
  in_spans = [(f"span {span.name}", value) for span in spans for value in span_texts(span)]
  logs = "".join(capfd.readouterr())

  # Each search saw the test's own data, so finding nothing means something
  assert any(where.startswith("redis key") for where, _ in in_redis)
  site_rows = [
    value for where, value in in_clickhouse if where == "clickhouse events" and domain in value
  ]
  assert len([value for value in site_rows if "pageview" in value or "signup" in value]) >= 3
  assert any(where == "clickhouse sessions" for where, _ in in_clickhouse)
  assert any(domain in value for where, value in in_postgres if where == "postgres sites")
  assert any(live_owner.email in value for where, value in in_postgres if where == "postgres users")
  assert len([where for where, _ in in_postgres if where == "postgres auth_sessions"]) > 0
  assert {f"POST {EVENT_ROUTE}", f"POST {LOGIN}", f"GET {ME}"} <= {span.name for span in spans}
  assert "request_finished" in logs
  assert LOGIN in logs

  assert leaks(in_redis) == []
  assert leaks(in_clickhouse) == []
  assert leaks(in_postgres) == []
  assert leaks(in_spans) == []
  assert [probe for probe in PROBES if probe in logs] == []


# Criterion 2: a new visitor id each day, and the salt from the day before yesterday deleted


async def test_visitor_ids_differ_across_days_and_old_salt_is_deleted(
  settings: Settings, live_site: Site, redis_db: Redis, db_session: AsyncSession
) -> None:
  domain = live_site.domain
  app = create_ingest_app(settings)
  responses = []
  async with serve(app) as client:
    for day in (DAY_ONE, DAY_TWO):
      with time_machine.travel(datetime.combine(day, time(12), tzinfo=UTC), tick=False):
        # The day's salts, created in the test's session and loaded into the app's cache
        await load_caches(app, db_session)
        body = tracker_body("pageview", f"https://{domain}/", domain=domain)
        responses.append(await post_probe(client, body))
  assert [response.status_code for response in responses] == [202, 202]
  assert [response.headers.get("x-mieru-dropped") for response in responses] == [None, None]

  assert await write_cycle(redis_db, settings) == 2
  clickhouse = ClickHouse(settings)
  try:
    ch = await clickhouse.client()
    result = await ch.query(
      "SELECT toDate(timestamp), visitor_id FROM events WHERE site_id = {site_id:UInt32}"
      " ORDER BY timestamp",
      parameters={"site_id": live_site.id},
    )
  finally:
    await clickhouse.close()

  rows = result.result_rows
  # One browser on one IP, one view a day: a different visitor each day
  assert [row[0] for row in rows] == [DAY_ONE, DAY_TWO]
  day_one_id, day_two_id = (row[1] for row in rows)
  assert 0 not in (day_one_id, day_two_id)
  assert day_one_id != day_two_id

  # The rotation on day three keeps yesterday's salt and deletes the day before yesterday's
  with time_machine.travel(datetime.combine(DAY_THREE, time(0, 5), tzinfo=UTC), tick=False):
    rotation = await rotate_salts(db_session, clock.today())
  remaining = await get_salts(db_session, [DAY_ONE, DAY_TWO, DAY_THREE, DAY_FOUR])
  assert rotation.deleted >= 1
  assert sorted(remaining) == [DAY_TWO, DAY_THREE, DAY_FOUR]
