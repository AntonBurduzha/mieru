"""The stream entry, written by the real ingest code and read by the real writer code."""

import json
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID

from tests.factories import make_geoip_db

from mieru.ingest.geo import open_geo
from mieru.ingest.pipeline import Accepted, parse_event, process
from mieru.ingest.salts import SaltCache
from mieru.ingest.site_cache import CachedSite, SiteCache
from mieru.ingest.visitor import visitor_id
from mieru.writer.batch import build_batch
from mieru.writer.enrich import EventRow
from mieru.writer.sessions import assign_sessions, session_id

ORG_ID = UUID("0b9f4f9e-8d1c-4a55-9f0a-6f4f2f1b2c3d")
NOW = datetime(2026, 11, 21, 12, 30, 5, 250_000, tzinfo=UTC)
SALT = bytes(range(16))
IP = "198.51.100.77"  # a documentation range; the test's own country file maps it to NL
UA = (
  "Mozilla/5.0 (iPhone; CPU iPhone OS 18_1 like Mac OS X) AppleWebKit/605.1.15"
  " (KHTML, like Gecko) Version/18.1 Mobile/15E148 Safari/604.1"
)


def test_an_entry_from_ingest_becomes_the_expected_row(tmp_path: Path) -> None:
  geo = open_geo(make_geoip_db(tmp_path / "country.mmdb", {"198.51.100.0/24": "NL"}))
  sites = SiteCache()
  sites.replace([CachedSite(id=7, org_id=ORG_ID, domain="example.com", status="active")])
  salts = SaltCache()
  salts.replace({NOW.date(): SALT})
  body = {
    "n": "signup",
    "d": "www.example.com",
    "u": "https://example.com/pricing?utm_source=hn&utm_campaign=launch",
    "r": "https://news.ycombinator.com/",
    "p": {"plan": "pro"},
  }
  try:
    result = process(
      parse_event(json.dumps(body).encode()),
      sites=sites,
      salts=salts,
      geo=geo,
      ip=IP,
      user_agent=UA,
      now=NOW,
    )
  finally:
    geo.close()
  assert isinstance(result, Accepted)

  batch = build_batch([("1795264205250-0", result.entry.to_fields())])

  assert batch.invalid == ()
  # No session records yet: the entry starts a session, its id derived from the entry id
  assert assign_sessions(batch.events, {}).rows == (
    EventRow(
      site_id=7,
      timestamp=NOW,
      name="signup",
      visitor_id=visitor_id(SALT, "example.com", IP, UA),
      session_id=session_id("1795264205250-0"),
      session_start=NOW,
      hostname="example.com",
      pathname="/pricing",
      # utm_source wins over the referrer
      source="hn",
      referrer="https://news.ycombinator.com/",
      utm_source="hn",
      utm_medium="",
      utm_campaign="launch",
      country="NL",
      device="mobile",
      browser="Safari",
      os="iOS",
      props={"plan": "pro"},
    ),
  )
