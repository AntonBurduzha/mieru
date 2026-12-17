#!/usr/bin/env bash
# Runs the pinned Terraform over ops/grafana/ in its Docker image, so the Mac and CI run
# the same version and nothing is installed (ops/README.md "Monitoring").
#
#   ops/grafana/tf.sh check                               # fmt -check, then init -backend=false && validate; what CI runs
#   ops/grafana/tf.sh init -backend-config=backend.hcl    # once, and after a provider or backend change
#   ops/grafana/tf.sh plan                                # any other Terraform command, as it is
#
# Only the environment's GRAFANA_*, AWS_* and TF_VAR_* variables reach the container, by
# name: their values never appear in a command line. The provider reads GRAFANA_URL,
# GRAFANA_AUTH, GRAFANA_SM_URL and GRAFANA_SM_ACCESS_TOKEN; the R2 backend reads
# AWS_ACCESS_KEY_ID and AWS_SECRET_ACCESS_KEY. Paths in arguments are relative to
# ops/grafana/, wherever the script runs from.
set -euo pipefail

readonly IMAGE=hashicorp/terraform:1.17.3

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
  docker_args+=(-v "$dir:/work" -w /work "$IMAGE")

  if [[ "${1:-}" == check ]]; then
    docker run "${docker_args[@]}" fmt -check -recursive -diff
    # -lockfile=readonly: a provider the committed lock file doesn't cover fails here
    docker run "${docker_args[@]}" init -backend=false -input=false -lockfile=readonly
    docker run "${docker_args[@]}" validate
  else
    exec docker run "${docker_args[@]}" "$@"
  fi
}

main "$@"
