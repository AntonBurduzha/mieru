---
id: T35
title: Simplify and dedupe ops
status: build
features: []
depends: [T34]
branch: t35-simplify-dedupe-ops
---

# T35 Simplify and dedupe ops

## Goal
The ops scripts, their shell tests, the Grafana Terraform and CI say each thing once: one test library, a shorter `deploy.sh`, shared backup helpers, `for_each` resources with `moved` blocks, one place for the image builds and checks. Every deploy, backup, Terraform plan and CI result stays the same, and no shell test is lost.

## Context pack
- **Docs:** `docs/conventions.md` section 4 "Comments" (what a comment may say) and sections 6.7-6.8 (what runs where; `git mv` and the removed-test rule); `docs/architecture/decisions/deployment.md` rows 34, 46, 57, 85, 86 (the forced command, the restart order, a rollback across a migration, what a deploy brings, how the Terraform is applied); `ops/README.md` sections 6, 10, 11, 16-19 (the steps and commands these scripts document); `docs/reference/layout.md`, the `.github/`, `scripts/` and `ops/` rows.
- **Code to follow:** `ops/backup/lib.sh` (a sourced helper file, bash 3.2, `|| return 1` inside `$(...)`); `ops/grafana/synthetic.tf:12-79` (a `locals` map and `for_each`, the shape the rule groups and dashboards take); `ops/grafana/tf.sh` (`check` runs fmt, init without a backend, validate, with no secrets).
- **Rules for this task:**
  - Behaviour is unchanged. Every existing assertion in a `*.test.sh` stays. No call line of `start`, `pass`, `fail` or `fail_run` is edited: `scripts/diff-check.sh` reports a removed one as a removed test. Helper blocks and runner loops leave the tests whole, as removed definitions only.
  - The test library keeps the bare names `die`, `start`, `pass`, `fail`, `fail_run`, `count_lines`; `start` takes `[CRIT] CHECK`. New names take a `tl_` prefix. It has no top-level `set`, `trap`, `cd` or `mktemp`, writes nothing next to itself, and runs on bash 3.2: no `mapfile`, `declare -A`, `${v,,}`, `[[ -v ]]`, nor an empty `"${a[@]}"` under `set -u`.
  - The runner keeps `set +e; ( set -e; "$check" ); status=$?; set -e`: an `if !` or `||` form turns `errexit` off inside every check.
  - `deploy.sh` sources nothing: stage 1 also runs through `bash -s` (the rollback in README section 10), and `deploy.test.sh` commits a fixed file list (`TREE`). It stays `ops/deploy.sh`, mode 755, everything inside `main`, `main "$@"` last, the fd 9 lock kept across the exec. Every docker argv, order and message `deploy.test.sh` checks stays as it is.
  - `ops/backup/lib.sh` stays bash 3.2 (restore runs on the Mac) and keeps `check_remote_env`, `rclone_bytes`, the `rclone/rclone:x.y.z` string and no value under `bash -x`. `restore-check.sh` keeps exit 2 for a bad argument.
  - Terraform: each renamed address gets a `moved` block; the rendered `jsonencode` stays byte-identical, so a plan shows only moves.
  - `publish` stays its own job, the only one with `packages: write`; only `image` writes the build cache.
  - Comments follow conventions section 4: none that repeats the code, no links to docs.

## Scope
- **In:** `ops/testlib.sh` for the five shell tests; CI's `ops` job running `scripts/diff-check.test.sh`; `deploy.sh` with one restart, one wait, one run and one pull helper; `pg_query`, `read_manifest`, `backups_volume` and a manifest filter for `remote_stamps` in `ops/backup/lib.sh`; the Server and Pipeline rule groups and the two dashboards as `for_each` resources with `moved` blocks; the image builds and smoke checks in one composite action used by `image` and `publish`.
- **Out:** a lib shared by every ops script (stage 1 and `bootstrap.sh` run through `bash -s`; the saving is two lines a script); the Web rule group folded in (another data source, time range and models); YAML anchors for the repeated `services` blocks; shellcheck and actionlint as CI jobs (T26).
- **Files allowed to change:**
  - `ops/testlib.sh` (new), `ops/deploy.test.sh`, `ops/server-env.test.sh`, `ops/secrets.test.sh`, `ops/backup/backup.test.sh`, `scripts/diff-check.test.sh`
  - `ops/deploy.sh`, `ops/backup/lib.sh`, `ops/backup/backup.sh`, `ops/backup/restore.sh`, `ops/backup/restore-check.sh`
  - `ops/grafana/alerting.tf`, `ops/grafana/dashboards.tf`, `ops/grafana/moved.tf` (new)
  - `.github/workflows/ci.yml`, `.github/actions/images/action.yml` (new)
  - `ops/README.md`, `docs/reference/layout.md`, `docs/conventions.md` (section 6.7), `CLAUDE.md` (Commands)
  - The spec, `docs/roadmap.md` and `docs/features.json`.

## Interfaces
- `ops/testlib.sh`, sourced after a test's `cd` to the repo root: `die MSG...` (exit 2, never touches `$WORK`); `start [CRIT] CHECK`; `pass`; `fail MSG...` (touches `$WORK/reported` when `WORK` is set); `fail_run MSG...`; `count_lines STR`; `tl_redact_file PATTERNS` (the awk fixed-string redaction); `tl_store_names` (the names in `ops/server.env.example`); `tl_run_checks CHECK...` (each in a subshell, then `N of M checks failed` or `all N checks passed`). Knobs: `TL_NAME`, `TL_CRIT` (criterion for a one-argument `start`), `TL_TAIL`, `TL_OUT`, an optional `tl_fail_run_extra` hook (deploy's fake call log).
- `ops/backup/lib.sh` adds: `pg_query [psql option...] SQL`; `read_manifest STAMP` (prints the counts, returns 1 on failure; each caller keeps its message and exit code); `backups_volume` (the clickhouse `/backups` volume or a die); `remote_stamps --with-manifest` (only stamps with a `.counts` file).
- Terraform: `grafana_rule_group.server` and `.pipeline` become `grafana_rule_group.prom["server"]` and `["pipeline"]`; `grafana_dashboard.server` and `.pipeline` become `grafana_dashboard.this["server"]` and `["pipeline"]`; `grafana_rule_group.web` stays.
- `.github/actions/images/action.yml` (composite): inputs `app-tags`, `web-tags`, `labels` (default empty), `cache-to` (boolean, default false). Steps: buildx, `ops/fetch-geoip.sh`, the `mieru-app` build, its three `docker run` checks, the `mieru-web` build, `install.test.sh`.

## Acceptance criteria
1. Every shell test sources `ops/testlib.sh`, and none defines its own `die`, `start`, `pass`, `fail`, `fail_run` or runner loop. (auto: `! grep -nE '^(die|start|pass|fail|fail_run)\(\)' ops/*.test.sh ops/backup/backup.test.sh scripts/diff-check.test.sh && test "$(grep -l 'ops/testlib.sh' ops/*.test.sh ops/backup/backup.test.sh scripts/diff-check.test.sh | wc -l)" -eq 5`)
2. No test is lost: `grep -cE '^[[:space:]]*start[[:space:]]'` gives deploy 13 (12 and the new restart test), server-env 19, secrets 19, backup 33, diff-check 14, and diff-check reports no removed test or assertion. (auto: those five counts, then `scripts/diff-check.sh --spec docs/tasks/T35-simplify-dedupe-ops.md`)
3. The shell tests pass, and CI's `ops` job runs `scripts/diff-check.test.sh`. (auto: `bash ops/server-env.test.sh && bash ops/secrets.test.sh && bash scripts/diff-check.test.sh && bash ops/backup/backup.test.sh && docker run --rm -v "$PWD:/repo:ro" -w /repo buildpack-deps:noble-scm ops/deploy.test.sh && grep -q 'scripts/diff-check.test.sh' .github/workflows/ci.yml`)
4. `deploy.sh` has one restart function over one service list, one wait helper, one compose-run helper and one pull helper, is at most 340 lines, and sources nothing; a new test pins the restart order (writer, worker, ingest-1, ingest-2, api) and its `up -d --no-deps --force-recreate --wait --wait-timeout 60` argv. (auto: `test "$(wc -l < ops/deploy.sh)" -le 340 && ! grep -nE '^[[:space:]]*(source|\.) ' ops/deploy.sh`, plus the deploy test of criterion 3)
5. `pg_query`, `read_manifest` and `backups_volume` are defined once, in `ops/backup/lib.sh`, and the backup scripts call them. (auto: `test "$(cat ops/backup/*.sh | grep -cE '^(pg_query|read_manifest|backups_volume)\(\)')" -eq 3 && test "$(grep -cE '^(pg_query|read_manifest|backups_volume)\(\)' ops/backup/lib.sh)" -eq 3`, plus `backup.test.sh`)
6. The Server and Pipeline rule groups are one `for_each` resource, the dashboards another, with four `moved` blocks; the config checks. (auto: `ops/grafana/tf.sh check && test "$(grep -c '^moved' ops/grafana/moved.tf)" -eq 4`) A real plan shows only moves. (human: `ops/secrets.sh grafana -- ops/grafana/tf.sh plan`, or the PR's `grafana.yml` plan summary: four "has moved to" and `Plan: 0 to add, 0 to change, 0 to destroy.`)
7. The image builds and checks live once, in `.github/actions/images`, used by `image` and `publish`. (auto: `docker run --rm -v "$PWD:/repo:ro" -w /repo rhysd/actionlint:1.7.12 -color && test "$(grep -c 'uses: ./.github/actions/images' .github/workflows/ci.yml)" -eq 2 && ! grep -q 'install.test.sh' .github/workflows/ci.yml`) The PR's `image` job is green, and after the merge `publish` and the deploy are. (human: the Actions tab)

## Slices
1. **Test library:** the five tests share `ops/testlib.sh`; CI runs `diff-check.test.sh`. Criteria 1, 2, 3. Files: `ops/testlib.sh`, the five `*.test.sh`, `.github/workflows/ci.yml` (`ops` job), `docs/reference/layout.md`, `CLAUDE.md`. About 300 lines.
2. **`deploy.sh` and the backup helpers:** the restart test first, then the merged deploy functions and the lib helpers. Criteria 2, 3, 4, 5. Files: `ops/deploy.test.sh`, `ops/deploy.sh`, `ops/backup/{lib,backup,restore,restore-check}.sh`, `ops/README.md` where a step's wording moves. About 300 lines.
3. **Terraform:** the `for_each` rule group and dashboards, `moved.tf`. Criterion 6. Files: `ops/grafana/{alerting,dashboards,moved}.tf`, `ops/README.md` section 18 if it names an address. About 120 lines.
4. **CI images:** the composite action, used by both jobs. Criterion 7. Files: `.github/actions/images/action.yml`, `.github/workflows/ci.yml`, `docs/conventions.md` section 6.7, `docs/reference/layout.md`. About 150 lines.

## Tests to write
- **Slice 1:** none: the change is the test harness itself, proven by criterion 2's counts and criterion 3's suites.
- **Slice 2:** `ops/deploy.test.sh::test_restart_order`: the five services' `compose up` calls come in decision 46's order, each with `-d --no-deps --force-recreate --wait --wait-timeout 60`, after the migrations (criterion 4). A characterization test: it passes before the refactor and must still pass after.
- **Slices 3, 4:** none: `tf.sh check`, actionlint, the plan and CI prove them.

## Proof of done
- `docker run --rm -v "$PWD:/repo:ro" -w /repo koalaman/shellcheck:v0.11.0 ops/testlib.sh` exits 0.
- Both images built locally and the action's three `docker run` checks and `install.test.sh` run against them, exit 0.

## Notes
From the run-1 read of the code (line numbers at the spec commit):
- **Shell tests.** Helper blocks: deploy.test.sh 45-64 (`start CRIT CHECK`, `fail_run` tails 15 lines of `$LAST_OUT` and 5 of `$CASE/calls`, `redact` is a sed over `$MARK`), server-env.test.sh 42-63 (`start CHECK`, criterion 1, tail 10, awk `redact`), secrets.test.sh 470-496 (criterion 2, awk `redact` over `$WORK/patterns`, `count_lines` 496), backup.test.sh 53-68 (no `reported` marker, `pass` also counts `CHECKS`, tail 20, sed `redact` with labels), diff-check.test.sh 27-40 (`CRITERION`, tails `$OUT`, no redact). Runner loops, the same apart from the name: deploy 787-813, server-env 545-569, secrets 1037-1061, diff-check 298-320. The store-names awk: deploy 30-33, server-env 24-27, secrets 23-26. backup.test.sh has no runner: its `check_*` run in order from `main` and depend on each other; keep that, share only the helpers. diff-check.test.sh's heredoc at 63-94 is a fixture with its own `start`/`fail`: never touch it. Keep in each file: the fakes, the run wrappers, backup's compose helpers and `cleanup` trap, deploy's `redact`.
- **Library location.** `ops/testlib.sh`, not `*.test.sh` (diff-check would count it as a test). Every test `cd`s to the repo root first, so `. ops/testlib.sh` works from `scripts/` and in deploy's read-only container. deploy.test.sh's `TREE` (line 24) need not change: the cloned `deploy.sh` doesn't source the lib.
- **deploy.sh.** `restart` and `restart_background` (224-245) differ only in the die text and the wait; `wait_ready` and `wait_started` (201-222) are the same deadline loop; keep the string match on `logs` (the pipefail comment at 216-217). `docker compose -f compose.prod.yaml run --rm --no-deps -T api` with `MIERU_TAG` at 117, 130 and `infra_compose` 266; pulls at 94, 142; the logs hint three times (208, 219, 326); warnings at 168, 172, 280; `set_tag` 199 is `set_env "MIERU_TAG=$SHA"`; `has_web` runs three times. Keep the `apply` fallback at 103-107 for parity. The 10 s pause after ingest-1 stays.
- **Backup.** `read_manifest`: restore.sh 57-62 (exit 1, passphrase hint), restore-check.sh 36-41 (`die_usage`, exit 2, prints the counts). psql: restore.sh 64, restore-check.sh 46 and 59 (`-F $'\t'`). `latest_stamp` restore.sh 44-54 vs lib's `remote_stamps` 144-152 (`--files-only`, stamps with a `.counts`). The volume line at backup.sh 84 and restore.sh 82. backup.test.sh sources lib.sh through `bash -c` (768, 795), so a source inside lib.sh would need `${BASH_SOURCE[0]}`.
- **Terraform.** Synthetic checks already use `for_each`, rule groups `dynamic "rule"`; no `moved` block exists. `grafana_rule_group.server` 206-260 and `.pipeline` 263-316 differ only in `name` and their local map. `tf.sh` runs `hashicorp/terraform:1.17.3` (`required_version ~> 1.17.0`, provider grafana 5.3.0); state in R2 with no lock, applies serialised by `grafana.yml`'s concurrency group. The plan needs the store's values: `qa` tries it only if `infisical` is logged in.
- **CI.** `image` 223-263 and `publish` 266-326 repeat buildx, geoip, both builds, three checks and `install.test.sh`; tags (`:ci` vs GHCR `:sha` and `:main`), the source label and `cache-to` differ. A local action needs the checkout first, which both jobs do. `publish` runs only on `main`. Cached local images: `rhysd/actionlint:1.7.12`, `koalaman/shellcheck:v0.11.0`, `hashicorp/terraform:1.17.3`.

**Build progress**

## Review
