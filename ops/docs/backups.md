# Backups and restore

Postgres is dumped every night at 02:30 UTC and kept 30 days. ClickHouse is backed up every Sunday at 03:00 UTC and kept 28 days. Both are encrypted on the server, then uploaded to the Cloudflare R2 bucket `mieru-backups`. Losing the server loses at most a day of accounts and a week of analytics.

The design is in [deployment.md, "Backups and restore"](../../docs/architecture/deployment.md).

## Set up the R2 bucket

Once, in Cloudflare, R2 Object Storage:

1. Create the bucket `mieru-backups`, location automatic. Its settings show the S3 API URL. The endpoint is that URL without the bucket: `https://<account id>.r2.cloudflarestorage.com`.
2. Manage API tokens, Create API token: permission "Object Read & Write", "Apply to specific buckets only" with `mieru-backups`, no expiry. The page shows the Access Key ID and the Secret Access Key **once**: paste them into the store's `/server` as `R2_ACCESS_KEY_ID` and `R2_SECRET_ACCESS_KEY`, with `R2_ENDPOINT` and `R2_BUCKET` (`mieru-backups`).
3. A second token for the restore drill on the Mac: "Object Read only", on the same bucket only. Its two keys go into the store's `/restore` folder.

**The passphrase.** `BACKUP_PASSPHRASE` encrypts every backup. `ops/secrets.sh generate` sets it in `/server` ([new-server.md, step 6](new-server.md#6-fill-the-stores-server-folder)). Keep a copy in your password manager: losing the store must not lose the backups. Never change it: every backup made before would still need the old one, so `server-env.sh` refuses a new one.

## Check the backups

The timers run each backup as `deploy` in `/srv/mieru`, with `.env` as its environment, and log to journald. A run missed while the server was off starts at the next boot. On the server:

```bash
systemctl list-timers 'mieru-backup*'                 # both timers, with their next run
sudo systemctl start mieru-backup@postgres            # a backup now; returns when it's done
journalctl -u mieru-backup@postgres -n 20 --no-pager
sudo systemctl start mieru-backup@clickhouse
journalctl -u mieru-backup@clickhouse -n 20 --no-pager
```

A success ends with:

```text
backup: postgres 20261223T023000Z uploaded: <n> tables, <rows> rows, <bytes> bytes; pruned <k>
```

`pruned` counts the old backups the run deleted. A failure ends with `backup: <kind> <stamp> failed: <step>; removing its partial objects, pruning nothing`, and `systemctl status mieru-backup@<kind>` shows `failed`. The alerts "Postgres backup stale" (26 h) and "ClickHouse backup stale" (8 days) email you when a backup hasn't succeeded in time ([monitoring.md](monitoring.md#alerts)).

**In the bucket**, each backup is `postgres/<stamp>.dump` or `clickhouse/<stamp>/...`, plus a manifest `<kind>/<stamp>.counts` with every table's row count, all with the suffix `.bin`. File names are readable, contents encrypted. A backup without its manifest is incomplete: a restore never takes it, and the retention deletes it.

## The restore drill

Proves that the backups decrypt, restore and hold every row. It runs on the Mac, from R2 into empty databases of a separate Compose project, `mieru-restore`, and takes under an hour. Run it before a launch, after a change to `ops/backup/`, and every few months.

The restored databases hold production data, accounts and password hashes included, so the last steps delete them. On the Mac, with Docker running:

```bash
ops/secrets.sh restore                          # a bash with the read-only token, endpoint, bucket and passphrase
SECONDS=0
drill() { docker compose -p mieru-restore -f compose.prod.yaml --env-file ops/rehearsal.env "$@"; }
drill down -v                                   # an earlier drill's volumes, if any
drill up -d --wait postgres clickhouse          # empty databases
ops/backup/restore.sh --project mieru-restore --env-file ops/rehearsal.env
# it ends with the check to run: copy its last line, e.g.
ops/backup/restore-check.sh --postgres <stamp> --clickhouse <stamp> --project mieru-restore --env-file ops/rehearsal.env
echo "drill: $((SECONDS / 60)) min $((SECONDS % 60)) s"
drill down -v                                   # the production data leaves the Mac
exit                                            # the secrets leave with the shell
```

`restore.sh` takes the newest complete backup of each kind (`--postgres <stamp>` or `--clickhouse <stamp>` for an older one). It reads both manifests first, so a wrong passphrase stops it before anything is written. It refuses databases that already have tables.

`restore-check.sh` compares every table with its manifest:

```text
restore-check: postgres <stamp>, 0d 9h 12m old
restore-check: clickhouse <stamp>, 2d 9h 0m old
kind        table                                 expected        actual  verdict
postgres    <table>                                 <rows>        <rows>  ok
...
PASS: <n> tables match
drill: <m> min <s> s
```

Exit `0` is `PASS`. Exit `1` ends with `FAIL: <kind>/<table>, ...`, and those lines say `MISMATCH` (`-` as the count means the table is missing). Exit `2` means it couldn't run.

## Recover onto a new server

When the server is lost. Written, not yet rehearsed end to end; the restore drill above proves the restore part.

1. Order the server, its firewall, and bootstrap it: [new-server.md, steps 1 to 3](new-server.md#1-order-the-server).
2. Write its `.env` from the store by hand. The store still holds every value, the same `BACKUP_PASSPHRASE` included (if the store is lost too, the passphrase is in your password manager). On the Mac:

   ```bash
   ssh deploy@<ip> 'cd /srv/mieru && git pull --ff-only && (set -o noclobber; umask 077; echo "MIERU_TAG=$(git rev-parse HEAD)" > .env)'
   ops/secrets.sh server -- bash -c 'for n in $(ops/server-env.sh --names); do printf "%s=%s\n" "$n" "${!n}"; done' |
     ssh deploy@<ip> /srv/mieru/ops/server-env.sh    # server-env: .env written: <n> names; changed: <every name>
   ```

   The first line writes the one line the store doesn't hold (and fails if a `.env` exists). The second pipes the values from Infisical to the server, never into a file or a command line on the Mac.
3. Stop the backup timers until the restore is checked, so that a backup of empty databases never becomes the latest. On the server:

   ```bash
   sudo systemctl stop mieru-backup-postgres.timer mieru-backup-clickhouse.timer
   ```

4. Start only the databases. No deploy yet: a deploy migrates, and the restore refuses databases with tables.

   ```bash
   cd /srv/mieru
   docker compose -f compose.prod.yaml up -d --wait postgres redis clickhouse
   ```

5. Restore and check, with `.env` as the environment:

   ```bash
   ( set -a && . ./.env && set +a && ops/backup/restore.sh )
   ( set -a && . ./.env && set +a && ops/backup/restore-check.sh --postgres <stamp> --clickhouse <stamp> )   # PASS
   ```

6. Switch DNS: the two A records of [new-server.md, step 4](new-server.md#4-dns) to the new IPv4. Lower their TTL to 1 min a few minutes before. Wait until both names resolve to the new IPv4 on `@1.1.1.1` and `@8.8.8.8`. Nothing may start `caddy` before this: Let's Encrypt would reach the old address and fail, and five failures in an hour block the name for an hour.
7. CI's access: [new-server.md, step 7](new-server.md#7-cis-access-to-the-server) (the deploy key and the three `production` variables).
8. One deploy brings up the rest, as on a fresh server: Actions, Deploy, Run workflow, with `main`'s full sha. The migrations find the restored schema and do nothing. Wait for Caddy's two `certificate obtained successfully` lines, then run the checks of [new-server.md, step 8](new-server.md#8-first-deploy).
9. Start the timers again, and run one backup of each kind ([Check the backups](#check-the-backups)):

   ```bash
   sudo systemctl start mieru-backup-postgres.timer mieru-backup-clickhouse.timer
   ```
