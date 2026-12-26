from datetime import datetime
from uuid import UUID

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from mieru.models import User


async def insert_user(session: AsyncSession, email: str, password_hash: str) -> User:
  """Add a user and flush. A taken email raises IntegrityError."""
  user = User(email=email, password_hash=password_hash)
  session.add(user)
  await session.flush()
  return user


async def get_user(session: AsyncSession, user_id: UUID) -> User | None:
  """The user with this id, or None."""
  return await session.get(User, user_id)


async def get_user_by_email(
  session: AsyncSession, email: str, *, lock: bool = False
) -> User | None:
  """The user with this email, already normalized, or None.

  lock=True holds a FOR SHARE lock until the transaction ends: a verify that would change the
  password waits for it, and the row is read fresh, not from the session's identity map.
  """
  statement = select(User).where(User.email == email)
  if lock:
    statement = statement.with_for_update(read=True).execution_options(populate_existing=True)
  return await session.scalar(statement)


async def set_password_hash(session: AsyncSession, user: User, password_hash: str) -> None:
  """Replace the user's password hash."""
  user.password_hash = password_hash
  await session.flush()


async def verify_user(
  session: AsyncSession, user_id: UUID, password_hash: str, at: datetime
) -> bool:
  """Mark the email verified and set the password, only if not verified yet; return whether it did.

  The condition is in the UPDATE itself: Postgres checks it again after any lock it waited on,
  so of two links opened at once, or a link left from before, only the first counts.
  """
  statement = (
    update(User)
    .where(User.id == user_id, User.email_verified_at.is_(None))
    .values(email_verified_at=at, password_hash=password_hash)
    .returning(User.id)
  )
  return (await session.execute(statement)).scalar_one_or_none() is not None


async def reset_user_password(
  session: AsyncSession, user_id: UUID, *, old_hash: str, new_hash: str, at: datetime
) -> bool:
  """Set a new password, and verify the email if it wasn't, only if the password is still
  old_hash; return whether it did.

  As in verify_user, the condition is in the UPDATE: of two links opened at once, or a link
  asked for before another password change, only the first counts.
  """
  statement = (
    update(User)
    .where(User.id == user_id, User.password_hash == old_hash)
    .values(password_hash=new_hash, email_verified_at=func.coalesce(User.email_verified_at, at))
    .returning(User.id)
  )
  return (await session.execute(statement)).scalar_one_or_none() is not None
