"""Pipeline fixtures: the integration fixtures, and a site the apps' own engines can see.

The star import brings in settings, the autouse test_database and ch_test_database,
db_engine, redis_db and serve. A shared tests/conftest.py would give the unit tests the
autouse database fixtures too.
"""

from collections.abc import AsyncIterator
from uuid import uuid4

import pytest
from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncEngine
from tests.factories import make_membership, make_organization, make_site, make_user
from tests.integration.api.conftest import PASSWORD, Account
from tests.integration.conftest import *  # noqa: F403

from mieru.db.session import make_sessionmaker
from mieru.models import Membership, Organization, Site, User


@pytest.fixture
async def live_site(db_engine: AsyncEngine) -> AsyncIterator[Site]:
  """A committed site in a new organization; deleted, then its organization, at teardown.

  db_session's outer transaction is rolled back, so the app's own engine never sees it.
  This site is committed, so the ingest app's startup loads it like any real site.
  """
  sessions = make_sessionmaker(db_engine)
  async with sessions() as session:
    organization = await make_organization(session)
    site = await make_site(
      session, organization=organization, domain=f"e2e-{uuid4().hex[:12]}.example.com"
    )
    await session.commit()
  try:
    yield site
  finally:
    async with sessions() as session:
      await session.execute(delete(Site).where(Site.id == site.id))
      await session.execute(delete(Organization).where(Organization.id == organization.id))
      await session.commit()


@pytest.fixture
async def live_owner(db_engine: AsyncEngine, live_site: Site) -> AsyncIterator[Account]:
  """A committed, verified owner of live_site, who logs in with PASSWORD.

  Deleted at teardown, membership first, before live_site deletes the site and its
  organization. Deleting the user deletes the sessions its logins made.
  """
  sessions = make_sessionmaker(db_engine)
  async with sessions() as session:
    organization = await session.get(Organization, live_site.organization_id)
    assert organization is not None
    user = await make_user(session, email=f"e2e-{uuid4().hex[:12]}@example.com", password=PASSWORD)
    await make_membership(session, user=user, organization=organization, role="owner")
    await session.commit()
    user_id, email = user.id, user.email
  try:
    yield Account(email=email, password=PASSWORD)
  finally:
    async with sessions() as session:
      await session.execute(delete(Membership).where(Membership.user_id == user_id))
      await session.execute(delete(User).where(User.id == user_id))
      await session.commit()
