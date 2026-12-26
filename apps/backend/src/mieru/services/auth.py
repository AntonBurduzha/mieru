import asyncio
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from functools import cache
from uuid import UUID

import structlog
from redis.asyncio import Redis
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from mieru.core import clock
from mieru.core.email import Email, render_email
from mieru.core.errors import Conflict, InvalidToken, RateLimited, Unauthorized, ValidationFailed
from mieru.core.ratelimit import hit
from mieru.core.security import (
  hash_password,
  hash_token,
  is_common_password,
  needs_rehash,
  new_token,
  short_hash,
  verify_password,
)
from mieru.repositories.auth_sessions import (
  delete_auth_session,
  delete_user_auth_sessions,
  get_live_auth_session,
  insert_auth_session,
)
from mieru.repositories.email_tokens import (
  delete_unused_email_tokens,
  get_usable_email_token,
  insert_email_token,
)
from mieru.repositories.memberships import insert_membership, list_organizations
from mieru.repositories.organizations import insert_organization
from mieru.repositories.outbox_emails import insert_outbox_email
from mieru.repositories.users import (
  get_user,
  get_user_by_email,
  insert_user,
  reset_user_password,
  set_password_hash,
  verify_user,
)
from mieru.schemas.auth import Me, OrganizationOut

log = structlog.get_logger(__name__)

MIN_PASSWORD_LENGTH = 10
VERIFY_EMAIL = "verify_email"
VERIFY_LINK_TTL = timedelta(hours=24)
RESET_PASSWORD = "reset_password"  # noqa: S105 (a link purpose, not a password)
RESET_LINK_TTL = timedelta(hours=1)
LINK_PAGES = {VERIFY_EMAIL: "verify-email", RESET_PASSWORD: "reset-password"}
SESSION_CACHE_S = 60
LOGIN_PER_IP_PER_MINUTE = 5
LOGIN_PER_EMAIL_PER_HOUR = 10
REGISTER_PER_IP_PER_HOUR = 5
REGISTER_PER_EMAIL_PER_HOUR = 3
RESET_PER_IP_PER_HOUR = 5
RESET_PER_EMAIL_PER_HOUR = 3
INVALID_LOGIN = "Invalid email or password"
TOO_MANY = "Too many attempts, try again later"
INVALID_LINK = "This link is invalid or has expired"
NOT_LOGGED_IN = "Not logged in"
ALREADY_VERIFIED = "Your email is already verified"

# At most 4 argon2 hashes at once: 4 x 19 MiB, whatever the number of requests
_hashing = asyncio.Semaphore(4)


@dataclass(frozen=True)
class NewSession:
  """A login just opened: the token goes into the cookie and is never stored."""

  token: str
  user_id: UUID


@dataclass(frozen=True)
class CurrentSession:
  """Who is calling, from a valid session cookie."""

  user_id: UUID
  token_hash: str


async def _argon2[T](function: Callable[..., T], *args: str) -> T:
  """Run an argon2 call in a worker thread, never more than 4 at once."""
  async with _hashing:
    return await asyncio.to_thread(function, *args)


@cache
def _dummy_hash() -> str:
  """A hash to check against when the email is unknown, so that login takes as long."""
  return hash_password("not the password of anyone")


def normalize_email(email: str) -> str:
  return email.strip().lower()


def _limit_key(name: str, part: str, now: datetime, window_s: int) -> str:
  """The counter rl:<name>:<part>:<window> of the window now falls in."""
  return f"rl:{name}:{part}:{int(now.timestamp()) // window_s}"


async def _limited(
  redis: Redis, name: str, part: str, now: datetime, *, limit: int, window_s: int
) -> bool:
  """Count one attempt under rl:<name>:<part>:<window>; whether that window is now over limit."""
  return await hit(redis, _limit_key(name, part, now, window_s), window_s=window_s) > limit


def check_password(password: str) -> None:
  """Raise ValidationFailed for a password that is too short or too common."""
  if len(password) < MIN_PASSWORD_LENGTH:
    raise ValidationFailed(
      f"Password must have at least {MIN_PASSWORD_LENGTH} characters",
      details={"reason": "too_short"},
    )
  if is_common_password(password):
    raise ValidationFailed("Password is too common", details={"reason": "too_common"})


async def _forget_sessions(redis: Redis, token_hashes: list[str]) -> None:
  """Delete the cached lookups of deleted logins, so each one ends at once.

  Called after the commit, as logout does: a request in between can't cache the row again.
  """
  if token_hashes:
    await redis.delete(*(f"auth:{token_hash}" for token_hash in token_hashes))


async def _new_link(
  session: AsyncSession,
  user_id: UUID,
  purpose: str,
  password_hash: str,
  expires_at: datetime,
  app_base_url: str,
) -> str:
  """Store a new link of the purpose, carrying this password hash, and return it; the caller
  commits."""
  token = new_token()
  await insert_email_token(
    session, user_id, hash_token(token), purpose, expires_at, password_hash=password_hash
  )
  return f"{app_base_url}/{LINK_PAGES[purpose]}?token={token}"


def _link_email(email: str, link: str) -> Email:
  """The email that carries a verification link."""
  return render_email("verify_email", to=email, subject="Confirm your email for Mieru", link=link)


async def register(
  session: AsyncSession,
  redis: Redis,
  *,
  email: str,
  password: str,
  client_key: str,
  app_base_url: str,
) -> None:
  """Create an account and queue its link; a known email gets an email, never an error.

  The answer is the same either way, so registering can't tell whether an email has an account.
  Past 3 registrations an hour for one address, from any IP, nothing is done or sent, so
  nobody can flood an inbox with links. Each email goes into the outbox in the commit of the
  account and its link, so a registration is all or nothing; the worker sends it.
  """
  now = clock.now()
  if await _limited(
    redis, "register", client_key, now, limit=REGISTER_PER_IP_PER_HOUR, window_s=3600
  ):
    log.info("register_rate_limited", scope="ip")
    raise RateLimited(TOO_MANY)
  check_password(password)
  email = normalize_email(email)
  if await _limited(
    redis,
    "register-email",
    short_hash(email),
    now,
    limit=REGISTER_PER_EMAIL_PER_HOUR,
    window_s=3600,
  ):
    # The same 202 as a sent link: a 429 would tell that someone registered this address
    log.info("register_rate_limited", scope="email")
    return
  password_hash = await _argon2(hash_password, password)
  existing = await get_user_by_email(session, email)
  if existing is None:
    try:
      async with session.begin_nested():
        user = await insert_user(session, email, password_hash)
        organization = await insert_organization(session, email.split("@")[0])
        await insert_membership(session, user.id, organization.id, "owner")
    except IntegrityError:
      # Someone registered the same email a moment ago: answer as for a known email
      existing = await get_user_by_email(session, email)
      if existing is None:
        # Not a taken email, so some other constraint failed: never answer 202 for it
        raise
    else:
      log.info("user_registered", user_id=str(user.id), organization_id=str(organization.id))
      expires_at = now + VERIFY_LINK_TTL
      link = await _new_link(
        session, user.id, VERIFY_EMAIL, password_hash, expires_at, app_base_url
      )
      await insert_outbox_email(
        session, user.id, _link_email(email, link), now, expires_at=expires_at
      )
      await session.commit()
      return
  if existing.email_verified_at is None:
    # The first link may be lost, or someone else registered the address first. The account
    # stays as it is: only a link, opened from the inbox, sets the password it was sent with
    expires_at = now + VERIFY_LINK_TTL
    link = await _new_link(
      session, existing.id, VERIFY_EMAIL, password_hash, expires_at, app_base_url
    )
    await insert_outbox_email(
      session, existing.id, _link_email(email, link), now, expires_at=expires_at
    )
    await session.commit()
    return
  already = render_email(
    "already_registered",
    to=email,
    subject="You already have a Mieru account",
    login_url=f"{app_base_url}/login",
  )
  # No link in it, but as stale after a day as a verify email
  await insert_outbox_email(session, existing.id, already, now, expires_at=now + VERIFY_LINK_TTL)
  await session.commit()


async def resend_verification(
  session: AsyncSession, redis: Redis, *, user_id: UUID, app_base_url: str
) -> None:
  """Queue a new verification link for the logged-in user; opening it keeps their password.

  It counts under registration's per-address limit, so the two together send at most 3
  emails an hour to one inbox. Over it the answer is a 429: the caller owns the address.
  """
  now = clock.now()
  user = await get_user(session, user_id)
  if user is None:
    raise Unauthorized(NOT_LOGGED_IN)
  if await _limited(
    redis,
    "register-email",
    short_hash(user.email),
    now,
    limit=REGISTER_PER_EMAIL_PER_HOUR,
    window_s=3600,
  ):
    log.info("resend_rate_limited", user_id=str(user.id))
    raise RateLimited(TOO_MANY)
  if user.email_verified_at is not None:
    raise Conflict(ALREADY_VERIFIED)
  expires_at = now + VERIFY_LINK_TTL
  link = await _new_link(
    session, user.id, VERIFY_EMAIL, user.password_hash, expires_at, app_base_url
  )
  await insert_outbox_email(
    session, user.id, _link_email(user.email, link), now, expires_at=expires_at
  )
  await session.commit()
  log.info("verification_resent", user_id=str(user.id))


async def request_password_reset(
  session: AsyncSession, redis: Redis, *, email: str, client_key: str, app_base_url: str
) -> None:
  """Queue a one-hour reset link for the address's account; the same answer if it has none.

  Past 3 requests an hour for one address, known or not, nothing is done, so nobody can flood
  an inbox; only the per-IP limit answers 429.
  """
  now = clock.now()
  if await _limited(redis, "reset", client_key, now, limit=RESET_PER_IP_PER_HOUR, window_s=3600):
    log.info("reset_rate_limited", scope="ip")
    raise RateLimited(TOO_MANY)
  email = normalize_email(email)
  # Counted before the lookup, so a known and an unknown address are limited alike
  if await _limited(
    redis, "reset-email", short_hash(email), now, limit=RESET_PER_EMAIL_PER_HOUR, window_s=3600
  ):
    log.info("reset_rate_limited", scope="email")
    return
  user = await get_user_by_email(session, email)
  if user is None:
    log.info("password_reset_ignored", reason="unknown_email")
    return
  expires_at = now + RESET_LINK_TTL
  link = await _new_link(
    session, user.id, RESET_PASSWORD, user.password_hash, expires_at, app_base_url
  )
  message = render_email(
    "reset_password", to=user.email, subject="Reset your Mieru password", link=link
  )
  await insert_outbox_email(session, user.id, message, now, expires_at=expires_at)
  await session.commit()
  log.info("password_reset_requested", user_id=str(user.id))


async def reset_password(
  session: AsyncSession, redis: Redis, *, token: str, password: str, client_key: str
) -> None:
  """Use a reset link once: set the new password, verify the email, end every login.

  A refused password is answered before the limit and the link, so it uses up neither. No
  session is opened: the user logs in.
  """
  now = clock.now()
  check_password(password)
  if await _limited(
    redis, "reset-confirm", client_key, now, limit=RESET_PER_IP_PER_HOUR, window_s=3600
  ):
    log.info("reset_rate_limited", scope="confirm")
    raise RateLimited(TOO_MANY)
  email_token = await get_usable_email_token(session, hash_token(token), RESET_PASSWORD, now)
  if email_token is None:
    raise InvalidToken(INVALID_LINK)
  user = await get_user(session, email_token.user_id)
  if user is None:
    raise InvalidToken(INVALID_LINK)
  new_hash = await _argon2(hash_password, password)
  # The user row first, then the links, as verify_email does, so the two can't deadlock
  if not await reset_user_password(
    session, user.id, old_hash=email_token.password_hash, new_hash=new_hash, at=now
  ):
    raise InvalidToken(INVALID_LINK)
  email_token.used_at = now
  # Flushed first, so the delete below keeps this link as used history
  await session.flush()
  await delete_unused_email_tokens(session, user.id, RESET_PASSWORD)
  ended = await delete_user_auth_sessions(session, user.id)
  await session.commit()
  await _forget_sessions(redis, ended)
  # Wrong guesses before the reset would otherwise refuse the new password until the hour ends
  await redis.delete(_limit_key("login-email", short_hash(user.email), now, 3600))
  log.info("password_reset", user_id=str(user.id))


async def verify_email(session: AsyncSession, redis: Redis, token: str) -> None:
  """Use a verification link once: the email is verified, and the link's password is set.

  Whoever opens the link proves they own the address, so their registration's password wins.
  The user's other links and every login opened before it end.
  """
  now = clock.now()
  email_token = await get_usable_email_token(session, hash_token(token), VERIFY_EMAIL, now)
  if email_token is None:
    raise InvalidToken(INVALID_LINK)
  user_id = email_token.user_id
  # False when the email is already verified: a link left from before opens nothing
  if not await verify_user(session, user_id, email_token.password_hash, now):
    raise InvalidToken(INVALID_LINK)
  email_token.used_at = now
  # Flushed first, so the delete below keeps this link as used history
  await session.flush()
  await delete_unused_email_tokens(session, user_id, VERIFY_EMAIL)
  ended = await delete_user_auth_sessions(session, user_id)
  await session.commit()
  await _forget_sessions(redis, ended)
  log.info("email_verified", user_id=str(user_id))


async def login(
  session: AsyncSession,
  redis: Redis,
  *,
  email: str,
  password: str,
  client_key: str,
  ttl_days: int,
) -> NewSession:
  """Check the limits and the password, then open a session."""
  now = clock.now()
  email = normalize_email(email)
  # The IP first: a refused attempt doesn't count against the email
  if await _limited(redis, "login", client_key, now, limit=LOGIN_PER_IP_PER_MINUTE, window_s=60):
    log.info("login_rate_limited", scope="ip")
    raise RateLimited(TOO_MANY)
  if await _limited(
    redis, "login-email", short_hash(email), now, limit=LOGIN_PER_EMAIL_PER_HOUR, window_s=3600
  ):
    log.info("login_rate_limited", scope="email")
    raise RateLimited(TOO_MANY)
  # FOR SHARE until the commit: a verify committing meanwhile would otherwise miss the session
  # opened below, or have its new password overwritten by the rehash
  user = await get_user_by_email(session, email, lock=True)
  if user is None:
    # The same work as for a known email, so the time taken doesn't tell
    await _argon2(verify_password, await asyncio.to_thread(_dummy_hash), password)
    log.info("login_failed", reason="unknown_email")
    raise Unauthorized(INVALID_LOGIN)
  if not await _argon2(verify_password, user.password_hash, password):
    log.info("login_failed", reason="wrong_password", user_id=str(user.id))
    raise Unauthorized(INVALID_LOGIN)
  if needs_rehash(user.password_hash):
    await set_password_hash(session, user, await _argon2(hash_password, password))
  token = new_token()
  await insert_auth_session(session, user.id, hash_token(token), now + timedelta(days=ttl_days))
  await session.commit()
  log.info("login_succeeded", user_id=str(user.id))
  return NewSession(token=token, user_id=user.id)


async def authenticate(session: AsyncSession, redis: Redis, token: str | None) -> CurrentSession:
  """The session a cookie's token belongs to; raise Unauthorized when there is none."""
  if not token:
    raise Unauthorized(NOT_LOGGED_IN)
  token_hash = hash_token(token)
  key = f"auth:{token_hash}"
  # The client decodes replies (decode_responses=True), so a hit is a str
  cached = await redis.get(key)
  if isinstance(cached, str):
    return CurrentSession(user_id=UUID(cached), token_hash=token_hash)
  now = clock.now()
  auth_session = await get_live_auth_session(session, token_hash, now)
  if auth_session is None:
    raise Unauthorized(NOT_LOGGED_IN)
  # Never cache past the session's end
  left_s = int((auth_session.expires_at - now).total_seconds())
  await redis.set(key, str(auth_session.user_id), ex=max(1, min(SESSION_CACHE_S, left_s)))
  # A logout may have committed between the read above and this write, and deleted the key
  # before it: look again, so a revoked session never stays cached
  if await get_live_auth_session(session, token_hash, now) is None:
    await redis.delete(key)
    raise Unauthorized(NOT_LOGGED_IN)
  return CurrentSession(user_id=auth_session.user_id, token_hash=token_hash)


async def logout(session: AsyncSession, redis: Redis, token: str | None) -> None:
  """End the session at once: the row and its cached lookup both go."""
  if not token:
    return
  token_hash = hash_token(token)
  deleted = await delete_auth_session(session, token_hash)
  await session.commit()
  await redis.delete(f"auth:{token_hash}")
  if deleted:
    log.info("logged_out")


async def get_me(session: AsyncSession, user_id: UUID) -> Me:
  """The user and their organizations, for /me and the login response."""
  user = await get_user(session, user_id)
  if user is None:
    raise Unauthorized(NOT_LOGGED_IN)
  organizations = await list_organizations(session, user_id)
  return Me(
    id=user.id,
    email=user.email,
    email_verified=user.email_verified_at is not None,
    organizations=[
      OrganizationOut(id=organization.id, name=organization.name, role=role)
      for organization, role in organizations
    ],
  )
