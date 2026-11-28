"""The country of an IP address, from DB-IP's free country file (decision 51).

Looked up for kept events only, inside ingest, before the IP is discarded.
"""

import re
from datetime import UTC, date, datetime
from ipaddress import IPv6Address, ip_address
from pathlib import Path

import maxminddb

UNKNOWN_COUNTRY = "ZZ"
# What the events table's FixedString(2) takes: anything else would fail the insert
COUNTRY_CODE = re.compile(r"[A-Z]{2}")


class Geo:
  """Country lookups from an open file. Without one, every country is ZZ."""

  def __init__(self, reader: maxminddb.Reader | None = None) -> None:
    self._reader = reader

  @property
  def build_date(self) -> date | None:
    """The UTC day the file was built, which tells the operator its month; None without one."""
    if self._reader is None:
      return None
    return datetime.fromtimestamp(self._reader.metadata().build_epoch, UTC).date()

  def country(self, ip: str) -> str:
    """The two-letter code of the address's country, or ZZ. Never raises, never logs."""
    if self._reader is None:
      return UNKNOWN_COUNTRY
    try:
      address = ip_address(ip)
      # The file keeps IPv4 in its own subtree: ::ffff:198.51.100.7 is 198.51.100.7
      if isinstance(address, IPv6Address) and address.ipv4_mapped is not None:
        address = address.ipv4_mapped
      record = self._reader.get(address)
    # ValueError: not an address (a local run's odd X-Real-IP), or a closed file.
    # InvalidDatabaseError: a file that opened but is corrupt further in. Its message
    # names the address, so letting it out would put the IP in a 500's traceback log
    except (ValueError, maxminddb.InvalidDatabaseError):
      return UNKNOWN_COUNTRY
    if not isinstance(record, dict):
      return UNKNOWN_COUNTRY
    country = record.get("country")
    code = country.get("iso_code") if isinstance(country, dict) else None
    if isinstance(code, str) and COUNTRY_CODE.fullmatch(code):
      return code
    return UNKNOWN_COUNTRY

  def close(self) -> None:
    """Close the file. A Geo without one has nothing to close."""
    if self._reader is not None:
      self._reader.close()


def open_geo(path: Path) -> Geo:
  """Open the country file, memory-mapped and read by maxminddb's C extension.

  Raises FileNotFoundError when it's missing, InvalidDatabaseError when it isn't one.
  """
  # MODE_MMAP_EXT, not MODE_MEMORY: MODE_MEMORY is the pure Python reader, about 30 us a
  # lookup against 3 us, and the mapped file sits in the OS page cache, not the heap
  return Geo(maxminddb.open_database(path, maxminddb.MODE_MMAP_EXT))
