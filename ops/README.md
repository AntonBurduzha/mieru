# Operating Mieru

How to stand up, deploy and look after the production stack. Each guide below is a set of steps you follow in order, with the command and the output to expect. Why the system is built this way is in [docs/architecture/deployment.md](../docs/architecture/deployment.md).

## What runs where

| Where | What |
|---|---|
| One Hetzner server | The whole stack in Docker Compose (`compose.prod.yaml`): Caddy, `ingest-1`, `ingest-2`, `api`, `writer`, `worker`, Postgres, Redis, ClickHouse, Alloy. The repository is checked out at `/srv/mieru`, its secrets are in `/srv/mieru/.env`. The dashboard's files are in `/opt/mieru/web` |
| Cloudflare | DNS for `<domain>` and `in.<domain>` (DNS only, not proxied); the R2 buckets `mieru-backups` (backups) and `mieru-tfstate` (Terraform's state) |
| GitHub | CI, the images in GHCR (`mieru-app`, `mieru-web`), the Deploy and Grafana workflows |
| Infisical (EU cloud) | Every secret. CI reads it by OIDC, the Mac with the `infisical` CLI. Nobody types a secret on the server |
| Grafana Cloud | Metrics, logs and traces from Alloy, the uptime checks, the alerts (by email), the dashboards, the web app's real-user monitoring |
| Resend | The sign-up emails, which the `worker` sends from `hello@<domain>` |

A merge to `main` builds the images and deploys them: nothing is done on the server by hand in normal work.

## Which guide

| You want to | Read |
|---|---|
| Set up a server from nothing, or understand how the pieces fit | [new-server.md](docs/new-server.md) |
| Deploy a commit, roll back, apply a change the deploy doesn't, run the deploy drill | [deploy.md](docs/deploy.md) |
| Check the backups, run the restore drill, recover onto a new server | [backups.md](docs/backups.md) |
| Set up or change monitoring, alerts and dashboards; test the alert path | [monitoring.md](docs/monitoring.md) |
| Add or change a secret, rotate the CI key, run a command with secrets on the Mac | [secrets.md](docs/secrets.md) |
| Create a site by hand, install the script, check that events arrive, refresh the spam list | [sites.md](docs/sites.md) |
| Set up the email domain and its key, check that sign-up emails arrive, see a stuck email | [email.md](docs/email.md) |
| Check the live edge from outside: headers, CSP, redirects, open ports, Caddy's log | [new-server.md](docs/new-server.md), "Check the edge from outside" |
| Fix something that went wrong | [troubleshooting.md](docs/troubleshooting.md) |

## How to read the commands

- `<ip>` is the server's IPv4, `<domain>` the dashboard's host name (ingest is `in.<domain>`), `<sha>` a full commit hash on `main`.
- **On the Mac** means a terminal in the repository's root.
- **On the server** means `ssh deploy@<ip>`, then `cd /srv/mieru`. Every `docker compose` command there names the file: `docker compose -f compose.prod.yaml ...`.
- A `# comment` after a command is the output to expect.

## Tools on the Mac

| Tool | Used for | Install |
|---|---|---|
| Docker Desktop | The rehearsal, the restore drill, the shell tests | docker.com |
| `gh`, logged in | GitHub variables and environments | `brew install gh`, `gh auth login` |
| `infisical`, logged in | The secrets store | `brew install infisical/get-cli/infisical`, `infisical login --domain https://eu.infisical.com` |
| An SSH key | Your own login to the server as `deploy` | `ssh-keygen -t ed25519` |
| `nmap` | The port scan of `ops/security-check.sh`, run from the Mac: from a container, Docker Desktop's NAT makes a scan unreliable | `brew install nmap` |

## The ops tests

The ops scripts have tests that need no server. CI runs every one of them on each pull request.

```bash
bash ops/server-env.test.sh
bash ops/secrets.test.sh
bash ops/security-check.test.sh              # fakes of curl and nmap
ops/backup/backup.test.sh                    # needs Docker: a Compose project of its own, removed on exit
docker run --rm -v "$PWD:/repo:ro" -w /repo buildpack-deps:noble-scm ops/deploy.test.sh   # Linux only, hence the container
docker run --rm -v "$PWD/ops/alloy:/etc/alloy:ro" grafana/alloy:v1.23.0 validate /etc/alloy/config.alloy
ops/grafana/tf.sh check
```
