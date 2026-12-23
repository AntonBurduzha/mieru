#!/usr/bin/env bash
# The screenshot tests (frontend.md "Testing"): starts Playwright's pinned Linux image as a
# browser server, runs the `visual` project against it and stops the container on exit, so the
# shots render the same on a Mac and in CI. The browser reaches the preview on this machine's
# loopback through the connection (`exposeNetwork` in playwright.config.ts).
#
#   pnpm --dir apps/web test:visual                       compare against the baselines
#   pnpm --dir apps/web test:visual --update-snapshots    rewrite them, after a design change
#
# Extra arguments go to `playwright test`. Needs Docker; exits with Playwright's code.

set -euo pipefail

# The image of the installed @playwright/test, by digest; amd64 like CI's runner, emulated on
# Apple silicon. A Playwright bump changes both lines and rewrites the baselines.
VERSION=1.65.2
IMAGE="mcr.microsoft.com/playwright:v$VERSION-noble@sha256:d25b33f3d4d72b7cdc149823ebe8ced8df5d9cd2ceb543cfc92e1bfac071d2e5"
PORT=3100

web="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$web"

installed=$(node -p "require('@playwright/test/package.json').version")
if [ "$installed" != "$VERSION" ]; then
  echo "visual.sh pins Playwright $VERSION but $installed is installed: update VERSION and IMAGE" >&2
  exit 1
fi

# -i keeps stdin open: run-server exits when it closes. Docker picks a free host port.
container=$(docker run -d -i --rm --init --ipc=host --platform linux/amd64 \
  --user pwuser --workdir /home/pwuser -p "127.0.0.1::$PORT" "$IMAGE" \
  npx -y "playwright@$VERSION" run-server --port "$PORT" --host 0.0.0.0)
trap 'docker stop "$container" > /dev/null' EXIT

# npx installs the package first, so wait for the server's line
for _ in $(seq 120); do
  docker logs "$container" 2>&1 | grep -q '^Listening on' && break
  sleep 1
done
docker logs "$container" 2>&1 | grep -q '^Listening on' || {
  echo "the browser server did not start in 120 s:" >&2
  docker logs "$container" 2>&1 | tail -n 20 >&2
  exit 1
}

endpoint="ws://$(docker port "$container" "$PORT/tcp" | head -n 1)/"
VISUAL=1 VISUAL_WS_ENDPOINT="$endpoint" pnpm exec playwright test --project=visual "$@"
