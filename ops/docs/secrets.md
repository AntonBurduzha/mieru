# Secrets

Every secret lives in Infisical's EU cloud (`https://eu.infisical.com`), environment `prod`. Nobody types a secret on the server or into a shell, and none is stored in GitHub:

- **CI** reads the store by OIDC: GitHub vouches for the job, and Infisical gives it read access to one project.
- **The server** gets its `.env` from CI on every deploy (`ops/server-env.sh` writes it).
- **On the Mac**, `ops/secrets.sh` runs a command with one folder's values in its environment, and fills and checks the store.

The scripts print names, never values. A value travels on a pipe or in a process's environment, never on a command line, in a log or in a file on the Mac.

## What the store holds

| Project | Folder | Names | Read by |
|---|---|---|---|
| `mieru-prod` | `/server` | Every name of [server.env.example](../server.env.example) except the three `deploy.sh` sets (`MIERU_TAG`, `MIERU_CLICKHOUSE_CONFIG`, `MIERU_ALLOY_CONFIG`), plus `GRAFANA_CLOUD_TOKEN`. `ops/server-env.sh --names` prints them. `RESEND_API_KEY` comes from Resend ([email.md](email.md)) | The server's `.env`, on every deploy |
| `mieru-prod` | `/deploy` | `DEPLOY_SSH_KEY` | CI's deploy |
| `mieru-prod` | `/restore` | `R2_ACCESS_KEY_ID`, `R2_SECRET_ACCESS_KEY` (the read-only token); `R2_ENDPOINT`, `R2_BUCKET`, `BACKUP_PASSPHRASE` as references to `/server`'s | The restore drill on the Mac |
| `mieru-grafana` | `/` | `GRAFANA_URL`, `GRAFANA_AUTH`, `GRAFANA_SM_URL`, `GRAFANA_SM_ACCESS_TOKEN`, `GRAFANA_CLOUD_ACCESS_POLICY_TOKEN`, `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY`, `AWS_ENDPOINT_URL_S3`, `TF_VAR_domain`, `TF_VAR_alert_email`, `TF_VAR_stack_name` | Terraform ([monitoring.md](monitoring.md#grafana-as-code)) |

Terraform's names are in a project of their own because a role on Infisical's free tier covers a whole project: a pull request's plan, which reads Terraform's names, can't read the server's.

Check that every folder is complete:

```bash
ops/secrets.sh check
# secrets: server complete
# secrets: deploy complete
# secrets: restore complete
# secrets: grafana complete
```

A folder that misses a name (an empty value counts as missing) prints `secrets: <folder> missing <names>` and exits 1.

## Everyday tasks

**Change a value.** In Infisical. The server gets it at the next deploy; to apply it now, run the Deploy workflow with `main`'s sha ([deploy.md](deploy.md#deploy-a-commit-by-hand)). Never change `POSTGRES_PASSWORD` or `BACKUP_PASSPHRASE`: Postgres keeps the password it was first started with, and old backups need the old passphrase, so `server-env.sh` refuses a new one and the deploy stops.

**Run a command with a folder's secrets**, on the Mac:

```bash
ops/secrets.sh grafana -- ops/grafana/tf.sh plan    # one command
ops/secrets.sh restore                              # a bash with the folder's values; exit drops them
```

The folders are `server`, `deploy`, `restore` and `grafana`.

## The CI deploy key

CI connects to the server as `deploy` with its own SSH key. The server's `authorized_keys` line for it forces `ops/deploy.sh` whatever CI asks for (`command=`), and turns off forwarding and terminals (`restrict`). So a stolen key can redeploy a commit that is already on `main`, and nothing else. Its private half lives only in `/deploy`.

To create or rotate it, at any time no deploy runs, on the Mac:

```bash
MIERU_HOST=<ip> ops/secrets.sh deploy-key
# secrets: /deploy holds a new DEPLOY_SSH_KEY
# secrets: the server's mieru-ci-deploy line now holds the new key
```

It makes a new key, stores it in `/deploy`, then replaces the server's line ending in `mieru-ci-deploy` (or adds one), keeping every other line. The old key stops working at once. If it fails halfway, run it again. Your own key stays on its own line, unrestricted.

## Set up the store

Once. On the Mac, with `infisical` and `gh` logged in ([tools](../README.md#tools-on-the-mac)):

1. In Infisical, create the project `mieru-prod` and, in its `prod` environment, the folders `server`, `deploy` and `restore`. Then the project `mieru-grafana`. Each project's settings show its id.
2. The two ids as repository variables (an id opens nothing without a login):

   ```bash
   gh variable set INFISICAL_PROD_PROJECT_ID --body <mieru-prod's id>
   gh variable set INFISICAL_GRAFANA_PROJECT_ID --body <mieru-grafana's id>
   ```

3. Three machine identities, one per kind of CI job. For each: Organization, Access Control, Machine Identities, Create identity (organization role: no access); then Authentication, Add Auth Method, OIDC Auth, with `https://token.actions.githubusercontent.com` as both the OIDC Discovery URL and the Issuer, the subject below, and the audience `https://github.com/AntonBurduzha`; then in its project, Access Control, Machine Identities, Add, role Viewer.

   | Identity | Subject | Project | Its id, as the repository variable |
   |---|---|---|---|
   | `github-deploy` | `repo:AntonBurduzha@11467361/mieru@1422418307:environment:production` | `mieru-prod` | `INFISICAL_DEPLOY_IDENTITY_ID` |
   | `github-grafana-plan` | `repo:AntonBurduzha@11467361/mieru@1422418307:pull_request` | `mieru-grafana` | `INFISICAL_GRAFANA_PLAN_IDENTITY_ID` |
   | `github-grafana-apply` | `repo:AntonBurduzha@11467361/mieru@1422418307:environment:grafana` | `mieru-grafana` | `INFISICAL_GRAFANA_APPLY_IDENTITY_ID` |

   ```bash
   gh variable set INFISICAL_DEPLOY_IDENTITY_ID --body <github-deploy's id>
   gh variable set INFISICAL_GRAFANA_PLAN_IDENTITY_ID --body <github-grafana-plan's id>
   gh variable set INFISICAL_GRAFANA_APPLY_IDENTITY_ID --body <github-grafana-apply's id>
   ```

   Type each subject exactly, with no `*`: Infisical reads `*` as `**`, which would match other repositories too. The repository uses GitHub's immutable subjects, with numeric ids; `gh api repos/AntonBurduzha/mieru/actions/oidc/customization/sub` prints the prefix. A pull request from a fork gets no OIDC token, so it reads nothing.
4. Fill `/server`. For a new server, `ops/secrets.sh generate`, then paste the rest ([new-server.md, step 6](new-server.md#6-fill-the-stores-server-folder)). To copy a running server's `.env` into an empty `/server` instead:

   ```bash
   MIERU_HOST=<ip> ops/secrets.sh import-server    # secrets: imported <n> names from the server into /server
   ```

5. Fill `/restore` by hand: the read-only R2 token's two keys ([backups.md](backups.md#set-up-the-r2-bucket)), and `R2_ENDPOINT`, `R2_BUCKET` and `BACKUP_PASSPHRASE` as references (`${prod.server.R2_ENDPOINT}` and so on), so they follow `/server`. Fill `mieru-grafana` as [monitoring.md](monitoring.md#set-up-once) lists. `/deploy` is filled by `deploy-key` (above), never by hand.
6. `ops/secrets.sh check` prints four `complete` lines.

## How `.env` is written

`ops/server-env.sh` runs on the server and reads `NAME='value'` lines on stdin. It writes `/srv/mieru/.env` (mode 600) in one move, and the Grafana token into `secrets/grafana-cloud-token` in place, so Alloy rereads it with no restart. It keeps the three lines `deploy.sh` sets and drops any other line not in the store. It prints names only:

```text
server-env: .env written: 13 names; changed: <names|none>
```

It refuses, exiting 2 with `server-env: <NAME> ...` and writing nothing: a missing, unknown, repeated or empty name; a value with a character outside `A-Z a-z 0-9 . _ : / @ + = , -` (systemd, Compose and bash all read `.env`, and treat quotes, `$` and spaces differently); a new `POSTGRES_PASSWORD` or `BACKUP_PASSPHRASE`.
