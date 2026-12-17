"""Tenant isolation over every route the api has (conventions 7.4).

Every route outside a short public list refuses an anonymous request with 401. Every route
with a path parameter answers 404 to a verified member of another organization, so ids
can't be probed. New routes are covered without touching this file, unless they bring a
path parameter it doesn't know: then it fails and names the parameter.
"""

from collections.abc import AsyncIterator, Mapping
from dataclasses import dataclass
from pathlib import Path

import httpx
import pytest
from fastapi import FastAPI
from fastapi.routing import APIRoute, iter_route_contexts
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession
from tests.factories import make_site
from tests.integration.api.conftest import (
  ME,
  auth_settings_for,
  build_auth_app,
  cookie,
  log_in,
  register_and_verify,
)
from tests.integration.conftest import serve

from mieru.core.config import Settings
from mieru.models import Site

pytestmark = pytest.mark.integration

# Routes anyone may call: they hold no tenant data
PUBLIC_PATHS = {
  "/health",
  "/health/ready",
  "/health/pipeline",
  "/api/v1/version",
  "/api/v1/openapi.json",
  "/api/v1/docs",
}
PUBLIC_PREFIXES = ("/api/v1/auth/",)

BODY_METHODS = {"POST", "PUT", "PATCH"}
# A route whose body needs fields before its handler runs gets a valid one here, keyed by
# (method, path template), so the answer comes from the handler and not from validation
BODIES: dict[tuple[str, str], dict[str, object]] = {}


@dataclass(frozen=True)
class Call:
  method: str
  path: str  # the template, for example /api/v1/sites/{site_id}
  params: tuple[str, ...]


def is_public(path: str) -> bool:
  return path in PUBLIC_PATHS or path.startswith(PUBLIC_PREFIXES)


def guarded_calls(app: FastAPI) -> list[Call]:
  """One call per method of every route outside the public list."""
  calls: list[Call] = []
  # Since FastAPI 0.162, app.routes holds each included router as one entry;
  # iter_route_contexts walks into them, with the prefixes applied
  for context in iter_route_contexts(app.routes):
    path = context.path_format
    if not isinstance(context.original_route, APIRoute) or path is None or is_public(path):
      continue
    params = tuple(context.param_convertors)
    calls.extend(Call(method, path, params) for method in sorted(context.methods or ()))
  return calls


def fill(call: Call, ids: Mapping[str, object]) -> str:
  """The call's path with org A's ids in it; fails on a parameter this test doesn't know."""
  unknown = [name for name in call.params if name not in ids]
  if unknown:
    pytest.fail(
      f"{call.method} {call.path}: no id from organization A for path parameter(s) {unknown}."
      " Add each to ids_of_a() with an object of organization A"
    )
  return call.path.format(**{name: ids[name] for name in call.params})


async def send(
  client: httpx.AsyncClient, call: Call, path: str, headers: Mapping[str, str]
) -> httpx.Response:
  payload = BODIES.get((call.method, call.path), {}) if call.method in BODY_METHODS else None
  return await client.request(call.method, path, json=payload, headers=headers)


def ids_of_a(site: Site) -> dict[str, object]:
  """Every path parameter the api knows, as an id that belongs to organization A."""
  return {
    "site_id": site.id,
    "org_id": site.organization_id,
    "organization_id": site.organization_id,
  }


@pytest.fixture
def app_settings(settings: Settings, tmp_path: Path) -> Settings:
  return auth_settings_for(settings, tmp_path)


@pytest.fixture
def app(app_settings: Settings, db_session: AsyncSession) -> FastAPI:
  return build_auth_app(app_settings, db_session)


@pytest.fixture
async def client(app: FastAPI, redis_db: Redis) -> AsyncIterator[httpx.AsyncClient]:
  async with serve(app) as client:
    client.headers["X-Real-IP"] = "203.0.113.30"
    yield client


@pytest.fixture
async def site_of_a(db_session: AsyncSession) -> Site:
  """Organization A, with a site and nobody the test logs in as."""
  return await make_site(db_session)


async def test_every_route_outside_the_public_list_refuses_an_anonymous_request(
  app: FastAPI, client: httpx.AsyncClient, site_of_a: Site
) -> None:
  calls = guarded_calls(app)
  # Not vacuous: /me is guarded today, and T17 adds the sites routes
  assert ME in {call.path for call in calls}

  answers = {}
  for call in calls:
    path = fill(call, ids_of_a(site_of_a))
    answers[f"{call.method} {path}"] = (await send(client, call, path, headers={})).status_code

  assert {route: status for route, status in answers.items() if status != 401} == {}


async def test_every_route_with_an_id_answers_404_to_a_member_of_another_organization(
  app: FastAPI,
  client: httpx.AsyncClient,
  app_settings: Settings,
  site_of_a: Site,
) -> None:
  # Organization B: the personal organization of a verified user
  account = await register_and_verify(client, app_settings)
  token = await log_in(client, account.email, account.password)
  # The session is good, so a 404 below comes from the tenant check, not from a 401
  assert (await client.get(ME, headers=cookie(token))).status_code == 200

  answers = {}
  for call in guarded_calls(app):
    if call.params:
      path = fill(call, ids_of_a(site_of_a))
      response = await send(client, call, path, headers=cookie(token))
      answers[f"{call.method} {path}"] = response.status_code

  assert {route: status for route, status in answers.items() if status != 404} == {}
