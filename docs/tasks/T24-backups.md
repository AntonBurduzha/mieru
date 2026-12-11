---
id: T24
title: Backups
status: build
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
- **Out:**
  - An alert on a failed backup: the logs are in journald, and the alert is an open question for T25.
  - Hetzner's whole-disk backups: off for cost (decision 77).
  - A drill on a second server, and the DNS switch: written in the runbook, not run (decision 78).
  - Incremental ClickHouse backups.
  - Redis: the stream only holds events on their way to ClickHouse.
- **Files allowed to change:**
  - New: `ops/backup/lib.sh`, `ops/backup/backup.sh`, `ops/backup/restore.sh`, `ops/backup/restore-check.sh`, `ops/backup/backup.test.sh`, `ops/backup/systemd/mieru-backup@.service`, `ops/backup/systemd/mieru-backup-postgres.timer`, `ops/backup/systemd/mieru-backup-clickhouse.timer`, `ops/clickhouse/backups.xml`.
  - `compose.prod.yaml`, `ops/bootstrap.sh`, `ops/server.env.example`, `ops/README.md`, `.github/workflows/ci.yml`.
  - `docs/architecture/deployment.md`, `docs/architecture/decisions.md`, `docs/architecture/decisions/deployment.md`, `docs/reference/layout.md`.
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

**Build progress:**

## Review
