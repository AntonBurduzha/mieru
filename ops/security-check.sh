#!/usr/bin/env bash
# Checks the live edge from outside: the dashboard's headers and CSP (the CSP compared with
# ops/caddy/Caddyfile's), p.js on ingest, the port-80 redirect, an unknown host, and the open TCP
# ports. One 'ok - <check>' or 'FAIL - <check>: <why>' line per check; exit 0 when all pass, 1 when
# any fails, 2 when it can't run. Prints names and headers, never a secret.
#
#   MIERU_HOST=<ip> MIERU_DOMAIN=<domain> [MIERU_HOST6=<ipv6>] ops/security-check.sh
#   MIERU_DOMAIN=localhost ops/security-check.sh --local   # the rehearsed stack: -k, no port scan
set -euo pipefail
export LC_ALL=C

CADDYFILE=$(dirname "$0")/caddy/Caddyfile
readonly CADDYFILE
readonly WANT_PORTS='22 80 443'

LOCAL=0
FAILED=0
ERR=

usage() { printf 'usage: ops/security-check.sh [--local]\n' >&2; exit 2; }
refuse() { printf 'security-check: %s\n' "$*" >&2; exit 2; }
ok() { printf 'ok - %s\n' "$*"; }
bad() { printf 'FAIL - %s: %s\n' "$1" "$2"; FAILED=1; }

# The value of the one 'header Content-Security-Policy "..."' line: the dashboard's site block
expected_csp() {
  awk 'index($0, "header Content-Security-Policy \"") {
         s = $0; sub(/^[^"]*"/, "", s); sub(/"[[:space:]]*$/, "", s); print s; n++ }
       END { if (n != 1) exit 1 }' "$CADDYFILE"
}

# <url> [curl options...]: the response's header block, CRs stripped, into HEADERS; CURL_STATUS
# holds curl's exit code and CURL_ERR its first error line
fetch() {
  local url=$1 hostport host port
  shift
  hostport=${url#*://}
  hostport=${hostport%%/*}
  host=${hostport%%:*}
  port=443
  if [[ $url == http://* ]]; then port=80; fi
  local opts=(-sS -D - -o /dev/null --max-time 15)
  if [[ $LOCAL -eq 1 ]]; then opts+=(-k); fi
  # Ask the server itself, whatever DNS says
  if [[ -n ${MIERU_HOST:-} ]]; then opts+=(--resolve "$host:$port:$MIERU_HOST"); fi
  CURL_STATUS=0
  HEADERS=$(curl "${opts[@]}" "$@" "$url" 2>"$ERR" | tr -d '\r') || CURL_STATUS=$?
  CURL_ERR=$(head -n 1 "$ERR")
}

# <name>: every value of that header in HEADERS, one per line, matched case-insensitively
header() {
  printf '%s\n' "$HEADERS" | awk -v n="$(printf '%s' "$1" | tr 'A-Z' 'a-z')" '
    { i = index($0, ":"); if (i > 1 && tolower(substr($0, 1, i - 1)) == n) {
        v = substr($0, i + 1); sub(/^[ \t]+/, "", v); sub(/[ \t]+$/, "", v); print v } }'
}

# <check> <name> <value>: the header is there exactly once, with that value
expect_header() {
  local got
  got=$(header "$2")
  if [[ -z $got ]]; then bad "$1" "no $2 header"
  elif [[ $got != "$3" ]]; then bad "$1" "$2 is '$(printf '%s' "$got" | tr '\n' '|')', want '$3'"
  else ok "$1"; fi
}

# <check> <name>: the header is absent
expect_absent() {
  local got
  got=$(header "$2")
  if [[ -n $got ]]; then bad "$1" "$2: $(printf '%s' "$got" | head -n 1)"; else ok "$1"; fi
}

# <checks...>: each fails because the last fetch got no answer
no_answer() {
  local check
  for check in "$@"; do bad "$check" "no answer (curl exit $CURL_STATUS: $CURL_ERR)"; done
}

check_dashboard() {
  local csp
  fetch "https://$MIERU_DOMAIN/"
  if [[ $CURL_STATUS -ne 0 ]]; then
    no_answer dashboard-hsts dashboard-nosniff dashboard-referrer-policy dashboard-permissions-policy \
      dashboard-csp dashboard-no-server dashboard-no-via
    return
  fi
  # The values of conventions.md "Headers", as ops/caddy/Caddyfile sends them
  expect_header dashboard-hsts Strict-Transport-Security 'max-age=31536000; includeSubDomains'
  expect_header dashboard-nosniff X-Content-Type-Options nosniff
  expect_header dashboard-referrer-policy Referrer-Policy strict-origin-when-cross-origin
  expect_header dashboard-permissions-policy Permissions-Policy 'camera=(), microphone=(), geolocation=()'
  csp=$(header Content-Security-Policy)
  if [[ -z $csp ]]; then bad dashboard-csp "no Content-Security-Policy header"
  elif [[ $csp != "$CSP" ]]; then bad dashboard-csp "the Content-Security-Policy differs from $CADDYFILE's"
  else ok dashboard-csp; fi
  expect_absent dashboard-no-server Server
  expect_absent dashboard-no-via Via
}

check_ingest() {
  fetch "https://in.$MIERU_DOMAIN/js/p.js"
  if [[ $CURL_STATUS -ne 0 ]]; then
    no_answer ingest-no-server ingest-no-via pjs-cors pjs-cache-control pjs-no-csp pjs-no-set-cookie
    return
  fi
  expect_absent ingest-no-server Server
  expect_absent ingest-no-via Via
  expect_header pjs-cors Access-Control-Allow-Origin '*'
  expect_header pjs-cache-control Cache-Control 'public, max-age=86400'
  expect_absent pjs-no-csp Content-Security-Policy
  expect_absent pjs-no-set-cookie Set-Cookie
}

# Port 80 on both hosts answers a redirect to the same host on https
check_redirect() {
  local host status location why=
  for host in "$MIERU_DOMAIN" "in.$MIERU_DOMAIN"; do
    fetch "http://$host/"
    status=$(printf '%s\n' "$HEADERS" | awk 'NR == 1 { print $2 }')
    location=$(header Location)
    if [[ $CURL_STATUS -ne 0 ]]; then why="http://$host/ got no answer (curl exit $CURL_STATUS: $CURL_ERR)"
    elif [[ $status != 30[178] ]]; then why="http://$host/ answered ${status:-nothing}, want 301, 307 or 308"
    elif [[ $location != "https://$host/"* ]]; then why="http://$host/ redirects to '$location'"
    fi
    if [[ -n $why ]]; then bad http-redirect "$why"; return; fi
  done
  ok http-redirect
}

# A name Caddy serves no site for, asked of the server: the TLS handshake fails (curl 35) or the
# connection is closed (52, 56)
check_unknown_host() {
  local host=mieru-unknown-host.$MIERU_DOMAIN status
  fetch "https://$host/"
  case $CURL_STATUS in
    35 | 52 | 56) ok unknown-host ;;
    0)
      status=$(printf '%s\n' "$HEADERS" | awk 'NR == 1 { print $2 }')
      bad unknown-host "https://$host/ answered ${status:-something}, want a closed connection" ;;
    *) bad unknown-host "https://$host/ got curl exit $CURL_STATUS ($CURL_ERR), want a closed connection (35, 52 or 56)" ;;
  esac
}

# <check> <address> [-6]: nmap over every TCP port finds exactly WANT_PORTS open
check_ports() {
  local check=$1 addr=$2 out status=0 open
  shift 2
  printf '# %s: scanning all TCP ports of %s, please wait\n' "$check" "$addr" >&2
  out=$(nmap "$@" -Pn -n -T4 -p- --min-rate 1000 --max-retries 2 \
    --host-timeout 15m "$addr" 2>"$ERR") || status=$?
  if [[ $status -ne 0 ]]; then
    bad "$check" "nmap exit $status: $(head -n 1 "$ERR")"
    return
  fi
  if [[ $out == *'due to host timeout'* ]]; then
    bad "$check" "nmap gave up after 15m"
    return
  fi
  open=$(printf '%s\n' "$out" | awk '/^[0-9]+\/tcp +open/ { sub(/\/.*/, ""); print }' | sort -n | tr '\n' ' ')
  open=${open% }
  if [[ $open == "$WANT_PORTS" ]]; then ok "$check ($open)"
  else bad "$check" "open: ${open:-none}, want $WANT_PORTS"; fi
}

main() {
  local missing=
  while [[ $# -gt 0 ]]; do
    case $1 in
      --local) LOCAL=1 ;;
      *) usage ;;
    esac
    shift
  done
  if [[ -z ${MIERU_DOMAIN:-} ]]; then missing="$missing MIERU_DOMAIN"; fi
  if [[ $LOCAL -eq 0 && -z ${MIERU_HOST:-} ]]; then missing="$missing MIERU_HOST"; fi
  if ! command -v curl >/dev/null 2>&1; then missing="$missing curl"; fi
  if [[ $LOCAL -eq 0 ]] && ! command -v nmap >/dev/null 2>&1; then missing="$missing nmap (brew install nmap)"; fi
  if [[ -n $missing ]]; then refuse "missing:$missing"; fi
  [[ -f $CADDYFILE ]] || refuse "no $CADDYFILE"
  CSP=$(expected_csp) || refuse "$CADDYFILE has no single 'header Content-Security-Policy \"...\"' line"
  readonly CSP

  ERR=$(mktemp)
  trap 'rm -f "$ERR"' EXIT
  check_dashboard
  check_ingest
  check_redirect
  check_unknown_host
  if [[ $LOCAL -eq 0 ]]; then
    check_ports ports-ipv4 "$MIERU_HOST"
    if [[ -n ${MIERU_HOST6:-} ]]; then check_ports ports-ipv6 "$MIERU_HOST6" -6; fi
  fi
  exit "$FAILED"
}

main "$@"
