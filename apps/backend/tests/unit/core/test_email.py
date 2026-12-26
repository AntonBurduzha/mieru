"""ResendMailer: one POST per email to /emails on the client's base URL, with the row id as its
idempotency key, mocked with httpx's MockTransport. No request leaves the test.
"""

import asyncio
import json
from collections.abc import Callable

import httpx
import pytest
from structlog.testing import capture_logs

from mieru.core.email import Email, ResendMailer
from mieru.core.errors import EmailUnavailable

LINK = "https://mieru.example/verify-email?token=" + "t" * 43
# The outbox row's id, which Resend uses to send an email only once
KEY = "4b0c1d9e-2f3a-4c5b-8d6e-7f8091a2b3c4"


HTML = f'<p><a href="{LINK}">Confirm your email</a></p>'


def welcome(to: str = "ana@example.com") -> Email:
  return Email(
    to=to, subject="Confirm your email", text=f"Open this link to confirm:\n{LINK}\n", html=HTML
  )


# The worker's client carries RESEND_BASE_URL, Resend's API by default
BASE_URL = "https://api.resend.com"
RESEND_URL = f"{BASE_URL}/emails"
# Fake, and too short for the repo's leaked-key grep
API_KEY = "re_fake_key"
SENDER = "Mieru <hello@mieru.example>"
RESEND_ID = "49a3999c-0ce1-4ea6-ab68-afcd6dc2e794"

Handler = Callable[[httpx.Request], httpx.Response]


def resend(
  handler: Handler, *, base_url: str = BASE_URL
) -> tuple[ResendMailer, list[httpx.Request]]:
  """A ResendMailer whose client, on base_url, answers through handler, and the requests it
  received."""
  requests: list[httpx.Request] = []

  def record(request: httpx.Request) -> httpx.Response:
    requests.append(request)
    return handler(request)

  client = httpx.AsyncClient(base_url=base_url, transport=httpx.MockTransport(record))
  return ResendMailer(api_key=API_KEY, sender=SENDER, client=client), requests


def accepted(request: httpx.Request) -> httpx.Response:
  return httpx.Response(200, json={"id": RESEND_ID})


async def test_resend_posts_the_email_to_the_emails_endpoint_with_the_bearer_key() -> None:
  mailer, requests = resend(accepted)

  await mailer.send(welcome(), idempotency_key=KEY)

  [request] = requests
  assert request.method == "POST"
  assert str(request.url) == RESEND_URL
  assert request.headers["Authorization"] == f"Bearer {API_KEY}"
  assert request.headers["Content-Type"].startswith("application/json")
  assert json.loads(request.content) == {
    "from": SENDER,
    "to": ["ana@example.com"],
    "subject": "Confirm your email",
    "text": f"Open this link to confirm:\n{LINK}\n",
    "html": HTML,
  }


async def test_resend_posts_to_emails_on_the_clients_base_url() -> None:
  # A stub of Resend's API, as the worker subprocess test and Playwright's worker use
  mailer, requests = resend(accepted, base_url="http://127.0.0.1:3101")

  await mailer.send(welcome(), idempotency_key=KEY)

  [request] = requests
  assert str(request.url) == "http://127.0.0.1:3101/emails"


async def test_resend_sends_the_row_id_as_the_idempotency_key() -> None:
  mailer, requests = resend(accepted)

  await mailer.send(welcome(), idempotency_key=KEY)
  await mailer.send(welcome(), idempotency_key="another-row-id")

  assert [request.headers["Idempotency-Key"] for request in requests] == [KEY, "another-row-id"]


async def test_resend_returns_the_id_of_a_2xx() -> None:
  mailer, _requests = resend(accepted)

  assert await mailer.send(welcome(), idempotency_key=KEY) == RESEND_ID


async def test_resend_returns_the_first_id_on_an_idempotent_replay() -> None:
  # A retry after a crash: Resend answers the first send's 2xx again instead of sending twice
  def replayed(request: httpx.Request) -> httpx.Response:
    return httpx.Response(200, json={"id": RESEND_ID}, headers={"idempotent-replayed": "true"})

  mailer, _requests = resend(replayed)

  assert await mailer.send(welcome(), idempotency_key=KEY) == RESEND_ID


def answering(status: int, address: str) -> Handler:
  """A Resend error whose body echoes the address, as a validation error can."""

  def handler(request: httpx.Request) -> httpx.Response:
    body = {"statusCode": status, "name": "error", "message": f"Invalid `to` field: {address}"}
    return httpx.Response(status, json=body)

  return handler


def assert_no_body_in(exc: EmailUnavailable, address: str) -> None:
  for text in (str(exc), repr(exc), exc.message, exc.error, str(exc.details), str(exc.args)):
    assert address not in text
    assert "Invalid" not in text


@pytest.mark.parametrize("status", [400, 401, 403, 409, 422, 429])
async def test_resend_4xx_raises_email_unavailable_without_the_body(status: int) -> None:
  address = "kateryna.probe@example.com"
  mailer, _requests = resend(answering(status, address))

  with capture_logs() as logs, pytest.raises(EmailUnavailable) as exc_info:
    await mailer.send(welcome(address), idempotency_key=KEY)

  assert exc_info.value.error == f"http_{status}"
  assert_no_body_in(exc_info.value, address)
  assert [entry for entry in logs if any(address in str(value) for value in entry.values())] == []


@pytest.mark.parametrize("status", [500, 502, 503])
async def test_resend_5xx_raises_email_unavailable_without_the_body(status: int) -> None:
  address = "kateryna.probe@example.com"
  mailer, _requests = resend(answering(status, address))

  with capture_logs() as logs, pytest.raises(EmailUnavailable) as exc_info:
    await mailer.send(welcome(address), idempotency_key=KEY)

  assert exc_info.value.error == f"http_{status}"
  assert_no_body_in(exc_info.value, address)
  assert [entry for entry in logs if any(address in str(value) for value in entry.values())] == []


@pytest.mark.parametrize("error", [httpx.ConnectTimeout, httpx.ReadTimeout])
async def test_resend_timeout_raises_email_unavailable_with_the_class_name(
  error: type[httpx.TimeoutException],
) -> None:
  def slow(request: httpx.Request) -> httpx.Response:
    raise error("timed out", request=request)

  mailer, _requests = resend(slow)

  with pytest.raises(EmailUnavailable) as exc_info:
    await mailer.send(welcome(), idempotency_key=KEY)

  assert exc_info.value.error == error.__name__


async def test_resend_connect_error_raises_email_unavailable_with_the_class_name() -> None:
  def refused(request: httpx.Request) -> httpx.Response:
    raise httpx.ConnectError("connection refused", request=request)

  mailer, _requests = resend(refused)

  with pytest.raises(EmailUnavailable) as exc_info:
    await mailer.send(welcome(), idempotency_key=KEY)

  assert exc_info.value.error == "ConnectError"


async def test_resend_caps_the_whole_send_and_raises_email_unavailable_on_timeout(
  monkeypatch: pytest.MonkeyPatch,
) -> None:
  # httpx's timeout is per phase: a slow connect then a slow answer would each stay under it
  monkeypatch.setattr("mieru.core.email.SEND_TIMEOUT_S", 0.05)

  async def slow(request: httpx.Request) -> httpx.Response:
    await asyncio.sleep(1)
    return httpx.Response(200, json={"id": RESEND_ID})

  client = httpx.AsyncClient(transport=httpx.MockTransport(slow))
  mailer = ResendMailer(api_key=API_KEY, sender=SENDER, client=client)

  with pytest.raises(EmailUnavailable) as exc_info:
    await mailer.send(welcome(), idempotency_key=KEY)

  assert exc_info.value.error == "TimeoutError"


@pytest.mark.parametrize(
  "response",
  [
    httpx.Response(200, json={}),
    httpx.Response(200, json={"id": None}),
    httpx.Response(200, json={"id": ""}),
    httpx.Response(200, json=["not", "an", "object"]),
    httpx.Response(200, text="<html>gateway</html>"),
  ],
  ids=["no-id", "null-id", "empty-id", "a-list", "not-json"],
)
async def test_resend_2xx_without_a_usable_id_raises_email_unavailable(
  response: httpx.Response,
) -> None:
  # Counted as an attempt like any failure, so the row can't be retried forever
  mailer, _requests = resend(lambda request: response)

  with pytest.raises(EmailUnavailable) as exc_info:
    await mailer.send(welcome(), idempotency_key=KEY)

  assert exc_info.value.error == "invalid_response"
