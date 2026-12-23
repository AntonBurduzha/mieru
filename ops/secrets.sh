#!/usr/bin/env bash
# Mieru's secrets in Infisical, from the Mac: a command run with one folder's secrets, a check
# that every folder holds its names, the passwords generated, the server's values imported, the
# CI key rotated.
# Values move between processes on pipes and in environments; it prints names, never a value
set -euo pipefail
export LC_ALL=C

readonly DOMAIN=https://eu.infisical.com
readonly ENV_SLUG=prod
OPS_DIR=$(cd "$(dirname "$0")" && pwd)
readonly OPS_DIR
FOLDERS=(server deploy restore grafana)
PASSWORDS=(POSTGRES_PASSWORD CLICKHOUSE_PASSWORD CLICKHOUSE_READER_PASSWORD BACKUP_PASSPHRASE)
RESTORE_NAMES=(R2_ENDPOINT R2_BUCKET R2_ACCESS_KEY_ID R2_SECRET_ACCESS_KEY BACKUP_PASSPHRASE)
GRAFANA_NAMES=(GRAFANA_URL GRAFANA_AUTH GRAFANA_SM_URL GRAFANA_SM_ACCESS_TOKEN AWS_ACCESS_KEY_ID
  AWS_SECRET_ACCESS_KEY AWS_ENDPOINT_URL_S3 TF_VAR_domain TF_VAR_alert_email TF_VAR_stack_name
  GRAFANA_CLOUD_ACCESS_POLICY_TOKEN)
readonly LINE_RE='^([A-Za-z_][A-Za-z0-9_]*)=(.*)$'
readonly HEX_RE='^[0-9a-f]{64}$'
# The same charsets as server-env.sh's, so an imported value is one a deploy accepts
readonly VALUE_RE='^[A-Za-z0-9._:/@+=,-]+$'
readonly TOKEN_RE='^[A-Za-z0-9+/=_-]+$'

SERVER_NAMES=()
TARGET=()
PROD_PROJECT=
GRAFANA_PROJECT=

die() { printf 'secrets: %s\n' "$*" >&2; exit 1; }
usage() {
  printf 'usage: secrets.sh <server|deploy|restore|grafana> [-- <cmd>...]\n       secrets.sh check|generate|import-server|deploy-key\n' >&2
  exit 2
}

names_of() {
  case $1 in
    server) printf '%s\n' "${SERVER_NAMES[@]}" ;;
    deploy) printf '%s\n' DEPLOY_SSH_KEY ;;
    restore) printf '%s\n' "${RESTORE_NAMES[@]}" ;;
    grafana) printf '%s\n' "${GRAFANA_NAMES[@]}" ;;
  esac
}

# gh finds the repository from the working directory's git remote
variable() { (cd "$OPS_DIR" && gh variable get "$1") || die "gh could not read the repository variable $1"; }

# <folder> -> TARGET, the flags that name it to infisical. Each project id is read once
resolve() {
  local project path
  case $1 in
    server | deploy | restore)
      if [[ -z $PROD_PROJECT ]]; then PROD_PROJECT=$(variable INFISICAL_PROD_PROJECT_ID) || exit 1; fi
      project=$PROD_PROJECT path=/$1 ;;
    grafana)
      if [[ -z $GRAFANA_PROJECT ]]; then GRAFANA_PROJECT=$(variable INFISICAL_GRAFANA_PROJECT_ID) || exit 1; fi
      project=$GRAFANA_PROJECT path=/ ;;
    *) usage ;;
  esac
  [[ -n $project ]] || die "the GitHub variable with $1's project id is empty"
  TARGET=(--silent --domain "$DOMAIN" --projectId "$project" --env "$ENV_SLUG" --path "$path")
}

# <cmd>... with the resolved folder's secrets in its environment, and nowhere else
run_in() { infisical run "${TARGET[@]}" -- "$@"; }

# Of the given names, those the resolved folder holds a value for, one per line
present() {
  # shellcheck disable=SC2016
  run_in bash -c 'for name; do if [[ -n ${!name-} ]]; then printf "%s\n" "$name"; fi; done' bash "$@"
}

has() { [[ $'\n'$1$'\n' == *$'\n'$2$'\n'* ]]; }

# NAME=value lines on stdin into the resolved folder. Its table shows the values, so it goes nowhere
set_from_stdin() { infisical secrets set "${TARGET[@]}" --file /dev/stdin >/dev/null; }

cmd_check() {
  local folder name names found missing failed=0
  for folder in "${FOLDERS[@]}"; do
    resolve "$folder"
    names=()
    while IFS= read -r name; do names+=("$name"); done < <(names_of "$folder")
    found=$(present "${names[@]}") || die "infisical could not read the folder $folder: is it logged in (infisical login --domain $DOMAIN)?"
    missing=
    for name in "${names[@]}"; do
      has "$found" "$name" || missing="$missing $name"
    done
    if [[ -n $missing ]]; then
      printf 'secrets: %s missing%s\n' "$folder" "$missing"
      failed=1
    else
      printf 'secrets: %s complete\n' "$folder"
    fi
  done
  return "$failed"
}

cmd_generate() {
  local found name value stream='' generated=''
  resolve server
  found=$(present "${PASSWORDS[@]}") || die "infisical could not read /server"
  for name in "${PASSWORDS[@]}"; do
    if has "$found" "$name"; then continue; fi
    value=$(openssl rand -hex 32) || die "openssl rand failed"
    [[ $value =~ $HEX_RE ]] || die "openssl rand -hex 32 printed something other than 64 hex digits"
    stream="$stream$name=$value"$'\n'
    generated="$generated $name"
  done
  if [[ -z $generated ]]; then
    printf 'secrets: /server holds all four passwords; nothing generated\n'
    return
  fi
  # A pipe, not a here-string, which bash may write to a temporary file
  printf '%s' "$stream" | set_from_stdin || die "infisical could not set the passwords in /server"
  printf 'secrets: generated in /server:%s\n' "$generated"
}

# Sent to the server's bash on stdin, with the .env names as its arguments
IFS= read -r -d '' READ_SERVER <<'EOF' || true
set -eu
cd /srv/mieru
awk -v names="$*" 'BEGIN { n = split(names, a, " "); for (i = 1; i <= n; i++) want[a[i]] = 1 }
  { i = index($0, "="); if (i > 1 && want[substr($0, 1, i - 1)]) print }' .env
printf 'GRAFANA_CLOUD_TOKEN='
cat secrets/grafana-cloud-token
printf '\n'
EOF
readonly READ_SERVER

cmd_import_server() {
  local found data line name value names=() stream='' seen=' ' missing='' count=0
  [[ -n ${MIERU_HOST-} ]] || die "MIERU_HOST is not set: export MIERU_HOST=<the server's IPv4>"
  resolve server
  found=$(present "${SERVER_NAMES[@]}") || die "infisical could not read /server"
  if [[ -n $found ]]; then
    found=$(printf '%s' "$found" | tr '\n' ' ')
    die "/server already holds ${found% }: import-server fills an empty folder only"
  fi

  for name in "${SERVER_NAMES[@]}"; do
    if [[ $name != GRAFANA_CLOUD_TOKEN ]]; then names+=("$name"); fi
  done
  data=$(printf '%s' "$READ_SERVER" |
    ssh -q -o BatchMode=yes -o ConnectTimeout=10 "deploy@$MIERU_HOST" bash -s -- "${names[@]}") ||
    die "could not read the server's .env and token over ssh"

  while IFS= read -r line; do
    if [[ -z $line ]]; then continue; fi
    [[ $line =~ $LINE_RE ]] || die "the server sent a line that is not NAME=value"
    name=${BASH_REMATCH[1]}
    value=${BASH_REMATCH[2]}
    if [[ ${#value} -ge 2 && $value == \'*\' ]]; then value=${value:1:${#value}-2}; fi
    if [[ $seen == *" $name "* ]]; then die "$name is in the server's .env twice: keep one line there first"; fi
    seen="$seen$name "
    [[ -n $value ]] || die "$name is empty on the server"
    if [[ $name == GRAFANA_CLOUD_TOKEN ]]; then
      [[ $value =~ $TOKEN_RE ]] || die "$name on the server has a character outside [A-Za-z0-9+/=_-]"
    else
      [[ $value =~ $VALUE_RE ]] || die "$name on the server has a character outside [A-Za-z0-9._:/@+=,-]"
    fi
    stream="$stream$name=$value"$'\n'
    count=$((count + 1))
  done < <(printf '%s\n' "$data")
  for name in "${SERVER_NAMES[@]}"; do
    if [[ $seen != *" $name "* ]]; then missing="$missing $name"; fi
  done
  [[ -z $missing ]] || die "the server has no value for:$missing"

  printf '%s' "$stream" | set_from_stdin || die "infisical could not set the server's values in /server"
  printf 'secrets: imported %d names from the server into /server\n' "$count"
}

# Run by the server's login shell, with the new line on stdin: it replaces the CI key's line, or
# adds it, and keeps every other line. mktemp's file is 600, as sshd's StrictModes wants
# shellcheck disable=SC2016
readonly REPLACE_CI_LINE='umask 077
set -eu
f=$HOME/.ssh/authorized_keys
IFS= read -r line
tmp=$(mktemp "$f.XXXXXX")
if awk -v line="$line" '\''
  $NF == "mieru-ci-deploy" { if (!done) print line; done = 1; next }
  { print }
  END { if (!done) print line }'\'' "$f" >"$tmp"; then
  mv "$tmp" "$f"
else
  rm -f "$tmp"
  exit 1
fi'

KEY_DIR=
cmd_deploy_key() {
  local tmp pub
  [[ -n ${MIERU_HOST-} ]] || die "MIERU_HOST is not set: export MIERU_HOST=<the server's IPv4>"
  resolve deploy
  tmp=${TMPDIR:-/tmp}
  KEY_DIR=$(mktemp -d "${tmp%/}/mieru-deploy-key.XXXXXX") || die "mktemp -d failed"
  trap 'rm -rf "$KEY_DIR"' EXIT
  ssh-keygen -q -t ed25519 -N '' -C mieru-ci-deploy -f "$KEY_DIR/key" </dev/null >/dev/null ||
    die "ssh-keygen could not make a key"
  pub=$(awk 'NR == 1 { print $1, $2 }' "$KEY_DIR/key.pub")
  [[ $pub == "ssh-ed25519 "* ]] || die "ssh-keygen wrote no ed25519 public key"

  # A multi-line value needs YAML: a block scalar, each line indented
  {
    printf 'DEPLOY_SSH_KEY: |\n'
    awk '{ print "  " $0 }' "$KEY_DIR/key"
  } >"$KEY_DIR/deploy.yaml"
  infisical secrets set "${TARGET[@]}" --file "$KEY_DIR/deploy.yaml" >/dev/null ||
    die "infisical could not set DEPLOY_SSH_KEY in /deploy"
  printf 'secrets: /deploy holds a new DEPLOY_SSH_KEY\n'

  printf 'restrict,command="/srv/mieru/ops/deploy.sh" %s mieru-ci-deploy\n' "$pub" |
    ssh -q -o BatchMode=yes -o ConnectTimeout=10 "deploy@$MIERU_HOST" "$REPLACE_CI_LINE" ||
    die "could not replace the mieru-ci-deploy line on the server, which still takes the old key: run deploy-key again"
  printf "secrets: the server's mieru-ci-deploy line now holds the new key\n"

  local listed
  listed=$(cd "$OPS_DIR" && gh secret list --env production) ||
    die "gh could not list the production environment's secrets"
  if printf '%s\n' "$listed" | awk '$1 == "DEPLOY_SSH_KEY" { found = 1 } END { exit !found }'; then
    (cd "$OPS_DIR" && gh secret delete DEPLOY_SSH_KEY --env production >/dev/null) ||
      die "gh could not delete DEPLOY_SSH_KEY from the production environment"
    printf "secrets: DEPLOY_SSH_KEY deleted from GitHub's production environment\n"
  else
    printf "secrets: GitHub's production environment holds no DEPLOY_SSH_KEY\n"
  fi
}

main() {
  local name
  [[ $# -gt 0 ]] || usage
  command -v infisical >/dev/null || die "infisical is not installed: brew install infisical/get-cli/infisical"
  command -v gh >/dev/null || die "gh is not installed: brew install gh"
  while IFS= read -r name; do SERVER_NAMES+=("$name"); done < <("$OPS_DIR/server-env.sh" --names)
  [[ ${#SERVER_NAMES[@]} -gt 1 ]] || die "server-env.sh --names listed nothing"
  # A name left in this shell would reach a command as if the store held it
  for name in "${SERVER_NAMES[@]}" DEPLOY_SSH_KEY "${RESTORE_NAMES[@]}" "${GRAFANA_NAMES[@]}"; do
    unset "$name"
  done

  case $1 in
    server | deploy | restore | grafana)
      resolve "$1"
      shift
      if [[ $# -gt 0 ]]; then
        [[ $1 == -- ]] || usage
        shift
      fi
      if [[ $# -eq 0 ]]; then set -- bash; fi
      exec infisical run "${TARGET[@]}" -- "$@" ;;
    check) [[ $# -eq 1 ]] || usage; cmd_check ;;
    generate) [[ $# -eq 1 ]] || usage; cmd_generate ;;
    import-server) [[ $# -eq 1 ]] || usage; cmd_import_server ;;
    deploy-key) [[ $# -eq 1 ]] || usage; cmd_deploy_key ;;
    *) usage ;;
  esac
}

main "$@"
