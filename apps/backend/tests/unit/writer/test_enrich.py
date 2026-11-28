from datetime import UTC, datetime

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from tests.factories import make_entry

from mieru.writer.enrich import to_row

SITE_ID = 7
AT = datetime(2026, 11, 21, 12, 30, 5, 250_000, tzinfo=UTC)
AT_MS = 1_795_264_205_250  # AT in milliseconds since the epoch
PROBE_UA = "MieruPrivacyProbe/1.0"


def test_the_event_fields_are_copied() -> None:
  entry = make_entry(
    SITE_ID, n="signup", vid=42, r="https://news.ycombinator.com/", cc="DE", p={"plan": "pro"}
  )
  row = to_row(entry)
  assert (row.site_id, row.name, row.visitor_id) == (SITE_ID, "signup", 42)
  assert (row.referrer, row.country, row.props) == (
    "https://news.ycombinator.com/",
    "DE",
    {"plan": "pro"},
  )


def test_the_timestamp_is_the_entry_time_in_utc() -> None:
  row = to_row(make_entry(SITE_ID, ts=AT_MS))
  assert row.timestamp == AT
  assert row.timestamp.tzinfo is UTC


@pytest.mark.parametrize(
  ("url", "hostname", "pathname"),
  [
    ("https://example.com/pricing", "example.com", "/pricing"),
    ("https://Shop.Example.COM:8443/Cart?utm_source=x#top", "shop.example.com", "/Cart"),
    ("https://example.com", "example.com", "/"),
    ("https://example.com?q=1", "example.com", "/"),
    ("http://[::1", "", "/"),
  ],
)
def test_host_and_path_come_from_the_url(url: str, hostname: str, pathname: str) -> None:
  row = to_row(make_entry(SITE_ID, u=url))
  assert (row.hostname, row.pathname) == (hostname, pathname)


def test_no_session_yet() -> None:
  row = to_row(make_entry(SITE_ID, ts=AT_MS))
  assert (row.session_id, row.session_start) == (0, AT)


# Enrichment: source and UTM tags from the URL and the referrer, the rest from the user agent

IPHONE_SAFARI = (
  "Mozilla/5.0 (iPhone; CPU iPhone OS 18_1 like Mac OS X) AppleWebKit/605.1.15"
  " (KHTML, like Gecko) Version/18.1 Mobile/15E148 Safari/604.1"
)
CHROME_MACOS = (
  "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko)"
  " Chrome/131.0.0.0 Safari/537.36"
)


def test_enrich_utm_tags_and_source_come_from_the_url() -> None:
  url = "https://example.com/?utm_source=newsletter&utm_medium=email&utm_campaign=launch"
  row = to_row(make_entry(SITE_ID, u=url, r="https://www.google.com/"))
  assert (row.source, row.utm_source, row.utm_medium, row.utm_campaign) == (
    "newsletter",
    "newsletter",
    "email",
    "launch",
  )


@pytest.mark.parametrize(
  ("referrer", "source"),
  [
    ("https://www.google.co.uk/search?q=mieru", "Google"),
    ("https://news.ycombinator.com/item?id=1", "Hacker News"),
    ("https://www.news.example/story", "news.example"),
    ("", "Direct"),
    ("https://example.com/pricing", "Direct"),
  ],
  ids=["google", "hacker_news", "unknown_host", "no_referrer", "own_host"],
)
def test_enrich_source_comes_from_the_referrer(referrer: str, source: str) -> None:
  row = to_row(make_entry(SITE_ID, u="https://example.com/", r=referrer))
  assert (row.source, row.utm_source, row.utm_medium, row.utm_campaign) == (source, "", "", "")


def test_enrich_referrer_stays_as_sent() -> None:
  referrer = "https://www.Google.co.uk/search?q=mieru"
  row = to_row(make_entry(SITE_ID, r=referrer))
  assert (row.source, row.referrer) == ("Google", referrer)


@pytest.mark.parametrize(
  ("user_agent", "parsed"),
  [
    (IPHONE_SAFARI, ("mobile", "Safari", "iOS")),
    (CHROME_MACOS, ("desktop", "Chrome", "macOS")),
    ("MieruTest/1.0", ("desktop", "Other", "Other")),
  ],
  ids=["iphone_safari", "chrome_macos", "unknown"],
)
def test_enrich_device_browser_and_os_come_from_the_user_agent(
  user_agent: str, parsed: tuple[str, str, str]
) -> None:
  row = to_row(make_entry(SITE_ID, ua=user_agent))
  assert (row.device, row.browser, row.os) == parsed


def test_the_row_holds_no_user_agent_and_no_org_id() -> None:
  entry = make_entry(SITE_ID, ua=PROBE_UA)
  dumped = str(to_row(entry).model_dump())
  assert PROBE_UA not in dumped
  assert str(entry.org_id) not in dumped


@settings(derandomize=True)
@given(scheme=st.sampled_from(["http://", "https://"]), rest=st.text(max_size=200))
def test_any_url_that_ingest_accepts_gives_a_row(scheme: str, rest: str) -> None:
  row = to_row(make_entry(SITE_ID, u=scheme + rest))
  assert row.pathname.startswith("/")
  assert row.hostname == row.hostname.lower()
