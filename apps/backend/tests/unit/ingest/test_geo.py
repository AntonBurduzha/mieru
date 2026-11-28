"""The country lookup: a DB-IP style file read through maxminddb, that never raises.

Every name here holds "country", so the I3 feature check (-k country) selects it.
"""

import re
from collections.abc import Iterator, Mapping
from datetime import date, datetime
from ipaddress import ip_network
from pathlib import Path
from zoneinfo import ZoneInfo

import maxminddb
import pytest
import time_machine
from hypothesis import given, settings
from hypothesis import strategies as st
from mmdb_writer import MMDBWriter
from netaddr import IPSet
from structlog.testing import capture_logs
from tests.factories import make_geoip_db

from mieru.ingest.geo import UNKNOWN_COUNTRY, Geo, open_geo

# Documentation ranges (RFC 5737, RFC 3849), never a real visitor. These codes aren't
# two letters A-Z, each in a network of its own
MALFORMED = {
  "192.0.2.0/28": "nl",
  "192.0.2.16/28": "NLD",
  "192.0.2.32/28": "N",
  "192.0.2.48/28": "",
  "192.0.2.64/28": "N1",
  "192.0.2.80/28": "ÉU",
}
NETWORKS = {"198.51.100.0/24": "NL", "2001:db8::/32": "DE", **MALFORMED}
TWO_LETTERS = re.compile(r"[A-Z]{2}")


@pytest.fixture(scope="module")
def db_path(tmp_path_factory: pytest.TempPathFactory) -> Path:
  return make_geoip_db(tmp_path_factory.mktemp("geo") / "country.mmdb", NETWORKS)


@pytest.fixture(scope="module")
def geo(db_path: Path) -> Iterator[Geo]:
  """The test file, opened once for the module (hypothesis can't take a per-test fixture)"""
  geo = open_geo(db_path)
  yield geo
  geo.close()


# A whole record as the file stores it: a map, or a bare value
Record = dict[str, object] | str


def write_records(path: Path, records: Mapping[str, Record]) -> Path:
  """A database whose records are given whole, for shapes make_geoip_db can't write."""
  writer = MMDBWriter(ip_version=6, database_type="DBIP-Country-Lite", ipv4_compatible=True)
  for cidr, record in records.items():
    writer.insert_network(IPSet([cidr]), record)
  writer.to_db_file(str(path))
  return path


# Lookups


@pytest.mark.parametrize(
  ("ip", "code"),
  [
    ("198.51.100.7", "NL"),
    ("198.51.100.255", "NL"),
    ("2001:db8::1", "DE"),
    ("2001:db8:ffff::1", "DE"),
  ],
  ids=["ipv4", "ipv4_last", "ipv6", "ipv6_far"],
)
def test_country_of_a_mapped_address_is_its_code(geo: Geo, ip: str, code: str) -> None:
  assert geo.country(ip) == code


@pytest.mark.parametrize(
  "mapped", ["::ffff:198.51.100.7", "::ffff:c633:6407"], ids=["dotted", "hex"]
)
def test_country_of_an_ipv4_mapped_address_is_looked_up_as_ipv4(
  geo: Geo, db_path: Path, mapped: str
) -> None:
  # The file itself has no record under the mapped form: the lookup must unwrap it
  with maxminddb.open_database(db_path, maxminddb.MODE_MMAP_EXT) as reader:
    assert reader.get(mapped) is None
  assert geo.country(mapped) == "NL"


@pytest.mark.parametrize(
  "ip",
  ["203.0.113.7", "10.0.0.1", "192.168.1.1", "127.0.0.1", "::1", "fe80::1", "fe80::1%eth0"],
  ids=["unmapped", "private_10", "private_192", "loopback", "loopback_v6", "link_local", "zoned"],
)
def test_country_of_an_address_without_a_record_is_zz(geo: Geo, ip: str) -> None:
  assert geo.country(ip) == "ZZ"


@pytest.mark.parametrize(
  "value",
  ["", "not-an-ip", "unknown", "999.1.1.1", "198.51.100.7:443", "[2001:db8::1]", "198.51.100"],
)
def test_country_of_a_string_that_is_not_an_ip_is_zz(geo: Geo, value: str) -> None:
  assert geo.country(value) == "ZZ"


@pytest.mark.parametrize(
  "network",
  list(MALFORMED),
  ids=["lowercase", "three_letters", "one_letter", "empty", "digit", "not_a_to_z"],
)
def test_country_whose_code_is_not_two_letters_a_to_z_is_zz(geo: Geo, network: str) -> None:
  first_host = str(ip_network(network)[1])
  assert geo.country(first_host) == "ZZ"


@pytest.mark.parametrize(
  "record",
  [
    {"continent": {"code": "EU"}},
    {"country": {}},
    {"country": {"names": {"en": "Netherlands"}}},
    {"country": "NL"},
    {"country": {"iso_code": 5}},
    "NL",
  ],
  ids=["no_country", "empty_country", "no_iso_code", "country_not_a_map", "code_not_text", "flat"],
)
def test_country_of_a_record_without_a_code_is_zz(tmp_path: Path, record: Record) -> None:
  path = write_records(tmp_path / "odd.mmdb", {"198.51.100.0/24": record})
  geo = open_geo(path)
  try:
    assert geo.country("198.51.100.7") == "ZZ"
  finally:
    geo.close()


def test_country_of_a_file_with_a_corrupt_search_tree_is_zz(tmp_path: Path) -> None:
  # The metadata at the end still reads, so the file opens; the lookups then hit garbage.
  # The error maxminddb raises names the address, so it must never reach a log
  path = make_geoip_db(tmp_path / "country.mmdb", NETWORKS)
  data = bytearray(path.read_bytes())
  data[: len(data) // 3] = b"\xff" * (len(data) // 3)
  path.write_bytes(bytes(data))
  geo = open_geo(path)
  try:
    for ip in ("198.51.100.7", "2001:db8::1", "8.8.8.8"):
      assert geo.country(ip) == "ZZ"
  finally:
    geo.close()


def test_country_without_a_file_is_zz() -> None:
  assert UNKNOWN_COUNTRY == "ZZ"
  assert Geo().country("198.51.100.7") == "ZZ"


def test_country_lookup_never_logs(geo: Geo) -> None:
  with capture_logs() as logs:
    for value in ("198.51.100.7", "203.0.113.7", "not-an-ip", "", "192.0.2.1"):
      geo.country(value)
    Geo().country("198.51.100.7")
  assert logs == []


@settings(derandomize=True)
@given(value=st.text(max_size=60) | st.ip_addresses().map(str))
def test_country_of_any_string_is_two_letters(geo: Geo, value: str) -> None:
  assert TWO_LETTERS.fullmatch(geo.country(value))


# Opening the file


def test_country_file_that_is_missing_raises_file_not_found(tmp_path: Path) -> None:
  with pytest.raises(FileNotFoundError):
    open_geo(tmp_path / "missing.mmdb")


@pytest.mark.parametrize("content", [b"not a database\n" * 100, b""], ids=["text", "empty"])
def test_country_file_that_is_not_a_database_raises_invalid_database_error(
  tmp_path: Path, content: bytes
) -> None:
  path = tmp_path / "country.mmdb"
  path.write_bytes(content)
  with pytest.raises(maxminddb.InvalidDatabaseError):
    open_geo(path)


def test_country_file_build_date_is_its_build_day_in_utc(tmp_path: Path) -> None:
  # 01:30 in Kyiv is 23:30 UTC the day before. time-machine sets the local zone to Kyiv
  # while it travels, so a build day read in local time would be Nov 4
  built = datetime(2026, 11, 4, 1, 30, tzinfo=ZoneInfo("Europe/Kyiv"))
  with time_machine.travel(built, tick=False):
    geo = open_geo(make_geoip_db(tmp_path / "country.mmdb", NETWORKS))
    try:
      assert geo.build_date == date(2026, 11, 3)
    finally:
      geo.close()


def test_country_build_date_without_a_file_is_none() -> None:
  assert Geo().build_date is None


def test_country_file_reader_is_closed_by_close(db_path: Path) -> None:
  reader = maxminddb.open_database(db_path, maxminddb.MODE_MMAP_EXT)
  Geo(reader).close()
  assert reader.closed
