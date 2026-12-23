---
id: T<NN>
title: <title from docs/roadmap.md>
status: spec           # spec | build | test | done
features: []           # ids from docs/features.json, e.g. [I1]
depends: []            # task ids, e.g. [T05]
branch: t<nn>-<slug>
tier: standard         # standard | critical: privacy, auth, ingest or the writer, data migrations, prod ops
---

<!-- Keep the spec under 150 lines, plus at most about 30 for Review. It is public: write it in English, with no links to private files. It is for the agents and the record. The developer's hands-on walkthrough, the debug lab, is the private docs/learn/T<NN>-<slug>.md. -->

# T<NN> <title>

## Goal
One or two sentences: what works afterwards that didn't before, and for whom.

## Context pack
Everything the build reads before the code. `test-writer`, `builder` and `reviewer` read only this; a doc not named here is opened only to settle a specific doubt. Name sections, never a whole long doc; they are read by heading (`grep -n '^#' <doc>`, then Read with `offset` and `limit`).
- **Docs:** `docs/frontend.md` "Data layer" and "The dashboard"; `docs/architecture/read-path.md` "Buckets"; `docs/conventions.md` "Tests written by agents"; `docs/reference/backend-names.md` "Names by area", "Stats". One line each on why it matters here.
- **Code to follow:** `path/to/file.py:12`, and what the pattern there is.
- **Rules for this task:** 5-15 lines, each one rule from those docs as it applies here ("Stats requests take their parameters from `statsParams`; the chart metric never asks the API"). A rule the build could break goes here even if the doc says it too.

## Scope
- **In:** the behaviour this task adds or changes.
- **Out:** what a reader might expect here but is left for later. Name the task that does it.
- **Files allowed to change:**
  - Exact paths or narrow globs, including the tests and every doc this task updates.
  - The spec, `docs/roadmap.md` and `docs/features.json` are always allowed.

## Interfaces
Exact names and shapes that other code relies on: function signatures, endpoints with their request and response bodies, settings, Redis keys, table columns, component props. Take the names from `docs/conventions.md` "Shared interfaces" and `docs/reference/backend-names.md` when they exist there.

## Acceptance criteria
Each criterion is observable and ends with how it is proven:
- `auto:` a command that exits 0 only when the criterion holds;
- `human:` steps a person follows.

1. Given ..., when ..., then ... (auto: `uv run --directory apps/backend pytest tests/unit/core/test_config.py -k unset_env`)
2. ... (human: run X, open Y, expect Z)

## Slices
The build runs one slice at a time, each in fresh agents: `test-writer` writes its tests, then `builder` makes them pass. A slice is a vertical piece that leaves every check green: about 400 changed lines or fewer, tests included. One slice for a small task, at most four; more than that means two tasks.

1. **<name>:** what works after it, in one sentence. Criteria 1, 2. Files: `path/a.py`, `path/b.tsx`, and the docs it updates. About 300 lines.
2. ...

## Tests to write
Grouped by slice.
- **Slice 1:** `tests/unit/<area>/test_<module>.py::test_<behaviour>`: proves criterion 1
- ...

## Proof of done
The verifier always runs:
- the standard checks for every app the diff touches (lint, format, types, the full test suite);
- every `auto:` command;
- the feature checks;
- the scope and test-integrity checks.

List here only what else proves this task, as commands run from the repo root, each with the output that proves it. If nothing else is needed, write "Nothing beyond the standard checks."

## Notes
What the build needs and the spec doesn't say (written at gate 1). Then **Build progress**, one line per step, so an interrupted build resumes: each slice (tests, files, lines, checks), the stand, the review, the verdict. Decisions made during the build that matter only to this task, and open questions, one or two lines each. A decision that outlives the task goes into its topic's design doc, as the design plus one sentence of why when someone might otherwise undo it.

## Review
Filled in by `/task`, in this compact form:

**Reviewer, <date>:** <n> must-fix, <n> should-fix, <n> nits.
1. [must-fix, fixed] `path:line`: what broke, and what changed.
2. [nit, left] `path:line`: what it is.

**Verifier, <date>: <VERDICT>.** 1 pass (exit 0) · 2 pass · 3 human: confirmed in run 2 · Scope clean · Test integrity clean.

**Done, <date>:** what the developer confirmed; final verdict DONE.
