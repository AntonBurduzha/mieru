#!/usr/bin/env bash
# Only GRAFANA_*, AWS_* and TF_VAR_* reach the container, by name: their values never appear
# in a command line. Paths in arguments are relative to ops/grafana/, wherever it runs from
set -euo pipefail

readonly IMAGE=hashicorp/terraform:1.17.3
DATA_DIR=""

main() {
  local dir name
  local -a docker_args=(--rm -i)
  dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

  # A terminal on both ends: a prompt (apply's "yes") and colours work as they would natively
  if [[ -t 0 && -t 1 ]]; then docker_args+=(-t); fi
  for name in $(compgen -e); do
    case "$name" in
      GRAFANA_* | AWS_* | TF_VAR_*) docker_args+=(-e "$name") ;;
    esac
  done
  # The host user owns .terraform/ and the lock file, and HOME is writable for that user
  docker_args+=(--user "$(id -u):$(id -g)" -e HOME=/tmp -e CHECKPOINT_DISABLE=1)
  docker_args+=(-v "$dir:/work" -w /work)

  if [[ "${1:-}" == check ]]; then
    # A data dir of its own: a backend cached in ops/grafana/.terraform/ would need R2's keys
    DATA_DIR="$(mktemp -d)"
    trap 'rm -rf "$DATA_DIR"' EXIT
    docker_args+=(-v "$DATA_DIR:/tfdata" -e TF_DATA_DIR=/tfdata)
    docker run "${docker_args[@]}" "$IMAGE" fmt -check -recursive -diff
    # -lockfile=readonly: a provider the committed lock file doesn't cover fails here
    docker run "${docker_args[@]}" "$IMAGE" init -backend=false -input=false -lockfile=readonly
    docker run "${docker_args[@]}" "$IMAGE" validate
  else
    exec docker run "${docker_args[@]}" "$IMAGE" "$@"
  fi
}

main "$@"
