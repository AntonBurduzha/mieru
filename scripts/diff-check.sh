#!/usr/bin/env bash
# What a branch changes, without the diff itself: every changed file with its line counts,
# the ones a task's spec doesn't allow, and, in test files only, the lines a change to tests
# must explain (a removed test or assertion, a new skip). A moved file prints as
# `R  <change> <old> -> <new>`: its scope covers both paths, and its test lines compare the old
# path with the new. For the verifier's scope and test-integrity checks, and for a look before a push.
#
#   scripts/diff-check.sh                                 against main
#   scripts/diff-check.sh --spec docs/tasks/T22-x.md      also the spec's allowed files
#   scripts/diff-check.sh --spec <spec> <base>            against another commit
#
# Exit 0 when scope and test integrity are clean, 1 when something needs a look, 2 on a
# usage error. A flagged line isn't a failure by itself: the spec's Notes may explain it.

set -uo pipefail
set -f # paths and patterns are never expanded against the disk

MAX_LINES=40

root=$(git rev-parse --show-toplevel) || exit 2
cd "$root" || exit 2

spec=""
base=main
while [ $# -gt 0 ]; do
  case $1 in
    --spec) spec=${2:-}; shift 2 ;;
    -h | --help) sed -n '2,13p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
    -*) echo "unknown option: $1" >&2; exit 2 ;;
    *) base=$1; shift ;;
  esac
done
[ -n "$spec" ] && [ ! -f "$spec" ] && { echo "no such spec: $spec" >&2; exit 2; }
git rev-parse --verify --quiet "$base^{commit}" >/dev/null || { echo "no such commit: $base" >&2; exit 2; }

TESTS='(^|/)tests?/|(^|/)e2e/|\.(test|spec)\.[jt]sx?$|conftest\.py$|\.test\.sh$'
# The file names the runners collect: pytest's default python_files, Vitest's and Playwright's
# *.test.* and *.spec.*, and the shell tests. A helper in a test folder doesn't match
TEST_NAME='(^|/)(test_[^/]*|[^/]*_test)\.py$|\.(test|spec)\.[cm]?[jt]sx?$|\.test\.sh$'
SKIP='pytest\.mark\.(skip|skipif|xfail)|pytest\.(skip|xfail)\(|\.(skip|only|todo|fixme)\(|(^|[^[:alnum:]_])(xit|xdescribe|fit|fdescribe)\('

# The allowed files of the spec as shell patterns, one per line. A name without a slash
# continues the folder of the path before it on the same line (`ui/popover.tsx`, `calendar.tsx`),
# a folder ending in / covers everything under it, and a trailing "(x)" means with or without it.
allowed_patterns() {
  printf '%s\n' "$spec" docs/roadmap.md docs/features.json
  awk '/Files allowed to change/ {p = 1; next} p && /^#/ {exit} p' "$spec" | while IFS= read -r line; do
    dir=""
    for token in $(printf '%s\n' "$line" | grep -oE '`[^`]+`' | tr -d '`' | tr ' ' '\n'); do
      case $token in
        */*) path=$token; dir=${token%/*} ;;
        *.*) [ -n "$dir" ] && path="$dir/$token" || path=$token ;;
        *) continue ;;
      esac
      case $path in */) path="$path*" ;; esac
      case $path in
        *"(x)") printf '%s\n%s\n' "${path%(x)}" "${path%(x)}x" ;;
        *) printf '%s\n' "$path" ;;
      esac
    done
  done
}

# A rename prints as R<score>, old path, new path. Git pairs it only when the new path is tracked.
files=$(git diff -M --name-status "$base"; git ls-files --others --exclude-standard | sed 's/^/??	/')
if [ -z "$files" ]; then
  echo "No change against $base."
  exit 0
fi

patterns=""
[ -n "$spec" ] && patterns=$(allowed_patterns)

allowed() {
  local f=$1 p
  while IFS= read -r p; do
    [ -n "$p" ] || continue
    # shellcheck disable=SC2053 # the pattern is meant to match as a glob
    [[ $f == $p ]] && return 0
  done <<<"$patterns"
  return 1
}

total=$(printf '%s\n' "$files" | wc -l | tr -d ' ')
# One line per file, added, removed, path; -z prints a rename as an empty path, then old and new
counts=$(git diff -M --numstat -z "$base" | tr '\0' '\n' | awk -F'\t' '
  pending == 1 {pending = 2; next}
  pending == 2 {print counts "\t" $0; pending = 0; next}
  /\t$/ {counts = $1 "\t" $2; pending = 1; next}
  {print}')
echo "Changed against $base: $total files"
outside=""
while IFS=$'\t' read -r status file new; do
  if [ "$status" = "??" ]; then
    change="+$(wc -l <"$file" 2>/dev/null | tr -d ' ')"
  else
    change=$(printf '%s\n' "$counts" | awk -F'\t' -v f="${new:-$file}" '$3 == f {print "+" $1 " -" $2}')
  fi
  mark=""
  if [ -n "$spec" ]; then
    for path in "$file" ${new:+"$new"}; do
      allowed "$path" && continue
      mark="  << not in the spec's allowed files"
      outside="$outside $path"
    done
  fi
  case $status in R*) status=R; file="$file -> $new" ;; esac
  printf '  %-2s %-12s %s%s\n' "$status" "$change" "$file" "$mark"
done <<<"$files"

flags=0
if [ -n "$spec" ]; then
  if [ -z "$outside" ]; then
    echo "Scope: clean"
  else
    echo "Scope: $(printf '%s\n' $outside | wc -l | tr -d ' ') files outside the allowed list (marked above)"
    flags=1
  fi
fi

deleted=$(
  printf '%s\n' "$files" | awk -F'\t' '$1 == "D"' | cut -f2 | grep -E "$TESTS"
  # A test renamed to a name the runner doesn't collect, even inside a test folder
  printf '%s\n' "$files" | awk -F'\t' '$1 ~ /^R/ {print $2 "\t" $3}' | while IFS=$'\t' read -r old new; do
    printf '%s\n' "$old" | grep -qE "$TEST_NAME" && ! printf '%s\n' "$new" | grep -qE "$TEST_NAME" && printf '%s\n' "$old"
  done
)
tests_changed=$(
  printf '%s\n' "$files" | awk -F'\t' '$1 == "M"' | cut -f2 | grep -E "$TESTS"
  # Both paths of a move, so the diff below pairs them and compares the old file with the new
  printf '%s\n' "$files" | awk -F'\t' '$1 ~ /^R/ {print $2 "\t" $3}' | while IFS=$'\t' read -r old new; do
    printf '%s\n%s\n' "$old" "$new" | grep -qE "$TESTS" && printf '%s\n%s\n' "$old" "$new"
  done
)
tests_new=$(printf '%s\n' "$files" | awk -F'\t' '$1 == "A" || $1 == "??"' | cut -f2 | grep -E "$TESTS")

found=$(
  for f in $deleted; do echo "deleted test file: $f"; done
  if [ -n "$tests_changed" ]; then
    # The pattern goes through the environment: awk -v would eat its backslashes.
    # shellcheck disable=SC2086 # one path per word
    git diff -M -U0 "$base" -- $tests_changed | SKIP=$SKIP awk '
      /^\+\+\+ b\// {file = substr($0, 7); next}
      /^--- / {next}
      /^@@ / {split($3, a, ","); line = substr(a[1], 2) + 0; next}
      /^-/ {
        text = substr($0, 2)
        # A shell test: start opens a test, fail and fail_run assert
        if (file ~ /\.test\.sh$/) {
          if (text ~ /^[[:space:]]*start[[:space:]]/) print "removed test:      " file ":" line ": " text
          else if (text ~ /(^|[^[:alnum:]_-])fail(_run)?([[:space:]]|$)/) print "removed assertion: " file ":" line ": " text
        }
        else if (text ~ /^[[:space:]]*(async[[:space:]]+)?def test_|^[[:space:]]*(it|test|describe)(\.each\([^)]*\))?\(/) print "removed test:      " file ":" line ": " text
        else if (text ~ /(^|[^[:alnum:]_])(assert[[:space:]]|expect\()/) print "removed assertion: " file ":" line ": " text
        next
      }
      /^\+/ {
        text = substr($0, 2)
        if (text ~ ENVIRON["SKIP"]) print "new skip:          " file ":" line ": " text
        line++
      }' || echo "the test-integrity scan failed: check the test files' diff by hand"
  fi
  for f in $tests_new; do
    grep -nE "$SKIP" "$f" | sed "s#^\([0-9]*\):#new skip:          $f:\1: #"
    [ "${PIPESTATUS[0]}" -le 1 ] || echo "the test-integrity scan failed on $f: check it by hand"
  done
)

if [ -z "$found" ]; then
  echo "Test integrity: clean"
else
  n=$(printf '%s\n' "$found" | wc -l | tr -d ' ')
  echo "Test integrity: $n lines to explain (a removed assertion may only have moved: check its file)"
  printf '%s\n' "$found" | cut -c1-200 | head -n "$MAX_LINES" | sed 's/^/  /'
  [ "$n" -gt "$MAX_LINES" ] && echo "  ... $((n - MAX_LINES)) more"
  flags=1
fi

exit "$flags"
