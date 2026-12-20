#!/usr/bin/env bash
# Each check runs ops/server-env.sh on a folder of its own under one temporary folder. The dummy
# values are new on each run, and the last check looks for every one of them in every output.
# Works with the bash 3.2 of macOS and with GNU or BSD ls, cksum and comm
set -euo pipefail

cd "$(dirname "$0")/.."

readonly SCRIPT=ops/server-env.sh
readonly TOKEN_NAME=GRAFANA_CLOUD_TOKEN
readonly TOKEN_FILE=secrets/grafana-cloud-token
readonly RUN_ID=$RANDOM$RANDOM
readonly WRITTEN_RE='^server-env: \.env written: ([0-9]+) names; changed: (.+)$'

WORK=$(mktemp -d)
trap 'rm -rf "$WORK"' EXIT
mkdir "$WORK/out"
# Every dummy value, one per line: the fixed strings the last check looks for
: >"$WORK/secrets"
: >"$WORK/runs"

# The store's names as the spec defines them, so a name added to server.env.example needs no
# change here: its names but the lines deploy.sh sets, plus the token
NAMES=$(awk -F= '
  /^[A-Za-z_][A-Za-z0-9_]*=/ && $1 != "MIERU_TAG" && $1 != "MIERU_ALLOY_CONFIG" && $1 != "MIERU_CLICKHOUSE_CONFIG" { print $1 }
  END { print "GRAFANA_CLOUD_TOKEN" }' ops/server.env.example | LC_ALL=C sort -u)
readonly NAMES
CORE_NAMES=(MIERU_DOMAIN POSTGRES_PASSWORD CLICKHOUSE_PASSWORD CLICKHOUSE_READER_PASSWORD ACME_EMAIL
  R2_ENDPOINT R2_BUCKET R2_ACCESS_KEY_ID R2_SECRET_ACCESS_KEY BACKUP_PASSPHRASE GRAFANA_OTLP_ENDPOINT
  GRAFANA_OTLP_INSTANCE_ID GRAFANA_CLOUD_TOKEN)
DEPLOY_LINES=$(printf 'MIERU_TAG=%032x%08x\nMIERU_ALLOY_CONFIG=%032x%08x\nMIERU_CLICKHOUSE_CONFIG=%032x%08x' \
  "$RUN_ID" 1 "$RUN_ID" 2 "$RUN_ID" 3)
readonly DEPLOY_LINES

CHECK=
CASE=
SERVER=
LAST_OUT=
LAST_LINE=
STATUS=0

die() { printf 'server-env.test.sh: could not run: %s\n' "$*" >&2; exit 2; }
start() { CHECK=$1; }
pass() { printf 'ok - criterion 1: %s\n' "$CHECK"; }
fail() {
  printf 'not ok - criterion 1: %s\n    %s\n' "$CHECK" "$*"
  : >"$WORK/reported"
  exit 1
}

# Each dummy value replaced, so a failure's output never shows one
redact() {
  awk 'FILENAME == ARGV[1] { if (length($0)) s[++n] = $0; next }
       { for (i = 1; i <= n; i++) while ((p = index($0, s[i])) > 0) $0 = substr($0, 1, p - 1) "<value>" substr($0, p + length(s[i])); print }' \
    "$WORK/secrets" -
}

fail_run() {
  printf 'not ok - criterion 1: %s\n    %s\n    its output, last 10 lines:\n' "$CHECK" "$*"
  tail -n 10 "$LAST_OUT" | redact | sed 's/^/      /'
  : >"$WORK/reported"
  exit 1
}

# Sets STATUS, LAST_OUT (stdout and stderr) and LAST_LINE
run_write() {
  LAST_OUT=$(mktemp "$WORK/out/write.XXXXXX")
  STATUS=0
  "$SCRIPT" --dir "$SERVER" <"$1" >"$LAST_OUT" 2>&1 || STATUS=$?
  LAST_LINE=$(tail -n 1 "$LAST_OUT")
  printf '%s\n' "$STATUS" >>"$WORK/runs"
}

new_case() {
  CASE=$(mktemp -d "$WORK/case.XXXXXX")
  mkdir "$CASE/maps"
}

secret() {
  printf '%s\n' "$1" >>"$WORK/secrets"
  printf '%s' "$1"
}

# Every value is in the charset the spec allows, and some use its rarer characters
dummy() {
  local generation=$1 name=$2 value
  case $name in
    MIERU_DOMAIN) value=t32-$generation-$RUN_ID.example ;;
    ACME_EMAIL) value=ops+$generation-$RUN_ID@t32.example ;;
    R2_ENDPOINT) value=https://$generation$RUN_ID.r2.cloudflarestorage.com ;;
    GRAFANA_OTLP_ENDPOINT) value=https://otlp-$generation-$RUN_ID.grafana.net/otlp ;;
    R2_SECRET_ACCESS_KEY) value=sk=$generation,$RUN_ID:x ;;
    GRAFANA_CLOUD_TOKEN) value=glc_$generation+$RUN_ID/tok== ;;
    *) value=$generation-$RUN_ID-$(printf '%s' "$name" | tr 'A-Z_' 'a-z-') ;;
  esac
  secret "$value"
}

# A map is a folder of files, one per name, each holding its value
map_fill() {
  local name
  mkdir "$CASE/maps/$1"
  while IFS= read -r name; do
    dummy "$2" "$name" >"$CASE/maps/$1/$name"
  done <<<"$NAMES"
}
map_copy() { cp -R "$CASE/maps/$1" "$CASE/maps/$2"; }
map_get() { cat "$CASE/maps/$1/$2"; }
map_names() {
  local file
  for file in "$CASE/maps/$1"/*; do
    if [[ -f $file ]]; then printf '%s\n' "${file##*/}"; fi
  done | LC_ALL=C sort
}

# NAME=value lines, or NAME='value' ones, the last without its newline, as CI's action writes them
stream_of() {
  local name sep=
  while IFS= read -r name; do
    if [[ ${2-} == quote ]]; then
      printf "%s%s='%s'" "$sep" "$name" "$(map_get "$1" "$name")"
    else
      printf '%s%s=%s' "$sep" "$name" "$(map_get "$1" "$name")"
    fi
    sep=$'\n'
  done < <(map_names "$1")
}

# Into $CASE/stream: the map new's stream without <name>'s line ('-' for none), then each raw line
variant() {
  local drop=$1 body
  shift
  body=$(stream_of new | awk -v d="$drop=" 'index($0, d) != 1'; if [[ $# -gt 0 ]]; then printf '%s\n' "$@"; fi)
  printf '%s' "$body" >"$CASE/stream"
}

# A checkout as the server has it: .env (600) with <map>'s values but the token, deploy.sh's lines
# and a line the store doesn't hold, and the token file (600) with <map>'s token
new_server() {
  local name
  SERVER=$CASE/srv
  mkdir -p "$SERVER/.git" "$SERVER/secrets"
  chmod 700 "$SERVER/secrets"
  (
    umask 077
    {
      printf '%s\n' "${DEPLOY_LINES%%$'\n'*}"
      while IFS= read -r name; do
        if [[ $name != "$TOKEN_NAME" ]]; then printf '%s=%s\n' "$name" "$(map_get "$1" "$name")"; fi
      done <<<"$NAMES"
      printf 'LEGACY_NAME=legacy\n%s\n' "${DEPLOY_LINES#*$'\n'}"
    } >"$SERVER/.env"
    map_get "$1" "$TOKEN_NAME" >"$SERVER/$TOKEN_FILE"
  )
}

# As bootstrap.sh leaves a new server: no .env, an empty token file
fresh_server() {
  SERVER=$CASE/srv
  mkdir -p "$SERVER/.git" "$SERVER/secrets"
  chmod 700 "$SERVER/secrets"
  (umask 077 && : >"$SERVER/$TOKEN_FILE")
}

# old is the server's current values; new the store's, which change all but MIERU_DOMAIN and the
# two values that must never change
setup_standard() {
  local name
  new_case
  map_fill old old
  map_copy old new
  while IFS= read -r name; do
    case $name in
      MIERU_DOMAIN | POSTGRES_PASSWORD | BACKUP_PASSPHRASE) ;;
      *) dummy new "$name" >"$CASE/maps/new/$name" ;;
    esac
  done <<<"$NAMES"
  new_server old
}

# The inode, then the mode: GNU and BSD stat take different flags, ls the same ones
# shellcheck disable=SC2012
inode_mode() { ls -lnid "$1" | awk '{ print $1, substr($2, 1, 10) }'; }
mode_of() { inode_mode "$1" | awk '{ print $2 }'; }
inode_of() { inode_mode "$1" | awk '{ print $1 }'; }

# Paths, inodes, modes and checksums: no value
snapshot() {
  (
    cd "$1"
    find . -print | LC_ALL=C sort | while IFS= read -r path; do
      if [[ -f $path ]]; then
        printf '%s %s %s\n' "$path" "$(inode_mode "$path")" "$(cksum <"$path")"
      else
        printf '%s %s\n' "$path" "$(mode_of "$path")"
      fi
    done
  )
}

# NAME=value lines, sorted, with one level of single quotes taken off; blank lines and comments out
normalize_env() {
  awk -v q="'" '
    /^[[:space:]]*(#|$)/ { next }
    { i = index($0, "="); v = substr($0, i + 1)
      if (length(v) >= 2 && substr(v, 1, 1) == q && substr(v, length(v), 1) == q) v = substr(v, 2, length(v) - 2)
      print substr($0, 1, i - 1) "=" v }' "$1" | LC_ALL=C sort
}

# The .env a write of <map> gives: its values but the token, and the deploy lines given
expected_env() {
  local name
  {
    while IFS= read -r name; do
      if [[ $name != "$TOKEN_NAME" ]]; then printf '%s=%s\n' "$name" "$(map_get "$1" "$name")"; fi
    done < <(map_names "$1")
    if [[ -n ${2-} ]]; then printf '%s\n' "$2"; fi
  } | LC_ALL=C sort
}

count_lines() { printf '%s\n' "$1" | awk 'NF' | wc -l | tr -d ' '; }

# The names of <new> whose value differs from <old>'s; all of them with no <old>
changed_between() {
  local name
  while IFS= read -r name; do
    if [[ -z $1 ]]; then
      printf '%s\n' "$name"
    elif [[ $(map_get "$1" "$name") != "$(map_get "$2" "$name")" ]]; then
      printf '%s\n' "$name"
    fi
  done < <(map_names "$2")
}

expect_env() {
  local got names
  [[ -f $SERVER/.env ]] || fail "no .env in the folder"
  got=$(normalize_env "$SERVER/.env")
  if [[ $got != "$1" ]]; then
    names=$(LC_ALL=C comm -3 <(printf '%s\n' "$1") <(printf '%s\n' "$got") | sed 's/^[[:space:]]*//' |
      cut -d= -f1 | LC_ALL=C sort -u | tr '\n' ' ')
    fail ".env's lines differ from the expected ones for: $names(values not shown)"
  fi
  [[ $(mode_of "$SERVER/.env") == -rw------- ]] || fail ".env's mode is $(mode_of "$SERVER/.env"), want -rw-------"
}

expect_token() {
  local value=$1 inode=$2 file=$SERVER/$TOKEN_FILE
  printf '%s' "$value" >"$CASE/want-token"
  cmp -s "$CASE/want-token" "$file" ||
    fail "$TOKEN_FILE doesn't hold exactly the stream's token: $(wc -c <"$file" | tr -d ' ') bytes, want ${#value}; a newline counts"
  [[ $(mode_of "$file") == -rw------- ]] || fail "$TOKEN_FILE's mode is $(mode_of "$file"), want -rw-------"
  [[ $(inode_of "$file") == "$inode" ]] ||
    fail "$TOKEN_FILE is a new file (inode $(inode_of "$file"), was $inode): alloy's bind mount would keep the old one"
}

expect_only_files() {
  local files
  files=$(cd "$SERVER" && find . -type f | LC_ALL=C sort | tr '\n' ' ')
  [[ $files == "./.env ./$TOKEN_FILE " ]] ||
    fail "the folder holds the files '$files', want .env and $TOKEN_FILE only: any other file would hold values"
}

# <n>, then the changed names one per line, or none
expect_written() {
  local got_n got_changed
  [[ $STATUS -eq 0 ]] || fail_run "exited $STATUS, want 0"
  [[ $LAST_LINE =~ $WRITTEN_RE ]] ||
    fail_run "last line '$(printf '%s' "$LAST_LINE" | redact)', want 'server-env: .env written: <n> names; changed: <names|none>'"
  got_n=${BASH_REMATCH[1]}
  got_changed=${BASH_REMATCH[2]}
  [[ $got_n -eq $1 ]] || fail "the last line says $got_n names, want $1: the names the written .env holds"
  if [[ $2 == none ]]; then
    [[ $got_changed == none ]] || fail "the last line says changed: $(printf '%s' "$got_changed" | redact), want none"
  else
    got_changed=$(printf '%s\n' "$got_changed" | awk '{ gsub(/,/, " "); for (i = 1; i <= NF; i++) print $i }' |
      LC_ALL=C sort)
    [[ $got_changed == "$2" ]] ||
      fail "the last line says changed: '$(printf '%s' "$got_changed" | tr '\n' ' ' | redact)', want '$(printf '%s' "$2" | tr '\n' ' ')'"
  fi
}

# <name regex>, or '' when the message may name anything, and what the stream holds
expect_refused() {
  local name_re=$1 what=$2 before after
  before=$(snapshot "$SERVER")
  run_write "$CASE/stream"
  [[ $STATUS -eq 2 ]] || fail_run "a stream $what exited $STATUS, want 2"
  if [[ -n $name_re ]]; then
    grep -qE "^server-env: ($name_re)([^A-Za-z0-9_]|\$)" "$LAST_OUT" ||
      fail_run "a stream $what printed no line 'server-env: <the name> ...'"
  else
    grep -q '^server-env: ' "$LAST_OUT" || fail_run "a stream $what printed no line 'server-env: ...'"
  fi
  after=$(snapshot "$SERVER")
  [[ $after == "$before" ]] ||
    fail "a stream $what changed the folder: $(diff <(printf '%s\n' "$before") <(printf '%s\n' "$after") | tr '\n' ' ' || true)"
}

test_names_lists_the_store_names() {
  local out err name
  start "--names prints server.env.example's names but deploy.sh's three, plus $TOKEN_NAME, once each"
  for name in "${CORE_NAMES[@]}"; do
    grep -qxF "$name" <<<"$NAMES" || fail "server.env.example no longer lists $name"
  done
  out=$(mktemp "$WORK/out/names.XXXXXX")
  err=$(mktemp "$WORK/out/names-err.XXXXXX")
  STATUS=0
  "$SCRIPT" --names <"/dev/null" >"$out" 2>"$err" || STATUS=$?
  printf '%s\n' "$STATUS" >>"$WORK/runs"
  [[ $STATUS -eq 0 ]] || fail "exited $STATUS, want 0; stderr: $(head -n 3 "$err" | tr '\n' ' ')"
  [[ $(LC_ALL=C sort "$out") == "$NAMES" ]] ||
    fail "printed '$(tr '\n' ' ' <"$out")', want '$(printf '%s' "$NAMES" | tr '\n' ' ')' in any order"
  pass
}

test_full_stream_writes_env_and_keeps_deploy_lines() {
  start "a full stream, its last line with no newline, writes .env (600): its names but the token, deploy.sh's lines kept, nothing else"
  setup_standard
  stream_of new >"$CASE/stream"
  run_write "$CASE/stream"
  [[ $STATUS -eq 0 ]] || fail_run "exited $STATUS, want 0"
  expect_env "$(expected_env new "$DEPLOY_LINES")"
  expect_only_files
  pass
}

test_full_stream_writes_token_in_place() {
  local inode token
  start "it writes the token into $TOKEN_FILE in place (same inode, 600, no newline) and never into .env"
  setup_standard
  inode=$(inode_of "$SERVER/$TOKEN_FILE")
  token=$(map_get new "$TOKEN_NAME")
  stream_of new >"$CASE/stream"
  run_write "$CASE/stream"
  [[ $STATUS -eq 0 ]] || fail_run "exited $STATUS, want 0"
  expect_token "$token" "$inode"
  if grep -q "^$TOKEN_NAME=" "$SERVER/.env"; then fail ".env has a $TOKEN_NAME line"; fi
  if grep -qF -- "$token" "$SERVER/.env"; then fail ".env holds the token"; fi
  pass
}

test_last_line_counts_names_and_lists_changes() {
  start "the last line counts the written .env's names and lists exactly the names whose value changed, the token's too"
  setup_standard
  stream_of new >"$CASE/stream"
  run_write "$CASE/stream"
  expect_written "$(count_lines "$(expected_env new "$DEPLOY_LINES")")" "$(changed_between old new)"
  pass
}

test_quoted_values_are_read_without_quotes() {
  local inode
  start "NAME='value' lines give the same .env values and token as bare ones"
  setup_standard
  inode=$(inode_of "$SERVER/$TOKEN_FILE")
  stream_of new quote >"$CASE/stream"
  run_write "$CASE/stream"
  [[ $STATUS -eq 0 ]] || fail_run "exited $STATUS, want 0"
  expect_env "$(expected_env new "$DEPLOY_LINES")"
  expect_token "$(map_get new "$TOKEN_NAME")" "$inode"
  pass
}

test_same_stream_again_changes_nothing() {
  local inode before want
  start "the same stream a second time says changed: none and leaves .env's lines and the token as they were"
  setup_standard
  want=$(expected_env new "$DEPLOY_LINES")
  { stream_of new && printf '\n'; } >"$CASE/stream"
  run_write "$CASE/stream"
  [[ $STATUS -eq 0 ]] || fail_run "the first write exited $STATUS, want 0"
  inode=$(inode_of "$SERVER/$TOKEN_FILE")
  before=$(normalize_env "$SERVER/.env")
  run_write "$CASE/stream"
  expect_written "$(count_lines "$want")" none
  [[ $(normalize_env "$SERVER/.env") == "$before" ]] || fail "the second write changed .env's lines"
  expect_token "$(map_get new "$TOKEN_NAME")" "$inode"
  pass
}

test_token_alone_changed() {
  local inode want
  start "a stream whose only new value is the token says changed: $TOKEN_NAME and keeps .env's values"
  setup_standard
  inode=$(inode_of "$SERVER/$TOKEN_FILE")
  want=$(expected_env new "$DEPLOY_LINES")
  stream_of new >"$CASE/stream"
  run_write "$CASE/stream"
  [[ $STATUS -eq 0 ]] || fail_run "the first write exited $STATUS, want 0"
  map_copy new newer
  dummy newer "$TOKEN_NAME" >"$CASE/maps/newer/$TOKEN_NAME"
  stream_of newer >"$CASE/stream"
  run_write "$CASE/stream"
  expect_written "$(count_lines "$want")" "$TOKEN_NAME"
  expect_env "$want"
  expect_token "$(map_get newer "$TOKEN_NAME")" "$inode"
  pass
}

test_fresh_server_gets_env_and_token() {
  local inode want
  start "on a new server (no .env, bootstrap.sh's empty token file) it writes both, every name changed"
  new_case
  map_fill new new
  fresh_server
  inode=$(inode_of "$SERVER/$TOKEN_FILE")
  want=$(expected_env new)
  stream_of new >"$CASE/stream"
  run_write "$CASE/stream"
  expect_written "$(count_lines "$want")" "$(changed_between '' new)"
  expect_env "$want"
  expect_token "$(map_get new "$TOKEN_NAME")" "$inode"
  expect_only_files
  pass
}

test_missing_name_is_refused() {
  local name
  start "a stream missing a name exits 2 naming it, and leaves .env and the token file as they were"
  setup_standard
  for name in ACME_EMAIL POSTGRES_PASSWORD "$TOKEN_NAME"; do
    variant "$name"
    expect_refused "$name" "without $name"
  done
  pass
}

test_unknown_name_is_refused() {
  local line
  start "a name --names doesn't list, deploy.sh's included, exits 2 naming it and writes nothing"
  setup_standard
  for line in "EXTRA_NAME=$(secret "xv-$RUN_ID-1")" "MIERU_TAG=$(printf '%040d' 7)" \
    "MIERU_ALLOY_CONFIG=$(printf '%040d' 8)" "mieru_domain=$(secret "xv-$RUN_ID-2.example")"; do
    variant - "$line"
    expect_refused "${line%%=*}" "with ${line%%=*}"
  done
  pass
}

test_repeated_name_is_refused() {
  start "a name given twice, with the same value or another, exits 2 naming it and writes nothing"
  setup_standard
  variant - "MIERU_DOMAIN=$(map_get new MIERU_DOMAIN)"
  expect_refused MIERU_DOMAIN "with MIERU_DOMAIN twice"
  variant R2_BUCKET "R2_BUCKET=$(secret "rv-$RUN_ID-1")" "R2_BUCKET=$(secret "rv-$RUN_ID-2")"
  expect_refused R2_BUCKET "with R2_BUCKET twice"
  pass
}

test_empty_value_is_refused() {
  local line
  start "an empty value, bare or quoted, the token's too, exits 2 naming it and writes nothing"
  setup_standard
  for line in "R2_BUCKET=" "R2_BUCKET=''" "$TOKEN_NAME=" "$TOKEN_NAME=''"; do
    variant "${line%%=*}" "$line"
    expect_refused "${line%%=*}" "with $line"
  done
  pass
}

test_unsafe_value_is_refused() {
  local line i=0
  start "a value outside [A-Za-z0-9._:/@+=,-] exits 2 naming it, runs nothing and writes nothing"
  setup_standard
  for line in "MIERU_DOMAIN=@ x" "MIERU_DOMAIN='@ x'" "MIERU_DOMAIN='@" "MIERU_DOMAIN=@'x'" \
    "MIERU_DOMAIN=\"@\"" "ACME_EMAIL=@\$(touch $CASE/pwned)" "ACME_EMAIL=@\`touch $CASE/pwned\`" \
    "R2_BUCKET=@#x" "R2_BUCKET=@;x" "R2_BUCKET=@ " "R2_BUCKET=@$(printf '\t')x" "CLICKHOUSE_PASSWORD=@\\x" \
    "CLICKHOUSE_PASSWORD=@\$x" "CLICKHOUSE_PASSWORD=@*" "GRAFANA_OTLP_INSTANCE_ID=@|x" \
    "GRAFANA_OTLP_INSTANCE_ID=@<x"; do
    i=$((i + 1))
    line=${line/@/$(secret "uv-$RUN_ID-$i-")}
    variant "${line%%=*}" "$line"
    expect_refused "${line%%=*}" "with an unsafe ${line%%=*} (case $i)"
    [[ ! -e $CASE/pwned ]] || fail "a value ran as a command (case $i)"
  done
  pass
}

test_unsafe_token_is_refused() {
  local line i=0
  start "a token outside [A-Za-z0-9+/=_-] exits 2 naming $TOKEN_NAME and writes nothing"
  setup_standard
  for line in "$TOKEN_NAME=@.x" "$TOKEN_NAME=@:x" "$TOKEN_NAME=@@x" "$TOKEN_NAME=@,x" "$TOKEN_NAME=@ x"; do
    i=$((i + 1))
    line=${line/=@/=$(secret "ut-$RUN_ID-$i-")}
    variant "$TOKEN_NAME" "$line"
    expect_refused "$TOKEN_NAME" "with an unsafe token (case $i)"
  done
  pass
}

test_line_without_name_is_refused() {
  start "a line with no NAME= exits 2 and writes nothing"
  setup_standard
  variant - "=$(secret "nv-$RUN_ID-1")"
  expect_refused '' "with a line '=<value>'"
  variant - "$(secret "nv-$RUN_ID-2")-no-equals-sign"
  expect_refused '' "with a line without '='"
  pass
}

test_empty_stream_is_refused() {
  start "an empty stream exits 2 naming a missing name and writes nothing"
  setup_standard
  : >"$CASE/stream"
  expect_refused "$(printf '%s' "$NAMES" | tr '\n' '|')" "that is empty"
  pass
}

test_changed_postgres_password_is_refused() {
  start "a POSTGRES_PASSWORD unlike the current .env's exits 2 naming it and writes nothing"
  setup_standard
  variant POSTGRES_PASSWORD "POSTGRES_PASSWORD=$(dummy newer POSTGRES_PASSWORD)"
  expect_refused POSTGRES_PASSWORD "with a new POSTGRES_PASSWORD"
  pass
}

test_changed_backup_passphrase_is_refused() {
  start "a BACKUP_PASSPHRASE unlike the current .env's exits 2 naming it and writes nothing"
  setup_standard
  variant BACKUP_PASSPHRASE "BACKUP_PASSPHRASE=$(dummy newer BACKUP_PASSPHRASE)"
  expect_refused BACKUP_PASSPHRASE "with a new BACKUP_PASSPHRASE"
  pass
}

test_no_dummy_value_in_any_output() {
  local leaks
  start "no dummy value, written or refused, is in any output of server-env.sh"
  if ! grep -qx 0 "$WORK/runs" || ! grep -qx 2 "$WORK/runs"; then
    fail "no run exited 0, or none exited 2: with nothing written or refused, the search proves nothing"
  fi
  awk 'NF' "$WORK/secrets" >"$WORK/patterns"
  leaks=$(grep -rlF -f "$WORK/patterns" "$WORK/out" || true)
  [[ -z $leaks ]] || fail "a dummy value is in the output of $(count_lines "$leaks") runs"
  pass
}

main() {
  local check status failed=0 total=0
  [[ $# -eq 0 ]] || { printf 'usage: ops/server-env.test.sh\n' >&2; exit 2; }
  [[ -f ops/server.env.example ]] || die "no ops/server.env.example"
  for check in test_names_lists_the_store_names test_full_stream_writes_env_and_keeps_deploy_lines \
    test_full_stream_writes_token_in_place test_last_line_counts_names_and_lists_changes \
    test_quoted_values_are_read_without_quotes test_same_stream_again_changes_nothing test_token_alone_changed \
    test_fresh_server_gets_env_and_token test_missing_name_is_refused test_unknown_name_is_refused \
    test_repeated_name_is_refused test_empty_value_is_refused test_unsafe_value_is_refused \
    test_unsafe_token_is_refused test_line_without_name_is_refused test_empty_stream_is_refused \
    test_changed_postgres_password_is_refused test_changed_backup_passphrase_is_refused \
    test_no_dummy_value_in_any_output; do
    total=$((total + 1))
    rm -f "$WORK/reported"
    # Each check in a subshell of its own: a failure ends that check only
    set +e
    (
      set -e
      "$check"
    )
    status=$?
    set -e
    if [[ $status -ne 0 ]]; then
      failed=$((failed + 1))
      [[ -e $WORK/reported ]] || printf 'not ok - %s: stopped by a failing command, status %d\n' "$check" "$status"
    fi
  done
  if [[ $failed -gt 0 ]]; then
    printf 'server-env.test.sh: %d of %d checks failed\n' "$failed" "$total"
    exit 1
  fi
  printf 'server-env.test.sh: all %d checks passed\n' "$total"
}

main "$@"
