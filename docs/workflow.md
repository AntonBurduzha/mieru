# Mieru: how to work on a task

> The developer's guide: setting up the machine, finding your way around the docs, and taking a task from the roadmap to a merged PR. Claude writes the code and the docs; you approve the spec, test the result and merge. The rules the code follows are in [conventions.md](conventions.md), the task list is in [roadmap.md](roadmap.md), and the exact procedures the agents follow are in `.claude/`.

---

## Set up the machine

**Tools**

| Tool | Why | Check |
|---|---|---|
| Git and `gh` (logged in) | Code, branches, PRs | `gh auth status` |
| Docker Desktop | Postgres, Redis and ClickHouse locally | `docker run --rm hello-world` |
| [uv](https://docs.astral.sh/uv/) | Python 3.13 and every backend dependency | `uv --version` |
| pre-commit (`uv tool install pre-commit`) | Ruff and mypy before each commit | `pre-commit --version` |
| jq | Used by the Claude Code hooks | `jq --version` |
| Node 24 and pnpm | The tracker and the web app | `node --version`, `pnpm --version` |
| Claude Code | The `/task` workflow runs in it | `claude --version` |

**The backend**

```bash
git clone <repository URL> mieru && cd mieru
cp .env.example .env                 # local values; .env is gitignored
pre-commit install
docker compose up -d                 # Postgres, Redis, ClickHouse
docker compose ps                    # all three "running (healthy)"; ClickHouse takes ~10 s

cd apps/backend
uv sync                              # .venv with Python 3.13 and the locked dependencies
uv run alembic upgrade head          # the Postgres tables, in the database mieru
uv run python -m mieru.tools.ch_migrate   # the ClickHouse tables: "applied 0000_schema_migrations" ... "applied 0003_sessions_mv"
uv run ruff check . && uv run mypy src tests
uv run pytest                        # unit and integration tests; creates and migrates mieru_test itself
```

After a pull that adds a migration, run `alembic upgrade head` or `ch_migrate` again. `uv run alembic current` names the Postgres revision, and a repeated `ch_migrate` prints `up to date (<latest file>)`.

Start the two apps, one per terminal, from `apps/backend`:

```bash
uv run uvicorn --factory mieru.api.app:create_app --reload --port 8000
uv run uvicorn --factory mieru.ingest.app:create_app --reload --port 8001
```

- `curl localhost:8000/health/ready` prints `{"postgres":"ok","redis":"ok","clickhouse":"ok"}`.
- `curl localhost:8001/health/ready` prints `{"redis":"ok"}`.

**The tracker and the web app**, from the repo root:

```bash
pnpm --dir apps/tracker install
pnpm --dir apps/tracker exec playwright install chromium  # once
pnpm --dir apps/tracker test       # builds dist/p.js, prints its gzipped size, runs the browser tests

pnpm --dir apps/web install
pnpm --dir apps/web exec playwright install chromium      # once
pnpm --dir apps/web typecheck && pnpm --dir apps/web lint && pnpm --dir apps/web test
pnpm --dir apps/web dev            # the dashboard on http://localhost:3000, with the api on :8000
```

Sign up in the dashboard and add a site there. Locally without `RESEND_API_KEY` the worker sends nothing: the verification link is in the `body` of the user's pending row in `outbox_emails`. To add one from the shell instead: `uv run python -m mieru.tools.create_site --org-name Me --domain example.com --timezone Europe/Kyiv`.

**Claude Code:** run `claude` in the repo root. The settings, hooks, agents and skills load from `.claude/`. Type `/status` to see where things stand.

The full command list is in [CLAUDE.md](../CLAUDE.md), "Commands". Running the servers is covered in [ops/README.md](../ops/README.md).

---

## Which doc answers what

| Doc | Answers | Read it |
|---|---|---|
| [product.md](product.md) | What Mieru does, for whom, what "done" means for each feature, what's in the MVP | First, once |
| [architecture/](architecture/README.md) | How the system works, one file per topic, each with its own decisions | Before a backend task, only the files the spec names |
| [frontend.md](frontend.md) | How the React app is built, served and tested | Before a web task |
| [conventions.md](conventions.md) | Layout, names, code style, tests, security and privacy. It wins when docs disagree | Skim once; look things up while coding |
| [reference/](reference/layout.md) | The repository file by file, the backend's names, the backend's test fixtures | When a spec names it |
| [roadmap.md](roadmap.md) | What's being built now, what's next, every task with its status | Before picking a task |
| [features.json](features.json) | Each feature, the command that proves it, and whether it passes | When a task finishes |
| [ops/README.md](../ops/README.md) | Setting up a server, deploys, backups, monitoring, secrets | When you run the servers |
| `docs/tasks/T<NN>-*.md` | One task's contract: scope, criteria, tests, proof of done | The task you're on |

A decision that outlives its task goes into its topic's design doc. Finished specs are deleted; git keeps them.

---

## A task in two runs

```mermaid
flowchart TD
    A["/task ID"] --> B{"Gate 1: approve the spec"}
    B -- changes --> A
    B -- approve --> C["/clear, then /task ID: the build"]
    C --> D["You test the build"]
    D -- "a problem" --> E["/task ID what's wrong"]
    E --> D
    D -- works --> F["/task ID: one commit"]
    F --> G["You push, CI, merge"]
```

What you do, and what you see:

1. **`/task <ID>`.** Claude reads the docs and the code and writes the spec in `docs/tasks/`. It shows the goal, the criteria, the slices, the allowed files and the tier, and asks you to approve. While the question waits, you can edit the spec in Zed. On approval it makes the branch `t<nn>-<slug>`, commits the spec and stops.
2. **`/clear`, then `/task <ID>`.** A fresh session builds the task, so it doesn't carry the spec's research along. For each slice, one agent writes the failing tests and another writes the code. Then the app is proven on a stand and reviewed side by side, the findings of both are fixed in one round, the fix is verified and proven again, and a private debug lab is written for you. Claude asks you only when a test looks wrong, a file outside the spec is needed, or the spec can't settle a question. The run ends with the verdict, the numbered nits and the lab's scenarios.
3. **Your test.** Follow the lab against the running app and review the uncommitted diff in Zed. The lab is a short list of steps, each a request, a page, a command or a query with the output to expect, every output already proven on a stand. It is gitignored.
   - A problem: `/task <ID> <what's wrong>`. Claude reproduces it in a test, fixes it and asks you to test again.
   - A nit you want: `/task <ID> apply nit 2`.
4. **`/task <ID>`** means "I tested it and it works". Claude re-verifies if anything changed, flips the task's features in `features.json`, sets the status to `done`, makes the task's one commit and prints the push line.
5. **You push and open the PR,** then merge when CI is green. `/task <next ID>` starts from an up-to-date `main`.

The procedure itself is [`.claude/skills/task/SKILL.md`](../.claude/skills/task/SKILL.md).

### Statuses

The status is kept in the spec's frontmatter and in its roadmap row. Each run picks up from it, so you can stop and come back the next day.

| Status | Meaning | Your move |
|---|---|---|
| `todo` | Not started | `/task <ID>` |
| `spec` | The spec waits for your approval | Answer the question. If the session ended, `/task <ID>` asks again |
| `build` | Spec approved and committed; Claude builds | `/clear`, then `/task <ID>`. The same command resumes an interrupted build |
| `test` | Built, reviewed and verified; it waits for your test | `/task <ID>` if it works, `/task <ID> <what's wrong>` if not |
| `done` | Set in the task's commit | Push, open the PR, merge, then `/task <next ID>` |

---

## Approving a spec

Approve only when every line holds:

- [ ] **Goal:** what works afterwards, and for whom, in a sentence or two.
- [ ] **Scope:** "In" and "Out" are clear, and "Out" names the task that does the rest.
- [ ] **Allowed files:** specific, docs included, and nothing surprising without a reason (a migration, a shared fixture, CI config).
- [ ] **Interfaces:** the names match [conventions.md](conventions.md), "Shared interfaces", and [reference/backend-names.md](reference/backend-names.md), and new names are worth keeping.
- [ ] **Criteria:** each one is observable and ends with an `auto:` command that would fail if it broke, or with `human:` steps you could follow in five minutes.
- [ ] **Proof of done:** it proves the criteria, not just "the tests pass".
- [ ] **Design:** nothing contradicts the architecture or the conventions. A spec that changes the design says so, and updates the design doc in the same task.
- [ ] **Slices:** one to four vertical pieces, each about 400 changed lines or fewer with its tests, each leaving the checks green.
- [ ] **Size:** one thing you can test in one sitting. Otherwise, split it into two tasks.
- [ ] **Tier:** `critical` when the task touches privacy, auth, ingest or the writer, a data migration or prod ops; then every agent of the build runs on Opus. A `standard` task gives Sonnet the narrow work (the tests, the verdict, the lab, re-proofs and small fixes) and keeps Opus for the code, the review and the stand.

To ask for changes, edit the spec file, or type them through "Other". Claude re-reads the file and asks again.

---

## What the agents check

| Step | What it does | Outcome |
|---|---|---|
| The stand | Runs the app while the review reads the change, proves each criterion from outside, tries the edges | A bug is fixed test-first in the same round as the review's findings; the proof becomes your lab |
| [Reviewer](../.claude/agents/reviewer.md) | Reads the change against the spec and the conventions, in a fresh context, read-only | Findings graded must-fix, should-fix or nit |
| [Verifier](../.claude/agents/verifier.md) | Runs the standard checks, every `auto:` command, the proof of done and the feature checks; checks the scope and that no test was weakened; read-only | `DONE`, `FAIL` or `NEED_HUMAN`, with evidence per criterion |

**Findings.** Must-fix (wrong behaviour, a privacy, security or tenant problem, a weakened test, an unmet criterion) and should-fix (a real risk) are fixed before your test. Nits are listed and applied only when you ask.

**Verdicts.**
- `DONE`: every criterion is proven, and the `human:` ones are confirmed. Running `/task <ID>` after your test confirms them.
- `FAIL`: Claude fixes it and verifies again. After three FAILs in a row it stops with the report's "To reach DONE" list. The usual causes: the services are down, a command in the spec is wrong, a test is flaky. Fix the cause, then `/task <ID>` again.
- `NEED_HUMAN`: nothing failed, but something needs a person: `human:` steps, a check that runs only on the server, or a criterion too vague to check. Claude lists the commands and asks for their output.

The spec's Review section records every verdict and finding, and what was done about each.

**What you still check yourself:**
- Read the whole diff, and make sure you can explain every function in it.
- Make sure the tests would fail if the feature were removed.
- Look for anything that touches IPs, user agents or logs.
- Ask about anything that surprises you.

The rules that never bend are in [CLAUDE.md](../CLAUDE.md), and in [conventions.md](conventions.md), "Tests written by agents" and "Security and privacy". The agents catch a lot, but you own the code.

---

## Commands

| Command | What it does |
|---|---|
| `/status` | Where things stand: tasks in progress and what each waits on, the next task, git state, open PRs and the fast checks. Changes nothing |
| `/task <ID>` | The next step of the task, from its status |
| `/task <ID> <feedback>` | After your test: a problem (fixed, then you test again), a request ("apply nit 2"), or output a `human:` criterion needs |
| `/verify <ID>` | The verifier on demand: `VERDICT: DONE / FAIL / NEED_HUMAN` with evidence |
| `/commit [hint]` | For work outside a task: one conventional commit of the changes you reviewed, and the PR description in `.git/pr-<branch>.md`. Until the push, a later run amends that commit. Never pushes |
| `/code-review` | Claude Code's built-in bug review of the current diff; an optional second opinion |
| `! <command>` | Runs a shell command yourself, inside the session. Used for `git push`, which Claude may not run |

**Behind the commands,** in `.claude/`:

| Part | Role |
|---|---|
| `skills/task/` | The `/task` procedure and the spec template |
| `skills/commit/` | One commit per run, the message rules, what's never committed, the PR description |
| `skills/status/`, `skills/verify/` | `/status` and `/verify` |
| `agents/test-writer.md` | Writes a slice's failing tests; never touches the implementation |
| `agents/builder.md` | Builds one slice, or one fix, until its tests and the checks are green; never weakens a test |
| `agents/reviewer.md`, `agents/verifier.md` | The review and the verdict; neither can edit files |
| `hooks/protect.sh` | Blocks reading secrets and destructive commands, whatever a prompt says |
| `hooks/read-guard.py` | Blocks Bash commands that print whole files or a whole-tree diff; `bash .claude/hooks/read-guard.test.sh` tests it |
| `hooks/format.sh` | Formats every file Claude writes |
| `settings.json` | What runs without asking, and what is never allowed (push, ssh, `rm -rf`, `.env`) |

The stand and the lab are run by private agents that aren't in the repo.

---

## Git

- **Branch:** `t<nn>-<slug>`, made from an up-to-date `main` when you approve the spec.
- **Two commits per task:** the spec, at approval; then the build in run 2, as one commit with its tests, code, docs and status. Nothing is committed in between.
- **Commits** are conventional (`feat(ingest): ...`, `fix(writer): ...`, `docs(tasks): ...`; [conventions.md](conventions.md), "Git"). pre-commit runs ruff and mypy on each one.
- **Before the push,** `scripts/check.sh --full` runs every check of the apps the branch changes, CI's slow ones included, and `scripts/diff-check.sh` lists what the branch changes.
- **Push and PR:** Claude never pushes. Run 2 writes the PR description to `.git/pr-<ID>.md` and gives you one line to run:

  ```text
  ! git push -u origin t07-slug && gh pr create --draft --title "feat(ingest): ..." --body-file .git/pr-T07.md
  ```

- **CI** runs lint, types and tests against real databases. When it's green, mark the PR ready and merge it yourself.
- **Undoing:**
  - Before the push, ask Claude: the change is amended into the task's commit.
  - To throw the build away before the push: `git reset --hard HEAD~1` (`--soft` keeps the files).
  - After the push, a fix is a new commit. After the merge: `git revert -m 1 <merge commit>`.
- **Work outside a task** stays uncommitted until you run `/commit`.

---

## Without Claude Code

The spec is the contract, and its commands are ordinary shell commands.

1. Pick the first `todo` task in [roadmap.md](roadmap.md) whose dependencies are `done`.
2. Write its spec from `.claude/skills/task/spec-template.md`, and get it approved.
3. Branch, write the tests for each `auto:` criterion, and watch them fail.
4. Implement inside the allowed files, docs included.
5. Run the standard checks, every `auto:` command and every proof-of-done command. [verifier.md](../.claude/agents/verifier.md) is the full checklist, and it works for people too.
6. Update the status in the spec and the roadmap row, and the Now block's Next when the task is done. Flip `features.json` only for checks that ran green. Open the PR from the template.

---

## Debugging

Start with the task's lab: it walks the running app through each place where the task's behaviour is decided.

**In the editor.** `.vscode/launch.json` holds seven debugpy configs, each with the interpreter `apps/backend/.venv/bin/python`. Set a breakpoint and start a config from the debug panel:

| Config | Runs | Reach your breakpoint with |
|---|---|---|
| `api` | the api on port 8000 | `curl` or the browser |
| `ingest` | ingest on port 8001 | `curl` |
| `writer` | `python -m mieru.writer` | an event sent to ingest, or `stream.append` in a test |
| `worker` | `python -m mieru.worker` | its run at startup; restart the config, or wait for the full hour |
| `pytest: current file` | the tests in the open file | the tests themselves |
| `pytest: -k` | the tests matching an expression it asks for | the tests themselves |
| `pytest: e2e` | the pipeline test, which the other two skip | a breakpoint in ingest's route, the writer's `run_once` or the test: all three run in the test's process |

- **No `--reload`.** Reload runs the app in a child process, and the debugger stays attached to the parent. Restart the config after a change.
- **One writer at a time.** A second writer reads as the same consumer, `writer-1`, so the two split the entries and your breakpoint may never be hit.
- **One process per port.** Stop any `uvicorn` already on that port first.
- **`envFile` points at a file that doesn't exist,** so the editor doesn't load `.env` itself. Its parser would keep inline `# comments` in the values, and they would override the app's own reading of `.env`.

**In the terminal**, from `apps/backend`:
- **`breakpoint()`** stops on that line and opens [pdb](https://docs.python.org/3/library/pdb.html#debugger-commands): `p <expr>` prints a value, `n` runs the next line, `s` steps into a call, `c` continues, `q` quits. Remove it before committing.
- **`uv run pytest <path> -k <name> --pdb`** opens pdb where a test fails, with its variables in scope ([`--pdb`](https://docs.pytest.org/en/stable/how-to/failures.html#using-python-library-pdb-with-pytest)).
- **`-s`** shows `print` output, and **`--lf`** reruns only the tests that failed last time.

**The tracker.** `pnpm --dir apps/tracker dev` serves the fixture pages at `http://127.0.0.1:5179/page.html` with the unminified `src/p.js`, and prints each event it receives. Set breakpoints in Chrome's DevTools (Sources, `js/p.js`). To step through one test: `pnpm --dir apps/tracker test -g "<test name>" --debug` opens the Playwright Inspector; `--ui` instead shows every step with its network requests.

**Logs.** Every response carries an `X-Request-Id` header (`curl -i` shows it), and every log line of that request carries the same `request_id`. Locally the logs are readable lines; on the server they are JSON.

---

## Troubleshooting

| Symptom | Cause and fix |
|---|---|
| `Blocked by .claude/hooks/protect.sh: <reason>` | The hook stopped a command that reads secrets or destroys data. It reads the whole command, so a commit message or a search that mentions `.env` or `DROP TABLE` trips it too. Commit from a file (`git commit -F`), rephrase, or run it yourself with `! <command>` |
| `Blocked by .claude/hooks/read-guard.py: <reason>` | Claude tried to print a whole file or a whole-tree `git diff`. It retries with the Read tool or `git diff --stat`; nothing to do. To see the output yourself: `! <command>` |
| `Cannot connect to the Docker daemon` | Start Docker Desktop, then `docker compose up -d` |
| Port 5432 already in use | A local Postgres is running, often Homebrew's: `brew services list`, then e.g. `brew services stop postgresql@18` |
| Port 8000, 8001 or 3000 in use | Another dev server still runs: `lsof -i :8000`, then stop it |
| Integration tests can't connect right after `docker compose up -d` | The services are still starting. Wait until `docker compose ps` shows "healthy" |
| `/task` stopped after three FAILs | Read "To reach DONE" in the report, fix the cause, then `/task <ID>` again |
| `/task` says the working tree isn't clean | A new task starts from a clean `main`. Commit the unrelated changes (`/commit`) or stash them |
| `/task`, `/verify` or `/status` is unknown | Claude Code reads `.claude/` at start. Restart it after pulling changes to `.claude/` |
| `uv.lock` changed unexpectedly | Something ran `uv sync` or `uv add`. Check with `git diff apps/backend/uv.lock`, and restore it if unintended |
| pre-commit doesn't run on commit | `pre-commit install` in the repo root |
