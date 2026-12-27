#!/usr/bin/env bash
# Runs ops/security-check.sh with fakes of curl and nmap first on PATH. Each check runs on a folder
# of its own (a "case") holding the responses the fakes give and the calls they saw; a healthy edge
# by default, with one thing broken per failing check. The expected CSP is read from
# ops/caddy/Caddyfile, so the fake serves the file's value, never a copy. Works with the bash 3.2
# of macOS and on Linux; no network.
#
# The contract the script meets
# - It prints one line per check, 'ok - <check>' or 'FAIL - <check>: <why>', with the names of
#   CHECKS below, plus ports-ipv6 when MIERU_HOST6 is set; with --local no ports-* line at all.
#   Exit 0 when every check passes, 1 when any fails, 2 when it can't run (MIERU_DOMAIN missing,
#   MIERU_HOST missing without --local, no curl or no nmap on PATH; with --local, nmap isn't
#   needed), and then it names what is missing and calls neither curl nor nmap.
# - The fake curl (FAKE_DIR, FAKE_DOMAIN, FAKE_HOST, FAKE_LOCAL_CA from the test):
#   - one http:// or https:// URL per call; the request is told by its URL's scheme and host, the
#     path is free: https://<domain>/... is the dashboard, https://in.<domain>/... ingest (p.js is
#     asked as https://in.<domain>/js/p.js), http://<either>/... the port-80 redirect, any other
#     host the unknown host;
#   - it prints the response's header block on stdout, whatever -I, -D, -o or -w say: the status
#     line, then 'name: value' lines ending in CRLF (HTTP/2 lowercase names on https, HTTP/1.1
#     capitalised ones on http), then an empty line; never a body. So read the headers from stdout
#     (-sS -D - -o /dev/null, or -sSI), match names case-insensitively and strip the CR;
#   - port 80's redirect carries 'Server: Caddy', as Caddy's real one does: the Server and Via
#     checks look at https responses only;
#   - a closed connection: exit 35 (TLS alert) on https, exit 52 (empty reply) on http, no stdout;
#   - addresses: a '--resolve <host>:<port>:<addr>' (or --resolve=..., a leading + allowed) for the
#     URL's host and port must point at MIERU_HOST, else exit 7. The dashboard and ingest hosts are
#     in DNS, so they answer without one; the unknown host isn't, so without a --resolve to
#     MIERU_HOST its call exits 6 (could not resolve). With --local and no MIERU_HOST, every name
#     resolves (as *.localhost does);
#   - with --local (FAKE_LOCAL_CA=1) an https call without -k (or --insecure) exits 60, the local
#     CA being unknown; without --local, no call may carry -k.
# - The fake nmap (FAKE_DIR, FAKE_HOST, FAKE_HOST6): the target is the argument equal to
#   MIERU_HOST or MIERU_HOST6; an IPv6 target needs -6 (else exit 1). Every TCP port is asked with
#   -p-, -p1-65535 or -p 1-65535 (0-65535 too). It prints nmap's normal output on stdout: a
#   '<port>/tcp  <state>  <service>' line per port shown, an extra closed port among them. So parse
#   the open ones from lines matching '^[0-9]+/tcp +open', not -oG.
# - Both fakes add their argv, tab-separated, as one line to $FAKE_DIR/calls; the test greps it.
set -euo pipefail

cd "$(dirname "$0")/.."
# shellcheck source=ops/testlib.sh
. ops/testlib.sh

readonly TL_NAME=security-check.test.sh TL_CRIT=5 TL_TAIL=20
readonly SCRIPT=ops/security-check.sh
readonly CADDYFILE=ops/caddy/Caddyfile
readonly RUN_ID=$RANDOM$RANDOM
# Documentation ranges: RFC 5737 and RFC 3849
readonly DOMAIN=sc$RUN_ID.example
readonly HOST=203.0.113.10
readonly HOST6=2001:db8::10
# The names the script prints, in no particular order
readonly CHECKS='dashboard-hsts dashboard-nosniff dashboard-referrer-policy dashboard-permissions-policy
dashboard-csp dashboard-no-server dashboard-no-via ingest-no-server ingest-no-via pjs-cors
pjs-cache-control pjs-no-csp pjs-no-set-cookie http-redirect unknown-host ports-ipv4'

unset MIERU_DOMAIN MIERU_HOST MIERU_HOST6 BASH_ENV ENV CDPATH CURL_HOME

WORK=$(mktemp -d)
trap 'rm -rf "$WORK"' EXIT
readonly FAKES=$WORK/fakes ONLY_CURL=$WORK/only-curl ONLY_NMAP=$WORK/only-nmap SYS=$WORK/sys

CSP=
CASE=
LAST_OUT=
STATUS=0
# A case's environment: empty means unset
C_DOMAIN=
C_HOST=
C_HOST6=
C_LOCAL=0
C_PATH=

tl_fail_run_extra() {
  printf '    the last calls the fakes saw:\n'
  tail -n 8 "$CASE/calls" | tr '\t' ' ' | cut -c 1-200 | sed 's/^/      /'
}

# The value of the one 'header Content-Security-Policy "..."' line: the dashboard's site block
read_csp() {
  awk 'index($0, "header Content-Security-Policy \"") {
         s = $0; sub(/^[^"]*"/, "", s); sub(/"[[:space:]]*$/, "", s); print s; n++ }
       END { if (n != 1) exit 1 }' "$CADDYFILE"
}

# Every command of PATH but curl and nmap, as links in one folder, so a case can lose either
make_sys_path() {
  local dir dirs entries
  mkdir "$SYS"
  IFS=: read -r -a dirs <<<"$PATH"
  (
    shopt -s nullglob
    for dir in "${dirs[@]}"; do
      [[ $dir == /* && -d $dir ]] || continue
      entries=("$dir"/*)
      # A folder with nothing to link is skipped: an empty glob would leave 'ln -s $SYS/', which
      # links $SYS itself into the cwd
      [[ ${#entries[@]} -gt 0 ]] || continue
      # The first folder of PATH wins, as in a lookup: ln skips a name already linked
      ln -s "${entries[@]}" "$SYS"/ 2>/dev/null || true
    done
  )
  rm -f "$SYS/curl" "$SYS/nmap"
  [[ -e $SYS/bash && -e $SYS/awk ]] || die "no bash or awk on PATH"
}

write_fakes() {
  mkdir "$FAKES" "$ONLY_CURL" "$ONLY_NMAP"
  cat >"$FAKES/curl" <<'EOF'
#!/usr/bin/env bash
# The fake curl: the contract is at the top of ops/security-check.test.sh
set -u
{ printf 'curl'; printf '\t%s' "$@"; printf '\n'; } >>"$FAKE_DIR/calls"
url= insecure=0 resolves=
while [[ $# -gt 0 ]]; do
  case $1 in
    -k | --insecure) insecure=1 ;;
    --resolve) shift; resolves="$resolves ${1-}" ;;
    --resolve=*) resolves="$resolves ${1#--resolve=}" ;;
    -o | -D | -w | -H | -X | -A | -e | -m | -u | -b | -c | -d | --output | --dump-header | --write-out | \
      --header | --request | --user-agent | --referer | --max-time | --connect-timeout | --retry | \
      --proto | --proto-redir | --max-redirs | --cacert | --data | --interface | --ipv4 | --ipv6) shift ;;
    http://* | https://*)
      [[ -z $url ]] || { printf 'fake curl: one URL per call\n' >&2; exit 2; }
      url=$1 ;;
    --*) ;;
    -*)
      if [[ $1 == *k* ]]; then insecure=1; fi
      case $1 in *[oDwHXAmeubcd]) shift ;; esac ;;
    *) printf 'fake curl: an argument outside the contract: %s\n' "$1" >&2; exit 2 ;;
  esac
  shift
done
[[ -n $url ]] || { printf 'fake curl: no URL\n' >&2; exit 2; }
case $url in
  https://*) scheme=https port=443 rest=${url#https://} ;;
  *) scheme=http port=80 rest=${url#http://} ;;
esac
hostport=${rest%%/*}
path=/
if [[ $rest == */* ]]; then path=/${rest#*/}; fi
host=${hostport%%:*}
if [[ $hostport == *:* ]]; then port=${hostport##*:}; fi
if [[ $port != 443 && $port != 80 ]]; then
  printf 'curl: (7) Failed to connect to %s port %s\n' "$host" "$port" >&2; exit 7
fi
known=0
if [[ $host == "$FAKE_DOMAIN" || $host == "in.$FAKE_DOMAIN" ]]; then known=1; fi
matched=
for entry in $resolves; do
  entry=${entry#+}
  if [[ ${entry%%:*} == "$host" ]]; then
    entry=${entry#*:}
    if [[ ${entry%%:*} == "$port" ]]; then matched=${entry#*:}; fi
  fi
done
matched=${matched#[}
matched=${matched%]}
if [[ -n $FAKE_HOST ]]; then
  if [[ -n $matched && $matched != "$FAKE_HOST" ]]; then
    printf 'curl: (7) Failed to connect to %s port %s\n' "$host" "$port" >&2; exit 7
  fi
  if [[ -z $matched && $known -eq 0 ]]; then
    printf 'curl: (6) Could not resolve host: %s\n' "$host" >&2; exit 6
  fi
fi
if [[ $scheme == https && $FAKE_LOCAL_CA == 1 && $insecure -eq 0 ]]; then
  printf 'curl: (60) SSL certificate problem: unable to get local issuer certificate\n' >&2; exit 60
fi
which=unknown
if [[ $known -eq 1 ]]; then
  which=dashboard
  if [[ $host == "in.$FAKE_DOMAIN" ]]; then which=ingest; fi
fi
file=$FAKE_DIR/resp/$scheme-$which
if [[ $(head -n 1 "$file") == CLOSED ]]; then
  if [[ $scheme == https ]]; then
    printf 'curl: (35) LibreSSL/3.3.6: error:1404B438:SSL routines:ST_CONNECT:tlsv1 alert internal error\n' >&2
    exit 35
  fi
  printf 'curl: (52) Empty reply from server\n' >&2
  exit 52
fi
awk -v hp="$host$path" '{ gsub(/@HOSTPATH@/, hp); printf "%s\r\n", $0 } END { printf "\r\n" }' "$file"
EOF

  cat >"$FAKES/nmap" <<'EOF'
#!/usr/bin/env bash
# The fake nmap: the contract is at the top of ops/security-check.test.sh
set -u
{ printf 'nmap'; printf '\t%s' "$@"; printf '\n'; } >>"$FAKE_DIR/calls"
six=0 target= addr=
for arg in "$@"; do
  if [[ $arg == -6 ]]; then six=1; fi
  if [[ -n $FAKE_HOST && $arg == "$FAKE_HOST" ]]; then target=4 addr=$arg; fi
  if [[ -n $FAKE_HOST6 && $arg == "$FAKE_HOST6" ]]; then target=6 addr=$arg; fi
done
[[ -n $target ]] || { printf 'fake nmap: no target it knows\n' >&2; exit 1; }
if [[ $target == 6 && $six -eq 0 ]]; then
  printf 'Failed to resolve "%s".\nWARNING: No targets were specified, so 0 hosts scanned.\n' "$addr" >&2
  exit 1
fi
printf 'Starting Nmap 7.95 ( https://nmap.org ) at 2026-12-26 12:00 UTC\n'
printf 'Nmap scan report for %s\nHost is up (0.031s latency).\n' "$addr"
printf 'Not shown: 65531 filtered tcp ports (no-response)\nPORT     STATE  SERVICE\n'
{
  for port in $(cat "$FAKE_DIR/ports$target"); do printf '%s open\n' "$port"; done
  printf '113 closed\n'
} | sort -n | while read -r port state; do
  case $port in
    22) svc=ssh ;; 80) svc=http ;; 443) svc=https ;; 113) svc=ident ;;
    5432) svc=postgresql ;; 8080) svc=http-proxy ;; *) svc=unknown ;;
  esac
  printf '%-8s %-6s %s\n' "$port/tcp" "$state" "$svc"
done
printf '\nNmap done: 1 IP address (1 host up) scanned in 98.12 seconds\n'
EOF
  chmod +x "$FAKES/curl" "$FAKES/nmap"
  ln -s "$FAKES/curl" "$ONLY_CURL/curl"
  ln -s "$FAKES/nmap" "$ONLY_NMAP/nmap"
}

# A healthy edge: its responses, 22, 80 and 443 open on both addresses, and the environment of a
# run against production without MIERU_HOST6
new_case() {
  CASE=$(mktemp -d "$WORK/case.XXXXXX")
  mkdir "$CASE/resp"
  : >"$CASE/calls"
  C_DOMAIN=$DOMAIN C_HOST=$HOST C_HOST6= C_LOCAL=0 C_PATH=$FAKES:$SYS
  printf '22 80 443\n' >"$CASE/ports4"
  printf '22 80 443\n' >"$CASE/ports6"
  cat >"$CASE/resp/https-dashboard" <<EOF
HTTP/2 200
cache-control: no-cache
content-security-policy: $CSP
content-type: text/html; charset=utf-8
etag: "d1a2b3c4"
last-modified: Sat, 26 Dec 2026 10:00:00 GMT
permissions-policy: camera=(), microphone=(), geolocation=()
referrer-policy: strict-origin-when-cross-origin
strict-transport-security: max-age=31536000; includeSubDomains
vary: Accept-Encoding
x-content-type-options: nosniff
content-length: 812
date: Sat, 26 Dec 2026 12:00:00 GMT
EOF
  cat >"$CASE/resp/https-ingest" <<'EOF'
HTTP/2 200
access-control-allow-origin: *
cache-control: public, max-age=86400
content-type: text/javascript; charset=utf-8
permissions-policy: camera=(), microphone=(), geolocation=()
referrer-policy: strict-origin-when-cross-origin
strict-transport-security: max-age=31536000; includeSubDomains
x-content-type-options: nosniff
content-length: 1012
date: Sat, 26 Dec 2026 12:00:00 GMT
EOF
  redirect_to https >"$CASE/resp/http-dashboard"
  redirect_to https >"$CASE/resp/http-ingest"
  printf 'CLOSED\n' >"$CASE/resp/https-unknown"
  printf 'CLOSED\n' >"$CASE/resp/http-unknown"
}

# <scheme>: Caddy's port-80 answer, to the same host and path on <scheme>
redirect_to() {
  printf 'HTTP/1.1 308 Permanent Redirect\nConnection: close\nLocation: %s://@HOSTPATH@\nServer: Caddy\nDate: Sat, 26 Dec 2026 12:00:00 GMT\nContent-Length: 0\n' "$1"
}

# <response> <name>: the response without that header, whatever its case
drop_header() {
  local file=$CASE/resp/$1
  awk -v n="$(printf '%s' "$2" | tr 'A-Z' 'a-z')" '{ h = tolower($0); if (index(h, n ":") != 1) print }' "$file" >"$file.new"
  mv "$file.new" "$file"
}

# <response> <line>: the response with one more header line
add_header() { printf '%s\n' "$2" >>"$CASE/resp/$1"; }

# [--local]: runs the script with the case's environment. Sets STATUS and LAST_OUT (stdout and
# stderr)
run_check() {
  LAST_OUT=$(mktemp "$CASE/out.XXXXXX")
  STATUS=0
  (
    if [[ -n $C_DOMAIN ]]; then export MIERU_DOMAIN=$C_DOMAIN; fi
    if [[ -n $C_HOST ]]; then export MIERU_HOST=$C_HOST; fi
    if [[ -n $C_HOST6 ]]; then export MIERU_HOST6=$C_HOST6; fi
    export PATH=$C_PATH FAKE_DIR=$CASE FAKE_DOMAIN=$DOMAIN FAKE_HOST=$C_HOST FAKE_HOST6=$C_HOST6
    export FAKE_LOCAL_CA=$C_LOCAL
    exec "$SCRIPT" "$@"
  ) </dev/null >"$LAST_OUT" 2>&1 || STATUS=$?
}

# The check names this case's run prints
expected_names() {
  local name
  for name in $CHECKS; do
    if [[ $C_LOCAL -eq 1 && $name == ports-* ]]; then continue; fi
    printf '%s\n' "$name"
  done
  if [[ $C_LOCAL -eq 0 && -n $C_HOST6 ]]; then printf 'ports-ipv6\n'; fi
}

# <what the run had> <the one check that fails, or ->: the status, exactly that FAIL line, one ok
# line for every other check, and no line for a check this run doesn't have
expect_checks() {
  local what=$1 failing=$2 want=0 names name n extra
  if [[ $failing != - ]]; then want=1; fi
  [[ $STATUS -eq $want ]] || fail_run "with $what it exited $STATUS, want $want"
  names=$(expected_names)
  n=$(grep -c '^FAIL - ' "$LAST_OUT" || true)
  if [[ $failing == - ]]; then
    [[ $n -eq 0 ]] || fail_run "with $what it printed $n FAIL lines, want none"
  else
    [[ $n -eq 1 ]] || fail_run "with $what it printed $n FAIL lines, want only 'FAIL - $failing: <why>'"
    grep -q "^FAIL - $failing: ." "$LAST_OUT" || fail_run "with $what it printed no line 'FAIL - $failing: <why>'"
  fi
  while IFS= read -r name; do
    if [[ $name == "$failing" ]]; then continue; fi
    n=$(grep -cE "^ok - $name([ :(]|\$)" "$LAST_OUT" || true)
    [[ $n -eq 1 ]] || fail_run "with $what it printed $n lines 'ok - $name', want 1"
  done <<<"$names"
  extra=$(sed -nE 's/^(ok|FAIL) - ([^ :(]+).*/\2/p' "$LAST_OUT" | grep -vxF "$names" | tr '\n' ' ' || true)
  [[ -z $extra ]] || fail_run "with $what it printed checks this run doesn't have: ${extra% }"
}

# <failing check> <what the run had>: a fresh run of the case, which must fail on that check only
expect_only() {
  run_check
  expect_checks "$2" "$1"
}

# The URL of each curl call, one per line
curl_urls() {
  awk -F'\t' '$1 == "curl" { for (i = 2; i <= NF; i++) if ($i ~ /^https?:\/\//) print $i }' "$CASE/calls"
}

# How many curl calls carry -k, --insecure, or a cluster of short flags holding k
curl_calls_with_k() {
  awk -F'\t' '$1 == "curl" {
      for (i = 2; i <= NF; i++)
        if ($i == "-k" || $i == "--insecure" || ($i ~ /^-[A-Za-z]+$/ && $i ~ /k/)) { n++; break } }
    END { print n + 0 }' "$CASE/calls"
}
count_calls() { awk -F'\t' -v c="$1" '$1 == c { n++ } END { print n + 0 }' "$CASE/calls"; }

# True when a curl call asks https:// of a host that is neither the dashboard nor ingest, with a
# --resolve of that host's port 443 to <addr>
unknown_host_resolved_to() {
  awk -F'\t' -v d="$DOMAIN" -v ip="$1" '
    $1 != "curl" { next }
    { url = ""; res = ""
      for (i = 2; i <= NF; i++) {
        if ($i ~ /^https:\/\//) url = $i
        if ($i == "--resolve" && i < NF) res = res " " $(i + 1)
        else if ($i ~ /^--resolve=/) res = res " " substr($i, 11)
      }
      if (url == "") next
      h = url; sub(/^https:\/\//, "", h); sub(/[\/:].*$/, "", h)
      if (h == d || h == "in." d) next
      n = split(res, r, " ")
      for (j = 1; j <= n; j++) { e = r[j]; sub(/^\+/, "", e); if (e == h ":443:" ip || e == h ":443:[" ip "]") found = 1 }
    }
    END { exit !found }' "$CASE/calls"
}

# <addr> [-6]: true when one nmap call names <addr>, asks every TCP port, and has -6 exactly when
# the second argument is given
nmap_scanned() {
  awk -F'\t' -v a="$1" -v want6="${2:+1}" '
    $1 != "nmap" { next }
    { named = 0; full = 0; six = 0
      for (i = 2; i <= NF; i++) {
        if ($i == a) named = 1
        if ($i == "-6") six = 1
        if ($i == "-p-" || $i ~ /^-p[01]-65535$/ || ($i == "-p" && $(i + 1) ~ /^[01]-65535$/)) full = 1
      }
      if (named && full && six == (want6 == "1")) n++
    }
    END { exit n != 1 }' "$CASE/calls"
}

test_healthy_edge_passes() {
  local k
  start "a healthy edge, without MIERU_HOST6: an ok line per check, exit 0, one IPv4 scan of every TCP port and no IPv6 one"
  new_case
  run_check
  expect_checks "a healthy edge" -
  curl_urls | grep -qE "^https://$DOMAIN(/|\$)" || fail_run "no curl call asked https://$DOMAIN/"
  curl_urls | grep -qxF "https://in.$DOMAIN/js/p.js" || fail_run "no curl call asked https://in.$DOMAIN/js/p.js"
  curl_urls | grep -qE "^http://$DOMAIN(/|\$)" || fail_run "no curl call asked http://$DOMAIN/"
  unknown_host_resolved_to "$HOST" ||
    fail_run "no curl call asked https:// of another host with --resolve <that host>:443:$HOST: an unknown host must be asked of the server itself"
  k=$(curl_calls_with_k)
  [[ $k -eq 0 ]] || fail_run "$k curl calls carry -k without --local: production's certificates must be verified"
  [[ $(count_calls nmap) -eq 1 ]] || fail_run "nmap ran $(count_calls nmap) times without MIERU_HOST6, want once"
  nmap_scanned "$HOST" || fail_run "the nmap call doesn't scan every TCP port (-p-) of $HOST without -6"
  pass
}

test_missing_hsts_fails() {
  start "a dashboard without Strict-Transport-Security, or with another value, fails dashboard-hsts only"
  new_case
  drop_header https-dashboard Strict-Transport-Security
  expect_only dashboard-hsts "no HSTS on the dashboard"
  add_header https-dashboard "strict-transport-security: max-age=60"
  expect_only dashboard-hsts "HSTS max-age=60 without includeSubDomains"
  pass
}

test_missing_nosniff_fails() {
  start "a dashboard without X-Content-Type-Options: nosniff fails dashboard-nosniff only"
  new_case
  drop_header https-dashboard X-Content-Type-Options
  expect_only dashboard-nosniff "no nosniff on the dashboard"
  pass
}

test_missing_referrer_policy_fails() {
  start "a dashboard without Referrer-Policy, or with another value, fails dashboard-referrer-policy only"
  new_case
  drop_header https-dashboard Referrer-Policy
  expect_only dashboard-referrer-policy "no Referrer-Policy on the dashboard"
  add_header https-dashboard "referrer-policy: unsafe-url"
  expect_only dashboard-referrer-policy "Referrer-Policy: unsafe-url on the dashboard"
  pass
}

test_missing_permissions_policy_fails() {
  start "a dashboard without Permissions-Policy, or with another value, fails dashboard-permissions-policy only"
  new_case
  drop_header https-dashboard Permissions-Policy
  expect_only dashboard-permissions-policy "no Permissions-Policy on the dashboard"
  add_header https-dashboard "permissions-policy: camera=*"
  expect_only dashboard-permissions-policy "Permissions-Policy: camera=* on the dashboard"
  pass
}

test_csp_unlike_caddyfile_fails() {
  start "a dashboard CSP unlike the Caddyfile's, or none, fails dashboard-csp only"
  new_case
  drop_header https-dashboard Content-Security-Policy
  add_header https-dashboard "content-security-policy: $(printf '%s\n' "$CSP" | sed "s/script-src 'self'/script-src 'self' 'unsafe-eval'/")"
  grep -qF "'unsafe-eval'" "$CASE/resp/https-dashboard" || die "the Caddyfile's CSP has no script-src 'self' to change"
  expect_only dashboard-csp "a CSP with 'unsafe-eval' added"
  drop_header https-dashboard Content-Security-Policy
  expect_only dashboard-csp "no CSP on the dashboard"
  pass
}

test_server_header_fails_on_each_host() {
  start "a Server header fails dashboard-no-server on the dashboard and ingest-no-server on ingest, only those"
  new_case
  add_header https-dashboard "server: Caddy"
  expect_only dashboard-no-server "Server: Caddy on the dashboard"
  new_case
  add_header https-ingest "server: Caddy"
  expect_only ingest-no-server "Server: Caddy on ingest"
  pass
}

test_via_header_fails_on_each_host() {
  start "a Via header fails dashboard-no-via on the dashboard and ingest-no-via on ingest, only those"
  new_case
  add_header https-dashboard "via: 1.1 Caddy"
  expect_only dashboard-no-via "Via on the dashboard"
  new_case
  add_header https-ingest "via: 1.1 Caddy"
  expect_only ingest-no-via "Via on ingest"
  pass
}

test_pjs_without_cors_fails() {
  start "p.js without Access-Control-Allow-Origin: *, or with another origin, fails pjs-cors only"
  new_case
  drop_header https-ingest Access-Control-Allow-Origin
  expect_only pjs-cors "no Access-Control-Allow-Origin on p.js"
  add_header https-ingest "access-control-allow-origin: https://$DOMAIN"
  expect_only pjs-cors "Access-Control-Allow-Origin: https://$DOMAIN on p.js"
  pass
}

test_pjs_wrong_cache_control_fails() {
  start "p.js with a Cache-Control other than 'public, max-age=86400' fails pjs-cache-control only"
  new_case
  drop_header https-ingest Cache-Control
  add_header https-ingest "cache-control: no-cache"
  expect_only pjs-cache-control "Cache-Control: no-cache on p.js"
  pass
}

test_pjs_with_csp_fails() {
  start "p.js carrying a Content-Security-Policy fails pjs-no-csp only"
  new_case
  add_header https-ingest "content-security-policy: default-src 'self'"
  expect_only pjs-no-csp "a CSP on p.js"
  pass
}

test_pjs_with_set_cookie_fails() {
  start "p.js carrying Set-Cookie fails pjs-no-set-cookie only"
  new_case
  add_header https-ingest "set-cookie: sid=abc; Path=/; HttpOnly"
  expect_only pjs-no-set-cookie "Set-Cookie on p.js"
  pass
}

test_http_without_redirect_fails() {
  start "http:// answering 200, or redirecting to http://, fails http-redirect only"
  new_case
  printf 'HTTP/1.1 200 OK\nContent-Type: text/html; charset=utf-8\nServer: Caddy\nContent-Length: 812\n' >"$CASE/resp/http-dashboard"
  cp "$CASE/resp/http-dashboard" "$CASE/resp/http-ingest"
  expect_only http-redirect "http:// answering 200"
  redirect_to http >"$CASE/resp/http-dashboard"
  cp "$CASE/resp/http-dashboard" "$CASE/resp/http-ingest"
  expect_only http-redirect "http:// redirecting to http://"
  pass
}

test_unknown_host_answered_fails() {
  start "an unknown host getting an answer instead of a closed connection fails unknown-host only"
  new_case
  printf 'HTTP/2 200\ncontent-type: text/html; charset=utf-8\ncontent-length: 12\n' >"$CASE/resp/https-unknown"
  expect_only unknown-host "an unknown host answered 200"
  pass
}

test_extra_open_port_fails() {
  start "nmap finding 5432 open beside 22, 80 and 443 fails ports-ipv4 only"
  new_case
  printf '22 80 443 5432\n' >"$CASE/ports4"
  expect_only ports-ipv4 "5432 open"
  pass
}

test_missing_open_port_fails() {
  start "nmap finding 80 not open fails ports-ipv4 only"
  new_case
  printf '22 443\n' >"$CASE/ports4"
  expect_only ports-ipv4 "only 22 and 443 open"
  pass
}

test_ipv6_scanned_when_host6_set() {
  start "with MIERU_HOST6 set, nmap -6 scans every TCP port of it too and ports-ipv6 is ok"
  new_case
  C_HOST6=$HOST6
  run_check
  expect_checks "MIERU_HOST6 set" -
  [[ $(count_calls nmap) -eq 2 ]] || fail_run "nmap ran $(count_calls nmap) times with MIERU_HOST6, want twice"
  nmap_scanned "$HOST" || fail_run "no nmap call scans every TCP port (-p-) of $HOST without -6"
  nmap_scanned "$HOST6" -6 || fail_run "no nmap call scans every TCP port (-p-) of $HOST6 with -6"
  pass
}

test_ipv6_extra_port_fails() {
  start "with MIERU_HOST6 set, 8080 open on it fails ports-ipv6 only"
  new_case
  C_HOST6=$HOST6
  printf '22 80 443 8080\n' >"$CASE/ports6"
  expect_only ports-ipv6 "8080 open on MIERU_HOST6"
  pass
}

test_local_adds_k_and_skips_scan() {
  local total k
  start "--local without MIERU_HOST: every curl call has -k, nmap never runs, no ports line, exit 0"
  new_case
  C_HOST= C_LOCAL=1
  run_check --local
  expect_checks "--local on a healthy edge" -
  [[ $(count_calls nmap) -eq 0 ]] || fail_run "nmap ran $(count_calls nmap) times with --local, want never"
  total=$(count_calls curl)
  k=$(curl_calls_with_k)
  [[ $total -gt 0 && $k -eq $total ]] || fail_run "$k of $total curl calls carry -k with --local, want all"
  pass
}

# <what is missing> <name the output must hold>: exit 2, that name printed, neither fake called
expect_cannot_run() {
  [[ $STATUS -eq 2 ]] || fail_run "with $1 it exited $STATUS, want 2"
  grep -qF "$2" "$LAST_OUT" || fail_run "with $1 it didn't name $2"
  [[ ! -s $CASE/calls ]] || fail_run "with $1 it still called $(cut -f 1 "$CASE/calls" | sort -u | tr '\n' ' ')"
}

test_missing_domain_exits_2() {
  start "without MIERU_DOMAIN it exits 2 naming it, with or without --local, and calls nothing"
  new_case
  C_DOMAIN=
  run_check
  expect_cannot_run "no MIERU_DOMAIN" MIERU_DOMAIN
  C_HOST= C_LOCAL=1
  run_check --local
  expect_cannot_run "no MIERU_DOMAIN and --local" MIERU_DOMAIN
  pass
}

test_missing_host_without_local_exits_2() {
  start "without MIERU_HOST and without --local it exits 2 naming it and calls nothing"
  new_case
  C_HOST=
  run_check
  expect_cannot_run "no MIERU_HOST" MIERU_HOST
  pass
}

test_no_curl_exits_2() {
  start "with no curl on PATH it exits 2 naming curl and calls nothing"
  new_case
  C_PATH=$ONLY_NMAP:$SYS
  run_check
  expect_cannot_run "no curl on PATH" curl
  pass
}

test_no_nmap_exits_2() {
  start "with no nmap on PATH, without --local, it exits 2 naming nmap and calls nothing"
  new_case
  C_PATH=$ONLY_CURL:$SYS
  run_check
  expect_cannot_run "no nmap on PATH" nmap
  pass
}

main() {
  [[ $# -eq 0 ]] || { printf 'usage: ops/security-check.test.sh\n' >&2; exit 2; }
  [[ -f $CADDYFILE ]] || die "no $CADDYFILE"
  CSP=$(read_csp) || die "$CADDYFILE has no single 'header Content-Security-Policy \"...\"' line"
  [[ $CSP == *default-src* ]] || die "the CSP read from $CADDYFILE has no default-src"
  readonly CSP
  make_sys_path
  write_fakes
  tl_run_checks test_healthy_edge_passes test_missing_hsts_fails test_missing_nosniff_fails \
    test_missing_referrer_policy_fails test_missing_permissions_policy_fails test_csp_unlike_caddyfile_fails \
    test_server_header_fails_on_each_host test_via_header_fails_on_each_host test_pjs_without_cors_fails \
    test_pjs_wrong_cache_control_fails test_pjs_with_csp_fails test_pjs_with_set_cookie_fails \
    test_http_without_redirect_fails test_unknown_host_answered_fails test_extra_open_port_fails \
    test_missing_open_port_fails test_ipv6_scanned_when_host6_set test_ipv6_extra_port_fails \
    test_local_adds_k_and_skips_scan test_missing_domain_exits_2 test_missing_host_without_local_exits_2 \
    test_no_curl_exits_2 test_no_nmap_exits_2
}

main "$@"
