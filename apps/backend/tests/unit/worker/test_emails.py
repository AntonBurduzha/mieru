"""The outbox's retry delay: a pure function of the attempts made so far."""

from datetime import timedelta

import pytest

from mieru.services.emails import EMAIL_MAX_ATTEMPTS, retry_delay

ONE_HOUR = timedelta(hours=1)
# Resend keeps an idempotency key 24 h, and the link in the email lives 24 h
KEY_AND_LINK_LIFETIME = timedelta(hours=24)


@pytest.mark.parametrize(
  ("attempts", "seconds"),
  [(0, 30), (1, 60), (2, 120), (3, 240), (4, 480), (5, 960), (6, 1920)],
)
def test_retry_delay_starts_at_30_seconds_and_doubles_per_attempt(
  attempts: int, seconds: int
) -> None:
  assert retry_delay(attempts) == timedelta(seconds=seconds)


@pytest.mark.parametrize("attempts", [7, 8, 20, 1000])
def test_retry_delay_is_at_most_an_hour(attempts: int) -> None:
  assert retry_delay(attempts) == ONE_HOUR


def test_retry_delay_gives_up_after_about_two_hours_well_inside_the_keys_window() -> None:
  # The failures before the last one each wait retry_delay(attempts made); the last one fails
  waited = sum((retry_delay(attempts) for attempts in range(1, EMAIL_MAX_ATTEMPTS)), timedelta())

  assert EMAIL_MAX_ATTEMPTS == 8
  assert timedelta(hours=1, minutes=30) < waited < timedelta(hours=2, minutes=30)
  assert waited < KEY_AND_LINK_LIFETIME
