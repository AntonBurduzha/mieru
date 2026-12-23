#!/usr/bin/env bash
# PostToolUse hook: format the file Claude just wrote. Never fails the tool call.
# Python: the backend's own ruff sorts imports, then formats; straight from the venv, since
# `uv run` costs ~0.25 s a call. Any file in apps/web: the app's oxfmt, which reads its
# `.oxfmtrc.json` and skips what it ignores or can't format; `pnpm lint` checks JSON, HTML and
# YAML too. TS/JS/CSS in apps/tracker: the same oxfmt with `oxfmt-tracker.json`, whose 80
# columns give Prettier's defaults, the tracker's style. Never its `dist/`: oxfmt formats a file
# passed by path even when git ignores it, and the minified script must stay as built. JS
# elsewhere is build output (the ingest copy of `p.js`, `.rehearsal`), so it's left alone.
# No `npx`: a missing binary skips.

file=$(jq -r '.tool_input.file_path // empty')
[[ -n "$file" && -f "$file" ]] || exit 0
root="$CLAUDE_PROJECT_DIR"
hooks="$root/.claude/hooks"
oxfmt="$root/apps/web/node_modules/.bin/oxfmt"

case "$file" in
  "$root"/apps/backend/*.py)
    ruff="$root/apps/backend/.venv/bin/ruff"
    # --frozen: never re-lock or sync dependencies from a hook
    [[ -x "$ruff" ]] || ruff="uv run --frozen --project $root/apps/backend ruff"
    $ruff check --select I --fix --quiet "$file" >/dev/null 2>&1
    $ruff format --quiet "$file" >/dev/null 2>&1
    ;;
  "$root"/apps/web/*)
    # from the app's folder, so oxfmt finds its config and ignore patterns
    [[ -x "$oxfmt" ]] && (cd "$root/apps/web" && "$oxfmt" "$file" >/dev/null 2>&1)
    ;;
  "$root"/apps/tracker/dist/*) ;;
  "$root"/apps/tracker/*.ts|"$root"/apps/tracker/*.js|"$root"/apps/tracker/*.mjs|"$root"/apps/tracker/*.css)
    [[ -x "$oxfmt" ]] && "$oxfmt" -c "$hooks/oxfmt-tracker.json" "$file" >/dev/null 2>&1
    ;;
esac

exit 0
