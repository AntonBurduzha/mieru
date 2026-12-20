#!/usr/bin/env bash
# Stage 1 checks the commit, pulls its image and moves the checkout; a failure there changes
# nothing. Then the target commit's own copy of this script runs stage 2, so a commit that
# changes the deploy steps is deployed by those steps. Stage 2 first writes .env from what CI
# sent on stdin, then brings the services that run no app image and the backup units to the
# commit, so a fresh server comes up from one deploy. A failure in stage 2 stops the deploy, and
# the services not reached yet keep the old version.
# Everything is inside main(), called on the last line, so bash has read the whole script
# before anything runs, even when the checkout replaces this file
set -euo pipefail

# Set only by ops/deploy.test.sh, which deploys into a folder of its own and its own systemd folder
readonly APP_DIR=${MIERU_APP_DIR:-/srv/mieru}
readonly SYSTEMD_DIR=${MIERU_SYSTEMD_DIR:-/etc/systemd/system}
readonly UNITS_DIR=$APP_DIR/ops/backup/systemd
# Started when missing, never recreated: a recreate would drop their connections, and a new
# definition can need steps of its own, such as a dump before a major version
readonly DATABASES=(postgres redis)
# Brought to the commit, in this order: Compose recreates each whose definition changed, and
# compose.prod.yaml's mieru.config labels make a change to ops/clickhouse or ops/alloy one
readonly INFRA_SERVICES=(clickhouse alloy caddy)
# A first start of ClickHouse can take its healthcheck's 20 retries
readonly INFRA_SECONDS=180
# A commit without apps/web/Dockerfile has no web image: its deploy skips them
readonly WEB_DIR=/opt/mieru/web
readonly WEB_IMAGE=ghcr.io/antonburduzha/mieru-web
# The app services' image, named here to pull and prune it: compose.prod.yaml names it for
# everything else
readonly APP_IMAGE=ghcr.io/antonburduzha/mieru-app
# Restarted first, in this order: the stream's reader is new before any new ingest
# writes to it. No port, so ready means startup_complete in the log
readonly BACKGROUND_SERVICES=(writer worker)
# Restarted next, in this order. Each entry is <service>:<port of its /health/ready>
readonly APP_SERVICES=(ingest-1:8001 ingest-2:8001 api:8000)
# The pause after ingest-1 before ingest-2 stops. It must be longer than Caddy's
# fail_duration (5 s) plus one health_interval (2 s), so Caddy has ingest-1 back in
# the rotation (ops/caddy/Caddyfile)
readonly SETTLE_SECONDS=10
readonly READY_SECONDS=30
readonly FETCH_SECONDS=120
readonly PULL_SECONDS=600

SHA=

log() { printf '\n==> %s\n' "$*"; }
die() { printf 'deploy: %s\n' "$*" >&2; exit 1; }
usage() { printf 'usage: deploy.sh <full 40-character commit sha on main>\n' >&2; exit 2; }

compose() { docker compose -f compose.prod.yaml "$@"; }

# True when sshd runs this script as the CI key's forced command. sshd then puts what
# the client sent in SSH_ORIGINAL_COMMAND, and the key can't run anything else.
forced() { [[ -n ${SSH_ORIGINAL_COMMAND+set} ]]; }

parse_sha() {
  local arg
  if forced; then
    # The whole text the client sent must be the sha: no splitting, so a second
    # word or a second line fails the match below
    arg=$SSH_ORIGINAL_COMMAND
  else
    [[ $# -eq 1 ]] || usage
    arg=$1
  fi
  # In bash's =~, ^ and $ anchor to the whole string, not to a line
  [[ $arg =~ ^[0-9a-f]{40}$ ]] || usage
  SHA=$arg
}

# Stage 1: every failure here leaves the checkout and the containers as they were
sync_checkout() {
  # One deploy at a time. The lock lives as long as file descriptor 9, which
  # survives the exec into stage 2 and closes when the deploy ends
  exec 9>"$APP_DIR/.git/mieru-deploy.lock"
  flock -n 9 || die "another deploy is running"

  [[ -z $(git status --porcelain) ]] || die "the checkout in $APP_DIR has local changes"

  log "Checking $SHA"
  # The timeouts keep a stalled GitHub or GHCR from holding the lock after CI gives up.
  # 9>&- closes the lock for git: fetch can start a background gc that outlives it
  timeout "$FETCH_SECONDS" git fetch --quiet origin main 9>&- \
    || die "git fetch failed or took over ${FETCH_SECONDS}s"
  git merge-base --is-ancestor "$SHA" origin/main 2>/dev/null || die "$SHA is not a commit on main"
  # The forced command runs $APP_DIR/ops/deploy.sh: a commit without it would leave
  # the CI key unable to deploy anything afterwards
  if forced && ! git cat-file -e "$SHA:ops/deploy.sh" 2>/dev/null; then
    die "$SHA has no ops/deploy.sh: roll back to it by hand (ops/README.md)"
  fi

  log "Pulling the image"
  # One image serves every app service; a commit CI hasn't published fails here. docker pull,
  # not compose's: compose reads .env, which a fresh server has only after stage 2's first step
  timeout "$PULL_SECONDS" docker pull --quiet "$APP_IMAGE:$SHA" >/dev/null \
    || die "no image for $SHA within ${PULL_SECONDS}s: has CI published it?"
  if has_web; then
    check_web
  fi

  log "Moving the checkout to $SHA"
  git checkout --quiet --detach "$SHA"

  if [[ -f $APP_DIR/ops/deploy.sh ]]; then
    MIERU_DEPLOY_STAGE=apply exec bash "$APP_DIR/ops/deploy.sh" "$SHA"
  fi
  # Only a commit older than this script has no deploy.sh: carry on with this copy
  apply
}

migrate() {
  # One-off containers of the new image migrate Postgres, then ClickHouse. A failure
  # stops the deploy here, before .env names the new tag and before any app restart.
  # --no-deps: the databases are already up. -T: CI's ssh session has no terminal.
  log "Migrating Postgres"
  local output
  # The output is kept to tell one failure apart, and printed either way
  if output=$(MIERU_TAG=$SHA docker compose -f compose.prod.yaml run --rm --no-deps -T api \
    alembic upgrade head 2>&1); then
    printf '%s\n' "$output"
  elif [[ $output == *"Can't locate revision"* ]]; then
    # A rollback past a migration: the database knows a revision this older image doesn't.
    # Migrations only expand the schema, so the older code runs on it
    printf '%s\n' "$output"
    log "Postgres is ahead of this image (a rollback): migrations skipped"
  else
    printf '%s\n' "$output" >&2
    die "Postgres migrations failed; nothing was restarted"
  fi
  log "Migrating ClickHouse"
  MIERU_TAG=$SHA docker compose -f compose.prod.yaml run --rm --no-deps -T api \
    python -m mieru.tools.ch_migrate || die "ClickHouse migrations failed; nothing was restarted"
}

has_web() { git cat-file -e "$SHA:apps/web/Dockerfile" 2>/dev/null; }

# Before anything changes: install_web writes to WEB_DIR as this user, from the image pulled
# here. Stage 2 calls it again before migrating, because stage 1 may be an older copy of this
# script without it. Once pulled, the second pull is a quick no-op
check_web() {
  [[ -d $WEB_DIR && -w $WEB_DIR ]] \
    || die "$WEB_DIR is not a directory deploy can write to: see ops/README.md section 11"
  timeout "$PULL_SECONDS" docker pull --quiet "$WEB_IMAGE:$SHA" >/dev/null \
    || die "no web image for $SHA within ${PULL_SECONDS}s: has CI published it, and is the package public?"
}

# deploy's own uid, so the files on the host belong to deploy. --pull never: the image is
# already here (check_web), and a pull now would have no timeout
install_web() {
  log "Installing the web app"
  docker run --rm --pull never --network none --read-only --user "$(id -u):$(id -g)" \
    -v "$WEB_DIR:/target" "$WEB_IMAGE:$SHA" "$SHA" \
    || die "the web install failed: the app services run $SHA, current still names the previous release"
}

# Every deploy pulls one tag of each image, named by its commit, so without this the
# disk fills with old ones. A rollback pulls its image from GHCR again, so no old tag
# is worth keeping. docker refuses to remove an image a container still uses, and a
# failure here only warns: the deploy itself is done
prune_images() {
  log "Pruning old images"
  local repo ref removed=0
  for repo in "$APP_IMAGE" "$WEB_IMAGE"; do
    while read -r ref; do
      [[ $ref == "$repo:$SHA" || $ref == *:"<none>" ]] && continue
      if docker image rm "$ref" >/dev/null 2>&1; then
        removed=$((removed + 1))
      else
        printf 'deploy: warning: could not remove %s\n' "$ref" >&2
      fi
    done < <(docker image ls --format '{{.Repository}}:{{.Tag}}' "$repo")
  done
  docker image prune --force >/dev/null || printf 'deploy: warning: docker image prune failed\n' >&2
  printf 'deploy: %d old image tags removed\n' "$removed"
}

# <NAME=value>...: deploy.sh's own lines of .env, each replaced, or added when .env has none,
# the rest kept. The values are hashes: no space, no quote
set_env() {
  [[ -f .env ]] || die "$APP_DIR has no .env"
  local tmp
  # mktemp creates the file with mode 600. Inside .git, so it never shows up in
  # git status, and on the same file system, so mv replaces .env in one step
  tmp=$(mktemp "$APP_DIR/.git/mieru-env.XXXXXX")
  awk -v lines="$*" '
    BEGIN {
      n = split(lines, l, " ")
      for (i = 1; i <= n; i++) { k = substr(l[i], 1, index(l[i], "=") - 1); want[k] = l[i]; order[i] = k }
    }
    { k = substr($0, 1, index($0, "=") - 1) }
    k in want { if (!(k in done)) print want[k]; done[k] = 1; next }
    { print }
    END { for (i = 1; i <= n; i++) if (!(order[i] in done)) print want[order[i]] }' .env >"$tmp" \
    || { rm -f "$tmp"; die "could not rewrite .env"; }
  mv "$tmp" .env
}

# Points MIERU_TAG in .env at the commit, so compose and later manual runs use its image.
# A fresh server's .env, written from the store, has no MIERU_TAG line yet: it gets one
set_tag() { set_env "MIERU_TAG=$SHA"; }

wait_ready() {
  local svc=$1 port=$2
  local deadline=$((SECONDS + READY_SECONDS))
  # From inside the container: the image has Python, and nothing else can reach the port
  until compose exec -T "$svc" python -c \
    "import urllib.request; urllib.request.urlopen('http://127.0.0.1:$port/health/ready', timeout=2)" \
    >/dev/null 2>&1; do
    ((SECONDS < deadline)) || die "$svc is not ready after ${READY_SECONDS}s; see: docker compose -f compose.prod.yaml logs $svc"
    sleep 1
  done
}

wait_started() {
  local svc=$1
  local deadline=$((SECONDS + READY_SECONDS))
  # The log of the new container only: --force-recreate removed the old one. Read into
  # a string, because grep -q in a pipe can end it early, which pipefail counts as failure
  until [[ $(compose logs --no-log-prefix "$svc" 2>/dev/null) == *startup_complete* ]]; do
    ((SECONDS < deadline)) || die "$svc did not log startup_complete after ${READY_SECONDS}s; see: docker compose -f compose.prod.yaml logs $svc"
    sleep 1
  done
}

restart_background() {
  local svc=$1 image
  log "Restarting $svc"
  # No healthcheck, so --wait returns once the container runs, or fails if it exits
  compose up -d --no-deps --force-recreate --wait --wait-timeout 60 "$svc" \
    || die "$svc did not start"
  image=$(compose ps --format '{{.Image}}' "$svc")
  [[ $image == *":$SHA" ]] || die "$svc runs $image, not the tag $SHA"
  wait_started "$svc"
}

restart() {
  local svc=$1 port=$2 image
  log "Restarting $svc"
  # --force-recreate: a redeploy of the same commit restarts too.
  # --no-deps: never touch the databases. --wait: until Docker's healthcheck passes
  compose up -d --no-deps --force-recreate --wait --wait-timeout 60 "$svc" \
    || die "$svc did not become healthy"
  image=$(compose ps --format '{{.Image}}' "$svc")
  [[ $image == *":$SHA" ]] || die "$svc runs $image, not the tag $SHA"
  wait_ready "$svc" "$port"
}

# Under the forced command, stdin holds the store's /server folder as CI's action wrote it:
# server-env.sh writes .env and the token file from it, or refuses it and writes nothing.
# A person's deploy reads nothing from stdin and keeps the .env there is
write_env() {
  if ! forced; then
    printf 'deploy: a deploy by hand keeps .env\n'
    return
  fi
  log "Writing .env from the store"
  local stream=
  # Into a variable, never a file: a value is on disk only in .env and the token file
  IFS= read -r -d '' stream || true
  [[ -n $stream ]] || die "CI sent no server env; nothing was changed"
  printf '%s' "$stream" | "$APP_DIR/ops/server-env.sh" --dir "$APP_DIR" \
    || die "server-env.sh refused what CI sent; nothing was changed"
}

# None of these services runs the app image, so the tag doesn't matter to them; but Compose reads
# the whole file, and a fresh server's .env has no MIERU_TAG before set_tag
infra_compose() { MIERU_TAG=$SHA compose "$@"; }

# A database whose definition in compose.prod.yaml differs from its container's is left as it
# is: the warning says so, and section 11 says how to apply it
warn_drift() {
  local hashes svc want id have
  hashes=$(infra_compose config --hash "$(IFS=,; printf '%s' "${DATABASES[*]}")") \
    || die "compose config --hash failed"
  while read -r svc want; do
    id=$(infra_compose ps -q "$svc")
    [[ -n $id ]] || continue
    have=$(docker inspect --format '{{index .Config.Labels "com.docker.compose.config-hash"}}' "$id") \
      || continue
    if [[ $have != "$want" ]]; then
      printf "deploy: warning: %s's definition changed; apply it by hand (ops/README.md section 11)\n" "$svc" >&2
    fi
  done <<<"$hashes"
}

# Each backup unit unlike the installed one is installed, systemd reloads, and the timers among
# them are enabled and started. With every unit as installed, no sudo at all
install_units() {
  local path unit
  local -a installed=() timers=()
  for path in "$UNITS_DIR"/*; do
    [[ -f $path ]] || continue
    unit=${path##*/}
    if cmp -s "$path" "$SYSTEMD_DIR/$unit"; then
      continue
    fi
    sudo install -m 0644 "$path" "$SYSTEMD_DIR/$unit" || die "could not install $unit"
    installed+=("$unit")
    if [[ $unit == *.timer ]]; then
      timers+=("$unit")
    fi
  done
  if [[ ${#installed[@]} -eq 0 ]]; then
    return 0
  fi
  sudo systemctl daemon-reload || die "systemctl daemon-reload failed"
  if [[ ${#timers[@]} -gt 0 ]]; then
    sudo systemctl enable --now "${timers[@]}" || die "could not enable ${timers[*]}"
  fi
  printf 'deploy: backup units installed: %s\n' "${installed[*]}"
}

# Before the migrations, which need the databases. Only Compose's own comparison decides a
# recreate: a service whose definition hasn't changed keeps running
apply_infra() {
  log "Starting ${DATABASES[*]} if they are not running"
  infra_compose up -d --no-recreate --wait --wait-timeout "$INFRA_SECONDS" "${DATABASES[@]}" \
    || die "${DATABASES[*]} did not become healthy"
  warn_drift

  local svc
  set_env "MIERU_CLICKHOUSE_CONFIG=$(git rev-parse HEAD:ops/clickhouse)" \
    "MIERU_ALLOY_CONFIG=$(git rev-parse HEAD:ops/alloy)"
  for svc in "${INFRA_SERVICES[@]}"; do
    log "Bringing $svc to $SHA"
    infra_compose up -d --no-deps --wait --wait-timeout "$INFRA_SECONDS" "$svc" \
      || die "$svc did not become healthy; see: docker compose -f compose.prod.yaml logs $svc"
  done

  install_units
}

# Stage 2
apply() {
  [[ $(git rev-parse HEAD) == "$SHA" ]] || die "the checkout is not at $SHA"
  if has_web; then
    check_web
  fi
  # First: every step from here on reads .env
  write_env
  apply_infra
  migrate
  set_tag

  local entry svc
  for svc in "${BACKGROUND_SERVICES[@]}"; do
    restart_background "$svc"
  done
  for entry in "${APP_SERVICES[@]}"; do
    svc=${entry%%:*}
    restart "$svc" "${entry##*:}"
    if [[ $svc == ingest-1 ]]; then
      log "Waiting ${SETTLE_SECONDS}s for Caddy to route to ingest-1 again"
      sleep "$SETTLE_SECONDS"
    fi
  done

  if has_web; then
    install_web
  fi

  log "Reloading Caddy's config"
  # A no-op when the Caddyfile hasn't changed
  compose exec -T caddy caddy reload --config /etc/caddy/Caddyfile

  prune_images

  log "Deployed $SHA"
}

main() {
  parse_sha "$@"
  cd "$APP_DIR"
  if [[ ${MIERU_DEPLOY_STAGE-} == apply ]]; then
    apply
  else
    sync_checkout
  fi
}

main "$@"
