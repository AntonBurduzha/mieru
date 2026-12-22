#!/usr/bin/env bash
# Runs ops/secrets.sh with fakes of infisical, gh, ssh and openssl first on PATH, and an ssh-keygen
# that records its call and runs the real one. The fake store is a folder per project, environment
# and path; the fake ssh runs its command over a folder that stands for the server. Each check runs
# in a subshell of its own over a fresh store. The dummy values are new on each run, and the last
# check looks for every one of them, and for the private keys deploy-key made, in every argv the
# fakes saw and in every output. Works with the bash 3.2 of macOS
set -euo pipefail

cd "$(dirname "$0")/.."

readonly SCRIPT=ops/secrets.sh
readonly RUN_ID=$RANDOM$RANDOM
readonly PROD_ID=t32-prod-$RUN_ID
readonly GRAFANA_ID=t32-grafana-$RUN_ID
# TEST-NET-3: nothing answers there, should a real ssh ever run
readonly HOST=203.0.113.7
FOLDERS=(server deploy restore grafana)
PASSWORDS=(POSTGRES_PASSWORD CLICKHOUSE_PASSWORD CLICKHOUSE_READER_PASSWORD BACKUP_PASSPHRASE)

# The /server names as the spec defines them: server.env.example's but the lines deploy.sh sets,
# plus the token
SERVER_NAMES=$(awk -F= '
  /^[A-Za-z_][A-Za-z0-9_]*=/ && $1 != "MIERU_TAG" && $1 != "MIERU_ALLOY_CONFIG" && $1 != "MIERU_CLICKHOUSE_CONFIG" { print $1 }
  END { print "GRAFANA_CLOUD_TOKEN" }' ops/server.env.example | LC_ALL=C sort -u)
readonly SERVER_NAMES
readonly RESTORE_NAMES='R2_ENDPOINT R2_BUCKET R2_ACCESS_KEY_ID R2_SECRET_ACCESS_KEY BACKUP_PASSPHRASE'
readonly GRAFANA_NAMES='GRAFANA_URL GRAFANA_AUTH GRAFANA_SM_URL GRAFANA_SM_ACCESS_TOKEN AWS_ACCESS_KEY_ID
  AWS_SECRET_ACCESS_KEY AWS_ENDPOINT_URL_S3 TF_VAR_domain TF_VAR_alert_email TF_VAR_stack_name
  GRAFANA_CLOUD_ACCESS_POLICY_TOKEN'

names_of() {
  case $1 in
    server) printf '%s\n' "$SERVER_NAMES" ;;
    deploy) printf 'DEPLOY_SSH_KEY\n' ;;
    restore) printf '%s\n' "$RESTORE_NAMES" | tr ' ' '\n' ;;
    grafana) printf '%s\n' "$GRAFANA_NAMES" | tr ' ' '\n' | awk 'NF' ;;
  esac | LC_ALL=C sort
}

all_names() {
  local folder
  for folder in "${FOLDERS[@]}"; do names_of "$folder"; done | LC_ALL=C sort -u
}

# A name left in the test's environment would reach the command as if the store held it
while IFS= read -r name; do unset "$name"; done < <(all_names)
unset MIERU_HOST INFISICAL_PROJECT_ID INFISICAL_TOKEN INFISICAL_API_URL BASH_ENV ENV CDPATH

WORK=$(mktemp -d)
trap 'rm -rf "$WORK"' EXIT
readonly FAKE_DIR=$WORK/fake
readonly PROBE=$WORK/bin/probe
mkdir -p "$WORK/bin" "$WORK/out" "$WORK/home" "$FAKE_DIR/gh/variables"
# Every dummy value, one per line: the fixed strings the last check looks for
: >"$WORK/secrets"
: >"$WORK/runs"
: >"$WORK/argv.log"
: >"$WORK/generated"
all_names >"$FAKE_DIR/probe-names"

FAKE_REAL_OPENSSL=$(command -v openssl || true)
FAKE_REAL_SSH_KEYGEN=$(command -v ssh-keygen || true)
export FAKE_DIR FAKE_REAL_OPENSSL FAKE_REAL_SSH_KEYGEN
export FAKE_ALL_ARGV=$WORK/argv.log FAKE_ALL_GENERATED=$WORK/generated
export FAKE_SSH_DEST=deploy@$HOST FAKE_USER_TOKEN=t32-user-token-$RUN_ID
export HOME=$WORK/home
printf '%s\n' "$FAKE_USER_TOKEN" >>"$WORK/secrets"

write_fakes() {
  cat >"$WORK/bin/infisical" <<'EOF'
#!/usr/bin/env bash
# The fake Infisical CLI: $FAKE_DIR/store/<project id>/<environment slug><folder path>/<NAME>
# holds one value. Every call's argv is recorded, and what `secrets set --file` read
set -euo pipefail

log=$FAKE_DIR/log/infisical
mkdir -p "$log"
call=$log/$(($(find "$log" -mindepth 1 -maxdepth 1 | wc -l) + 1))
mkdir "$call"
printf '%s\n' "$@" >"$call/argv"
{ printf 'infisical'; printf ' %s' "$@"; printf '\n'; } >>"$FAKE_ALL_ARGV"

die() { printf 'fake infisical: %s\n' "$*" >&2; exit 1; }
read_value() { VALUE=$(cat "$1"; printf x); VALUE=${VALUE%x}; }

slug=dev path=/ project=${INFISICAL_PROJECT_ID-} format=dotenv file= plain=0 command=
words=()
rest=()
while [[ $# -gt 0 ]]; do
  case $1 in
    --) shift; rest=("$@"); break ;;
    --env=*) slug=${1#*=} ;;
    --path=*) path=${1#*=} ;;
    --projectId=* | --project-id=* | --workspaceId=*) project=${1#*=} ;;
    --format=*) format=${1#*=} ;;
    --file=*) file=${1#*=} ;;
    --command=*) command=${1#*=} ;;
    --plain | --plain=true) plain=1 ;;
    --env | --path | --projectId | --project-id | --workspaceId | --format | --file | --command | --domain | \
      --type | --token | --output | --tags | --projectSlug | --template | --watch-interval)
      [[ $# -ge 2 ]] || die "flag needs an argument: $1"
      case $1 in
        --env) slug=$2 ;;
        --path) path=$2 ;;
        --projectId | --project-id | --workspaceId) project=$2 ;;
        --format) format=$2 ;;
        --file) file=$2 ;;
        --command) command=$2 ;;
      esac
      shift ;;
    -*) ;;
    *) words+=("$1") ;;
  esac
  shift
done

o=0
if [[ ${words[0]-} == secrets-manager ]]; then o=1; fi
cmd=${words[o]-}
sub=${words[o + 1]-}

case $cmd in
  '' | version) printf 'infisical version 0.46.3\n'; exit 0 ;;
  login | init | vault) printf 'fake infisical: %s does nothing here\n' "$cmd" >&2; exit 0 ;;
  user)
    if [[ $sub == get && ${words[o + 2]-} == token ]]; then printf '%s\n' "$FAKE_USER_TOKEN"; fi
    exit 0 ;;
esac

[[ $path == /* ]] || path=/$path
while [[ $path == */ && $path != / ]]; do path=${path%/}; done
[[ -n $project ]] || die "no project: pass --projectId or set INFISICAL_PROJECT_ID"
[[ -d $FAKE_DIR/store/$project ]] || die "project $project not found"
[[ -d $FAKE_DIR/store/$project/$slug ]] || die "environment $slug not found in project $project"
folder=$FAKE_DIR/store/$project/$slug${path%/}
[[ -d $folder ]] || die "folder $path not found in environment $slug"
printf '%s %s %s\n' "$project" "$slug" "$path" >"$call/target"

names() {
  local f
  for f in "$folder"/*; do
    if [[ -f $f ]]; then printf '%s\n' "${f##*/}"; fi
  done | LC_ALL=C sort
}

table_start() {
  printf '┌──────────────┬──────────────┬──────────────┐\n'
  printf '│ %s │ %s │ %s │\n' "$1" "$2" "$3"
  printf '├──────────────┼──────────────┼──────────────┤\n'
}
row() { printf '│ %s │ %s │ %s │\n' "$1" "$2" "$3"; }
table_end() { printf '└──────────────┴──────────────┴──────────────┘\n'; }

json_escape() {
  printf '%s' "$1" | awk 'BEGIN { ORS = "" } { gsub(/\\/, "\\\\"); gsub(/"/, "\\\""); if (NR > 1) printf "\\n"; printf "%s", $0 }'
}

set_names=()
set_values=()
add() {
  [[ $1 =~ ^[A-Za-z_][A-Za-z0-9_]*$ ]] || die "invalid secret name '$1'"
  [[ -n $2 ]] || die "the value of $1 is empty: secret values cannot be empty"
  set_names+=("$1")
  set_values+=("$2")
}

parse_dotenv() {
  local line name value
  while IFS= read -r line || [[ -n $line ]]; do
    line=${line%$'\r'}
    case $line in '' | '#'*) continue ;; esac
    line=${line#export }
    [[ $line == *=* ]] || die "a line of the file has no '='"
    name=${line%%=*}
    value=${line#*=}
    if [[ ${#value} -ge 2 && ($value == \'*\' || $value == \"*\") ]]; then value=${value:1:${#value}-2}; fi
    add "$name" "$value"
  done <"$1"
}

parse_yaml() {
  local line name= value= block=0
  while IFS= read -r line || [[ -n $line ]]; do
    if [[ $block -eq 1 ]]; then
      if [[ $line == '  '* || -z $line ]]; then value=$value${line#  }$'\n'; continue; fi
      add "$name" "$value"
      block=0
    fi
    case $line in '' | '#'* | ---) continue ;; esac
    name=${line%%:*}
    value=${line#*:}
    value=${value# }
    if [[ $value == '|' || $value == '|-' ]]; then block=1; value=; continue; fi
    if [[ ${#value} -ge 2 && ($value == \'*\' || $value == \"*\") ]]; then value=${value:1:${#value}-2}; fi
    add "$name" "$value"
  done <"$1"
  if [[ $block -eq 1 ]]; then add "$name" "$value"; fi
}

case $cmd in
  run)
    count=0
    while IFS= read -r name; do
      read_value "$folder/$name"
      export "$name=$VALUE"
      count=$((count + 1))
    done < <(names)
    printf 'Injecting %d Infisical secrets into your application process\n' "$count" >&2
    if [[ ${#rest[@]} -gt 0 ]]; then exec "${rest[@]}"; fi
    if [[ -n $command ]]; then exec sh -c "$command"; fi
    die "run needs a command after -- or --command" ;;
  export)
    case $format in dotenv | dotenv-export | json | yaml) ;; *) die "unsupported format $format" ;; esac
    if [[ $format == json ]]; then printf '['; fi
    sep=
    while IFS= read -r name; do
      read_value "$folder/$name"
      case $format in
        dotenv) printf "%s='%s'\n" "$name" "$VALUE" ;;
        dotenv-export) printf "export %s='%s'\n" "$name" "$VALUE" ;;
        yaml) printf '%s: %s\n' "$name" "$VALUE" ;;
        json) printf '%s{"key":"%s","value":"%s","type":"shared"}' "$sep" "$name" "$(json_escape "$VALUE")"; sep=, ;;
      esac
    done < <(names)
    if [[ $format == json ]]; then printf ']\n'; fi ;;
  secrets)
    case $sub in
      '')
        [[ $plain -eq 0 ]] || die "unsupported here: secrets --plain; use export, or secrets get <names> --plain"
        table_start 'SECRET NAME' 'SECRET VALUE' 'SECRET TYPE'
        while IFS= read -r name; do
          read_value "$folder/$name"
          row "$name" "$VALUE" shared
        done < <(names)
        table_end ;;
      get)
        if [[ $plain -eq 0 ]]; then table_start 'SECRET NAME' 'SECRET VALUE' 'SECRET TYPE'; fi
        i=$((o + 2))
        while [[ $i -lt ${#words[@]} ]]; do
          name=${words[i]}
          type=shared
          if [[ -f $folder/$name ]]; then read_value "$folder/$name"; else VALUE='*not found*' type='*not found*'; fi
          if [[ $plain -eq 1 ]]; then printf '%s\n' "$VALUE"; else row "$name" "$VALUE" "$type"; fi
          i=$((i + 1))
        done
        if [[ $plain -eq 0 ]]; then table_end; fi ;;
      set)
        i=$((o + 2))
        while [[ $i -lt ${#words[@]} ]]; do
          pair=${words[i]}
          [[ $pair == *=* ]] || die "secrets set takes NAME=value pairs or --file"
          add "${pair%%=*}" "${pair#*=}"
          i=$((i + 1))
        done
        if [[ -n $file ]]; then
          cat -- "$file" >"$call/file" || die "cannot read $file"
          case $file in
            *.yaml | *.yml) parse_yaml "$call/file" ;;
            *) parse_dotenv "$call/file" ;;
          esac
        fi
        [[ ${#set_names[@]} -gt 0 ]] || die "nothing to set"
        table_start 'SECRET NAME' 'SECRET VALUE' 'STATUS'
        i=0
        while [[ $i -lt ${#set_names[@]} ]]; do
          if [[ -f $folder/${set_names[i]} ]]; then status='SECRET VALUE MODIFIED'; else status='SECRET CREATED'; fi
          printf '%s' "${set_values[i]}" >"$folder/${set_names[i]}"
          row "${set_names[i]}" "${set_values[i]}" "$status"
          i=$((i + 1))
        done
        table_end ;;
      delete)
        deleted=
        i=$((o + 2))
        while [[ $i -lt ${#words[@]} ]]; do
          rm -f "$folder/${words[i]}"
          deleted="$deleted ${words[i]}"
          i=$((i + 1))
        done
        printf 'secret name(s) [%s] have been deleted from your project\n' "${deleted# }" ;;
      *) die "unsupported: secrets $sub" ;;
    esac ;;
  *) die "unsupported command: $cmd" ;;
esac
EOF

  cat >"$WORK/bin/gh" <<'EOF'
#!/usr/bin/env bash
# The fake gh: repository variables are $FAKE_DIR/gh/variables/<NAME>, environment secrets
# $FAKE_DIR/gh/secrets/<environment>/<NAME>
set -euo pipefail

log=$FAKE_DIR/log/gh
mkdir -p "$log"
call=$log/$(($(find "$log" -mindepth 1 -maxdepth 1 | wc -l) + 1))
mkdir "$call"
printf '%s\n' "$@" >"$call/argv"
{ printf 'gh'; printf ' %s' "$@"; printf '\n'; } >>"$FAKE_ALL_ARGV"

die() { printf 'fake gh: %s\n' "$*" >&2; exit 1; }

group=${1-} verb=${2-}
if [[ $# -ge 2 ]]; then shift 2; else set --; fi
name= jq= json= env=
while [[ $# -gt 0 ]]; do
  case $1 in
    -R | --repo | -o | --org | -t | --template | -b | --body | -a | --app) shift ;;
    -e | --env) env=$2; shift ;;
    --json) json=$2; shift ;;
    -q | --jq) jq=$2; shift ;;
    -*) ;;
    *) if [[ -z $name ]]; then name=$1; fi ;;
  esac
  shift
done

case $group:$verb in
  variable:get)
    file=$FAKE_DIR/gh/variables/$name
    [[ -n $name && -f $file ]] || die "variable $name was not found"
    value=$(cat "$file")
    if [[ -n $jq ]]; then
      [[ $jq == .value ]] || die "the fake reads only --jq .value"
      printf '%s\n' "$value"
    elif [[ -n $json ]]; then
      printf '{"name":"%s","value":"%s"}\n' "$name" "$value"
    else
      printf '%s\n' "$value"
    fi ;;
  variable:list)
    for file in "$FAKE_DIR/gh/variables"/*; do
      if [[ -f $file ]]; then printf '%s\t%s\t2026-12-19T00:00:00Z\n' "${file##*/}" "$(cat "$file")"; fi
    done ;;
  secret:delete | secret:remove)
    file=$FAKE_DIR/gh/secrets/${env:-repository}/$name
    [[ -n $name && -f $file ]] || die "HTTP 404: secret $name not found"
    rm -f "$file"
    printf 'Deleted secret %s from %s\n' "$name" "${env:-the repository}" ;;
  secret:list)
    for file in "$FAKE_DIR/gh/secrets/${env:-repository}"/*; do
      if [[ -f $file ]]; then printf '%s\t2026-12-19T00:00:00Z\n' "${file##*/}"; fi
    done ;;
  auth:status) printf 'Logged in to github.com\n' >&2 ;;
  repo:view) printf 'AntonBurduzha/mieru\n' ;;
  *) die "unsupported: gh $group $verb" ;;
esac
EOF

  cat >"$WORK/bin/ssh" <<'EOF'
#!/usr/bin/env bash
# The fake ssh: records the call and its stdin, then runs the remote command with bash in a bare
# environment over $FAKE_DIR/server, whose srv/mieru and home/deploy stand for the server's
set -uo pipefail

log=$FAKE_DIR/log/ssh
mkdir -p "$log"
call=$log/$(($(find "$log" -mindepth 1 -maxdepth 1 | wc -l) + 1))
mkdir "$call"
printf '%s\n' "$@" >"$call/argv"
{ printf 'ssh'; printf ' %s' "$@"; printf '\n'; } >>"$FAKE_ALL_ARGV"

user=
while [[ $# -gt 0 ]]; do
  case $1 in
    -l) user=$2; shift 2 ;;
    -l?*) user=${1#-l}; shift ;;
    -[BbcDEeFIiJLmOoPpQRSWw]) shift 2 ;;
    --) shift; break ;;
    -*) shift ;;
    *) break ;;
  esac
done
dest=${1-}
if [[ $# -gt 0 ]]; then shift; fi
if [[ -n $user && $dest != *@* ]]; then dest=$user@$dest; fi
command="$*"
printf '%s\n' "$dest" >"$call/dest"
printf '%s' "$command" >"$call/command"
cat >"$call/stdin"
if [[ $dest != "$FAKE_SSH_DEST" ]]; then
  printf 'ssh: Could not resolve hostname %s\n' "$dest" >&2
  exit 255
fi

root=$FAKE_DIR/server
rewrite() { sed -e "s|/srv/mieru|$root/srv/mieru|g" -e "s|/home/deploy|$root/home/deploy|g"; }
remote=(env -i "HOME=$root/home/deploy" USER=deploy LOGNAME=deploy PATH=/usr/local/bin:/usr/bin:/bin LANG=C)
shell_re='^(/usr)?(/bin/)?(ba)?sh( |$)'
cd "$root/home/deploy" || exit 255
if [[ -z $command ]]; then
  rewrite <"$call/stdin" | "${remote[@]}" bash -s
elif [[ $command =~ $shell_re && $command != *' -c'* ]]; then
  rewrite <"$call/stdin" | "${remote[@]}" bash -c "$(printf '%s' "$command" | rewrite)"
else
  "${remote[@]}" bash -c "$(printf '%s' "$command" | rewrite)" <"$call/stdin"
fi
EOF

  cat >"$WORK/bin/openssl" <<'EOF'
#!/usr/bin/env bash
# The fake openssl: rand -hex 32 prints a value the test knows; anything else goes to the real one
set -euo pipefail
{ printf 'openssl'; printf ' %s' "$@"; printf '\n'; } >>"$FAKE_ALL_ARGV"
if [[ $# -eq 3 && $1 == rand && $2 == -hex && $3 == 32 ]]; then
  value=$(printf '%04x' $RANDOM $RANDOM $RANDOM $RANDOM $RANDOM $RANDOM $RANDOM $RANDOM \
    $RANDOM $RANDOM $RANDOM $RANDOM $RANDOM $RANDOM $RANDOM $RANDOM)
  mkdir -p "$FAKE_DIR/log"
  printf '%s\n' "$value" >>"$FAKE_ALL_GENERATED"
  printf '%s\n' "$value" >>"$FAKE_DIR/log/generated"
  printf '%s\n' "$value"
  exit 0
fi
[[ -n ${FAKE_REAL_OPENSSL-} ]] || { printf 'fake openssl: no real openssl for: %s\n' "$*" >&2; exit 1; }
exec "$FAKE_REAL_OPENSSL" "$@"
EOF

  cat >"$WORK/bin/ssh-keygen" <<'EOF'
#!/usr/bin/env bash
# Records the call, then runs the real ssh-keygen: the keys it makes are real ones
set -euo pipefail
log=$FAKE_DIR/log/ssh-keygen
mkdir -p "$log"
call=$log/$(($(find "$log" -mindepth 1 -maxdepth 1 | wc -l) + 1))
mkdir "$call"
printf '%s\n' "$@" >"$call/argv"
{ printf 'ssh-keygen'; printf ' %s' "$@"; printf '\n'; } >>"$FAKE_ALL_ARGV"
[[ -n ${FAKE_REAL_SSH_KEYGEN-} ]] || { printf 'fake ssh-keygen: no real ssh-keygen for: %s\n' "$*" >&2; exit 1; }
exec "$FAKE_REAL_SSH_KEYGEN" "$@"
EOF

  cat >"$WORK/bin/scp" <<'EOF'
#!/usr/bin/env bash
{ printf '%s' "${0##*/}"; printf ' %s' "$@"; printf '\n'; } >>"$FAKE_ALL_ARGV"
printf 'fake %s: this test fakes ssh only\n' "${0##*/}" >&2
exit 1
EOF
  cp "$WORK/bin/scp" "$WORK/bin/sftp"
  cp "$WORK/bin/scp" "$WORK/bin/rsync"

  cat >"$PROBE" <<'EOF'
#!/usr/bin/env bash
# Records its arguments and, of the names the test knows, those in its environment with their values
set -euo pipefail
out=$FAKE_DIR/probe/$1
mkdir -p "$out/env"
printf '%s\n' "$@" >"$out/argv"
while IFS= read -r name; do
  if [[ -n ${!name+set} ]]; then printf '%s' "${!name}" >"$out/env/$name"; fi
done <"$FAKE_DIR/probe-names"
EOF

  chmod +x "$WORK/bin/infisical" "$WORK/bin/gh" "$WORK/bin/ssh" "$WORK/bin/openssl" "$WORK/bin/ssh-keygen" \
    "$WORK/bin/scp" "$WORK/bin/sftp" "$WORK/bin/rsync" "$PROBE"
}

write_fakes
printf '%s' "$PROD_ID" >"$FAKE_DIR/gh/variables/INFISICAL_PROD_PROJECT_ID"
printf '%s' "$GRAFANA_ID" >"$FAKE_DIR/gh/variables/INFISICAL_GRAFANA_PROJECT_ID"
for name in INFISICAL_DEPLOY_IDENTITY_ID INFISICAL_GRAFANA_PLAN_IDENTITY_ID INFISICAL_GRAFANA_APPLY_IDENTITY_ID; do
  printf 'identity-%s-%s' "$RUN_ID" "$name" >"$FAKE_DIR/gh/variables/$name"
done
export PATH=$WORK/bin:$PATH

CHECK=
LAST_OUT=
STATUS=0
STDIN_FILE=/dev/null

die() { printf 'secrets.test.sh: could not run: %s\n' "$*" >&2; exit 2; }
start() { CHECK=$1; }
pass() { printf 'ok - criterion 2: %s\n' "$CHECK"; }
fail() {
  printf 'not ok - criterion 2: %s\n    %s\n' "$CHECK" "$*"
  : >"$WORK/reported"
  exit 1
}

patterns() { cat "$WORK/secrets" "$WORK/generated" | awk 'NF'; }

# Each dummy value replaced, so a failure's output never shows one
redact() {
  patterns >"$WORK/patterns"
  awk 'FILENAME == ARGV[1] { if (length($0)) s[++n] = $0; next }
       { for (i = 1; i <= n; i++) while ((p = index($0, s[i])) > 0) $0 = substr($0, 1, p - 1) "<value>" substr($0, p + length(s[i])); print }' \
    "$WORK/patterns" -
}

fail_run() {
  printf 'not ok - criterion 2: %s\n    %s\n    its output, last 10 lines:\n' "$CHECK" "$*"
  tail -n 10 "$LAST_OUT" | redact | sed 's/^/      /'
  : >"$WORK/reported"
  exit 1
}

count_lines() { printf '%s\n' "$1" | awk 'NF' | wc -l | tr -d ' '; }

# Sets STATUS and LAST_OUT (stdout and stderr); stdin is $STDIN_FILE
run_secrets() {
  local label=$1
  shift
  LAST_OUT=$(mktemp "$WORK/out/$label.XXXXXX")
  STATUS=0
  "$SCRIPT" "$@" <"$STDIN_FILE" >"$LAST_OUT" 2>&1 || STATUS=$?
  printf '%s %s\n' "$STATUS" "$label" >>"$WORK/runs"
}

folder_dir() {
  case $1 in
    grafana) printf '%s' "$FAKE_DIR/store/$GRAFANA_ID/prod" ;;
    *) printf '%s' "$FAKE_DIR/store/$PROD_ID/prod/$1" ;;
  esac
}

# Every folder there and empty, no call recorded, no server
reset_fakes() {
  local folder
  rm -rf "$FAKE_DIR/store" "$FAKE_DIR/log" "$FAKE_DIR/probe" "$FAKE_DIR/server"
  mkdir -p "$FAKE_DIR/log" "$FAKE_DIR/probe"
  for folder in "${FOLDERS[@]}"; do mkdir -p "$(folder_dir "$folder")"; done
}

put() {
  printf '%s' "$3" >"$(folder_dir "$1")/$2"
  printf '%s\n' "$3" >>"$WORK/secrets"
}

# Every name the folder needs, with values of its own: /restore's R2 names differ from /server's
fill() {
  local name
  while IFS= read -r name; do put "$1" "$name" "t32-$RUN_ID-$1-$name"; done < <(names_of "$1")
}

fill_all() {
  local folder
  for folder in "${FOLDERS[@]}"; do fill "$folder"; done
}

remove() { rm -f "$(folder_dir "$1")/$2"; }

# NAME=value lines, sorted
folder_map() {
  local file
  for file in "$(folder_dir "$1")"/*; do
    if [[ -f $file ]]; then printf '%s=%s\n' "${file##*/}" "$(cat "$file")"; fi
  done | LC_ALL=C sort
}

store_snapshot() {
  (cd "$FAKE_DIR/store" && find . -type f | LC_ALL=C sort | while IFS= read -r file; do
    printf '%s %s\n' "$file" "$(cksum <"$file")"
  done)
}

differing_names() {
  LC_ALL=C comm -3 <(printf '%s\n' "$1") <(printf '%s\n' "$2") | sed 's/^[[:space:]]*//' | cut -d= -f1 |
    LC_ALL=C sort -u | tr '\n' ' '
}

expect_folder() {
  local got
  got=$(folder_map "$1")
  [[ $got == "$2" ]] || fail "/$1 in the store differs from the expected names and values for: $(differing_names "$2" "$got")(values not shown)"
}

expect_probe() {
  local dir=$FAKE_DIR/probe/$1/env got want
  [[ -d $dir ]] || fail_run "the command never ran"
  got=$(cd "$dir" && for file in *; do if [[ -f $file ]]; then printf '%s=%s\n' "$file" "$(cat "$file")"; fi; done |
    LC_ALL=C sort)
  want=$(folder_map "$2")
  [[ $got == "$want" ]] ||
    fail "the command's environment differs from $2's names and values for: $(differing_names "$want" "$got")(values not shown)"
}

# <folder>, then complete or its missing names, one per line
expect_check_line() {
  local folder=$1 want=$2 line got
  line=$(grep -E "^secrets: $folder( |\$)" "$LAST_OUT" || true)
  [[ -n $line && $line != *$'\n'* ]] || fail_run "$(count_lines "$line") lines 'secrets: $folder ...', want one"
  if [[ $want == complete ]]; then
    [[ $line == "secrets: $folder complete" ]] ||
      fail_run "the line for $folder is '$(redact <<<"$line")', want 'secrets: $folder complete'"
  else
    [[ $line == "secrets: $folder missing "* ]] ||
      fail_run "the line for $folder is '$(redact <<<"$line")', want 'secrets: $folder missing <names>'"
    got=$(printf '%s\n' "${line#"secrets: $folder missing "}" |
      awk '{ gsub(/,/, " "); for (i = 1; i <= NF; i++) print $i }' | LC_ALL=C sort)
    [[ $got == "$want" ]] ||
      fail_run "the line for $folder names '$(printf '%s' "$got" | tr '\n' ' ')', want '$(printf '%s' "$want" | tr '\n' ' ')'"
  fi
}

calls_of() { find "$FAKE_DIR/log/$1" -mindepth 1 -maxdepth 1 -type d 2>/dev/null | wc -l | tr -d ' '; }

# The server as it is before T32's merge: a checkout with no ops/server-env.sh yet, its .env
# with deploy.sh's MIERU_TAG line, and the token file. Sets IMPORT_WANT, what /server should hold
IMPORT_WANT=
fake_server() {
  local name value dir=$FAKE_DIR/server/srv/mieru
  mkdir -p "$dir/secrets" "$FAKE_DIR/server/home/deploy"
  IMPORT_WANT=
  (
    umask 077
    printf 'MIERU_TAG=%040d\n' 9 >"$dir/.env"
  )
  while IFS= read -r name; do
    value=t32-$RUN_ID-host-$name
    printf '%s\n' "$value" >>"$WORK/secrets"
    IMPORT_WANT=$IMPORT_WANT$name=$value$'\n'
    if [[ $name == GRAFANA_CLOUD_TOKEN ]]; then
      (umask 077 && printf '%s' "$value" >"$dir/secrets/grafana-cloud-token")
    else
      printf '%s=%s\n' "$name" "$value" >>"$dir/.env"
    fi
  done <<<"$SERVER_NAMES"
  IMPORT_WANT=$(printf '%s' "$IMPORT_WANT" | LC_ALL=C sort)
}

# The server's authorized_keys: the developer's own key, the CI key's forced line, another key
readonly CI_OPTIONS='restrict,command="/srv/mieru/ops/deploy.sh"'
readonly DEV_KEY_LINE="ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIDev$RUN_ID developer@mac"
readonly OLD_CI_KEY_LINE="$CI_OPTIONS ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIOldCi$RUN_ID mieru-ci-deploy"
readonly OTHER_KEY_LINE="from=\"198.51.100.4\",restrict ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIBackup$RUN_ID backup@nas"

authorized_keys() { printf '%s' "$FAKE_DIR/server/home/deploy/.ssh/authorized_keys"; }

fake_authorized_keys() {
  local dir=$FAKE_DIR/server/home/deploy/.ssh
  mkdir -p "$dir"
  chmod 700 "$dir"
  (umask 077 && printf '%s\n' "$DEV_KEY_LINE" "$OLD_CI_KEY_LINE" "$OTHER_KEY_LINE" >"$dir/authorized_keys")
}

# GitHub's production environment, with the old key as its secret
fake_github_secret() {
  rm -rf "$FAKE_DIR/gh/secrets"
  mkdir -p "$FAKE_DIR/gh/secrets/production"
  printf 'set\n' >"$FAKE_DIR/gh/secrets/production/DEPLOY_SSH_KEY"
}

# <flag> <recorded argv files>: the value after the flag, or in its --flag=value form, one per line
flag_values() {
  local flag=$1 file line next
  shift
  for file in "$@"; do
    next=0
    while IFS= read -r line; do
      if [[ $next -eq 1 ]]; then
        printf '%s\n' "$line"
        next=0
        continue
      fi
      case $line in
        "$flag") next=1 ;;
        "$flag="*) printf '%s\n' "${line#"$flag="}" ;;
      esac
    done <"$file"
  done
}

# The --file of each infisical secrets set into the prod project's /deploy, one per line
deploy_set_files() {
  local call
  for call in "$FAKE_DIR"/log/infisical/*; do
    if [[ ! -f $call/target ]] || ! grep -qxF "$PROD_ID prod /deploy" "$call/target"; then continue; fi
    if grep -qx secrets "$call/argv" && grep -qx set "$call/argv"; then flag_values --file "$call/argv"; fi
  done
}

# Every folder filled, the old key in /deploy and GitHub's production environment, its line in the
# server's authorized_keys between two others, and TMPDIR an empty folder of the check's; then
# deploy-key, which must succeed. /deploy's key goes into $WORK/key-<label> (600, as ssh-keygen
# wants it), and its lines into $WORK/key-lines-<label> and the list the last check looks for, but
# the first, which every unencrypted ed25519 key shares. Sets OTHERS_BEFORE
OTHERS_BEFORE=
run_deploy_key() {
  local label=$1 stored
  [[ -n $FAKE_REAL_SSH_KEYGEN ]] || fail "no ssh-keygen on PATH: deploy-key's checks need the real one"
  reset_fakes
  fill_all
  fake_authorized_keys
  fake_github_secret
  OTHERS_BEFORE=$(store_snapshot | grep -v '^\./[^ ]*/prod/deploy/' || true)
  export MIERU_HOST=$HOST TMPDIR=$WORK/tmp-$label
  mkdir -p "$TMPDIR"
  run_secrets "$label" deploy-key
  stored=$(folder_dir deploy)/DEPLOY_SSH_KEY
  if [[ -f $stored ]]; then
    (umask 077 && cp "$stored" "$WORK/key-$label")
    awk '!/^-----/ && n++ > 0 && length($0) >= 16' "$WORK/key-$label" >"$WORK/key-lines-$label"
    cat "$WORK/key-lines-$label" >>"$WORK/secrets"
  fi
  [[ $STATUS -eq 0 ]] || fail_run "deploy-key exited $STATUS, want 0"
}

# <label>: sets NEW_KEY_PUB to the public half, type and base64, of the key run_deploy_key copied
NEW_KEY_PUB=
read_new_key() {
  [[ -s $WORK/key-lines-$1 ]] || fail "/deploy's DEPLOY_SSH_KEY is not a new private key"
  NEW_KEY_PUB=$("$FAKE_REAL_SSH_KEYGEN" -y -f "$WORK/key-$1" 2>/dev/null | awk '{ print $1, $2 }' || true)
  [[ -n $NEW_KEY_PUB ]] || fail "/deploy's DEPLOY_SSH_KEY is not a private key ssh-keygen can read"
}

test_each_folder_runs_the_command_with_its_secrets() {
  local folder
  start "<folder> -- <cmd> runs <cmd>, its arguments kept, with exactly that folder's names and values: server, deploy, restore of the prod project, grafana of the Grafana one"
  reset_fakes
  fill_all
  for folder in "${FOLDERS[@]}"; do
    run_secrets "folder-$folder" "$folder" -- "$PROBE" "$folder" 'two words'
    [[ $STATUS -eq 0 ]] || fail_run "secrets.sh $folder -- <cmd> exited $STATUS, want 0"
    expect_probe "$folder" "$folder"
    [[ $(cat "$FAKE_DIR/probe/$folder/argv") == "$folder"$'\n''two words' ]] ||
      fail "the command's arguments were '$(tr '\n' '|' <"$FAKE_DIR/probe/$folder/argv")', want '$folder|two words|'"
  done
  pass
}

test_bare_folder_opens_bash_with_its_secrets() {
  local stdin
  start "<folder> with no command runs bash, which reads its commands from stdin, with the folder's secrets"
  reset_fakes
  fill_all
  stdin=$(mktemp "$WORK/stdin.XXXXXX")
  printf '"%s" interactive\n' "$PROBE" >"$stdin"
  STDIN_FILE=$stdin
  run_secrets interactive restore
  [[ $STATUS -eq 0 ]] || fail_run "secrets.sh restore with commands on stdin exited $STATUS, want 0"
  expect_probe interactive restore
  pass
}

test_command_exit_status_is_kept() {
  start "secrets.sh exits with the command's status"
  reset_fakes
  fill_all
  run_secrets exit-status deploy -- sh -c 'exit 3'
  [[ $STATUS -eq 3 ]] || fail_run "secrets.sh deploy -- sh -c 'exit 3' exited $STATUS, want 3"
  pass
}

test_check_reports_complete_folders() {
  local folder
  start "check prints 'secrets: <folder> complete' for each of the four folders and exits 0"
  reset_fakes
  fill_all
  run_secrets check-complete check
  [[ $STATUS -eq 0 ]] || fail_run "check exited $STATUS, want 0"
  for folder in "${FOLDERS[@]}"; do expect_check_line "$folder" complete; done
  pass
}

test_check_reports_missing_names() {
  start "check prints 'secrets: <folder> missing <names>' for each folder that misses names, 'complete' for the rest, and exits 1"
  reset_fakes
  fill_all
  remove server ACME_EMAIL
  remove server GRAFANA_CLOUD_TOKEN
  remove deploy DEPLOY_SSH_KEY
  remove grafana TF_VAR_alert_email
  remove grafana AWS_ENDPOINT_URL_S3
  run_secrets check-missing check
  [[ $STATUS -eq 1 ]] || fail_run "check exited $STATUS, want 1"
  expect_check_line server $'ACME_EMAIL\nGRAFANA_CLOUD_TOKEN'
  expect_check_line deploy DEPLOY_SSH_KEY
  expect_check_line restore complete
  expect_check_line grafana $'AWS_ENDPOINT_URL_S3\nTF_VAR_alert_email'
  pass
}

test_check_wants_every_server_name() {
  start "on an empty /server, check names every name of server-env.sh --names, the token included"
  reset_fakes
  fill deploy
  fill restore
  fill grafana
  run_secrets check-empty-server check
  [[ $STATUS -eq 1 ]] || fail_run "check exited $STATUS, want 1"
  expect_check_line server "$SERVER_NAMES"
  pass
}

test_check_wants_every_grafana_name() {
  start "on an empty /grafana, check names every /grafana name, GRAFANA_CLOUD_ACCESS_POLICY_TOKEN included"
  reset_fakes
  fill server
  fill deploy
  fill restore
  run_secrets check-empty-grafana check
  [[ $STATUS -eq 1 ]] || fail_run "check exited $STATUS, want 1"
  expect_check_line grafana "$(names_of grafana)"
  pass
}

test_generate_fills_an_empty_server() {
  local name value values others
  start "generate on an empty /server sets each of the four passwords to an openssl rand -hex 32 of its own, and nothing else"
  reset_fakes
  fill deploy
  fill restore
  fill grafana
  others=$(store_snapshot | grep -v '^\./[^ ]*/prod/server/' || true)
  run_secrets generate-empty generate
  [[ $STATUS -eq 0 ]] || fail_run "generate exited $STATUS, want 0"
  [[ $(folder_map server | cut -d= -f1) == "$(printf '%s\n' "${PASSWORDS[@]}" | LC_ALL=C sort)" ]] ||
    fail "/server holds '$(folder_map server | cut -d= -f1 | tr '\n' ' ')', want the four passwords only"
  values=
  for name in "${PASSWORDS[@]}"; do
    value=$(cat "$(folder_dir server)/$name")
    grep -qxF -- "$value" "$FAKE_DIR/log/generated" 2>/dev/null ||
      fail "$name's value is not one openssl rand -hex 32 printed"
    values=$values$value$'\n'
  done
  [[ $(printf '%s' "$values" | LC_ALL=C sort -u | wc -l | tr -d ' ') -eq ${#PASSWORDS[@]} ]] ||
    fail "two passwords got the same value"
  [[ $(store_snapshot | grep -v '^\./[^ ]*/prod/server/' || true) == "$others" ]] ||
    fail "generate changed a folder other than /server"
  pass
}

test_generate_skips_set_names() {
  local before name value snapshot
  start "generate sets only the unset passwords, never overwrites one, and a second run changes nothing"
  reset_fakes
  fill_all
  remove server CLICKHOUSE_PASSWORD
  remove server CLICKHOUSE_READER_PASSWORD
  before=$(store_snapshot)
  run_secrets generate-partial generate
  [[ $STATUS -eq 0 ]] || fail_run "generate exited $STATUS, want 0"
  for name in CLICKHOUSE_PASSWORD CLICKHOUSE_READER_PASSWORD; do
    [[ -f $(folder_dir server)/$name ]] || fail "generate didn't set the unset $name"
    value=$(cat "$(folder_dir server)/$name")
    grep -qxF -- "$value" "$FAKE_DIR/log/generated" 2>/dev/null ||
      fail "$name's value is not one openssl rand -hex 32 printed"
  done
  [[ $(cat "$(folder_dir server)/CLICKHOUSE_PASSWORD") != "$(cat "$(folder_dir server)/CLICKHOUSE_READER_PASSWORD")" ]] ||
    fail "the two passwords got the same value"
  [[ $(store_snapshot | grep -vE '/prod/server/CLICKHOUSE(_READER)?_PASSWORD ' || true) == "$before" ]] ||
    fail "generate changed a value that was set: $(diff <(printf '%s\n' "$before") <(store_snapshot) | grep '^[<>]' | cut -d' ' -f2 | tr '\n' ' ' || true)"
  snapshot=$(store_snapshot)
  run_secrets generate-again generate
  [[ $STATUS -eq 0 ]] || fail_run "a second generate exited $STATUS, want 0"
  [[ $(store_snapshot) == "$snapshot" ]] || fail "a second generate changed the store"
  pass
}

test_import_server_copies_the_server_values() {
  local others call dest
  start "import-server copies the server's --names values and its token into an empty /server, over ssh deploy@\$MIERU_HOST"
  reset_fakes
  fill deploy
  fill restore
  fill grafana
  fake_server
  others=$(store_snapshot | grep -v '^\./[^ ]*/prod/server/' || true)
  export MIERU_HOST=$HOST
  run_secrets import import-server
  [[ $STATUS -eq 0 ]] || fail_run "import-server exited $STATUS, want 0"
  [[ $(calls_of ssh) -gt 0 ]] || fail "ssh never ran"
  for call in "$FAKE_DIR/log/ssh"/*; do
    dest=$(cat "$call/dest")
    [[ $dest == "deploy@$HOST" ]] || fail "ssh went to '$dest', want deploy@$HOST"
  done
  expect_folder server "$IMPORT_WANT"
  [[ $(store_snapshot | grep -v '^\./[^ ]*/prod/server/' || true) == "$others" ]] ||
    fail "import-server changed a folder other than /server"
  pass
}

test_import_server_refuses_a_non_empty_server() {
  local before
  start "import-server refuses a /server that holds a name: exits non-zero after reading it, and changes nothing"
  reset_fakes
  fill deploy
  fill restore
  fill grafana
  put server MIERU_DOMAIN "t32-$RUN_ID-already-there.example"
  fake_server
  before=$(store_snapshot)
  export MIERU_HOST=$HOST
  run_secrets import-non-empty import-server
  [[ $STATUS -ne 0 ]] || fail_run "import-server into a non-empty /server exited 0"
  grep -qxF "$PROD_ID prod /server" "$FAKE_DIR"/log/infisical/*/target 2>/dev/null ||
    fail_run "no infisical call read the prod project's /server: the refusal didn't come from its content"
  [[ $(store_snapshot) == "$before" ]] || fail "the store changed"
  pass
}

test_import_server_needs_mieru_host() {
  local before
  start "import-server without MIERU_HOST exits non-zero naming it, runs no ssh and changes nothing"
  reset_fakes
  fill deploy
  fill restore
  fill grafana
  fake_server
  before=$(store_snapshot)
  unset MIERU_HOST
  run_secrets import-no-host import-server
  [[ $STATUS -ne 0 ]] || fail_run "import-server without MIERU_HOST exited 0"
  grep -q MIERU_HOST "$LAST_OUT" || fail_run "its output doesn't name MIERU_HOST"
  [[ $(calls_of ssh) -eq 0 ]] || fail "ssh ran $(calls_of ssh) times"
  [[ $(store_snapshot) == "$before" ]] || fail "the store changed"
  pass
}

test_deploy_key_sets_a_new_key_in_deploy() {
  local file names files
  start "deploy-key sets /deploy's DEPLOY_SSH_KEY, and nothing else, to a new ed25519 private key that infisical reads from a .yaml file"
  run_deploy_key deploy-key-store
  names=$(cd "$(folder_dir deploy)" && for file in *; do if [[ -f $file ]]; then printf '%s\n' "$file"; fi; done)
  [[ $names == DEPLOY_SSH_KEY ]] || fail "/deploy holds '$(printf '%s' "$names" | tr '\n' ' ')', want DEPLOY_SSH_KEY only"
  [[ $(cat "$(folder_dir deploy)/DEPLOY_SSH_KEY") != "t32-$RUN_ID-deploy-DEPLOY_SSH_KEY" ]] ||
    fail "/deploy still holds the old DEPLOY_SSH_KEY"
  read_new_key deploy-key-store
  [[ $NEW_KEY_PUB == "ssh-ed25519 "* ]] || fail "/deploy's new key is a '${NEW_KEY_PUB%% *}' key, want ssh-ed25519"
  files=$(deploy_set_files)
  [[ -n $files ]] || fail "no infisical secrets set --file <file> into the prod project's /deploy"
  while IFS= read -r file; do
    case $file in
      *.yaml | *.yml) ;;
      *) fail "infisical read /deploy's key from '$file', want a .yaml file: a multi-line value needs one" ;;
    esac
  done <<<"$files"
  [[ $(store_snapshot | grep -v '^\./[^ ]*/prod/deploy/' || true) == "$OTHERS_BEFORE" ]] ||
    fail "deploy-key changed a folder other than /deploy"
  pass
}

test_deploy_key_replaces_the_servers_ci_line() {
  local call dest keys ci kept want
  start "deploy-key replaces the server's mieru-ci-deploy line in authorized_keys, over ssh deploy@\$MIERU_HOST, with $CI_OPTIONS and the new key's public half, and keeps the other lines"
  run_deploy_key deploy-key-line
  read_new_key deploy-key-line
  [[ $(calls_of ssh) -gt 0 ]] || fail "ssh never ran"
  for call in "$FAKE_DIR/log/ssh"/*; do
    dest=$(cat "$call/dest")
    [[ $dest == "deploy@$HOST" ]] || fail "ssh went to '$dest', want deploy@$HOST"
  done
  keys=$(authorized_keys)
  want="$CI_OPTIONS $NEW_KEY_PUB mieru-ci-deploy"
  ci=$(awk 'NF && $NF == "mieru-ci-deploy"' "$keys")
  [[ -n $ci && $ci != *$'\n'* ]] || fail "authorized_keys has $(count_lines "$ci") mieru-ci-deploy lines, want one"
  [[ $ci == "$want" ]] || fail "its mieru-ci-deploy line is '$(redact <<<"$ci")', want '$want'"
  kept=$(awk 'NF && $NF != "mieru-ci-deploy"' "$keys")
  [[ $kept == "$DEV_KEY_LINE"$'\n'"$OTHER_KEY_LINE" ]] ||
    fail "the other lines of authorized_keys changed: '$(redact <<<"$kept" | tr '\n' '|')'"
  [[ -z $(find "$keys" \( -perm -020 -o -perm -002 \)) ]] ||
    fail "authorized_keys is writable by group or others, which sshd's StrictModes refuses"
  pass
}

test_deploy_key_deletes_the_github_secret() {
  start "deploy-key deletes DEPLOY_SSH_KEY from GitHub's production environment"
  run_deploy_key deploy-key-github
  [[ ! -e $FAKE_DIR/gh/secrets/production/DEPLOY_SSH_KEY ]] ||
    fail "DEPLOY_SSH_KEY is still in GitHub's production environment"
  pass
}

test_deploy_key_leaves_no_temp_dir() {
  local keys path paths
  start "deploy-key leaves no temp dir: the folders of the key ssh-keygen wrote and of the file infisical read are gone, and TMPDIR is empty"
  run_deploy_key deploy-key-tmp
  [[ $(calls_of ssh-keygen) -gt 0 ]] || fail "ssh-keygen never ran"
  keys=$(flag_values -f "$FAKE_DIR"/log/ssh-keygen/*/argv)
  [[ -n $keys ]] || fail "no ssh-keygen call wrote a key file (-f <path>)"
  paths=$keys$'\n'$(deploy_set_files)
  while IFS= read -r path; do
    case $path in
      /*/*) [[ ! -e ${path%/*} ]] || fail "the folder of $path is still there" ;;
    esac
  done <<<"$paths"
  left=$(cd "$TMPDIR" && find . -mindepth 1 -maxdepth 1 | sed 's|^\./||' | tr '\n' ' ')
  [[ -z $left ]] || fail "deploy-key left in TMPDIR: ${left% }"
  pass
}

test_deploy_key_puts_no_private_key_in_an_argv_or_output() {
  local lines leaks=''
  start "deploy-key's new private key is in no argv the fakes saw and not in its output, and never reaches the server"
  run_deploy_key deploy-key-leak
  lines=$WORK/key-lines-deploy-key-leak
  [[ -s $lines ]] || fail "/deploy holds no new private key to look for"
  if grep -qF -f "$lines" "$WORK/argv.log"; then leaks="$leaks an argv,"; fi
  if grep -qF -f "$lines" "$LAST_OUT"; then leaks="$leaks its output,"; fi
  if grep -rqF -f "$lines" "$FAKE_DIR/log/ssh" 2>/dev/null; then leaks="$leaks what ssh sent the server,"; fi
  if grep -rqF -f "$lines" "$FAKE_DIR/server" 2>/dev/null; then leaks="$leaks a file on the server,"; fi
  [[ -z $leaks ]] || fail "the private key is in${leaks%,}"
  pass
}

test_deploy_key_needs_mieru_host() {
  local before keys_before
  start "deploy-key without MIERU_HOST exits non-zero naming it, runs no ssh, and changes neither the store, GitHub's secret nor authorized_keys"
  reset_fakes
  fill_all
  fake_authorized_keys
  fake_github_secret
  before=$(store_snapshot)
  keys_before=$(cksum <"$(authorized_keys)")
  unset MIERU_HOST
  run_secrets deploy-key-no-host deploy-key
  [[ $STATUS -ne 0 ]] || fail_run "deploy-key without MIERU_HOST exited 0"
  grep -q MIERU_HOST "$LAST_OUT" || fail_run "its output doesn't name MIERU_HOST"
  [[ $(calls_of ssh) -eq 0 ]] || fail "ssh ran $(calls_of ssh) times"
  [[ $(store_snapshot) == "$before" ]] || fail "the store changed"
  [[ -e $FAKE_DIR/gh/secrets/production/DEPLOY_SSH_KEY ]] ||
    fail "DEPLOY_SSH_KEY was deleted from GitHub's production environment"
  [[ $(cksum <"$(authorized_keys)") == "$keys_before" ]] || fail "authorized_keys changed"
  pass
}

test_no_value_in_an_argv_or_output() {
  local leaks
  start "no planted, generated or imported value is in an argv the fakes saw or in any output of secrets.sh"
  if ! grep -q '^0 import$' "$WORK/runs" || ! grep -q '^0 generate-' "$WORK/runs"; then
    fail "no import-server or no generate run succeeded: with no value moved, the search proves nothing"
  fi
  grep -q '^infisical ' "$WORK/argv.log" || fail "no infisical call was recorded"
  patterns >"$WORK/patterns"
  leaks=$(grep -lF -f "$WORK/patterns" "$WORK/argv.log" || true)
  [[ -z $leaks ]] || fail "a value is in an argv: $(grep -F -f "$WORK/patterns" "$WORK/argv.log" | cut -d' ' -f1-3 | sort -u | tr '\n' ' ')"
  leaks=$(grep -rlF -f "$WORK/patterns" "$WORK/out" || true)
  [[ -z $leaks ]] || fail "a value is in the output of: $(printf '%s\n' "$leaks" | sed 's|.*/||; s|\.[^.]*$||' | sort -u | tr '\n' ' ')"
  pass
}

main() {
  local check status failed=0 total=0
  [[ $# -eq 0 ]] || { printf 'usage: ops/secrets.test.sh\n' >&2; exit 2; }
  [[ -f ops/server.env.example ]] || die "no ops/server.env.example"
  for check in test_each_folder_runs_the_command_with_its_secrets test_bare_folder_opens_bash_with_its_secrets \
    test_command_exit_status_is_kept test_check_reports_complete_folders test_check_reports_missing_names \
    test_check_wants_every_server_name test_check_wants_every_grafana_name test_generate_fills_an_empty_server test_generate_skips_set_names \
    test_import_server_copies_the_server_values test_import_server_refuses_a_non_empty_server \
    test_import_server_needs_mieru_host test_deploy_key_sets_a_new_key_in_deploy \
    test_deploy_key_replaces_the_servers_ci_line test_deploy_key_deletes_the_github_secret \
    test_deploy_key_leaves_no_temp_dir test_deploy_key_puts_no_private_key_in_an_argv_or_output \
    test_deploy_key_needs_mieru_host test_no_value_in_an_argv_or_output; do
    total=$((total + 1))
    rm -f "$WORK/reported"
    # Each check in a subshell of its own: a failure ends that check only
    set +e
    (
      set -e
      "$check"
    )
    status=$?
    set -e
    if [[ $status -ne 0 ]]; then
      failed=$((failed + 1))
      [[ -e $WORK/reported ]] || printf 'not ok - %s: stopped by a failing command, status %d\n' "$check" "$status"
    fi
  done
  if [[ $failed -gt 0 ]]; then
    printf 'secrets.test.sh: %d of %d checks failed\n' "$failed" "$total"
    exit 1
  fi
  printf 'secrets.test.sh: all %d checks passed\n' "$total"
}

main "$@"
