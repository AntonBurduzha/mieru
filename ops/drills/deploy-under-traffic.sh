#!/usr/bin/env bash
# The deploy drill: sends a steady stream of page views through ingest's public URL while
# a deploy restarts every app container, then counts the run's rows in ClickHouse.
# Run from the repo root on the Mac:
#
#   MIERU_HOST=<ip> MIERU_DOMAIN=<domain> ops/drills/deploy-under-traffic.sh   # redeploys the server's commit
#   MIERU_HOST=<ip> MIERU_DOMAIN=<domain> ops/drills/deploy-under-traffic.sh --sha <sha>   # deploys that commit
#   ops/drills/deploy-under-traffic.sh --local   # the prod stack rehearsed on the Mac (README.md)
#   --rate <1-50>: events a second, default 20
#
# Exit 0: every event got 202 with no X-Mieru-Dropped and is stored exactly once.
# Exit 1: an event failed, was dropped, is missing or was stored twice.
# Exit 2: the drill couldn't run: usage, a tool, SSH, the probe, or a failed deploy.
#
# The events are page views of deploy-drill.invalid, a site of its own, created on the
# first run; its rows stay in ClickHouse. With --local, DRILL_DEPLOY_CMD replaces the
# rolling restart, to prove that the drill catches a loss (docs/tasks/T15-no-lost-events.md).
# macOS ships bash 3.2, so: no associative arrays, mapfile, wait -n or ${x,,}, and no
# "${array[@]}" that may be empty (set -u rejects it there).
# Ctrl+C ends the drill and its traffic; a deploy already running goes on to its end.
# A dropped SSH connection still cuts a deploy short: deploy again by hand (ops/README.md).
set -euo pipefail

readonly APP_DIR=/srv/mieru
readonly SITE_DOMAIN=deploy-drill.invalid
readonly SITE_ORG='Deploy drill'
# A desktop browser's: ingest drops curl's own user agent as a bot
readonly USER_AGENT='Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/142.0.0.0 Safari/537.36'
# Traffic before the deploy starts and after it returns
readonly WARMUP_SECONDS=5
readonly COOLDOWN_SECONDS=5
# Each ingest replica reloads its sites every 30 s (REFRESH_INTERVAL_S in ingest/refresh.py),
# each on its own clock. A site younger than this may be known to one replica only, and the
# other one drops its events as unknown_site
readonly SITE_LOAD_SECONDS=35
# How long the probe waits for ingest to accept an event
readonly PROBE_SECONDS=45
readonly PROBE_INTERVAL=3
readonly REQUEST_SECONDS=10
# How long the writer gets to store everything after the traffic stops
readonly STORE_SECONDS=90
# The local rolling restart's pause after ingest-1, as in ops/deploy.sh
readonly SETTLE_SECONDS=10
readonly SHOWN=20

LOCAL=0
RATE=20
SHA=
INGEST=
DIR=
SITE=
PREFIX=
SENDER=
DEPLOY_START=0
DEPLOY_END=0
DEPLOY_STATUS=0
ROWS=0
DISTINCT=0
# Set once a reading of ClickHouse parses: without one, the drill can't say what was stored
READ_OK=0

log() { printf '\n==> %s\n' "$*"; }
die() { printf 'drill: %s\n' "$*" >&2; exit 2; }
usage() {
  printf 'usage: ops/drills/deploy-under-traffic.sh [--local] [--rate <1-50>] [--sha <full commit sha on main>]\n' >&2
  printf '       MIERU_HOST and MIERU_DOMAIN name the server, except with --local\n' >&2
  exit 2
}

parse_args() {
  while [[ $# -gt 0 ]]; do
    case $1 in
      --local) LOCAL=1; shift ;;
      --rate) [[ $# -ge 2 ]] || usage; RATE=$2; shift 2 ;;
      --sha) [[ $# -ge 2 ]] || usage; SHA=$2; shift 2 ;;
      *) usage ;;
    esac
  done
  # No leading zero: bash would read 08 as a bad octal number
  [[ $RATE =~ ^[1-9][0-9]?$ ]] || usage
  ((RATE <= 50)) || usage
  if [[ -n $SHA && ! $SHA =~ ^[0-9a-f]{40}$ ]]; then usage; fi
  if ((LOCAL)); then
    if [[ -n $SHA ]]; then usage; fi
  elif [[ -z ${MIERU_HOST-} || -z ${MIERU_DOMAIN-} ]]; then
    printf 'drill: set MIERU_HOST and MIERU_DOMAIN, or use --local\n' >&2
    usage
  fi
}

check_tools() {
  local tool
  for tool in curl awk sort comm; do
    command -v "$tool" >/dev/null || die "$tool is not installed"
  done
  if ((LOCAL)); then
    command -v docker >/dev/null || die "docker is not installed"
  else
    command -v ssh >/dev/null || die "ssh is not installed"
  fi
}

# -q: ssh's own messages name the server's address; the remote command's stderr still shows
ssh_server() { ssh -q -o BatchMode=yes -o ConnectTimeout=10 "deploy@$MIERU_HOST" "$@"; }

# A docker compose command against the stack: over SSH on the server, or here with --local
stack() {
  if ((LOCAL)); then
    docker compose -f compose.prod.yaml --env-file ops/rehearsal.env "$@"
  else
    # The arguments are quoted here, for the server's shell to unquote
    # shellcheck disable=SC2029
    ssh_server "cd $APP_DIR && docker compose -f compose.prod.yaml $(printf '%q ' "$@")"
  fi
}

# One ClickHouse query, read from stdin, with --param_<name>=<value> flags
ch() {
  # The password is the container's variable, expanded by the container's shell
  # shellcheck disable=SC2016
  stack exec -T clickhouse sh -c 'clickhouse-client -u mieru --password "$CLICKHOUSE_PASSWORD" "$@"' sh "$@"
}

# "<site id> <seconds until every ingest replica has loaded it>", or nothing. The age is
# now() - created_at, worked out in Postgres; the api container set created_at, on the same
# host clock, so the Mac's clock doesn't matter
find_site() {
  local left="greatest(0, ceil($SITE_LOAD_SECONDS - extract(epoch FROM now() - created_at)))::int"
  stack exec -T postgres psql -U mieru -d mieru -tAq -F ' ' \
    -c "SELECT id, $left FROM sites WHERE domain = '$SITE_DOMAIN'" </dev/null
}

ingest_curl() {
  if ((LOCAL)); then
    # Caddy signs localhost's certificates with its own authority
    curl -k "$@"
  else
    curl "$@"
  fi
}

# Posts one page view of <path> and prints "<status> <curl's exit code> <X-Mieru-Dropped>".
# Status 000 means no answer, and the exit code says why (curl's own messages name the host)
post() {
  ingest_curl -s -o /dev/null --max-time "$REQUEST_SECONDS" \
    -w '%{http_code} %{exitcode} %header{x-mieru-dropped}\n' \
    -H 'Content-Type: text/plain' -A "$USER_AGENT" \
    --data-binary "{\"n\":\"pageview\",\"d\":\"$SITE_DOMAIN\",\"u\":\"https://$SITE_DOMAIN$1\",\"r\":null,\"p\":{}}" \
    "$INGEST/api/event"
}

ensure_site() {
  local out left
  out=$(find_site) || die "can't read the sites table; is the stack up?"
  if [[ -z $out ]]; then
    printf 'Creating the site %s\n' "$SITE_DOMAIN"
    stack exec -T api python -m mieru.tools.create_site \
      --org-name "$SITE_ORG" --domain "$SITE_DOMAIN" </dev/null \
      || die "can't create the site $SITE_DOMAIN"
    out=$(find_site) || die "can't read the sites table"
  fi
  read -r SITE left <<<"$out" || true
  [[ $SITE =~ ^[0-9]+$ && ${left-} =~ ^[0-9]+$ ]] || die "no site $SITE_DOMAIN"
  printf 'Site %s: site_id=%s\n' "$SITE_DOMAIN" "$SITE"
  # One accepted probe proves only that the replica it reached knows the site
  if ((left > 0)); then
    printf 'Waiting %ss, until both ingest replicas have reloaded their sites\n' "$left"
    sleep "$left"
  fi
}

# Until ingest accepts an event for the site: the URL, TLS, the bot filter and the site work
probe() {
  local deadline=$((SECONDS + PROBE_SECONDS)) out status code dropped
  while :; do
    out=$(post /drill/probe) || true
    read -r status code dropped <<<"$out" || true
    if [[ $status == 202 && -z ${dropped-} ]]; then
      printf 'The probe event was accepted\n'
      return 0
    fi
    ((SECONDS < deadline)) \
      || die "ingest didn't accept the probe event within ${PROBE_SECONDS}s (last answer: ${out:-none})"
    sleep "$PROBE_INTERVAL"
  done
}

# One event: one curl, then one line "<seq> <second it started> <status> <exit code> <dropped>".
# One short printf per line, so lines from parallel curls never mix
send_one() {
  local start=$SECONDS out
  out=$(post "$PREFIX$1") || true
  printf '%s %s %s\n' "$1" "$start" "$out" >>"$DIR/sent.log"
}

# Starts an event every 1/RATE s, each in the background, until the stop file appears or
# the drill is gone: a SIGKILL skips the EXIT trap. In this subshell $$ is still the drill's PID
send_traffic() {
  local seq=0 interval
  interval=$(awk -v r="$RATE" 'BEGIN { printf "%.3f", 1 / r }')
  while [[ ! -e $DIR/stop ]] && kill -0 "$$" 2>/dev/null; do
    seq=$((seq + 1))
    send_one "$seq" &
    sleep "$interval"
  done
  wait
}

# deploy.sh's restart order, without git or migrations: the rehearsal's stand-in for a deploy
local_restart() {
  local svc
  for svc in writer worker ingest-1 ingest-2 api; do
    printf '==> Restarting %s\n' "$svc"
    stack up -d --no-deps --force-recreate --wait --wait-timeout 60 "$svc" || return 1
    if [[ $svc == ingest-1 ]]; then
      printf '==> Waiting %ss for Caddy to route to ingest-1 again\n' "$SETTLE_SECONDS"
      sleep "$SETTLE_SECONDS"
    fi
  done
  printf '==> Restarted every app service\n'
}

run_deploy() {
  if ((LOCAL)); then
    if [[ -n ${DRILL_DEPLOY_CMD-} ]]; then
      printf '==> Running DRILL_DEPLOY_CMD\n'
      bash -c "$DRILL_DEPLOY_CMD"
    else
      local_restart
    fi
  else
    ssh_server "$APP_DIR/ops/deploy.sh" "$SHA" </dev/null
  fi
}

# Keeps the whole deploy output in deploy.log, each line after the second it arrived on
# sent.log's clock, and shows its steps
show_deploy() {
  local line
  while IFS= read -r line; do
    printf '%s %s\n' "$SECONDS" "$line" >>"$DIR/deploy.log"
    case $line in
      '==> '* | deploy:*) printf '    %s\n' "$line" ;;
    esac
  done
}

deploy() {
  if ((LOCAL)); then
    log "Restarting the local stack under traffic"
  else
    log "Deploying $SHA under traffic"
  fi
  DEPLOY_START=$SECONDS
  # A background job, so it ignores SIGINT: Ctrl+C ends the drill, and the deploy goes on
  # to its end instead of dying half done when ssh quits. The braces make $! the whole
  # pipeline, whose status pipefail sets
  { run_deploy 2>&1 | show_deploy; } &
  if wait "$!"; then
    DEPLOY_STATUS=0
  else
    DEPLOY_STATUS=$?
  fi
  DEPLOY_END=$SECONDS
}

count_stored() {
  ch --param_site="$SITE" --param_prefix="$PREFIX" <<'SQL'
SELECT count(), uniqExact(pathname)
FROM mieru.events
WHERE site_id = {site:UInt32} AND startsWith(pathname, {prefix:String})
SQL
}

stored_seqs() {
  ch --param_site="$SITE" --param_prefix="$PREFIX" <<'SQL'
SELECT substring(pathname, length({prefix:String}) + 1)
FROM mieru.events
WHERE site_id = {site:UInt32} AND startsWith(pathname, {prefix:String})
SQL
}

# Polls ClickHouse until it holds a row for every event ingest accepted, or time runs out
wait_stored() {
  local accepted out deadline=$((SECONDS + STORE_SECONDS))
  accepted=$(awk '$3 == "202" && $5 == "" { n++ } END { print n + 0 }' "$DIR/sent.log")
  while :; do
    # A failed call is one missed reading, not the end of the drill
    if out=$(count_stored 2>>"$DIR/clickhouse-errors.log") \
      && [[ $out =~ ^[0-9]+[[:space:]]+[0-9]+$ ]]; then
      read -r ROWS DISTINCT <<<"$out"
      READ_OK=1
      if ((ROWS >= accepted)); then return 0; fi
    fi
    if ((SECONDS >= deadline)); then return 0; fi
    sleep 2
  done
}

# "<count> (<key>: <n>, ...)": the failed requests by status (000 with curl's exit code),
# or the dropped events by reason
tally() {
  awk -v want="$1" '
    want == "failed" && $3 != "202" { n++; by[$3 == "000" ? "000 curl " $4 : $3]++ }
    want == "dropped" && $3 == "202" && $5 != "" { n++; by[$5]++ }
    END {
      printf "%d", n
      if (n) { sep = " ("; for (k in by) { printf "%s%s: %d", sep, (k == "" ? "none" : k), by[k]; sep = ", " }; printf ")" }
      print ""
    }' "$DIR/sent.log"
}

# "<count>", then the first SHOWN of the sequence numbers on stdin as paths, one a line
list_paths() {
  local seqs
  seqs=$(grep . || true)
  if [[ -z $seqs ]]; then
    printf '0\n'
    return 0
  fi
  printf '%s, the first %s:\n' "$(printf '%s\n' "$seqs" | awk 'END { print NR }')" "$SHOWN"
  printf '%s\n' "$seqs" | sort -n | head -n "$SHOWN" | sed "s|^|                     $PREFIX|"
}

details() {
  local seqs
  seqs=$(stored_seqs 2>>"$DIR/clickhouse-errors.log" | sort) || seqs=
  printf '    missing          %s\n' "$(cut -d' ' -f1 "$DIR/sent.log" | sort \
    | comm -23 - <(printf '%s\n' "$seqs" | sort -u) | list_paths)"
  printf '    stored twice     %s\n' "$(printf '%s\n' "$seqs" | uniq -d | list_paths)"
  printf '    stream           XLEN events %s, XPENDING events writers %s\n' \
    "$(stack exec -T redis redis-cli XLEN events </dev/null 2>/dev/null || echo '?')" \
    "$(stack exec -T redis redis-cli XPENDING events writers </dev/null 2>/dev/null | head -n 1 || echo '?')"
}

# Prints the result and returns the exit code
report() {
  local sent during ok failed dropped
  sent=$(awk 'END { print NR }' "$DIR/sent.log")
  during=$(awk -v a="$DEPLOY_START" -v b="$DEPLOY_END" '$2 >= a && $2 <= b { n++ } END { print n + 0 }' "$DIR/sent.log")
  ok=$(awk '$3 == "202" && $5 == "" { n++ } END { print n + 0 }' "$DIR/sent.log")
  failed=$(tally failed)
  dropped=$(tally dropped)

  log "Result"
  printf '    events sent      %s, %s of them during the deploy (%ss)\n' "$sent" "$during" "$((DEPLOY_END - DEPLOY_START))"
  printf '    answered 202     %s\n' "$ok"
  printf '    failed           %s\n' "$failed"
  printf '    dropped          %s\n' "$dropped"
  if ((READ_OK)); then
    printf '    stored           %s rows, %s distinct paths\n' "$ROWS" "$DISTINCT"
    if ! ((sent > 0 && ok == sent && ROWS == sent && DISTINCT == sent)); then
      details
    fi
  else
    printf '    stored           unknown: no reading of ClickHouse worked\n'
  fi
  printf '    files            %s\n' "$DIR"

  if ((DEPLOY_STATUS != 0)); then
    printf 'FAIL: the deploy failed (exit %s), so the drill proves nothing; see %s/deploy.log\n' "$DEPLOY_STATUS" "$DIR"
    return 2
  fi
  if ! ((READ_OK)); then
    printf "FAIL: couldn't read ClickHouse, so the drill proves nothing; see %s/clickhouse-errors.log\n" "$DIR"
    return 2
  fi
  if ((sent > 0 && ok == sent && ROWS == sent && DISTINCT == sent)); then
    printf 'PASS: all %s events were answered 202 and stored exactly once\n' "$sent"
    return 0
  fi
  printf 'FAIL: %s sent, %s answered 202, %s stored once, %s extra rows\n' \
    "$sent" "$ok" "$DISTINCT" "$((ROWS - DISTINCT))"
  return 1
}

stop_traffic() {
  if [[ -n $DIR ]]; then
    touch "$DIR/stop" 2>/dev/null || true
  fi
}

main() {
  parse_args "$@"
  check_tools
  trap stop_traffic EXIT

  if ((LOCAL)); then
    INGEST=https://in.localhost
  else
    INGEST=https://in.$MIERU_DOMAIN
    if [[ -z $SHA ]]; then
      SHA=$(ssh_server git -C "$APP_DIR" rev-parse HEAD </dev/null) || die "can't reach the server over SSH"
      [[ $SHA =~ ^[0-9a-f]{40}$ ]] || die "the server's checkout has no commit"
    fi
  fi

  local tmp=${TMPDIR:-/tmp}
  DIR=$(mktemp -d "${tmp%/}/mieru-drill.XXXXXX")
  PREFIX=/drill/$(date -u +%Y%m%dT%H%M%S)-$$/

  log "Preflight"
  ensure_site
  probe

  # Paths only: the output names no host, so it can be pasted anywhere
  log "Traffic: $RATE events a second, paths $PREFIX<n>"
  send_traffic &
  SENDER=$!
  sleep "$WARMUP_SECONDS"
  deploy
  sleep "$COOLDOWN_SECONDS"
  stop_traffic
  wait "$SENDER" || true

  log "Waiting up to ${STORE_SECONDS}s for the writer"
  wait_stored
  local code=0
  report || code=$?
  exit "$code"
}

main "$@"
