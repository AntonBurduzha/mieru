# shellcheck shell=bash
# Sourced by the shell tests after they cd to the repository root. Each test sets TL_NAME (its file
# name, for die and the runner's last line), and as needed:
#   TL_CRIT  the criterion of a one-argument start
#   TL_TAIL  how many lines of the output fail_run shows (10 by default)
#   TL_OUT   the name of the variable that holds the last run's output file (LAST_OUT by default)
# fail_run pipes that output through the test's own redact when it defines one, and then calls
# tl_fail_run_extra when it defines that. fail and fail_run touch $WORK/reported when WORK is set,
# so tl_run_checks tells a reported failure from a failing command.
# macOS ships bash 3.2: no associative arrays or mapfile, and no "${array[@]}" that may be empty.

TL_CHECK=
TL_CHECK_CRIT=
TL_PASSED=0

die() { printf '%s: could not run: %s\n' "$TL_NAME" "$*" >&2; exit 2; }

# start [CRIT] CHECK
start() {
  if [[ $# -ge 2 ]]; then
    TL_CHECK_CRIT=$1
    shift
  else
    TL_CHECK_CRIT=$TL_CRIT
  fi
  TL_CHECK=$1
}

pass() {
  printf 'ok - criterion %s: %s\n' "$TL_CHECK_CRIT" "$TL_CHECK"
  TL_PASSED=$((TL_PASSED + 1))
}

tl_reported() {
  if [[ -n ${WORK:-} ]]; then : >"$WORK/reported"; fi
}

fail() {
  printf 'not ok - criterion %s: %s\n    %s\n' "$TL_CHECK_CRIT" "$TL_CHECK" "$*"
  tl_reported
  exit 1
}

fail_run() {
  local tail_lines=${TL_TAIL:-10} out_var=${TL_OUT:-LAST_OUT}
  printf 'not ok - criterion %s: %s\n    %s\n    its output, last %s lines:\n' \
    "$TL_CHECK_CRIT" "$TL_CHECK" "$*" "$tail_lines"
  if declare -F redact >/dev/null; then
    tail -n "$tail_lines" "${!out_var}" | redact | sed 's/^/      /'
  else
    tail -n "$tail_lines" "${!out_var}" | sed 's/^/      /'
  fi
  if declare -F tl_fail_run_extra >/dev/null; then tl_fail_run_extra; fi
  tl_reported
  exit 1
}

count_lines() { printf '%s\n' "$1" | awk 'NF' | wc -l | tr -d ' '; }

# stdin with each non-empty line of the file PATTERNS, as a fixed string, replaced by <value>
tl_redact_file() {
  awk 'FILENAME == ARGV[1] { if (length($0)) s[++n] = $0; next }
       { for (i = 1; i <= n; i++) while ((p = index($0, s[i])) > 0) $0 = substr($0, 1, p - 1) "<value>" substr($0, p + length(s[i])); print }' \
    "$1" -
}

# The store's names as the spec defines them: server.env.example's but the lines deploy.sh sets,
# plus the token
tl_store_names() {
  awk -F= '
    /^[A-Za-z_][A-Za-z0-9_]*=/ && $1 != "MIERU_TAG" && $1 != "MIERU_ALLOY_CONFIG" && $1 != "MIERU_CLICKHOUSE_CONFIG" { print $1 }
    END { print "GRAFANA_CLOUD_TOKEN" }' ops/server.env.example | LC_ALL=C sort -u
}

# Runs each check in a subshell of its own, so a failure ends that check only
tl_run_checks() {
  local check status failed=0 total=0
  for check in "$@"; do
    total=$((total + 1))
    rm -f "$WORK/reported"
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
    printf '%s: %d of %d checks failed\n' "$TL_NAME" "$failed" "$total"
    exit 1
  fi
  printf '%s: all %d checks passed\n' "$TL_NAME" "$total"
}
