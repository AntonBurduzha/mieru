import hashlib
import secrets
from functools import cache
from importlib.resources import files

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError

# OWASP's minimum for argon2id: 19 MiB, 2 passes, 1 lane. Lighter than the library's
# default (64 MiB), so several logins at once fit in the api's memory limit
_hasher = PasswordHasher(time_cost=2, memory_cost=19456, parallelism=1)


def new_token() -> str:
  """A random token for a cookie or an email link: 32 bytes, 43 URL-safe characters."""
  return secrets.token_urlsafe(32)


def hash_token(token: str) -> str:
  """The SHA-256 hex of a token: what the database stores instead of the token."""
  # The token is random and long, so a fast hash is enough; argon2 is for passwords
  return hashlib.sha256(token.encode()).hexdigest()


def short_hash(value: str) -> str:
  """The first 16 hex characters of the SHA-256: enough to tell apart, never the value."""
  return hashlib.sha256(value.encode()).hexdigest()[:16]


def hash_password(password: str) -> str:
  """An argon2id hash with a new salt. Slow on purpose: call it through asyncio.to_thread."""
  return _hasher.hash(password)


def verify_password(password_hash: str, password: str) -> bool:
  """Whether the password matches the hash. A malformed hash is a mismatch, not an error."""
  try:
    return _hasher.verify(password_hash, password)
  except (VerificationError, InvalidHashError):
    return False


def needs_rehash(password_hash: str) -> bool:
  """Whether the hash was made with other parameters than today's."""
  return _hasher.check_needs_rehash(password_hash)


@cache
def _common_passwords() -> frozenset[str]:
  text = files("mieru.core").joinpath("common_passwords.txt").read_text(encoding="utf-8")
  return frozenset(line for line in text.splitlines() if line and not line.startswith("#"))


def is_common_password(password: str) -> bool:
  """Whether the password, in any case, is on the shipped list of common passwords."""
  return password.lower() in _common_passwords()
