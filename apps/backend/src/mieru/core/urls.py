from collections.abc import Iterator
from urllib.parse import urlsplit


def host(url: str) -> str | None:
  """The URL's host, lowercase, without its port and one leading "www."; None when none."""
  try:
    name = urlsplit(url).hostname
  except ValueError:
    return None  # "http://[::1" and the like: not a URL anyone can visit
  # hostname lowercases all but an IPv6 zone after "%"
  return name.lower().removeprefix("www.") if name else None


def parent_domains(host: str) -> Iterator[str]:
  """The host, then each domain it belongs to, never the bare top-level label:
  a.b.spam.com gives a.b.spam.com, b.spam.com and spam.com."""
  labels = host.split(".")
  for start in range(max(1, len(labels) - 1)):
    yield ".".join(labels[start:])
