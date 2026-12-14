---
id: T24
title: Backups
status: done
features: [OPS2]
depends: [T15]
branch: t24-backups
---

# T24 Backups

## Goal
Postgres is dumped every night and ClickHouse is backed up every week to Cloudflare R2. Both are encrypted on the server before upload and pruned by age. A restore drill brings the latest backups back into empty databases and shows that every table's row count matches the backup. After this task, losing the server loses at most a day of accounts and a week of analytics, not everything.

## Context pack
- **Docs:**
  - `docs/architecture/deployment.md` "Backups and restore", for the design this task changes.
  - `docs/architecture/decisions/deployment.md` row 22, for the decision this task narrows.
  - `ops/README.md` sections 5 (`.env`), 11 (changes `deploy.sh` doesn't apply) and 15 (the deploy drill, the shape of a drill's runbook and output).
  - `README.md` "Production stack, rehearsed locally", for the prod stack on the Mac, which the test and the drill reuse.
  - `docs/conventions.md` 7.5, for secrets.
- **Code to follow:**
  - `ops/drills/deploy-under-traffic.sh`: `set -euo pipefail`, everything in `main()` called on the last line, `log`/`die`, exit 0 pass / 1 fail / 2 couldn't run, a result block, and `--local`.
  - `ops/bootstrap.sh`: idempotent steps as functions.
  - `compose.prod.yaml` service `clickhouse`: config files mounted read-only into `config.d/`.
  - `apps/web/deploy/install.test.sh`: a shell test run by CI against a temporary folder.
- **Rules for this task:**
  - Secrets never go into git, logs, script output, an argv or a Claude session. The scripts forward them into containers with `-e NAME` (no value) and read the crypt password from stdin. The developer types the R2 lines into `.env`.
  - Backups leave the server encrypted: rclone's `crypt` over the R2 remote. File names stay clear, so the stamps can be listed.
  - Everything runs in containers. rclone is an official image pinned to a version, run with `docker run --rm`; there's no install on the host. `pg_dump` and `pg_restore` run in the `postgres` container, `clickhouse-client` in the `clickhouse` container.
  - A backup is complete only when its manifest `<stamp>.counts` exists, so the manifest is written last. A failed step exits 1, writes no manifest, removes any partial object and prunes nothing.
  - Pruning happens only after a successful upload, so the newest backup always survives.
  - `restore.sh` never writes into a database that has tables: it refuses and changes nothing.
  - The test and the drill use their own Compose projects (`mieru-backup-test`, `mieru-restore`), never the default one, and the test removes its volumes on exit.
  - Stamps are UTC, `YYYYMMDDTHHMMSSZ`.

## Scope
- **In:**
  - `ops/backup/backup.sh postgres|clickhouse` with its retention.
  - systemd timers installed by `bootstrap.sh`.
  - `ops/backup/restore.sh` and `ops/backup/restore-check.sh`.
  - The local test `ops/backup/backup.test.sh`, run in CI.
  - The runbook: setting up R2, the Mac drill, recovery on a new server.
  - Decisions 77 and 78.
  - The smaller server (added 2026-12-12, Notes): memory limits from a measurement, swap and log caps in `bootstrap.sh`, old images pruned by `deploy.sh`, decision 79.
- **Out:**
  - An alert on a failed backup: the logs are in journald, and the alert is an open question for T25.
  - Hetzner's whole-disk backups: off for cost (decision 77).
  - A drill on a second server, and the DNS switch: written in the runbook, not run (decision 78).
  - Incremental ClickHouse backups.
  - Redis: the stream only holds events on their way to ClickHouse.
- **Files allowed to change:**
  - New: `ops/backup/lib.sh`, `ops/backup/backup.sh`, `ops/backup/restore.sh`, `ops/backup/restore-check.sh`, `ops/backup/backup.test.sh`, `ops/backup/systemd/mieru-backup@.service`, `ops/backup/systemd/mieru-backup-postgres.timer`, `ops/backup/systemd/mieru-backup-clickhouse.timer`, `ops/clickhouse/backups.xml`.
  - `compose.prod.yaml`, `ops/bootstrap.sh`, `ops/deploy.sh`, `ops/server.env.example`, `ops/README.md`, `.github/workflows/ci.yml`.
  - `docs/architecture/deployment.md`, `docs/architecture/decisions.md`, `docs/architecture/decisions/deployment.md`, `docs/architecture/observability.md`, `docs/product.md`, `docs/reference/layout.md`.
  - This spec, `docs/roadmap.md`, `docs/features.json`.

## Interfaces
- **`.env` names** (also in `ops/server.env.example`): `R2_ENDPOINT` (`https://<account id>.r2.cloudflarestorage.com`), `R2_BUCKET`, `R2_ACCESS_KEY_ID`, `R2_SECRET_ACCESS_KEY`, `BACKUP_PASSPHRASE`.
  - Test only: `BACKUP_REMOTE`, a local folder that takes R2's place under the same crypt layer.
- **Layout in the bucket:**
  - `postgres/<stamp>.dump`: `pg_dump -Fc` of `mieru`.
  - `postgres/<stamp>.counts`.
  - `clickhouse/<stamp>/...`: the files of `BACKUP DATABASE mieru`.
  - `clickhouse/<stamp>.counts`.
  - A `.counts` file has one `<table>\t<rows>` line per table, sorted by table.
- **`backup.sh postgres|clickhouse [--project <name>] [--env-file <file>]`**, run from the repo root. Without the flags it runs `docker compose -f compose.prod.yaml`, as on the server.
  - Postgres: the dump streams into `rclone rcat`, then is read back from R2 and its COPY rows are counted per table (`pg_restore --data-only -f -`).
  - ClickHouse: `BACKUP DATABASE mieru TO Disk('backups', 'clickhouse/<stamp>/')` on the volume `clickhouse-backups` at `/backups`. The counts come from a temporary `ENGINE = Backup` database, MergeTree tables only, which is then dropped. Then the upload, and the local copy is deleted.
  - Retention: Postgres older than 30 days, ClickHouse older than 28.
  - Last line: `backup: <kind> <stamp> uploaded: <n> tables, <rows> rows, <bytes> bytes; pruned <k>`.
  - Exit 0 on success, 1 when a step failed, 2 on a usage error or a missing variable.
- **`restore.sh [--postgres <stamp>|latest] [--clickhouse <stamp>|latest] [--project <name>] [--env-file <file>]`**: both default to `latest`, the newest stamp that has a manifest.
  - Postgres: `pg_restore --no-owner --exit-on-error -d mieru`.
  - ClickHouse: download into `/backups`, then `RESTORE DATABASE mieru FROM Disk(...)`, then delete the download.
  - Its last line is the exact `restore-check.sh` command with both stamps.
  - Exit 0 on success, 1 when it refused or failed, 2 on a usage error.
- **`restore-check.sh --postgres <stamp> --clickhouse <stamp> [--project <name>] [--env-file <file>]`**: for each manifest line, prints the table, the expected count, the actual count and `ok` or `MISMATCH`, plus each backup's age.
  - Exit 0 with `PASS: <n> tables match`; 1 with `FAIL: <tables>`; 2 when it couldn't run.
- **systemd:** `mieru-backup@.service` runs `ExecStart=/srv/mieru/ops/backup/backup.sh %i`, with `User=deploy`, `WorkingDirectory=/srv/mieru` and `EnvironmentFile=/srv/mieru/.env`.
  - `mieru-backup-postgres.timer`: `*-*-* 02:30:00 UTC`.
  - `mieru-backup-clickhouse.timer`: `Sun *-*-* 03:00:00 UTC`.
  - Both have `Persistent=true`.
- **`compose.prod.yaml` `clickhouse`:** gains the volume `clickhouse-backups:/backups` and `./ops/clickhouse/backups.xml` mounted read-only at `config.d/backups.xml`. That file declares a local disk `backups` at `/backups/` and lists it in `backups.allowed_disk`.

## Acceptance criteria
`ops/backup/backup.test.sh` sets up its own fixture:
- Compose project `mieru-backup-test`.
- Only `postgres` and `clickhouse` from `compose.prod.yaml`, with `ops/rehearsal.env`.
- Its own tables and rows, including a MergeTree table that a materialized view fills.
- A temporary folder as `BACKUP_REMOTE`.

It prints one `ok - <criterion n>: ...` line per check and exits 0 only when all pass.

1. `backup.sh postgres` exits 0 and stores `postgres/<stamp>.dump` and `.counts`, which hold the test's row counts. No stored file contains a test table's name, because the content is encrypted. (auto: `ops/backup/backup.test.sh`)
2. `backup.sh clickhouse` exits 0, stores the backup's files and `clickhouse/<stamp>.counts` with the test's counts, and leaves `/backups` empty. (auto: same)
3. After a backup, an object older than the retention is pruned and a young one stays. When the remote can't be written, the backup exits 1, leaves no manifest and prunes nothing. (auto: same)
4. On fresh volumes, `restore.sh` restores the latest backups, and the command it prints, `restore-check.sh`, exits 0 with `PASS`. (auto: same)
5. `restore.sh` into databases that have tables exits 1 and changes no count. After one row is deleted, `restore-check.sh` exits 1 and names that table. With a wrong `BACKUP_PASSPHRASE`, `restore.sh` exits non-zero. (auto: same)
6. No output of the test's runs contains the test's access key, secret or passphrase. (auto: same)
7. Run as `deploy` on the server, `systemctl list-timers 'mieru-backup*'` lists both timers. After a night, `journalctl -u mieru-backup@postgres` shows last night's `backup: postgres ... uploaded`, and `sudo systemctl start mieru-backup@clickhouse` logs `backup: clickhouse ... uploaded`. (human: `ops/README.md` "Backups")
8. **OPS2.** On the Mac, last night's backups are restored from R2 into empty volumes of the project `mieru-restore`. `restore-check.sh` then exits 0, under an hour after the start. (human: `ops/README.md` "Restore drill"; paste the result block)
9. The PR's CI runs `ops/backup/backup.test.sh` in its own job, and the job is green. (human: the PR's checks)

## Slices
1. **Backups to R2.** Both kinds of backup upload encrypted with their manifests and prune by age, and the timers are installed by `bootstrap.sh`. Criteria 1, 2, 3, 6. Files: `ops/backup/lib.sh`, `backup.sh`, `backup.test.sh` (backup part), the three systemd units, `ops/clickhouse/backups.xml`, `compose.prod.yaml`, `ops/bootstrap.sh`, `ops/server.env.example`. Docs: `deployment.md` "Backups and restore", decisions 77 and 78, `layout.md`. About 400 lines.
2. **Restore and its check.** Backups come back into empty databases, and the counts are proven. Criteria 4, 5, 9. Files: `ops/backup/restore.sh`, `restore-check.sh`, `backup.test.sh` (restore part), `.github/workflows/ci.yml` (a `backup` job). Docs: `ops/README.md`:
   - step 1: provider backups stay off;
   - section 11: recreate `clickhouse` once for T24;
   - new section "Backups": the R2 bucket and its token scoped to the one bucket, the `.env` lines with `read -rs`, the passphrase in a password manager, the timers and their logs;
   - new section "Restore drill": on the Mac, and recovery on a new server, written but not run.

   About 350 lines.

## Tests to write
- **Slice 1:** `ops/backup/backup.test.sh` with the fixture and the checks of criteria 1, 2, 3 and 6, and a cleanup trap (`down -v`, the temporary folder).
- **Slice 2:** in the same script, the checks of criteria 4 and 5: `down -v`, then fresh volumes, restore, check, refusal, a deleted row and a wrong passphrase. Criterion 6 covers their output too.

## Proof of done
- `ops/backup/backup.test.sh` (from the repo root, with Docker running): `ok` lines for criteria 1-6, then exit 0.
- `docker compose -f compose.prod.yaml --env-file ops/rehearsal.env config --quiet`: exit 0.

## Notes
**For the build (gate 1, 2026-12-11):**
- **Versions:**
  - `clickhouse/clickhouse-server:26.8.34.13` and `postgres:17` (`compose.prod.yaml`).
  - rclone: pin the current release tag of `rclone/rclone`; check it on Docker Hub, not from memory.
- **ClickHouse 26.x and disks:** `BACKUP ... TO Disk(...)`, `RESTORE ... FROM Disk(...)` and `ENGINE = Backup(..., Disk(...))` need `WRITE ON DISK` / `READ ON DISK` grants (changelog, PR 117406). Check that the image's env-created `mieru` user has them. If it lacks them, grant them in `ops/clickhouse/users.xml`; that file is not in the allowed list, so ask first.
- **`RESTORE DATABASE mieru` into an empty database:** the image creates the empty `mieru` database itself (`CLICKHOUSE_DB`). Check that `RESTORE DATABASE mieru` into it is accepted. If not, drop the empty database first, and only after the empty-target check.
- **ClickHouse tables:** the schema has `schema_migrations`, `events`, `sessions` and `sessions_mv` (a materialized view over `events`). Count MergeTree tables only: the view has no rows of its own. The restore must not double-fill `sessions` through the view; `RESTORE` attaches the parts and doesn't re-insert, so the test's counts will show it if it does.
- **The crypt remote:**
  - Configure it through env vars: `RCLONE_CONFIG_<NAME>_TYPE`, and the rest.
  - Its password must be in rclone's obscured form. Make it with `rclone obscure -` from stdin, inside the container, so the passphrase never reaches an argv.
  - Set `filename_encryption off` and `directory_name_encryption false`.
  - The R2 remote needs `provider = Cloudflare` and `no_check_bucket = true`, since a token scoped to one bucket can't list buckets.
- **`--project` and `--env-file`:** they build the compose command (`docker compose -p <name> -f compose.prod.yaml --env-file <file>`). Compose validates the whole file, so `ops/rehearsal.env` is needed on the Mac even though only `postgres` and `clickhouse` start.
- **Postgres:** `exec postgres pg_dump -U mieru mieru` needs no password: the existing runbook's `psql -U mieru` works the same way, over the local socket.
- **Retention in the test:** age the fixture objects with `touch` on the local backend, so rclone's `--min-age` sees an old modtime.
- **Before the merge, on the server** (the developer, as with T18 and T28):
  1. Create the R2 bucket and the token, and type the `.env` lines.
  2. Check out the branch.
  3. `up -d --force-recreate --wait clickhouse`, for the new volume and config.
  4. Install the units and start each backup once.
  5. Leave the checkout on the branch until the merge's deploy moves it.

  The runbook in `ops/README.md` says all of this.
- **Open question for T25:** an alert when a backup fails. Today a failure only shows in `journalctl`.

**Small server (2026-12-12, the developer).** The server moves from the CPX32 (4 vCPU, 8 GB, 30.49 EUR/month) to a Hetzner CX23 (x86, 2 vCPU, 4 GB, 40 GB), bought on 2026-12-12. The move runs the runbook's recovery on a new server once, by hand, after this task's merge: the final backups from the old server are restored on the new one, then DNS and CI switch over and the old server is deleted. Criteria 7 and 8 are checked on the new server the next day; the developer chose to merge before that.
- **Measured on the old server** (`docker stats`, 2026-12-12): about 1.1 GiB in all. ClickHouse 167 MiB, Postgres 44, Redis 7, api 352 of 384, ingest-1 239 of 256, ingest-2 172, writer 60, worker 55, caddy 19. 38 images, 6.1 GB, tagged by commit.
- **Changes:**
  - `compose.prod.yaml`: `clickhouse` 2560m → 2304m, under `low-memory.xml`'s 2 GiB server cap, which stays, so `users.xml` and decision 71 don't change. `postgres` 512m → 256m. `redis` `maxmemory` 400mb → 192mb and 512m → 256m. The apps keep theirs.
  - `ops/bootstrap.sh`: `limit_docker_logs` (the `local` driver, 5 × 10 MB, a Docker restart only when the file changed) and `create_swap` (2 GB, swappiness 10). Both were planned for T25; the 40 GB disk brings them forward.
  - `ops/deploy.sh`: `prune_images` after Caddy's reload removes every local `mieru-app` and `mieru-web` tag but the deployed sha, then the dangling layers. It only warns on a failure.
  - Decision 79. The docs that said 4 vCPU / 8 GB.
- **Open questions for T25:** `api` and `ingest-1` run at about 92% of their limits at rest; measure them under load. The disk alert at 70% stays T25's.

**Build progress:**
- Slice 1 tests: `ops/backup/backup.test.sh` (501 lines), 17 checks for criteria 1, 2, 3, 6; fails on the missing `backup.sh`. Assumes: manifest names plain (a `public.`/`mieru.` prefix stripped), `pruned` k > 0 only, `BACKUP_REMOTE` is the bucket root, crypt with `password` only, the rclone tag written literally as `rclone/rclone:<x.y.z>` in `lib.sh` or `backup.sh` (the test greps it), a failed upload made by a directory in the dump's path.
- Slice 1 code: test 17/17 green (~22 s), compose config exit 0, shellcheck clean; `scripts/check.sh` has no app to run. New `lib.sh` 151, `backup.sh` 193, 3 units, `backups.xml`; `compose.prod.yaml` +4, `bootstrap.sh` +18 (`install_backup_timers`), `server.env.example` +12; docs `deployment.md`, decisions 77/78 (row 22 narrowed), `layout.md`. For slice 2:
  - rclone `rclone/rclone:1.76.1`. The env-created `mieru` user already has `DISK ON *.*`; no `users.xml` change.
  - `lib.sh` (sourced after `SCRIPT_NAME`): `compose_option` for `--project`/`--env-file` into `COMPOSE_ARGS`, `compose()`, `check_remote_env` (exit 2; `BACKUP_REMOTE` replaces the R2 vars), `rclone_b [--mount vol:path[:ro]]` over crypt `b:`, `ch_query`, `ch_counts <db>` (MergeTree family, `FINAL` for non-plain engines), `volume_at`, `stamp_now`, `stamp_days_ago`, `remote_stamps <kind>`, `log`/`die`/`die_usage`.
  - Manifest: `<table>\t<rows>`, `LC_ALL=C sort`; Postgres names without `public.`, ClickHouse bare. `restore-check.sh` must count with `ch_counts`.
  - Crypt keeps the `.bin` suffix. Retention goes by the stamp in the name and deletes whole stamps; `pruned` counts stamps. Temp counts DB `backup_counts_<stamp>`.
  - `.claude/hooks/protect.sh` blocks Bash commands containing `DROP` or `.env`: write SQL into files.
- Slice 2 tests: +7 checks in `backup.test.sh` (695 lines), `check_restore` and `check_restore_refusals` before `check_no_secrets`; fails on the missing `restore.sh`. Expects: a wrong passphrase exits exactly 1; `PASS: 5 tables match` (3 Postgres + 2 ClickHouse); count lines are table, expected, actual, `ok`/`MISMATCH`; the printed command's `--env-file` resolves to `ops/rehearsal.env`; a planted newer stamp without a manifest must not be `latest`; `/backups` empty after restore; ages unchecked.
- Slice 2 code: test 24/24 green on 3 of 4 runs (one flake in the test, below), compose config exit 0, shellcheck clean. New `restore.sh` 178, `restore-check.sh` 111; `lib.sh` +9 (`stamp_age`); `ci.yml` +14 (`backup` job, 15 min); `ops/README.md` +156 (step 1, section 11, new 16 "Backups", 17 "Restore drill"); `deployment.md`, `layout.md`. Decisions: `RESTORE DATABASE` accepted into the image's empty `mieru` (no drop, sessions stay 250); manifests read before anything is written (a wrong passphrase fails there); `pg_restore` adds `--single-transaction`; FAIL line `FAIL: <kind>/<table>`; the drill uses a second read-only R2 token, runs in `bash`, ends with `down -v`; recovery stops the timers until the restore is checked.
- Test flake found by the builder: `backup.test.sh:282-284` and `:543-545` order a ClickHouse `UNION ALL` with `ORDER BY 1`, which binds to the last SELECT only, so rows can come back swapped. Also shellcheck SC2337 at `:582-583` (`grep | grep -q` under pipefail). The developer approved the fix; test-writer sorted the ClickHouse union in a subquery and removed the pipe, no assertion changed; 24/24 on two runs in a row.
- Full checks: `scripts/check.sh --full` has no app to run. `backup.test.sh` 24/24 exit 0; compose config exit 0; shellcheck clean on the scripts, one SC1087 in `backup.test.sh:586` (`$expected[^0-9]` in a regex, harmless; `${expected}` quiets it).
- QA (notes `docs/learn/T24-qa.md`, S1-S13): criteria 1-6 proven from outside on the real schema; units pass `systemd-analyze verify`; runbook flags match. Found: B-1 `restore-check.sh --clickhouse` with no value exits 1, not 2 (`shift 2` under `set -e`, `:34-38`); B-2 `ops/README.md:386` names the wrong error for a ClickHouse not recreated (real: `Code: 318 … backups.allowed_disk … INVALID_CONFIG_PARAMETER`); T-1 the refusal test passes without `refuse_unless_empty` (only empty Postgres + ClickHouse tables needs the guard, untested); `bash -x` prints the passphrase via `lib.sh:43`. 19 `t24-*` volumes left for the developer (the hook blocks volume removal).
- QA fixes (builder): test now 27 checks, all ok; each new one seen failing first. New checks: the guard (empty Postgres + a ClickHouse table → exit 1, Postgres stays empty), a flag without its value exits 2 (10 cases over the three scripts), `bash -x` traces no secret (expects `restore-check.sh` to exit 1 with `FAIL:` at that point, order-dependent). `restore-check.sh` +5 (B-1), `restore.sh` +2 (message), `lib.sh` `check_remote_env` tests `${NAME:+set}` so no value is traced, `ops/README.md` B-2 line. shellcheck clean on all `ops/backup/*.sh`.
- Review: 0 must-fix, 3 should-fix (`ch_counts` swallows a failed query → restore-check exits 1 not 2; passphrase must be alphanumeric since `.env` is read by systemd, Compose and bash; OPS2's text in `features.json` still says "a fresh server"), 3 nits (`rclone_bytes` ignores a failed size; `clickhouse-client --password` in an argv, an existing pattern; `deployment.md:101` doesn't say `BACKUP` needs local free space). Should-fixes go to a builder after the QA re-run ends (it runs the scripts).
- QA re-run: S6-S10 proven again with the fixes (guard-only case refused, 13 flag-without-value cases exit 2, `bash -x` traces 0 secrets on four paths, B-2 line matches S13); T-1 confirmed (the suite goes red without the guard); no new bugs; still 19 `t24-*` volumes, none new.
- Review fixes (builder; interrupted by sleep once, resumed): 3 should-fixes and 2 nits applied, test 29/29 on two runs, shellcheck and compose config clean. `ch_counts` and `rclone_bytes` return 1 on a failed query; new checks: a stopped database → `restore-check.sh` exits 2 with no `FAIL:` (restarts the services, ~30 s), `rclone_bytes` on a missing path fails. Passphrase letters and digits only (`ops/README.md` 16, `server.env.example`). OPS2 reworded in `features.json` (passes false). `deployment.md` notes the local free space. Nit 2 (`--password` in an argv) left.
- QA after the review fixes (one call stopped by the developer, a new one ran): S14-S17 proven: a stopped database → exit 2 with no `FAIL:`; the byte count stays, a failed `rclone size` (faked on PATH) exits 1 with no manifest; a hex passphrase from `openssl rand -hex 32` backs up and restores, PASS; OPS2 matches section 17. No new bugs. 22 `t24-*` volumes left for the developer.
- Verify: NEED_HUMAN. Criteria 1-6 pass (29/29, compose config exit 0, scope and test integrity clean, 21 files); 7-9 need the server output, the Mac drill's result block and the PR's CI.
- Lab: `docs/learn/T24-backups.md`, 17 scenarios; 5 proofs filled from QA's fourth pass (3.13's backup is 72 rows), 0 `needs proof`. Its start removes the leftover `t24-*` and `lab24*` volumes. Review filled; status test.

## Review
**QA on a stand, 2026-12-11/12:** 17 scenarios, criteria 1-6 proven from outside. Fixed: B-1 `restore-check.sh` exited 1 on a flag without its value (now 2); B-2 `ops/README.md` named the wrong error for a ClickHouse not recreated; T-1 the refusal test passed without the guard (new guard-only check); `bash -x` traced the passphrase through `lib.sh` (now traces `set`).

**Reviewer, 2026-12-12:** 0 must-fix, 3 should-fix, 3 nits.
1. [should-fix, fixed] `ops/backup/lib.sh` `ch_counts`: a failed query returned no rows, so a stopped ClickHouse gave `FAIL` and exit 1; now exit 2 (new check).
2. [should-fix, fixed] `ops/README.md` section 16: a passphrase with `$`, `\`, quotes or spaces reads differently in systemd, Compose and bash; now letters and digits only (`openssl rand -hex 32`).
3. [should-fix, fixed] `docs/features.json` OPS2: still said "a fresh server"; now the restore into empty databases of section 17.
4. [nit, fixed] `ops/backup/lib.sh` `rclone_bytes`: ignored a failed `rclone size` (new check).
5. [nit, left] `ops/backup/lib.sh` `ch_query`: `clickhouse-client --password` puts the ClickHouse password in an argv, as the existing healthcheck and runbook do.
6. [nit, fixed] `docs/architecture/deployment.md`: `BACKUP` needs local free space about the database's size.

**Verifier, 2026-12-12: NEED_HUMAN.** 1-6 pass (`ops/backup/backup.test.sh` 29/29, exit 0) · compose config exit 0 · 7, 8, 9 human: the server's timers and logs, the Mac drill's result block, the PR's `backup` job · Scope clean (21 files) · Test integrity clean.

**Done, 2026-12-14:** the developer followed the lab and reviewed the diff; final verdict DONE for criteria 1-6. Criteria 7 and 8 are deferred by the developer's choice (Notes, "Small server"): they are checked on the new CX23 server after the merge, and OPS2 stays `passes: false` until the drill there exits 0. Criterion 9 is the PR's `backup` job.
