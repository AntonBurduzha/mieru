"""The traffic source and UTM tags of an event, from its URL and its referrer."""

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from mieru.writer.sources import DIRECT, KNOWN_SOURCES, Source, classify_source

PAGE = "https://example.com/pricing"


# UTM tags


@pytest.mark.parametrize(
  ("url", "tags"),
  [
    pytest.param(
      "https://example.com/?utm_source=newsletter&utm_medium=email&utm_campaign=launch",
      ("newsletter", "email", "launch"),
      id="all_three",
    ),
    pytest.param(
      "https://example.com/?utm_campaign=black+friday&utm_source=hacker%20news",
      ("hacker news", "", "black friday"),
      id="encoded_spaces",
    ),
    pytest.param(
      "https://example.com/?utm_source=%D0%BF%D0%BE%D1%88%D1%82%D0%B0", ("пошта", "", ""), id="utf8"
    ),
    pytest.param(
      "https://example.com/?utm_source=first&utm_source=second&utm_medium=a&utm_medium=b",
      ("first", "a", ""),
      id="repeated",
    ),
    pytest.param(
      "https://example.com/?utm_source=&utm_medium=email&utm_campaign=",
      ("", "email", ""),
      id="empty",
    ),
    pytest.param(
      "https://example.com/?utm_source=%20newsletter%20&utm_medium=+email+",
      ("newsletter", "email", ""),
      id="padded",
    ),
    pytest.param("https://example.com/?utm_source=+++", ("", "", ""), id="only_spaces"),
    pytest.param("https://example.com/pricing", ("", "", ""), id="missing"),
    pytest.param("https://example.com/?ref=hn&source=hn", ("", "", ""), id="other_keys"),
    pytest.param("https://example.com/#utm_source=hn", ("", "", ""), id="in_the_fragment"),
    pytest.param("http://[::1/?utm_source=hn", ("", "", ""), id="url_does_not_parse"),
  ],
)
def test_utm_tags_are_read_from_the_query(url: str, tags: tuple[str, str, str]) -> None:
  source = classify_source(url, "")
  assert (source.utm_source, source.utm_medium, source.utm_campaign) == tags


def test_utm_source_is_the_source_as_written() -> None:
  url = "https://example.com/?utm_source=HN&utm_medium=social&utm_campaign=launch"
  assert classify_source(url, "https://www.google.com/") == Source("HN", "HN", "social", "launch")


@pytest.mark.parametrize(
  ("url", "source"),
  [
    pytest.param("https://example.com/?utm_source=", "Google", id="empty"),
    pytest.param("https://example.com/?utm_source=%20", "Google", id="only_spaces"),
    pytest.param("https://example.com/?utm_medium=email", "Google", id="medium_only"),
  ],
)
def test_utm_source_that_is_empty_leaves_the_referrer_to_decide(url: str, source: str) -> None:
  assert classify_source(url, "https://www.google.com/").source == source


def test_utm_source_wins_over_the_page_own_host() -> None:
  url = "https://example.com/?utm_source=newsletter"
  assert classify_source(url, "https://example.com/").source == "newsletter"


# Direct


@pytest.mark.parametrize(
  ("url", "referrer"),
  [
    pytest.param(PAGE, "", id="no_referrer"),
    pytest.param(PAGE, "not a url", id="not_a_url"),
    pytest.param(PAGE, "http://[::1", id="does_not_parse"),
    pytest.param(PAGE, "/relative/path", id="no_host"),
    pytest.param(PAGE, "https://example.com/", id="own_host"),
    pytest.param(PAGE, "https://EXAMPLE.com:8443/docs", id="own_host_any_case_and_port"),
    pytest.param(PAGE, "https://www.example.com/", id="own_host_with_www"),
    pytest.param("https://www.example.com/", "https://example.com/", id="page_with_www"),
  ],
)
def test_source_is_direct_without_an_outside_referrer(url: str, referrer: str) -> None:
  assert classify_source(url, referrer) == Source("Direct", "", "", "")


def test_direct_is_the_name_for_no_outside_referrer() -> None:
  assert DIRECT == "Direct"


# Known sources

KNOWN = [
  ("https://www.bing.com/search?q=mieru", "Bing"),
  ("https://duckduckgo.com/", "DuckDuckGo"),
  ("https://search.yahoo.com/search?p=mieru", "Yahoo"),
  ("https://search.yahoo.co.jp/", "Yahoo"),
  ("https://yandex.ru/search/", "Yandex"),
  ("https://yandex.com/", "Yandex"),
  ("https://ya.ru/", "Yandex"),
  ("https://www.baidu.com/", "Baidu"),
  ("https://www.ecosia.org/", "Ecosia"),
  ("https://search.brave.com/search?q=mieru", "Brave Search"),
  ("https://l.facebook.com/l.php?u=x", "Facebook"),
  ("https://m.facebook.com/", "Facebook"),
  ("https://fb.com/", "Facebook"),
  ("https://fb.me/abc", "Facebook"),
  ("https://l.instagram.com/", "Instagram"),
  ("https://x.com/", "X"),
  ("https://twitter.com/", "X"),
  ("https://t.co/abc", "X"),
  ("https://www.linkedin.com/feed/", "LinkedIn"),
  ("https://lnkd.in/abc", "LinkedIn"),
  ("https://out.reddit.com/", "Reddit"),
  ("https://www.reddit.com/r/selfhosted/", "Reddit"),
  ("https://news.ycombinator.com/item?id=1", "Hacker News"),
  ("https://www.youtube.com/", "YouTube"),
  ("https://youtu.be/abc", "YouTube"),
  ("https://github.com/", "GitHub"),
  ("https://www.pinterest.com/", "Pinterest"),
  ("https://www.tiktok.com/", "TikTok"),
  ("https://t.me/channel", "Telegram"),
  ("https://telegram.org/", "Telegram"),
  ("https://chatgpt.com/", "ChatGPT"),
  ("https://chat.openai.com/", "ChatGPT"),
  ("https://www.perplexity.ai/", "Perplexity"),
  ("https://en.wikipedia.org/wiki/Web_analytics", "Wikipedia"),
  ("https://uk.m.wikipedia.org/", "Wikipedia"),
  # Google, by its domains rather than a table entry
  ("https://www.google.com/", "Google"),
  ("https://google.de/", "Google"),
  ("https://www.google.co.uk/", "Google"),
  ("https://www.google.co.jp/", "Google"),
  ("https://www.google.com.br/", "Google"),
  ("https://www.google.com.au/", "Google"),
  ("https://news.google.com/", "Google"),
  ("https://WWW.Google.CO.UK/", "Google"),
]


@pytest.mark.parametrize(("referrer", "source"), KNOWN, ids=[r for r, _ in KNOWN])
def test_known_host_and_its_subdomains_get_their_name(referrer: str, source: str) -> None:
  assert classify_source(PAGE, referrer) == Source(source, "", "", "")


@pytest.mark.parametrize(
  ("host", "name"),
  [
    ("bing.com", "Bing"),
    ("yahoo.com", "Yahoo"),
    ("yahoo.co.jp", "Yahoo"),
    ("yandex.ru", "Yandex"),
    ("yandex.com", "Yandex"),
    ("ya.ru", "Yandex"),
    ("search.brave.com", "Brave Search"),
    ("facebook.com", "Facebook"),
    ("fb.com", "Facebook"),
    ("fb.me", "Facebook"),
    ("x.com", "X"),
    ("twitter.com", "X"),
    ("t.co", "X"),
    ("linkedin.com", "LinkedIn"),
    ("lnkd.in", "LinkedIn"),
    ("news.ycombinator.com", "Hacker News"),
    ("youtube.com", "YouTube"),
    ("youtu.be", "YouTube"),
    ("t.me", "Telegram"),
    ("telegram.org", "Telegram"),
    ("chatgpt.com", "ChatGPT"),
    ("chat.openai.com", "ChatGPT"),
    ("perplexity.ai", "Perplexity"),
    ("wikipedia.org", "Wikipedia"),
  ],
)
def test_known_sources_hold_the_hosts_the_spec_names(host: str, name: str) -> None:
  assert KNOWN_SOURCES[host] == name


# Any other host is the source itself


@pytest.mark.parametrize(
  ("referrer", "source"),
  [
    pytest.param("https://news.example/story", "news.example", id="plain"),
    pytest.param("https://www.news.example/", "news.example", id="www_removed"),
    pytest.param("https://www.www.news.example/", "www.news.example", id="one_www_only"),
    pytest.param("https://News.Example:8443/", "news.example", id="lowercase_no_port"),
    pytest.param("http://blog.example.com/", "blog.example.com", id="subdomain_of_the_page"),
    # A known name matches whole labels only
    pytest.param("https://box.com/", "box.com", id="ends_like_x_com"),
    pytest.param("https://notfacebook.com/", "notfacebook.com", id="ends_like_facebook"),
    pytest.param("https://googleblog.com/", "googleblog.com", id="starts_like_google"),
    pytest.param("https://google.example.com/", "google.example.com", id="google_not_the_domain"),
    pytest.param("https://google.com.evil.example/", "google.com.evil.example", id="google_inside"),
  ],
)
def test_unknown_host_is_the_source_itself(referrer: str, source: str) -> None:
  assert classify_source(PAGE, referrer).source == source


# Any input


@settings(derandomize=True)
@given(
  url=st.text(max_size=120) | st.builds("https://example.com/?{}".format, st.text(max_size=80)),
  referrer=st.text(max_size=120) | st.builds("https://{}/".format, st.text(max_size=40)),
)
def test_any_url_and_referrer_give_a_source(url: str, referrer: str) -> None:
  source = classify_source(url, referrer)
  assert isinstance(source, Source)
  fields = (source.source, source.utm_source, source.utm_medium, source.utm_campaign)
  assert all(isinstance(field, str) for field in fields)
