# Troubleshooting

Find the message or symptom, then follow its fix. Commands marked "on the server" run as `deploy` in `/srv/mieru`.

## Deploys

| Message or symptom | Cause | Fix |
|---|---|---|
| A first deploy's outside check fails | Caddy is still getting its certificates | On the server: `timeout 120 docker compose -f compose.prod.yaml logs -f caddy \| grep -m1 'certificate obtained successfully'`, then re-run the job |
| Let's Encrypt refuses the name for an hour | Five failed challenges in an hour, usually DNS pointing elsewhere | Fix DNS, wait the hour, restart `caddy` |
| `deploy: <sha> is not a commit on main` | The sha isn't on `main` yet, or is short | Use the full sha of a merged commit |
| `deploy: CI sent no server env; nothing was changed` | The Infisical step sent nothing | Check the job's Infisical steps and the identity ([secrets.md](secrets.md#set-up-the-store)) |
| `server-env: <NAME> ...`, exit 2 | A name missing, empty or unknown in `/server`, a bad character in a value, or a changed `POSTGRES_PASSWORD` or `BACKUP_PASSPHRASE` | `ops/secrets.sh check`; fix the value in Infisical ([secrets.md](secrets.md#how-env-is-written)). Nothing was written |
| `no web image for <sha>` | GHCR made the `mieru-web` package private, and the server pulls without a token | GitHub, Packages, `mieru-web`, Package settings, Change visibility, Public. Re-run the deploy |
| `/opt/mieru/web is not a directory deploy can write to` | The web folder is missing | On the server: `sudo install -d -o deploy -g deploy /opt/mieru/web`, then deploy again |
| `deploy: warning: <svc>'s definition changed; apply it by hand` | A change to `postgres` or `redis` | Not an error: [deploy.md, "Changes a deploy doesn't apply"](deploy.md#changes-a-deploy-doesnt-apply) |
| `deploy: Postgres migrations failed; nothing was restarted` | A migration failed or waited over 10 s for a lock | Read the lines above it; fix forward. Nothing changed |
| `deploy: ClickHouse migrations failed; nothing was restarted` | A ClickHouse migration failed; the line above names the file | Fix forward. Nothing was restarted |
| `Postgres is ahead of this image (a rollback): migrations skipped` | A rollback | Expected: the deploy goes on |
| The deploy waits on `alloy`, then stops before the migrations | Alloy crash-loops: missing OTLP lines in `.env`, or an empty token file | Deploy from GitHub (writes both from the store); on the server `docker compose -f compose.prod.yaml logs alloy` |
| A deploy by hand cut short | The SSH connection dropped | Run `ssh deploy@<ip> /srv/mieru/ops/deploy.sh <sha>` again |

## Backups

| Message or symptom | Cause | Fix |
|---|---|---|
| `backup: R2_ENDPOINT is not set` (or another name), exit 2 | `.env` lacks the line | Check `/server` in the store, then deploy from GitHub |
| `Code: 318 ... 'backups.allowed_disk' configuration parameter is not set`, then `failed: BACKUP DATABASE ...` | `clickhouse` runs without its `backups.xml` or the `/backups` volume | On the server: `docker compose -f compose.prod.yaml up -d --force-recreate --wait clickhouse`, then run the backup again |
| `restore: refused: Postgres has <n> tables ...` | The restore target isn't empty | Start again on fresh volumes: `drill down -v`, then `drill up -d --wait postgres clickhouse` ([backups.md](backups.md#the-restore-drill)) |
| Every manifest reads as a wrong passphrase | `BACKUP_PASSPHRASE` differs from the one the backups were made with | Take the passphrase from your password manager |

## Events

| Symptom | Cause | Fix |
|---|---|---|
| No `p.js` request in the browser | The snippet is missing, or the site's CSP blocks it | `curl -sI https://in.<domain>/js/p.js` shows `200`; add `https://in.<domain>` to `script-src` and `connect-src` |
| `202` with `x-mieru-dropped: unknown_site` | `data-domain` doesn't match a site | Fix the snippet. A new site reaches ingest within 30 s |
| `202` with `x-mieru-dropped: bot` or `spam_referrer` | Ingest filtered it | A test with `curl` needs a browser's `-A`. A referrer on the spam list never counts |
| `202` without a header, but no row | The writer | On the server: `docker compose -f compose.prod.yaml logs --tail 50 writer` shows `batch_inserted` or `batch_failed` |
| Every country is `ZZ` | The country file is missing or broken (`geoip_unavailable` at ingest's start) | Deploy an image with a good file ([sites.md](sites.md#the-country-database)). When db-ip.com is down, CI's download fails: re-run later |

## Monitoring

| Message or symptom | Cause | Fix |
|---|---|---|
| `401` in Alloy's log | A wrong instance id or token, or a newline in the token file | Fix it in the store, deploy from GitHub |
| Alloy restarting in a loop | A component failed to start | `docker compose -f compose.prod.yaml logs alloy`: the `failed to evaluate config` line names the component |
| Both stale-backup alerts fire right after the first apply | No backup has run since Alloy started | Run each backup once ([backups.md](backups.md#check-the-backups)) |
| "Web no Faro measurement" keeps firing although the dashboard has visits | Faro's sends are blocked, or the Web alerts filter on the wrong label | DevTools, Network on the dashboard shows `collect` POSTs succeeding (if not: the CSP's `connect-src`). Then `ops/secrets.sh grafana -- ops/grafana/tf.sh state show grafana_frontend_o11y_app.mieru` prints the app's `id`, and in Explore `{app_id="<id>"}` must have lines. If not, find the label Faro's lines carry and fix `web_app` in `ops/grafana/alerting.tf` |
| Terraform: `unsupported protocol scheme` | `GRAFANA_SM_URL` lacks `https://` | Fix it in `mieru-grafana` |
| Terraform warns `A name in local.probe_names is not a probe` | A probe was renamed | Pick three EU probes from the warning's list for `probe_names` in `synthetic.tf` |
| A plan shows changes you didn't make | Someone changed the stack by hand | The apply sets them back; to keep a dashboard change, export it ([monitoring.md](monitoring.md#dashboards)) |
