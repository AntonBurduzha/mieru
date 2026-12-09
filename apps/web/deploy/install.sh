#!/bin/sh
# Installs the web app's files from this image into the folder Caddy serves
# (frontend.md section 3). ops/deploy.sh runs it as a one-off container:
#
#   docker run --rm --network none --read-only --user <deploy's uid:gid> \
#     -v /opt/mieru/web:/target ghcr.io/antonburduzha/mieru-web:<sha> <sha>
#
# /target/assets/        hashed files of every release, shared, never overwritten
# /target/releases/<id>/ index.html and the other unhashed files of one release
# /target/current        a relative link to releases/<id>, switched in one rename
#
# A tab opened before a deploy keeps loading its old lazy chunks, because assets are
# only ever added. Files over 30 days old are pruned, except the ones this release ships
# (each install refreshes their mtime) and the release current names.
# POSIX sh: the image is busybox, with no bash.
set -eu

readonly SRC=/web
readonly DST=/target
readonly MAX_AGE_DAYS=30

die() { printf 'install-web: %s\n' "$*" >&2; exit 1; }
usage() { printf 'usage: install-web <release id: letters, digits, ".", "_", "-", at most 64>\n' >&2; exit 2; }

# The id becomes a folder name and a link target: no "/", no leading "." or "-"
check_id() {
  [ $# -eq 1 ] || usage
  case $1 in
    '' | [!A-Za-z0-9]* | *[!A-Za-z0-9._-]*) usage ;;
  esac
  [ "${#1}" -le 64 ] || usage
}

new=0
kept=0
pruned=0

# Each file is copied under a temporary name, then renamed into place, so Caddy never
# serves half a file. A name that is already there keeps its bytes: only its mtime moves
install_assets() {
  mkdir -p "$DST/assets"
  for f in "$SRC"/assets/*; do
    [ -e "$f" ] || continue
    [ -f "$f" ] || die "$f is not a file: assets/ must be flat"
    name=${f##*/}
    target=$DST/assets/$name
    if [ -e "$target" ]; then
      touch -c "$target"
      kept=$((kept + 1))
    else
      tmp=$DST/assets/.$name.tmp
      cp "$f" "$tmp"
      # -n: never replace a file, even one that appeared since the check
      mv -n "$tmp" "$target"
      rm -f "$tmp"
      new=$((new + 1))
    fi
  done
}

# Everything outside assets/ goes into the release's own folder, built under a temporary
# name and renamed whole. A release that exists is complete: it is only touched
install_release() {
  id=$1
  release=$DST/releases/$id
  mkdir -p "$DST/releases"
  if [ -d "$release" ]; then
    touch -c "$release"
    return
  fi
  tmp=$DST/releases/.$id.tmp
  rm -rf "$tmp"
  mkdir "$tmp"
  for f in "$SRC"/*; do
    [ "${f##*/}" = assets ] && continue
    cp -R "$f" "$tmp/"
  done
  [ -f "$tmp/index.html" ] || { rm -rf "$tmp"; die "$SRC has no index.html"; }
  mv -T "$tmp" "$release"
}

# rename(2) replaces the old link in one step, so a request sees either release, never
# none. -T renames the link itself instead of moving into the folder it points to.
# Relative, so it resolves inside Caddy's mount (/srv/web) as well as here
switch_current() {
  id=$1
  [ "$(readlink "$DST/current" 2>/dev/null || true)" = "releases/$id" ] && return
  rm -f "$DST/.current.tmp"
  ln -s "releases/$id" "$DST/.current.tmp"
  mv -T "$DST/.current.tmp" "$DST/current"
}

# -mtime +30: modified over 30 whole days ago. The names come from the build and from
# check_id, so one per line is safe; -print counts what -exec removes
prune() {
  id=$1
  a=$(find "$DST/assets" -mindepth 1 -maxdepth 1 -mtime +"$MAX_AGE_DAYS" -print -exec rm -rf {} + | wc -l)
  r=$(find "$DST/releases" -mindepth 1 -maxdepth 1 -mtime +"$MAX_AGE_DAYS" ! -name "$id" -print -exec rm -rf {} + | wc -l)
  pruned=$((a + r))
}

main() {
  check_id "$@"
  if [ ! -d "$DST" ] || [ ! -w "$DST" ]; then
    die "$DST is not a writable folder: mount one with -v <dir>:$DST"
  fi
  install_assets
  install_release "$1"
  switch_current "$1"
  prune "$1"
  printf 'web: %s is current; %d new assets, %d kept, %d pruned\n' "$1" "$new" "$kept" "$pruned"
}

main "$@"
