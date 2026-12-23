#!/usr/bin/env bash
# Runs the standard checks of each app quietly: one line for a step that passes, and for a
# step that fails its first 40 lines of errors and the path of its full log. The commands
# are those of CLAUDE.md "Commands"; CI runs them on its own, with full output.
#
#   scripts/check.sh                   the apps the branch changes (git diff main, untracked files)
#   scripts/check.sh backend web       the apps named: backend, web, tracker, or all
#   scripts/check.sh --full backend    also the slow checks CI runs: the backend's pipeline test,
#                                      the web build with its size budgets, the web journeys and
#                                      screenshot tests
#
# The full logs go to .check/ (gitignored). Exit 0 when every step passed, 1 when one failed,
# 2 on a usage error.

set -uo pipefail

MAX_LINES=40

root=$(git rev-parse --show-toplevel) || exit 2
cd "$root" || exit 2
logs=.check
mkdir -p "$logs"

full=0
apps=""
for arg in "$@"; do
  case $arg in
    --full) full=1 ;;
    backend | web | tracker) apps="$apps $arg" ;;
    all) apps="$apps backend web tracker" ;;
    -h | --help) sed -n '2,13p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
    *) echo "unknown argument: $arg (expected backend, web, tracker, all or --full)" >&2; exit 2 ;;
  esac
done

if [ -z "$apps" ]; then
  apps=$({ git diff --name-only main 2>/dev/null; git ls-files --others --exclude-standard; } \
    | sed -nE 's#^apps/(backend|web|tracker)/.*#\1#p' | sort -u | tr '\n' ' ')
  if [ -z "$apps" ]; then
    echo "No app changed against main, so nothing to check. Name one: scripts/check.sh backend"
    exit 0
  fi
fi

passed=0
failed=0

summary() {
  case $1 in
    pytest) grep -E '[0-9]+ (passed|failed|errors?|deselected)' "$2" | tail -n 1 | sed -E 's/^=+ //; s/ =+$//' ;;
    vitest) grep -E '^ *Tests +[0-9]' "$2" | tail -n 1 | sed -E 's/^ +//; s/ +/ /g' ;;
    playwright) grep -E '^ *[0-9]+ passed' "$2" | tail -n 1 | sed -E 's/^ +//' ;;
    tracker) printf '%s; ' "$(grep -m 1 'gzipped' "$2")"; summary playwright "$2" ;;
    size) grep -E '^(ok|OVER) ' "$2" | sed -E 's/^(ok|OVER) +//; s/ gzipped \(budget ([0-9.]+ KB)\)/ of \1/' | paste -sd ';' - | sed 's/;/; /g' ;;
    last) grep -v '^ *$' "$2" | tail -n 1 ;;
    *) ;;
  esac
}

# The lines a failing step prints, worst first; the caller keeps the first MAX_LINES.
errors() {
  local found=""
  case $1 in
    pytest) found=$({ grep -E '^(FAILED|ERROR) ' "$2"; awk '/^=+ (FAILURES|ERRORS) =+$/ {p = 1} /short test summary info/ {p = 0} p' "$2"; }) ;;
    vitest) found=$(awk '/Failed Tests|Unhandled Errors|^ *FAIL / {p = 1} p; p && /^ +Tests +[0-9]/ {exit}' "$2") ;;
    playwright | tracker) found=$(awk '/^ +[0-9]+\) / {p = 1} p' "$2") ;;
    size) found=$(grep -E '^OVER ' "$2") ;;
  esac
  # Type checkers, linters and anything unexpected: the whole log.
  [ -n "$found" ] || found=$(cat "$2")
  # Blank lines and pnpm's own lines carry nothing.
  printf '%s\n' "$found" | grep -vE '^[[:space:]]*$|^\$ |^> |ELIFECYCLE|ERR_PNPM'
}

# step <app> <name> <filter> <command...>
step() {
  local app=$1 name=$2 filter=$3
  shift 3
  local log="$logs/$app-$(printf '%s' "$name" | tr ' /' '--').log"
  local start=$SECONDS
  "$@" >"$log" 2>&1
  local code=$?
  local secs=$((SECONDS - start))
  if [ "$code" -eq 0 ]; then
    passed=$((passed + 1))
    printf '  ok    %-18s %4ss  %s\n' "$name" "$secs" "$(summary "$filter" "$log")"
  else
    failed=$((failed + 1))
    printf '  FAIL  %-18s %4ss  exit %s, full log: %s\n' "$name" "$secs" "$code" "$log"
    local lines
    lines=$(errors "$filter" "$log")
    printf '%s\n' "$lines" | head -n "$MAX_LINES" | sed 's/^/        /'
    local total
    total=$(printf '%s\n' "$lines" | wc -l | tr -d ' ')
    [ "$total" -gt "$MAX_LINES" ] && echo "        ... $((total - MAX_LINES)) more lines in $log"
  fi
}

# The integration and end-to-end tests need Postgres, Redis and ClickHouse from compose.
services_up() {
  [ "$(docker compose ps --status running --services 2>/dev/null | grep -cE '^(postgres|redis|clickhouse)$')" -eq 3 ]
}

no_services() {
  failed=$((failed + 1))
  printf '  FAIL  %-18s       Postgres, Redis or ClickHouse is down: docker compose up -d\n' "$1"
}

for app in $apps; do
  echo "$app"
  case $app in
    backend)
      step backend "ruff check" last uv run --directory apps/backend ruff check --output-format concise .
      step backend "ruff format" last uv run --directory apps/backend ruff format --check .
      step backend mypy last uv run --directory apps/backend mypy src tests
      if services_up; then
        step backend pytest pytest uv run --directory apps/backend pytest -q --tb=short --no-header
        [ "$full" -eq 1 ] && step backend "pytest e2e" pytest uv run --directory apps/backend pytest -m e2e -q --tb=short --no-header
      else
        no_services pytest
      fi
      ;;
    web)
      step web typecheck none pnpm --dir apps/web typecheck
      step web lint none pnpm --dir apps/web lint
      step web vitest vitest pnpm --dir apps/web test --reporter=dot
      if [ "$full" -eq 1 ]; then
        step web "build and size" size sh -c 'pnpm --dir apps/web build:dist && pnpm --dir apps/web size'
        if services_up; then
          step web journeys playwright pnpm --dir apps/web test:e2e --reporter=dot
        else
          no_services journeys
        fi
        # Docker's pinned Playwright image renders them; the api is mocked, so no services
        step web screenshots playwright pnpm --dir apps/web test:visual --reporter=dot
      fi
      ;;
    tracker)
      step tracker "build and tests" tracker pnpm --dir apps/tracker test --reporter=dot
      ;;
  esac
done

echo "checks: $passed ok, $failed failed"
[ "$failed" -eq 0 ]
