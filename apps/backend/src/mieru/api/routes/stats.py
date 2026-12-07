from datetime import date
from typing import Annotated

from fastapi import APIRouter, Query

from mieru.api.deps import ClickHouseDep, CurrentUser, DbSession
from mieru.api.routes.sites import SiteId
from mieru.schemas.stats import AggregateOut, TimeseriesOut
from mieru.services import stats
from mieru.stats.periods import Interval, Period

router = APIRouter(prefix="/api/v1", tags=["stats"])

# The dates ClickHouse's DateTime can hold (1970 to early 2106). Outside them a date is
# FastAPI's own 422; at year 1 or 9999 the period arithmetic would overflow into a 500
FIRST_DATE = date(1970, 1, 1)
LAST_DATE = date(2105, 12, 31)

# from is a Python keyword, so the parameter has another name and from as its alias
DateFrom = Annotated[date | None, Query(alias="from", ge=FIRST_DATE, le=LAST_DATE)]
DateTo = Annotated[date | None, Query(alias="to", ge=FIRST_DATE, le=LAST_DATE)]


@router.get("/sites/{site_id}/stats/aggregate")
async def aggregate(
  site_id: SiteId,
  current: CurrentUser,
  session: DbSession,
  clickhouse: ClickHouseDep,
  period: Period = "30d",
  date_from: DateFrom = None,
  date_to: DateTo = None,
  metrics: str | None = None,
  filters: str | None = None,
) -> AggregateOut:
  """Headline numbers for a period: each metric asked for, in that order."""
  return await stats.get_aggregate(
    session,
    clickhouse,
    current.user_id,
    site_id,
    period=period,
    date_from=date_from,
    date_to=date_to,
    metrics=metrics,
    filters=filters,
  )


# exclude_none: a point carries only the metrics asked for
@router.get("/sites/{site_id}/stats/timeseries", response_model_exclude_none=True)
async def timeseries(
  site_id: SiteId,
  current: CurrentUser,
  session: DbSession,
  clickhouse: ClickHouseDep,
  period: Period = "30d",
  date_from: DateFrom = None,
  date_to: DateTo = None,
  metrics: str | None = None,
  filters: str | None = None,
  interval: Interval | None = None,
) -> TimeseriesOut:
  """The trend for a period, one point per hour or day, zeros included."""
  return await stats.get_timeseries(
    session,
    clickhouse,
    current.user_id,
    site_id,
    period=period,
    date_from=date_from,
    date_to=date_to,
    metrics=metrics,
    filters=filters,
    interval=interval,
  )
