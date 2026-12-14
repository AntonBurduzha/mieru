#!/usr/bin/env bash
# Proves a restore: compares each table's rows with the manifest of the backup it came from
# (docs/architecture/deployment.md "Backups and restore"). restore.sh prints the exact
# command as its last line. Run from the repo root:
#
#   ops/backup/restore-check.sh --postgres <stamp> --clickhouse <stamp>
#                               [--project <name>] [--env-file <file>]
#
# Reads the manifests <kind>/<stamp>.counts from the remote, so it needs the variables
# backup.sh needs. Prints each backup's age, then one line per manifest line: the kind, the
# table, the expected rows, the actual rows, and ok or MISMATCH (a missing table counts as -).
#
# Exit 0: `PASS: <n> tables match`. Exit 1: `FAIL: <kind>/<table>, ...`.
# Exit 2: it couldn't run: usage, a missing variable, the remote or a database.
set -euo pipefail

readonly SCRIPT_NAME=restore-check
# shellcheck source=ops/backup/lib.sh
. "$(dirname "$0")/lib.sh"

PG_STAMP=
CH_STAMP=
MATCHED=0
FAILED=()

usage() {
  if [[ $# -gt 0 ]]; then log "$*" >&2; fi
  printf 'usage: ops/backup/restore-check.sh --postgres <stamp> --clickhouse <stamp> [--project <name>] [--env-file <file>]\n' >&2
  exit 2
}

parse_args() {
  while [[ $# -gt 0 ]]; do
    case $1 in
      --postgres | --clickhouse) [[ $# -ge 2 ]] || usage "$1 needs a stamp" ;;
    esac
    case $1 in
      --postgres) PG_STAMP=$2 ;;
      --clickhouse) CH_STAMP=$2 ;;
      *) compose_option "$1" "${2:-}" || usage ;;
    esac
    # Each option takes a value: compose_option has checked its own, the case above the stamps'
    shift 2
  done
  [[ $PG_STAMP =~ $STAMP_RE ]] || usage
  [[ $CH_STAMP =~ $STAMP_RE ]] || usage
}

read_manifest() {
  local counts
  counts=$(rclone_b cat "b:$1/$2.counts" </dev/null) || die_usage "cannot read $1/$2.counts from the remote"
  [[ -n $counts ]] || die_usage "$1/$2.counts is empty"
  printf '%s\n' "$counts"
}

# The rows of the Postgres tables a manifest names, as <table>\t<rows>. A name without a
# schema is in public; a table that doesn't exist is left out
pg_counts() {
  local manifest=$1 existing table query=
  existing=$(compose exec -T postgres psql -U mieru -d mieru -v ON_ERROR_STOP=1 -qAt -c \
    "SELECT CASE schemaname WHEN 'public' THEN tablename ELSE schemaname || '.' || tablename END
     FROM pg_tables WHERE schemaname NOT IN ('pg_catalog', 'information_schema')" </dev/null) || return 1
  while IFS=$'\t' read -r table _; do
    grep -qxF -- "$table" <<<"$existing" || continue
    [[ -z $query ]] || query+=" UNION ALL "
    if [[ $table == *.* ]]; then
      query+="SELECT '$table', count(*) FROM \"${table%%.*}\".\"${table#*.}\""
    else
      query+="SELECT '$table', count(*) FROM public.\"$table\""
    fi
  done <<<"$manifest"
  [[ -n $query ]] || return 0
  compose exec -T postgres psql -U mieru -d mieru -v ON_ERROR_STOP=1 -qAt -F $'\t' -c "$query" </dev/null
}

# One line per manifest line, and the tallies
compare() {
  local kind=$1 manifest=$2 actual=$3 table expected got verdict
  while IFS=$'\t' read -r table expected; do
    got=$(awk -F '\t' -v t="$table" '$1 == t { print $2 }' <<<"$actual")
    if [[ -n $got && $got == "$expected" ]]; then
      verdict=ok
      MATCHED=$((MATCHED + 1))
    else
      verdict=MISMATCH
      FAILED+=("$kind/$table")
    fi
    printf '%-10s  %-32s  %12s  %12s  %s\n' "$kind" "$table" "$expected" "${got:--}" "$verdict"
  done <<<"$manifest"
}

main() {
  local pg_manifest ch_manifest pg_actual ch_actual failed
  parse_args "$@"
  check_remote_env

  pg_manifest=$(read_manifest postgres "$PG_STAMP")
  ch_manifest=$(read_manifest clickhouse "$CH_STAMP")
  pg_actual=$(pg_counts "$pg_manifest") || die_usage "cannot count the Postgres rows: is postgres running?"
  ch_actual=$(ch_counts mieru </dev/null) || die_usage "cannot count the ClickHouse rows: is clickhouse running?"

  log "postgres $PG_STAMP, $(stamp_age "$PG_STAMP") old"
  log "clickhouse $CH_STAMP, $(stamp_age "$CH_STAMP") old"
  printf '%-10s  %-32s  %12s  %12s  %s\n' kind table expected actual verdict
  compare postgres "$pg_manifest" "$pg_actual"
  compare clickhouse "$ch_manifest" "$ch_actual"

  if [[ ${#FAILED[@]} -gt 0 ]]; then
    failed=$(printf '%s, ' "${FAILED[@]}")
    printf 'FAIL: %s\n' "${failed%, }"
    exit 1
  fi
  printf 'PASS: %d tables match\n' "$MATCHED"
}

main "$@"
