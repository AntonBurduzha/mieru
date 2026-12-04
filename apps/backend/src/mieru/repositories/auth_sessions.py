from datetime import datetime
from uuid import UUID

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from mieru.models import AuthSession


async def insert_auth_session(
  session: AsyncSession, user_id: UUID, token_hash: str, expires_at: datetime
) -> AuthSession:
  """Store a new login by its token's hash, and flush."""
  auth_session = AuthSession(user_id=user_id, token_hash=token_hash, expires_at=expires_at)
  session.add(auth_session)
  await session.flush()
  return auth_session


async def get_live_auth_session(
  session: AsyncSession, token_hash: str, now: datetime
) -> AuthSession | None:
  """The login with this token hash, unless it has expired."""
  statement = select(AuthSession).where(
    AuthSession.token_hash == token_hash, AuthSession.expires_at > now
  )
  return await session.scalar(statement)


async def delete_auth_session(session: AsyncSession, token_hash: str) -> bool:
  """Delete the login with this token hash; return whether there was one."""
  statement = (
    delete(AuthSession).where(AuthSession.token_hash == token_hash).returning(AuthSession.id)
  )
  return (await session.execute(statement)).scalar_one_or_none() is not None


async def delete_user_auth_sessions(session: AsyncSession, user_id: UUID) -> list[str]:
  """Delete every login of the user; return their token hashes, to clear their cache keys."""
  statement = (
    delete(AuthSession).where(AuthSession.user_id == user_id).returning(AuthSession.token_hash)
  )
  return list((await session.scalars(statement)).all())
