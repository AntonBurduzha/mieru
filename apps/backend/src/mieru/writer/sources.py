"""The traffic source and UTM tags of an event, from its URL and its referrer (decision 53)."""

import re
from dataclasses import dataclass
from urllib.parse import parse_qs, urlsplit

DIRECT = "Direct"
UTM_KEYS = ("utm_source", "utm_medium", "utm_campaign")

# Referrer hosts with a name, matched on the host or any parent domain of it, after
# one leading "www." is removed: l.facebook.com is Facebook. Google is GOOGLE below
KNOWN_SOURCES: dict[str, str] = {
  "bing.com": "Bing",
  "duckduckgo.com": "DuckDuckGo",
  "yahoo.com": "Yahoo",
  "yahoo.co.jp": "Yahoo",
  "yandex.ru": "Yandex",
  "yandex.com": "Yandex",
  "ya.ru": "Yandex",
  "baidu.com": "Baidu",
  "ecosia.org": "Ecosia",
  "search.brave.com": "Brave Search",
  "facebook.com": "Facebook",
  "fb.com": "Facebook",
  "fb.me": "Facebook",
  "instagram.com": "Instagram",
  "x.com": "X",
  "twitter.com": "X",
  "t.co": "X",
  "linkedin.com": "LinkedIn",
  "lnkd.in": "LinkedIn",
  "reddit.com": "Reddit",
  "news.ycombinator.com": "Hacker News",
  "youtube.com": "YouTube",
  "youtu.be": "YouTube",
  "github.com": "GitHub",
  "pinterest.com": "Pinterest",
  "tiktok.com": "TikTok",
  "t.me": "Telegram",
  "telegram.org": "Telegram",
  "chatgpt.com": "ChatGPT",
  "chat.openai.com": "ChatGPT",
  "perplexity.ai": "Perplexity",
  "wikipedia.org": "Wikipedia",
}
# Google has a domain per country: google.de, google.co.uk, google.com.br
GOOGLE = re.compile(r"google\.(?:[a-z]{2,3}|co\.[a-z]{2}|com\.[a-z]{2})")


@dataclass(frozen=True, slots=True)
class Source:
  """Where a visit came from: the source name and the three UTM tags, "" when not set."""

  source: str
  utm_source: str
  utm_medium: str
  utm_campaign: str


def classify_source(url: str, referrer: str) -> Source:
  """The source of an event on url: its utm_source, else its referrer's name, else Direct."""
  utm_source, utm_medium, utm_campaign = utm_tags(url)
  source = utm_source or referrer_source(referrer, page_host=_host(url))
  return Source(source, utm_source, utm_medium, utm_campaign)


def utm_tags(url: str) -> tuple[str, str, str]:
  """The first utm_source, utm_medium and utm_campaign in the URL's query, stripped."""
  try:
    query = parse_qs(urlsplit(url).query)
  except ValueError:
    return "", "", ""
  first = [query.get(key, [""])[0].strip() for key in UTM_KEYS]
  return first[0], first[1], first[2]


def referrer_source(referrer: str, *, page_host: str) -> str:
  """The referrer's name, its host, or Direct when it has no host or is the page's own."""
  host = _host(referrer)
  # A link inside the site is not where the visit came from
  if not host or host == page_host:
    return DIRECT
  return source_name(host)


def source_name(host: str) -> str:
  """The name of a host, or of a parent domain of it; else the host itself."""
  labels = host.split(".")
  for start in range(len(labels)):
    candidate = ".".join(labels[start:])
    name = KNOWN_SOURCES.get(candidate)
    if name is not None:
      return name
    if GOOGLE.fullmatch(candidate):
      return "Google"
  return host


def _host(url: str) -> str:
  """The URL's host, lowercase, without its port and one leading "www."; "" when none."""
  try:
    host = urlsplit(url).hostname or ""
  except ValueError:
    return ""
  return host.removeprefix("www.")
