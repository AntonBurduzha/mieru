"""
uv run python -m mieru.tools.seed --site-id 1 --events 100000 --days 30
"""

import argparse
import asyncio
import hashlib
import random
import sys
from collections.abc import Iterator, Sequence
from datetime import UTC, datetime

from mieru.core import clock
from mieru.core.clickhouse import ClickHouse
from mieru.core.config import get_settings
from mieru.writer.enrich import EventRow
from mieru.writer.inserter import insert_rows

# Rows per insert: one block each, as the writer sends them
BLOCK = 10_000
DAY_S = 86_400
# A visit lasts at most 6 page views 5 minutes apart and a signup a minute later, so a
# visit started this long before the end ends before it
LONGEST_VISIT_S = 30 * 60

HOSTNAME = "seed.example"
PAGES = ("/", "/pricing", "/blog", "/blog/hello-world", "/docs", "/about")
# source, referrer, utm_source, utm_medium, utm_campaign
SOURCES = (
  ("Direct", "", "", "", ""),
  ("Google", "https://www.google.com/", "", "", ""),
  ("news.example", "https://news.example/item?id=1", "", "", ""),
  ("newsletter", "", "newsletter", "email", "launch"),
)
COUNTRIES = ("NL", "DE", "US", "UA", "ZZ")
# browser, os, device
AGENTS = (
  ("Chrome", "macOS", "desktop"),
  ("Firefox", "Linux", "desktop"),
  ("Safari", "iOS", "mobile"),
  ("Chrome", "Android", "mobile"),
  ("Safari", "iPadOS", "tablet"),
)
# Page views per visit; the ones make about 40% of visits bounce
PAGE_COUNTS = (1, 1, 1, 2, 2, 3, 4, 6)


def generate(site_id: int, *, events: int, days: int, end: datetime, seed: int) -> list[EventRow]:
  """Fake traffic: exactly `events` rows in the `days` days before `end`.

  The same arguments give the same rows, so a test knows its answers.
  """
  rng = random.Random(seed)  # noqa: S311 (fake traffic, reproducible on purpose)
  # ClickHouse keeps whole seconds; so does the generator, so an answer counted here
  # matches the one counted there
  end_s = int(end.timestamp())
  first_s = end_s - days * DAY_S
  visitors = max(1, events // 8)
  rows: list[EventRow] = []
  while len(rows) < events:
    rows.extend(visit(rng, site_id, first_s, end_s, visitors, seed))
  # The last visit may be cut short; its first rows, the page view that starts it, stay
  del rows[events:]
  return rows


def visit(
  rng: random.Random, site_id: int, first_s: int, end_s: int, visitors: int, seed: int
) -> Iterator[EventRow]:
  """The rows of one visit, oldest first: page views, and sometimes a signup."""
  visitor = rng.randrange(visitors)
  session_id = rng.getrandbits(63) or 1
  start_s = rng.randrange(first_s, end_s - LONGEST_VISIT_S)
  source, referrer, utm_source, utm_medium, utm_campaign = rng.choice(SOURCES)
  browser, os, device = rng.choice(AGENTS)
  country = rng.choice(COUNTRIES)

  def row(at_s: int, name: str, pathname: str, props: dict[str, str]) -> EventRow:
    return EventRow(
      site_id=site_id,
      timestamp=datetime.fromtimestamp(at_s, UTC),
      name=name,
      visitor_id=visitor_id(seed, visitor, at_s // DAY_S),
      session_id=session_id,
      session_start=datetime.fromtimestamp(start_s, UTC),
      hostname=HOSTNAME,
      pathname=pathname,
      source=source,
      referrer=referrer,
      utm_source=utm_source,
      utm_medium=utm_medium,
      utm_campaign=utm_campaign,
      country=country,
      device=device,
      browser=browser,
      os=os,
      props=props,
    )

  at_s = start_s
  pathname = "/"
  for index in range(rng.choice(PAGE_COUNTS)):
    if index:
      at_s += rng.randint(10, 300)
    pathname = rng.choice(PAGES)
    yield row(at_s, "pageview", pathname, {})
  if rng.random() < 0.25:
    yield row(at_s + rng.randint(5, 60), "signup", pathname, {"plan": rng.choice(("free", "pro"))})


def visitor_id(seed: int, visitor: int, day: int) -> int:
  """The visitor's id on a UTC day: like ingest's daily salt, it changes at midnight."""
  digest = hashlib.blake2b(f"{seed}:{visitor}:{day}".encode(), digest_size=8).digest()
  return int.from_bytes(digest)


def positive(text: str) -> int:
  """An argparse type: a whole number above 0."""
  number = int(text)
  if number < 1:
    raise argparse.ArgumentTypeError(f"must be 1 or more, not {number}")
  return number


def moment(text: str) -> datetime:
  """An argparse type: an ISO 8601 time; one without an offset is UTC."""
  parsed = datetime.fromisoformat(text)
  return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
  """Read the command line. On bad arguments argparse prints usage and exits with 2."""
  parser = argparse.ArgumentParser(
    prog="python -m mieru.tools.seed",
    description="Insert fake traffic for one site into ClickHouse.",
  )
  parser.add_argument("--site-id", type=positive, required=True)
  parser.add_argument("--events", type=positive, default=1000)
  parser.add_argument("--days", type=positive, default=30)
  parser.add_argument("--seed", type=int, default=1, help="the same seed gives the same rows")
  parser.add_argument("--end", type=moment, help="ISO 8601, default now; rows end before it")
  return parser.parse_args(argv)


async def run(args: argparse.Namespace, ch: ClickHouse, *, env: str) -> int:
  """Generate the rows and insert them. Returns the exit code."""
  if env == "prod":
    # Fake events in production would be another customer's stats if the id were wrong
    print("seed refuses ENV=prod", file=sys.stderr)
    return 1
  end: datetime = args.end or clock.now()
  rows = generate(args.site_id, events=args.events, days=args.days, end=end, seed=args.seed)
  client = await ch.client()
  run_key = f"seed:{args.site_id}:{args.events}:{args.days}:{args.seed}:{int(end.timestamp())}"
  for first in range(0, len(rows), BLOCK):
    # The same arguments give the same tokens, so ClickHouse skips a rerun's blocks
    await insert_rows(client, rows[first : first + BLOCK], token=f"{run_key}:{first}")
  print(f"inserted {len(rows)} events for site {args.site_id}")
  return 0


async def run_once(args: argparse.Namespace) -> int:
  """Connect as the writer's user (the reader can't insert) for this one run."""
  settings = get_settings()
  ch = ClickHouse(settings)
  try:
    return await run(args, ch, env=settings.env)
  finally:
    await ch.close()


def main(argv: Sequence[str] | None = None) -> int:
  return asyncio.run(run_once(parse_args(argv)))


if __name__ == "__main__":
  sys.exit(main())
