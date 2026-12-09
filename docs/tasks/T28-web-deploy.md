---
id: T28
title: Web deploy
mode: agent
status: done
features: []
depends: [T20]
branch: t28-web-deploy
---

# T28 Web deploy

## Goal
`https://<domain>/` serves the dashboard app instead of "Mieru is coming soon". CI builds a `mieru-web` image from every `main` commit. `deploy.sh` installs its files into `/opt/mieru/web`: hashed assets go into a shared folder and are never overwritten, and `index.html` goes into a release folder that a `current` symlink switches to atomically. Caddy serves the files with their `.gz` copies and the cache headers of frontend.md section 3, so a deploy never breaks a tab that is already open.

## Context to read
- `docs/frontend.md` section 3, "Rendering and deploy": the paths, the cache headers and the deploy layout this task builds.
- `docs/architecture/deployment.md`: "Containers", "How Caddy is set up", "Deploy pipeline" and "The image".
- `docs/conventions.md` section 1 (layout), section 6.7 (what CI runs), section 7.5 (headers).
- Patterns to follow:
  - `ops/deploy.sh`: stage 1 changes nothing when it fails, stage 2 is the target commit's own copy, plus `log`, `die` and `timeout`;
  - `apps/backend/Dockerfile:3-12`: the Node stage with pnpm;
  - `.github/workflows/ci.yml`: the `image` and `publish` jobs, with pinned actions;
  - `ops/README.md` section 11: the "Once, before T18's merge" steps.

## Scope
- **In:** the `.gz` copies in the build, the `mieru-web` image and its install script, the web steps in `deploy.sh`, Caddy serving the files, CI building and pushing the image, the outside check in `deploy.yml`, the web folder in `bootstrap.sh`, the Mac rehearsal, the runbook and the docs.
- **Out:**
  - Brotli `.br` copies (later);
  - `in.<domain>` in the CSP, for self-tracking (after the MVP);
  - the audit of the headers and the CSP (T26);
  - Lighthouse (before launch);
  - pruning old images (T25);
  - any change to the app's code: the reload on `vite:preloadError` already exists (`apps/web/src/routes/__root.tsx:44`).
- **Files allowed to change:**
  - `apps/web/package.json`, `apps/web/vite.config.ts` (the test `include` only), `apps/web/eslint.config.js` (only if lint needs it for the new files)
  - `apps/web/Dockerfile`, `apps/web/scripts/precompress.mjs`, `apps/web/scripts/precompress.test.mjs`, `apps/web/deploy/install.sh`, `apps/web/deploy/install.test.sh` (all new; the two `.sh` executable)
  - `.dockerignore`, `.gitignore`, `compose.prod.yaml`
  - `ops/caddy/Caddyfile`, `ops/deploy.sh`, `ops/bootstrap.sh`, `ops/rehearsal.env`, `ops/README.md`
  - `.github/workflows/ci.yml`, `.github/workflows/deploy.yml`
  - `README.md` ("Production stack, rehearsed locally")
  - `docs/frontend.md` section 3, `docs/architecture/deployment.md`, `docs/architecture/decisions.md` (rows 73 and 74), `docs/conventions.md` (section 1 layout, section 6.7 CI row)

## Interfaces
**Build** (`apps/web/package.json`): `build` becomes `tsc -b && pnpm build:dist`, and the new `build:dist` is `vite build && node scripts/precompress.mjs`. `scripts/precompress.mjs` writes `<file>.gz` at gzip level 9 beside every `.html`, `.js`, `.css` and `.svg` under `dist/`, skips `dist/.vite/`, and exports `precompress(dir)` for its test.

**Image** (`apps/web/Dockerfile`, build context the repo root):
- a `build` stage on `node:24-slim` with pnpm 12.11.2 runs `pnpm install --frozen-lockfile`, then `pnpm build:dist`. CI's web job checks the types, so `tsc` and its inputs stay out of the image;
- the final stage, `busybox:<pinned 1.37.x tag>`, holds `dist/` without `.vite/` at `/web`, and `deploy/install.sh` at `/usr/local/bin/install-web`. It runs as `USER 65534:65534` with `ENTRYPOINT ["install-web"]`;
- `.dockerignore` whitelists the web build inputs.

**`install-web <release-id>`** (POSIX sh, busybox). It reads `/web` and writes into the mounted `/target`:
1. The id must match `^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$`. Anything else exits 2 and changes nothing.
2. Each `/web/assets/*` file that `/target/assets/` doesn't have is copied to a temporary name, then renamed into place. A file that is already there is never overwritten, only `touch`ed.
3. The files outside `assets/` are copied to `/target/releases/.<id>.tmp`, then moved with `mv -T` to `releases/<id>`. If that release exists already, it is only `touch`ed.
4. `ln -s releases/<id> .current.tmp && mv -T .current.tmp current`. The link is relative, so it resolves inside Caddy's mount.
5. Prune: assets whose mtime is over 30 days, and releases over 30 days, except the one `current` names.
6. One line on stdout: `web: <id> is current; <n> new assets, <m> kept, <k> pruned`.

**`ops/deploy.sh`:**
- `WEB_DIR=/opt/mieru/web` and `WEB_IMAGE=ghcr.io/antonburduzha/mieru-web`.
- Stage 1, only when `git cat-file -e "$SHA:apps/web/Dockerfile"` succeeds, so a rollback to a commit before T28 still works:
  - `WEB_DIR` must be a writable directory; if it isn't, die and name the runbook's fix;
  - then `timeout "$PULL_SECONDS" docker pull --quiet "$WEB_IMAGE:$SHA"`.
- Stage 2, after `api` and before the Caddy reload: `install_web` runs `docker run --rm --network none --read-only --user "$(id -u):$(id -g)" -v "$WEB_DIR:/target" "$WEB_IMAGE:$SHA" "$SHA"`.

**Caddy:**
- `compose.prod.yaml`: `caddy` mounts `${MIERU_WEB_DIR:-/opt/mieru/web}:/srv/web:ro`. `ops/rehearsal.env` sets `MIERU_WEB_DIR=./.rehearsal/web`, and `.gitignore` ignores `.rehearsal/`.
- In the Caddyfile, on the dashboard host, the "coming soon" `handle` is replaced by:
  - `handle /assets/*`: `root * /srv/web` and `file_server { precompressed gzip }`. `Cache-Control: public, max-age=31536000, immutable` is set only when the `file` matcher finds the file, so a 404 is never cached for a year.
  - `handle` for everything else: `root * /srv/web/current`, `try_files {path} /index.html` and `file_server { precompressed gzip }`. `public, max-age=3600` goes on `/theme-init.js` and `/favicon.svg`, and `no-cache` on everything else. `header` runs before the `try_files` rewrite, so it matches the original path.
- `ops/bootstrap.sh`: `install -d -m 0755 -o deploy -g deploy /opt/mieru/web`.

**CI:**
- The `image` job also builds `mieru-web:ci` and runs `apps/web/deploy/install.test.sh mieru-web:ci`.
- `publish` builds, smoke-tests and pushes `ghcr.io/antonburduzha/mieru-web:<sha>` and `:main`, with the `org.opencontainers.image.source` label.
- `deploy.yml`, "Check from outside": `https://$MIERU_DOMAIN/` answers 200 with `cache-control: no-cache`, and its body contains `<div id="root">`.

## Acceptance criteria
1. The build leaves a `.gz` beside every text file in `dist/` outside `.vite/`, each one decompressing to the same bytes, and the size budgets still pass. (auto: `pnpm --dir apps/web test scripts/precompress && pnpm --dir apps/web build && pnpm --dir apps/web size && (cd apps/web/dist && find . -path ./.vite -prune -o -type f \( -name '*.html' -o -name '*.js' -o -name '*.css' -o -name '*.svg' \) -print | while read -r f; do gzip -dc "$f.gz" | cmp -s - "$f" || exit 1; done)`)
2. The image builds, holds `index.html`, its `.gz` and the assets but no `.vite/`, and runs as non-root. (auto: `docker build -f apps/web/Dockerfile -t mieru-web:test . && docker run --rm --entrypoint sh mieru-web:test -c 'test -f /web/index.html.gz && ls /web/assets | grep -q "\.js\.gz$" && ! test -e /web/.vite && test "$(id -u)" != 0'`)
3. `install-web`, run against a temporary folder:
   - a first install works;
   - an asset already there is never overwritten;
   - an older release's asset survives the next install;
   - files over 30 days old are pruned, except the assets this release ships and the release `current` names;
   - `current` is a relative symlink, and no temporary file is left behind;
   - a second run with the same id changes nothing;
   - a bad id exits 2 and changes nothing.

   (auto: `apps/web/deploy/install.test.sh mieru-web:test`)
4. shellcheck passes on the four scripts, and actionlint passes on the workflows. (auto: `docker run --rm -v "$PWD:/mnt:ro" -w /mnt koalaman/shellcheck:v0.11.0 ops/deploy.sh ops/bootstrap.sh apps/web/deploy/install.sh apps/web/deploy/install.test.sh && docker run --rm -v "$PWD:/repo:ro" -w /repo rhysd/actionlint:1.7.12 -color`)
5. On the Mac rehearsal stack (README, with the web steps):
   - `/` and `/sites/12` return `index.html` with `no-cache`, gzipped;
   - a hashed asset is `immutable` and gzipped;
   - `/assets/nope.js` is a 404 without `immutable`;
   - `/theme-init.js` has `max-age=3600`;
   - the CSP is still set, and `/api/v1/version` still reaches the api.

   (auto, once the README's rehearsal steps have run: `h() { curl -sk -o /dev/null -D - -H 'Accept-Encoding: gzip' "https://localhost$1"; } && a=$(docker run --rm --entrypoint ls mieru-web:test /web/assets | grep -m1 '\.js$') && h / | grep -qi '^cache-control: no-cache' && h / | grep -qi '^content-encoding: gzip' && h / | grep -qi '^content-security-policy:' && h /sites/12 | grep -q '^HTTP/2 200' && h /sites/12 | grep -qi '^cache-control: no-cache' && h "/assets/$a" | grep -qi '^cache-control: public, max-age=31536000, immutable' && h "/assets/$a" | grep -qi '^content-encoding: gzip' && h /assets/nope.js | grep -q '^HTTP/2 404' && ! h /assets/nope.js | grep -qi immutable && h /theme-init.js | grep -qi '^cache-control: public, max-age=3600' && curl -sk https://localhost/api/v1/version | grep -q '"version"'`)
6. After the merge, on the server (human):
   - the runbook's "Once, before T28's merge" steps ran first;
   - CI pushed `mieru-web:<sha>`, and the Deploy job passed, including its new check;
   - `readlink /opt/mieru/web/current` prints `releases/<sha>`, `https://<domain>/` shows the login page, and a reload on `/sites` works;
   - rollback drill: deploying the previous `main` commit shows "coming soon", then redeploying T28 brings the app back, and the first install's assets are still served.

## Tests to write
- `apps/web/scripts/precompress.test.mjs` (Vitest in the node environment, against a temporary folder; `vite.config.ts` adds `scripts/**/*.test.mjs` to `include`): proves criterion 1.
- `apps/web/deploy/install.test.sh <image>` (bash; `docker run` with a `mktemp -d` target, ages files with `touch -d`, exits non-zero on the first failure): proves criterion 3.

## Proof of done
- Criteria 2, 4 and 5 as written; criterion 5 needs the rehearsal stack running.
- Criterion 6 waits for the merge, as T04's criterion 8 did. A problem found then is fixed in a new commit.

## Notes
- **Decisions (with the developer at gate 1):** a separate busybox `mieru-web` image, as the roadmap says, rather than the web files inside `mieru-app` with a Python installer. And the host folder `/opt/mieru/web`, as frontend.md says, rather than a named Docker volume. Both go into `decisions.md`:
  - 73: the host folder, written by a one-off container of `mieru-web` running as `deploy`'s uid;
  - 74: assets are pruned by mtime, which every deploy that ships a file refreshes; the alternative is keeping the asset lists of the last N releases.
- **Runbook, section 11, "Once, before T28's merge"** (as `deploy`, in `/srv/mieru`):
  ```bash
  sudo install -d -o deploy -g deploy /opt/mieru/web
  git fetch origin t28-web-deploy && git checkout --detach FETCH_HEAD
  docker compose -f compose.prod.yaml up -d --no-deps --wait caddy
  ```
  Recreating Caddy takes both sites down for a few seconds. Until the merge deploys, `/` answers 404. Sections 6 (first start) and 10 (rollback) mention the web install too.
- **GHCR visibility:** a new package may start out private. If the first deploy stops at the web pull, nothing has changed yet: make `mieru-web` public (Package settings), then re-run Deploy. Put this in the runbook.
- **For the build:**
  - Versions: Vite 8.4.2, pnpm 12.11.2 (`packageManager`), Node 24, Caddy 2.11.9.
  - The busybox 1.37 in `caddy:2.11.9-alpine` has `mv -T` and `cp -n`, and `mv -T` over a symlink to a directory renames the link itself; checked at spec time. Pin the busybox tag after `docker manifest inspect`; the install test catches a missing applet.
  - `tsc -b` also reads `e2e/`, `playwright.config.ts` and `eslint.config.js` (`tsconfig.node.json`), which is why the image runs `build:dist`. Copy the pinned action shas from `ci.yml`.
  - Check against Caddy 2.11's docs (context7):
    - the `header` order against `try_files`;
    - the `file` matcher inside `handle /assets/*`;
    - that `precompressed` sets `Vary: Accept-Encoding`.
  - Docker Desktop shares `/var/folders`, so `mktemp -d` works for the install test on the Mac. The container's `--user` keeps the files owned by `deploy` on the server.
  - The rehearsal (`README.md`): build `mieru-web:local`, run it into `./.rehearsal/web` with `--user "$(id -u):$(id -g)"`, then `prod up -d --wait`, which recreates `caddy` for the new mount.
- **Build progress (2026-12-09):**
  - Tests by `test-writer`: `scripts/precompress.test.mjs` (7) and `deploy/install.test.sh` (8 cases). The Vitest file runs under jsdom, not node: `src/test/setup.ts` needs `window` and `localStorage`, and `node:fs`/`node:zlib` work the same under jsdom.
  - Implemented: every file in the allowed list. busybox pinned at `1.37.0`. Caddy sets `Vary: Accept-Encoding` with `precompressed` (seen on the stand). The `@asset` matcher adds `not path */`, so `/assets/` (a folder) isn't `immutable` either.
  - Green: criteria 1-5 (5 on the rehearsal stack), web typecheck, lint, Vitest 77/77, prettier.

## Review

**Reviewer, 2026-12-09:** 0 must-fix, 3 should-fix, 5 nits.
1. [should-fix, fixed] `ops/deploy.sh`: the web check and pull ran only in stage 1, which is the older copy after a rollback past T28 or before the runbook step, so a failed or stalled pull came after every restart. Now `check_web` runs in stage 1 and again at the start of stage 2, before migrating; `install_web` runs with `--pull never`.
2. [should-fix, fixed] `ops/README.md` section 11: said the deploy stops in stage 1 when `/opt/mieru/web` is missing; it stops at the start of stage 2, before anything is migrated or restarted. Reworded, and the GHCR note too.
3. [should-fix, fixed] `README.md`: the rehearsal installed under the fixed id `local`, and an existing release is only touched, so a rebuilt image kept serving the old `index.html`. Now `local-$(date +%s)`.
4. [nit, left] `docs/architecture/decisions.md` row 74, `docs/frontend.md` section 3: the cost is worded as "a release unused for 30 days"; in fact, when the running release is over 30 days old, the next deploy prunes its chunks right after the switch, and a tab opened just before reloads once.
5. [nit, left] `ops/caddy/Caddyfile`: a `file_server` 404 (`/assets/nope.js`) has `server: Caddy` and no HSTS, nosniff, Referrer-Policy or Permissions-Policy: the deferred `security_headers` block skips error responses. For T26, or a `handle_errors` that imports it.
6. [nit, left] `.github/workflows/ci.yml`: the comment "Both images or neither" over the two pushes; a failed web push leaves the app image pushed alone (harmless: the deploy needs `publish`).
7. [nit, left] `apps/web/scripts/precompress.mjs`: `new URL(...).pathname` is percent-encoded, so a checkout path with a space fails; `fileURLToPath` would not.
8. [nit, left] `apps/web/Dockerfile` says "about 4 MB", `deployment.md` "About 5 MB"; the image is 4.92 MB.

**Verifier, 2026-12-09: NEED_HUMAN.** 1 pass (exit 0) · 2 pass · 3 pass · 4 pass · 5 pass, on the rehearsal stack · 6 human: waits for the merge · Scope clean · Test integrity clean (the Vitest file runs under jsdom, see Notes).

**Done, 2026-12-09:** the developer followed the lab on the rehearsal stack and approved with `/task T28`. The tree was unchanged since the verifier, so its verdict stands: 1-5 pass. 6 is confirmed after the merge, on the server, as Proof of done says; a problem found then is fixed in a new commit.
