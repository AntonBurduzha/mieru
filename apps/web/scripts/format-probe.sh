#!/usr/bin/env bash
# Proves that oxfmt, with the app's `.oxfmtrc.json`, still does what Prettier and its Tailwind
# plugin did: sorts the classes of a `className` string and of a `cn(...)` call, and adds
# semicolons. Run it by hand after an oxfmt bump; CI doesn't.
#
#   bash apps/web/scripts/format-probe.sh       from anywhere
#
# It writes one probe `.tsx` under `src` (so the config's Tailwind stylesheet applies), formats
# it, checks the result and removes the probe on exit, leaving nothing in `git status`.
# Exit 0 when every check passes, 1 otherwise, naming each failed check.

set -uo pipefail

web="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$web" || exit 1

if [ ! -x node_modules/.bin/oxfmt ]; then
  echo "FAIL: oxfmt is not installed in apps/web (node_modules/.bin/oxfmt is missing)"
  exit 1
fi
if [ ! -f .oxfmtrc.json ] && [ ! -f .oxfmtrc.jsonc ]; then
  echo "FAIL: apps/web has no .oxfmtrc.json"
  exit 1
fi

probe="src/format-probe-$$.tsx"
trap 'rm -f "$web/$probe"' EXIT

# The expected class lists are a subset of src/app/layout/AuthLayout.tsx's, which Prettier's
# Tailwind plugin sorted against the same stylesheet; the probe holds them shuffled.
sorted_class_name='mx-auto flex min-h-svh flex-col justify-center gap-6 px-4 py-10'
sorted_cn='text-lg font-semibold tracking-tight'

cat > "$probe" <<'EOF'
import { cn } from '@/shared/lib/cn'

export function FormatProbe({ active }: { active: boolean }) {
  return (
    <main className="py-10 flex-col gap-6 px-4 justify-center min-h-svh flex mx-auto">
      <p className={cn('tracking-tight text-lg font-semibold', active && 'underline')}>Mieru</p>
    </main>
  )
}
EOF

if ! out="$(node_modules/.bin/oxfmt "$probe" 2>&1)"; then
  echo "FAIL: oxfmt exited non-zero on the probe:"
  echo "$out" | tail -n 20
  exit 1
fi

failed=0
check() {
  local name="$1" pattern="$2"
  if grep -Eq -- "$pattern" "$probe"; then
    echo "ok   $name"
  else
    echo "FAIL $name"
    failed=1
  fi
}

check "className classes sorted" "className=\"$sorted_class_name\""
check "cn() classes sorted" "cn\\(['\"]$sorted_cn['\"], active && ['\"]underline['\"]\\)"
check "semicolon after the import" "^import \\{ cn \\} from ['\"]@/shared/lib/cn['\"];$"
check "semicolon after the return" "^  \\);$"

if [ "$failed" -ne 0 ]; then
  echo "--- the probe after oxfmt:"
  cat "$probe"
  exit 1
fi

rm -f "$probe"
if [ -n "$(git status --porcelain -- "$probe")" ]; then
  echo "FAIL: the probe left a trace in git status"
  exit 1
fi
echo "format probe: ok"
