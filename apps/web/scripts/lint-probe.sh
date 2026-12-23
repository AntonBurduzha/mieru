#!/usr/bin/env bash
# Proves that oxlint, run as `pnpm lint` runs it with the app's `.oxlintrc.jsonc`, still enforces
# the rules ESLint did: one probe holds one violation per rule below, and oxlint must reject it
# naming every one. Run it by hand after an oxlint bump; CI doesn't.
#
#   bash apps/web/scripts/lint-probe.sh       from anywhere
#
# It writes one probe `.tsx` under `src` (so the `src` rules, the tsconfig and the type-aware
# rules apply), lints it, and removes it on exit, leaving nothing in `git status`.
# Exit 0 when oxlint exits non-zero and names every rule, 1 otherwise, naming each missing rule.

set -uo pipefail

web="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$web" || exit 1

if [ ! -x node_modules/.bin/oxlint ]; then
  echo "FAIL: oxlint is not installed in apps/web (node_modules/.bin/oxlint is missing)"
  exit 1
fi
if [ ! -f .oxlintrc.json ] && [ ! -f .oxlintrc.jsonc ]; then
  echo "FAIL: apps/web has no .oxlintrc.jsonc"
  exit 1
fi

# The oxlint part of the `lint` script, so the probe runs with its flags (type-aware may live
# there or in the config's `options`).
lint_cmd="$(node -p "require('./package.json').scripts.lint.split('&&')[0].trim()")"
read -ra lint_args <<<"$lint_cmd"
if [ "${lint_args[0]:-}" != "oxlint" ]; then
  echo "FAIL: the lint script doesn't start with oxlint: $lint_cmd"
  exit 1
fi

probe="src/lint-probe-$$.tsx"
trap 'rm -f "$web/$probe"' EXIT

# Each rule, as a grep -E alternation of the names that count for it.
rules=(
  'no-danger|no-restricted-syntax'
  'no-floating-promises'
  'only-throw-error'
  'rules-of-hooks'
  'alt-text'
  'stable-query-client'
  'route-param-names'
)

# Well-formed and formatted (oxfmt, the app's config), so only the intended rules fire.
cat >"$probe" <<'EOF'
import { QueryClient } from '@tanstack/react-query';
import { createRootRoute, createRoute } from '@tanstack/react-router';
import { useState } from 'react';

// no-danger or no-restricted-syntax: HTML from a string
export function DangerProbe({ html }: { html: string }) {
  return <div dangerouslySetInnerHTML={{ __html: html }} />;
}

// no-floating-promises: a promise neither awaited nor handled
function loadProbe(): Promise<number> {
  return Promise.resolve(1);
}

export function floatProbe() {
  loadProbe();
}

// only-throw-error: a string thrown
export function throwProbe(): never {
  throw 'probe failed';
}

// rules-of-hooks: a hook called conditionally
export function HooksProbe({ active }: { active: boolean }) {
  if (active) {
    const [count] = useState(0);
    return <p>{count}</p>;
  }
  return <p>Probe</p>;
}

// alt-text: an image with no alt
export function AltTextProbe() {
  return <img src="/probe.png" />;
}

// TanStack Query stable-query-client: a QueryClient made on every render
export function QueryClientProbe() {
  const queryClient = new QueryClient();
  return <p>{queryClient.isFetching()}</p>;
}

// TanStack Router route-param-names: a param name that isn't an identifier
const probeRootRoute = createRootRoute();

export const probeRoute = createRoute({
  getParentRoute: () => probeRootRoute,
  path: '/probe/$1bad',
});
EOF

out="$(node_modules/.bin/oxlint "${lint_args[@]:1}" "$probe" 2>&1)"
status=$?

failed=0
if [ "$status" -eq 0 ]; then
  echo "FAIL oxlint exited 0 on the probe"
  failed=1
else
  echo "ok   oxlint exited $status"
fi

# A rule counts when oxlint names it as a diagnostic: `plugin(rule)` (any plugin or JS-plugin
# alias) or `plugin/rule:`.
for rule in "${rules[@]}"; do
  if grep -Eq -- "[A-Za-z0-9@_./-]+\\(($rule)\\)|/($rule):" <<<"$out"; then
    echo "ok   $rule"
  else
    echo "FAIL $rule is not named"
    failed=1
  fi
done

if [ "$failed" -ne 0 ]; then
  echo "--- oxlint's output (last 60 lines):"
  echo "$out" | tail -n 60
  exit 1
fi

rm -f "$probe"
if [ -n "$(git status --porcelain -- "$probe")" ]; then
  echo "FAIL: the probe left a trace in git status"
  exit 1
fi
echo "lint probe: ok"
