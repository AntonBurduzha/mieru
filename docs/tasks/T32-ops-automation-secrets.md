---
id: T32
title: Ops automation and secrets
status: build
features: []
depends: [T29]
branch: t32-ops-automation-secrets
---

# T32 Ops automation and secrets

## Goal
Every secret Mieru runs on lives in Infisical, and nobody types or pastes one any more. CI reaches the store by OIDC and keeps no GitHub secret; each deploy writes the server's `.env` from it and brings every service, not only the apps, to the commit, so a fresh server comes up from one Deploy run; the Grafana Terraform is planned on its PRs and applied after the merge behind an approval.

## Context pack
- **Docs:**
  - `ops/README.md` sections 5, 6, 8, 9, 11, 16 ("The `.env` lines"), 17 (the drill's first block), 18 ("Alloy on the server", then "Grafana as code" to "Plan and apply"): every typed secret and manual deploy step this task replaces.
  - `docs/architecture/deployment.md`: the Containers table, the server-layout and secrets bullets, "Deploy pipeline".
  - `docs/architecture/decisions/deployment.md` rows 33, 34, 35, 80: what CI may send the server, and how Grafana is applied.
  - `docs/conventions.md` 7.5 "Secrets", section 4 (comments), 6.8; `docs/reference/layout.md`, the `ops/` and `.github/` lines.
- **Code to follow:** `ops/deploy.sh` (the two stages, `log`/`die`, `set_tag`'s rewrite of `.env` through a temp file and one `mv`); `ops/backup/backup.test.sh` (a bash test that plants dummy secrets and greps every output for them, bash 3.2); `apps/web/deploy/install.test.sh`; `ops/grafana/tf.sh` (variables passed by name); `.github/workflows/deploy.yml` (inputs only through `env:`, pinned actions, the pinned host key).
- **Rules for this task:**
  - A secret value never appears in an argv, a log line, a script's output, or any file but the server's `.env` and `secrets/grafana-cloud-token`. Scripts print names, never values; each test greps every output for its dummy secrets.
  - Values reach scripts as environment variables or on stdin. Workflow inputs and `vars` reach `run:` only through `env:`.
  - Every action is pinned to a full commit SHA with its version as a comment. Workflows start with `permissions: {}`, and each job asks only for what it needs (`id-token: write` for OIDC, `contents: read` with a checkout).
  - Infisical is `https://eu.infisical.com`, environment `prod`. Project and identity ids are GitHub repository variables: not secrets, and not in the repo.
  - `deploy.sh`: a stage 1 failure still changes nothing. Stage 2 writes `.env` before the infra step and the migrations, and only under the forced command (CI's key) does it read stdin. It never recreates `postgres` or `redis`.
  - `ops/server.env.example` is the one list of the server's names. `ops/server-env.sh --names` derives the store's names from it, and every other script asks it.
  - `server-env.sh`, `secrets.sh` and their tests run on macOS's bash 3.2 and Ubuntu's bash. `deploy.test.sh` runs on Linux only (`flock`, GNU `timeout`): in CI, or in criterion 3's container.
  - Comments only where a line needs one, no links from code to docs (conventions section 4).
  - `.claude/hooks/protect.sh` blocks Bash commands that mention `.env` or a glob that could match it, and jq's `.[]`: such checks live inside the test scripts.

## Scope
- **In:**
  - The store: project `mieru-prod` with folders `/server` (the server's names and `GRAFANA_CLOUD_TOKEN`), `/deploy` (`DEPLOY_SSH_KEY`), `/restore` (the drill's read-only R2 token, the rest by reference to `/server`), and project `mieru-grafana` (Terraform's names). Three OIDC identities, each a viewer of one project: deploy (`environment:production`), Grafana plan (`pull_request`), Grafana apply (`environment:grafana`).
  - `ops/server-env.sh`, `ops/secrets.sh`; CI deploys from the store; deploy.sh's infra step and first start; `.github/workflows/grafana.yml`; Terraform's backend and variables with no local files.
  - The runbook: a "Secrets" section replaces the typed lines of sections 5, 16, 17 and 18; sections 6, 8, 9 and 11 shrink to what stays manual.
- **Out:**
  - The server, its firewall and DNS as code (Hetzner and Cloudflare in Terraform): added to the roadmap's "After the MVP".
  - New values for the current passwords: they move as they are (Postgres keeps its first one). The Resend key: T27 adds it to `/server`.
  - The rehearsal keeps its committed dummy values (`ops/rehearsal.env`).
- **Files allowed to change:**
  - New: `ops/server-env.sh`, `ops/server-env.test.sh`, `ops/secrets.sh`, `ops/secrets.test.sh`, `ops/deploy.test.sh`, `.github/workflows/grafana.yml`
  - `ops/deploy.sh`, `ops/server.env.example`, `compose.prod.yaml`, `.github/workflows/deploy.yml`, `.github/workflows/ci.yml`, `.gitignore`
  - `ops/grafana/versions.tf`, `ops/grafana/variables.tf`; deleted: `ops/grafana/backend.hcl.example`, `ops/grafana/terraform.tfvars.example`
  - `ops/README.md`, `docs/architecture/deployment.md`, `docs/architecture/decisions.md`, `docs/architecture/decisions/deployment.md`, `docs/conventions.md`, `docs/reference/layout.md`, `CLAUDE.md` (Commands)
  - The spec, `docs/roadmap.md`, `docs/features.json`

## Interfaces
- `ops/server-env.sh --names`: the `/server` names, one per line: those of `ops/server.env.example` except the ones deploy.sh sets (`MIERU_TAG`, `MIERU_ALLOY_CONFIG`, `MIERU_CLICKHOUSE_CONFIG`), plus `GRAFANA_CLOUD_TOKEN`.
- `ops/server-env.sh [--dir <dir>]` (default `/srv/mieru`) reads `NAME=value` or `NAME='value'` lines on stdin (the last may lack its newline). It writes `<dir>/.env` (mode 600, one `mv`): the `--names` set but the token, plus deploy.sh's lines kept from the current `.env`. It writes the token into `<dir>/secrets/grafana-cloud-token` in place (mode 600, no newline, same inode, so the bind-mounted file updates). Values match `[A-Za-z0-9._:/@+=,-]+`, the token `[A-Za-z0-9+/=_-]+`. Last line: `server-env: .env written: <n> names; changed: <names|none>`. A missing, unknown, repeated, empty or unsafe name, or a `POSTGRES_PASSWORD` or `BACKUP_PASSPHRASE` unlike the current `.env`'s, exits 2 with `server-env: <NAME> ...` and writes nothing.
- `ops/secrets.sh` (needs `infisical` logged in and `gh`; `MIERU_HOST` for the last two):
  - `<server|deploy|restore|grafana> [-- <cmd>...]`: `<cmd>`, or an interactive `bash`, under `infisical run` with that folder's secrets in its environment.
  - `check`: `secrets: <folder> complete` or `secrets: <folder> missing <names>` per folder; exit 1 when one misses.
  - `generate`: `openssl rand -hex 32` into each unset one of `POSTGRES_PASSWORD`, `CLICKHOUSE_PASSWORD`, `CLICKHOUSE_READER_PASSWORD`, `BACKUP_PASSPHRASE`; never overwrites.
  - `import-server`: the server's current values of the `--names` set and its token, over `ssh deploy@$MIERU_HOST`, piped into an empty `/server`; refuses a non-empty one.
  - `deploy-key`: a new ed25519 key into `/deploy` from a temp dir removed on exit; its `restrict,command="/srv/mieru/ops/deploy.sh"` line replaces the server's `mieru-ci-deploy` line; `DEPLOY_SSH_KEY` deleted from GitHub's `production` environment.
- GitHub repository variables: `INFISICAL_PROD_PROJECT_ID`, `INFISICAL_GRAFANA_PROJECT_ID`, `INFISICAL_DEPLOY_IDENTITY_ID`, `INFISICAL_GRAFANA_PLAN_IDENTITY_ID`, `INFISICAL_GRAFANA_APPLY_IDENTITY_ID`. Environment `grafana`: the developer as required reviewer, `main` only.
- `mieru-grafana` names: `GRAFANA_URL`, `GRAFANA_AUTH`, `GRAFANA_SM_URL`, `GRAFANA_SM_ACCESS_TOKEN`, `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY`, `AWS_ENDPOINT_URL_S3`, `TF_VAR_domain`, `TF_VAR_alert_email`, `TF_VAR_stack_name`. `/restore`: `R2_ENDPOINT`, `R2_BUCKET`, `R2_ACCESS_KEY_ID`, `R2_SECRET_ACCESS_KEY`, `BACKUP_PASSPHRASE`.
- `compose.prod.yaml`: label `mieru.config: ${MIERU_CLICKHOUSE_CONFIG:-}` on `clickhouse` and `${MIERU_ALLOY_CONFIG:-}` on `alloy`. deploy.sh sets both in `.env` to `git rev-parse HEAD:ops/clickhouse` and `HEAD:ops/alloy`, so Compose recreates a service whose files changed.
- `deploy.sh`: `MIERU_APP_DIR` (default `/srv/mieru`), for the test. Stage 1 pulls with `docker pull "$APP_IMAGE:$SHA"`, needing no `.env`. Stage 2, in order: forced, stdin into `server-env.sh` (empty: `deploy: CI sent no server env; nothing was changed`), or by hand `deploy: a deploy by hand keeps .env`; `apply_infra`: `up -d --no-recreate --wait postgres redis`, `deploy: warning: <svc>'s definition changed; apply it by hand (ops/README.md section 11)` when its config hash differs from its container's, the two config lines, `up -d --no-deps --wait` for `clickhouse`, `alloy`, `caddy`, then each `ops/backup/systemd/` unit unlike `/etc/systemd/system/`'s installed with `sudo`, `daemon-reload`, the timers enabled (`deploy: backup units installed: <names>`); then the migrations and restarts as before.

## Acceptance criteria
1. `server-env.sh` writes `.env` and the token file from a full stream as the Interfaces say, keeps deploy.sh's lines, refuses each bad stream without touching either file, and no dummy value reaches its output. (auto: `ops/server-env.test.sh`)
2. `secrets.sh` maps each folder to its project and path, reports missing names, generates only unset passwords, imports into an empty `/server` only, rotates the CI key, and never puts a value in an argv or its output. (auto: `ops/secrets.test.sh`)
3. Under the forced command, stage 2 writes `.env` from stdin before any migration; an empty or refused stream stops the deploy before any migration or restart; a deploy by hand keeps `.env`; stage 1 works with no `.env`. (auto: `docker run --rm -v "$PWD:/repo:ro" -w /repo buildpack-deps:noble-scm ops/deploy.test.sh`)
4. Before the migrations, a deploy starts missing `postgres` and `redis` and never recreates them, warns on their drift, sets the config lines, brings `clickhouse`, `alloy` and `caddy` up, installs changed backup units only, and takes an empty stack to a running one. (auto: the command of 3)
5. Compose sees a change of `ops/alloy/` or `ops/clickhouse/` as a change of the service. (auto: `for s in alloy:ALLOY clickhouse:CLICKHOUSE; do a=$(env MIERU_${s#*:}_CONFIG=a docker compose -f compose.prod.yaml --env-file ops/rehearsal.env config --hash ${s%%:*}); b=$(env MIERU_${s#*:}_CONFIG=b docker compose -f compose.prod.yaml --env-file ops/rehearsal.env config --hash ${s%%:*}); [ "$a" != "$b" ] || exit 1; done`)
6. The scripts pass shellcheck, the workflows actionlint, the Terraform `tf.sh check`, and no workflow passes or reads a deploy secret. (auto: `docker run --rm -v "$PWD:/mnt:ro" -w /mnt koalaman/shellcheck:v0.11.0 ops/deploy.sh ops/deploy.test.sh ops/server-env.sh ops/server-env.test.sh ops/secrets.sh ops/secrets.test.sh && docker run --rm -v "$PWD:/repo:ro" -w /repo rhysd/actionlint:1.7.12 -color && ops/grafana/tf.sh check && ! grep -n 'secrets\.' .github/workflows/deploy.yml .github/workflows/grafana.yml && ! grep -n DEPLOY_SSH_KEY .github/workflows/ci.yml`)
7. Before the push, the developer sets up the store as `ops/README.md` "Secrets" says. (human: `ops/secrets.sh check` prints `complete` for all four folders; `ops/secrets.sh grafana -- ops/grafana/tf.sh plan` plans with no typed secret)
8. The T32 PR's Grafana plan runs from the store. (human: the PR's `Grafana / plan` job passes, and its summary has the `Plan:` or `No changes` line)
9. The merge deploys from the store and applies the Grafana change after approval. (human: the merge's Deploy run passes both Infisical steps, its log shows `server-env: .env written` and `alloy` recreated, its outside check passes; the `production` environment has no secret; `Grafana / apply` waits for approval, then applies, and Dashboards -> Mieru -> Pipeline shows the server's last hour)

## Slices
1. **The store and its tools:** `server-env.sh`, `secrets.sh` (folders, `check`, `generate`, `import-server`) and their tests, `server.env.example`, the README's "Secrets" section with sections 5, 16 and 17 rewritten, conventions 7.5, `layout.md`, `CLAUDE.md`. Criteria 1, 2. About 450 lines.
2. **CI deploys from the store:** deploy.sh's `MIERU_APP_DIR`, `docker pull` and stage-2 env; `deploy.test.sh` (fake `docker` and `sudo`, a bare origin, a temp checkout); `deploy.yml`; `ci.yml` (the `deploy` job's permissions, an `ops` job running the three tests); `secrets.sh deploy-key`; README sections 8 and 9 and "Once, before T32's merge"; `deployment.md`'s secrets bullets; decisions 83 (the store) and 84 (CI sends the server's env on the deploy's stdin, amending 34). Criterion 3. About 420 lines.
3. **A deploy brings the whole stack to its commit:** `apply_infra`, the Compose labels, the units, the first start; the test's cases; README sections 6 and 11; the Containers table; decision 85. Criteria 4, 5. About 350 lines.
4. **Grafana Terraform in CI:** `grafana.yml` (plan on PRs, apply on `main` in `grafana`, one concurrency group), `versions.tf`, `variables.tf`, the examples deleted, `.gitignore`, the `monitoring` job's comment, README section 18, decision 86. Criteria 6-9. About 250 lines.

## Tests to write
- **Slice 1:** `ops/server-env.test.sh`: `--names`; a full stream gives `.env` (600) and the token (600, same inode, no newline) with deploy.sh's lines kept; quoted values; `changed:`; each refusal leaves both files byte-identical, including a changed `POSTGRES_PASSWORD` or `BACKUP_PASSPHRASE`; no dummy value in any output. `ops/secrets.test.sh`: fake `infisical`, `gh` and `ssh` on `PATH` that record argv and stdin: each folder's project and path; `check`'s lines and exit code; `generate` skips set names; `import-server` pipes, and refuses a non-empty `/server`; no value in an argv or output.
- **Slice 2:** `ops/deploy.test.sh`: forced with a stream, `.env` is written before the fake's first `run`; empty stdin dies with no `run` or `up` and `.env` unchanged; by hand, `.env` untouched; no `.env` at stage 1, the pull still works. `secrets.test.sh`: `deploy-key` sets `/deploy` from a file, sends the line, deletes the GitHub secret, leaves no temp dir.
- **Slice 3:** `deploy.test.sh`: `--no-recreate` for `postgres` and `redis`, never a recreate; the warning on a differing hash; the config lines set to the tree hashes before `clickhouse`'s `up`; a changed unit installed and reloaded, an unchanged one not; an empty stack gets the whole sequence.
- **Slice 4:** nothing beyond criterion 6: a workflow, whose runs are criteria 8 and 9.

## Proof of done
- `scripts/diff-check.sh --spec docs/tasks/T32-ops-automation-secrets.md` lists no file outside the allowed list. No app changes, so `scripts/check.sh` has nothing to run; the auto criteria are the checks.

## Notes
- **Versions:** Infisical CLI 0.46.3 (`brew install infisical/get-cli/infisical`; the newer form `infisical secrets-manager secrets ...` exists, check `infisical --help`); `Infisical/secrets-action@d2e351f16c6ca20d17c85e6c992e04bdeb64e87d # v1.0.18`; Compose v5.7.0 locally (`config --hash <svc>`); Terraform 1.17.3 in `tf.sh`.
- **The action:** `method: oidc`, `identity-id`, `project-id`, `env-slug: prod`, `secret-path`, `domain`. `export-type: env` masks every value; `file` writes `KEY='value'` lines joined by `\n`, with no trailing newline, at `$GITHUB_WORKSPACE<file-output-path>`. The deploy job has no checkout: `/server.env`, removed in the SSH step's trap.
- **OIDC:** subjects `repo:AntonBurduzha/mieru:environment:production`, `...:environment:grafana`, `...:pull_request` (fork PRs get no OIDC token). Infisical reads `*` as `**`, so no wildcards. Audience as Infisical's GitHub guide sets it. Free tier: 5 identities (the developer and 3 machines); folder-level roles may be paid, hence one project per trust boundary, so a PR's plan never reads the server's secrets.
- **The CLI:** `secrets set --file` reads with `os.ReadFile`, so `/dev/stdin` takes a pipe; it parses by extension (none: dotenv) and refuses empty values. A multi-line key needs a `.yaml` file (`deploy-key`'s temp dir). `INFISICAL_PROJECT_ID` stands for `--projectId`. `secrets.sh` reads the ids with `gh variable get`.
- **Terraform:** the S3 backend reads `AWS_ENDPOINT_URL_S3` when `endpoints.s3` is unset; `bucket = "mieru-tfstate"` moves into `versions.tf`. The Mac's `.terraform/` then needs `ops/grafana/tf.sh init -reconfigure` once, and its local `backend.hcl` and `terraform.tfvars` go (a `terraform.tfvars` beats `TF_VAR_*`). `alert_email` becomes sensitive: the plan's log is public on this public repo. The apply job runs `plan -out=tfplan`, then `apply tfplan`, in one job: an artifact would be public. `ops/grafana/tfplan` is gitignored. One concurrency group, since R2 keeps no lock.
- **deploy.sh:** stage 1's `MIERU_TAG=$SHA docker compose ... pull api` interpolates the whole file and fails with no `.env`, hence `docker pull`. The server's stage 1 is pre-T32 and ignores stdin; the bytes wait in the pipe for T32's stage 2 (`exec` keeps fd 0). `ops/drills/deploy-under-traffic.sh` runs deploy.sh with the developer's key and `</dev/null`: not forced, `.env` kept.
- **The merge:** its deploy recreates `clickhouse` (seconds; the writer holds the events) and `alloy` (their labels are new). That applies T29's Alloy config if the server's predates it, and the apply job applies T29's rule group and dashboard: T29's criterion 10 and its open question close with criterion 9. `deploy-key` runs before the push, so `main`'s old `deploy.yml` can't deploy until the merge.
- **The lab** (the developer's ask): short, happy cases only, like T29's: the Infisical setup and import, `ops/secrets.sh check`, a Grafana plan from the Mac, the three tests, the rehearsal's alloy recreate on a label change, then the PR's plan and the merge. QA can't log in to Infisical: it proves the rest with the fakes and the rehearsal.

**Build progress**

## Review
