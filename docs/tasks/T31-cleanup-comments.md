---
id: T31
title: Cleanup comments
status: done           # spec | build | test | done
features: []
depends: []
branch: t31-cleanup-comments
---

# T31 Cleanup comments

## Goal
The code keeps only the comments a line needs: the reason it would otherwise look wrong or be "simplified" into a bug. Comments that repeat a name or the next line, section headers and links from code to docs go. No behaviour changes anywhere. The rule is written down in `docs/conventions.md` section 4, "Comments", so new code follows it.

A light task: it changes no behaviour, so it has no stand and no lab. It runs in two parts, one commit each:
- **Part A** (this branch, from `main`): the web app, the backend, the tracker, the docs.
- **Part B** (after T25 merges, which changes most infra files): Dockerfiles, compose files, `ops/`, `apps/web/deploy/`, `scripts/`, `.github/workflows/`.

## Context pack
- **Docs:** `docs/conventions.md` section 4, "Comments" (the rule), and its Python bullet on docstrings.
- **Rules for this task:**
  - Only comments change. Code, strings, docstrings (backend), blank lines that separate blocks, and formatting stay.
  - Remove: a comment or JSDoc that repeats a function's, component's, hook's or query's name or type; section headers; a description of the next line; every link from code to docs (doc paths, "section N", "decision N", story ids like D4).
  - Keep, shortened to one line where possible: an ordering that matters (shutdown, flush before delete), a lock or race (`FOR SHARE`, a recheck after a write), a privacy or timing reason (same work for an unknown email, IP never stored), a library or platform quirk (a ClickHouse parameter named after a setting, `replace` rather than `push`), a limit's reason.
  - Backend: every docstring stays as it is. Only `#` comments change.
  - Untouched: generated files (`apps/web/src/api/schema.d.ts`, `apps/web/src/routeTree.gen.ts`), directives (`# noqa`, `# type: ignore`, `eslint-disable`, `@ts-expect-error`, `# syntax=`, `shellcheck`), shebangs, `.env.example`.
  - A test's comment stays when it explains why a fixture or a wait is shaped as it is; a comment that restates the test's name goes.

## Scope
- **In:** comments in `apps/web/src`, `apps/backend/src`, `apps/tracker` (part A); the infra files listed in Goal (part B).
- **Out:** `apps/backend/tests` beyond a comment that links to docs; docs content other than the comment rule.
- **Files allowed to change:**
  - Part A: `apps/web/src/**` (not the generated files), `apps/backend/src/**`, `apps/tracker/src/p.js`, `apps/tracker/test/*.js`, `apps/tracker/playwright.config.js`, `docs/conventions.md`, `docs/architecture/README.md`.
  - Part B: `compose.yaml`, `compose.prod.yaml`, `apps/backend/Dockerfile`, `apps/web/Dockerfile`, `ops/**`, `apps/web/deploy/*.sh`, `scripts/*.sh`, `.github/workflows/*.yml`; `ops/README.md` for a how-to an operator still needs that lived only in a comment.
  - The spec and `docs/roadmap.md`.

## Interfaces
None change.

## Acceptance criteria
1. Every changed `.py` parses to the same AST as on `main` (docstrings are in the AST, so they are unchanged too). (auto: a script compares `ast.dump(ast.parse(...))` of `main` and the tree for each file in `git diff --name-only main -- apps/backend/src`)
2. Every changed `.ts`, `.tsx` and `.js` transpiles, with `removeComments`, to the same output as on `main`. (auto: a script runs `ts.transpileModule` from `apps/web`'s TypeScript on both versions)
3. The standard checks pass: `scripts/check.sh web --full` (the journeys only when no other stand holds :8000 and :3000), `scripts/check.sh tracker`, and for the backend ruff, ruff format, mypy and the unit tests. (auto)
4. No comment in `apps/web/src`, `apps/backend/src` or `apps/tracker/src` links to docs. (auto: `git grep -nE '(#|//|\*).*(\.md\b|section [0-9]|decision [0-9]+|\(D[0-9]\)|\b(A|D|I)[0-9]\b)' -- apps/web/src apps/backend/src apps/tracker/src ':!*schema.d.ts' ':!*routeTree.gen.ts'` prints nothing)
5. Part B: every removed or added line in the infra diff is a comment or a blank line; `docker compose -f compose.prod.yaml config -q` passes; `bash -n` passes for each changed `.sh`; `ops/backup/backup.test.sh`, `apps/web/deploy/install.test.sh` and Alloy's `validate` pass. (auto)
6. The comments a reviewer reads as traps (ordering, locks, privacy, quirks) are still there. (human: the `reviewer`'s pass over the diff, then the developer in Cursor)

## Slices
1. **Web dashboard:** `apps/web/src/features/dashboard/**`. Criteria 2-4.
2. **Rest of web:** the other files of `apps/web/src`, tests and MSW handlers included. Criteria 2-4.
3. **Backend and tracker:** `apps/backend/src/**`, `apps/tracker`. Criteria 1, 3, 4.
4. **Infra (part B):** after T25 merges and a rebase on `main`. Criterion 5.

## Tests to write
None: no behaviour changes. Criteria 1 and 2 prove it.

## Proof of done
Criteria 1, 2 and 5 are the proof; their scripts print `changed code: 0`.

## Notes
- Comment lines on `main` before the task: web 605 (`apps/web/src`, `.ts`/`.tsx`, without the generated files), backend 225 (`#` lines in `apps/backend/src`), tracker 11.
- Built in a git worktree, since T25 was in build on its own branch in the main checkout at the same time. Part B waits for T25's merge because T25 changes `compose.prod.yaml`, the Caddyfile, `ops/bootstrap.sh`, `ops/backup/*` and `ci.yml`.
- The roadmap row conflicts with T25's roadmap changes at the rebase; keep both.

**Build progress**
- Worktree `.claude/worktrees/t31` from `main` (dbc7165); docs: the "Comments" rule in conventions section 4, the T31 roadmap row. Proof scripts (AST, transpile) self-tested: a removed comment passes, a code edit fails.
- Slices 1-3 sent to three builders in parallel, one folder set each.
- Slices 1-3 done: 99 files, +114 −564. Comment lines: web 605 → 175, backend `#` 225 → 218 (docstrings untouched), tracker 11 → 6. AST check: 13 files, changed code 0. Transpile check (react-jsx, token stream, trailing commas ignored): 83 files, changed code 0. The tracker build is byte-identical to main's. Doc-link grep: 0. Checks: web typecheck, lint, vitest 295, build and size within budgets; tracker 26; backend ruff, format, mypy, unit 1004. Journeys not run: T25's stand may hold :8000 and :3000, and the token check covers them.
- 2026-12-17: T25 merged (ce4979f). Rebased the worktree on `origin/main` through a temporary WIP commit, undone after; `docs/roadmap.md` resolved by keeping both (main's Now block and T25/T29/T30 rows, plus the T31 row and T31 in T26's and T27's depends; "Cleanup comments" dropped from After the MVP). `stream.py` and `layout.md` merged clean. Slice 4 has no tests to write: comments only, criterion 5 proves it.
- Slice 4 done: 32 infra files and `ops/README.md`, +115 −485; infra comment lines 810 → 458. Proof `comments_only.py` (scratchpad, self-test 13/13): changed code 0; rendered compose config byte-identical to main's. Criterion 5: compose config -q, bash -n (14), backup.test.sh 33, install.test.sh, Alloy validate, `tf.sh check` all exit 0; actionlint not installed. `stream.py` AST equals main's after the rebase; backend unit 1008. Decisions: `ops/server.env.example` and `ops/rehearsal.env` stay untouched like `.env.example` (their `ops/README.md` pointers are for the operator who fills them in); the scripts' `--help` headers (`check.sh`, `diff-check.sh`) are usage text, kept; `terraform fmt` aligns `=` across a map, so a comment between entries in `synthetic.tf` stays. Allowed-files line reordered so `diff-check.sh` reads the compose files as root files.
- Part B review: 0 must-fix, 2 should-fix, 5 nits. Fixed: `alerting.tf` says again that alert emails stop at Grafana 14 (proof: changed code 0, `tf.sh check` ok). For the developer: the 5 files outside the spec (`.claude/hooks/protect.sh`, `protect.test.sh`, `.claude/settings.json`, `docs/reference/layout.md`, `docs/workflow.md`), the stand-cleanup hook change from before this task, which loosens the `rm -rf` deny.
- Run 2, 2026-12-17: the developer's request: drop the stand `rm -rf` bypass; Claude asks the developer to clean up a stand, as before. Reverted to main: `.claude/hooks/protect.sh`, `.claude/settings.json` (`rm -rf *` back in deny, the stand allows gone), `docs/reference/layout.md`, `docs/workflow.md`; `protect.test.sh` deleted. diff-check scope: clean.
- The first transpile check kept `JsxEmit.Preserve` (a removed `{/* */}` left `{}`) and compared text (a prettier join showed as a change); rewritten to compare tokens under react-jsx.

## Review

**Reviewer, 2026-12-15:** 1 must-fix, 4 should-fix, 5 nits; all applied.
1. [must-fix, fixed] `apps/web/src/features/dashboard/BreakdownDialog.tsx`: the reason for `enabled: open` was deleted with the JSDoc; restored as one line.
2. [should-fix, fixed] `search.ts` and `routes/_app/sites/$siteId/index.tsx`: the reasons for the 366-day, 2,000-character and 2^31-1 limits restored.
3. [should-fix, fixed] `docs/conventions.md`: "a limit's reason" added to the keep list; how-to "not into comments in the config", and `docs/architecture/README.md` aligned.
4. [nits, fixed] one zod/mini line in every file; sonner's CSS variables explained; RegisterForm's wording; narrating comments dropped in `seed.py`, `stats/queries.py` and two web tests.

**Part A, 2026-12-15:** 103 files, +123 −573. Comment lines: web 605 → 178, backend `#` 225 → 215, tracker 11 → 6; doc links in code 24 → 0. AST 14 files and tokens 85 files: changed code 0. web, tracker, backend lint, types and unit tests (1004) green. Backend integration tests didn't run in the worktree, which has no backend settings file; the AST check makes them redundant here.

**Part B, 2026-12-17:** 32 infra files and `ops/README.md`, +115 −485; infra comment lines 810 → 458. Reviewer: 0 must-fix, 1 should-fix fixed (`alerting.tf`'s Grafana 14 deadline), 5 nits left. Verifier NEED_HUMAN, nothing failed: criteria 1 (14 py), 2 (85 ts/js) and 5 (32 infra) print changed code 0; compose configs byte-identical to main's; bash -n, backup.test.sh 33, install.test.sh, Alloy validate, `tf.sh check` exit 0; web typecheck, lint, vitest 295, build and size, tracker 26, backend ruff, format, mypy, unit 1008. Open: criterion 6 (the developer in Cursor); web journeys can't start the api in the worktree (no backend settings file), the token check stands in. Outside the spec, kept out of T31's commit: `.claude/hooks/protect.sh`, `protect.test.sh`, `.claude/settings.json`, `docs/reference/layout.md`, `docs/workflow.md`.

**Done, 2026-12-17:** verifier DONE after run 2's revert of the stand `rm -rf` bypass: AST 14 files, tokens 85 files, infra 32 files, all `changed code: 0`; doc-link grep empty; scope clean; criterion 6 confirmed by the developer; the web journeys run in the PR's CI. Two commits, part A and part B.
