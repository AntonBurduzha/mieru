import asyncio
import os
import signal
import sys
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from itertools import count
from pathlib import Path

import httpx
import pytest
import time_machine
from alembic import command
from alembic.config import Config
from clickhouse_connect.driver.asyncclient import AsyncClient
from fastapi import FastAPI
from pydantic import AnyHttpUrl, PostgresDsn, RedisDsn, Secret
from redis.asyncio import Redis
from sqlalchemy import NullPool, text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, create_async_engine
from tests.factories import make_geoip_db

from mieru.api.app import create_app as create_api_app
from mieru.core import clock, redis
from mieru.core.clickhouse import ClickHouse
from mieru.core.config import Settings, get_settings
from mieru.db.session import make_engine
from mieru.ingest.app import create_app as create_ingest_app
from mieru.tools.ch_migrate import migrate

BACKEND_DIR = Path(__file__).resolve().parents[2]
CLICKHOUSE_DIR = BACKEND_DIR / "clickhouse"

TEST_DATABASE = "mieru_test"
# The stats reader on a port where nothing listens
DEAD_READER_URL = "http://mieru_reader:mieru@127.0.0.1:1/mieru_test"

# The test country file: documentation ranges only (RFC 5737, RFC 3849). 203.0.113.0/24,
# the privacy probe's range, stays out, so its events keep ZZ
GEOIP_NETWORKS = {"198.51.100.0/24": "NL", "2001:db8::/32": "DE"}
# Written while time stands here, so its build day is known: 2026-11-02
GEOIP_BUILT = datetime(2026, 11, 2, 3, 0, tzinfo=UTC)

# ClickHouse site ids for tests: each next() gives the following number. Real sites in
# a developer's database start at 1, so a test row never looks like one of theirs
_site_ids = count(100_000)


def with_database(url: str, database: str) -> str:
  """The URL with its last path segment, the database name, replaced"""
  return url.rsplit("/", 1)[0] + "/" + database


@pytest.fixture(scope="session")
def geoip_db(tmp_path_factory: pytest.TempPathFactory) -> Path:
  """A country file for the run: 198.51.100.0/24 is NL and 2001:db8::/32 is DE"""
  with time_machine.travel(GEOIP_BUILT, tick=False):
    return make_geoip_db(tmp_path_factory.mktemp("geoip") / "country.mmdb", GEOIP_NETWORKS)


@pytest.fixture(scope="session")
def settings(geoip_db: Path) -> Settings:
  """The developer's settings for tests: ENV=test, Redis 15, mieru_test, the test country file"""
  base = get_settings()
  redis_url = with_database(str(base.redis_url.get_secret_value()), "15")
  database_url = with_database(str(base.database_url.get_secret_value()), TEST_DATABASE)
  clickhouse_url = with_database(str(base.clickhouse_url.get_secret_value()), TEST_DATABASE)
  update: dict[str, object] = {
    "env": "test",
    "redis_url": Secret(RedisDsn(redis_url)),
    "database_url": Secret(PostgresDsn(database_url)),
    "clickhouse_url": Secret(AnyHttpUrl(clickhouse_url)),
    "geoip_db_path": geoip_db,
  }
  # The read-only user (T18), on mieru_test too. Only when .env has CLICKHOUSE_READER_URL:
  # without it the reader falls back to clickhouse_url, and test_reader.py says what's missing
  reader_url = base.clickhouse_reader_url
  if reader_url is not None:
    reader_test_url = with_database(str(reader_url.get_secret_value()), TEST_DATABASE)
    update["clickhouse_reader_url"] = Secret(AnyHttpUrl(reader_test_url))
  return base.model_copy(update=update)


@pytest.fixture(scope="session")
async def admin_engine() -> AsyncIterator[AsyncEngine]:
  """A connection to the developer's own database, for CREATE and DROP DATABASE"""
  # Postgres refuses CREATE DATABASE inside a transaction, hence AUTOCOMMIT
  engine = create_async_engine(
    str(get_settings().database_url.get_secret_value()),
    isolation_level="AUTOCOMMIT",
    poolclass=NullPool,
  )
  yield engine
  await engine.dispose()


@pytest.fixture(scope="session")
def alembic_config() -> Callable[[str], Config]:
  """A function that builds the Alembic config for the database at a URL"""

  def build(url: str) -> Config:
    config = Config(str(BACKEND_DIR / "alembic.ini"))
    # ConfigParser reads % as interpolation, so a % in a password must be doubled
    config.set_main_option("sqlalchemy.url", url.replace("%", "%%"))
    config.attributes["configure_logger"] = False
    return config

  return build


@pytest.fixture(scope="session", autouse=True)
async def test_database(
  settings: Settings, admin_engine: AsyncEngine, alembic_config: Callable[[str], Config]
) -> None:
  """Create mieru_test if it's missing and migrate it to the latest revision, once per run"""
  async with admin_engine.connect() as conn:
    exists = await conn.scalar(
      text("SELECT 1 FROM pg_database WHERE datname = :name"), {"name": TEST_DATABASE}
    )
    if not exists:
      await conn.execute(text(f"CREATE DATABASE {TEST_DATABASE}"))
  # env.py calls asyncio.run(), which can't start inside this running loop: use a thread
  config = alembic_config(str(settings.database_url.get_secret_value()))
  await asyncio.to_thread(command.upgrade, config, "head")


@pytest.fixture(scope="session", autouse=True)
async def ch_test_database(settings: Settings) -> datetime:
  """Drop, create and migrate mieru_test in ClickHouse, once per run; returns when it began"""
  started = clock.now()
  # A client can't connect to a database that doesn't exist, so the developer's own
  # database runs the DDL
  admin = ClickHouse(get_settings())
  try:
    client = await admin.client()
    await client.command(f"DROP DATABASE IF EXISTS {TEST_DATABASE} SYNC")
    await client.command(f"CREATE DATABASE {TEST_DATABASE}")
  finally:
    await admin.close()
  test = ClickHouse(settings)
  try:
    await migrate(await test.client(), CLICKHOUSE_DIR)
  finally:
    await test.close()
  return started


@pytest.fixture(scope="session")
async def ch(settings: Settings, ch_test_database: datetime) -> AsyncIterator[AsyncClient]:
  """A ClickHouse client for mieru_test, shared by every test in the run"""
  clickhouse = ClickHouse(settings)
  yield await clickhouse.client()
  await clickhouse.close()


@pytest.fixture
def site_id() -> int:
  """A ClickHouse site_id that no other test in this run uses"""
  return next(_site_ids)


@pytest.fixture(scope="session")
async def db_engine(settings: Settings, test_database: None) -> AsyncIterator[AsyncEngine]:
  """The pool for mieru_test, shared by every test in the run"""
  engine = make_engine(settings)
  yield engine
  await engine.dispose()


@pytest.fixture
async def db_session(db_engine: AsyncEngine) -> AsyncIterator[AsyncSession]:
  """A session whose work, commits included, is rolled back when the test ends"""
  async with db_engine.connect() as connection:
    transaction = await connection.begin()
    # commit() and rollback() in the code under test act on a SAVEPOINT inside it
    session = AsyncSession(
      bind=connection, join_transaction_mode="create_savepoint", expire_on_commit=False
    )
    try:
      yield session
    finally:
      await session.close()
      await transaction.rollback()


@asynccontextmanager
async def serve(app: FastAPI) -> AsyncIterator[httpx.AsyncClient]:
  """Run the app's lifespan and give a client that calls it in-process."""
  # ASGITransport sends HTTP requests only; it never runs startup/shutdown, so we do it here
  async with app.router.lifespan_context(app):
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
      yield client


@pytest.fixture
async def api_client(settings: Settings) -> AsyncIterator[httpx.AsyncClient]:
  """A client for an API app"""
  async with serve(create_api_app(settings)) as client:
    yield client


@pytest.fixture
async def ingest_client(settings: Settings) -> AsyncIterator[httpx.AsyncClient]:
  """A client for an ingest app"""
  async with serve(create_ingest_app(settings)) as client:
    yield client


@pytest.fixture
async def redis_db(settings: Settings) -> AsyncIterator[Redis]:
  """Redis database 15, emptied before the test: the one the apps under test use"""
  client = redis.connect(settings)
  await client.flushdb()
  yield client
  await client.aclose()


async def eventually(check: Callable[[], Awaitable[bool]], *, timeout_s: float = 5) -> None:
  """Poll check() until it is true; raise TimeoutError after timeout_s seconds."""
  async with asyncio.timeout(timeout_s):
    # Another process changes the state, so there is no event to wait on
    while not await check():  # noqa: ASYNC110
      await asyncio.sleep(0.05)


@asynccontextmanager
async def entry_point(
  module: str, settings: Settings, **env: str
) -> AsyncIterator[asyncio.subprocess.Process]:
  """python -m module in a subprocess, on the test databases; killed if a test leaves it running"""
  test_env = {
    "ENV": "test",
    "DATABASE_URL": str(settings.database_url.get_secret_value()),
    "REDIS_URL": str(settings.redis_url.get_secret_value()),
    "CLICKHOUSE_URL": str(settings.clickhouse_url.get_secret_value()),
  }
  process = await asyncio.create_subprocess_exec(
    sys.executable,
    "-m",
    module,
    cwd=BACKEND_DIR,
    env=os.environ | test_env | env,
    stdout=asyncio.subprocess.PIPE,
    stderr=asyncio.subprocess.PIPE,
  )
  try:
    yield process
  finally:
    if process.returncode is None:
      process.kill()
      await process.wait()


async def stop(process: asyncio.subprocess.Process, *, timeout_s: float = 3) -> str:
  """Send SIGTERM and return the log, failing if the process outlives the timeout"""
  process.send_signal(signal.SIGTERM)
  async with asyncio.timeout(timeout_s):
    _stdout, stderr = await process.communicate()
  return stderr.decode()
