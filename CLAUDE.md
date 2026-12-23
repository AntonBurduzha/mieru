# Mieru: context for Claude Code

Privacy-first web analytics (Plausible-like): a 1 KB tracking script, no cookies, one dashboard page.
Monorepo: `apps/backend` (Python 3.13, uv, FastAPI, package `mieru` under `src/`), `apps/web` (React, Vite, pnpm, Vitest and Playwright tests), `apps/tracker` (plain JS, pnpm, Playwright tests).

## Docs: read the one the work needs
A task's spec lists in its Context pack the doc sections the work needs. Read a long doc by section: `grep -n '^#' <doc>` for the line numbers, then Read with `offset` and `limit`.
- `docs/product.md`: what Mieru does and for whom; stories with acceptance criteria; MVP scope.
- `docs/architecture/`: the system design, one file per topic. `README.md` maps them; `decisions.md` indexes the decisions by number, and `decisions/<topic>.md` holds them in full. Read only the files the spec names.
- `docs/frontend.md`: the design of the React app.
- `docs/conventions.md`: layout, names, code style, tests, security. It wins when docs disagree.
- `docs/reference/`: the reference behind the conventions, read when a spec names it: `layout.md` (the repository file by file), `backend-names.md` (modules, names, data shapes), `backend-tests.md` (test databases and fixtures).
- `docs/roadmap.md`: the "Now" block and the task list. What's built: the `done` tasks and "Done before the replan".
- `docs/workflow.md`: the developer's guide to the workflow. Agents follow the skills in `.claude/skills/` instead.
- `docs/features.json`: one entry per feature, with the command that proves it.

## Rules that never bend
- Layers: `api/routes -> services -> repositories -> models`. Routes never touch SQL.
- Pipelines (ingest, writer): pure step functions plus thin I/O adapters.
- Every tenant query is scoped by `org_id` or `site_id`. The ClickHouse `site_id` comes from the server, never the client.
- Never log or store IPs, user agents or request bodies. A visitor's raw IP never leaves `mieru.ingest`; the api keeps only a hash of a user's IP, for the login limiter.
- Time comes from `mieru.core.clock`, never `datetime.now()`.
- Errors: raise `AppError` subclasses. Async everywhere; blocking work goes through `asyncio.to_thread`.
- Never delete, skip or weaken a test. If a test looks wrong, say so and stop.
- Never mark a feature in `docs/features.json` as passing without running its check.
- Public files never link to private ones (`docs/learn/`, `CLAUDE.local.md`, the files conventions section 1 lists).

## Working on a task
A task runs through `/task` in two runs. Run 1 writes the spec in `docs/tasks/T<NN>-<slug>.md`, gets it approved and commits it; then, in a fresh session (`/clear`, `/task <ID>`), it orchestrates the build slice by slice through subagents, proves it on a stand and writes a private debug lab over the code. Run 2, after the developer's test, checks, fixes and makes the task's one commit.
- Edit only the files the spec allows. Tests come first.
- The spec is committed when it's approved. Nothing else is committed until run 2.
- Markdown docs are Claude's job. The developer never edits docs or commits by hand.
- Work outside a task stays uncommitted. The developer reviews it in Zed and runs `/commit`, which makes one commit, and amends it until the push.
- Never push. The developer pushes and opens the PR.
- The developer is the only author: commits and PR descriptions carry no `Co-Authored-By` trailer and no "Generated with Claude Code" line.

## Reading and output
Every tool result stays in the context until the session ends, so read and print only what the work needs.
- Read files with the Read tool, one per call, with `offset` and `limit` when you need one part. Never `cat`, `sed -n` or a `for f in` loop over whole files in Bash.
- Don't read a file again unless it changed since you read it.
- A library's API: Context7 first. In `node_modules`, `grep -n` the one symbol with a few lines around it; never a whole `.d.ts`.
- Diffs: `git diff --stat` first, then `git diff -- <file>` for the files you need.
- Checks through `scripts/check.sh`. Any other long output through `| tail -n 40`, or into a file you grep.

## Commands
From the repo root:
- `scripts/check.sh [backend|web|tracker|all] [--full]`: the standard checks of the apps the branch changes (or those named), one line per passing step, and for a failing one its first 40 lines of errors and its full log in `.check/`. `--full` adds the backend's pipeline test, the web build with its size budgets and the web journeys
- `scripts/diff-check.sh [--spec <spec>] [base]`: the files the branch changes against `main` with their line counts, those outside the spec's allowed files, and in tests every removed test or assertion and every new skip; `bash scripts/diff-check.test.sh` tests it over throwaway git repos

From `apps/backend`:
- `uv run pytest -m "not integration and not e2e"`: unit tests, no services needed
- `uv run pytest`: unit and integration tests; needs `docker compose up -d`
- `uv run pytest -m e2e`: the pipeline test, from the tracker's posts through ingest and the writer to ClickHouse, and the stats API; needs `docker compose up -d`
- `uv run ruff check --fix . && uv run ruff format . && uv run mypy src tests`
- `uv run uvicorn --factory mieru.api.app:create_app --reload --port 8000`
- `uv run uvicorn --factory mieru.ingest.app:create_app --reload --port 8001`
- `uv run python -m mieru.writer`: the writer, from the stream into ClickHouse; Ctrl+C stops it cleanly
- `uv run python -m mieru.worker`: the worker, which rotates the salts at startup and every full UTC hour; Ctrl+C stops it cleanly
- `uv run python -m mieru.tools.seed --site-id <id> [--events 1000] [--days 30]`: fake traffic with known answers into ClickHouse; with `--end` too, a rerun gives the same rows and stores nothing twice; refused when `ENV=prod`

From the repo root:
- `docker compose up -d`: Postgres, Redis, ClickHouse
- `docker compose --profile observability up -d lgtm`: Grafana with Prometheus and Loki on `localhost:3001` (admin/admin) and OTLP on :4318, where the rehearsed prod stack's `alloy` sends (`ops/README.md` section 18)
- `docker run --rm -v "$PWD/ops/alloy:/etc/alloy:ro" grafana/alloy:v1.23.0 validate /etc/alloy/config.alloy`: checks the Alloy config, as CI's `monitoring` job does
- `ops/fetch-geoip.sh`: the country database into `apps/backend/data/` (gitignored), for local runs and image builds; without it every country is `ZZ`
- `ops/secrets.sh <server|deploy|restore|grafana> [-- <cmd>...]`: the command, or a `bash`, with one Infisical folder's secrets in its environment; `ops/secrets.sh check|generate|import-server` checks and fills the store, and `MIERU_HOST=<ip> ops/secrets.sh deploy-key` rotates CI's deploy key (`ops/README.md` sections 8 and 19). Needs `infisical login --domain https://eu.infisical.com` and `gh`
- `bash ops/server-env.test.sh`, `bash ops/secrets.test.sh`: `server-env.sh` and `secrets.sh` against temporary folders and fake `infisical`, `gh` and `ssh`; no services needed, macOS's bash 3.2 or Linux
- `docker run --rm -v "$PWD:/repo:ro" -w /repo buildpack-deps:noble-scm ops/deploy.test.sh`: `deploy.sh` over a temporary checkout with fake `docker` and `sudo`; Linux only, hence the container
- `pnpm --dir apps/tracker test`: builds the tracker within its 1 KB budget, then the Playwright tests (once: `pnpm --dir apps/tracker install && pnpm --dir apps/tracker exec playwright install chromium`)
- `pnpm --dir apps/tracker dev`: the tracker's fixture pages on port 5179, printing each event
- `pnpm --dir apps/web dev`: the dashboard on port 3000, proxying `/api` to the api on :8000 (once: `pnpm --dir apps/web install`)
- `pnpm --dir apps/web typecheck`, `lint`, `test`: strict types, oxlint with the oxfmt format check and Steiger, the Vitest tests (no services needed)
- `pnpm --dir apps/web build && pnpm --dir apps/web size`: the build, then the gzipped sizes against the budgets of `docs/frontend.md` section 2
- `pnpm --dir apps/web test:e2e`: the Playwright journeys; starts the api and `vite preview` on :3000 itself, needs `docker compose up -d` (once: `pnpm --dir apps/web exec playwright install chromium`)
- `pnpm --dir apps/web api:types`: regenerates `src/shared/api/schema.d.ts` from the api's schema (`python -m mieru.tools.openapi`); commit the result
- `ops/drills/deploy-under-traffic.sh`: the deploy drill, a deploy under traffic, then sent and stored counts compared; needs `MIERU_HOST` and `MIERU_DOMAIN`, or `--local` for the prod stack rehearsed on the Mac (`README.md`)

## When compacting
Keep: the task id and its status, the files changed, failing tests, open questions.
