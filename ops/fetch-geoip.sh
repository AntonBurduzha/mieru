#!/usr/bin/env bash
# Downloads DB-IP's free IP-to-country database, which ingest reads to set each event's
# country. CI runs it before every image build, and the image carries the file.
# Run it once locally too; without the file every country is ZZ.
#
#   ops/fetch-geoip.sh           # writes apps/backend/data/dbip-country-lite.mmdb
#   ops/fetch-geoip.sh <out>     # writes <out>
#
# DB-IP publishes a new file each month. This takes the current UTC month's, or the
# month before's when the new one isn't out yet. The file replaces <out> only after it
# unpacks and looks like a MaxMind DB, so a failed run leaves an old file as it was.
# The data is DB-IP's "IP to Country Lite", under CC BY 4.0: https://db-ip.com
set -euo pipefail

readonly BASE_URL=https://download.db-ip.com/free
# The real file is about 8.5 MB; anything this small is an error page or a cut download
readonly MIN_BYTES=1000000
# Every MaxMind DB file ends with its metadata, which starts with these bytes
readonly MMDB_MARKER=$'\xab\xcd\xefMaxMind.com'

# The temporary files, global so the EXIT trap still sees them after main returns
GZ=
TMP=

die() { printf 'fetch-geoip: %s\n' "$*" >&2; exit 1; }
cleanup() { rm -f "$GZ" "$TMP"; }

main() {
  local repo out dir url="" size ym
  repo="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
  out="${1:-$repo/apps/backend/data/dbip-country-lite.mmdb}"
  dir="$(dirname "$out")"
  mkdir -p "$dir" 2>/dev/null || die "can't create $dir"

  # Both temporary files sit beside the target, so the last step is a rename
  trap cleanup EXIT
  GZ="$(mktemp "$dir/.dbip.XXXXXX")" || die "can't write to $dir"
  TMP="$(mktemp "$dir/.dbip.XXXXXX")" || die "can't write to $dir"

  for ym in "$(date -u +%Y-%m)" "$(previous_month)"; do
    # -f: a 404 (the month isn't out yet) is a failure, not an HTML page saved as the file
    if curl -fsSL --retry 3 --connect-timeout 10 --max-time 300 -o "$GZ" \
        "$BASE_URL/dbip-country-lite-$ym.mmdb.gz"; then
      url="$BASE_URL/dbip-country-lite-$ym.mmdb.gz"
      break
    fi
    printf 'fetch-geoip: no file for %s, trying the month before\n' "$ym" >&2
  done
  [[ -n "$url" ]] || die "no file for this month or the last at $BASE_URL"

  gunzip -c "$GZ" > "$TMP" || die "$url doesn't unpack"
  size="$(wc -c < "$TMP" | tr -d ' ')"
  (( size >= MIN_BYTES )) || die "$url unpacks to only $size bytes"
  LC_ALL=C grep -q "$MMDB_MARKER" "$TMP" || die "$url isn't a MaxMind DB file"

  chmod 644 "$TMP"
  mv -f "$TMP" "$out"
  printf 'fetch-geoip: %s -> %s (%s bytes)\n' "$url" "$out" "$size"
}

# The UTC month before this one, as YYYY-MM. Plain arithmetic, because GNU and BSD
# date take different flags for "last month"
previous_month() {
  local year month
  year="$(date -u +%Y)"
  month=$((10#$(date -u +%m) - 1))
  if (( month == 0 )); then
    month=12
    year=$((year - 1))
  fi
  printf '%04d-%02d' "$year" "$month"
}

main "$@"
