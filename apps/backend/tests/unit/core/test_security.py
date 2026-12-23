"""Tokens, argon2id password hashes and the common-password list."""

import re
from importlib.resources import files

import pytest
from argon2 import PasswordHasher

from mieru.core.security import (
  hash_password,
  hash_token,
  is_common_password,
  needs_rehash,
  new_token,
  short_hash,
  verify_password,
)

PASSWORD = "violet-harbour-lantern-42"  # noqa: S105 (a test password)
# The spec's parameters: argon2id, version 19, m=19456 KiB (19 MiB), t=2, p=1
HASH_PREFIX = "$argon2id$v=19$m=19456,t=2,p=1$"


def common_password_lines() -> list[str]:
  text = files("mieru.core").joinpath("common_passwords.txt").read_text(encoding="utf-8")
  return text.splitlines()


def test_new_token_is_43_url_safe_characters_and_never_repeats() -> None:
  tokens = {new_token() for _ in range(100)}

  assert len(tokens) == 100
  assert all(re.fullmatch(r"[A-Za-z0-9_-]{43}", token) for token in tokens)


def test_hash_token_is_the_sha256_hex() -> None:
  # The FIPS 180-2 test vector for "abc"
  assert hash_token("abc") == "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"


def test_hash_password_uses_argon2id_with_the_fixed_parameters() -> None:
  first = hash_password(PASSWORD)
  second = hash_password(PASSWORD)

  assert first.startswith(HASH_PREFIX)
  # A new salt each time
  assert first != second


def test_verify_password_accepts_the_password_it_was_made_from() -> None:
  assert verify_password(hash_password(PASSWORD), PASSWORD) is True


def test_verify_password_refuses_another_password() -> None:
  assert verify_password(hash_password(PASSWORD), PASSWORD + "!") is False


@pytest.mark.parametrize(
  "garbage",
  [
    "",
    "not-a-hash",
    "$argon2id$v=19$m=19456,t=2,p=1$broken",
    "$2b$12$R9h/cIPz0gi.URNNX3kh2OPST9/PgBkqquzi.Ss7KIUgO2t0jWMUW",
  ],
  ids=["empty", "plain text", "truncated argon2id", "bcrypt"],
)
def test_verify_password_is_false_for_a_malformed_hash(garbage: str) -> None:
  assert verify_password(garbage, PASSWORD) is False


def test_verify_password_still_accepts_a_hash_made_with_other_parameters() -> None:
  outdated = PasswordHasher(time_cost=1, memory_cost=8192, parallelism=1).hash(PASSWORD)

  assert verify_password(outdated, PASSWORD) is True


def test_needs_rehash_is_false_for_a_hash_with_the_fixed_parameters() -> None:
  assert needs_rehash(hash_password(PASSWORD)) is False


@pytest.mark.parametrize(
  ("time_cost", "memory_cost", "parallelism"),
  [(1, 19456, 1), (2, 8192, 1), (2, 19456, 2), (3, 65536, 4)],
)
def test_needs_rehash_is_true_for_other_parameters(
  time_cost: int, memory_cost: int, parallelism: int
) -> None:
  other = PasswordHasher(time_cost=time_cost, memory_cost=memory_cost, parallelism=parallelism)

  assert needs_rehash(other.hash(PASSWORD)) is True


@pytest.mark.parametrize("password", ["1234567890", "qwertyuiop", "QWERTYUIOP", "QwErTyUiOp"])
def test_is_common_password_finds_list_entries_in_any_case(password: str) -> None:
  assert is_common_password(password) is True


def test_is_common_password_finds_entries_of_the_file_in_upper_case() -> None:
  entries = [line for line in common_password_lines()[1:] if line]

  assert all(is_common_password(entry.upper()) for entry in entries[:: max(1, len(entries) // 50)])


@pytest.mark.parametrize("password", [PASSWORD, "tulip-moss", "plum orbit 7 kettle"])
def test_is_common_password_is_false_for_other_passwords(password: str) -> None:
  assert is_common_password(password) is False


def test_common_passwords_file_names_its_source_and_holds_only_long_entries() -> None:
  first, *entries = common_password_lines()

  assert first.startswith("#")
  assert "SecLists" in first
  listed = [entry for entry in entries if entry]
  # The 10+ character entries of the NCSC 100k list number in the thousands
  assert len(listed) > 1000
  assert [entry for entry in listed if len(entry) < 10] == []


@pytest.mark.parametrize(
  ("value", "expected"),
  [("203.0.113.1", "a1ceb3dc7b127ea2"), ("user@example.com", "b4c9a289323b21a0")],
)
def test_short_hash_is_the_sha256_prefix_in_limiter_keys(value: str, expected: str) -> None:
  # sha256(value)[:16]: the rl: Redis keys keep this part, so it must never change
  assert short_hash(value) == expected
