"""The sites API: add, list, read, change and delete a site, and the install check (A2's API half).

The app runs on the test's session (rolled back at the end), Redis 15 and ClickHouse mieru_test.
Other organizations come from the factories. Setup is committed before a request, so a rollback
in the code under test can't undo it. A 404 test first shows the route answering for the
caller's own site, so its 404 comes from the tenant check, not from a route that isn't there.
"""

from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any
from uuid import UUID

import httpx
import pytest
from clickhouse_connect.driver.asyncclient import AsyncClient
from pydantic import AnyHttpUrl, Secret
from redis.asyncio import Redis
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from tests.factories import (
  insert_events,
  make_event,
  make_membership,
  make_organization,
  make_site,
  make_user,
)
from tests.integration.api.conftest import (
  ME,
  PASSWORD,
  SITES,
  RegisterVerified,
  auth_settings_for,
  build_auth_app,
  cookie,
  fresh_ip,
  log_in,
)
from tests.integration.conftest import serve

from mieru.core.config import Settings
from mieru.models import Organization, Site, User

pytestmark = pytest.mark.integration

SITES_VERSION = "sites:version"
# The settings hold it with the trailing slash pydantic adds; the snippet must not have it
INGEST_BASE_URL = "https://collect.mieru.test"
# The largest id a sites row can hold (int4): the sequence never gets near it
UNKNOWN_SITE_ID = 2**31 - 1
# Nothing listens on port 1
DEAD_READER_URL = "http://mieru_reader:mieru@127.0.0.1:1/mieru_test"


@dataclass(frozen=True)
class Caller:
  """A verified user, logged in, who owns the organization they got at signup."""

  token: str
  user: User
  organization: Organization

  @property
  def headers(self) -> dict[str, str]:
    return cookie(self.token)


@pytest.fixture
def auth_settings(settings: Settings, tmp_path: Path) -> Settings:
  """The auth settings with an ingest URL of their own: the snippet's URL can only come from it."""
  return auth_settings_for(settings, tmp_path, ingest_base_url=AnyHttpUrl(INGEST_BASE_URL))


@pytest.fixture
async def caller(
  auth_client: httpx.AsyncClient, register_verified: RegisterVerified, db_session: AsyncSession
) -> Caller:
  account = await register_verified()
  token = await log_in(auth_client, account.email, account.password, ip=fresh_ip())
  response = await auth_client.get(ME, headers=cookie(token))
  assert response.status_code == 200, response.text
  me = response.json()
  assert [organization["role"] for organization in me["organizations"]] == ["owner"]
  user = await db_session.get(User, UUID(me["id"]))
  organization = await db_session.get(Organization, UUID(me["organizations"][0]["id"]))
  assert user is not None
  assert organization is not None
  return Caller(token=token, user=user, organization=organization)


def snippet_for(domain: str) -> str:
  """The two lines to paste, as the spec gives them."""
  return (
    "<script>window.mieru=window.mieru||function(){(mieru.q=mieru.q||[]).push(arguments)}"
    "</script>\n"
    f'<script defer data-domain="{domain}" src="{INGEST_BASE_URL}/js/p.js"></script>'
  )


def site_out(site: Site) -> dict[str, Any]:
  """What the API answers for a stored site, with created_at as a datetime."""
  return {
    "id": site.id,
    "organization_id": str(site.organization_id),
    "domain": site.domain,
    "timezone": site.timezone,
    "status": site.status,
    "created_at": site.created_at,
    "snippet": snippet_for(site.domain),
  }


def parsed(item: dict[str, Any]) -> dict[str, Any]:
  """A site from a response, with created_at parsed, to compare with site_out()."""
  return item | {"created_at": datetime.fromisoformat(item["created_at"])}


def error_code(response: httpx.Response) -> str:
  code = response.json()["error"]["code"]
  assert isinstance(code, str)
  return code


def site_path(site_id: int, suffix: str = "") -> str:
  return f"{SITES}/{site_id}{suffix}"


async def sites_version(redis: Redis) -> int:
  """sites:version as a number; 0 while the key doesn't exist."""
  value = await redis.get(SITES_VERSION)
  return 0 if value is None else int(value)


async def stored(session: AsyncSession, site_id: int) -> tuple[str, str] | None:
  """The site's domain and timezone as Postgres holds them; None once the row is gone."""
  query = select(Site.domain, Site.timezone).where(Site.id == site_id)
  row = (await session.execute(query)).one_or_none()
  return None if row is None else (row.domain, row.timezone)


async def domains_of(session: AsyncSession, organization_id: UUID) -> list[str]:
  """The domains of the organization's sites, as Postgres holds them."""
  query = select(Site.domain).where(Site.organization_id == organization_id).order_by(Site.id)
  return list((await session.scalars(query)).all())


async def site_where_member(session: AsyncSession, caller: Caller) -> Site:
  """A site of another organization, where the caller has the member role, not the owner's."""
  organization = await make_organization(session)
  await make_membership(session, user=caller.user, organization=organization, role="member")
  return await make_site(session, organization=organization)


# POST /sites


async def test_create_answers_201_with_the_cleaned_domain_in_the_callers_organization(
  auth_client: httpx.AsyncClient, caller: Caller, db_session: AsyncSession
) -> None:
  response = await auth_client.post(
    SITES,
    json={"domain": " HTTPS://WWW.Shop.Example/ ", "timezone": "Europe/Kyiv"},
    headers=caller.headers,
  )

  assert response.status_code == 201, response.text
  site = await db_session.scalar(select(Site).where(Site.domain == "shop.example"))
  assert site is not None
  assert site.organization_id == caller.organization.id
  assert parsed(response.json()) == {
    "id": site.id,
    "organization_id": str(caller.organization.id),
    "domain": "shop.example",
    "timezone": "Europe/Kyiv",
    "status": "active",
    "created_at": site.created_at,
    "snippet": snippet_for("shop.example"),
  }


async def test_create_without_a_timezone_uses_utc(
  auth_client: httpx.AsyncClient, caller: Caller, db_session: AsyncSession
) -> None:
  response = await auth_client.post(SITES, json={"domain": "plain.example"}, headers=caller.headers)

  assert response.status_code == 201, response.text
  assert response.json()["timezone"] == "UTC"
  assert await stored(db_session, response.json()["id"]) == ("plain.example", "UTC")


async def test_create_raises_sites_version_by_one(
  auth_client: httpx.AsyncClient, caller: Caller, redis_db: Redis
) -> None:
  await redis_db.set(SITES_VERSION, 41)

  response = await auth_client.post(
    SITES, json={"domain": "counted.example"}, headers=caller.headers
  )

  assert response.status_code == 201, response.text
  assert await sites_version(redis_db) == 42


@pytest.mark.parametrize(
  ("body", "status", "code"),
  [
    pytest.param({"domain": "localhost"}, 422, "invalid_domain", id="localhost"),
    pytest.param({"domain": "shop.example/blog"}, 422, "invalid_domain", id="path"),
    pytest.param(
      {"domain": "fresh.example", "timezone": "Mars/Olympus"},
      422,
      "validation_failed",
      id="unknown_timezone",
    ),
  ],
)
async def test_create_refuses_a_bad_site_and_stores_nothing(
  auth_client: httpx.AsyncClient,
  caller: Caller,
  db_session: AsyncSession,
  redis_db: Redis,
  body: dict[str, str],
  status: int,
  code: str,
) -> None:
  await redis_db.set(SITES_VERSION, 7)

  response = await auth_client.post(SITES, json=body, headers=caller.headers)

  assert response.status_code == status, response.text
  assert error_code(response) == code
  assert await domains_of(db_session, caller.organization.id) == []
  assert await sites_version(redis_db) == 7


async def test_create_refuses_a_domain_another_organization_holds_even_with_www_and_capitals(
  auth_client: httpx.AsyncClient, caller: Caller, db_session: AsyncSession, redis_db: Redis
) -> None:
  held = await make_site(db_session, domain="held.example")
  await db_session.commit()
  await redis_db.set(SITES_VERSION, 7)

  response = await auth_client.post(
    SITES, json={"domain": "WWW.Held.Example"}, headers=caller.headers
  )

  assert response.status_code == 409, response.text
  assert error_code(response) == "conflict"
  assert await domains_of(db_session, caller.organization.id) == []
  assert await domains_of(db_session, held.organization_id) == ["held.example"]
  assert await sites_version(redis_db) == 7


async def test_create_by_an_unverified_user_is_forbidden_and_stores_nothing(
  auth_client: httpx.AsyncClient, db_session: AsyncSession, redis_db: Redis
) -> None:
  user = await make_user(db_session, password=PASSWORD, verified=False)
  organization = await make_organization(db_session)
  await make_membership(db_session, user=user, organization=organization, role="owner")
  await db_session.commit()
  token = await log_in(auth_client, user.email, PASSWORD, ip=fresh_ip())
  await redis_db.set(SITES_VERSION, 7)

  response = await auth_client.post(SITES, json={"domain": "early.example"}, headers=cookie(token))

  assert response.status_code == 403, response.text
  assert response.json() == {
    "error": {"code": "forbidden", "message": "Verify your email to add a site", "details": None}
  }
  assert await domains_of(db_session, organization.id) == []
  assert await sites_version(redis_db) == 7


# GET /sites


async def test_list_shows_the_sites_of_the_callers_organizations_and_no_other(
  auth_client: httpx.AsyncClient, caller: Caller, db_session: AsyncSession
) -> None:
  own = await make_site(db_session, organization=caller.organization)
  shared = await site_where_member(db_session, caller)
  await make_site(db_session)
  await db_session.commit()

  response = await auth_client.get(SITES, headers=caller.headers)

  assert response.status_code == 200, response.text
  assert sorted(site["id"] for site in response.json()) == sorted([own.id, shared.id])


async def test_list_puts_the_oldest_site_first(
  auth_client: httpx.AsyncClient, caller: Caller, db_session: AsyncSession
) -> None:
  shared_organization = await make_organization(db_session)
  await make_membership(
    db_session, user=caller.user, organization=shared_organization, role="member"
  )
  # Interleaved across the two organizations, and in reverse alphabetical order
  first = await make_site(db_session, organization=shared_organization, domain="zulu.example")
  second = await make_site(db_session, organization=caller.organization, domain="mike.example")
  third = await make_site(db_session, organization=shared_organization, domain="alpha.example")
  await db_session.commit()

  response = await auth_client.get(SITES, headers=caller.headers)

  assert response.status_code == 200, response.text
  assert [parsed(site) for site in response.json()] == [
    site_out(first),
    site_out(second),
    site_out(third),
  ]


# GET /sites/{site_id}


async def test_get_answers_200_with_the_site(
  auth_client: httpx.AsyncClient, caller: Caller, db_session: AsyncSession
) -> None:
  site = await make_site(db_session, organization=caller.organization, timezone="Asia/Tokyo")
  await db_session.commit()

  response = await auth_client.get(site_path(site.id), headers=caller.headers)

  assert response.status_code == 200, response.text
  assert parsed(response.json()) == site_out(site)


async def test_get_answers_200_to_a_member_who_is_not_the_owner(
  auth_client: httpx.AsyncClient, caller: Caller, db_session: AsyncSession
) -> None:
  site = await site_where_member(db_session, caller)
  await db_session.commit()

  response = await auth_client.get(site_path(site.id), headers=caller.headers)

  assert response.status_code == 200, response.text
  assert parsed(response.json()) == site_out(site)


async def test_get_answers_404_for_a_site_of_another_organization(
  auth_client: httpx.AsyncClient, caller: Caller, db_session: AsyncSession
) -> None:
  own = await make_site(db_session, organization=caller.organization)
  foreign = await make_site(db_session)
  await db_session.commit()
  assert (await auth_client.get(site_path(own.id), headers=caller.headers)).status_code == 200

  response = await auth_client.get(site_path(foreign.id), headers=caller.headers)

  assert response.status_code == 404, response.text
  assert error_code(response) == "not_found"


async def test_get_answers_404_for_an_unknown_id(
  auth_client: httpx.AsyncClient, caller: Caller, db_session: AsyncSession
) -> None:
  own = await make_site(db_session, organization=caller.organization)
  await db_session.commit()
  assert (await auth_client.get(site_path(own.id), headers=caller.headers)).status_code == 200

  response = await auth_client.get(site_path(UNKNOWN_SITE_ID), headers=caller.headers)

  assert response.status_code == 404, response.text
  assert error_code(response) == "not_found"


# PATCH /sites/{site_id}


async def test_update_changes_the_domain_under_the_same_rules(
  auth_client: httpx.AsyncClient, caller: Caller, db_session: AsyncSession
) -> None:
  site = await make_site(db_session, organization=caller.organization, timezone="Europe/Kyiv")
  await db_session.commit()
  site_id = site.id

  response = await auth_client.patch(
    site_path(site_id), json={"domain": " https://WWW.Renamed.Example/ "}, headers=caller.headers
  )

  assert response.status_code == 200, response.text
  body = response.json()
  assert (body["id"], body["domain"], body["timezone"]) == (
    site_id,
    "renamed.example",
    "Europe/Kyiv",
  )
  assert body["snippet"] == snippet_for("renamed.example")
  assert await stored(db_session, site_id) == ("renamed.example", "Europe/Kyiv")


async def test_update_changes_the_timezone_and_keeps_the_domain(
  auth_client: httpx.AsyncClient, caller: Caller, db_session: AsyncSession
) -> None:
  site = await make_site(db_session, organization=caller.organization, domain="steady.example")
  await db_session.commit()
  site_id = site.id

  response = await auth_client.patch(
    site_path(site_id), json={"timezone": "America/New_York"}, headers=caller.headers
  )

  assert response.status_code == 200, response.text
  assert (response.json()["domain"], response.json()["timezone"]) == (
    "steady.example",
    "America/New_York",
  )
  assert await stored(db_session, site_id) == ("steady.example", "America/New_York")


async def test_update_raises_sites_version_by_one(
  auth_client: httpx.AsyncClient, caller: Caller, db_session: AsyncSession, redis_db: Redis
) -> None:
  site = await make_site(db_session, organization=caller.organization)
  await db_session.commit()
  await redis_db.set(SITES_VERSION, 41)

  response = await auth_client.patch(
    site_path(site.id), json={"domain": "moved.example"}, headers=caller.headers
  )

  assert response.status_code == 200, response.text
  assert await sites_version(redis_db) == 42


async def test_update_with_an_empty_body_changes_nothing(
  auth_client: httpx.AsyncClient, caller: Caller, db_session: AsyncSession
) -> None:
  site = await make_site(db_session, organization=caller.organization, timezone="Asia/Tokyo")
  await db_session.commit()
  before = site_out(site)

  response = await auth_client.patch(site_path(site.id), json={}, headers=caller.headers)

  assert response.status_code == 200, response.text
  assert parsed(response.json()) == before
  assert await stored(db_session, before["id"]) == (before["domain"], "Asia/Tokyo")


@pytest.mark.parametrize(
  ("body", "code"),
  [
    pytest.param({"domain": "localhost"}, "invalid_domain", id="localhost"),
    pytest.param({"domain": "shop.example:8080"}, "invalid_domain", id="port"),
    pytest.param({"timezone": "Mars/Olympus"}, "validation_failed", id="unknown_timezone"),
  ],
)
async def test_update_refuses_a_bad_change_and_changes_nothing(
  auth_client: httpx.AsyncClient,
  caller: Caller,
  db_session: AsyncSession,
  redis_db: Redis,
  body: dict[str, str],
  code: str,
) -> None:
  site = await make_site(db_session, organization=caller.organization, domain="kept.example")
  await db_session.commit()
  site_id = site.id
  await redis_db.set(SITES_VERSION, 7)

  response = await auth_client.patch(site_path(site_id), json=body, headers=caller.headers)

  assert response.status_code == 422, response.text
  assert error_code(response) == code
  assert await stored(db_session, site_id) == ("kept.example", "UTC")
  assert await sites_version(redis_db) == 7


async def test_update_refuses_a_domain_another_organization_holds(
  auth_client: httpx.AsyncClient, caller: Caller, db_session: AsyncSession, redis_db: Redis
) -> None:
  await make_site(db_session, domain="held.example")
  site = await make_site(db_session, organization=caller.organization, domain="kept.example")
  await db_session.commit()
  site_id = site.id
  await redis_db.set(SITES_VERSION, 7)

  response = await auth_client.patch(
    site_path(site_id), json={"domain": "WWW.Held.Example"}, headers=caller.headers
  )

  assert response.status_code == 409, response.text
  assert error_code(response) == "conflict"
  assert await stored(db_session, site_id) == ("kept.example", "UTC")
  assert await sites_version(redis_db) == 7


async def test_update_by_a_member_who_is_not_the_owner_is_404_and_changes_nothing(
  auth_client: httpx.AsyncClient, caller: Caller, db_session: AsyncSession, redis_db: Redis
) -> None:
  own = await make_site(db_session, organization=caller.organization)
  site = await site_where_member(db_session, caller)
  await db_session.commit()
  site_id, before = site.id, (site.domain, site.timezone)
  # The caller may change their own site, so the 404 below comes from the role check
  control = await auth_client.patch(
    site_path(own.id), json={"timezone": "Asia/Tokyo"}, headers=caller.headers
  )
  assert control.status_code == 200, control.text
  version = await sites_version(redis_db)

  response = await auth_client.patch(
    site_path(site_id), json={"timezone": "Asia/Tokyo"}, headers=caller.headers
  )

  assert response.status_code == 404, response.text
  assert error_code(response) == "not_found"
  assert await stored(db_session, site_id) == before
  assert await sites_version(redis_db) == version


async def test_update_by_an_outsider_is_404_and_changes_nothing(
  auth_client: httpx.AsyncClient, caller: Caller, db_session: AsyncSession, redis_db: Redis
) -> None:
  own = await make_site(db_session, organization=caller.organization)
  foreign = await make_site(db_session)
  await db_session.commit()
  foreign_id, before = foreign.id, (foreign.domain, foreign.timezone)
  # The caller may change their own site, so the 404 below comes from the tenant check
  control = await auth_client.patch(
    site_path(own.id), json={"timezone": "Asia/Tokyo"}, headers=caller.headers
  )
  assert control.status_code == 200, control.text
  version = await sites_version(redis_db)

  response = await auth_client.patch(
    site_path(foreign_id), json={"timezone": "Asia/Tokyo"}, headers=caller.headers
  )

  assert response.status_code == 404, response.text
  assert error_code(response) == "not_found"
  assert await stored(db_session, foreign_id) == before
  assert await sites_version(redis_db) == version


# DELETE /sites/{site_id}


async def test_delete_answers_204_and_removes_the_site(
  auth_client: httpx.AsyncClient, caller: Caller, db_session: AsyncSession
) -> None:
  site = await make_site(db_session, organization=caller.organization)
  await db_session.commit()
  site_id = site.id

  response = await auth_client.delete(site_path(site_id), headers=caller.headers)

  assert response.status_code == 204, response.text
  assert response.content == b""
  assert await stored(db_session, site_id) is None
  later = await auth_client.get(site_path(site_id), headers=caller.headers)
  assert later.status_code == 404, later.text
  assert error_code(later) == "not_found"


async def test_delete_raises_sites_version_by_one(
  auth_client: httpx.AsyncClient, caller: Caller, db_session: AsyncSession, redis_db: Redis
) -> None:
  site = await make_site(db_session, organization=caller.organization)
  await db_session.commit()
  await redis_db.set(SITES_VERSION, 41)

  response = await auth_client.delete(site_path(site.id), headers=caller.headers)

  assert response.status_code == 204, response.text
  assert await sites_version(redis_db) == 42


async def test_delete_by_a_member_who_is_not_the_owner_is_404_and_the_site_stays(
  auth_client: httpx.AsyncClient, caller: Caller, db_session: AsyncSession, redis_db: Redis
) -> None:
  own = await make_site(db_session, organization=caller.organization)
  site = await site_where_member(db_session, caller)
  await db_session.commit()
  own_id, site_id, before = own.id, site.id, (site.domain, site.timezone)
  # The caller may remove their own site, so the 404 below comes from the role check
  control = await auth_client.delete(site_path(own_id), headers=caller.headers)
  assert control.status_code == 204, control.text
  version = await sites_version(redis_db)

  response = await auth_client.delete(site_path(site_id), headers=caller.headers)

  assert response.status_code == 404, response.text
  assert error_code(response) == "not_found"
  assert await stored(db_session, site_id) == before
  assert await sites_version(redis_db) == version


async def test_delete_by_an_outsider_is_404_and_the_site_stays(
  auth_client: httpx.AsyncClient, caller: Caller, db_session: AsyncSession, redis_db: Redis
) -> None:
  own = await make_site(db_session, organization=caller.organization)
  foreign = await make_site(db_session)
  await db_session.commit()
  own_id, foreign_id, before = own.id, foreign.id, (foreign.domain, foreign.timezone)
  # The caller may remove their own site, so the 404 below comes from the tenant check
  control = await auth_client.delete(site_path(own_id), headers=caller.headers)
  assert control.status_code == 204, control.text
  version = await sites_version(redis_db)

  response = await auth_client.delete(site_path(foreign_id), headers=caller.headers)

  assert response.status_code == 404, response.text
  assert error_code(response) == "not_found"
  assert await stored(db_session, foreign_id) == before
  assert await sites_version(redis_db) == version


# GET /sites/{site_id}/verify


async def test_verify_answers_false_for_a_site_without_events(
  auth_client: httpx.AsyncClient, caller: Caller, db_session: AsyncSession
) -> None:
  site = await make_site(db_session, organization=caller.organization)
  await db_session.commit()

  response = await auth_client.get(site_path(site.id, "/verify"), headers=caller.headers)

  assert response.status_code == 200, response.text
  assert response.json() == {"installed": False}


async def test_verify_answers_true_once_an_event_of_the_site_is_in_clickhouse(
  auth_client: httpx.AsyncClient, caller: Caller, db_session: AsyncSession, ch: AsyncClient
) -> None:
  site = await make_site(db_session, organization=caller.organization)
  await db_session.commit()
  await insert_events(ch, [make_event(site.id)])

  response = await auth_client.get(site_path(site.id, "/verify"), headers=caller.headers)

  assert response.status_code == 200, response.text
  assert response.json() == {"installed": True}


async def test_verify_ignores_events_of_other_sites(
  auth_client: httpx.AsyncClient,
  caller: Caller,
  db_session: AsyncSession,
  ch: AsyncClient,
  site_id: int,
) -> None:
  site = await make_site(db_session, organization=caller.organization)
  await db_session.commit()
  # site_id is a ClickHouse id no Postgres site has, so ClickHouse holds an event that isn't ours
  await insert_events(ch, [make_event(site_id)])

  response = await auth_client.get(site_path(site.id, "/verify"), headers=caller.headers)

  assert response.status_code == 200, response.text
  assert response.json() == {"installed": False}


async def test_verify_answers_404_to_an_outsider(
  auth_client: httpx.AsyncClient, caller: Caller, db_session: AsyncSession, ch: AsyncClient
) -> None:
  own = await make_site(db_session, organization=caller.organization)
  foreign = await make_site(db_session)
  await db_session.commit()
  await insert_events(ch, [make_event(foreign.id)])
  control = await auth_client.get(site_path(own.id, "/verify"), headers=caller.headers)
  assert control.status_code == 200, control.text

  response = await auth_client.get(site_path(foreign.id, "/verify"), headers=caller.headers)

  assert response.status_code == 404, response.text
  assert error_code(response) == "not_found"


async def test_verify_answers_503_stats_unavailable_when_clickhouse_is_unavailable(
  settings: Settings,
  tmp_path: Path,
  auth_client: httpx.AsyncClient,
  caller: Caller,
  db_session: AsyncSession,
) -> None:
  site = await make_site(db_session, organization=caller.organization)
  await db_session.commit()
  # A second api app on the same session and Redis, whose reader points at a dead port
  dead = auth_settings_for(
    settings,
    tmp_path,
    ingest_base_url=AnyHttpUrl(INGEST_BASE_URL),
    clickhouse_reader_url=Secret(AnyHttpUrl(DEAD_READER_URL)),
  )

  async with serve(build_auth_app(dead, db_session)) as client:
    response = await client.get(site_path(site.id, "/verify"), headers=caller.headers)

  assert response.status_code == 503, response.text
  body = response.json()["error"]
  assert body["code"] == "stats_unavailable"
  assert set(body) == {"code", "message", "details"}
