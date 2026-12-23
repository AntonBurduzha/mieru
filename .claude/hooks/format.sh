#!/usr/bin/env bash
# PostToolUse hook: format the file Claude just wrote. Never fails the tool call.
# Python: ruff sorts imports, then formats. Any file in apps/web: the app's oxfmt, which reads its
# `.oxfmtrc.json` and skips what it ignores or can't format; `pnpm lint` checks JSON, HTML and
# YAML too. TS/JS/CSS elsewhere (the tracker): the app's own prettier when it is installed,
# otherwise a pinned version.

file=$(jq -r '.tool_input.file_path // empty')
[[ -n "$file" && -f "$file" ]] || exit 0
root="$CLAUDE_PROJECT_DIR"

case "$file" in
  "$root"/apps/backend/*.py)
    # --frozen: never re-lock or sync dependencies from a hook
    uv run --frozen --project "$root/apps/backend" ruff check --select I --fix --quiet "$file" >/dev/null 2>&1
    uv run --frozen --project "$root/apps/backend" ruff format --quiet "$file" >/dev/null 2>&1
    ;;
  "$root"/apps/web/*)
    bin="$root/apps/web/node_modules/.bin/oxfmt"
    # from the app's folder, so oxfmt finds its config and ignore patterns
    [[ -x "$bin" ]] && (cd "$root/apps/web" && "$bin" "$file" >/dev/null 2>&1)
    ;;
  *.ts|*.tsx|*.js|*.mjs|*.css)
    bin="$root/apps/tracker/node_modules/.bin/prettier"
    if [[ "$file" == "$root/apps/tracker/"* && -x "$bin" ]]; then
      "$bin" --write "$file" >/dev/null 2>&1
      exit 0
    fi
    npx --yes prettier@3.6.2 --write "$file" >/dev/null 2>&1
    ;;
esac

exit 0
