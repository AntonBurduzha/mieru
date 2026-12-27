# A new server, from nothing to running

Follow this when there is no server yet, or when you move to a new one. It takes about two hours, most of it waiting for accounts and certificates. At the end a merge to `main` deploys by itself.

**Replacing a lost server that had data?** Follow [backups.md, "Recover onto a new server"](backups.md#recover-onto-a-new-server) instead: it uses the steps below but restores the databases before the first deploy.

## Before you start

- Accounts: Hetzner Cloud, Cloudflare (with the domain's DNS), Infisical (EU cloud), Grafana Cloud (free tier), admin rights on the GitHub repository.
- The tools of [the ops README](../README.md#tools-on-the-mac), logged in.
- The secrets store set up once ([secrets.md, "Set up the store"](secrets.md#set-up-the-store)). If it already exists from an earlier server, it keeps its values: you only change what is tied to the server (step 7).

## 1. Order the server

In Hetzner Cloud, a new server:

| Setting | Value | Why |
|---|---|---|
| Type | CX23: 2 vCPU, 4 GB RAM, 40 GB disk, x86 | The images are built for `linux/amd64`, so the Arm line (CAX) can't run them |
| Location | Falkenstein, Nuremberg or Helsinki | EU |
| Image | Ubuntu 26.04 | |
| Networking | Public IPv4 and IPv6 | |
| SSH key | Yours | |
| Firewall | `mieru` (step 2) | |
| Backups | Off | The databases are backed up to R2 instead, and the server is rebuilt from the repository |

## 2. Firewall

In Hetzner Cloud, Firewalls, create `mieru` and apply it to the server:

- Inbound: TCP 22, 80 and 443 from any IPv4 and IPv6. Nothing else.
- Outbound: no rules (everything allowed).

It sits outside the server, so Docker's own packet-filter rules can't open a port past it.

## 3. Bootstrap

On the Mac:

```bash
ssh root@<ip> 'bash -s' < ops/bootstrap.sh
ssh deploy@<ip> sudo true        # from a second terminal, before you close the root session: prints nothing
ssh deploy@<ip> sudo reboot      # only if the script said a reboot is needed
```

The script upgrades the packages and turns on security updates, installs Docker (each container's log capped at 5 files of 10 MB), adds 2 GB of swap, creates the `deploy` user (your SSH key, the `docker` group, passwordless sudo), turns off root and password logins, clones the repository into `/srv/mieru`, creates `/opt/mieru/web` and the backups' metrics folder, and installs the backup timers.

From now on, root can't log in. To run the script again later (after a change to it):

```bash
ssh deploy@<ip> 'sudo bash -s' < ops/bootstrap.sh
```

It upgrades the packages again. When a new Docker Engine is out, that restarts Docker and every container, so run it when a short outage is fine.

## 4. DNS

In Cloudflare, two **A** records to the server's IPv4, proxy status **DNS only**:

- `<domain>`
- `in.<domain>`

No AAAA records: over IPv6, Docker's proxy would hide every visitor's address behind the bridge gateway, and every IPv6 visitor would count as one.

```bash
dig +short A in.<domain> @1.1.1.1    # the server's IPv4
```

## 5. Backups bucket, Grafana Cloud and Resend

The store needs their keys before the first deploy:

1. The R2 bucket and its tokens: [backups.md, "Set up the R2 bucket"](backups.md#set-up-the-r2-bucket).
2. The Grafana Cloud stack and Alloy's three values: [monitoring.md, "Set up Grafana Cloud"](monitoring.md#set-up-grafana-cloud).
3. The Resend domain and `RESEND_API_KEY`, for the sign-up emails: [email.md](email.md). A new domain needs its DNS records verified there; a key for a domain already verified can be reused.

Paste each value into the store's `/server` folder as you get it.

## 6. Fill the store's `/server` folder

On the Mac:

```bash
ops/secrets.sh generate    # secrets: generated in /server: <names>
ops/secrets.sh check
```

`generate` sets each unset password and the backup passphrase to a random value, and never replaces a set one. `check` must print `secrets: server complete`. Otherwise it names what is missing: paste those values into Infisical, as [secrets.md](secrets.md#what-the-store-holds) lists them.

Copy `BACKUP_PASSPHRASE` from Infisical into your password manager now. Without it no backup can ever be read.

## 7. CI's access to the server

The deploy key, on the Mac:

```bash
MIERU_HOST=<ip> ops/secrets.sh deploy-key
# secrets: /deploy holds a new DEPLOY_SSH_KEY
# secrets: the server's mieru-ci-deploy line now holds the new key
```

That key can run `ops/deploy.sh` on the server and nothing else ([secrets.md, "The CI deploy key"](secrets.md#the-ci-deploy-key)).

Then the GitHub `production` environment. The first time only, in GitHub, Settings, Environments, New environment `production`:

- Deployment branches and tags: "Selected branches and tags", rule `main`.
- No required reviewers: a merge deploys by itself.
- No secrets: the deploy reads them from Infisical.

Its three variables, on the Mac (again for each new server):

```bash
gh variable set DEPLOY_HOST --env production --body <ip>
gh variable set MIERU_DOMAIN --env production --body <domain>
gh variable set DEPLOY_KNOWN_HOSTS --env production --body "$(ssh-keyscan -t ed25519 <ip> 2>/dev/null)"
```

Before you trust `DEPLOY_KNOWN_HOSTS`, compare its fingerprint with the one the server prints. The two lines must match:

```bash
ssh-keygen -lf <(ssh-keyscan -t ed25519 <ip> 2>/dev/null)
ssh deploy@<ip> ssh-keygen -lf /etc/ssh/ssh_host_ed25519_key.pub
```

## 8. First deploy

In GitHub: Actions, Deploy, Run workflow, branch `main`, with `main`'s full sha (`git rev-parse origin/main`).

One run brings up the whole stack: it writes `.env` from the store, starts the databases, Alloy and Caddy, migrates, starts the apps and installs the web app. The job ends by checking from outside that both domains report the commit.

Caddy asks Let's Encrypt for both certificates when it first starts, which can take a minute, so the outside check of a first run may fail. If it does, on the server:

```bash
timeout 120 docker compose -f compose.prod.yaml logs -f caddy | grep -m1 'certificate obtained successfully'
```

Then re-run the job (Actions, the run, Re-run jobs). Check:

```bash
curl -s https://<domain>/api/v1/version                   # the deployed sha
curl -s https://<domain>/ | grep -c '<div id="root">'      # 1: the dashboard
curl -s https://in.<domain>/version                        # the same sha
```

## 9. After the first deploy

1. Run each backup once and read its last line: [backups.md, "Check the backups"](backups.md#check-the-backups).
2. Apply the Grafana config (alerts, checks, dashboards): [monitoring.md, "Grafana as code"](monitoring.md#grafana-as-code).
3. Test that an alert reaches your email: [monitoring.md, "Test the alert path"](monitoring.md#test-the-alert-path).
4. Sign up with your own address and check the email arrives: [email.md, "Check it"](email.md#check-it).
5. Check the edge from outside and Caddy's log: ["Check the edge from outside"](#check-the-edge-from-outside) below.
6. If the server is new but the domain isn't, check the old server is off and delete it in Hetzner.

From here every merge to `main` deploys itself ([deploy.md](deploy.md)).

### Check the edge from outside

`ops/security-check.sh` asks the server what a visitor's browser would: the dashboard's headers and its CSP (compared with `ops/caddy/Caddyfile`'s), p.js on ingest, the redirect from `http://`, a host name Caddy serves no site for, and an `nmap` over every TCP port of both of the server's addresses (the firewall opens 22, 80 and 443 on IPv6 too). It needs `nmap` on the Mac (`brew install nmap`), and IPv6 on the Mac's network: without it `ports-ipv6` fails, never passes. The scans take a few minutes. On the Mac, with the server's IPv4 and IPv6 from Hetzner's console:

```bash
MIERU_HOST=<ip> MIERU_HOST6=<ipv6> MIERU_DOMAIN=<domain> ops/security-check.sh
# ok - dashboard-hsts
# ...
# ok - ports-ipv4 (22 80 443)
# ok - ports-ipv6 (22 80 443)
```

Every line is `ok`, and it exits 0. A `FAIL - <check>: <why>` line names what is wrong; it exits 1. `--local` runs it against the stack rehearsed on the Mac (`MIERU_DOMAIN=localhost`), with `-k` for Caddy's own certificates and no port scan.

Then use the dashboard for a minute (log in, open a site), find your public IPv4 (`curl -4s https://api.ipify.org`), and on the server:

```bash
docker compose -f compose.prod.yaml logs --since 15m caddy | grep -cF '<your IP>'   # 0
```

Caddy's log filter deletes the client's address, and ingest has no access log ([deployment.md, "How Caddy is set up"](../../docs/architecture/deployment.md#how-caddy-is-set-up)).
