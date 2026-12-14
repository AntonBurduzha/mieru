#!/usr/bin/env bash
# Shared by ops/backup/backup.sh and restore.sh, which source it after setting SCRIPT_NAME.
# Defines no command of its own: functions and settings only.
#
# Secrets stay in the environment. rclone runs in its pinned image with `docker run --rm`;
# the R2 keys and BACKUP_PASSPHRASE enter it as `-e NAME` with no value, and the crypt
# password is obscured inside the container from stdin, so none of them reaches an argv,
# a file or the output.
# macOS ships bash 3.2: no associative arrays or mapfile, and no "${array[@]}" that may be
# empty (set -u rejects it there).

# The official image, pinned: the backups' format is rclone crypt's, so restore needs the same
readonly RCLONE_IMAGE=rclone/rclone:1.76.1
readonly STAMP_RE='^[0-9]{8}T[0-9]{6}Z$'

# docker compose's global flags: the default project of compose.prod.yaml and its .env, as on
# the server, unless --project and --env-file name others (the test and the Mac drill)
COMPOSE_ARGS=(-f compose.prod.yaml)
# A local folder in R2's place (the test only), as an absolute path; empty means R2
LOCAL_REMOTE=

log() { printf '%s: %s\n' "$SCRIPT_NAME" "$*"; }
# A step failed
die() { printf '%s: %s\n' "$SCRIPT_NAME" "$*" >&2; exit 1; }
# A usage error or a missing variable: nothing was done
die_usage() { printf '%s: %s\n' "$SCRIPT_NAME" "$*" >&2; exit 2; }

# Takes one --project or --env-file option from the arguments; returns 1 for any other
compose_option() {
  case $1 in
    --project) [[ -n ${2:-} ]] || die_usage "--project needs a name"; COMPOSE_ARGS+=(-p "$2") ;;
    --env-file) [[ -f ${2:-} ]] || die_usage "--env-file needs an existing file"; COMPOSE_ARGS+=(--env-file "$2") ;;
    *) return 1 ;;
  esac
}

compose() { docker compose "${COMPOSE_ARGS[@]}" "$@"; }

# Checks the variables the remote needs, by name only. BACKUP_REMOTE, a local folder, takes
# R2's place under the same crypt layer. ${NAME:+set} tests a variable without expanding its
# value, so even `bash -x` traces `set`, never a secret
check_remote_env() {
  [[ -f compose.prod.yaml ]] || die_usage "run from the repo root"
  [[ -n ${BACKUP_PASSPHRASE:+set} ]] || die_usage "BACKUP_PASSPHRASE is not set"
  if [[ -n ${BACKUP_REMOTE:-} ]]; then
    [[ -d $BACKUP_REMOTE ]] || die_usage "BACKUP_REMOTE is not a folder"
    LOCAL_REMOTE=$(cd "$BACKUP_REMOTE" && pwd)
    return 0
  fi
  local name
  for name in R2_ENDPOINT R2_BUCKET R2_ACCESS_KEY_ID R2_SECRET_ACCESS_KEY; do
    [[ -n ${!name:+set} ]] || die_usage "$name is not set"
  done
}

# The script rclone's container runs: the remote "b:" is crypt over R2's bucket, or over the
# local folder at /remote. File and folder names stay clear, so the stamps can be listed;
# the content is encrypted
# shellcheck disable=SC2016
readonly RCLONE_SH='
set -e
RCLONE_CONFIG_B_PASSWORD=$(printf %s "$BACKUP_PASSPHRASE" | rclone obscure -)
export RCLONE_CONFIG_B_PASSWORD RCLONE_CONFIG_B_TYPE=crypt
export RCLONE_CONFIG_B_FILENAME_ENCRYPTION=off RCLONE_CONFIG_B_DIRECTORY_NAME_ENCRYPTION=false
if [ -n "$LOCAL_REMOTE" ]; then
  export RCLONE_CONFIG_B_REMOTE=/remote
else
  # A token scoped to one bucket cannot list or create buckets: no_check_bucket
  export RCLONE_CONFIG_R2_TYPE=s3 RCLONE_CONFIG_R2_PROVIDER=Cloudflare RCLONE_CONFIG_R2_REGION=auto
  export RCLONE_CONFIG_R2_ENDPOINT="$R2_ENDPOINT" RCLONE_CONFIG_R2_NO_CHECK_BUCKET=true
  export RCLONE_CONFIG_R2_ACCESS_KEY_ID="$R2_ACCESS_KEY_ID"
  export RCLONE_CONFIG_R2_SECRET_ACCESS_KEY="$R2_SECRET_ACCESS_KEY"
  export RCLONE_CONFIG_B_REMOTE="r2:$R2_BUCKET"
fi
unset BACKUP_PASSPHRASE R2_ACCESS_KEY_ID R2_SECRET_ACCESS_KEY
exec rclone -q "$@"'

# rclone over the remote "b:", with the script's stdin. --mount <volume>:<path>[:ro] first
# mounts a Docker volume too, for the files of a ClickHouse backup
rclone_b() {
  local docker_args=(--rm -i -e BACKUP_PASSPHRASE -e "LOCAL_REMOTE=$LOCAL_REMOTE")
  if [[ $1 == --mount ]]; then
    docker_args+=(-v "$2")
    shift 2
  fi
  if [[ -n $LOCAL_REMOTE ]]; then
    docker_args+=(--network none -v "$LOCAL_REMOTE:/remote")
  else
    docker_args+=(-e R2_ENDPOINT -e R2_BUCKET -e R2_ACCESS_KEY_ID -e R2_SECRET_ACCESS_KEY)
  fi
  docker run "${docker_args[@]}" --entrypoint sh "$RCLONE_IMAGE" -c "$RCLONE_SH" sh "$@"
}

# The bytes of what the arguments select, decrypted, as `rclone size` counts them. Returns 1
# when rclone fails or prints no number. Called inside $(...), where bash turns errexit off,
# so each failure is returned by hand
rclone_bytes() {
  local json bytes
  json=$(rclone_b size --json "$@" </dev/null) || return 1
  bytes=$(sed -nE 's/.*"bytes":([0-9]+).*/\1/p' <<<"$json")
  [[ -n $bytes ]] || return 1
  printf '%s\n' "$bytes"
}

# One ClickHouse statement as the mieru user, whose password is the container's variable
ch_query() {
  # shellcheck disable=SC2016
  compose exec -T clickhouse sh -c 'clickhouse-client --user mieru --password "$CLICKHOUSE_PASSWORD" --query "$1"' sh "$1"
}

# The rows of each MergeTree-family table of a ClickHouse database, as a manifest holds
# them: <table>\t<rows>, sorted by table. A materialized view has no rows of its own. A
# merging engine (AggregatingMergeTree, ReplacingMergeTree...) is counted with FINAL, as its
# merges would leave it, so a count doesn't depend on when the background merges ran.
# Returns 1 when ClickHouse doesn't answer: callers run it inside $(...) || ..., where bash
# turns errexit off, so a failed query must be returned by hand, never read as "no tables"
ch_counts() {
  local db=$1 tables name engine query=
  tables=$(ch_query "SELECT name, engine FROM system.tables
                     WHERE database = '$db' AND engine LIKE '%MergeTree' ORDER BY name FORMAT TSV") ||
    return 1
  [[ -n $tables ]] || return 0
  while IFS=$'\t' read -r name engine; do
    [[ -z $query ]] || query+=" UNION ALL "
    query+="SELECT '$name', count() FROM \`$db\`.\`$name\`"
    if [[ $engine != MergeTree ]]; then query+=" FINAL"; fi
  done <<<"$tables"
  ch_query "$query FORMAT TSV" | LC_ALL=C sort
}

# The Docker volume mounted at a path of a Compose service
volume_at() {
  local service=$1 path=$2 container volume
  container=$(compose ps -q "$service")
  [[ -n $container ]] || return 1
  volume=$(docker inspect -f "{{range .Mounts}}{{if eq .Destination \"$path\"}}{{.Name}}{{end}}{{end}}" "$container")
  [[ -n $volume ]] || return 1
  printf '%s\n' "$volume"
}

# A stamp: UTC, YYYYMMDDTHHMMSSZ. Stamps sort as their times do
stamp_now() { date -u +%Y%m%dT%H%M%SZ; }
# The stamp of <days> days ago. GNU date reads -d @<epoch>, BSD date -r <epoch>
stamp_days_ago() {
  local epoch=$(($(date +%s) - $1 * 86400))
  date -u -d "@$epoch" +%Y%m%dT%H%M%SZ 2>/dev/null || date -u -r "$epoch" +%Y%m%dT%H%M%SZ
}
# A stamp's age, as "<d>d <h>h <m>m". GNU date reads an ISO time, BSD date -j -f a format
stamp_age() {
  local s=$1 epoch age
  epoch=$(date -u -d "${s:0:4}-${s:4:2}-${s:6:2}T${s:9:2}:${s:11:2}:${s:13:2}Z" +%s 2>/dev/null ||
    date -u -j -f %Y%m%dT%H%M%SZ "$s" +%s) || return 1
  age=$(($(date +%s) - epoch))
  if [[ $age -lt 0 ]]; then age=0; fi
  printf '%dd %dh %dm\n' $((age / 86400)) $((age % 86400 / 3600)) $((age % 3600 / 60))
}

# The stamps under <kind>/ in the remote, from the names <stamp>.counts, <stamp>.dump and
# <stamp>/, sorted and unique
remote_stamps() {
  local listing name
  listing=$(rclone_b lsf "b:$1" </dev/null) || return 1
  while IFS= read -r name; do
    name=${name%/}
    name=${name%%.*}
    if [[ $name =~ $STAMP_RE ]]; then printf '%s\n' "$name"; fi
  done <<<"$listing" | LC_ALL=C sort -u
}
