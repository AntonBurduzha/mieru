#!/usr/bin/env bash
# Tests ops/backup/backup.sh, and from slice 2 restore.sh and restore-check.sh, against the
# prod stack's postgres and clickhouse in a Compose project of their own, with a temporary
# folder in R2's place under the same crypt layer (docs/tasks/T24-backups.md):
#
#   ops/backup/backup.test.sh      needs Docker; runs from any directory
#
# Prints one `ok - criterion <n>: ...` line per check; T24's criteria are numbers, and the
# last-success metric's checks (docs/tasks/T25-server-monitoring.md criterion 4) are T25-4.
# Exit 0: every check passed. Exit 1: a check failed. Exit 2: the fixture couldn't be set up.
# On exit it removes the project's containers and volumes (`down -v`) and the temporary folder.
#
# The containers write the remote's files as root, so the test plants, ages, lists and removes
# raw files inside a container too; it reads them through crypt with the rclone image the
# scripts pin. Works with the bash 3.2 of macOS and with GNU or BSD date.
set -euo pipefail

cd "$(dirname "$0")/../.."

readonly PROJECT=mieru-backup-test
readonly ENV_FILE=ops/rehearsal.env
# compose.prod.yaml's postgres image, already pulled for the fixture: its GNU tools handle
# the remote's raw files
readonly TOOLS_IMAGE=postgres:17
readonly STAMP_RE='[0-9]{8}T[0-9]{6}Z'

# What the fixture holds, as a manifest holds it: <table>\t<rows>, sorted by table
readonly PG_COUNTS=$'backup_test_empty\t0\nbackup_test_orgs\t2\nbackup_test_users\t1234'
readonly PG_TABLES=3 PG_ROWS=1236
# backup_test_sessions is filled only by backup_test_sessions_mv, from the rows of
# backup_test_events whose n is a multiple of 4; the view itself has no rows of its own
readonly CH_COUNTS=$'backup_test_events\t1000\nbackup_test_sessions\t250'
readonly CH_TABLES=2 CH_ROWS=1250

# Dummy secrets, new on each run. The scripts get them from the environment only, and
# criterion 6 looks for them in every output
R2_ENDPOINT=https://backup-test.invalid
R2_BUCKET=mieru-backup-test
R2_ACCESS_KEY_ID=bt-access-key-$RANDOM$RANDOM
R2_SECRET_ACCESS_KEY=bt-secret-key-$RANDOM$RANDOM
BACKUP_PASSPHRASE=bt-passphrase-$RANDOM$RANDOM
export R2_ENDPOINT R2_BUCKET R2_ACCESS_KEY_ID R2_SECRET_ACCESS_KEY BACKUP_PASSPHRASE
# The runs write the last-success metric only where a check sets this for them (T25)
unset BACKUP_METRICS_DIR

# Docker Desktop shares the temporary folders of macOS, so the containers see this folder
WORK=$(mktemp -d)
# The bucket's place: BACKUP_REMOTE is the root that holds postgres/ and clickhouse/
readonly REMOTE=$WORK/remote

RCLONE_IMAGE=
# The crypt suffix of the stored names: empty for rclone's default .bin, or none
CRYPT_SUFFIX=
CRIT=
CHECK=
CHECKS=0
RUNS=0
STATUS=0
LAST_OUT=
LAST_LINE=
STAMP=
PRUNED=
# The stamps of the two backups criteria 1 and 2 make
PG_STAMP=
CH_STAMP=

# ---------------------------------------------------------------------------------------
# Reporting

die() { printf 'backup.test.sh: could not run: %s\n' "$*" >&2; exit 2; }
start() { CRIT=$1; CHECK=$2; }
pass() { printf 'ok - criterion %s: %s\n' "$CRIT" "$CHECK"; CHECKS=$((CHECKS + 1)); }
fail() { printf 'not ok - criterion %s: %s\n    %s\n' "$CRIT" "$CHECK" "$*"; exit 1; }

# The dummy secrets replaced, so a failure's output never shows them
redact() {
  sed -e "s/$R2_ACCESS_KEY_ID/<access key>/g" -e "s/$R2_SECRET_ACCESS_KEY/<secret>/g" \
    -e "s/$BACKUP_PASSPHRASE/<passphrase>/g"
}

# Fails with the last 20 lines the script printed
fail_run() {
  printf 'not ok - criterion %s: %s\n    %s\n    its output, last 20 lines:\n' "$CRIT" "$CHECK" "$*"
  tail -n 20 "$LAST_OUT" | redact | sed 's/^/      /'
  exit 1
}

# ---------------------------------------------------------------------------------------
# Helpers

compose() { docker compose -p "$PROJECT" -f compose.prod.yaml --env-file "$ENV_FILE" "$@"; }

psql_q() { compose exec -T postgres psql -U mieru -d mieru -v ON_ERROR_STOP=1 -qAt -F $'\t' "$@"; }

# One ClickHouse statement; the password is the container's variable
ch() {
  # shellcheck disable=SC2016
  compose exec -T clickhouse sh -c 'clickhouse-client --user mieru --password "$CLICKHOUSE_PASSWORD" --query "$1"' sh "$1"
}

# A bash script run as root over the temporary folder, mounted at /w
raw() {
  local script=$1
  shift
  docker run --rm --network none -v "$WORK:/w" --entrypoint bash "$TOOLS_IMAGE" -c "$script" bash "$@"
}

# The raw files of a remote under $WORK, as paths relative to it, sorted
raw_files() {
  # shellcheck disable=SC2016
  raw 'cd "/w/$1" && find . -type f | sed "s|^\./||" | LC_ALL=C sort' "$1"
}

# The stamp of an epoch, in UTC. GNU date reads -d @<epoch>, BSD date -r <epoch>
stamp_of() { date -u -d "@$1" +%Y%m%dT%H%M%SZ 2>/dev/null || date -u -r "$1" +%Y%m%dT%H%M%SZ; }
now_stamp() { date -u +%Y%m%dT%H%M%SZ; }

# rclone through crypt over a remote under $WORK, as the remote "t:". The password is
# obscured inside the container from the environment, so it never reaches an argv
crypt() {
  local remote=$1
  shift
  # shellcheck disable=SC2016
  docker run --rm -i --network none -e BACKUP_PASSPHRASE -e "CRYPT_REMOTE=/w/$remote" \
    -e "CRYPT_SUFFIX=$CRYPT_SUFFIX" -v "$WORK:/w" --entrypoint sh "$RCLONE_IMAGE" -c '
      RCLONE_CONFIG_T_PASSWORD=$(printf %s "$BACKUP_PASSPHRASE" | rclone obscure -) || exit 2
      export RCLONE_CONFIG_T_PASSWORD RCLONE_CONFIG_T_TYPE=crypt RCLONE_CONFIG_T_REMOTE="$CRYPT_REMOTE"
      export RCLONE_CONFIG_T_FILENAME_ENCRYPTION=off RCLONE_CONFIG_T_DIRECTORY_NAME_ENCRYPTION=false
      if [ -n "$CRYPT_SUFFIX" ]; then export RCLONE_CONFIG_T_SUFFIX="$CRYPT_SUFFIX"; fi
      exec rclone -q "$@"' sh "$@"
}

# The decrypted file names of a remote, sorted
crypt_files() { crypt "$1" lsf -R --files-only t: | LC_ALL=C sort; }

# The test reads the remote with the rclone the scripts pin, so both agree on the format
resolve_rclone_image() {
  local file
  for file in ops/backup/lib.sh ops/backup/backup.sh; do
    [[ -f $file ]] || continue
    RCLONE_IMAGE=$(grep -oE 'rclone/rclone:v?[0-9]+\.[0-9]+\.[0-9]+' "$file" | head -n 1 || true)
    [[ -z $RCLONE_IMAGE ]] || return 0
  done
  fail "no pinned rclone/rclone:<x.y.z> image in ops/backup/lib.sh or backup.sh"
}

# A manifest's table names without a schema or database prefix, and no carriage returns
normalize_counts() { sed -E 's/^(public|mieru)\.//' | tr -d '\r'; }

# Runs backup.sh <kind> against a remote. Sets STATUS, LAST_OUT (stdout and stderr) and
# LAST_LINE. The secrets come from the environment, never the command line
run_backup() {
  local remote=$1 kind=$2
  RUNS=$((RUNS + 1))
  LAST_OUT=$WORK/out/$RUNS-backup-$kind.log
  STATUS=0
  BACKUP_REMOTE=$remote ops/backup/backup.sh "$kind" --project "$PROJECT" --env-file "$ENV_FILE" \
    >"$LAST_OUT" 2>&1 </dev/null || STATUS=$?
  LAST_LINE=$(tail -n 1 "$LAST_OUT")
}

# Checks a successful run's exit and last line. Sets STAMP and PRUNED
expect_uploaded() {
  local kind=$1 tables=$2 rows=$3 before=$4 after=$5
  local re="^backup: $kind ($STAMP_RE) uploaded: ([0-9]+) tables, ([0-9]+) rows, ([0-9]+) bytes; pruned ([0-9]+)\$"
  [[ $STATUS -eq 0 ]] || fail_run "backup.sh $kind exited $STATUS, want 0"
  [[ $LAST_LINE =~ $re ]] ||
    fail_run "last line '$LAST_LINE', want 'backup: $kind <stamp> uploaded: <n> tables, <rows> rows, <bytes> bytes; pruned <k>'"
  STAMP=${BASH_REMATCH[1]}
  PRUNED=${BASH_REMATCH[5]}
  [[ ${BASH_REMATCH[2]} -eq $tables ]] || fail_run "the last line says ${BASH_REMATCH[2]} tables, want $tables"
  [[ ${BASH_REMATCH[3]} -eq $rows ]] || fail_run "the last line says ${BASH_REMATCH[3]} rows, want $rows"
  [[ ${BASH_REMATCH[4]} -gt 0 ]] || fail_run "the last line says 0 bytes"
  # The stamp is the run's own UTC time
  [[ ! $STAMP < $before && ! $STAMP > $after ]] ||
    fail_run "stamp $STAMP is not the run's UTC time ($before to $after)"
}

expect_listed() {
  local listing=$1 path
  shift
  for path in "$@"; do
    grep -qxF -- "$path" <<<"$listing" || fail "$path is missing from the remote"
  done
}

expect_not_listed() {
  local listing=$1 path
  shift
  for path in "$@"; do
    if grep -qxF -- "$path" <<<"$listing"; then fail "$path is still in the remote"; fi
  done
}

# Fails when a raw file under the remote's folder holds a test table's name: the content
# must leave encrypted. Only the content is searched; ClickHouse's file names hold table names
expect_encrypted() {
  local dir=$1 found
  # shellcheck disable=SC2016
  found=$(raw 'grep -rlF backup_test_ "/w/$1" || true' "$dir") || fail "cannot search $dir"
  [[ -z $found ]] || fail "stored files hold a table name in clear: $found"
}

# ---------------------------------------------------------------------------------------
# Old and young objects for the retention checks. stage <kind> <days> writes a small
# backup of that age into the stage folder and sets STAGED; plant <remote> uploads the
# stage through crypt and sets the raw files' mtimes, which rclone's --min-age reads

STAGED=
stage() {
  local kind=$1 days=$2 epoch
  epoch=$(($(date +%s) - days * 86400))
  STAGED=$(stamp_of "$epoch")
  mkdir -p "$WORK/stage/$kind"
  printf 'backup_test_fixture\t1\n' >"$WORK/stage/$kind/$STAGED.counts"
  if [[ $kind == postgres ]]; then
    printf 'not a dump\n' >"$WORK/stage/postgres/$STAGED.dump"
  else
    mkdir -p "$WORK/stage/clickhouse/$STAGED/data/mieru/backup_test_events/all_1_1_0"
    printf '<backup/>\n' >"$WORK/stage/clickhouse/$STAGED/.backup"
    printf 'not a part\n' >"$WORK/stage/clickhouse/$STAGED/data/mieru/backup_test_events/all_1_1_0/data.bin"
  fi
  printf '%s %s %s\n' "$kind" "$STAGED" "$epoch" >>"$WORK/stage.ages"
}

plant() {
  local remote=$1
  crypt "$remote" copy /w/stage t: </dev/null || die "cannot upload the retention fixture to $remote"
  # Every raw path of <kind>/<stamp>: the files, the backup's folder and its content
  # shellcheck disable=SC2016
  raw 'while read -r kind stamp epoch; do
         find "/w/$1/$kind" -path "/w/$1/$kind/$stamp*" -exec touch -h -d "@$epoch" {} +
       done </w/stage.ages' "$remote" || die "cannot age the retention fixture in $remote"
  rm -rf "$WORK/stage" "$WORK/stage.ages"
}

# ---------------------------------------------------------------------------------------
# The fixture

setup_fixture() {
  command -v docker >/dev/null || die "docker is not installed"
  docker compose version >/dev/null 2>&1 || die "docker compose is not available"
  mkdir "$WORK/out" "$REMOTE"
  # The secrets criterion 6 looks for, as grep patterns: a file, not an argv
  (umask 077 && printf '%s\n' "$R2_ACCESS_KEY_ID" "$R2_SECRET_ACCESS_KEY" "$BACKUP_PASSPHRASE" >"$WORK/secrets")

  # A run killed before its trap leaves the project behind
  compose down -v --remove-orphans >/dev/null 2>&1 || true
  compose up -d --wait postgres clickhouse >"$WORK/fixture.log" 2>&1 ||
    die "postgres and clickhouse didn't start: $(tail -n 5 "$WORK/fixture.log")"

  psql_q >/dev/null <<'SQL' || die "cannot create the Postgres tables"
CREATE TABLE backup_test_orgs (id int PRIMARY KEY, name text NOT NULL);
CREATE TABLE backup_test_users (
  id int PRIMARY KEY,
  org_id int NOT NULL REFERENCES backup_test_orgs (id),
  email text NOT NULL
);
CREATE TABLE backup_test_empty (id int);
INSERT INTO backup_test_orgs VALUES (1, 'org one'), (2, 'org two');
INSERT INTO backup_test_users
  SELECT g, 1 + g % 2, 'user' || g || '@backup-test.invalid' FROM generate_series(1, 1234) AS g;
SQL

  local statement
  for statement in \
    "CREATE TABLE mieru.backup_test_events (site_id UInt64, n UInt32, name String)
       ENGINE = MergeTree ORDER BY (site_id, n)" \
    "CREATE TABLE mieru.backup_test_sessions (site_id UInt64, n UInt32)
       ENGINE = MergeTree ORDER BY (site_id, n)" \
    "CREATE MATERIALIZED VIEW mieru.backup_test_sessions_mv TO mieru.backup_test_sessions
       AS SELECT site_id, n FROM mieru.backup_test_events WHERE n % 4 = 0" \
    "INSERT INTO mieru.backup_test_events SELECT 1, number, 'pageview' FROM numbers(1, 600)" \
    "INSERT INTO mieru.backup_test_events SELECT 2, number, 'pageview' FROM numbers(601, 400)"; do
    ch "$statement" </dev/null >/dev/null || die "ClickHouse refused: $statement"
  done

  # The fixture holds what the checks expect
  local got
  got=$(psql_q -c "SELECT 'backup_test_empty', count(*) FROM backup_test_empty
                   UNION ALL SELECT 'backup_test_orgs', count(*) FROM backup_test_orgs
                   UNION ALL SELECT 'backup_test_users', count(*) FROM backup_test_users
                   ORDER BY 1" </dev/null) || die "cannot count the Postgres rows"
  [[ $got == "$PG_COUNTS" ]] || die "the Postgres fixture holds '$got'"
  # ClickHouse's ORDER BY after a UNION ALL orders only the last SELECT: sort the whole union
  got=$(ch "SELECT * FROM (SELECT 'backup_test_events' AS t, count() FROM mieru.backup_test_events
            UNION ALL SELECT 'backup_test_sessions' AS t, count() FROM mieru.backup_test_sessions)
            ORDER BY t FORMAT TSV" </dev/null) || die "cannot count the ClickHouse rows"
  [[ $got == "$CH_COUNTS" ]] || die "the ClickHouse fixture holds '$got'"
}

cleanup() {
  local status=$?
  compose down -v --remove-orphans >/dev/null 2>&1 || true
  if [[ -d $WORK ]]; then
    raw 'find /w -mindepth 1 -delete' >/dev/null 2>&1 || true
    rm -rf "$WORK"
  fi
  exit "$status"
}

# ---------------------------------------------------------------------------------------
# Criterion 1

check_postgres_backup() {
  local before after manifest toc listing table
  start 1 'backup.sh postgres exits 0 and its last line names the stamp, 3 tables and 1236 rows'
  before=$(now_stamp)
  run_backup "$REMOTE" postgres
  after=$(now_stamp)
  expect_uploaded postgres "$PG_TABLES" "$PG_ROWS" "$before" "$after"
  [[ $PRUNED -eq 0 ]] || fail_run "pruned $PRUNED on an empty remote"
  PG_STAMP=$STAMP
  pass

  start 1 "the remote holds postgres/<stamp>.dump and postgres/<stamp>.counts"
  listing=$(raw_files remote) || fail "cannot list $REMOTE"
  if grep -qxF "postgres/$PG_STAMP.counts.bin" <<<"$listing"; then
    CRYPT_SUFFIX=
  elif grep -qxF "postgres/$PG_STAMP.counts" <<<"$listing"; then
    CRYPT_SUFFIX=none
  else
    fail "no postgres/$PG_STAMP.counts in the remote; it holds: $listing"
  fi
  resolve_rclone_image
  listing=$(crypt_files remote </dev/null) ||
    fail "cannot list the remote through crypt with BACKUP_PASSPHRASE and $RCLONE_IMAGE"
  expect_listed "$listing" "postgres/$PG_STAMP.dump" "postgres/$PG_STAMP.counts"
  pass

  start 1 "postgres/<stamp>.counts holds the test's row counts, one sorted line per table"
  manifest=$(crypt remote cat "t:postgres/$PG_STAMP.counts" </dev/null | normalize_counts) ||
    fail "cannot read postgres/$PG_STAMP.counts through crypt"
  [[ $manifest == "$PG_COUNTS" ]] || fail "the manifest holds '$manifest', want '$PG_COUNTS'"
  pass

  start 1 "postgres/<stamp>.dump is a pg_dump of the test's tables"
  toc=$(crypt remote cat "t:postgres/$PG_STAMP.dump" </dev/null | compose exec -T postgres pg_restore -l) ||
    fail "pg_restore -l can't read postgres/$PG_STAMP.dump"
  for table in backup_test_empty backup_test_orgs backup_test_users; do
    grep -qE "TABLE DATA public $table " <<<"$toc" || fail "the dump has no data for $table"
  done
  pass

  start 1 "no stored postgres file holds a test table's name: the content is encrypted"
  expect_encrypted remote/postgres
  pass
}

# ---------------------------------------------------------------------------------------
# Criterion 2

check_clickhouse_backup() {
  local before after manifest listing container mounts left extra
  start 2 'backup.sh clickhouse exits 0 and its last line names the stamp, 2 tables and 1250 rows'
  before=$(now_stamp)
  run_backup "$REMOTE" clickhouse
  after=$(now_stamp)
  expect_uploaded clickhouse "$CH_TABLES" "$CH_ROWS" "$before" "$after"
  [[ $PRUNED -eq 0 ]] || fail_run "pruned $PRUNED, but no ClickHouse backup is old"
  CH_STAMP=$STAMP
  pass

  start 2 "the remote holds the backup's files under clickhouse/<stamp>/ and clickhouse/<stamp>.counts"
  resolve_rclone_image
  listing=$(crypt_files remote </dev/null) || fail "cannot list the remote through crypt"
  expect_listed "$listing" "clickhouse/$CH_STAMP.counts" "clickhouse/$CH_STAMP/.backup"
  grep -q "^clickhouse/$CH_STAMP/data/mieru/backup_test_events/" <<<"$listing" ||
    fail "no data of backup_test_events under clickhouse/$CH_STAMP/"
  grep -q "^clickhouse/$CH_STAMP/data/mieru/backup_test_sessions/" <<<"$listing" ||
    fail "no data of backup_test_sessions under clickhouse/$CH_STAMP/"
  pass

  start 2 "clickhouse/<stamp>.counts holds the MergeTree tables' counts, and not the view"
  manifest=$(crypt remote cat "t:clickhouse/$CH_STAMP.counts" </dev/null | normalize_counts) ||
    fail "cannot read clickhouse/$CH_STAMP.counts through crypt"
  [[ $manifest == "$CH_COUNTS" ]] || fail "the manifest holds '$manifest', want '$CH_COUNTS'"
  pass

  start 2 "no stored clickhouse file holds a test table's name in its content"
  expect_encrypted remote/clickhouse
  pass

  start 2 "/backups is the clickhouse-backups volume and is left with no files"
  container=$(compose ps -q clickhouse) || fail "cannot find the clickhouse container"
  mounts=$(docker inspect -f '{{range .Mounts}}{{println .Destination}}{{end}}' "$container")
  grep -qxF /backups <<<"$mounts" || fail "nothing is mounted at /backups in clickhouse"
  left=$(compose exec -T clickhouse find /backups -type f </dev/null) || fail "cannot list /backups"
  [[ -z $left ]] || fail "files left in /backups: $left"
  pass

  start 2 "the temporary Backup database is dropped"
  extra=$(ch "SELECT name FROM system.databases
              WHERE name NOT IN ('default', 'system', 'INFORMATION_SCHEMA', 'information_schema', 'mieru')
              FORMAT TSV" </dev/null) || fail "cannot list ClickHouse's databases"
  [[ -z $extra ]] || fail "databases left behind: $extra"
  pass
}

# ---------------------------------------------------------------------------------------
# Criterion 3

check_retention() {
  local p_old p_young c_old c_edge c_young listing before after
  # Postgres keeps 30 days and ClickHouse 28: each object sits a day or more from its limit.
  # c_old is past both limits, so the postgres run proves it leaves clickhouse/ alone; p_young
  # is past ClickHouse's only, so the clickhouse run proves it leaves postgres/ alone
  stage postgres 31 && p_old=$STAGED
  stage postgres 29 && p_young=$STAGED
  stage clickhouse 35 && c_old=$STAGED
  stage clickhouse 29 && c_edge=$STAGED
  stage clickhouse 27 && c_young=$STAGED
  plant remote

  start 3 'after a postgres backup, a postgres backup over 30 days old is pruned'
  before=$(now_stamp)
  run_backup "$REMOTE" postgres
  after=$(now_stamp)
  expect_uploaded postgres "$PG_TABLES" "$PG_ROWS" "$before" "$after"
  [[ $PRUNED -gt 0 ]] || fail_run "the last line says pruned 0"
  listing=$(crypt_files remote </dev/null) || fail "cannot list the remote through crypt"
  expect_not_listed "$listing" "postgres/$p_old.dump" "postgres/$p_old.counts"
  pass

  start 3 'and a 29-day-old postgres backup, the earlier ones and every clickhouse object stay'
  expect_listed "$listing" "postgres/$p_young.dump" "postgres/$p_young.counts" \
    "postgres/$PG_STAMP.dump" "postgres/$PG_STAMP.counts" "postgres/$STAMP.dump" "postgres/$STAMP.counts" \
    "clickhouse/$c_old.counts" "clickhouse/$c_old/.backup" "clickhouse/$c_edge.counts" \
    "clickhouse/$c_young.counts" "clickhouse/$CH_STAMP.counts"
  pass

  start 3 'after a clickhouse backup, clickhouse backups over 28 days old are pruned'
  before=$(now_stamp)
  run_backup "$REMOTE" clickhouse
  after=$(now_stamp)
  expect_uploaded clickhouse "$CH_TABLES" "$CH_ROWS" "$before" "$after"
  [[ $PRUNED -gt 0 ]] || fail_run "the last line says pruned 0"
  listing=$(crypt_files remote </dev/null) || fail "cannot list the remote through crypt"
  expect_not_listed "$listing" "clickhouse/$c_old.counts" "clickhouse/$c_old/.backup" \
    "clickhouse/$c_old/data/mieru/backup_test_events/all_1_1_0/data.bin" \
    "clickhouse/$c_edge.counts" "clickhouse/$c_edge/.backup" \
    "clickhouse/$c_edge/data/mieru/backup_test_events/all_1_1_0/data.bin"
  pass

  start 3 'and a 27-day-old clickhouse backup, the earlier one and the 29-day-old postgres backup stay'
  expect_listed "$listing" "clickhouse/$c_young.counts" "clickhouse/$c_young/.backup" \
    "clickhouse/$CH_STAMP.counts" "clickhouse/$CH_STAMP/.backup" "clickhouse/$STAMP.counts" \
    "postgres/$p_young.dump" "postgres/$p_young.counts"
  pass
}

check_failed_upload() {
  local p_old p_young before_listing after_listing
  # Root in the containers ignores file modes, so a read-only folder wouldn't stop rclone.
  # A directory wherever the dump of a run starting in the next 5 minutes would go does
  stage postgres 31 && p_old=$STAGED
  stage postgres 29 && p_young=$STAGED
  plant remote-broken
  # shellcheck disable=SC2016
  raw 'for i in $(seq -2 300); do
         s=$(date -u -d "@$(($1 + i))" +%Y%m%dT%H%M%SZ)
         mkdir -p "/w/remote-broken/postgres/$s.dump" "/w/remote-broken/postgres/$s.dump.bin"
       done' "$(date +%s)" || die "cannot block the broken remote's dump paths"

  start 3 'when the remote cannot be written, backup.sh exits 1, leaves no manifest and prunes nothing'
  before_listing=$(crypt_files remote-broken </dev/null) || fail "cannot list the broken remote"
  expect_listed "$before_listing" "postgres/$p_old.dump" "postgres/$p_old.counts" \
    "postgres/$p_young.dump" "postgres/$p_young.counts"
  run_backup "$WORK/remote-broken" postgres
  [[ $STATUS -eq 1 ]] || fail_run "backup.sh postgres exited $STATUS, want 1"
  after_listing=$(crypt_files remote-broken </dev/null) || fail "cannot list the broken remote"
  [[ $after_listing == "$before_listing" ]] ||
    fail "the remote changed: $(diff <(printf '%s\n' "$before_listing") <(printf '%s\n' "$after_listing") || true)"
  pass
}

# ---------------------------------------------------------------------------------------
# T25 criterion 4: the last-success metric, $BACKUP_METRICS_DIR/backup_<kind>.prom

readonly METRIC=mieru_backup_last_success_timestamp_seconds

# Runs backup.sh <kind> against a remote with BACKUP_METRICS_DIR=<dir>, as run_backup does
run_backup_metrics() {
  local remote=$1 kind=$2 dir=$3
  BACKUP_METRICS_DIR=$dir run_backup "$remote" "$kind"
}

# The files of a folder, sorted, one a line
dir_files() { (cd "$1" && find . -type f | sed 's|^\./||' | LC_ALL=C sort); }

# <dir>/backup_<kind>.prom holds one sample, the metric for <kind>, with a value from
# <before> to <after> (epoch seconds); its other lines are comments or blank
expect_metric() {
  local dir=$1 kind=$2 before=$3 after=$4 file samples value
  file=$dir/backup_$kind.prom
  [[ -f $file ]] || fail "no $file after a successful $kind backup; $dir holds: $(dir_files "$dir" | tr '\n' ' ')"
  samples=$(grep -vE '^[[:space:]]*(#|$)' "$file" || true)
  [[ $samples =~ ^$METRIC\{kind=\"$kind\"\}\ ([0-9]+)$ ]] ||
    fail "$file holds '$samples', want one line '$METRIC{kind=\"$kind\"} <unix seconds>'"
  value=${BASH_REMATCH[1]}
  [[ $value -ge $before && $value -le $after ]] ||
    fail "$file says $value, not a time of this run ($before to $after)"
}

check_metric_written() {
  local dir=$WORK/metrics remote=$WORK/remote-metrics before after files
  mkdir -p "$dir" "$remote"

  start T25-4 'with BACKUP_METRICS_DIR, a postgres backup writes backup_postgres.prom with its run time'
  before=$(date +%s)
  run_backup_metrics "$remote" postgres "$dir"
  after=$(date +%s)
  expect_uploaded postgres "$PG_TABLES" "$PG_ROWS" "$(stamp_of "$before")" "$(stamp_of "$after")"
  expect_metric "$dir" postgres "$before" "$after"
  pass

  start T25-4 'a clickhouse backup writes backup_clickhouse.prom, leaves the postgres file, and no temp file stays'
  cp "$dir/backup_postgres.prom" "$WORK/backup_postgres.prom.before"
  before=$(date +%s)
  run_backup_metrics "$remote" clickhouse "$dir"
  after=$(date +%s)
  expect_uploaded clickhouse "$CH_TABLES" "$CH_ROWS" "$(stamp_of "$before")" "$(stamp_of "$after")"
  expect_metric "$dir" clickhouse "$before" "$after"
  cmp -s "$dir/backup_postgres.prom" "$WORK/backup_postgres.prom.before" ||
    fail "the clickhouse run changed backup_postgres.prom"
  files=$(dir_files "$dir")
  [[ $files == $'backup_clickhouse.prom\nbackup_postgres.prom' ]] ||
    fail "$dir holds '$(tr '\n' ' ' <<<"$files")', want only backup_clickhouse.prom and backup_postgres.prom"
  pass
}

check_metric_kept_on_failure() {
  local dir=$WORK/metrics-failed earlier
  earlier="# an earlier run's file
$METRIC{kind=\"postgres\"} 1700000000"
  mkdir -p "$dir"
  printf '%s\n' "$earlier" >"$dir/backup_postgres.prom"
  cp "$dir/backup_postgres.prom" "$WORK/metrics-failed.before"
  # As check_failed_upload does: a directory wherever the dump of a run starting in the next
  # 5 minutes would go, so the upload fails
  # shellcheck disable=SC2016
  raw 'for i in $(seq -2 300); do
         s=$(date -u -d "@$(($1 + i))" +%Y%m%dT%H%M%SZ)
         mkdir -p "/w/remote-broken-metrics/postgres/$s.dump" "/w/remote-broken-metrics/postgres/$s.dump.bin"
       done' "$(date +%s)" || die "cannot block the dump paths of remote-broken-metrics"

  start T25-4 'a failed upload leaves an earlier backup_postgres.prom as it was, and writes no other file'
  run_backup_metrics "$WORK/remote-broken-metrics" postgres "$dir"
  [[ $STATUS -eq 1 ]] || fail_run "backup.sh postgres exited $STATUS, want 1"
  cmp -s "$dir/backup_postgres.prom" "$WORK/metrics-failed.before" ||
    fail "backup_postgres.prom changed: '$(cat "$dir/backup_postgres.prom" 2>/dev/null || printf '<missing>')'"
  [[ $(dir_files "$dir") == backup_postgres.prom ]] ||
    fail "$dir holds '$(dir_files "$dir" | tr '\n' ' ')', want only backup_postgres.prom"
  pass
}

check_no_metrics_dir() {
  local marker=$WORK/no-metrics.marker before after found
  mkdir -p "$WORK/remote-no-metrics"
  touch "$marker"

  start T25-4 'without BACKUP_METRICS_DIR, a successful backup writes no .prom file'
  before=$(now_stamp)
  run_backup "$WORK/remote-no-metrics" postgres
  after=$(now_stamp)
  expect_uploaded postgres "$PG_TABLES" "$PG_ROWS" "$before" "$after"
  # Where a default could land: the test's folder, the repo the script runs from, the unit's
  # folder on a server
  found=$(
    find "$WORK" . /var/lib/mieru/metrics \( -name node_modules -o -name .git -o -name .venv \) -prune \
      -o -name '*.prom' -newer "$marker" -print 2>/dev/null || true
  )
  [[ -z $found ]] || fail "a run without BACKUP_METRICS_DIR wrote: $(tr '\n' ' ' <<<"$found")"
  pass
}

# ---------------------------------------------------------------------------------------
# Criteria 4 and 5

# The latest stamps of the remote, the newest of each kind with a manifest
PG_LATEST=
CH_LATEST=
# The arguments of the restore-check.sh command restore.sh printed, after the script's name
CHECK_ARGS=()

# Runs restore.sh against the remote. Sets STATUS, LAST_OUT and LAST_LINE, as run_backup does
run_restore() {
  RUNS=$((RUNS + 1))
  LAST_OUT=$WORK/out/$RUNS-restore.log
  STATUS=0
  BACKUP_REMOTE=$REMOTE ops/backup/restore.sh "$@" >"$LAST_OUT" 2>&1 </dev/null || STATUS=$?
  LAST_LINE=$(tail -n 1 "$LAST_OUT")
}

# Runs the restore-check.sh command restore.sh printed, with its own arguments
run_restore_check() {
  RUNS=$((RUNS + 1))
  LAST_OUT=$WORK/out/$RUNS-restore-check.log
  STATUS=0
  BACKUP_REMOTE=$REMOTE ops/backup/restore-check.sh "${CHECK_ARGS[@]}" >"$LAST_OUT" 2>&1 </dev/null ||
    STATUS=$?
  LAST_LINE=$(tail -n 1 "$LAST_OUT")
}

# The newest stamp of <kind> in a crypt listing that has a manifest <kind>/<stamp>.counts
newest_with_manifest() {
  { grep -E "^$1/[0-9]{8}T[0-9]{6}Z\\.counts\$" <<<"$2" || true; } | LC_ALL=C sort | tail -n 1 |
    sed -E "s|^$1/||; s|\\.counts\$||"
}

# A newer backup of each kind that a failed run left without its manifest: latest skips it.
# Its dump is no dump, so a restore that took it would fail
plant_incomplete() {
  local epoch stamp
  epoch=$(($(date +%s) + 3600))
  stamp=$(stamp_of "$epoch")
  mkdir -p "$WORK/stage/postgres" "$WORK/stage/clickhouse/$stamp"
  printf 'not a dump\n' >"$WORK/stage/postgres/$stamp.dump"
  printf '<backup/>\n' >"$WORK/stage/clickhouse/$stamp/.backup"
  printf '%s %s %s\n' postgres "$stamp" "$epoch" clickhouse "$stamp" "$epoch" >"$WORK/stage.ages"
  plant remote
}

# The project's volumes removed and created again: empty databases, as on a new server
fresh_volumes() {
  local tables
  compose down -v --remove-orphans >"$WORK/fixture.log" 2>&1 ||
    die "cannot remove the project's volumes: $(tail -n 5 "$WORK/fixture.log")"
  compose up -d --wait postgres clickhouse >"$WORK/fixture.log" 2>&1 ||
    die "postgres and clickhouse didn't start on fresh volumes: $(tail -n 5 "$WORK/fixture.log")"
  tables=$(psql_q -c "SELECT count(*) FROM pg_tables WHERE schemaname = 'public'" </dev/null) ||
    die "cannot list the fresh Postgres tables"
  [[ $tables -eq 0 ]] || die "fresh Postgres holds $tables tables"
  tables=$(ch "SELECT count() FROM system.tables WHERE database = 'mieru'" </dev/null) ||
    die "cannot list the fresh ClickHouse tables"
  [[ $tables -eq 0 ]] || die "fresh ClickHouse holds $tables tables"
}

# Both databases hold the fixture's tables with the fixture's counts
expect_fixture_counts() {
  local got
  got=$(psql_q -c "SELECT 'backup_test_empty', count(*) FROM backup_test_empty
                   UNION ALL SELECT 'backup_test_orgs', count(*) FROM backup_test_orgs
                   UNION ALL SELECT 'backup_test_users', count(*) FROM backup_test_users
                   ORDER BY 1" </dev/null) || fail "cannot count the Postgres rows"
  [[ $got == "$PG_COUNTS" ]] || fail "Postgres holds '$got', want '$PG_COUNTS'"
  # ClickHouse's ORDER BY after a UNION ALL orders only the last SELECT: sort the whole union
  got=$(ch "SELECT * FROM (SELECT 'backup_test_events' AS t, count() FROM mieru.backup_test_events
            UNION ALL SELECT 'backup_test_sessions' AS t, count() FROM mieru.backup_test_sessions)
            ORDER BY t FORMAT TSV" </dev/null) || fail "cannot count the ClickHouse rows"
  [[ $got == "$CH_COUNTS" ]] || fail "ClickHouse holds '$got', want '$CH_COUNTS'"
}

# The value after <flag> in CHECK_ARGS, or nothing
check_arg() {
  local i
  for ((i = 0; i + 1 < ${#CHECK_ARGS[@]}; i++)); do
    if [[ ${CHECK_ARGS[i]} == "$1" ]]; then
      printf '%s\n' "${CHECK_ARGS[i + 1]}"
      return 0
    fi
  done
}

# restore.sh's last line is the restore-check.sh command for the latest stamps, on the same
# project. Sets CHECK_ARGS
expect_check_command() {
  local words value
  read -ra words <<<"$LAST_LINE"
  [[ ${#words[@]} -gt 1 && ${words[0]} =~ (^|/)restore-check\.sh$ ]] ||
    fail_run "last line '$LAST_LINE', want 'restore-check.sh --postgres <stamp> --clickhouse <stamp> ...'"
  CHECK_ARGS=("${words[@]:1}")
  value=$(check_arg --postgres)
  [[ $value == "$PG_LATEST" ]] || fail_run "the command names postgres '$value', want the latest $PG_LATEST"
  value=$(check_arg --clickhouse)
  [[ $value == "$CH_LATEST" ]] || fail_run "the command names clickhouse '$value', want the latest $CH_LATEST"
  value=$(check_arg --project)
  [[ $value == "$PROJECT" ]] || fail_run "the command names project '$value', want $PROJECT"
  value=$(check_arg --env-file)
  [[ -n $value && $value -ef $ENV_FILE ]] || fail_run "the command names env file '$value', want $ENV_FILE"
}

# A line of restore-check.sh's output for <table>: the expected count, the actual one, then
# the verdict
expect_check_row() {
  local table=$1 expected=$2 actual=$3 verdict=$4 lines
  # No pipe into grep -q: under pipefail its early exit can fail the first grep
  lines=$(grep -E "(^|[^[:alnum:]_])$table([^[:alnum:]_]|\$)" "$LAST_OUT" || true)
  grep -qE "(^|[^0-9])${expected}[^0-9](.*[^0-9])?${actual}[^0-9](.*[^[:alnum:]])?${verdict}([^[:alnum:]]|\$)" \
    <<<"$lines" || fail_run "no line for $table with $expected expected, $actual actual and $verdict"
}

check_restore() {
  local listing container left view
  plant_incomplete
  listing=$(crypt_files remote </dev/null) || fail "cannot list the remote through crypt"
  PG_LATEST=$(newest_with_manifest postgres "$listing")
  CH_LATEST=$(newest_with_manifest clickhouse "$listing")
  # The latest are backups this test made, not the retention fixture's
  [[ -n $PG_LATEST && ! $PG_LATEST < $PG_STAMP ]] || die "the latest postgres backup is '$PG_LATEST'"
  [[ -n $CH_LATEST && ! $CH_LATEST < $CH_STAMP ]] || die "the latest clickhouse backup is '$CH_LATEST'"
  fresh_volumes

  start 4 'on fresh volumes, restore.sh exits 0 and prints the restore-check.sh command of the latest backups'
  run_restore --project "$PROJECT" --env-file "$ENV_FILE"
  [[ $STATUS -eq 0 ]] || fail_run "restore.sh exited $STATUS, want 0"
  expect_check_command
  pass

  start 4 "the databases hold the backups' rows, sessions not filled twice by the view"
  expect_fixture_counts
  view=$(ch "SELECT count() FROM system.tables
             WHERE database = 'mieru' AND name = 'backup_test_sessions_mv'" </dev/null) ||
    fail "cannot list ClickHouse's tables"
  [[ $view -eq 1 ]] || fail "the materialized view backup_test_sessions_mv is not restored"
  pass

  start 4 'restore.sh leaves /backups with no files'
  container=$(compose ps -q clickhouse) || fail "cannot find the clickhouse container"
  [[ -n $container ]] || fail "no clickhouse container"
  left=$(compose exec -T clickhouse find /backups -type f </dev/null) || fail "cannot list /backups"
  [[ -z $left ]] || fail "files left in /backups: $left"
  pass

  start 4 'the printed restore-check.sh exits 0 with PASS: 5 tables match and an ok line per table'
  run_restore_check
  [[ $STATUS -eq 0 ]] || fail_run "restore-check.sh exited $STATUS, want 0"
  grep -qxF 'PASS: 5 tables match' "$LAST_OUT" || fail_run "no line 'PASS: 5 tables match'"
  expect_check_row backup_test_empty 0 0 ok
  expect_check_row backup_test_orgs 2 2 ok
  expect_check_row backup_test_users 1234 1234 ok
  expect_check_row backup_test_events 1000 1000 ok
  expect_check_row backup_test_sessions 250 250 ok
  pass
}

check_restore_refusals() {
  local fail_line table saved wrong tables
  start 5 'restore.sh into databases that have tables exits 1 and changes no count'
  run_restore --project "$PROJECT" --env-file "$ENV_FILE"
  [[ $STATUS -eq 1 ]] || fail_run "restore.sh exited $STATUS, want 1"
  expect_fixture_counts
  pass

  start 5 'after one row is deleted, restore-check.sh exits 1 and its FAIL line names that table only'
  psql_q -c "DELETE FROM backup_test_users WHERE id = 1234" </dev/null >/dev/null ||
    die "cannot delete a row of backup_test_users"
  run_restore_check
  [[ $STATUS -eq 1 ]] || fail_run "restore-check.sh exited $STATUS, want 1"
  expect_check_row backup_test_users 1234 1233 MISMATCH
  fail_line=$(grep -E '^FAIL: ' "$LAST_OUT" | tail -n 1 || true)
  grep -qE '(^|[^[:alnum:]_])backup_test_users([^[:alnum:]_]|$)' <<<"$fail_line" ||
    fail_run "no 'FAIL: <tables>' line naming backup_test_users"
  for table in backup_test_empty backup_test_orgs backup_test_events backup_test_sessions; do
    if grep -qE "(^|[^[:alnum:]_])$table([^[:alnum:]_]|\$)" <<<"$fail_line"; then
      fail_run "the FAIL line names $table, whose count matches"
    fi
  done
  pass

  fresh_volumes
  start 5 'with a wrong BACKUP_PASSPHRASE, restore.sh on fresh volumes exits 1'
  wrong=bt-wrong-passphrase-$RANDOM$RANDOM
  printf '%s\n' "$wrong" >>"$WORK/secrets"
  saved=$BACKUP_PASSPHRASE
  BACKUP_PASSPHRASE=$wrong
  run_restore --project "$PROJECT" --env-file "$ENV_FILE"
  BACKUP_PASSPHRASE=$saved
  [[ $STATUS -eq 1 ]] || fail_run "restore.sh exited $STATUS, want 1"
  pass

  # The case only the empty-target check guards: Postgres alone would restore without error
  start 5 'with Postgres empty and a table in ClickHouse, restore.sh exits 1 and writes into neither'
  ch "CREATE TABLE mieru.backup_test_guard (n UInt8) ENGINE = MergeTree ORDER BY n" </dev/null >/dev/null ||
    die "cannot create a ClickHouse table on the fresh volumes"
  run_restore --project "$PROJECT" --env-file "$ENV_FILE"
  [[ $STATUS -eq 1 ]] || fail_run "restore.sh exited $STATUS, want 1"
  tables=$(psql_q -c "SELECT count(*) FROM pg_tables
                      WHERE schemaname NOT IN ('pg_catalog', 'information_schema')" </dev/null) ||
    fail "cannot list the Postgres tables"
  [[ $tables -eq 0 ]] || fail_run "Postgres holds $tables tables after the refusal, want none"
  tables=$(ch "SELECT name FROM system.tables WHERE database = 'mieru' ORDER BY name FORMAT TSV" </dev/null) ||
    fail "cannot list the ClickHouse tables"
  [[ $tables == backup_test_guard ]] ||
    fail_run "ClickHouse's mieru holds '$tables' after the refusal, want backup_test_guard only"
  pass
}

# Runs a command with the remote as the scripts' runs above do: sets STATUS, LAST_OUT and
# LAST_LINE, and its output joins those criterion 6 reads. <name> names its log
run_logged() {
  local name=$1
  shift
  RUNS=$((RUNS + 1))
  LAST_OUT=$WORK/out/$RUNS-$name.log
  STATUS=0
  BACKUP_REMOTE=$REMOTE "$@" >"$LAST_OUT" 2>&1 </dev/null || STATUS=$?
  LAST_LINE=$(tail -n 1 "$LAST_OUT")
}

# A flag given without its value is a usage error: exit 2 and a message, before any step
check_missing_values() {
  local args words stamps=(--postgres "$PG_LATEST" --clickhouse "$CH_LATEST")
  start 5 'a flag without its value: each script exits 2 with a usage message'
  for args in "restore-check.sh --postgres $PG_LATEST --clickhouse" \
    "restore-check.sh --clickhouse $CH_LATEST --postgres" \
    "restore-check.sh ${stamps[*]} --project" \
    "restore-check.sh ${stamps[*]} --env-file" \
    "restore.sh --postgres" "restore.sh --clickhouse" "restore.sh --project" "restore.sh --env-file" \
    "backup.sh postgres --project" "backup.sh clickhouse --env-file"; do
    read -ra words <<<"$args"
    run_logged usage "ops/backup/${words[0]}" "${words[@]:1}"
    [[ $STATUS -eq 2 ]] || fail_run "'$args' exited $STATUS, want 2"
    grep -qE 'usage|needs' "$LAST_OUT" || fail_run "'$args' printed no usage message"
  done
  pass
}

# ---------------------------------------------------------------------------------------
# Criterion 6, over the output of every script run above and below

# Under `bash -x`, which traces every expansion, the secrets stay out of the trace: the whole
# restore-check.sh over the local remote, and the R2 variables' check
check_xtrace() {
  local leaks
  start 6 'under bash -x, restore-check.sh and the R2 variables check trace no secret'
  run_logged xtrace bash -x ops/backup/restore-check.sh --postgres "$PG_LATEST" --clickhouse "$CH_LATEST" \
    --project "$PROJECT" --env-file "$ENV_FILE"
  # It read both manifests through crypt, then counted: the databases now differ from them
  [[ $STATUS -eq 1 ]] || fail_run "bash -x restore-check.sh exited $STATUS, want 1 (a FAIL past the manifests)"
  grep -q '^FAIL: ' "$LAST_OUT" || fail_run "bash -x restore-check.sh printed no FAIL line"
  leaks=$(grep -lF -f "$WORK/secrets" "$LAST_OUT" || true)
  [[ -z $leaks ]] || fail "a secret is in the trace of restore-check.sh"
  # shellcheck disable=SC2016
  run_logged xtrace-r2 env BACKUP_REMOTE= bash -x -c 'SCRIPT_NAME=xtrace; . ops/backup/lib.sh; check_remote_env'
  [[ $STATUS -eq 0 ]] || fail_run "check_remote_env with the R2 variables exited $STATUS, want 0"
  leaks=$(grep -lF -f "$WORK/secrets" "$LAST_OUT" || true)
  [[ -z $leaks ]] || fail "a secret is in the trace of check_remote_env"
  pass
}

# A database that doesn't answer means restore-check.sh couldn't run: exit 2, not a FAIL of
# its tables. Each service is started again before the verdict, so later checks find it
check_unreachable() {
  local service
  start 5 'with postgres or clickhouse stopped, restore-check.sh exits 2 and prints no FAIL line'
  for service in postgres clickhouse; do
    compose stop "$service" >"$WORK/fixture.log" 2>&1 ||
      die "cannot stop $service: $(tail -n 5 "$WORK/fixture.log")"
    run_logged unreachable ops/backup/restore-check.sh --postgres "$PG_LATEST" --clickhouse "$CH_LATEST" \
      --project "$PROJECT" --env-file "$ENV_FILE"
    compose up -d --wait "$service" >"$WORK/fixture.log" 2>&1 ||
      die "$service didn't start again: $(tail -n 5 "$WORK/fixture.log")"
    [[ $STATUS -eq 2 ]] || fail_run "with $service stopped, restore-check.sh exited $STATUS, want 2"
    if grep -q '^FAIL: ' "$LAST_OUT"; then fail_run "with $service stopped, it printed a FAIL line"; fi
  done
  pass
}

# The size of what a backup uploaded is read back from the remote: when rclone can't read it,
# lib.sh's rclone_bytes fails instead of returning no number
check_size_failure() {
  start 3 "rclone_bytes over a path the remote doesn't hold returns non-zero"
  # shellcheck disable=SC2016
  run_logged size bash -c 'SCRIPT_NAME=size; . ops/backup/lib.sh; check_remote_env; rclone_bytes b:no-such-kind'
  [[ $STATUS -ne 0 ]] || fail_run "rclone_bytes exited 0 and printed '$LAST_LINE'"
  pass
}

check_no_secrets() {
  local leaks
  start 6 "no output of the test's $RUNS script runs holds the access key, the secret or the passphrase"
  [[ $RUNS -gt 0 ]] || fail "no script ran"
  leaks=$(grep -rlF -f "$WORK/secrets" "$WORK/out" || true)
  [[ -z $leaks ]] || fail "a secret is in the output of: $leaks"
  pass
}

main() {
  trap cleanup EXIT
  trap 'exit 130' INT TERM
  [[ $# -eq 0 ]] || { printf 'usage: ops/backup/backup.test.sh\n' >&2; exit 2; }
  setup_fixture
  check_postgres_backup
  check_clickhouse_backup
  check_retention
  check_failed_upload
  # T25 criterion 4, each on a remote of its own: the remote criteria 4 and 5 restore from
  # keeps only the backups above
  check_metric_written
  check_metric_kept_on_failure
  check_no_metrics_dir
  # Criteria 4 and 5 before criterion 6, so that check covers their output too
  check_restore
  check_restore_refusals
  check_missing_values
  check_xtrace
  check_unreachable
  check_size_failure
  check_no_secrets
  printf 'backup.test.sh: all %d checks passed\n' "$CHECKS"
}

main "$@"
