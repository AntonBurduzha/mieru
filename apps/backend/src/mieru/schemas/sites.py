from datetime import datetime
from typing import Annotated
from uuid import UUID

from pydantic import BaseModel, Field

# Room for a pasted URL around a 253-character name; the service checks the name itself
DomainInput = Annotated[str, Field(max_length=300)]
TimezoneInput = Annotated[str, Field(max_length=64)]


class SiteCreate(BaseModel):
  domain: DomainInput
  timezone: TimezoneInput = "UTC"


class SiteUpdate(BaseModel):
  """Only the fields given change."""

  domain: DomainInput | None = None
  timezone: TimezoneInput | None = None


class SiteOut(BaseModel):
  """A site as the dashboard sees it, with the snippet its owner pastes."""

  id: int
  organization_id: UUID
  domain: str
  timezone: str
  status: str
  created_at: datetime
  snippet: str


class InstallCheck(BaseModel):
  """Has any event of the site reached ClickHouse yet?"""

  installed: bool
