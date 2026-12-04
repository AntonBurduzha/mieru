"""The Origin check (CSRF): writes from another origin get 403 bad_origin; the rest pass.

A tiny Starlette app stands behind the middleware, inside RequestContextMiddleware as in
the api app, so the 403 carries X-Request-Id.
"""

from collections.abc import AsyncIterator

import httpx
import pytest
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import PlainTextResponse
from starlette.routing import Route

from mieru.api.origin import OriginCheckMiddleware
from mieru.core.logging import RequestContextMiddleware

OWN_ORIGIN = "https://mieru.example"
WRITES = ["POST", "PUT", "PATCH", "DELETE"]
FOREIGN_ORIGINS = [
  "https://evil.example",
  "null",
  "http://mieru.example",  # another scheme
  "https://mieru.example:8443",  # another port
  "https://mieru.example.evil.example",  # starts like ours
  "https://app.mieru.example",  # a subdomain
]


async def ok(_request: Request) -> PlainTextResponse:
  return PlainTextResponse("ok")


def build_app() -> RequestContextMiddleware:
  inner = Starlette(routes=[Route("/thing", ok, methods=["GET", *WRITES])])
  return RequestContextMiddleware(OriginCheckMiddleware(inner, allowed_origin=OWN_ORIGIN))


@pytest.fixture
async def client() -> AsyncIterator[httpx.AsyncClient]:
  transport = httpx.ASGITransport(app=build_app())
  async with httpx.AsyncClient(transport=transport, base_url=OWN_ORIGIN) as client:
    yield client


@pytest.mark.parametrize("origin", FOREIGN_ORIGINS)
@pytest.mark.parametrize("method", WRITES)
async def test_origin_from_elsewhere_on_a_write_gets_bad_origin_with_a_request_id(
  method: str, origin: str, client: httpx.AsyncClient
) -> None:
  response = await client.request(method, "/thing", headers={"Origin": origin})

  assert response.status_code == 403
  assert response.json()["error"]["code"] == "bad_origin"
  assert response.headers["x-request-id"]
  assert response.text != "ok"


@pytest.mark.parametrize("method", WRITES)
async def test_origin_of_the_app_itself_passes(method: str, client: httpx.AsyncClient) -> None:
  response = await client.request(method, "/thing", headers={"Origin": OWN_ORIGIN})

  assert response.status_code == 200
  assert response.text == "ok"


@pytest.mark.parametrize("method", WRITES)
async def test_origin_header_missing_passes(method: str, client: httpx.AsyncClient) -> None:
  response = await client.request(method, "/thing")

  assert response.status_code == 200
  assert response.text == "ok"


@pytest.mark.parametrize("method", ["GET", "HEAD"])
async def test_origin_from_elsewhere_on_a_read_passes(
  method: str, client: httpx.AsyncClient
) -> None:
  response = await client.request(method, "/thing", headers={"Origin": "https://evil.example"})

  assert response.status_code == 200
