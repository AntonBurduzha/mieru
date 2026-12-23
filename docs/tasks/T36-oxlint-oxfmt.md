---
id: T36
title: oxlint and oxfmt in the web app
status: done
features: []
depends: [T34]
branch: t36-oxlint-oxfmt
---

# T36 oxlint and oxfmt in the web app

## Goal
The web app is linted by oxlint (type-aware, with the TanStack plugins) and formatted by oxfmt (semicolons, Tailwind classes sorted); ESLint and Prettier are gone, and `pnpm lint` checks the formatting too, so CI and `scripts/check.sh` catch an unformatted file for the first time.

## Context pack
- **Docs:** `docs/conventions.md` section 6 "TypeScript and React" (the tool lines this task rewrites) and 6.7 (what runs where); `docs/reference/layout.md` the `apps/web` block (config files, `package.json` scripts); `docs/architecture/decisions/frontend.md` row 88 (the shape of a decision row; decision 89 goes after it).
- **Code to follow:**
  - `apps/web/eslint.config.js`: every rule set and option that must carry over (see the rules below).
  - `apps/web/.prettierrc.json`, `apps/web/.prettierignore`: the format options and ignores that carry over, except `semi`.
  - `apps/web/package.json` scripts `lint`, `format`, `api:types`; `.claude/hooks/format.sh` (the web branch of the TS/JS/CSS case).
  - `scripts/check.sh` and `.github/workflows/ci.yml` run `pnpm lint`; neither changes.
- **Rules for this task:**
  - No rule is dropped silently. The ESLint config runs js recommended, typescript-eslint `strictTypeChecked`, react-hooks `recommended-latest`, jsx-a11y recommended, TanStack Query and Router `flat/recommended`, plus `only-throw-error` with its allow list (`Redirect`, `NotFoundError` from `@tanstack/router-core`) and `restrict-template-expressions` with `allowNumber`. Each gets an oxlint equivalent: native, type-aware (`oxlint-tsgolint`) or a JS plugin, with the same options. Start from `npx @oxlint/migrate --type-aware` and review its output by hand. A rule oxlint can't run goes into Notes with its reason.
  - A JS plugin whose name clashes with a native plugin (`react`, `jsx-a11y`, `typescript`, ...) is loaded under an alias, e.g. `{ "name": "react-hooks-js", "specifier": "eslint-plugin-react-hooks" }`, only for rules the native plugin lacks (the React Compiler rules).
  - `dangerouslySetInnerHTML` stays an error: `no-restricted-syntax` with the same selector if oxlint supports it, else `react/no-danger` at `error`. Keep the "why" comment (frontend.md section 8).
  - `lint` is `oxlint` (type-aware, warnings denied, unused disable directives reported) `&& oxfmt --check && steiger ./src`; type-aware and the flags may live in the config's `options` instead of the command line.
  - oxfmt: `semi: true`, `singleQuote: true`, `printWidth: 100`, `sortTailwindcss: { stylesheet: "./src/app/styles.css", functions: ["cn", "cva"] }`, `sortImports` left off, `ignorePatterns` carrying over every `.prettierignore` line.
  - Exact versions in `package.json`, as everywhere. If pnpm's release-age check refuses the newest, take the newest it allows; add no `minimumReleaseAgeExclude` entry for them.
  - `typecheck` stays `tsc -b` on TypeScript 6; the tsconfigs change only in `tsconfig.node.json`'s `include`.
  - Source edits beyond oxfmt's output: only the disable comments (renamed or removed when unused) and fixes an oxlint rule asks for, with no change in behaviour. Never delete, skip or weaken a test.
  - Keep the comments of the old configs that still apply (why a rule is off or has its option) in the new ones.
  - The tracker is out: the hook keeps its pinned prettier fallback for files outside `apps/web`.

## Scope
- **In:** oxfmt in place of Prettier, with the reformat of the whole app to semicolons and sorted classes; oxlint in place of ESLint with the same rules; formatting checked by `pnpm lint`; the format hook, the docs and decision 89 following.
- **Out:** the tracker's tooling; TypeScript 7; running the two probe scripts in CI (they run by hand after an oxlint or oxfmt bump, as the conventions will say); the backend.
- **Files allowed to change:**
  - `apps/web/package.json`, `apps/web/pnpm-lock.yaml`, `apps/web/pnpm-workspace.yaml`
  - new `apps/web/.oxfmtrc.json` and `apps/web/.oxlintrc.json` (or their `.jsonc` names if the comments need it)
  - deleted `apps/web/.prettierrc.json`, `apps/web/.prettierignore`, `apps/web/eslint.config.js`
  - `apps/web/tsconfig.node.json`, `apps/web/knip.json`
  - new `apps/web/scripts/format-probe.sh`, `apps/web/scripts/lint-probe.sh`
  - every tracked file under `apps/web`, for oxfmt's output only; files in `apps/web/src` also for the disable comments and rule fixes above
  - `.claude/hooks/format.sh`, `.claude/agents/reviewer.md`
  - `CLAUDE.md`, `docs/conventions.md`, `docs/reference/layout.md`, `docs/architecture/decisions.md`, `docs/architecture/decisions/frontend.md`
  - new `.git-blame-ignore-revs` (at Finish)
  - this spec, `docs/roadmap.md`, `docs/features.json`

## Interfaces
- `apps/web/package.json` scripts: `lint` as above; `format` is `oxfmt` (writes); `api:types` ends with `oxfmt src/shared/api/schema.d.ts` instead of prettier.
- `apps/web/scripts/format-probe.sh`: run from anywhere, exits 0 only when oxfmt, with the app's config, sorts the classes of a `className` string and of a `cn(...)` call and adds semicolons; writes its probe under `apps/web/src`, removes it on exit (`trap`), and leaves no trace in `git status`.
- `apps/web/scripts/lint-probe.sh`: same shape; one probe `.tsx` with one violation per kept rule; exits 0 only when `oxlint` exits non-zero and its output names every rule in its list, printing the missing ones otherwise.
- `.git-blame-ignore-revs`: one comment line, then the reformat commit's full hash.

## Acceptance criteria
1. ESLint, Prettier and their configs are gone. (auto: `! grep -Eq '"(eslint|@eslint/js|typescript-eslint|globals|eslint-plugin-jsx-a11y|prettier|prettier-plugin-tailwindcss)":' apps/web/package.json && ! ls apps/web/eslint.config.js apps/web/.prettierrc.json apps/web/.prettierignore 2>/dev/null`)
2. Every file oxfmt covers is formatted, with semicolons. (auto: `pnpm --dir apps/web exec oxfmt --check && grep -q ';$' apps/web/src/app/main.tsx`)
3. oxfmt sorts Tailwind classes in `className` and in `cn()`. (auto: `bash apps/web/scripts/format-probe.sh`)
4. `pnpm lint` runs oxlint type-aware, the format check and Steiger, and passes. (auto: `grep -Eq '"lint": "oxlint[^"]*&& oxfmt --check && steiger ./src"' apps/web/package.json && grep -Eq 'type-aware|"typeAware": true' apps/web/package.json apps/web/.oxlintrc.json* && pnpm --dir apps/web lint`)
5. The kept rules still fire: a probe is rejected naming `no-danger` or `no-restricted-syntax`, `no-floating-promises`, `only-throw-error`, `rules-of-hooks`, `alt-text`, one TanStack Query rule and one TanStack Router rule. (auto: `bash apps/web/scripts/lint-probe.sh`)
6. The API types regenerate with no diff. (auto: `pnpm --dir apps/web api:types && git diff --exit-code apps/web/src/shared/api/schema.d.ts`)
7. The format hook formats a web file Claude writes with oxfmt. (auto: `f=apps/web/src/hook-probe.ts; printf 'export const a = 1\n' > $f; printf '{"tool_input":{"file_path":"%s"}}' "$PWD/$f" | CLAUDE_PROJECT_DIR=$PWD bash .claude/hooks/format.sh; grep -q '= 1;$' $f; s=$?; rm -f $f; exit $s`)
8. The build, its size budgets and the journeys still pass. (auto: `scripts/check.sh web --full`)
9. The docs name oxlint and oxfmt and no longer ESLint or Prettier for the web, and decision 89 records the choice. (auto: `! grep -nE 'ESLint|Prettier|prettier|eslint\.config' CLAUDE.md docs/conventions.md docs/reference/layout.md .claude/agents/reviewer.md && grep -q '^| 89 |' docs/architecture/decisions.md && grep -q '^| 89 |' docs/architecture/decisions/frontend.md`)
10. The reformat is its own commit, and blame skips it. (human: at Finish, `git log --oneline main..HEAD` shows the spec, `style(web): reformat with oxfmt`, then the switch; `.git-blame-ignore-revs` holds the reformat's hash)

## Slices
1. **oxfmt replaces Prettier:** the app is formatted by oxfmt with semicolons and sorted classes, `lint` checks it (still with ESLint), and `api:types` and the hook use oxfmt. Criteria 2, 3, 6, 7, and 1 for Prettier. Files: `package.json`, the lockfile, `.oxfmtrc.json`, the two deleted Prettier files, `format-probe.sh`, `.claude/hooks/format.sh`, then the reformat. About 150 lines by hand; the reformat (about 150 files) is mechanical and not counted.
2. **oxlint replaces ESLint, and the docs:** `lint` runs oxlint with every kept rule, the disable comments follow, the docs and decision 89 name the new tools. Criteria 1, 4, 5, 8, 9. Files: `package.json`, the lockfile, `.oxlintrc.json`, `eslint.config.js` deleted, `tsconfig.node.json`, `knip.json`, `lint-probe.sh`, files in `src` with disable comments or findings, `reviewer.md`, `CLAUDE.md`, `conventions.md`, `layout.md`, the two decision files. About 350 lines.

## Tests to write
- **Slice 1:** `apps/web/scripts/format-probe.sh`: proves criterion 3 (fails now: oxfmt isn't installed).
- **Slice 2:** `apps/web/scripts/lint-probe.sh`: proves criterion 5 (fails now: oxlint isn't installed, and ESLint names no `no-danger`).

## Proof of done
- `bash apps/web/scripts/format-probe.sh` and `bash apps/web/scripts/lint-probe.sh`: exit 0.
- `scripts/diff-check.sh --spec docs/tasks/T36-oxlint-oxfmt.md`: the only changes in `apps/web/src`, `apps/web/e2e` and `apps/web/scripts/*.mjs` beyond oxfmt's output are the disable comments and the rule fixes named in Notes. To see them: `git stash`, run the final oxfmt over the base tree, and diff against the stash (the Finish procedure below does the same).

## Notes
**From the spec session (2026-12-23):**
- Versions on npm: oxlint 1.99.0 and oxfmt 0.84.0 (both 2026-12-21), oxlint-tsgolint 7.1.2000 (2026-12-17), `@oxlint/migrate` 1.99.0. pnpm 12 refuses releases younger than its minimum release age: if 1.99/0.84 are refused, take 1.98.0 / 0.83.0 (2026-12-14).
- From oxc.rs (Context7 was over quota; check against the installed versions with `--help` and `oxlint --rules`):
  - Config files: `.oxlintrc.json` / `.oxlintrc.jsonc` / `oxlint.config.ts`; keys `plugins`, `jsPlugins`, `rules`, `overrides` (`files`, `rules`, `env`, `globals`, `plugins`, `jsPlugins`), `ignorePatterns`, `env`, `globals`, `categories`, `settings`, `options` (`typeAware`, `typeCheck`, `maxWarnings`, `denyWarnings`, `reportUnusedDisableDirectives`; root config only).
  - JS plugins are alpha; rules that need type information or a custom parser don't run there. Rules are enabled one by one as `<plugin>/<rule>`; the docs show no way to enable a plugin's preset, so list the TanStack presets' rules explicitly. A TanStack rule that needs types (check `@tanstack/eslint-plugin-query`'s `no-void-query-fn`) goes into Notes as not run.
  - Native: `typescript` (on by default), `react` (off by default; includes the react-hooks rules, `react/rules-of-hooks`, `react/exhaustive-deps`, some React Compiler rules), `jsx-a11y` (off by default). Reserved names need an alias for a JS plugin.
  - Type-aware: `--type-aware` or `options.typeAware`, through `oxlint-tsgolint` (TypeScript 7 semantics: `baseUrl` unsupported, TS 6 deprecations reported). Our tsconfigs use neither. Rule options follow typescript-eslint's.
  - `eslint-disable*` comments are honoured (`options.respectEslintDisableDirectives` defaults to true); oxlint may print rules as `typescript-eslint(no-deprecated)` but accepts `@typescript-eslint/...` in comments. Check each of the 7 comments in `src` with `--report-unused-disable-directives`. `src/app/routeTree.gen.ts` (generated, `/* eslint-disable */`) stays in `ignorePatterns`.
  - oxfmt: `.oxfmtrc.json`; defaults `printWidth` 100, `semi` true, `singleQuote` false, `trailingComma` "all"; reads `.gitignore` and `.prettierignore` (move the lines into `ignorePatterns`, then delete the file); `--check`, `--migrate=prettier` (a starting point); formats JS/TS, JSON, CSS, YAML, Markdown and HTML natively; `sortImports` off by default; about 96% of files match Prettier.
- Nothing checks web formatting today: `pnpm lint` was `eslint --max-warnings 0 && steiger ./src`. Adding `oxfmt --check` to `lint` is how CI and `check.sh` get it, unchanged.
- Docs that name the old tools: `CLAUDE.md` line 72; `docs/conventions.md` lines 125-126 (drop "TypeScript stays on the newest version typescript-eslint supports, and ESLint on 9 ..."; add one line: after an oxlint or oxfmt bump, run `scripts/lint-probe.sh` and `scripts/format-probe.sh`); `docs/reference/layout.md` lines 91, 95 (and list the two probe scripts); `.claude/agents/reviewer.md` line 50. The `eslint-disable` directive in conventions' comment rules (line 142) stays: oxlint honours it.
- knip (run with `pnpm dlx`, not in CI) may report the JS-plugin packages as unused, since only `.oxlintrc.json` names them: add them to `knip.json`'s `ignoreDependencies` if it does.
- Risks: pnpm may ask to approve build scripts for the new packages (they ship platform binaries as optional dependencies, so normally none); the lockfile must hold the Linux binaries for CI and the `mieru-web` Docker build (`apps/web/Dockerfile` runs `pnpm install --frozen-lockfile`, devDependencies included).
- Decision 89, "How the web app is linted and formatted": oxlint (type-aware through oxlint-tsgolint, the TanStack plugins as JS plugins) and oxfmt with Tailwind sorting, `semi: true`, formatting checked in `pnpm lint`; why: one fast Rust toolchain, Tailwind sorting without a plugin; alternative: Biome (no type-aware rules, no TanStack plugins).

**From the build (slice 2):**
- Versions: oxlint 1.99.0, oxlint-tsgolint 7.1.2000 (release age accepted). Config `apps/web/.oxlintrc.jsonc` (comments), from `npx @oxlint/migrate@1.99.0 --type-aware`, reviewed by hand; type-aware, `denyWarnings` and `reportUnusedDisableDirectives: "error"` live in its `options`, so `lint` is `oxlint && oxfmt --check && steiger ./src`. The resolved ESLint rules of `src/app/main.tsx`, `e2e/auth.spec.ts` and `scripts/size.mjs` were compared with the new config: the only gaps are the rules below.
- Rules oxlint can't run, with their reason:
  - `no-restricted-syntax` (the `dangerouslySetInnerHTML` selector): ESLint core only, not in oxlint; `react/no-danger` at `error` stands in, with the frontend.md section 8 comment.
  - `@tanstack/query/no-void-query-fn`: needs type information, which JS plugins don't get (it returns early without `parserServices.program`); left out of the config, with a comment.
  - `@tanstack/query/no-rest-destructuring`: runs, but its branch for a custom hook's query result needs types, so only direct `useQuery`-style calls are checked.
  - `no-dupe-args`, `no-octal`: no oxlint rule; both are syntax errors in strict-mode ES modules, which every file is (`no-dupe-args` was already off for TS).
  - React Compiler `config` and `gating` (react-hooks `recommended-latest`): oxlint's react plugin lacks them. Dropped at the review, with `eslint-plugin-react-hooks` and its `react-hooks-js` alias: config and gating validate React Compiler options the app doesn't set (gating errors come only from `dynamicGating`, config errors from options such as `sources`), so they can never fire, and they cost about 0.7 s of oxlint's ~1.4 s. `rules-of-hooks` and `exhaustive-deps` run in oxlint's native react plugin.
- Carried over in another form: `no-undef` (oxlint nursery) and `typescript/no-unnecessary-condition` (nursery) enabled by name; `no-undef` only on `**/*.{js,mjs}`, as typescript-eslint turned it off for TS. `no-unused-vars` takes `["error", {}]`: oxlint's default ignores `^_` names, typescript-eslint's doesn't. `jsx-a11y/control-has-associated-label` and `anchor-ambiguous-text` were off in the preset and are dropped (the former's `includeRoles` option doesn't exist in oxlint). The `steiger.config.ts` `allowDefaultProject` setting and its comment are gone: oxlint-tsgolint infers a project for a file in no tsconfig.
- Source edits beyond oxfmt's output: none. All 7 `eslint-disable-next-line` comments in `src` are still needed (each rule fires with its comment stripped) and are honoured as they are; oxlint reported no finding in the app.
- `eslint` 9.39.5 stays in the lockfile, not in `package.json`: pnpm installs it as the peer of the TanStack plugins. The lockfile holds oxlint's `linux-x64-gnu`, `linux-x64-musl`, `linux-arm64-gnu` and `linux-arm64-musl` bindings; oxlint-tsgolint ships one `linux-x64` and one `linux-arm64` binary (no libc split). knip (`pnpm dlx knip@6`) reports nothing, so `knip.json` is unchanged.

**Finish makes two commits (the developer's choice at gate 1):** `style(web): reformat with oxfmt` first, oxfmt's output only, green under the old tools (no web format check exists before this task); then the switch, with `.git-blame-ignore-revs` naming the first. PRs merge with merge commits, so the hash survives; tell the developer not to squash. Procedure:
1. `git add -A && git commit -qm wip && git tag t36-final` (the final tree).
2. Back to the spec commit's tree without `--hard`: `git restore --source=HEAD~1 --staged --worktree -- .` and remove the files the task added (listed by `git diff --name-only --diff-filter=A HEAD~1 HEAD`); then `git reset -q --soft HEAD~1`.
3. `git checkout t36-final -- apps/web/.oxfmtrc.json`, run `pnpm --dir apps/web exec oxfmt` (node_modules still holds oxfmt), unstage and remove `.oxfmtrc.json`, and commit the rest as `style(web): reformat with oxfmt`.
4. `git restore --source=t36-final --staged --worktree -- .`, write `.git-blame-ignore-revs` with the first commit's hash, and commit through the commit skill.
5. `git diff t36-final HEAD --stat` must list only `.git-blame-ignore-revs`; then `git tag -d t36-final`.

**Build progress:**
- Run 1 started with "without lab" (2026-12-23): no lab, and no `qa` stand either, since the stand exists to feed the lab and this task changes tooling, not app behaviour; the `auto:` criteria and the journeys (criterion 8) stand in for it.
- Slice 1 tests: `apps/web/scripts/format-probe.sh` (4 checks: `className` sorted, `cn()` sorted, two semicolon lines); fails now with "oxfmt is not installed". Validated against Prettier with semis forced on (passes) and the app's config (semicolon checks fail).
- Slice 1 built: oxfmt 0.84.0 (release age accepted), `.oxfmtrc.json` from `--migrate=prettier` plus `semi: true` and `sortPackageJson: false` (keeps `package.json` key order); Prettier files deleted; hook runs `apps/web/node_modules/.bin/oxfmt` from `apps/web`, tracker keeps prettier. By hand: `package.json` +4 −5, `format.sh` +14 −9, `.oxfmtrc.json` 19; reformat 148 files. Criteria 1 (Prettier half), 2, 3, 7 pass; 6 passes only once the reformatted `schema.d.ts` is committed (the reformat changes it against HEAD; regeneration is byte-identical to oxfmt's output). `check.sh web`: typecheck, lint, vitest 336 ok. For slice 2 and the review: no ESLint rule clashes with oxfmt's output; the lockfile holds oxfmt's linux gnu/musl bindings (check oxlint's too); `prettier` stays in the lockfile through `@tanstack/router-generator`; `diff-check.sh --spec` flags the 148 reformatted files as outside the list and about 659 "removed assertion" lines that are semicolon rewrites.
- Slice 2 tests: `apps/web/scripts/lint-probe.sh` runs the local oxlint with the `lint` script's oxlint flags on one probe `.tsx`; rules: `no-danger|no-restricted-syntax`, `no-floating-promises`, `only-throw-error`, `rules-of-hooks`, `alt-text`, `stable-query-client` (Query), `route-param-names` (Router); matches `<plugin>(<rule>)` or `<plugin>/<rule>:`. ESLint today reports exactly those 7 on the probe; fails now with "oxlint is not installed".
- Slice 2 built: oxlint 1.99.0, oxlint-tsgolint 7.1.2000 (release age accepted); `.oxlintrc.jsonc` 447 lines from `@oxlint/migrate --type-aware`, reviewed by hand; `lint` is `oxlint && oxfmt --check && steiger ./src` with `typeAware`, `denyWarnings`, `reportUnusedDisableDirectives: "error"` in `options`; ESLint deps and `eslint.config.js` gone, `tsconfig.node.json` include −1; docs and decision 89 updated; `knip.json` unchanged (knip reports nothing). Rules not run and carried-over forms in "From the build (slice 2)". No source edits beyond oxfmt: all 7 disable comments still needed. Lockfile: oxlint linux gnu/musl x64/arm64, tsgolint linux x64/arm64. Criteria 1, 3, 4, 5, 9 pass; `check.sh web` ok (lint 2s, was 10s). `eslint` stays in the lockfile as a peer of the TanStack plugins.
- The developer asked for before/after metrics (lint, format, hook, build, sizes, dependencies): "before" on a clone of `main` in the scratchpad, "after" on the final tree, both after slice 2 so no builder skews the times; results go into Review and the PR description.
- Metrics (Apple M1, 8 cores; median of 5 runs after a warm-up; `bench.sh` in the scratchpad; "after" re-measured after the review fixes):

  | | Before (ESLint, Prettier) | After (oxlint, oxfmt) | Change |
  |---|---|---|---|
  | Lint alone | 7.43 s | 0.67 s (type-aware) | 11× faster |
  | Format check | 1.14 s | 0.34 s | 3.4× faster |
  | Format write | 1.30 s | 0.33 s | 3.9× faster |
  | Hook, one file | 0.19 s | 0.07 s | 2.7× faster |
  | `pnpm lint` (whole script, Steiger included) | 8.15 s, no format check | 1.88 s, with format check | 4.3× faster |
  | `pnpm build` | 3.87 s | 3.99-4.33 s over two runs | unchanged by this task (noise) |
  | Gzipped sizes (login, site, CSS) | 142.0 / 203.6 / 9.8 KB | 142.0 / 203.6 / 9.8 KB | identical |
  | Lint/format devDependencies | 10 | 5 | −5 |
  | Packages in the lockfile | 1046 | 882 | −164 |
  | `node_modules` | 595 MB (fresh install) | 647 MB | +52 MB: native binaries for darwin-arm64 (tsgolint 21 MB, oxlint 13 MB, oxfmt 7 MB) |
- Full checks (`check.sh web --full`): typecheck, lint, vitest 336, build and size, journeys 10: 5 ok. QA skipped (see the first line).
- Review: 0 must-fix, 3 should-fix, 2 nits. Fixed by one builder: the hook formats every file under `apps/web` with oxfmt and no longer falls back to prettier there (also nit 4); config and probe headers list the gaps instead of naming T36, decision 89 or the spec; React Compiler `config`/`gating`, the `react-hooks-js` alias and `eslint-plugin-react-hooks` dropped (the developer's choice; lint 1.4 s to 0.67 s); the probes name `.oxlintrc.jsonc` (nit 5). Probes, criteria 1, 4, 5, 7, 9 and `check.sh web` pass. No `(design)` finding, so no second review.
- Verifier: NEED_HUMAN (criterion 10 at Finish; criterion 6's literal command after the reformat commit). Lab skipped ("without lab"). Status: test.

## Review
**Reviewer, 2026-12-23:** 0 must-fix, 3 should-fix, 2 nits.
1. [should-fix, fixed] `.claude/hooks/format.sh`: the hook formatted only TS/JS/CSS while `oxfmt --check` also covers JSON, HTML, YAML and Markdown under `apps/web`, so a Claude edit of `knip.json` would fail lint; the hook now runs oxfmt on every file under `apps/web`.
2. [should-fix, fixed] `apps/web/.oxlintrc.jsonc:1`, both probes: comments named T36, decision 89 and the spec's Notes (conventions section 4); the config header now lists the rules not carried over, with reasons.
3. [should-fix, fixed] `apps/web/.oxlintrc.jsonc`: React Compiler `config` and `gating` (alias `react-hooks-js`) could never fire and cost ~0.7 s per lint; dropped with `eslint-plugin-react-hooks` (the developer's choice), reason in Notes and decision 89.
4. [nit, fixed with 1] `.claude/hooks/format.sh`: without `apps/web/node_modules` a web file fell back to config-less `npx prettier`; the hook now does nothing there.
5. [nit, fixed] the probes named `.oxlintrc.json` where the config is `.oxlintrc.jsonc`.

**Verifier, 2026-12-23: NEED_HUMAN.** 1 pass (exit 0) · 2 pass · 3 pass · 4 pass · 5 pass · 6 regenerated `schema.d.ts` byte-identical to the working copy; the literal `git diff --exit-code` passes only after the reformat commit (rerun at Finish) · 7 pass · 8 pass (`--full` 5 ok, journeys 10) · 9 pass · 10 human: at Finish · Scope clean (149 flagged files are oxfmt output; every web file compared byte for byte with oxfmt over `main`) · Test integrity clean (659 "removed assertion" lines are semicolon rewrites).

**Metrics (before → after, Apple M1, median of 5):** lint 7.43 s → 0.67 s; format check 1.14 s → 0.34 s; format write 1.30 s → 0.33 s; hook 0.19 s → 0.07 s; `pnpm lint` 8.15 s (no format check) → 1.88 s (with it); build and gzipped sizes unchanged; lint/format devDependencies 10 → 5; lockfile packages 1046 → 882; `node_modules` 595 → 647 MB (native binaries).

**Done, 2026-12-23:** the developer ran the checks and reviewed the diff in Zed, and confirmed it works; criterion 10 and criterion 6 as written checked after the two commits; final verdict DONE.
