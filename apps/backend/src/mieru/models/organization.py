from sqlalchemy.orm import Mapped

from mieru.models.base import Base, CreatedAt, UuidPk


class Organization(Base):
  """A customer account. It owns sites; from T16, users belong to it through memberships"""

  __tablename__ = "organizations"
  id: Mapped[UuidPk]
  name: Mapped[str]
  created_at: Mapped[CreatedAt]
