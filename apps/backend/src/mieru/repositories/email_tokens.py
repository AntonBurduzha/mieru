from datetime import datetime
from uuid import UUID

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from mieru.models import EmailToken


async def insert_email_token(
  session: AsyncSession,
  user_id: UUID,
  token_hash: str,
  purpose: str,
  expires_at: datetime,
  *,
  password_hash: str,
) -> EmailToken:
  """Store a link's token by its hash, with the password it sets, and flush."""
  email_token = EmailToken(
    user_id=user_id,
    token_hash=token_hash,
    purpose=purpose,
    password_hash=password_hash,
    expires_at=expires_at,
  )
  session.add(email_token)
  await session.flush()
  return email_token


async def get_usable_email_token(
  session: AsyncSession, token_hash: str, purpose: str, now: datetime
) -> EmailToken | None:
  """The link with this hash and purpose, if it is unused and unexpired.

  No row lock: verify_user's conditional UPDATE on the user lets only the first click count,
  and locking the link too would deadlock two links opened at once.
  """
  statement = select(EmailToken).where(
    EmailToken.token_hash == token_hash,
    EmailToken.purpose == purpose,
    EmailToken.used_at.is_(None),
    EmailToken.expires_at > now,
  )
  return await session.scalar(statement)


async def delete_unused_email_tokens(session: AsyncSession, user_id: UUID, purpose: str) -> None:
  """Delete the user's unused links of this purpose: once one is used, the others stop working."""
  await session.execute(
    delete(EmailToken).where(
      EmailToken.user_id == user_id,
      EmailToken.purpose == purpose,
      EmailToken.used_at.is_(None),
    )
  )
