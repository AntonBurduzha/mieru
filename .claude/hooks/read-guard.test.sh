#!/usr/bin/env bash
# Tests .claude/hooks/read-guard.py: each command goes in as a Bash tool call, and the hook
# must allow it (exit 0) or block it (exit 2). No services needed.
#   bash .claude/hooks/read-guard.test.sh

set -uo pipefail
cd "$(dirname "$0")"

fails=0
run() {
  local want=$1 command=$2 got
  jq -n --arg c "$command" '{tool_name: "Bash", tool_input: {command: $c}}' \
    | python3 read-guard.py 2>/dev/null
  got=$?
  if [ "$got" = "$want" ]; then
    echo "PASS ($want) $command" | head -n 1
  else
    echo "FAIL (want $want, got $got) $command" | head -n 1
    fails=$((fails + 1))
  fi
}
allow() { run 0 "$1"; }
block() { run 2 "$1"; }

# Writing files, stdin, filtered output
allow "cat > .git/commit-msg <<'EOF'
feat: cat apps/x.py and git diff main
EOF
git commit -F .git/commit-msg"
allow 'cat <<EOF
hello
EOF'
allow 'cat apps/backend/pyproject.toml | grep -n version'
allow 'cat a.json > b.json'
allow 'echo hi | cat'
allow 'scripts/check.sh | tail -n 40'
allow 'tail -n 40 .check/web-lint.log'
allow 'head -n 8 .claude/agents/builder.md'
allow "sed -n '144,156p;292,300p' docs/workflow.md"
allow "grep -n 'cat foo' docs/workflow.md"
allow 'git commit -m "docs: never cat a file"'
allow 'uv run pytest -m "not integration" 2>&1 | tail -n 40'

# Diffs
allow 'git diff --stat'
allow 'git diff --stat main'
allow 'git diff --numstat -- apps/web/src/x.ts'
allow 'git diff main -- apps/web/src/x.ts'
allow 'git diff -- apps/web/src/x.ts'
allow 'git diff | git apply'
allow 'git diff --name-only main'
allow 'git -C apps/web diff --quiet'

# Whole files into the context
block 'cat apps/backend/src/mieru/x.py'
block 'cat -n docs/conventions.md'
block 'cd apps/web && cat src/App.tsx'
block 'cat < docs/roadmap.md'
block 'cat docs/a.md 2>/dev/null'
block 'for f in a.py b.py; do cat "$f"; done'
block 'x=$(cat docs/roadmap.md)'
block "sed -n '1,200p' docs/frontend.md"
block "sed -n '/^## 6/,/^## 7/p' docs/conventions.md"
block "sed -n 'p' docs/conventions.md"
block 'head -n 500 docs/frontend.md'
block 'tail -n +20 docs/frontend.md'

# Whole-tree diffs
block 'git diff'
block 'git diff main'
block 'git diff HEAD~1 HEAD'
block 'git diff --cached'

echo
if [ "$fails" -eq 0 ]; then echo "all passed"; else echo "$fails failed"; exit 1; fi
