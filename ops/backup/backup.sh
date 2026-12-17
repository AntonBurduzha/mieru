#!/usr/bin/env bash
# Backs up Postgres or ClickHouse to Cloudflare R2, encrypted on the server with rclone crypt,
# then prunes the backups past their retention (docs/architecture/deployment.md "Backups and
# restore"). Run from the repo root; on the server the systemd timers run it as deploy:
#
#   ops/backup/backup.sh postgres|clickhouse [--project <name>] [--env-file <file>]
#
# Needs R2_ENDPOINT, R2_BUCKET, R2_ACCESS_KEY_ID, R2_SECRET_ACCESS_KEY and BACKUP_PASSPHRASE in
# the environment (systemd reads them from /srv/mieru/.env). BACKUP_REMOTE, a local folder,
# takes R2's place for the test.
#
# In the bucket, <stamp> is the run's UTC time, YYYYMMDDTHHMMSSZ:
#   postgres/<stamp>.dump      pg_dump -Fc of mieru, streamed into the upload
#   clickhouse/<stamp>/...     the files of BACKUP DATABASE mieru
#   <kind>/<stamp>.counts      the manifest: <table>\t<rows> per table, sorted by table.
#                              The counts are read from the uploaded backup, and the
#                              manifest is written last: a backup without one is incomplete
#
# With BACKUP_METRICS_DIR set (the systemd unit sets /var/lib/mieru/metrics), a complete
# upload then writes $BACKUP_METRICS_DIR/backup_<kind>.prom, replaced atomically:
#   mieru_backup_last_success_timestamp_seconds{kind="<kind>"} <unix seconds>
# A failed run leaves that file as it was.
#
# Exit 0: uploaded, then pruned. Last line:
#   backup: <kind> <stamp> uploaded: <n> tables, <rows> rows, <bytes> bytes; pruned <k>
# Exit 1: a step failed. Its partial objects are removed, and nothing is pruned.
# Exit 2: a usage error or a missing variable; nothing was done.
set -euo pipefail

readonly SCRIPT_NAME=backup
# shellcheck source=ops/backup/lib.sh
. "$(dirname "$0")/lib.sh"

# Days a backup is kept. Pruning runs only after an upload, so the newest always survives
readonly POSTGRES_DAYS=30
readonly CLICKHOUSE_DAYS=28

KIND=
STAMP=
# What the EXIT trap undoes when the run fails: set once the run starts writing
STARTED=0
DONE=0
STEP=
COUNTS=
BYTES=0
PRUNED=0

usage() {
  printf 'usage: ops/backup/backup.sh postgres|clickhouse [--project <name>] [--env-file <file>]\n' >&2
  exit 2
}

parse_args() {
  [[ $# -ge 1 ]] || usage
  case $1 in
    postgres | clickhouse) KIND=$1 ;;
    *) usage ;;
  esac
  shift
  while [[ $# -gt 0 ]]; do
    compose_option "$1" "${2:-}" || usage
    shift 2
  done
}

# The manifest's totals: tables and rows
count_tables() { grep -c . <<<"$COUNTS" || true; }
count_rows() { awk -F '\t' '{ sum += $2 } END { printf "%d\n", sum }' <<<"$COUNTS"; }

# ---------------------------------------------------------------------------------------
# Postgres

# Rows per table in a dump: pg_restore prints each table's data as a COPY block, one line a
# row (COPY's text format escapes newlines), ended by \.
copy_counts() {
  awk '
    /^COPY / { table = $2; rows[table] = 0; copying = 1; next }
    copying && $0 == "\\." { copying = 0; next }
    copying { rows[table]++ }
    END { for (t in rows) { name = t; sub(/^public\./, "", name); printf "%s\t%d\n", name, rows[t] } }
  ' | LC_ALL=C sort
}

backup_postgres() {
  local dump=postgres/$STAMP.dump
  STEP="dump into $dump"
  # Over the container's local socket: no password
  compose exec -T postgres pg_dump -U mieru -Fc mieru </dev/null | rclone_b rcat "b:$dump"

  # Counted from what was uploaded, read back from the remote
  STEP="count the rows of $dump"
  COUNTS=$(rclone_b cat "b:$dump" </dev/null | compose exec -T postgres pg_restore --data-only -f - | copy_counts)
  STEP="size $dump"
  BYTES=$(rclone_bytes "b:postgres" --include "/$STAMP.dump")
}

# ---------------------------------------------------------------------------------------
# ClickHouse

# The temporary database the counts are read from
counts_db() { printf 'backup_counts_%s\n' "$STAMP"; }

backup_clickhouse() {
  local dir=clickhouse/$STAMP volume db
  db=$(counts_db)
  STEP="BACKUP DATABASE mieru to /backups/$dir"
  ch_query "BACKUP DATABASE mieru TO Disk('backups', '$dir/')" </dev/null >/dev/null

  # The counts of the backup itself, through a read-only database over it
  STEP="count the rows of /backups/$dir"
  ch_query "CREATE DATABASE $db ENGINE = Backup('mieru', Disk('backups', '$dir/'))" </dev/null
  COUNTS=$(ch_counts "$db" </dev/null)
  ch_query "DROP DATABASE $db SYNC" </dev/null

  STEP="upload /backups/$dir"
  volume=$(volume_at clickhouse /backups) || die "no volume at /backups in clickhouse: recreate clickhouse"
  rclone_b --mount "$volume:/backups:ro" copy "/backups/$dir" "b:$dir" </dev/null
  STEP="size $dir"
  BYTES=$(rclone_bytes "b:$dir")

  STEP="empty /backups/$dir"
  compose exec -T clickhouse rm -rf "/backups/$dir" </dev/null
}

# ---------------------------------------------------------------------------------------
# Manifest, retention, failure

write_manifest() {
  STEP="write $KIND/$STAMP.counts"
  [[ -n $COUNTS ]] || die "$KIND $STAMP: no tables counted"
  printf '%s\n' "$COUNTS" | rclone_b rcat "b:$KIND/$STAMP.counts"
}

# The last-success metric, for Alloy's textfile collector: written once the backup is
# complete, and only when BACKUP_METRICS_DIR is set. A temp file in the same folder, then mv,
# so the collector never reads half a file; its name doesn't end in .prom, so it is never read
write_metric() {
  [[ -n ${BACKUP_METRICS_DIR:-} ]] || return 0
  local file=$BACKUP_METRICS_DIR/backup_$KIND.prom tmp
  STEP="write $file"
  tmp=$(mktemp "$BACKUP_METRICS_DIR/.backup_$KIND.XXXXXX")
  if printf '# The end of the last successful %s backup\nmieru_backup_last_success_timestamp_seconds{kind="%s"} %s\n' \
    "$KIND" "$KIND" "$(date +%s)" >"$tmp" &&
    chmod 0644 "$tmp" && mv -f "$tmp" "$file"; then
    return 0
  fi
  rm -f "$tmp"
  die "cannot write $file"
}

# Removes the backups of this kind whose stamp is older than the retention, complete or not.
# The stamps decide, not the objects' times
prune() {
  local days=$1 cutoff stamps stamp filters=()
  STEP="prune $KIND"
  cutoff=$(stamp_days_ago "$days")
  stamps=$(remote_stamps "$KIND")
  while IFS= read -r stamp; do
    [[ -n $stamp && $stamp < $cutoff && $stamp != "$STAMP" ]] || continue
    filters+=(--include "/$stamp.*" --include "/$stamp/**")
    PRUNED=$((PRUNED + 1))
  done <<<"$stamps"
  [[ $PRUNED -gt 0 ]] || return 0
  rclone_b delete --rmdirs "b:$KIND" "${filters[@]}" </dev/null
}

# On a failed run: the partial objects go, and nothing is pruned. Best effort: each undo
# step may find nothing to remove
undo() {
  if [[ $KIND == postgres ]]; then
    rclone_b deletefile "b:postgres/$STAMP.dump" </dev/null >/dev/null 2>&1 || true
  else
    ch_query "DROP DATABASE IF EXISTS $(counts_db) SYNC" </dev/null >/dev/null 2>&1 || true
    compose exec -T clickhouse rm -rf "/backups/clickhouse/$STAMP" </dev/null >/dev/null 2>&1 || true
    rclone_b purge "b:clickhouse/$STAMP" </dev/null >/dev/null 2>&1 || true
  fi
  rclone_b deletefile "b:$KIND/$STAMP.counts" </dev/null >/dev/null 2>&1 || true
}

on_exit() {
  local status=$?
  [[ $STARTED -eq 1 && $status -ne 0 ]] || exit "$status"
  trap - EXIT
  if [[ $DONE -eq 1 ]]; then
    # The backup is complete and stays; only the pruning failed
    log "$KIND $STAMP uploaded, but failed: $STEP" >&2
  else
    log "$KIND $STAMP failed: $STEP; removing its partial objects, pruning nothing" >&2
    undo
  fi
  exit 1
}

main() {
  parse_args "$@"
  check_remote_env
  STAMP=$(stamp_now)
  trap on_exit EXIT
  trap 'exit 1' INT TERM
  STARTED=1

  log "$KIND $STAMP started"
  if [[ $KIND == postgres ]]; then
    backup_postgres
  else
    backup_clickhouse
  fi
  write_manifest
  DONE=1
  write_metric

  if [[ $KIND == postgres ]]; then prune "$POSTGRES_DAYS"; else prune "$CLICKHOUSE_DAYS"; fi
  log "$KIND $STAMP uploaded: $(count_tables) tables, $(count_rows) rows, $BYTES bytes; pruned $PRUNED"
}

main "$@"
