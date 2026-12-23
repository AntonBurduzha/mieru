#!/usr/bin/env bash
# Writes the server's .env and its Grafana Cloud token file from NAME=value lines on stdin: the
# store's /server folder, as a deploy sends it. Prints names, never a value
set -euo pipefail
export LC_ALL=C

readonly TOKEN_NAME=GRAFANA_CLOUD_TOKEN
readonly TOKEN_FILE=secrets/grafana-cloud-token
# deploy.sh writes these lines itself: kept from the current .env, never taken from the stream
readonly DEPLOY_NAMES=' MIERU_TAG MIERU_ALLOY_CONFIG MIERU_CLICKHOUSE_CONFIG '
# Postgres keeps its first password, and the old backups need the passphrase they were made with
readonly FIXED_NAMES=' POSTGRES_PASSWORD BACKUP_PASSPHRASE '
readonly LINE_RE='^([A-Za-z_][A-Za-z0-9_]*)=(.*)$'
# systemd, Compose and bash read .env, each with its own quoting: these characters mean the same to all
readonly VALUE_RE='^[A-Za-z0-9._:/@+=,-]+$'
readonly TOKEN_RE='^[A-Za-z0-9+/=_-]+$'
EXAMPLE=$(dirname "$0")/server.env.example
readonly EXAMPLE

DIR=/srv/mieru
NAMES=()
# Space-separated name lists, each with a space at both ends
SEEN=' '
CURRENT=' '
KEPT_LINES=()
TMP=

refuse() { printf 'server-env: %s\n' "$*" >&2; exit 2; }
die() { printf 'server-env: %s\n' "$*" >&2; exit 1; }
usage() { printf 'usage: server-env.sh --names | server-env.sh [--dir <dir>] < NAME=value lines\n' >&2; exit 2; }

store_names() {
  [[ -f $EXAMPLE ]] || die "no $EXAMPLE"
  awk -F= -v deploy="$DEPLOY_NAMES" -v token="$TOKEN_NAME" '
    /^[A-Za-z_][A-Za-z0-9_]*=/ && index(deploy, " " $1 " ") == 0 && !seen[$1]++ { print $1 }
    END { if (!seen[token]) print token }' "$EXAMPLE"
}

is_store_name() {
  local name
  for name in "${NAMES[@]}"; do
    if [[ $name == "$1" ]]; then return 0; fi
  done
  return 1
}

# <value> <variable>: the value, one level of single quotes taken off, into the variable
unquote() {
  local raw=$1
  if [[ ${#raw} -ge 2 && $raw == \'*\' ]]; then raw=${raw:1:${#raw}-2}; fi
  printf -v "$2" '%s' "$raw"
}

# Each value goes into NEW_<NAME>; any bad line refuses the whole stream before anything is written
read_stream() {
  local line name value n=0
  while IFS= read -r line || [[ -n $line ]]; do
    n=$((n + 1))
    if [[ -z $line ]]; then continue; fi
    [[ $line =~ $LINE_RE ]] || refuse "line $n is not NAME=value"
    name=${BASH_REMATCH[1]}
    unquote "${BASH_REMATCH[2]}" value
    if [[ $DEPLOY_NAMES == *" $name "* ]]; then refuse "$name is deploy.sh's to write, not the store's"; fi
    is_store_name "$name" || refuse "$name is not a name of /server"
    if [[ $SEEN == *" $name "* ]]; then refuse "$name is given twice"; fi
    SEEN="$SEEN$name "
    [[ -n $value ]] || refuse "$name is empty"
    if [[ $name == "$TOKEN_NAME" ]]; then
      [[ $value =~ $TOKEN_RE ]] || refuse "$name has a character outside [A-Za-z0-9+/=_-]"
    else
      [[ $value =~ $VALUE_RE ]] || refuse "$name has a character outside [A-Za-z0-9._:/@+=,-]"
    fi
    printf -v "NEW_$name" '%s' "$value"
  done

  local missing=0
  for name in "${NAMES[@]}"; do
    if [[ $SEEN != *" $name "* ]]; then
      printf 'server-env: %s is missing\n' "$name" >&2
      missing=1
    fi
  done
  if [[ $missing -eq 1 ]]; then exit 2; fi
}

# The current .env's store values go into CUR_<NAME>, and deploy.sh's lines are kept as they are.
# Any other line is dropped
read_current() {
  local line name
  if [[ -f $DIR/.env ]]; then
    while IFS= read -r line || [[ -n $line ]]; do
      [[ $line =~ $LINE_RE ]] || continue
      name=${BASH_REMATCH[1]}
      if [[ $DEPLOY_NAMES == *" $name "* ]]; then
        KEPT_LINES+=("$line")
      elif [[ $name != "$TOKEN_NAME" ]] && is_store_name "$name"; then
        unquote "${BASH_REMATCH[2]}" "CUR_$name"
        CURRENT="$CURRENT$name "
      fi
    done <"$DIR/.env"
  fi
  if [[ -f $DIR/$TOKEN_FILE ]]; then
    IFS= read -r -d '' "CUR_$TOKEN_NAME" <"$DIR/$TOKEN_FILE" || true
    CURRENT="$CURRENT$TOKEN_NAME "
  fi
}

check_fixed() {
  local name cur new
  for name in $FIXED_NAMES; do
    if [[ $CURRENT != *" $name "* ]]; then continue; fi
    cur=CUR_$name
    new=NEW_$name
    [[ ${!cur} == "${!new}" ]] || refuse "$name differs from the current .env's, and it must never change"
  done
}

changed_names() {
  local name cur new changed=
  for name in "${NAMES[@]}"; do
    cur=CUR_$name
    new=NEW_$name
    if [[ $CURRENT != *" $name "* || ${!cur} != "${!new}" ]]; then changed="$changed $name"; fi
  done
  printf '%s' "${changed# }"
}

# The token file is rewritten in place: alloy's bind mount follows the inode, not the name
write_files() {
  local name value lines=0 changed
  changed=$(changed_names)
  [[ -d $DIR/.git ]] || die "$DIR is not a checkout"
  umask 077
  trap 'rm -f "$TMP"' EXIT
  # Inside .git, so it never shows in git status, and on the same file system, so mv is one step
  TMP=$(mktemp "$DIR/.git/mieru-env.XXXXXX")
  {
    for value in ${KEPT_LINES[@]+"${KEPT_LINES[@]}"}; do printf '%s\n' "$value"; done
    for name in "${NAMES[@]}"; do
      if [[ $name == "$TOKEN_NAME" ]]; then continue; fi
      value=NEW_$name
      printf '%s=%s\n' "$name" "${!value}"
    done
  } >"$TMP"
  lines=$((${#KEPT_LINES[@]} + ${#NAMES[@]} - 1))

  mkdir -p "$DIR/secrets"
  if [[ " $changed " == *" $TOKEN_NAME "* ]]; then
    value=NEW_$TOKEN_NAME
    printf '%s' "${!value}" >"$DIR/$TOKEN_FILE"
  fi
  chmod 600 "$DIR/$TOKEN_FILE"
  mv -f "$TMP" "$DIR/.env"
  printf 'server-env: .env written: %d names; changed: %s\n' "$lines" "${changed:-none}"
}

main() {
  local name
  if [[ $# -eq 1 && $1 == --names ]]; then
    store_names
    return
  fi
  if [[ $# -eq 2 && $1 == --dir ]]; then
    DIR=$2
  elif [[ $# -ne 0 ]]; then
    usage
  fi
  [[ -d $DIR ]] || die "no folder $DIR"
  while IFS= read -r name; do NAMES+=("$name"); done < <(store_names)
  [[ ${#NAMES[@]} -gt 1 ]] || die "$EXAMPLE lists no name"

  read_stream
  read_current
  check_fixed
  write_files
}

main "$@"
