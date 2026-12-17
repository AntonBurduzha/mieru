from typing import Literal

from pydantic import BaseModel


class PipelineHealth(BaseModel):
  """The stream between ingest and the writer: its length and the age of its oldest entry.

  `status` is `behind` when the oldest entry is older than PIPELINE_MAX_AGE_S, and `error`,
  with both numbers null, when Redis doesn't answer.
  """

  status: Literal["ok", "behind", "error"]
  stream_length: int | None
  oldest_age_s: int | None
