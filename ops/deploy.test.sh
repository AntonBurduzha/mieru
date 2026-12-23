#!/usr/bin/env bash
# Runs ops/deploy.sh as the server does: a bare origin with two commits of this tree, a checkout of
# it at the first as MIERU_APP_DIR, then the deploy of the second, forced (SSH_ORIGINAL_COMMAND
# set, as sshd runs the CI key's command) or by hand. Fakes of docker, sudo and sleep come first on
# PATH and record every call in order, docker's with what .env held at that moment. Each check runs
# on a checkout of its own, with MIERU_SYSTEMD_DIR as its /etc/systemd/system (by default a copy of
# ops/backup/systemd: nothing to install); the dummy values are new on each run, and each check
# looks for them in every output. Linux only (flock, GNU timeout), and the repository may be
# mounted read-only:
#   docker run --rm -v "$PWD:/repo:ro" -w /repo buildpack-deps:noble-scm ops/deploy.test.sh
set -euo pipefail

cd "$(dirname "$0")/.."
# shellcheck source=ops/testlib.sh
. ops/testlib.sh

readonly TL_NAME=deploy.test.sh TL_TAIL=15
readonly APP_IMAGE=ghcr.io/antonburduzha/mieru-app
readonly TOKEN_NAME=GRAFANA_CLOUD_TOKEN
readonly TOKEN_FILE=secrets/grafana-cloud-token
readonly FIXED_NAMES=' POSTGRES_PASSWORD BACKUP_PASSPHRASE '
readonly DEPLOY_LINES_RE='^(MIERU_TAG|MIERU_ALLOY_CONFIG|MIERU_CLICKHOUSE_CONFIG)='
readonly RUN_ID=$RANDOM$RANDOM
# In every dummy value, so one search finds any of them
readonly MARK=t32dt$RUN_ID
# What the commits hold: what a deploy reads from its checkout. No apps/web/Dockerfile, so the
# deploys skip the web app
readonly TREE=(.gitignore compose.prod.yaml ops/deploy.sh ops/server-env.sh ops/server.env.example
  ops/backup ops/alloy ops/caddy ops/clickhouse)

NAMES=$(tl_store_names)
readonly NAMES

WORK=
SHA_A=
SHA_B=
CASE=
APP=
LAST_OUT=
STATUS=0

# Each dummy value replaced, so a failure's output never shows one
redact() { sed -E "s/[^[:space:]\"']*${MARK}[^[:space:]\"']*/<value>/g"; }

tl_fail_run_extra() {
  printf '    the last calls the fakes saw:\n'
  tail -n 5 "$CASE/calls" | redact | cut -c 1-160 | sed 's/^/      /'
}

preflight() {
  local tool path
  [[ $(uname -s) == Linux ]] ||
    die "deploy.sh needs Linux's flock and GNU timeout: docker run --rm -v \"\$PWD:/repo:ro\" -w /repo buildpack-deps:noble-scm ops/deploy.test.sh"
  for tool in git flock timeout awk sed grep cksum; do
    command -v "$tool" >/dev/null || die "no $tool"
  done
  for path in "${TREE[@]}"; do
    [[ -e $path ]] || die "no $path"
  done
}

# Nothing from the caller's environment reaches a deploy: no value, no stage, no forced command
clean_environment() {
  local name
  while IFS= read -r name; do unset "$name"; done <<<"$NAMES"
  unset SSH_ORIGINAL_COMMAND MIERU_DEPLOY_STAGE MIERU_APP_DIR MIERU_SYSTEMD_DIR MIERU_TAG BASH_ENV ENV CDPATH
  export HOME=$WORK/home GIT_CONFIG_NOSYSTEM=1
  export GIT_AUTHOR_NAME=deploy-test GIT_AUTHOR_EMAIL=deploy-test@example.invalid
  export GIT_COMMITTER_NAME=deploy-test GIT_COMMITTER_EMAIL=deploy-test@example.invalid
}

write_fakes() {
  cat >"$WORK/bin/docker" <<'EOF'
#!/usr/bin/env bash
# The fake docker. Each call adds a line to $FAKE_LOG: its kind (compose:<subcommand> for compose),
# env=<what the working folder's .env holds: none, stream, old or other>, '::', then its argv.
# Without a .env, compose fails as the real one does on compose.prod.yaml's required variables.
# Every container runs unless $FAKE_STATE/absent/<service> exists; config --hash and inspect print
# $FAKE_STATE/config-hash/<service> and $FAKE_STATE/container-hash/<service>, both
# hash-<service> by default. Each compose call also adds a record to $FAKE_STATE/compose.log:
# '<its line in $FAKE_LOG> <kind> flags=<its flags> svcs=<its services> ch=<.env's
# MIERU_CLICKHOUSE_CONFIG> alloy=<.env's MIERU_ALLOY_CONFIG>', lists comma-separated, - for no
# line. Anything else succeeds and prints nothing. It never reads stdin
set -uo pipefail
set -f

readonly SERVICES='caddy ingest-1 ingest-2 api writer worker postgres redis clickhouse alloy'
readonly APP_IMAGE=ghcr.io/antonburduzha/mieru-app

# True when the file holds every line of the list, a non-empty file
covers() { [[ -n $2 && -s $2 ]] && ! grep -vxF -f "$1" "$2" >/dev/null; }

env_state() {
  if [[ ! -f .env ]]; then
    printf none
  elif covers .env "${FAKE_STREAM_LINES-}"; then
    printf stream
  elif covers .env "${FAKE_OLD_LINES-}"; then
    printf old
  else
    printf other
  fi
}

# The words of an argument list that are neither a flag nor a flag's value: services, containers
words() {
  while [[ $# -gt 0 ]]; do
    case $1 in
      --format | --filter | --status | --wait-timeout | --timeout | -t | --scale | --pull | --hash | --type | \
        -e | --env | -u | --user | -w | --workdir | --entrypoint | --name | -l | --label | -p | --publish | \
        -v | --volume | --index | -f | --file)
        shift ;;
      -*) ;;
      *) printf '%s\n' "$1" ;;
    esac
    if [[ $# -gt 0 ]]; then shift; fi
  done
}

tag() {
  if [[ -n ${MIERU_TAG-} ]]; then printf '%s' "$MIERU_TAG"; else sed -n 's/^MIERU_TAG=//p' .env | tail -n 1; fi
}
running() { [[ ! -e $FAKE_STATE/absent/$1 ]]; }
hash_of() { if [[ -f $FAKE_STATE/$1/$2 ]]; then cat "$FAKE_STATE/$1/$2"; else printf 'hash-%s\n' "$2"; fi; }
env_value() { sed -E -n "s/^$1=['\"]?([^'\"]*)['\"]?\$/\\1/p" .env 2>/dev/null | tail -n 1; }

# <arguments after the subcommand>: the record of this compose call in $FAKE_STATE/compose.log
record_compose() {
  local flags='' svcs arg ch alloy
  for arg in "$@"; do
    if [[ $arg == -* ]]; then flags=$flags${flags:+,}${arg%%=*}; fi
  done
  svcs=$(words "$@" | paste -sd , -)
  ch=$(env_value MIERU_CLICKHOUSE_CONFIG)
  alloy=$(env_value MIERU_ALLOY_CONFIG)
  printf '%s %s flags=%s svcs=%s ch=%s alloy=%s\n' "$(wc -l <"$FAKE_LOG")" "$kind" "$flags" "$svcs" \
    "${ch:--}" "${alloy:--}" >>"$FAKE_STATE/compose.log"
}

all=("$@")
kind=${1-}
if [[ $# -gt 0 ]]; then shift; fi
if [[ $kind == compose ]]; then
  while [[ $# -gt 0 ]]; do
    case $1 in
      -f | --file | -p | --project-name | --env-file | --profile | --project-directory | --ansi | --progress | --parallel)
        if [[ $# -ge 2 ]]; then shift 2; else shift; fi ;;
      -*) shift ;;
      *) break ;;
    esac
  done
  kind=compose:${1-}
  if [[ $# -gt 0 ]]; then shift; fi
fi
state=$(env_state)
{ printf '%s env=%s ::' "$kind" "$state"; printf ' %s' "${all[@]}"; printf '\n'; } >>"$FAKE_LOG"
if [[ $kind == compose:* ]]; then record_compose "$@"; fi

if [[ $kind == compose:* && $kind != compose:version && $state == none ]]; then
  printf 'error while interpolating services.api.image: required variable MIERU_TAG is missing a value\n' >&2
  exit 1
fi

case $kind in
  compose:up)
    for svc in $(words "$@"); do rm -f "$FAKE_STATE/absent/$svc"; done ;;
  compose:ps)
    quiet=0
    for arg in "$@"; do
      case $arg in -q | --quiet) quiet=1 ;; esac
    done
    for svc in $(words "$@"); do
      running "$svc" || continue
      if [[ $quiet -eq 1 ]]; then printf 'fake-%s\n' "$svc"; else printf '%s:%s\n' "$APP_IMAGE" "$(tag)"; fi
    done ;;
  compose:logs) printf '{"event": "startup_complete"}\n' ;;
  compose:config)
    spec=
    while [[ $# -gt 0 ]]; do
      case $1 in
        --hash) spec=${2-}; if [[ $# -gt 1 ]]; then shift; fi ;;
        --hash=*) spec=${1#--hash=} ;;
      esac
      shift
    done
    if [[ $spec == '*' ]]; then spec=$SERVICES; fi
    for svc in ${spec//,/ }; do printf '%s %s\n' "$svc" "$(hash_of config-hash "$svc")"; done ;;
  inspect)
    for name in $(words "$@"); do
      case $name in
        fake-*) svc=${name#fake-} ;;
        mieru-*-[0-9]*) svc=${name#mieru-}; svc=${svc%-*} ;;
        *) svc=$name ;;
      esac
      if ! running "$svc"; then printf 'Error: No such object: %s\n' "$name" >&2; exit 1; fi
      hash_of container-hash "$svc"
    done ;;
esac
exit 0
EOF

  cat >"$WORK/bin/sudo" <<'EOF'
#!/usr/bin/env bash
# The fake sudo: records the command it was given and runs nothing
{ printf 'sudo env=- ::'; printf ' %s' "$@"; printf '\n'; } >>"$FAKE_LOG"
EOF

  cat >"$WORK/bin/sleep" <<'EOF'
#!/usr/bin/env bash
# The fake sleep: records the pause and returns at once
{ printf 'sleep env=- ::'; printf ' %s' "$@"; printf '\n'; } >>"$FAKE_LOG"
EOF

  chmod +x "$WORK/bin/docker" "$WORK/bin/sudo" "$WORK/bin/sleep"
}

# Two commits of this tree on the origin's main, the second empty: a checkout at the first deploys
# the second, and both carry the deploy.sh under test
make_origin() {
  local src=$WORK/src
  mkdir "$src"
  cp -R --parents "${TREE[@]}" "$src/"
  git -C "$src" init -q -b main
  git -C "$src" add -A
  git -C "$src" commit -q -m first
  git -C "$src" commit -q --allow-empty -m second
  git init -q --bare -b main "$WORK/origin.git"
  git -C "$src" push -q "$WORK/origin.git" main
  SHA_A=$(git -C "$src" rev-parse HEAD~1)
  SHA_B=$(git -C "$src" rev-parse HEAD)
}

# A checkout of the origin at the first commit, detached as the server's is, with no .env yet, and
# the server's systemd folder holding the backup units as they are in it
new_case() {
  CASE=$(mktemp -d "$WORK/case.XXXXXX")
  APP=$CASE/srv/mieru
  mkdir -p "$CASE/in" "$CASE/state/absent" "$CASE/tmp" "$CASE/systemd"
  : >"$CASE/calls"
  : >"$CASE/state/compose.log"
  git clone -q "$WORK/origin.git" "$APP"
  git -C "$APP" checkout -q --detach "$SHA_A"
  cp "$APP"/ops/backup/systemd/* "$CASE/systemd/"
}

# <generation> <name>: a value in server-env.sh's charsets. Postgres's password and the backup
# passphrase must never change, so theirs is the same in every generation
value_of() {
  local generation=$1
  if [[ $FIXED_NAMES == *" $2 "* ]]; then generation=fixed; fi
  case $2 in
    "$TOKEN_NAME") printf 'glc_%s-%s' "$generation" "$MARK" ;;
    MIERU_DOMAIN) printf '%s-%s.example' "$generation" "$MARK" ;;
    ACME_EMAIL) printf 'ops+%s-%s@example.com' "$generation" "$MARK" ;;
    *) printf '%s-%s-%s' "$generation" "$MARK" "$(printf '%s' "$2" | tr 'A-Z_' 'a-z-')" ;;
  esac
}

# <generation>: the NAME=value lines server-env.sh writes into .env for it, the token aside
env_lines() {
  local name
  while IFS= read -r name; do
    if [[ $name != "$TOKEN_NAME" ]]; then printf '%s=%s\n' "$name" "$(value_of "$1" "$name")"; fi
  done <<<"$NAMES"
}

# <file> <generation> [<name> <value>]: the stream as CI's action writes it, NAME='value' lines with
# no newline after the last, every name of the store with the generation's value but <name>'s
write_stream() {
  local file=$1 generation=$2 override=${3-} name value sep=
  while IFS= read -r name; do
    value=$(value_of "$generation" "$name")
    if [[ $name == "$override" ]]; then value=$4; fi
    printf "%s%s='%s'" "$sep" "$name" "$value"
    sep=$'\n'
  done <<<"$NAMES" >"$file"
}

# The server before the deploy: .env (600) with deploy.sh's MIERU_TAG line and the old values,
# and the token file (600) with the old token
plant_server() {
  mkdir -p "$APP/secrets"
  chmod 700 "$APP/secrets"
  (
    umask 077
    {
      printf 'MIERU_TAG=%s\n' "$SHA_A"
      env_lines old
    } >"$APP/.env"
    value_of old "$TOKEN_NAME" >"$APP/$TOKEN_FILE"
  )
}

# <label> <forced|hand> <stdin file>: deploys the second commit as sshd runs the CI key's forced
# command (no argument, the sha in SSH_ORIGINAL_COMMAND) or as a person does. Sets STATUS and
# LAST_OUT (stdout and stderr)
run_deploy() {
  local label=$1 mode=$2 stdin=$3
  LAST_OUT=$WORK/out/$label.log
  STATUS=0
  env_lines old >"$CASE/in/old-lines"
  env_lines new >"$CASE/in/new-lines"
  (
    cd "$CASE"
    export PATH=$WORK/bin:$PATH MIERU_APP_DIR=$APP MIERU_SYSTEMD_DIR=$CASE/systemd TMPDIR=$CASE/tmp FAKE_LOG=$CASE/calls
    export FAKE_STATE=$CASE/state FAKE_OLD_LINES=$CASE/in/old-lines FAKE_STREAM_LINES=$CASE/in/new-lines
    if [[ $mode == forced ]]; then
      export SSH_ORIGINAL_COMMAND=$SHA_B
      exec timeout 120 "$APP/ops/deploy.sh"
    fi
    exec timeout 120 "$APP/ops/deploy.sh" "$SHA_B"
  ) <"$stdin" >"$LAST_OUT" 2>&1 || STATUS=$?
  [[ $STATUS -ne 124 ]] || fail_run "deploy.sh was still running after 120 s"
}

# True when the file holds every line of the list
covers() { [[ -s $2 ]] && ! grep -vxF -f "$1" "$2" >/dev/null; }

# <kind>: the state of .env each call of that kind saw, one per line, in order
states_of() { awk -v k="$1" '$1 == k { sub(/^env=/, "", $2); print $2 }' "$CASE/calls"; }
count_of() { awk -v k="$1" '$1 == k { n++ } END { print n + 0 }' "$CASE/calls"; }

describe() {
  case $1 in
    none) printf 'no .env' ;;
    old) printf 'the old .env' ;;
    stream) printf 'the .env written from stdin' ;;
    *) printf 'a .env that is neither the old one nor the one from stdin' ;;
  esac
}

# Every compose run and up saw .env in the given state
expect_runs_saw() {
  local want=$1 runs bad
  runs=$(states_of compose:run)
  [[ -n $runs ]] || fail_run "no compose run: the migrations never ran"
  [[ ${runs%%$'\n'*} == "$want" ]] ||
    fail_run "the first compose run (the Postgres migration) saw $(describe "${runs%%$'\n'*}"), want $(describe "$want")"
  bad=$({ states_of compose:run; states_of compose:up; } | grep -vxF "$want" | LC_ALL=C sort -u | tr '\n' ' ' || true)
  [[ -z $bad ]] || fail_run "compose run or up calls saw .env as '${bad% }', want $(describe "$want") every time"
}

expect_nothing_applied() {
  local kind n
  for kind in compose:run compose:up sudo; do
    n=$(count_of "$kind")
    [[ $n -eq 0 ]] || fail_run "$n $kind calls, want none: the deploy went on"
  done
}

expect_no_leak() {
  local where='' files
  if grep -qF "$MARK" "$LAST_OUT"; then where="$where the deploy's output,"; fi
  if grep -qF "$MARK" "$CASE/calls"; then where="$where an argv the fakes saw,"; fi
  files=$(cd "$APP" && grep -rlF "$MARK" . | grep -vxF -e ./.env -e "./$TOKEN_FILE" | tr '\n' ' ' || true)
  if [[ -n $files ]]; then where="$where the checkout's files ${files% },"; fi
  files=$(cd "$CASE/tmp" && grep -rlF "$MARK" . | tr '\n' ' ' || true)
  if [[ -n $files ]]; then where="$where the files left in TMPDIR ${files% },"; fi
  [[ -z $where ]] || fail "a dummy value is in${where%,}"
}

test_forced_deploy_writes_env_from_stdin_before_the_migrations() {
  start 3 "forced, with the store's stream on stdin, stage 2 writes .env and the token from it before the first compose run (the migrations), and every compose run and up sees that .env"
  new_case
  plant_server
  write_stream "$CASE/in/stream" new
  run_deploy forced-stream forced "$CASE/in/stream"
  [[ $STATUS -eq 0 ]] || fail_run "deploy.sh exited $STATUS, want 0"
  grep -q '^server-env: \.env written: ' "$LAST_OUT" || fail_run "no 'server-env: .env written: ...' line in its output"
  expect_runs_saw stream
  covers "$APP/.env" "$CASE/in/new-lines" || fail "after the deploy, .env lacks a line of the stream (values not shown)"
  [[ $(cat "$APP/$TOKEN_FILE") == "$(value_of new "$TOKEN_NAME")" ]] || fail "the token file doesn't hold the stream's token"
  expect_no_leak
  pass
}

test_forced_deploy_with_empty_stdin_changes_nothing() {
  local env_before token_before
  start 3 "forced, with nothing on stdin, the deploy dies with 'deploy: CI sent no server env; nothing was changed' before any compose run or up, and .env and the token stay as they were"
  new_case
  plant_server
  : >"$CASE/in/empty"
  env_before=$(cksum <"$APP/.env")
  token_before=$(cksum <"$APP/$TOKEN_FILE")
  run_deploy forced-empty forced "$CASE/in/empty"
  [[ $STATUS -ne 0 ]] || fail_run "deploy.sh exited 0, want a failure"
  grep -qxF 'deploy: CI sent no server env; nothing was changed' "$LAST_OUT" ||
    fail_run "no line 'deploy: CI sent no server env; nothing was changed'"
  expect_nothing_applied
  [[ $(cksum <"$APP/.env") == "$env_before" ]] || fail ".env changed"
  [[ $(cksum <"$APP/$TOKEN_FILE") == "$token_before" ]] || fail "the token file changed"
  expect_no_leak
  pass
}

test_forced_deploy_with_a_refused_stream_stops_before_any_migration() {
  local env_before token_before
  start 3 "forced, with a stream server-env.sh refuses (a new POSTGRES_PASSWORD), the deploy fails with its refusal before any compose run or up, and .env and the token stay as they were"
  new_case
  plant_server
  write_stream "$CASE/in/stream" new POSTGRES_PASSWORD "changed-$MARK-postgres-password"
  env_before=$(cksum <"$APP/.env")
  token_before=$(cksum <"$APP/$TOKEN_FILE")
  run_deploy forced-refused forced "$CASE/in/stream"
  [[ $STATUS -ne 0 ]] || fail_run "deploy.sh exited 0, want a failure"
  grep -q '^server-env: POSTGRES_PASSWORD ' "$LAST_OUT" ||
    fail_run "server-env.sh's refusal 'server-env: POSTGRES_PASSWORD ...' is not in its output"
  expect_nothing_applied
  [[ $(cksum <"$APP/.env") == "$env_before" ]] || fail ".env changed"
  [[ $(cksum <"$APP/$TOKEN_FILE") == "$token_before" ]] || fail "the token file changed"
  expect_no_leak
  pass
}

test_deploy_by_hand_keeps_env() {
  local store_before token_before
  start 3 "by hand, even with a stream on stdin, the deploy prints 'deploy: a deploy by hand keeps .env', reads nothing from stdin, and migrates and restarts on the old .env"
  new_case
  plant_server
  write_stream "$CASE/in/stream" new
  store_before=$(grep -vE "$DEPLOY_LINES_RE" "$APP/.env" | cksum)
  token_before=$(cksum <"$APP/$TOKEN_FILE")
  run_deploy by-hand hand "$CASE/in/stream"
  [[ $STATUS -eq 0 ]] || fail_run "deploy.sh exited $STATUS, want 0"
  grep -qxF 'deploy: a deploy by hand keeps .env' "$LAST_OUT" || fail_run "no line 'deploy: a deploy by hand keeps .env'"
  expect_runs_saw old
  [[ $(grep -vE "$DEPLOY_LINES_RE" "$APP/.env" | cksum) == "$store_before" ]] ||
    fail ".env changed beyond deploy.sh's own lines (MIERU_TAG and the config lines)"
  [[ $(cksum <"$APP/$TOKEN_FILE") == "$token_before" ]] || fail "the token file changed"
  expect_no_leak
  pass
}

test_first_deploy_pulls_with_no_env() {
  local pull_at compose_at none_calls head
  start 3 "with no .env at stage 1 (a fresh server), stage 1 pulls $APP_IMAGE:<sha> with docker pull before any compose call and moves the checkout, and stage 2 writes .env from stdin"
  new_case
  write_stream "$CASE/in/stream" new
  run_deploy fresh-server forced "$CASE/in/stream"
  pull_at=$(awk -v img="$APP_IMAGE:$SHA_B" '$1 == "pull" { for (i = 4; i <= NF; i++) if ($i == img) { print NR; exit } }' "$CASE/calls")
  [[ -n $pull_at ]] || fail_run "no docker pull of $APP_IMAGE:$SHA_B"
  compose_at=$(awk '$1 ~ /^compose:/ { print NR; exit }' "$CASE/calls")
  [[ -z $compose_at || $pull_at -lt $compose_at ]] ||
    fail_run "a compose call came before the pull: $(awk -v n="$compose_at" 'NR == n { print $1 }' "$CASE/calls")"
  none_calls=$(awk '$1 ~ /^compose:/ && $2 == "env=none" { print $1 }' "$CASE/calls" | LC_ALL=C sort -u | tr '\n' ' ')
  [[ -z $none_calls ]] || fail_run "compose ran with no .env, where compose.prod.yaml can't be read: ${none_calls% }"
  head=$(git -C "$APP" rev-parse HEAD)
  [[ $head == "$SHA_B" ]] || fail_run "the checkout is at $head, want $SHA_B: stage 1 didn't finish"
  if [[ ! -f $APP/.env ]] || ! covers "$APP/.env" "$CASE/in/new-lines"; then
    fail_run "stage 2 didn't write .env from stdin"
  fi
  expect_no_leak
  pass
}

# The call number in calls of the first compose run: the Postgres migration
first_run_at() { awk '$1 == "compose:run" { print NR; exit }' "$CASE/calls"; }

# <call number>: that call as the fakes saw it, values hidden
call_at() { awk -v n="$1" 'NR == n' "$CASE/calls" | redact | cut -c 1-160; }

# <svc>: the compose.log records of the up calls that start <svc>: those naming it, and those naming
# no service, which start every one
ups_of() {
  awk -v s="$1" '$2 == "compose:up" {
      v = substr($4, 6)
      if (v == "") { print; next }
      n = split(v, a, ",")
      for (i = 1; i <= n; i++) if (a[i] == s) { print; next }
    }' "$CASE/state/compose.log"
}

# <record> <flag>: true when that compose call had the flag; -d stands for --detach too
has_flag() {
  local flags=${1#* * flags=}
  flags=,${flags%% *},
  [[ $flags == *",$2,"* ]] || [[ $2 == -d && $flags == *,--detach,* ]]
}

# <record> <ch|alloy>: the config line's value .env held at that compose call, - for none
record_value() { awk -v k="$2=" '{ for (i = 5; i <= NF; i++) if (index($i, k) == 1) print substr($i, length(k) + 1) }' <<<"$1"; }

# <svc> <flag>...: the record of the first up that starts <svc> with every flag given; empty if none
first_up() {
  local svc=$1 record flag ok
  shift
  while IFS= read -r record; do
    ok=1
    for flag in "$@"; do
      if ! has_flag "$record" "$flag"; then ok=0; break; fi
    done
    if [[ $ok -eq 1 ]]; then printf '%s\n' "$record"; return 0; fi
  done < <(ups_of "$svc")
}

# postgres and redis each started by an up -d --no-recreate --wait before the first compose run
expect_databases_started() {
  local run_at record svc
  run_at=$(first_run_at)
  [[ -n $run_at ]] || fail_run "no compose run: the migrations never ran"
  for svc in postgres redis; do
    record=$(first_up "$svc" -d --no-recreate --wait)
    [[ -n $record ]] || fail_run "no 'compose up -d --no-recreate --wait' starts $svc"
    [[ ${record%% *} -lt $run_at ]] ||
      fail_run "$svc's 'up -d --no-recreate --wait' came after the first compose run (the migrations)"
  done
}

# No call that could recreate, stop or remove postgres or redis: every up that starts one has
# --no-recreate and no --force-recreate, and no compose or docker rm, stop, kill, restart or down
expect_databases_never_recreated() {
  local svc record bad
  for svc in postgres redis; do
    while IFS= read -r record; do
      has_flag "$record" --no-recreate ||
        fail_run "a compose up starts $svc without --no-recreate, which recreates it when its definition changed: $(call_at "${record%% *}")"
      if has_flag "$record" --force-recreate; then
        fail_run "a compose up recreates $svc: $(call_at "${record%% *}")"
      fi
    done < <(ups_of "$svc")
    bad=$(awk -v s="$svc" '$2 ~ /^compose:(rm|stop|kill|restart|down|pause)$/ {
        v = substr($4, 6)
        if (v == "" || $2 == "compose:down") { print $2; next }
        n = split(v, a, ",")
        for (i = 1; i <= n; i++) if (a[i] == s) { print $2; next }
      }' "$CASE/state/compose.log" | LC_ALL=C sort -u | tr '\n' ' ')
    [[ -z $bad ]] || fail_run "compose calls that stop or remove $svc: ${bad% }"
    bad=$(awk -v s="$svc" '$4 ~ /^(rm|stop|kill|restart)$/ || ($4 == "container" && $5 ~ /^(rm|stop|kill|restart)$/) {
        for (i = 5; i <= NF; i++) if (index($i, s)) { print $1; next }
      }' "$CASE/calls" | LC_ALL=C sort -u | tr '\n' ' ')
    [[ -z $bad ]] || fail_run "docker calls that stop or remove $svc's container: ${bad% }"
  done
}

# The units of ops/backup/systemd in the checkout, one per line
backup_units() { find "$APP/ops/backup/systemd" -mindepth 1 -maxdepth 1 -type f -printf '%f\n' | LC_ALL=C sort; }

# <unit> [<folder>]: the call numbers of the sudo calls, systemctl aside, that name <unit>; with a
# folder, only those that also name a path in it
unit_copies() {
  awk -v u="$1" -v d="${2-}" '$1 == "sudo" && $4 !~ /(^|\/)systemctl$/ {
      hu = 0; hd = (d == "")
      for (i = 4; i <= NF; i++) {
        if ($i == u || substr($i, length($i) - length(u)) == "/" u) hu = 1
        if (d != "" && index($i, d) == 1) hd = 1
      }
      if (hu && hd) print NR
    }' "$CASE/calls"
}

# <word>...: the call numbers of the sudo systemctl calls that have every word
systemctl_with() {
  awk -v want="$*" '$1 == "sudo" && $4 ~ /(^|\/)systemctl$/ {
      n = split(want, w, " ")
      for (j = 1; j <= n; j++) {
        found = 0
        for (i = 5; i <= NF; i++) if ($i == w[j]) found = 1
        if (!found) next
      }
      print NR
    }' "$CASE/calls"
}

# <unit>...: each copied into the systemd folder with sudo, then a daemon-reload, then each timer
# among them enabled and started (enable --now, start or restart), all before the first compose
# run; and 'deploy: backup units installed:' names exactly them
expect_units_installed() {
  local run_at unit at last=0 reload_at line got want
  run_at=$(first_run_at)
  [[ -n $run_at ]] || fail_run "no compose run: the migrations never ran"
  for unit in "$@"; do
    at=$(unit_copies "$unit" "$CASE/systemd" | tail -n 1)
    [[ -n $at ]] || fail_run "no sudo call copies $unit into the systemd folder (MIERU_SYSTEMD_DIR)"
    [[ $at -lt $run_at ]] || fail_run "$unit was installed after the first compose run (the migrations)"
    if [[ $at -gt $last ]]; then last=$at; fi
  done
  reload_at=$(systemctl_with daemon-reload | awk -v l="$last" '$1 > l && !done { print; done = 1 }')
  [[ -n $reload_at ]] || fail_run "no 'sudo systemctl daemon-reload' after the units were installed"
  [[ $reload_at -lt $run_at ]] || fail_run "systemctl daemon-reload came after the first compose run (the migrations)"
  for unit in "$@"; do
    [[ $unit == *.timer ]] || continue
    at=$(systemctl_with enable "$unit" | awk -v l="$reload_at" '$1 > l && !done { print; done = 1 }')
    [[ -n $at && $at -lt $run_at ]] ||
      fail_run "no 'sudo systemctl enable ... $unit' after daemon-reload and before the first compose run"
    at=$({ systemctl_with --now "$unit"; systemctl_with start "$unit"; systemctl_with restart "$unit"; } |
      awk -v l="$reload_at" -v r="$run_at" '$1 > l && $1 < r && !done { print; done = 1 }')
    [[ -n $at ]] ||
      fail_run "$unit is never started (enable --now, start or restart) after daemon-reload and before the first compose run"
  done
  line=$(grep '^deploy: backup units installed: ' "$LAST_OUT" | tail -n 1 || true)
  [[ -n $line ]] || fail_run "no line 'deploy: backup units installed: <names>'"
  got=$(printf '%s\n' "${line#deploy: backup units installed: }" | awk -F '[ ,]+' '{ for (i = 1; i <= NF; i++) if ($i != "") print $i }' | LC_ALL=C sort -u | tr '\n' ' ')
  want=$(printf '%s\n' "$@" | LC_ALL=C sort -u | tr '\n' ' ')
  [[ $got == "$want" ]] || fail_run "'deploy: backup units installed:' names '${got% }', want '${want% }'"
}

test_infra_starts_missing_databases_without_recreating_them() {
  start 4 "with postgres and redis not running, the deploy starts them with 'compose up -d --no-recreate --wait' before the first compose run (the migrations), they end running, and no call could recreate, stop or remove them"
  new_case
  plant_server
  : >"$CASE/state/absent/postgres"
  : >"$CASE/state/absent/redis"
  write_stream "$CASE/in/stream" new
  run_deploy infra-databases forced "$CASE/in/stream"
  [[ $STATUS -eq 0 ]] || fail_run "deploy.sh exited $STATUS, want 0"
  expect_databases_started
  expect_databases_never_recreated
  [[ ! -e $CASE/state/absent/postgres && ! -e $CASE/state/absent/redis ]] ||
    fail_run "postgres or redis is not running after the deploy"
  expect_no_leak
  pass
}

test_infra_warns_when_a_database_definition_changed() {
  local warnings want
  want="deploy: warning: postgres's definition changed; apply it by hand (ops/README.md section 11)"
  start 4 "when postgres's config hash differs from its container's, the deploy prints '$want', none for redis, and still starts both with --no-recreate and never recreates them"
  new_case
  plant_server
  mkdir -p "$CASE/state/config-hash"
  printf 'drifted-postgres\n' >"$CASE/state/config-hash/postgres"
  write_stream "$CASE/in/stream" new
  run_deploy infra-drift forced "$CASE/in/stream"
  [[ $STATUS -eq 0 ]] || fail_run "deploy.sh exited $STATUS, want 0"
  warnings=$(grep 'definition changed' "$LAST_OUT" || true)
  [[ $warnings == "$want" ]] ||
    fail_run "its 'definition changed' lines are '$(printf '%s' "$warnings" | tr '\n' '|')', want exactly one: $want"
  expect_databases_started
  expect_databases_never_recreated
  expect_no_leak
  pass
}

test_infra_gives_no_warning_when_definitions_match() {
  start 4 "when every config hash matches its container's, the deploy compares them (compose config --hash) after starting postgres and redis, and prints no 'definition changed' warning"
  new_case
  plant_server
  write_stream "$CASE/in/stream" new
  run_deploy infra-no-drift forced "$CASE/in/stream"
  [[ $STATUS -eq 0 ]] || fail_run "deploy.sh exited $STATUS, want 0"
  expect_databases_started
  awk '$1 == "compose:config" && / --hash/ { found = 1 } END { exit !found }' "$CASE/calls" ||
    fail_run "no 'compose config --hash' call: the definitions were never compared"
  if grep -q 'definition changed' "$LAST_OUT"; then
    fail_run "a 'definition changed' warning, with every hash matching its container's"
  fi
  expect_no_leak
  pass
}

test_infra_sets_the_config_lines_before_clickhouse_alloy_and_caddy_come_up() {
  local ch_tree alloy_tree run_at svc record seen
  start 4 "the deploy replaces stale MIERU_CLICKHOUSE_CONFIG and MIERU_ALLOY_CONFIG lines in .env with the tree hashes of ops/clickhouse and ops/alloy before clickhouse's and alloy's 'compose up -d --no-deps --wait', brings caddy up the same way, all before the first compose run, and none of the three with --no-recreate or --force-recreate"
  new_case
  plant_server
  printf 'MIERU_CLICKHOUSE_CONFIG=stale\nMIERU_ALLOY_CONFIG=stale\n' >>"$APP/.env"
  write_stream "$CASE/in/stream" new
  run_deploy infra-config forced "$CASE/in/stream"
  [[ $STATUS -eq 0 ]] || fail_run "deploy.sh exited $STATUS, want 0"
  ch_tree=$(git -C "$APP" rev-parse "$SHA_B:ops/clickhouse")
  alloy_tree=$(git -C "$APP" rev-parse "$SHA_B:ops/alloy")
  run_at=$(first_run_at)
  [[ -n $run_at ]] || fail_run "no compose run: the migrations never ran"
  for svc in clickhouse alloy caddy; do
    record=$(first_up "$svc" -d --no-deps --wait)
    [[ -n $record ]] || fail_run "no 'compose up -d --no-deps --wait' starts $svc"
    [[ ${record%% *} -lt $run_at ]] || fail_run "$svc's up came after the first compose run (the migrations)"
    if has_flag "$record" --no-recreate || has_flag "$record" --force-recreate; then
      fail_run "$svc's up has --no-recreate or --force-recreate: Compose must recreate it when, and only when, its definition changed: $(call_at "${record%% *}")"
    fi
    case $svc in
      clickhouse)
        seen=$(record_value "$record" ch)
        [[ $seen == "$ch_tree" ]] ||
          fail_run "when clickhouse came up, .env's MIERU_CLICKHOUSE_CONFIG was '$seen', want $ch_tree (git rev-parse HEAD:ops/clickhouse)" ;;
      alloy)
        seen=$(record_value "$record" alloy)
        [[ $seen == "$alloy_tree" ]] ||
          fail_run "when alloy came up, .env's MIERU_ALLOY_CONFIG was '$seen', want $alloy_tree (git rev-parse HEAD:ops/alloy)" ;;
    esac
  done
  [[ $(grep '^MIERU_CLICKHOUSE_CONFIG=' "$APP/.env" || true) == "MIERU_CLICKHOUSE_CONFIG=$ch_tree" ]] ||
    fail "after the deploy, .env doesn't hold exactly one line MIERU_CLICKHOUSE_CONFIG=$ch_tree"
  [[ $(grep '^MIERU_ALLOY_CONFIG=' "$APP/.env" || true) == "MIERU_ALLOY_CONFIG=$alloy_tree" ]] ||
    fail "after the deploy, .env doesn't hold exactly one line MIERU_ALLOY_CONFIG=$alloy_tree"
  expect_no_leak
  pass
}

test_infra_installs_only_changed_backup_units() {
  local at
  start 4 "with mieru-backup@.service changed and mieru-backup-postgres.timer missing in the systemd folder, the deploy installs those two with sudo, runs daemon-reload, enables and starts the timer, prints 'deploy: backup units installed: <names>' with those two, and leaves the unchanged mieru-backup-clickhouse.timer alone, all before the first compose run"
  new_case
  plant_server
  printf '# an older version\n' >>"$CASE/systemd/mieru-backup@.service"
  rm "$CASE/systemd/mieru-backup-postgres.timer"
  write_stream "$CASE/in/stream" new
  run_deploy infra-units forced "$CASE/in/stream"
  [[ $STATUS -eq 0 ]] || fail_run "deploy.sh exited $STATUS, want 0"
  expect_units_installed mieru-backup@.service mieru-backup-postgres.timer
  at=$(unit_copies mieru-backup-clickhouse.timer | tail -n 1)
  [[ -z $at ]] || fail_run "the unchanged mieru-backup-clickhouse.timer was copied: $(call_at "$at")"
  expect_no_leak
  pass
}

test_infra_installs_nothing_when_backup_units_match() {
  local n
  start 4 "with every backup unit in the systemd folder as in the checkout, the deploy runs its infra step but makes no sudo call and prints no 'backup units installed' line"
  new_case
  plant_server
  write_stream "$CASE/in/stream" new
  run_deploy infra-units-same forced "$CASE/in/stream"
  [[ $STATUS -eq 0 ]] || fail_run "deploy.sh exited $STATUS, want 0"
  expect_databases_started
  n=$(count_of sudo)
  [[ $n -eq 0 ]] || fail_run "$n sudo calls, want none: every unit was as in the checkout"
  if grep -q '^deploy: backup units installed' "$LAST_OUT"; then
    fail_run "a 'backup units installed' line, with every unit as in the checkout"
  fi
  expect_no_leak
  pass
}

test_empty_stack_comes_up_from_one_deploy() {
  local svc run_at pg_at redis_at record at left
  local -a units
  start 4 "on a fresh server (no .env, no container, no backup unit), one forced deploy starts postgres and redis with --no-recreate, then clickhouse, alloy and caddy, installs every backup unit, all before the first compose run, and ends with every service running"
  new_case
  rm "$CASE/systemd"/*
  for svc in caddy ingest-1 ingest-2 api writer worker postgres redis clickhouse alloy; do
    : >"$CASE/state/absent/$svc"
  done
  write_stream "$CASE/in/stream" new
  run_deploy empty-stack forced "$CASE/in/stream"
  [[ $STATUS -eq 0 ]] || fail_run "deploy.sh exited $STATUS, want 0"
  expect_databases_started
  expect_databases_never_recreated
  run_at=$(first_run_at)
  record=$(first_up postgres -d --no-recreate --wait)
  pg_at=${record%% *}
  record=$(first_up redis -d --no-recreate --wait)
  redis_at=${record%% *}
  for svc in clickhouse alloy caddy; do
    record=$(first_up "$svc" -d --no-deps --wait)
    [[ -n $record ]] || fail_run "no 'compose up -d --no-deps --wait' starts $svc"
    at=${record%% *}
    [[ $at -gt $pg_at && $at -gt $redis_at ]] || fail_run "$svc came up before postgres and redis"
    [[ $at -lt $run_at ]] || fail_run "$svc came up after the first compose run (the migrations)"
  done
  mapfile -t units < <(backup_units)
  [[ ${#units[@]} -gt 0 ]] || die "no unit in ops/backup/systemd"
  expect_units_installed "${units[@]}"
  left=$(find "$CASE/state/absent" -mindepth 1 -printf '%f ')
  [[ -z $left ]] || fail_run "not running after the deploy: ${left% }"
  expect_no_leak
  pass
}

# <call number>: the arguments after 'up' in that compose call
up_args() { awk -v n="$1" 'NR == n { for (i = 4; i <= NF; i++) if ($i == "up") break; for (i++; i <= NF; i++) printf "%s%s", $i, (i < NF ? " " : "") }' "$CASE/calls"; }

# <word>: the call number of the last compose run whose argv has <word>
run_with() { awk -v w="$1" '$1 == "compose:run" { for (i = 4; i <= NF; i++) if ($i == w) n = NR } END { if (n) print n }' "$CASE/calls"; }

test_restart_order() {
  local want='writer worker ingest-1 ingest-2 api' pg_at ch_at migrated_at ups got='' record at svc args
  start 4 "the deploy restarts the app services after both migrations, one 'compose up -d --no-deps --force-recreate --wait --wait-timeout 60 <service>' each, in the order $want, and no other up starts them"
  new_case
  plant_server
  write_stream "$CASE/in/stream" new
  run_deploy restart-order forced "$CASE/in/stream"
  [[ $STATUS -eq 0 ]] || fail_run "deploy.sh exited $STATUS, want 0"
  pg_at=$(run_with alembic)
  ch_at=$(run_with mieru.tools.ch_migrate)
  [[ -n $pg_at ]] || fail_run "no compose run of 'alembic upgrade head': the Postgres migration never ran"
  [[ -n $ch_at ]] || fail_run "no compose run of 'python -m mieru.tools.ch_migrate': the ClickHouse migration never ran"
  migrated_at=$((pg_at > ch_at ? pg_at : ch_at))
  ups=$(awk -v w=" $want " '$2 == "compose:up" {
      v = substr($4, 6)
      if (v == "") { print; next }
      n = split(v, a, ",")
      for (i = 1; i <= n; i++) if (index(w, " " a[i] " ")) { print; next }
    }' "$CASE/state/compose.log")
  while IFS= read -r record; do
    [[ -n $record ]] || continue
    at=${record%% *}
    svc=${record#* svcs=}
    svc=${svc%% *}
    [[ -n $svc && $svc != *,* ]] || fail_run "a compose up starts more than one app service at once: $(call_at "$at")"
    [[ $at -gt $migrated_at ]] || fail_run "$svc was restarted before the migrations finished: $(call_at "$at")"
    args=$(up_args "$at")
    [[ $args == "-d --no-deps --force-recreate --wait --wait-timeout 60 $svc" ]] ||
      fail_run "$svc's up has the arguments '$args', want '-d --no-deps --force-recreate --wait --wait-timeout 60 $svc'"
    got=$got${got:+ }$svc
  done <<<"$ups"
  [[ $got == "$want" ]] || fail_run "the app services were restarted in the order '$got', want '$want'"
  expect_no_leak
  pass
}

main() {
  [[ $# -eq 0 ]] || { printf 'usage: ops/deploy.test.sh\n' >&2; exit 2; }
  preflight
  WORK=$(mktemp -d)
  trap 'rm -rf "$WORK"' EXIT
  mkdir -p "$WORK/bin" "$WORK/out" "$WORK/home"
  clean_environment
  write_fakes
  make_origin
  tl_run_checks test_forced_deploy_writes_env_from_stdin_before_the_migrations \
    test_forced_deploy_with_empty_stdin_changes_nothing \
    test_forced_deploy_with_a_refused_stream_stops_before_any_migration test_deploy_by_hand_keeps_env \
    test_first_deploy_pulls_with_no_env \
    test_infra_starts_missing_databases_without_recreating_them \
    test_infra_warns_when_a_database_definition_changed test_infra_gives_no_warning_when_definitions_match \
    test_infra_sets_the_config_lines_before_clickhouse_alloy_and_caddy_come_up \
    test_infra_installs_only_changed_backup_units test_infra_installs_nothing_when_backup_units_match \
    test_empty_stack_comes_up_from_one_deploy test_restart_order
}

main "$@"
