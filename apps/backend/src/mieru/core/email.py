import asyncio
from dataclasses import dataclass
from typing import Protocol

import httpx
from jinja2 import Environment, PackageLoader, StrictUndefined, select_autoescape

from mieru.core.errors import EmailUnavailable


@dataclass(frozen=True)
class Email:
  """One email to one address, as plain text and as HTML."""

  to: str
  subject: str
  text: str
  html: str


_environment = Environment(
  loader=PackageLoader("mieru", "templates/email"),
  autoescape=select_autoescape(),
  undefined=StrictUndefined,
  keep_trailing_newline=True,
  auto_reload=False,
)

_templates = {name: _environment.get_template(name) for name in _environment.list_templates()}


def render_email(template: str, *, to: str, subject: str, **context: str) -> Email:
  """The email from templates/email/<template>.txt and .html, each given the context."""
  text = _templates[f"{template}.txt"].render(context)
  html = _templates[f"{template}.html"].render(context, subject=subject)
  return Email(to=to, subject=subject, text=text, html=html)


class Mailer(Protocol):
  """Anything that can send an Email; only the worker sends.

  send returns the provider's id for the email. The idempotency key is the outbox row's id:
  a provider that keeps it sends an email once, however often it is retried.
  """

  async def send(self, email: Email, *, idempotency_key: str) -> str: ...


SEND_TIMEOUT_S = 10.0


class ResendMailer:
  """Sends each email through Resend's API, keyed by the outbox row's id.

  client carries the base URL: Resend's API, or a stub of it in the tests.
  """

  def __init__(self, api_key: str, sender: str, client: httpx.AsyncClient) -> None:
    self.api_key = api_key
    self.sender = sender
    self.client = client

  async def send(self, email: Email, *, idempotency_key: str) -> str:
    """Post the email and return Resend's id; a replay of the same key answers the first id.

    Anything but a 2xx with an id raises EmailUnavailable with the status, the error's class
    name or invalid_response, never the response body: Resend's errors can echo the address.
    So every failure counts as an attempt.
    """
    try:
      async with asyncio.timeout(SEND_TIMEOUT_S):
        response = await self.client.post(
          "/emails",
          headers={
            "Authorization": f"Bearer {self.api_key}",
            "Idempotency-Key": idempotency_key,
          },
          json={
            "from": self.sender,
            "to": [email.to],
            "subject": email.subject,
            "text": email.text,
            "html": email.html,
          },
        )
    except (httpx.RequestError, TimeoutError) as exc:
      raise EmailUnavailable(error=type(exc).__name__) from exc
    if not response.is_success:
      raise EmailUnavailable(error=f"http_{response.status_code}")
    try:
      provider_id = response.json()["id"]
    except (ValueError, TypeError, KeyError) as exc:
      raise EmailUnavailable(error="invalid_response") from exc
    if not isinstance(provider_id, str) or not provider_id:
      raise EmailUnavailable(error="invalid_response")
    return provider_id
