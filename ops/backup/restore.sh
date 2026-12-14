#!/usr/bin/env bash
# Restores Postgres and ClickHouse from the backups ops/backup/backup.sh made, into empty
# databases (docs/architecture/deployment.md "Backups and restore"; the drill and the
# recovery on a new server: ops/README.md). Run from the repo root, with postgres and
# clickhouse running and empty:
#
#   ops/backup/restore.sh [--postgres <stamp>|latest] [--clickhouse <stamp>|latest]
#                         [--project <name>] [--env-file <file>]
#
# latest, the default, is the newest stamp that has a manifest <kind>/<stamp>.counts: a
# backup without one is incomplete. Needs the variables backup.sh needs (BACKUP_REMOTE, a
# local folder, takes R2's place for the test).
#
#   Postgres:   the dump streams from the remote into pg_restore, in one transaction
#   ClickHouse: the backup's files are downloaded into /backups, RESTORE DATABASE mieru
#               attaches them, then the download is deleted
#
# It never writes into a database that has tables: it refuses before it changes anything.
# Exit 0: both restored. The last line is the restore-check.sh command that proves the counts.
# Exit 1: it refused, or a step failed. Exit 2: a usage error or a missing variable.
set -euo pipefail

readonly SCRIPT_NAME=restore
# shellcheck source=ops/backup/lib.sh
. "$(dirname "$0")/lib.sh"

PG_STAMP=latest
CH_STAMP=latest
# --project and --env-file as given, for the restore-check.sh command
PASS_ARGS=()
STEP=
# The ClickHouse download, removed on any exit once it started
DOWNLOAD=0
PG_DONE=0

usage() {
  printf 'usage: ops/backup/restore.sh [--postgres <stamp>|latest] [--clickhouse <stamp>|latest] [--project <name>] [--env-file <file>]\n' >&2
  exit 2
}

# The value of --postgres or --clickhouse: latest or a stamp
stamp_arg() {
  [[ $# -ge 2 ]] || die_usage "$1 needs a stamp: latest or YYYYMMDDTHHMMSSZ"
  [[ $2 == latest || $2 =~ $STAMP_RE ]] || die_usage "a stamp is latest or YYYYMMDDTHHMMSSZ, not '$2'"
}

parse_args() {
  while [[ $# -gt 0 ]]; do
    case $1 in
      --postgres) stamp_arg "$@"; PG_STAMP=$2 ;;
      --clickhouse) stamp_arg "$@"; CH_STAMP=$2 ;;
      --project | --env-file)
        compose_option "$1" "${2:-}"
        PASS_ARGS+=("$1" "$2")
        ;;
      *) usage ;;
    esac
    shift 2
  done
}

# The newest stamp of <kind> with a manifest <kind>/<stamp>.counts
latest_stamp() {
  local kind=$1 listing name newest=
  listing=$(rclone_b lsf --files-only "b:$kind" </dev/null) || die "cannot list $kind/ in the remote"
  while IFS= read -r name; do
    [[ $name == *.counts ]] || continue
    name=${name%.counts}
    if [[ $name =~ $STAMP_RE && $name > $newest ]]; then newest=$name; fi
  done <<<"$listing"
  [[ -n $newest ]] || die "no complete $kind backup in the remote: no $kind/<stamp>.counts"
  printf '%s\n' "$newest"
}

# Reads a manifest, which proves the stamp is complete and BACKUP_PASSPHRASE decrypts it
read_manifest() {
  local kind=$1 stamp=$2 counts
  counts=$(rclone_b cat "b:$kind/$stamp.counts" </dev/null) ||
    die "cannot read $kind/$stamp.counts: no such backup, or BACKUP_PASSPHRASE is not the one it was made with"
  [[ -n $counts ]] || die "$kind/$stamp.counts is empty"
}

# ---------------------------------------------------------------------------------------
# The empty-target check: both databases, before anything is written

pg_query() { compose exec -T postgres psql -U mieru -d mieru -v ON_ERROR_STOP=1 -qAt -c "$1" </dev/null; }

refuse_unless_empty() {
  local pg ch
  STEP="check that the databases are empty"
  pg=$(pg_query "SELECT count(*) FROM pg_tables WHERE schemaname NOT IN ('pg_catalog', 'information_schema')") ||
    die "cannot query Postgres; start it first: docker compose ... up -d --wait postgres clickhouse"
  ch=$(ch_query "SELECT count() FROM system.tables WHERE database = 'mieru'" </dev/null) ||
    die "cannot query ClickHouse; start it first: docker compose ... up -d --wait postgres clickhouse"
  if [[ $pg -ne 0 || $ch -ne 0 ]]; then
    STEP=
    die "refused: Postgres has $pg tables and ClickHouse's mieru has $ch; restore writes only into empty databases (fresh volumes), and changed nothing"
  fi
}

# ---------------------------------------------------------------------------------------
# Restore

download_clickhouse() {
  local volume
  STEP="download clickhouse/$CH_STAMP into /backups"
  volume=$(volume_at clickhouse /backups) || die "no volume at /backups in clickhouse: recreate clickhouse"
  DOWNLOAD=1
  rclone_b --mount "$volume:/backups" copy "b:clickhouse/$CH_STAMP" "/backups/clickhouse/$CH_STAMP" </dev/null
}

restore_postgres() {
  STEP="restore postgres/$PG_STAMP.dump"
  # One transaction: a failure leaves Postgres empty, so the restore can run again.
  # Over the container's local socket: no password
  rclone_b cat "b:postgres/$PG_STAMP.dump" </dev/null |
    compose exec -T postgres pg_restore -U mieru -d mieru --no-owner --exit-on-error --single-transaction
  PG_DONE=1
}

restore_clickhouse() {
  STEP="RESTORE DATABASE mieru from /backups/clickhouse/$CH_STAMP"
  # Into the empty mieru the image creates: RESTORE keeps a database that exists and creates
  # the tables in it. It attaches the backup's parts, so no materialized view runs again
  ch_query "RESTORE DATABASE mieru FROM Disk('backups', 'clickhouse/$CH_STAMP/')" </dev/null >/dev/null
}

# The download goes, and /backups/clickhouse too when nothing else is in it: rclone created it
# as root, and ClickHouse's next BACKUP must be able to write there
remove_download() {
  # shellcheck disable=SC2016
  compose exec -T clickhouse sh -c 'rm -rf "/backups/clickhouse/$1" && { rmdir /backups/clickhouse 2>/dev/null || true; }' \
    sh "$CH_STAMP" </dev/null
}

on_exit() {
  local status=$?
  trap - EXIT
  if [[ $DOWNLOAD -eq 1 ]]; then
    remove_download >/dev/null 2>&1 || log "cannot delete /backups/clickhouse/$CH_STAMP: delete it by hand" >&2
  fi
  if [[ $status -ne 0 && -n $STEP ]]; then
    log "failed: $STEP" >&2
    if [[ $PG_DONE -eq 1 ]]; then
      log "Postgres is restored but ClickHouse is not: start again on fresh volumes" >&2
    fi
  fi
  exit "$status"
}

main() {
  parse_args "$@"
  check_remote_env
  trap on_exit EXIT
  trap 'exit 1' INT TERM

  STEP="find the backups"
  if [[ $PG_STAMP == latest ]]; then PG_STAMP=$(latest_stamp postgres); fi
  if [[ $CH_STAMP == latest ]]; then CH_STAMP=$(latest_stamp clickhouse); fi
  STEP="read the manifests"
  read_manifest postgres "$PG_STAMP"
  read_manifest clickhouse "$CH_STAMP"
  log "postgres $PG_STAMP, clickhouse $CH_STAMP"

  refuse_unless_empty
  # The download first: a broken remote fails before any database is written
  download_clickhouse
  restore_postgres
  log "postgres $PG_STAMP restored"
  restore_clickhouse
  remove_download
  DOWNLOAD=0
  log "clickhouse $CH_STAMP restored; now prove the counts:"
  STEP=
  printf 'ops/backup/restore-check.sh --postgres %s --clickhouse %s' "$PG_STAMP" "$CH_STAMP"
  if [[ ${#PASS_ARGS[@]} -gt 0 ]]; then printf ' %q' "${PASS_ARGS[@]}"; fi
  printf '\n'
}

main "$@"
