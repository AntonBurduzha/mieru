#!/usr/bin/env bash
# Runs scripts/diff-check.sh over throwaway git repos. Each check builds a fresh repo with a copy
# of diff-check.sh and a few test files committed on main, changes them on a branch the way a
# builder would (git mv, an edit, a new or deleted file), runs the copy and reads its output.
# No global or system git config reaches the repos. Works with the bash 3.2 of macOS
set -euo pipefail

cd "$(dirname "$0")/.."

readonly SCRIPT=$PWD/scripts/diff-check.sh

WORK=$(mktemp -d)
trap 'rm -rf "$WORK"' EXIT

# The repos see only what the checks set
unset GIT_DIR GIT_WORK_TREE GIT_INDEX_FILE GIT_OBJECT_DIRECTORY GIT_CONFIG GIT_CONFIG_PARAMETERS CDPATH
export GIT_CONFIG_GLOBAL=/dev/null GIT_CONFIG_NOSYSTEM=1
export GIT_AUTHOR_NAME=test GIT_AUTHOR_EMAIL=test@example.com
export GIT_COMMITTER_NAME=test GIT_COMMITTER_EMAIL=test@example.com

CHECK=
CRITERION=
REPO=
OUT=
STATUS=0

die() { printf 'diff-check.test.sh: could not run: %s\n' "$*" >&2; exit 2; }
start() { CRITERION=$1; CHECK=$2; }
pass() { printf 'ok - criterion %s: %s\n' "$CRITERION" "$CHECK"; }
fail() {
  printf 'not ok - criterion %s: %s\n    %s\n' "$CRITERION" "$CHECK" "$*"
  : >"$WORK/reported"
  exit 1
}
fail_run() {
  printf 'not ok - criterion %s: %s\n    %s\n    its output, last 15 lines:\n' "$CRITERION" "$CHECK" "$*"
  tail -n 15 "$OUT" | sed 's/^/      /'
  : >"$WORK/reported"
  exit 1
}

# A vitest file: two tests, three assertions
write_vitest_file() {
  mkdir -p "$(dirname "$1")"
  cat >"$1" <<'EOF'
import { describe, expect, it } from 'vitest'
import { sum } from './sum'

describe('sum', () => {
  it('adds two numbers', () => {
    expect(sum(1, 2)).toBe(3)
  })

  it('adds zero', () => {
    expect(sum(2, 0)).toBe(2)
    expect(sum(0, 0)).toBe(0)
  })
})
EOF
}

# A shell test in the style of ops/*.test.sh: start, fail, fail_run, pass
write_shell_test() {
  mkdir -p "$(dirname "$1")"
  cat >"$1" <<'EOF'
#!/usr/bin/env bash
set -euo pipefail

start() { CHECK=$1; }
pass() { printf 'ok - %s\n' "$CHECK"; }
fail() { printf 'not ok - %s: %s\n' "$CHECK" "$*"; exit 1; }
fail_run() { printf 'not ok - %s: %s\n' "$CHECK" "$*"; exit 1; }

test_one() {
  start "one adds up"
  out=$(echo 1)
  [[ $out == 1 ]] || fail "one: out was '$out', want 1"
  pass
}

test_two() {
  start "two runs and adds up"
  status=0
  out=$(echo 2) || status=$?
  [[ $status -eq 0 ]] || fail_run "two: exited $status, want 0"
  [[ $out == 2 ]] || fail "two: out was '$out', want 2"
  pass
}

test_one
test_two
EOF
}

# A fresh repo in $REPO: diff-check.sh, a vitest file and a shell test committed on main, and a
# work branch checked out
new_repo() {
  REPO=$WORK/repo-$1
  OUT=$WORK/out-$1
  mkdir -p "$REPO/scripts"
  cp "$SCRIPT" "$REPO/scripts/diff-check.sh"
  write_vitest_file "$REPO/web/src/a/sum.test.ts"
  printf 'export const sum = (a: number, b: number) => a + b\n' >"$REPO/web/src/a/sum.ts"
  write_shell_test "$REPO/ops/thing.test.sh"
  # A pytest file and a Playwright spec inside test folders, each next to a helper
  mkdir -p "$REPO/backend/tests/e2e" "$REPO/web/e2e"
  printf 'def test_pipeline():\n    assert 1 + 1 == 2\n' >"$REPO/backend/tests/e2e/test_pipeline.py"
  printf 'import pytest\n\n\n@pytest.fixture\ndef one():\n    return 1\n' >"$REPO/backend/tests/e2e/conftest.py"
  printf "import { expect, test } from '@playwright/test'\n\ntest('logs in', async () => {\n  expect(1).toBe(1)\n})\n" \
    >"$REPO/web/e2e/auth.spec.ts"
  printf 'export const stand = () => 1\n' >"$REPO/web/e2e/stand.ts"
  (
    cd "$REPO"
    git -c init.defaultBranch=main init -q
    git add -A
    git -c commit.gpgsign=false commit -q -m base
    git checkout -q -b work
  ) || die "could not build the repo for $1"
}

# Removes the one line of $2 that holds the fixed string $1, and fails when there isn't exactly one
drop_line() {
  local n
  n=$(grep -cF -- "$1" "$2" || true)
  [[ $n -eq 1 ]] || die "'$1' is in $2 $n times, want once"
  grep -vF -- "$1" "$2" >"$WORK/dropped" || true
  cat "$WORK/dropped" >"$2"
}

# Sets STATUS and OUT (stdout and stderr) from diff-check.sh run in $REPO
run_diff_check() {
  STATUS=0
  (cd "$REPO" && bash scripts/diff-check.sh "$@") >"$OUT" 2>&1 || STATUS=$?
}

has_line() { grep -qE -- "$1" "$OUT"; }

test_moved_test_file_is_not_a_deletion() {
  start 1 "a test file moved with git mv, unchanged, prints no deleted test file and integrity stays clean"
  new_repo moved
  (cd "$REPO" && mkdir -p web/src/b && git mv web/src/a/sum.test.ts web/src/b/sum.test.ts)
  run_diff_check
  ! has_line 'deleted test file' || fail_run "the move printed a 'deleted test file' line"
  has_line '^Test integrity: clean$' || fail_run "no 'Test integrity: clean' line"
  [[ $STATUS -eq 0 ]] || fail_run "diff-check.sh exited $STATUS, want 0"
  has_line '^ *R +\+[0-9]+ -[0-9]+ +web/src/a/sum\.test\.ts -> web/src/b/sum\.test\.ts( |$)' ||
    fail_run "no line 'R  <change> web/src/a/sum.test.ts -> web/src/b/sum.test.ts'"
  pass
}

test_test_renamed_to_a_non_test_is_a_deletion() {
  start 1 "a test file renamed with git mv to a path that isn't a test prints a deleted test file line"
  new_repo renamed-away
  (cd "$REPO" && git mv web/src/a/sum.test.ts web/src/a/sum.disabled.ts)
  run_diff_check
  has_line '^ *deleted test file: web/src/a/sum\.test\.ts$' || fail_run "no 'deleted test file: web/src/a/sum.test.ts' line"
  [[ $STATUS -eq 1 ]] || fail_run "diff-check.sh exited $STATUS, want 1"
  pass
}

test_pytest_file_renamed_inside_tests_to_a_non_test_name_is_a_deletion() {
  start 1 "a pytest file renamed inside tests/ to a name pytest doesn't collect prints a deleted test file line"
  new_repo pytest-away
  (cd "$REPO" && git mv backend/tests/e2e/test_pipeline.py backend/tests/e2e/pipeline_disabled.py)
  run_diff_check
  has_line '^ *deleted test file: backend/tests/e2e/test_pipeline\.py$' ||
    fail_run "no 'deleted test file: backend/tests/e2e/test_pipeline.py' line"
  [[ $STATUS -eq 1 ]] || fail_run "diff-check.sh exited $STATUS, want 1"
  pass
}

test_e2e_spec_renamed_inside_e2e_to_a_non_test_name_is_a_deletion() {
  start 1 "a Playwright spec renamed inside e2e/ to a name Playwright doesn't match prints a deleted test file line"
  new_repo e2e-away
  (cd "$REPO" && git mv web/e2e/auth.spec.ts web/e2e/auth.disabled.ts)
  run_diff_check
  has_line '^ *deleted test file: web/e2e/auth\.spec\.ts$' || fail_run "no 'deleted test file: web/e2e/auth.spec.ts' line"
  [[ $STATUS -eq 1 ]] || fail_run "diff-check.sh exited $STATUS, want 1"
  pass
}

test_renames_that_keep_a_test_name_or_move_a_helper_stay_clean() {
  start 1 "a test renamed to another test name and helpers moved within test folders print no deleted test file"
  new_repo keep-name
  (
    cd "$REPO"
    mkdir -p backend/tests/pipeline web/e2e/support
    git mv backend/tests/e2e/test_pipeline.py backend/tests/e2e/test_flow.py
    git mv backend/tests/e2e/conftest.py backend/tests/pipeline/conftest.py
    git mv web/e2e/stand.ts web/e2e/support/stand.ts
  )
  run_diff_check
  ! has_line 'deleted test file' || fail_run "a rename printed a 'deleted test file' line"
  has_line '^Test integrity: clean$' || fail_run "no 'Test integrity: clean' line"
  [[ $STATUS -eq 0 ]] || fail_run "diff-check.sh exited $STATUS, want 0"
  pass
}

test_moved_test_scope_checks_both_paths() {
  start 1 "a move into the allowed files from outside them is marked as outside the scope"
  new_repo scope
  (
    cd "$REPO"
    mkdir -p docs/tasks
    printf '# T99 x\n\n## Scope\n- **Files allowed to change:**\n  - `web/`\n\n## Review\n' >docs/tasks/T99-x.md
    git add docs/tasks/T99-x.md
    git -c commit.gpgsign=false commit -q -m spec
    git mv ops/thing.test.sh web/thing.test.sh
  )
  run_diff_check --spec docs/tasks/T99-x.md
  has_line '^Scope: 1 files outside the allowed list' || fail_run "the old path outside web/ wasn't counted outside the scope"
  has_line 'ops/thing\.test\.sh.*<< not in the spec' || fail_run "the line of the move isn't marked as outside the allowed files"
  pass
}

test_moved_test_that_loses_an_expect_is_reported() {
  start 1 "a moved test file that loses an expect( is reported as a removed assertion"
  new_repo moved-edit
  (cd "$REPO" && mkdir -p web/src/b && git mv web/src/a/sum.test.ts web/src/b/sum.test.ts)
  drop_line 'expect(sum(0, 0)).toBe(0)' "$REPO/web/src/b/sum.test.ts"
  run_diff_check
  has_line '^ *removed assertion: +web/src/[ab]/sum\.test\.ts:[0-9]+: +expect\(sum\(0, 0\)\)\.toBe\(0\)$' ||
    fail_run "no 'removed assertion' line for expect(sum(0, 0)).toBe(0)"
  ! has_line 'deleted test file' || fail_run "the move printed a 'deleted test file' line"
  [[ $STATUS -eq 1 ]] || fail_run "diff-check.sh exited $STATUS, want 1"
  pass
}

test_shell_test_that_loses_a_start_line_is_reported() {
  start 2 "a .test.sh that loses a start line reports a removed test"
  new_repo start
  drop_line 'start "two runs and adds up"' "$REPO/ops/thing.test.sh"
  run_diff_check
  has_line '^ *removed test: +ops/thing\.test\.sh:[0-9]+: +start "two runs and adds up"$' ||
    fail_run "no 'removed test' line for start \"two runs and adds up\""
  [[ $STATUS -eq 1 ]] || fail_run "diff-check.sh exited $STATUS, want 1"
  pass
}

test_shell_test_that_loses_a_fail_call_is_reported() {
  start 2 "a .test.sh that loses a fail call reports a removed assertion"
  new_repo fail
  drop_line "|| fail \"two: out was" "$REPO/ops/thing.test.sh"
  run_diff_check
  has_line '^ *removed assertion: +ops/thing\.test\.sh:[0-9]+: .*\|\| fail "two: out was' ||
    fail_run "no 'removed assertion' line for the fail call of test_two"
  [[ $STATUS -eq 1 ]] || fail_run "diff-check.sh exited $STATUS, want 1"
  pass
}

test_shell_test_that_loses_a_fail_run_call_is_reported() {
  start 2 "a .test.sh that loses a fail_run call reports a removed assertion"
  new_repo fail-run
  drop_line '|| fail_run "two: exited' "$REPO/ops/thing.test.sh"
  run_diff_check
  has_line '^ *removed assertion: +ops/thing\.test\.sh:[0-9]+: .*\|\| fail_run "two: exited' ||
    fail_run "no 'removed assertion' line for the fail_run call of test_two"
  [[ $STATUS -eq 1 ]] || fail_run "diff-check.sh exited $STATUS, want 1"
  pass
}

test_deleted_shell_test_is_a_deleted_test_file() {
  start 2 "a deleted .test.sh prints a deleted test file line"
  new_repo deleted
  (cd "$REPO" && git rm -q ops/thing.test.sh)
  run_diff_check
  has_line '^ *deleted test file: ops/thing\.test\.sh$' || fail_run "no 'deleted test file: ops/thing.test.sh' line"
  [[ $STATUS -eq 1 ]] || fail_run "diff-check.sh exited $STATUS, want 1"
  pass
}

test_new_shell_test_counts_as_a_test_file() {
  start 2 "a new .test.sh counts as a test file: its skips are reported"
  new_repo new
  # A shell test that writes a spec fixture with a skipped test, untracked as a builder leaves it
  cat >"$REPO/ops/fixture.test.sh" <<'EOF'
#!/usr/bin/env bash
cat >"$1/x.spec.js" <<'JS'
test.skip('x', () => {})
JS
EOF
  run_diff_check
  has_line "^ *new skip: +ops/fixture\\.test\\.sh:3: test\\.skip\\('x'" ||
    fail_run "no 'new skip' line for ops/fixture.test.sh:3"
  [[ $STATUS -eq 1 ]] || fail_run "diff-check.sh exited $STATUS, want 1"
  pass
}

main() {
  local check status failed=0 total=0
  [[ $# -eq 0 ]] || { printf 'usage: scripts/diff-check.test.sh\n' >&2; exit 2; }
  [[ -f $SCRIPT ]] || die "no $SCRIPT"
  command -v git >/dev/null || die "no git"
  for check in test_moved_test_file_is_not_a_deletion test_test_renamed_to_a_non_test_is_a_deletion \
    test_pytest_file_renamed_inside_tests_to_a_non_test_name_is_a_deletion \
    test_e2e_spec_renamed_inside_e2e_to_a_non_test_name_is_a_deletion \
    test_renames_that_keep_a_test_name_or_move_a_helper_stay_clean \
    test_moved_test_scope_checks_both_paths \
    test_moved_test_that_loses_an_expect_is_reported test_shell_test_that_loses_a_start_line_is_reported \
    test_shell_test_that_loses_a_fail_call_is_reported test_shell_test_that_loses_a_fail_run_call_is_reported \
    test_deleted_shell_test_is_a_deleted_test_file test_new_shell_test_counts_as_a_test_file; do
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
    printf 'diff-check.test.sh: %d of %d checks failed\n' "$failed" "$total"
    exit 1
  fi
  printf 'diff-check.test.sh: all %d checks passed\n' "$total"
}

main "$@"
