"""Browser, OS and device from a user agent string, by hand-written token rules (decision 52).

Each list is tried in order and the first rule with a token in the string wins. Tokens
are case-sensitive, as browsers send them. Most real strings name several browsers
(Edge says Chrome and Safari too), so the specific ones come first.
"""

from dataclasses import dataclass
from typing import Literal

OTHER = "Other"

Device = Literal["desktop", "mobile", "tablet"]

BROWSERS: tuple[tuple[str, tuple[str, ...]], ...] = (
  ("Edge", ("Edg/", "EdgA/", "EdgiOS/", "Edge/")),
  ("Opera", ("OPR/", "OPiOS/", "Opera")),
  ("Samsung Internet", ("SamsungBrowser/",)),
  ("Yandex Browser", ("YaBrowser/",)),
  ("Vivaldi", ("Vivaldi/",)),
  # In-app browsers, before the engine they run on
  ("Facebook", ("FBAN/", "FBAV/", "FB_IAB/")),
  ("Instagram", ("Instagram",)),
  ("Firefox", ("Firefox/", "FxiOS/")),
  ("Chrome", ("Chrome/", "CriOS/")),
  ("Safari", ("Safari/",)),
)
SYSTEMS: tuple[tuple[str, tuple[str, ...]], ...] = (
  ("Windows", ("Windows",)),
  # Before macOS: every iPhone and iPad string says "like Mac OS X"
  ("iOS", ("iPhone", "iPad", "iPod")),
  ("macOS", ("Macintosh", "Mac OS X")),
  # Before Linux: every Android string says "Linux"
  ("Android", ("Android",)),
  ("ChromeOS", ("CrOS",)),
  ("Linux", ("Linux",)),
)
APPLE_MOBILE = ("iPhone", "iPad", "iPod")
TABLET = ("iPad", "Tablet", "Kindle", "Silk/")
MOBILE = ("Mobi", "iPhone", "iPod", "Opera Mini")


@dataclass(frozen=True, slots=True)
class UserAgent:
  """What the events table keeps of a user agent: names only, never the string."""

  browser: str
  os: str
  device: Device


def parse_user_agent(user_agent: str) -> UserAgent:
  """The browser, OS and device a user agent names; Other and desktop when it names none.

  No cache: the rules take microseconds, and a cache would keep raw user agents in memory.
  """
  return UserAgent(
    browser=_browser(user_agent),
    os=_first(SYSTEMS, user_agent),
    device=_device(user_agent),
  )


def _browser(user_agent: str) -> str:
  name = _first(BROWSERS, user_agent)
  # An iOS web view inside an app: WebKit, with no Safari token
  if name == OTHER and _has(user_agent, APPLE_MOBILE) and "AppleWebKit/" in user_agent:
    return "Safari"
  return name


def _device(user_agent: str) -> Device:
  # Tablets first: an iPad says "Mobile" too
  if _has(user_agent, TABLET) or ("Android" in user_agent and "Mobi" not in user_agent):
    return "tablet"
  if _has(user_agent, MOBILE):
    return "mobile"
  return "desktop"


def _first(rules: tuple[tuple[str, tuple[str, ...]], ...], user_agent: str) -> str:
  for name, tokens in rules:
    if _has(user_agent, tokens):
      return name
  return OTHER


def _has(user_agent: str, tokens: tuple[str, ...]) -> bool:
  return any(token in user_agent for token in tokens)
