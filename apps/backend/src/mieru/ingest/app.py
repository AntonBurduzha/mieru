import asyncio
from collections.abc import AsyncIterator
from contextlib import AsyncExitStack, asynccontextmanager, suppress
from pathlib import Path

import maxminddb
import structlog
from fastapi import FastAPI
from opentelemetry import metrics

from mieru.core import clock, redis
from mieru.core.config import Settings, get_settings
from mieru.core.errors import register_exception_handlers
from mieru.core.logging import RequestContextMiddleware, configure_logging
from mieru.core.telemetry import (
  FASTAPI_TELEMETRY_OFF,
  TelemetryMiddleware,
  setup_telemetry,
  start_at_zero,
)
from mieru.db.session import make_engine, make_sessionmaker
from mieru.ingest import routes
from mieru.ingest.bots import spam_domains
from mieru.ingest.counters import Counters, report, report_forever
from mieru.ingest.delivery import Delivery
from mieru.ingest.geo import Geo, open_geo
from mieru.ingest.refresh import REFRESH_TIMEOUT_S, refresh_forever, refresh_once
from mieru.ingest.salts import SaltCache
from mieru.ingest.site_cache import SiteCache
from mieru.ingest.tracker import TRACKER_PATH, load_tracker

log = structlog.get_logger(__name__)
meter = metrics.get_meter(__name__)

request_counter = meter.create_counter(
  "mieru.ingest.requests", description="Ingest requests, by route and status"
)
request_duration = meter.create_histogram(
  "mieru.ingest.duration", unit="s", description="Ingest request duration, by route"
)


async def stop(task: asyncio.Task[None]) -> None:
  """Cancel a background task and wait until it has finished."""
  task.cancel()
  with suppress(asyncio.CancelledError):
    await task


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
  """Open Redis and Postgres, and load the caches and the script before the first request."""
  settings: Settings = app.state.settings
  async with AsyncExitStack() as stack:
    # Runs last on the way out, so spans and metrics of the shutdown are exported too
    stack.push_async_callback(asyncio.to_thread, app.state.telemetry.flush)
    # the same shape as the api, so clients added later close on a failed startup too
    app.state.redis = redis.connect(settings)
    stack.push_async_callback(app.state.redis.aclose)
    engine = make_engine(settings)
    stack.push_async_callback(engine.dispose)
    sessions = make_sessionmaker(engine)

    app.state.sites = SiteCache()
    app.state.salts = SaltCache()
    # No Postgres, no start. A query that hangs fails the start too, so Docker restarts it
    async with asyncio.timeout(REFRESH_TIMEOUT_S), sessions() as session:
      await refresh_once(session, app.state.sites, app.state.salts, today=clock.today())
    task = asyncio.create_task(
      refresh_forever(sessions, app.state.sites, app.state.salts, redis=app.state.redis)
    )
    stack.push_async_callback(stop, task)

    app.state.delivery = Delivery(
      app.state.redis,
      high_water=settings.stream_high_water,
      fallback_size=settings.ingest_fallback_queue,
    )
    app.state.counters = Counters()
    # With nothing accepted, the drops alert then divides by a zero rate, which fires,
    # instead of by a missing series, which reads as OK
    start_at_zero(routes.accepted_counter)
    # The stack runs its callbacks in reverse. On the way out the two tasks stop first,
    # then the held events are written, then the last counts are logged, then Redis closes
    stack.callback(report, app.state.counters)
    stack.push_async_callback(app.state.delivery.flush)
    stack.push_async_callback(stop, asyncio.create_task(app.state.delivery.run()))
    stack.push_async_callback(stop, asyncio.create_task(report_forever(app.state.counters)))

    spam = await asyncio.to_thread(spam_domains)
    app.state.geo = await load_geo(settings.geoip_db_path)
    # Closed first on the way out, once requests have stopped. A late lookup would get ZZ
    stack.callback(app.state.geo.close)
    built = app.state.geo.build_date
    app.state.tracker = await asyncio.to_thread(load_tracker, app.state.tracker_path)
    if app.state.tracker is None:
      # Events never need the script: a missing build costs /js/p.js, not collection
      log.warning("tracker_missing", path=str(app.state.tracker_path))
    log.info(
      "startup_complete",
      env=settings.env,
      version=settings.git_sha,
      sites=len(app.state.sites),
      spam_domains=len(spam),
      geoip=built.isoformat() if built is not None else None,
    )
    yield
  log.info("shutdown_complete")


async def load_geo(path: Path) -> Geo:
  """Open the country file; without a usable one, warn and give a Geo that answers ZZ."""
  try:
    return await asyncio.to_thread(open_geo, path)
  # ValueError: maxminddb without its C extension refuses MODE_MMAP_EXT
  except (OSError, ValueError, maxminddb.InvalidDatabaseError) as exc:
    # Events never need the country: a missing file costs the countries, not collection
    log.warning("geoip_unavailable", path=str(path), error_type=type(exc).__name__)
    return Geo()


def create_app(settings: Settings | None = None, *, tracker_path: Path = TRACKER_PATH) -> FastAPI:
  """Build the ingest app. uvicorn calls it with --factory; tests pass their own Settings.

  tracker_path is the built p.js; tests pass a file of their own, or none.
  """
  if settings is None:
    settings = get_settings()
  configure_logging(service="ingest", env=settings.env)
  telemetry = setup_telemetry(settings, service="ingest")
  app = FastAPI(
    title="Mieru ingest",
    version=settings.git_sha,
    lifespan=lifespan,
    openapi_url=None,
    docs_url=None,
    redoc_url=None,
    telemetry=FASTAPI_TELEMETRY_OFF,
  )
  app.state.settings = settings
  app.state.telemetry = telemetry
  app.state.tracker_path = tracker_path
  app.add_middleware(RequestContextMiddleware, access_log=False)
  # Added last, so it runs first: the request's logs carry its trace_id
  app.add_middleware(TelemetryMiddleware, requests=request_counter, duration=request_duration)
  register_exception_handlers(app, hide_internal_errors=settings.env != "local")
  app.include_router(routes.router)
  return app
