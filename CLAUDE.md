# Mieru: context for Claude Code

Privacy-first web analytics (Plausible-like): a 1 KB tracking script, no cookies, one dashboard page.
Monorepo: `apps/backend` (Python 3.13, uv, FastAPI, package `mieru` under `src/`), `apps/web` (React, Vite, pnpm, Vitest and Playwright tests), `apps/tracker` (plain JS, pnpm, Playwright tests).

## Docs: read the one the work needs
- `docs/product.md`: what Mieru does and for whom; stories with acceptance criteria; MVP scope.
- `docs/architecture/`: the system design, one file per topic. `README.md` maps them; `decisions.md` holds the decisions. Read only the files the spec names.
- `docs/frontend.md`: the design of the React app.
- `docs/conventions.md`: layout, names, code style, tests, security. It wins when docs disagree.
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
- Public files never link to private ones (`docs/learn/`, `CLAUDE.local.md`).

## Working on a task
A task runs through `/task` in two runs. Run 1 writes the spec in `docs/tasks/T<NN>-<slug>.md`, gets it approved and commits it; then, in a fresh session (`/clear`, `/task <ID>`), it builds it and writes a private debug lab over the code (agent mode), or writes the private tutorial (human mode). Run 2, after the developer's test, checks, fixes and makes the task's one commit.
- Edit only the files the spec allows. Tests come first.
- The spec is committed when it's approved. Nothing else is committed until run 2.
- Markdown docs are Claude's job in both modes. The developer never edits docs or commits by hand.
- Work outside a task stays uncommitted. The developer reviews it in Cursor and runs `/commit`, which makes one commit, and amends it until the push.
- Never push. The developer pushes and opens the PR.
- The developer is the only author: commits and PR descriptions carry no `Co-Authored-By` trailer and no "Generated with Claude Code" line.

## Commands
From `apps/backend`:
- `uv run pytest -m "not integration and not e2e"`: unit tests, no services needed
- `uv run pytest`: unit and integration tests; needs `docker compose up -d`
- `uv run pytest -m e2e`: the pipeline test, from the tracker's posts through ingest and the writer to ClickHouse; needs `docker compose up -d`
- `uv run ruff check --fix . && uv run ruff format . && uv run mypy src tests`
- `uv run uvicorn --factory mieru.api.app:create_app --reload --port 8000`
- `uv run uvicorn --factory mieru.ingest.app:create_app --reload --port 8001`
- `uv run python -m mieru.writer`: the writer, from the stream into ClickHouse; Ctrl+C stops it cleanly
- `uv run python -m mieru.worker`: the worker, which rotates the salts at startup and every full UTC hour; Ctrl+C stops it cleanly
- `uv run python -m mieru.tools.seed --site-id <id> [--events 1000] [--days 30]`: fake traffic with known answers into ClickHouse; with `--end` too, a rerun gives the same rows and stores nothing twice; refused when `ENV=prod`

From the repo root:
- `docker compose up -d`: Postgres, Redis, ClickHouse
- `ops/fetch-geoip.sh`: the country database into `apps/backend/data/` (gitignored), for local runs and image builds; without it every country is `ZZ`
- `pnpm --dir apps/tracker test`: builds the tracker within its 1 KB budget, then the Playwright tests (once: `pnpm --dir apps/tracker install && pnpm --dir apps/tracker exec playwright install chromium`)
- `pnpm --dir apps/tracker dev`: the tracker's fixture pages on port 5179, printing each event
- `pnpm --dir apps/web dev`: the dashboard on port 3000, proxying `/api` to the api on :8000 (once: `pnpm --dir apps/web install`)
- `pnpm --dir apps/web typecheck`, `lint`, `test`: strict types, ESLint, the Vitest tests (no services needed)
- `pnpm --dir apps/web build && pnpm --dir apps/web size`: the build, then the gzipped sizes against the budgets of `docs/frontend.md` section 2
- `pnpm --dir apps/web test:e2e`: the Playwright journeys; starts the api and `vite preview` on :3000 itself, needs `docker compose up -d` (once: `pnpm --dir apps/web exec playwright install chromium`)
- `pnpm --dir apps/web api:types`: regenerates `src/api/schema.d.ts` from the api's schema (`python -m mieru.tools.openapi`); commit the result
- `ops/drills/deploy-under-traffic.sh`: the deploy drill, a deploy under traffic, then sent and stored counts compared; needs `MIERU_HOST` and `MIERU_DOMAIN`, or `--local` for the prod stack rehearsed on the Mac (`README.md`)

## When compacting
Keep: the task id and its status, the files changed, failing tests, open questions.
