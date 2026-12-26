from typing import Any

from fastapi import APIRouter, Response, status

from mieru.api.deps import (
  SESSION_COOKIE,
  AppSettings,
  ClientKey,
  CurrentUser,
  DbSession,
  RedisClient,
  SessionToken,
)
from mieru.core.config import Settings
from mieru.schemas.auth import (
  ForgotPasswordRequest,
  LoginRequest,
  Me,
  RegisterRequest,
  ResetPasswordRequest,
  StatusResponse,
  VerifyEmailRequest,
)
from mieru.services import auth

router = APIRouter(prefix="/api/v1", tags=["auth"])


def _cookie_flags(settings: Settings) -> dict[str, Any]:
  """The cookie's attributes: the logout must repeat the login's, or the browser keeps it."""
  return {
    "path": "/",
    "secure": settings.session_cookie_secure,
    "httponly": True,
    "samesite": "lax",
  }


@router.post("/auth/register", status_code=status.HTTP_202_ACCEPTED)
async def register(
  body: RegisterRequest,
  session: DbSession,
  redis: RedisClient,
  settings: AppSettings,
  client_key: ClientKey,
) -> StatusResponse:
  """Create an account and queue its verification email; the same answer for a known email."""
  await auth.register(
    session,
    redis,
    email=body.email,
    password=body.password,
    client_key=client_key,
    app_base_url=settings.app_origin,
  )
  return StatusResponse(status="check_inbox")


@router.post("/auth/resend-verification", status_code=status.HTTP_202_ACCEPTED)
async def resend_verification(
  current: CurrentUser, session: DbSession, redis: RedisClient, settings: AppSettings
) -> StatusResponse:
  """Queue a new verification link for the logged-in, unverified user."""
  await auth.resend_verification(
    session, redis, user_id=current.user_id, app_base_url=settings.app_origin
  )
  return StatusResponse(status="check_inbox")


@router.post("/auth/verify-email")
async def verify_email(
  body: VerifyEmailRequest, session: DbSession, redis: RedisClient
) -> StatusResponse:
  """Use the emailed link's token once."""
  await auth.verify_email(session, redis, body.token)
  return StatusResponse(status="verified")


@router.post("/auth/forgot-password", status_code=status.HTTP_202_ACCEPTED)
async def forgot_password(
  body: ForgotPasswordRequest,
  session: DbSession,
  redis: RedisClient,
  settings: AppSettings,
  client_key: ClientKey,
) -> StatusResponse:
  """Queue a password reset link; the same answer whether the email has an account or not."""
  await auth.request_password_reset(
    session, redis, email=body.email, client_key=client_key, app_base_url=settings.app_origin
  )
  return StatusResponse(status="check_inbox")


@router.post("/auth/reset-password")
async def reset_password(
  body: ResetPasswordRequest, session: DbSession, redis: RedisClient, client_key: ClientKey
) -> StatusResponse:
  """Set a new password with the emailed link's token, once; every session ends, none opens."""
  await auth.reset_password(
    session, redis, token=body.token, password=body.password, client_key=client_key
  )
  return StatusResponse(status="password_reset")


@router.post("/auth/login")
async def login(
  body: LoginRequest,
  response: Response,
  session: DbSession,
  redis: RedisClient,
  settings: AppSettings,
  client_key: ClientKey,
) -> Me:
  """Open a session and set its cookie; answer as /me does."""
  new = await auth.login(
    session,
    redis,
    email=body.email,
    password=body.password,
    client_key=client_key,
    ttl_days=settings.session_ttl_days,
  )
  response.set_cookie(
    SESSION_COOKIE,
    new.token,
    max_age=settings.session_ttl_days * 86400,
    **_cookie_flags(settings),
  )
  return await auth.get_me(session, new.user_id)


@router.post("/auth/logout", status_code=status.HTTP_204_NO_CONTENT)
async def logout(
  session: DbSession, redis: RedisClient, settings: AppSettings, token: SessionToken = None
) -> Response:
  """End the session, if there is one, and clear the cookie either way."""
  await auth.logout(session, redis, token)
  response = Response(status_code=status.HTTP_204_NO_CONTENT)
  response.delete_cookie(SESSION_COOKIE, **_cookie_flags(settings))
  return response


@router.get("/me")
async def me(current: CurrentUser, session: DbSession) -> Me:
  """The logged-in user and their organizations."""
  return await auth.get_me(session, current.user_id)
