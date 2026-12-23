import uuid
from datetime import datetime
from typing import Annotated, Any, ClassVar

from sqlalchemy import DateTime, ForeignKey, MetaData, Text, text
from sqlalchemy.orm import DeclarativeBase, mapped_column

from mieru.core import clock

NAMING_CONVENTION = {
  "pk": "pk_%(table_name)s",
  "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
  "uq": "uq_%(table_name)s_%(column_0_name)s",
  "ck": "ck_%(table_name)s_%(constraint_name)s",
  "ix": "ix_%(column_0_label)s",
}

UuidPk = Annotated[
  uuid.UUID, mapped_column(primary_key=True, server_default=text("gen_random_uuid()"))
]
CreatedAt = Annotated[datetime, mapped_column(default=clock.now)]
UserFk = Annotated[uuid.UUID, mapped_column(ForeignKey("users.id", ondelete="cascade"))]


class Base(DeclarativeBase):
  """Parent of every table: one MetaData, constraint names, column types per Python type"""

  metadata = MetaData(naming_convention=NAMING_CONVENTION)
  type_annotation_map: ClassVar[dict[Any, Any]] = {
    str: Text(),
    datetime: DateTime(timezone=True),
  }
