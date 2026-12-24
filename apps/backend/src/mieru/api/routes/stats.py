from typing import Annotated

from fastapi import APIRouter, Query

from mieru.api.deps import ClickHouseDep, CurrentUser, DbSession, RedisClient
from mieru.api.routes.sites import SiteId
from mieru.schemas.stats import AggregateOut, BreakdownOut, RealtimeOut, StatsRange, TimeseriesOut
from mieru.services import stats
from mieru.stats.breakdowns import BreakdownProperty
from mieru.stats.periods import Compare, Interval

router = APIRouter(prefix="/api/v1", tags=["stats"])

Range = Annotated[StatsRange, Query()]
# property shadows a builtin, so the parameter is "by". It may be missing here: the service
# refuses that after the membership check, so another organization's site stays a 404
By = Annotated[BreakdownProperty | None, Query(alias="property")]
# A "show more" page holds at most 100 rows; 1,000 pages keep the offset far from overflow
Limit = Annotated[int, Query(ge=1, le=100)]
Page = Annotated[int, Query(ge=1, le=1000)]


@router.get("/sites/{site_id}/stats/aggregate")
async def aggregate(
  site_id: SiteId,
  current: CurrentUser,
  session: DbSession,
  redis: RedisClient,
  clickhouse: ClickHouseDep,
  stats_range: Range,
  compare: Compare | None = None,
) -> AggregateOut:
  """Headline numbers for a period: each metric asked for, in that order."""
  return await stats.get_aggregate(
    session, redis, clickhouse, current.user_id, site_id, stats_range, compare=compare
  )


# exclude_none: a point carries only the metrics asked for, comparison only with compare
@router.get("/sites/{site_id}/stats/timeseries", response_model_exclude_none=True)
async def timeseries(
  site_id: SiteId,
  current: CurrentUser,
  session: DbSession,
  redis: RedisClient,
  clickhouse: ClickHouseDep,
  stats_range: Range,
  interval: Interval | None = None,
  compare: Compare | None = None,
) -> TimeseriesOut:
  """The trend for a period, one point per hour or day, zeros included."""
  return await stats.get_timeseries(
    session,
    redis,
    clickhouse,
    current.user_id,
    site_id,
    stats_range,
    interval=interval,
    compare=compare,
  )


# exclude_none: a row carries its property and the metrics asked; next_page only when set
@router.get("/sites/{site_id}/stats/breakdown", response_model_exclude_none=True)
async def breakdown(
  site_id: SiteId,
  current: CurrentUser,
  session: DbSession,
  redis: RedisClient,
  clickhouse: ClickHouseDep,
  # property comes first among the query parameters, as the schema has it; the * lets the
  # range, which has no default, follow it
  *,
  by: By = None,
  stats_range: Range,
  limit: Limit = 10,
  page: Page = 1,
) -> BreakdownOut:
  """The top values of a property for a period, one page at a time."""
  return await stats.get_breakdown(
    session, redis, clickhouse, current.user_id, site_id, stats_range, by=by, limit=limit, page=page
  )


@router.get("/sites/{site_id}/stats/realtime")
async def realtime(
  site_id: SiteId,
  current: CurrentUser,
  session: DbSession,
  redis: RedisClient,
  clickhouse: ClickHouseDep,
) -> RealtimeOut:
  """Current visitors: anyone with an event in the last 5 minutes."""
  return await stats.get_realtime(session, redis, clickhouse, current.user_id, site_id)
