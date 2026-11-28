"""Browser, OS and device from real user agents, by the ordered token rules of T13.

Each rule is a case-sensitive token, and the first match wins, so most real strings name
several browsers: Edge, Opera, Samsung Internet and the in-app browsers all carry
"Chrome/" and "Safari/" too.
"""

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from mieru.writer.useragent import UserAgent, parse_user_agent

BROWSERS = {
  "Edge",
  "Opera",
  "Samsung Internet",
  "Yandex Browser",
  "Vivaldi",
  "Facebook",
  "Instagram",
  "Firefox",
  "Chrome",
  "Safari",
  "Other",
}
SYSTEMS = {"Windows", "iOS", "macOS", "Android", "ChromeOS", "Linux", "Other"}
DEVICES = {"desktop", "mobile", "tablet"}
# Every token the rules read, so generated strings hit them in any mix and order
TOKENS = [
  *("Edg/", "EdgA/", "EdgiOS/", "Edge/", "OPR/", "OPiOS/", "Opera", "Opera Mini"),
  *("SamsungBrowser/", "YaBrowser/", "Vivaldi/", "FBAN/", "FBAV/", "FB_IAB/", "Instagram"),
  *("Firefox/", "FxiOS/", "Chrome/", "CriOS/", "Safari/", "AppleWebKit/"),
  *("iPhone", "iPad", "iPod", "Windows", "Macintosh", "Mac OS X", "Android", "CrOS", "Linux"),
  *("Tablet", "Kindle", "Silk/", "Mobi"),
]

# Chrome has frozen the platform part of its user agent since the UA reduction: every
# Android phone and tablet says "Linux; Android 10; K", whatever it runs (Android 14 here)
CASES = [
  # Desktop
  pytest.param(
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko)"
    " Chrome/131.0.0.0 Safari/537.36",
    UserAgent("Chrome", "Windows", "desktop"),
    id="chrome_windows",
  ),
  pytest.param(
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko)"
    " Chrome/131.0.0.0 Safari/537.36",
    UserAgent("Chrome", "macOS", "desktop"),
    id="chrome_macos",
  ),
  pytest.param(
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko)"
    " Chrome/131.0.0.0 Safari/537.36",
    UserAgent("Chrome", "Linux", "desktop"),
    id="chrome_linux",
  ),
  pytest.param(
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:140.0) Gecko/20100101 Firefox/140.0",
    UserAgent("Firefox", "Windows", "desktop"),
    id="firefox_windows",
  ),
  pytest.param(
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10.15; rv:140.0) Gecko/20100101 Firefox/140.0",
    UserAgent("Firefox", "macOS", "desktop"),
    id="firefox_macos",
  ),
  pytest.param(
    "Mozilla/5.0 (X11; Ubuntu; Linux x86_64; rv:140.0) Gecko/20100101 Firefox/140.0",
    UserAgent("Firefox", "Linux", "desktop"),
    id="firefox_linux",
  ),
  pytest.param(
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko)"
    " Version/18.1 Safari/605.1.15",
    UserAgent("Safari", "macOS", "desktop"),
    id="safari_macos",
  ),
  pytest.param(
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko)"
    " Chrome/131.0.0.0 Safari/537.36 Edg/131.0.0.0",
    UserAgent("Edge", "Windows", "desktop"),
    id="edge_windows",
  ),
  pytest.param(
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko)"
    " Chrome/131.0.0.0 Safari/537.36 Edg/131.0.0.0",
    UserAgent("Edge", "macOS", "desktop"),
    id="edge_macos",
  ),
  pytest.param(
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko)"
    " Chrome/131.0.0.0 Safari/537.36 Edg/131.0.0.0",
    UserAgent("Edge", "Linux", "desktop"),
    id="edge_linux",
  ),
  pytest.param(
    # "CrOS" comes before "Linux" in the OS rules, and the string holds no "Linux"
    "Mozilla/5.0 (X11; CrOS x86_64 14541.0.0) AppleWebKit/537.36 (KHTML, like Gecko)"
    " Chrome/131.0.0.0 Safari/537.36",
    UserAgent("Chrome", "ChromeOS", "desktop"),
    id="chrome_chromeos",
  ),
  pytest.param(
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko)"
    " Chrome/130.0.0.0 Safari/537.36 OPR/115.0.0.0",
    UserAgent("Opera", "Windows", "desktop"),
    id="opera_windows",
  ),
  pytest.param(
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko)"
    " Chrome/130.0.0.0 YaBrowser/24.12.0.0 Safari/537.36",
    UserAgent("Yandex Browser", "Windows", "desktop"),
    id="yandex_windows",
  ),
  # iPhone and iPad: "like Mac OS X" is in every one, and "iPhone"/"iPad" come first
  pytest.param(
    "Mozilla/5.0 (iPhone; CPU iPhone OS 18_1 like Mac OS X) AppleWebKit/605.1.15"
    " (KHTML, like Gecko) Version/18.1 Mobile/15E148 Safari/604.1",
    UserAgent("Safari", "iOS", "mobile"),
    id="safari_iphone",
  ),
  pytest.param(
    "Mozilla/5.0 (iPhone; CPU iPhone OS 18_1 like Mac OS X) AppleWebKit/605.1.15"
    " (KHTML, like Gecko) CriOS/131.0.6778.73 Mobile/15E148 Safari/604.1",
    UserAgent("Chrome", "iOS", "mobile"),
    id="chrome_iphone",
  ),
  pytest.param(
    "Mozilla/5.0 (iPhone; CPU iPhone OS 18_1 like Mac OS X) AppleWebKit/605.1.15"
    " (KHTML, like Gecko) FxiOS/140.0 Mobile/15E148 Safari/605.1.15",
    UserAgent("Firefox", "iOS", "mobile"),
    id="firefox_iphone",
  ),
  pytest.param(
    "Mozilla/5.0 (iPhone; CPU iPhone OS 18_1 like Mac OS X) AppleWebKit/605.1.15"
    " (KHTML, like Gecko) Version/18.0 EdgiOS/131.2903.68 Mobile/15E148 Safari/605.1.15",
    UserAgent("Edge", "iOS", "mobile"),
    id="edge_iphone",
  ),
  pytest.param(
    # "iPad" is a tablet before "Mobile" makes it a phone. This is the string of Safari's
    # mobile mode: by default iPadOS Safari sends the macOS string, and counts as macOS
    "Mozilla/5.0 (iPad; CPU OS 18_1 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko)"
    " Version/18.1 Mobile/15E148 Safari/604.1",
    UserAgent("Safari", "iOS", "tablet"),
    id="safari_ipad",
  ),
  # Android: "Android" comes before "Linux" in the OS rules
  pytest.param(
    "Mozilla/5.0 (Linux; Android 10; K) AppleWebKit/537.36 (KHTML, like Gecko)"
    " Chrome/131.0.0.0 Mobile Safari/537.36",
    UserAgent("Chrome", "Android", "mobile"),
    id="chrome_android_phone",
  ),
  pytest.param(
    # A tablet's Chrome leaves "Mobile" out, and Android without "Mobi" is a tablet
    "Mozilla/5.0 (Linux; Android 10; K) AppleWebKit/537.36 (KHTML, like Gecko)"
    " Chrome/131.0.0.0 Safari/537.36",
    UserAgent("Chrome", "Android", "tablet"),
    id="chrome_android_tablet",
  ),
  pytest.param(
    "Mozilla/5.0 (Android 14; Mobile; rv:140.0) Gecko/140.0 Firefox/140.0",
    UserAgent("Firefox", "Android", "mobile"),
    id="firefox_android_phone",
  ),
  pytest.param(
    "Mozilla/5.0 (Android 14; Tablet; rv:140.0) Gecko/140.0 Firefox/140.0",
    UserAgent("Firefox", "Android", "tablet"),
    id="firefox_android_tablet",
  ),
  pytest.param(
    "Mozilla/5.0 (Linux; Android 10; K) AppleWebKit/537.36 (KHTML, like Gecko)"
    " SamsungBrowser/27.0 Chrome/125.0.0.0 Mobile Safari/537.36",
    UserAgent("Samsung Internet", "Android", "mobile"),
    id="samsung_internet",
  ),
  pytest.param(
    "Mozilla/5.0 (Linux; Android 10; K) AppleWebKit/537.36 (KHTML, like Gecko)"
    " Chrome/130.0.0.0 Mobile Safari/537.36 OPR/86.0.0.0",
    UserAgent("Opera", "Android", "mobile"),
    id="opera_android",
  ),
  pytest.param(
    "Mozilla/5.0 (Linux; Android 10; K) AppleWebKit/537.36 (KHTML, like Gecko)"
    " Chrome/131.0.0.0 Mobile Safari/537.36 EdgA/131.0.0.0",
    UserAgent("Edge", "Android", "mobile"),
    id="edge_android",
  ),
  pytest.param(
    # Silk names no browser rule of its own: its "like Chrome/" token makes it Chrome.
    # "Silk/" makes the Fire tablet a tablet
    "Mozilla/5.0 (Linux; Android 11; KFTRWI) AppleWebKit/537.36 (KHTML, like Gecko)"
    " Silk/131.3.1 like Chrome/131.0.6778.135 Safari/537.36",
    UserAgent("Chrome", "Android", "tablet"),
    id="silk_fire_tablet",
  ),
  # In-app browsers: their tokens come before "Chrome/" and "Safari/"
  pytest.param(
    "Mozilla/5.0 (iPhone; CPU iPhone OS 18_1 like Mac OS X) AppleWebKit/605.1.15"
    " (KHTML, like Gecko) Mobile/22B83 [FBAN/FBIOS;FBAV/489.0.0.36.106;FBBV/676588542;"
    "FBDV/iPhone15,2;FBMD/iPhone;FBSN/iOS;FBSV/18.1;FBSS/3;FBID/phone;FBLC/en_US;FBOP/5;"
    "FBRV/678797219]",
    UserAgent("Facebook", "iOS", "mobile"),
    id="facebook_iphone",
  ),
  pytest.param(
    "Mozilla/5.0 (Linux; Android 14; SM-S918B Build/UP1A.231005.007; wv) AppleWebKit/537.36"
    " (KHTML, like Gecko) Version/4.0 Chrome/131.0.6778.39 Mobile Safari/537.36"
    " [FB_IAB/FB4A;FBAV/490.0.0.42.79;]",
    UserAgent("Facebook", "Android", "mobile"),
    id="facebook_android",
  ),
  pytest.param(
    "Mozilla/5.0 (iPhone; CPU iPhone OS 18_1 like Mac OS X) AppleWebKit/605.1.15"
    " (KHTML, like Gecko) Mobile/15E148 Instagram 357.0.0.25.101 (iPhone15,3; iOS 18_1;"
    " en_US; en; scale=3.00; 1290x2796; 653426373)",
    UserAgent("Instagram", "iOS", "mobile"),
    id="instagram_iphone",
  ),
  pytest.param(
    "Mozilla/5.0 (Linux; Android 14; SM-S918B Build/UP1A.231005.007; wv) AppleWebKit/537.36"
    " (KHTML, like Gecko) Version/4.0 Chrome/131.0.6778.39 Mobile Safari/537.36"
    " Instagram 357.0.0.48.83 Android (34/14; 480dpi; 1080x2340; samsung; SM-S918B; dm3q;"
    " qcom; en_US; 657195470)",
    UserAgent("Instagram", "Android", "mobile"),
    id="instagram_android",
  ),
  # Nothing known
  pytest.param("MieruTest/1.0", UserAgent("Other", "Other", "desktop"), id="unknown"),
  pytest.param(
    # The rules are case-sensitive: no lowercase token matches
    "mozilla/5.0 (windows nt 10.0; win64; x64) applewebkit/537.36 (khtml, like gecko)"
    " chrome/131.0.0.0 safari/537.36",
    UserAgent("Other", "Other", "desktop"),
    id="lowercase",
  ),
]


@pytest.mark.parametrize(("user_agent", "expected"), CASES)
def test_real_user_agent_maps_to_browser_os_and_device(
  user_agent: str, expected: UserAgent
) -> None:
  assert parse_user_agent(user_agent) == expected


def test_user_agent_parts_are_named_browser_os_and_device() -> None:
  parsed = parse_user_agent(
    "Mozilla/5.0 (X11; Linux x86_64; rv:140.0) Gecko/20100101 Firefox/140.0"
  )
  assert (parsed.browser, parsed.os, parsed.device) == ("Firefox", "Linux", "desktop")


@settings(derandomize=True)
@given(
  user_agent=st.text(max_size=300)
  | st.lists(st.sampled_from(TOKENS) | st.text(max_size=8), max_size=12).map(" ".join)
)
def test_any_user_agent_maps_to_a_known_browser_os_and_device(user_agent: str) -> None:
  parsed = parse_user_agent(user_agent)
  assert parsed.browser in BROWSERS
  assert parsed.os in SYSTEMS
  assert parsed.device in DEVICES
