#!/usr/bin/env bash
# Tests install-web inside its image, against temporary folders, run the way ops/deploy.sh
# runs it. Stops with a message at the first failure.
#
#   apps/web/deploy/install.test.sh <image>      for example mieru-web:ci
#
# Works with the bash 3.2 of macOS and with GNU or BSD date, find and touch. Files are aged
# with `touch -t`, because BSD touch has no `-d @<epoch>`.
set -euo pipefail

usage() { printf 'usage: install.test.sh <image>\n' >&2; exit 2; }
[[ $# -eq 1 && -n $1 ]] || usage
readonly IMAGE=$1

# Docker Desktop shares the temporary folders of macOS, so the container sees this folder
WORK=$(mktemp -d)
trap 'rm -rf "$WORK"' EXIT

CASE=
fail() { printf 'install.test.sh: FAIL [%s]: %s\n' "$CASE" "$*" >&2; exit 1; }
start() { CASE=$1; }
pass() { printf 'ok: %s\n' "$CASE"; }

new_target() { mktemp -d "$WORK/target.XXXXXX"; }

# Runs install-web on a target with the given arguments. Sets OUT (stdout) and STATUS
OUT=
STATUS=0
run_install() {
  local target=$1
  shift
  STATUS=0
  OUT=$(docker run --rm --network none --read-only --user "$(id -u):$(id -g)" \
    -v "$target:/target" "$IMAGE" "$@") || STATUS=$?
}

install_ok() {
  run_install "$@"
  [[ $STATUS -eq 0 ]] || fail "install-web ${*:2} exited $STATUS, want 0; stdout: $OUT"
}

expect_out() {
  [[ $OUT == "$1" ]] || fail "stdout was '$OUT', want '$1'"
}

expect_out_matches() {
  [[ $OUT != *$'\n'* && $OUT =~ $1 ]] || fail "stdout was '$OUT', want a line matching $1"
}

# The touch -t stamp, in UTC, of $1 days ago. GNU date reads -d @<epoch>, BSD date -r <epoch>
stamp_days_ago() {
  local now epoch
  now=$(date +%s)
  epoch=$((now - $1 * 86400))
  date -u -d "@$epoch" +%Y%m%d%H%M.%S 2>/dev/null || date -u -r "$epoch" +%Y%m%d%H%M.%S
}

# Sets the mtime of each path, and of everything under it, to $1 days ago
age() {
  local days=$1 stamp
  shift
  stamp=$(stamp_days_ago "$days")
  find "$@" -exec env TZ=UTC0 touch -h -t "$stamp" {} +
}

# What a target holds: each path with its symlink target or its checksum, sorted
snapshot() {
  (
    cd "$1"
    find . | LC_ALL=C sort | while IFS= read -r path; do
      if [[ -L $path ]]; then
        printf '%s -> %s\n' "$path" "$(readlink "$path")"
      elif [[ -f $path ]]; then
        printf '%s %s\n' "$path" "$(cksum <"$path")"
      else
        printf '%s/\n' "$path"
      fi
    done
  )
}

expect_current() {
  local target=$1 id=$2
  [[ -L $target/current ]] || fail "current is not a symlink"
  [[ $(readlink "$target/current") == "releases/$id" ]] ||
    fail "current points to '$(readlink "$target/current")', want the relative releases/$id"
  [[ -f $target/current/index.html ]] || fail "current/index.html doesn't resolve"
}

expect_no_temp_files() {
  local left
  left=$(cd "$1" && find . -mindepth 1 \( -name '.*' -o -name '*.tmp' \) -print)
  [[ -z $left ]] || fail "temporary files left behind: $left"
}

expect_shipped_assets() {
  local target=$1 asset
  for asset in "${ASSETS[@]}"; do
    [[ -f $target/assets/$asset && ! -L $target/assets/$asset ]] || fail "assets/$asset is missing"
  done
}

# What the image ships: its assets, and the files outside assets/ that make a release
listing=$(docker run --rm --entrypoint ls "$IMAGE" -1 /web/assets) ||
  { printf 'install.test.sh: cannot list /web/assets in %s; is the image built?\n' "$IMAGE" >&2; exit 1; }
ASSETS=()
while IFS= read -r asset; do
  if [[ -n $asset ]]; then ASSETS+=("$asset"); fi
done <<<"$listing"
readonly N=${#ASSETS[@]}
[[ $N -gt 0 ]] || { printf 'install.test.sh: %s has no /web/assets\n' "$IMAGE" >&2; exit 1; }
readonly FIRST_ASSET=${ASSETS[0]}
RELEASE_FILES=$(docker run --rm --entrypoint sh "$IMAGE" -c \
  'cd /web && find . -path ./assets -prune -o -type f -print' | LC_ALL=C sort)
readonly RELEASE_FILES

# ---------------------------------------------------------------------------------------
start 'a first install copies the assets and the release, and points current at it'
t=$(new_target)
install_ok "$t" r1
expect_out "web: r1 is current; $N new assets, 0 kept, 0 pruned"
expect_shipped_assets "$t"
[[ $(find "$t/assets" -type f | wc -l) -eq $N ]] || fail "assets/ holds files the image doesn't ship"
docker run --rm --entrypoint cat "$IMAGE" "/web/assets/$FIRST_ASSET" | cmp -s - "$t/assets/$FIRST_ASSET" ||
  fail "assets/$FIRST_ASSET differs from the image's"
[[ -f $t/releases/r1/index.html && -f $t/releases/r1/index.html.gz ]] ||
  fail "releases/r1 has no index.html and index.html.gz"
docker run --rm --entrypoint cat "$IMAGE" /web/index.html | cmp -s - "$t/releases/r1/index.html" ||
  fail "releases/r1/index.html differs from the image's"
[[ $(cd "$t/releases/r1" && find . -type f | LC_ALL=C sort) == "$RELEASE_FILES" ]] ||
  fail "releases/r1 doesn't hold exactly the image's files outside assets/"
[[ ! -e $t/releases/r1/assets && ! -e $t/releases/r1/.vite ]] || fail "releases/r1 holds assets/ or .vite/"
expect_current "$t" r1
expect_no_temp_files "$t"
pass

# ---------------------------------------------------------------------------------------
start 'a second run with the same id changes nothing'
before=$(snapshot "$t")
install_ok "$t" r1
expect_out "web: r1 is current; 0 new assets, $N kept, 0 pruned"
[[ $(snapshot "$t") == "$before" ]] || fail "the target changed: $(diff <(printf '%s\n' "$before") <(snapshot "$t") || true)"
expect_current "$t" r1
expect_no_temp_files "$t"
pass

# ---------------------------------------------------------------------------------------
start 'an asset already there is never overwritten'
t=$(new_target)
mkdir "$t/assets"
printf 'seeded, not the image bytes\n' >"$t/assets/$FIRST_ASSET"
install_ok "$t" r1
expect_out "web: r1 is current; $((N - 1)) new assets, 1 kept, 0 pruned"
[[ $(cat "$t/assets/$FIRST_ASSET") == 'seeded, not the image bytes' ]] ||
  fail "assets/$FIRST_ASSET was overwritten"
expect_shipped_assets "$t"
expect_current "$t" r1
expect_no_temp_files "$t"
pass

# ---------------------------------------------------------------------------------------
start "an older release's assets and release survive the next install"
t=$(new_target)
install_ok "$t" r1
printf 'old\n' >"$t/assets/old-a1b2c3.js"
printf 'old\n' >"$t/assets/old-a1b2c3.js.gz"
mkdir "$t/releases/old"
printf '<div id="root"></div>\n' >"$t/releases/old/index.html"
age 10 "$t/assets/old-a1b2c3.js" "$t/assets/old-a1b2c3.js.gz" "$t/releases/old" "$t/releases/r1"
install_ok "$t" r2
expect_out_matches "^web: r2 is current; 0 new assets, [0-9]+ kept, 0 pruned$"
[[ -f $t/assets/old-a1b2c3.js && -f $t/assets/old-a1b2c3.js.gz ]] || fail "the older release's assets are gone"
[[ -f $t/releases/old/index.html && -f $t/releases/r1/index.html ]] || fail "an older release is gone"
expect_shipped_assets "$t"
expect_current "$t" r2
expect_no_temp_files "$t"
pass

# ---------------------------------------------------------------------------------------
start 'assets over 30 days old are pruned, except the ones this release ships'
t=$(new_target)
install_ok "$t" r1
printf 'old\n' >"$t/assets/old-a1b2c3.js"
printf 'old\n' >"$t/assets/old-a1b2c3.js.gz"
age 40 "$t/assets"
install_ok "$t" r2
expect_out "web: r2 is current; 0 new assets, $N kept, 2 pruned"
[[ ! -e $t/assets/old-a1b2c3.js && ! -e $t/assets/old-a1b2c3.js.gz ]] || fail "an asset over 30 days old was kept"
expect_shipped_assets "$t"
old_left=$(find "$t/assets" -type f -mtime +30)
[[ -z $old_left ]] || fail "shipped assets were not touched, they would be pruned next time: $old_left"
expect_current "$t" r2
expect_no_temp_files "$t"
pass

# ---------------------------------------------------------------------------------------
start "releases over 30 days old are pruned, except the one current names"
t=$(new_target)
install_ok "$t" r1
install_ok "$t" r2
mkdir "$t/releases/old"
printf '<div id="root"></div>\n' >"$t/releases/old/index.html"
age 40 "$t/releases"
install_ok "$t" r2
expect_out_matches "^web: r2 is current; 0 new assets, $N kept, [0-9]+ pruned$"
[[ ! -e $t/releases/old && ! -e $t/releases/r1 ]] || fail "a release over 30 days old was kept"
[[ -f $t/releases/r2/index.html ]] || fail "the release current names was pruned"
expect_current "$t" r2
expect_shipped_assets "$t"
expect_no_temp_files "$t"
pass

# ---------------------------------------------------------------------------------------
start 'an id of 64 characters is accepted'
t=$(new_target)
long_id=a$(printf '%063d' 0)
install_ok "$t" "$long_id"
expect_out "web: $long_id is current; $N new assets, 0 kept, 0 pruned"
expect_current "$t" "$long_id"
pass

# ---------------------------------------------------------------------------------------
start 'a bad id exits 2 and changes nothing'
t=$(new_target)
install_ok "$t" r1
# Ten days back, so any file the bad run writes or touches shows up as newer than five days
age 10 "$t"
before=$(snapshot "$t")
too_long=a$(printf '%064d' 0)
for bad in '' '../x' '-rf' '.hidden' '_x' 'a/b' 'a b' 'r1;x' "$too_long"; do
  run_install "$t" "$bad"
  [[ $STATUS -eq 2 ]] || fail "id '$bad' exited $STATUS, want 2"
  [[ $(snapshot "$t") == "$before" ]] || fail "id '$bad' changed the target"
  touched=$(find "$t" -mtime -5)
  [[ -z $touched ]] || fail "id '$bad' touched: $touched"
done
run_install "$t"
[[ $STATUS -eq 2 ]] || fail "no id exited $STATUS, want 2"
[[ $(snapshot "$t") == "$before" ]] || fail "no id changed the target"
expect_current "$t" r1
pass

printf 'install.test.sh: all passed\n'
