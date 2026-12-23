#!/usr/bin/env bash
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

# A name without a schema is in public; a table that doesn't exist is left out
pg_counts() {
  local manifest=$1 existing table query=
  existing=$(pg_query "SELECT CASE schemaname WHEN 'public' THEN tablename ELSE schemaname || '.' || tablename END
                       FROM pg_tables WHERE schemaname NOT IN ('pg_catalog', 'information_schema')") || return 1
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
  pg_query -F $'\t' "$query"
}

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

  pg_manifest=$(read_manifest postgres "$PG_STAMP") ||
    die_usage "cannot read postgres/$PG_STAMP.counts from the remote, or it is empty"
  ch_manifest=$(read_manifest clickhouse "$CH_STAMP") ||
    die_usage "cannot read clickhouse/$CH_STAMP.counts from the remote, or it is empty"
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
