from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, EmailStr, Field, StringConstraints

# The service checks the minimum length and the common list, to answer with a reason.
# The maximum stops a megabyte password from tying argon2 up
Password = Annotated[str, Field(max_length=1024)]
# The service lowercases it
EmailAddress = Annotated[EmailStr, StringConstraints(strip_whitespace=True)]


class RegisterRequest(BaseModel):
  email: EmailAddress
  password: Password


class ForgotPasswordRequest(BaseModel):
  email: EmailAddress


class LoginRequest(BaseModel):
  # Not EmailStr: a malformed address gets the same 401 as a wrong one
  email: Annotated[str, Field(max_length=320)]
  password: Password


class VerifyEmailRequest(BaseModel):
  token: Annotated[str, Field(max_length=100)]


class ResetPasswordRequest(BaseModel):
  token: Annotated[str, Field(max_length=100)]
  password: Password


class StatusResponse(BaseModel):
  status: Literal["check_inbox", "verified", "password_reset"]


class OrganizationOut(BaseModel):
  id: UUID
  name: str
  role: str


class Me(BaseModel):
  """The logged-in user: what the dashboard needs to start."""

  id: UUID
  email: str
  email_verified: bool
  organizations: list[OrganizationOut]
