import pytest

from mieru.core import errors
from mieru.services import sites
from mieru.services.sites import normalize_domain


@pytest.mark.parametrize(
  ("raw", "expected"),
  [
    (" WWW.Example.COM ", "example.com"),
    ("www.www.a.com", "www.a.com"),
    ("blog.example.com", "blog.example.com"),
    ("wwwexample.com", "wwwexample.com"),
  ],
)
def test_normalize_domain(raw: str, expected: str) -> None:
  assert normalize_domain(raw) == expected


# 253 characters in five labels of 50 or 49: the longest name allowed
LONGEST_NAME = ".".join(["a" * 50] * 4 + ["a" * 49])
# 254 characters, every label short enough
TOO_LONG_NAME = ".".join(["a" * 50] * 5)


@pytest.mark.parametrize(
  ("raw", "expected"),
  [
    pytest.param("example.com", "example.com", id="bare"),
    pytest.param("www.example.com", "example.com", id="www"),
    pytest.param("www.www.example.com", "www.example.com", id="only-one-www"),
    pytest.param("Shop.Example.COM", "shop.example.com", id="capitals"),
    pytest.param("  example.com  ", "example.com", id="spaces"),
    pytest.param("https://www.example.com/", "example.com", id="pasted-https-url"),
    pytest.param("http://example.com", "example.com", id="pasted-http-url"),
    pytest.param(" HTTPS://WWW.Example.com/ ", "example.com", id="pasted-url-capitals-spaces"),
    pytest.param("Bücher.example", "xn--bcher-kva.example", id="internationalized"),
    pytest.param(
      "https://www.bücher.example/", "xn--bcher-kva.example", id="internationalized-url"
    ),
    pytest.param("blog.my-shop.co.uk", "blog.my-shop.co.uk", id="subdomain-and-hyphen"),
    pytest.param("365.example", "365.example", id="digits-before-the-last-label"),
    pytest.param(f"{'a' * 63}.com", f"{'a' * 63}.com", id="63-character-label"),
    pytest.param(LONGEST_NAME, LONGEST_NAME, id="253-characters"),
  ],
)
def test_clean_domain_accepts_and_cleans(raw: str, expected: str) -> None:
  assert sites.clean_domain(raw) == expected


@pytest.mark.parametrize(
  "raw",
  [
    pytest.param("localhost", id="localhost"),
    pytest.param("192.168.1.10", id="ipv4"),
    pytest.param("example.com:8080", id="port"),
    pytest.param("example.com/blog", id="path"),
    pytest.param("https://example.com/blog/", id="pasted-url-with-a-path"),
    pytest.param("example.com?ref=ad", id="query"),
    pytest.param("*.example.com", id="wildcard"),
    pytest.param("my_site.example.com", id="underscore"),
    pytest.param("example..com", id="empty-label"),
    pytest.param(f"{'a' * 64}.com", id="64-character-label"),
    pytest.param(TOO_LONG_NAME, id="over-253-characters"),
    pytest.param("", id="empty"),
    pytest.param("   ", id="only-spaces"),
    pytest.param("https://", id="only-a-scheme"),
    pytest.param("-shop.example", id="label-starts-with-hyphen"),
    pytest.param("shop-.example", id="label-ends-with-hyphen"),
    pytest.param("shop.example.123", id="last-label-starts-with-a-digit"),
    # Too long once encoded: the idna codec's UnicodeError
    pytest.param(f"{'ü' * 60}.example", id="internationalized-label-too-long"),
  ],
)
def test_clean_domain_refuses_with_invalid_domain(raw: str) -> None:
  with pytest.raises(errors.InvalidDomain):
    sites.clean_domain(raw)


def test_snippet_is_exactly_the_two_lines_to_paste() -> None:
  assert sites.snippet("shop.example", "https://ingest.mieru.test") == (
    "<script>window.mieru=window.mieru||function(){(mieru.q=mieru.q||[]).push(arguments)}"
    "</script>\n"
    '<script defer data-domain="shop.example" src="https://ingest.mieru.test/js/p.js"></script>'
  )
