import pytest

from mieru.core.urls import host, parent_domains


@pytest.mark.parametrize(
  ("url", "expected"),
  [
    pytest.param("https://example.com/path?q=1#top", "example.com", id="plain"),
    pytest.param("https://Blog.EXAMPLE.com/", "blog.example.com", id="lowercase"),
    pytest.param("https://example.com:8443/docs", "example.com", id="no_port"),
    pytest.param("https://www.example.com/", "example.com", id="no_www"),
    pytest.param("https://WWW.Example.COM:8080/", "example.com", id="www_any_case_and_port"),
    # Only one leading www. goes, as bots and sources removed it
    pytest.param("https://www.www.example.com/", "www.example.com", id="one_www_only"),
    pytest.param("https://wwwexample.com/", "wwwexample.com", id="www_without_dot_stays"),
    pytest.param("https://blog.www.example.com/", "blog.www.example.com", id="inner_www_stays"),
  ],
)
def test_urls_host_is_lowercase_without_port_or_www(url: str, expected: str) -> None:
  assert host(url) == expected


@pytest.mark.parametrize(
  "url",
  [
    pytest.param("", id="empty"),
    pytest.param("not a url", id="no_scheme"),
    pytest.param("/relative/path", id="relative"),
    pytest.param("http://[::1", id="unparseable"),
  ],
)
def test_urls_host_is_none_without_a_host(url: str) -> None:
  assert host(url) is None


def test_urls_parent_domains_start_at_the_host_and_climb() -> None:
  # Most specific first: sources take the first name that matches
  assert list(parent_domains("a.b.spam.com")) == ["a.b.spam.com", "b.spam.com", "spam.com"]


def test_urls_parent_domains_of_a_two_label_host_is_the_host() -> None:
  assert list(parent_domains("example.co")) == ["example.co"]


def test_urls_parent_domains_never_yield_the_bare_top_level_label() -> None:
  # a.b.spam.com is never looked up as com: a blocklist entry "com" would block every site
  assert "com" not in list(parent_domains("a.b.spam.com"))
  assert "uk" not in list(parent_domains("maps.google.co.uk"))
