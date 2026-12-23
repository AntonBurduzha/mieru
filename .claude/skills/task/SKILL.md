---
name: task
description: Run one roadmap task in two runs. Run 1 writes the spec and gets it approved, then, after a `/clear`, builds it and writes the private debug lab. Run 2, after the developer's test, checks, fixes and makes the task's one commit.
argument-hint: <task id, e.g. T07> [feedback from your test]
disable-model-invocation: true
---

# /task

Arguments: `$ARGUMENTS`

This file is the procedure. `docs/workflow.md` explains the same flow to people; you don't need it.

## Start

1. **Parse the arguments.**
   - The first word is the task id: `t7`, `7` and `T7` all become `T07`.
   - Any other text is the developer's feedback for run 2.
   - With no id, stop and print `/task <id> [feedback]`.
2. **Find the task.** Read its row in `docs/roadmap.md` (title, features, depends); stop if there is none. Read the spec `docs/tasks/<ID>-*.md` if it exists.
3. **Dispatch on the spec's status:**

| Spec | Do |
|---|---|
| none | Run 1: Spec, then Gate 1 |
| `spec` | Gate 1: an earlier session ended before the answer |
| `build` | Build. With no Build progress in Notes, start at step 1; otherwise resume where Build progress and `git status` say it stopped |
| `test` | Run 2: Feedback, Finish |
| `done` | Report `gh pr view <branch> --json state,url` and name the next task |

## Rules

- **Two runs per task.**
  - Run 1 has two sessions, split at gate 1 to keep each context small. The first writes the spec and commits it once approved. The developer runs `/clear`, then `/task <ID>`, and the second starts fresh from `status: build`.
  - Run 1 ends when it's the developer's turn: the private debug lab over Claude's code, `docs/learn/<ID>-<slug>.md`.
  - Run 2 ends with the task's one commit.
  - A third run happens only after a reported problem.
- **Commits.**
  - The spec gets its own commit at gate 1.
  - After that, nothing is committed until Finish makes the task's one commit on the task branch.
  - A change before the push is amended into that commit (`git commit --amend --no-edit`). A change after the push goes in a new commit.
- **Status** lives in the spec's frontmatter and in its row in `docs/roadmap.md`. Change both in the same edit. The Now block (Next, Open questions, Updated: today) changes only when Next or an open question does.
- **Docs are yours:**
  - every Markdown file the spec allows;
  - the roadmap and `docs/features.json`;
  - the spec's Notes and Review;
  - the private lab `docs/learn/<ID>-<slug>.md` and its QA notes `docs/learn/<ID>-qa.md`. They are gitignored: never commit them or link to them from a public file.

  The developer never edits docs by hand.
- **Allowed files only.** If the work needs a file outside the spec's list, stop and ask.
- **Subagents** (`test-writer`, `builder`, `reviewer`, `verifier`, and the private `qa` and `lab-writer`) get the spec's path in their prompt, plus what their step names. Keep only their reports in this session.
- **Models.** Opus writes the code and hunts the bugs; Sonnet does the narrow work whose result the next agent checks. The agents' frontmatter sets `test-writer`, `verifier` and `lab-writer` to Sonnet; `builder`, `reviewer` and `qa` inherit this session's model. In the Agent call:
  - `model: "sonnet"` for a `builder` that fixes a failing check (Build step 2) or a verifier's "To reach DONE" list, or applies a nit, and for a `qa` call that proves again or fills a `needs proof`;
  - no `model` for a slice's `builder`, the fix round of the stand's bugs and the review's findings, a problem the developer reported, the first `qa` call and the `reviewer`;
  - a spec with `tier: critical`: `model: "opus"` in every call, the Sonnet agents too.
- **The stand outlives a `qa` call:** every `qa` call of a run reuses the worktree `.claude/worktrees/<ID>-stand`, so its installs are made once. Before the run's end block, remove it with `git worktree remove --force .claude/worktrees/<ID>-stand`, if it exists.
- **Commit messages go in a file.** `.claude/hooks/protect.sh` blocks an inline message that mentions `.env` or a destructive command, so write it to a file and use `git commit -F`.
- **End every run with a short block:** what happened, the status now, and the exact command the developer runs next.

## Run 1

### Spec

1. **Start from `main`.** The tree must be clean; if it isn't, list the changes and stop. Then run `git switch main && git pull --ff-only`.
2. **Check the dependencies.** If one isn't `done` in the roadmap, name it and stop, unless the developer confirms they want to go ahead.
3. **Read,** long docs by section (`grep -n '^#' <doc>`, then Read with `offset` and `limit`):
   - the feature entries in `docs/features.json`, and their stories in `docs/product.md`;
   - `docs/architecture/README.md`, then only the topic files the task touches;
   - `docs/conventions.md`, and `docs/reference/backend-names.md` for backend interfaces;
   - `docs/frontend.md`, the sections the web work touches;
   - the code the task changes, and the installed versions.

   Don't read an earlier spec as an example: the template is the shape. Every path, name and API in the spec must match the repo as it is.
4. **Write `docs/tasks/<ID>-<slug>.md`** from `.claude/skills/task/spec-template.md`.
   - The slug is 2-4 words from the title, in kebab case. The branch is `<id lowercase>-<slug>`.
   - The `tier` is `critical` when the task touches privacy, auth, ingest or the writer, a data migration or prod ops, and `standard` otherwise.
   - Every criterion has an `auto:` command or `human:` steps.
   - The allowed files are specific, and include every doc the task changes.
   - The Context pack names the sections and code the build needs, and the task's rules, so the build reads nothing else to start.
   - The Slices cut the work into one to four vertical pieces of about 400 changed lines or fewer, tests included, each leaving the checks green. Size them from the code you read. "Tests to write" groups the tests by slice. More than four slices means two tasks: propose the split at gate 1.
5. **Set `status: spec`** in the spec and in the roadmap row.

### Gate 1

1. **Show** the goal, the criteria (one line each), the slices (one line each, with their size), the allowed files, the `tier` with its reason in one line, and any decision the developer might disagree with.
2. **Ask with AskUserQuestion:** "Approve the <ID> spec? The build starts in a fresh session." The options are "Approve" and "Not now"; changes come as text through "Other".
3. **Re-read the spec file,** since the developer may have edited it while the question waited.
   - Changes asked for: apply them, and ask again.
   - "Not now": stop, and leave the status as it is.
4. **Approve:**
   - The tree must hold only the spec and the roadmap.
   - `git switch -c <branch>`.
   - Set `status: build`.
   - Before the commit, write into the spec's Notes what the build needs and the spec doesn't say: findings from the code you read, versions, risks, the patterns to follow. The next session sees only the files.
   - Commit both files as `docs(tasks): <ID> spec`.
   - Stop. End the session with: "Spec committed on `<branch>`, status: build. Next: `/clear`, then `/task <ID>`." Don't start the build in this session.

### Build

This session is the orchestrator. Subagents read the docs and the code, write the tests and the code, and run the stand. This session holds the spec, `git status`, the checks' summary lines and the subagents' reports. Never read source code, tests or docs here, and never edit code: a fix of any size goes to a `builder`. After each step, add its line to Build progress in Notes, so an interrupted run resumes there.

1. **Each slice, in order:**
   1. **Tests.** `test-writer` with the slice's number. From its report and `git status --short`, check that it touched only test files, that every `auto:` criterion of the slice has a test, and that each test fails because the behaviour is missing. Close gaps with the same agent (SendMessage). A slice with nothing to test (shell, CI) skips this step: note why.
   2. **Code.** `builder` with the slice's number and the test files. It implements the slice, gets `scripts/check.sh` green and updates the slice's docs.
   3. **Its report.** A test it finds wrong or a file outside the allowed list goes to the developer, with its reason, through AskUserQuestion; so does a spec gap the spec can't settle. Send the answer back (SendMessage). Then write the slice's line: tests, files, lines, checks, and the decisions the next slices need.
2. **Full checks:** `scripts/check.sh --full`. A failing step goes to a `builder`, with its name and its log in `.check/`.
Steps 3-6 run independent agents side by side: launch them in one message and wait for every report. Two rules keep that safe. A `builder` never runs alongside another agent, because `qa` copies the tree into its stand when it starts and the others read the tree as it is. And after any `builder`, the scenarios its fix touched are proven again before the lab is written.

3. **QA and review, together.** Launch both in one message:
   - `qa` with the notes' path `docs/learn/<ID>-qa.md` (private, like the lab). It runs the app on a stand, proves each criterion from outside, records every proven command and output the lab needs, and returns bugs with repros.
   - `reviewer` once, over the whole change.
4. **One fix round.** Send every bug from `qa` (each gets a failing test first, then the fix) and every must-fix and should-fix finding, verbatim, to one `builder`. Leave the nits. Run the `reviewer` again over the fix only when a finding was `(design)` or the fix changed more than ~100 lines. With no bugs and no findings, skip to step 5.
5. **Verify, and prove the fixes again, together.** In one message:
   - `verifier`;
   - after a fix round, one `qa` call for the scenarios the fixes touched and for each gap the review left that shows from outside. It proves them and changes no code.

   On FAIL, the verifier's "To reach DONE" list goes to a `builder`; then, in one message, the `verifier` again and a `qa` call for the scenarios that fix touched. After three FAILs in a row: record the last report in Review, keep `status: build`, and stop with that list.
6. **The lab,** once the last `qa` call is in: `lab-writer` with the QA notes' path and the lab's path `docs/learn/<ID>-<slug>.md`. It can run while the verifier from step 5 is still working. It writes from the notes, with no stand, and marks each proof the notes lack with `<!-- needs proof: ... -->`. For those: one `qa` call proves them into the notes, then `lab-writer` fills them in (SendMessage). Don't read the lab back; `grep -c 'needs proof' <lab>` must print 0.
7. **Fill in the Review section** in the template's compact form.
8. **Set `status: test`.** End the run with:
   - the verdict, one line per criterion;
   - the nits, numbered;
   - the lab's path, and its scenarios, one line each;
   - "Your turn: follow `docs/learn/<ID>-<slug>.md` against the running app, and review the diff in Zed. Works: `/task <ID>`. A problem: `/task <ID> <what's wrong>`. To apply a nit: `/task <ID> apply nit 2`."

   If a `human:` criterion needs evidence only the developer can produce (server output, say), list its commands and ask for their output with `/task <ID>`.

## Run 2

Running `/task <ID>` now means "I tested it and it works". It also confirms the `human:` criteria.

### Feedback (text after the id)

- **Evidence** (pasted output): keep it for Review, and go on.
- **A request** ("apply nit 2"): apply it, and go on.
- **A problem:** a `builder` with the problem in the developer's words reproduces it in a test, fixes it and runs the checks; a fix of a line or two you may make yourself. Then run the `reviewer` (if the fix is more than a few lines) and the `verifier`. A lab line or two the fix moves, fix yourself; when the fix changes what a scenario shows, `qa` proves it again and `lab-writer` rewrites it, one call each, naming the scenario. The lab has no Troubleshooting section.

  Note the problem in Notes, keep the status, and stop: "Test it again, then `/task <ID>`."

### Finish

1. **The verdict must be DONE.**
   - If the tree changed since the last verdict, run the `verifier` again, and tell it the developer has confirmed the `human:` criteria.
   - If it didn't change, the last verdict stands. It counts as DONE when it was DONE, or was NEED_HUMAN only for things the developer has now confirmed or supplied.
   - Otherwise: record it, keep the status, and stop with "To reach DONE".
2. **Flip `passes` to `true`** in `docs/features.json`, only for features whose check the verifier ran and saw exit 0.
3. **Close the task:**
   - Set `status: done`.
   - Set the Now block's Next to the first `todo` task whose dependencies will all be done after this merge.
   - Add the Done line to Review.
4. **Commit:** follow `.claude/skills/commit/SKILL.md`. It makes one commit of everything since the spec commit, and writes the PR description to `.git/pr-<ID>.md`.
5. **Delete the QA notes** `docs/learn/<ID>-qa.md` (the developer's choice at T22): the lab is passed, and nothing reads them after Finish. Keep the lab.
6. **End the run with:**
   - `git log --oneline -1`, then "Look it over in Zed. Anything to change before the push: tell me, and I'll amend it.";
   - `! git push -u origin <branch> && gh pr create --draft --title "<commit subject>" --body-file .git/pr-<ID>.md`;
   - "Mark it ready when CI is green, then merge.";
   - "Next: `/task <next ID>`. It starts from an up-to-date `main`."
