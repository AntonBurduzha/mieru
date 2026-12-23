# Decisions

> Part of the [system design](README.md).

Every design decision, by number. This index says what was chosen; the full row, with the main alternative and why, is in the topic file the last column names (`decisions/<topic>.md`). Numbers never change, so other files cite a decision as "decision N".

A new decision gets the next number: a row here and the full row at the end of its topic's table. A reversed decision is edited in place, in both, and says what it replaced.

| # | Decision | Chosen | Details |
|---|---|---|---|
| 1 | Event store | ClickHouse | [data-model](decisions/data-model.md) |
| 2 | Buffer | Redis Stream | [write-path](decisions/write-path.md) |
| 3 | Ingest vs API | Two services, one codebase | [write-path](decisions/write-path.md) |
| 4 | Where enrichment happens | Hash and country in `ingest`, the rest in `writer` | [write-path](decisions/write-path.md) |
| 5 | Sessions | Materialized view into `AggregatingMergeTree` | [write-path](decisions/write-path.md) |
| 6 | Visitor identity | Daily salted hash | [privacy](decisions/privacy.md) |
| 7 | Delivery | At-least-once + dedup token | [write-path](decisions/write-path.md) |
| 8 | Overload behaviour | Counted drops at a high-water mark | [write-path](decisions/write-path.md) |
| 9 | Rollups | Raw queries first, rollups if measured | [read-path](decisions/read-path.md) |
| 10 | Realtime | Polling every 30 s | [read-path](decisions/read-path.md) |
| 11 | Frontend | React, on the same origin as the API | [frontend](decisions/frontend.md) |
| 12 | Auth | Server-side sessions, opaque cookie | [api](decisions/api.md) |
| 13 | Task queue | None in the MVP; an asyncio loop in `worker` | [deployment](decisions/deployment.md) |
| 14 | Geo lookup | Local country database in memory | [write-path](decisions/write-path.md) |
| 15 | Custom properties | `Map(String, String)` column | [data-model](decisions/data-model.md) |
| 16 | Tenancy in ClickHouse | Shared tables, `site_id` first in the sort key | [data-model](decisions/data-model.md) |
| 17 | Hosting | One VPS with Docker Compose | [deployment](decisions/deployment.md) |
| 18 | Payments | Stripe Checkout + webhooks | [api](decisions/api.md) |
| 19 | Reverse proxy | Caddy | [deployment](decisions/deployment.md) |
| 20 | Deploy tooling | Compose + a short deploy script | [deployment](decisions/deployment.md) |
| 21 | Cloudflare | DNS only | [deployment](decisions/deployment.md) |
| 22 | Backups | Database backups to R2; provider disk backups dropped by decision 77 | [deployment](decisions/deployment.md) |
| 23 | Rate limit and append | Pipelined `INCR` + `EXPIRE`, then `XADD` | [write-path](decisions/write-path.md) |
| 24 | Upstream addresses | Compose service names, looked up on every new connection | [deployment](decisions/deployment.md) |
| 25 | Proxy logs | A log filter that deletes client data; no ingest access log | [deployment](decisions/deployment.md) |
| 26 | App settings in Compose | An explicit `environment:` list in `compose.prod.yaml` | [deployment](decisions/deployment.md) |
| 27 | Health URLs on the dashboard host | `/health` and `/health/ready` there go to `api` | [deployment](decisions/deployment.md) |
| 28 | Domain | A variable (`MIERU_DOMAIN`); ingest is `in.` in front of it | [deployment](decisions/deployment.md) |
| 29 | HTTP/3 | Off: HTTP/1.1 and HTTP/2 only | [deployment](decisions/deployment.md) |
| 30 | IPv6 for visitors | No AAAA records: visitors connect over IPv4 | [deployment](decisions/deployment.md) |
| 31 | Server OS | Ubuntu 26.04 LTS | [deployment](decisions/deployment.md) |
| 32 | Server access | One `deploy` user: SSH key, `docker` group, sudo | [deployment](decisions/deployment.md) |
| 33 | Code on the server | A git checkout of `main` in `/srv/mieru` | [deployment](decisions/deployment.md) |
| 34 | CI access to the server | A key forced to `ops/deploy.sh` with `restrict`; only a sha sent (the server's env on stdin since 84) | [deployment](decisions/deployment.md) |
| 35 | Deploy trigger | `deploy.yml`, called by CI after `publish`, runnable by hand | [deployment](decisions/deployment.md) |
| 36 | Failed deploy | Stop, keep the rest on the old version; roll back by hand | [deployment](decisions/deployment.md) |
| 37 | ClickHouse migrations | Plain SQL files, our own runner `mieru.tools.ch_migrate` | [data-model](decisions/data-model.md) |
| 38 | Site lookup in ingest | Every site in an in-process dictionary | [write-path](decisions/write-path.md) |
| 39 | Ingest without Postgres at startup | Startup fails; Docker restarts it until Postgres answers | [write-path](decisions/write-path.md) |
| 40 | Who creates salts | `ingest` too (`ensure_salts`), and the worker | [privacy](decisions/privacy.md) |
| 41 | Reading the ingest body | Raw bytes up to 8 KB plus one chunk, then `model_validate_json` | [write-path](decisions/write-path.md) |
| 42 | Tracker tests | Playwright in Chromium, against the built `dist/p.js` | [tracker](decisions/tracker.md) |
| 43 | When salts rotate | At startup and every full UTC hour, in `worker` | [privacy](decisions/privacy.md) |
| 44 | Serving the tracker | Read once at startup, served from memory, gzipped too | [tracker](decisions/tracker.md) |
| 45 | Where the tracker is built | A Node stage in the backend Dockerfile | [tracker](decisions/tracker.md) |
| 46 | Restart order in a deploy | `writer`, `worker`, then `ingest-1`, `ingest-2`, `api` | [deployment](decisions/deployment.md) |
| 47 | Bot detection in ingest | A hand-written token regex, and empty is a bot | [write-path](decisions/write-path.md) |
| 48 | Referrer spam list | Matomo's `spammers.txt`, vendored at a pinned commit | [write-path](decisions/write-path.md) |
| 49 | Ingest while Redis is down | A bounded in-process FIFO queue, drained every second | [write-path](decisions/write-path.md) |
| 50 | Drop counts | In memory per process, logged every 60 s; since T29 also OpenTelemetry counters, beside the log line | [write-path](decisions/write-path.md) |
| 51 | Country database | DB-IP's Country Lite MMDB, memory-mapped | [write-path](decisions/write-path.md) |
| 52 | User agent to browser, OS and device | Ordered token rules, a closed list of names | [write-path](decisions/write-path.md) |
| 53 | Traffic source | `utm_source`, else the referrer's host or a known name, else `Direct` | [write-path](decisions/write-path.md) |
| 54 | Session state on a retried batch | Records written in the acknowledging `MULTI`; ids from the stream id | [write-path](decisions/write-path.md) |
| 55 | What ends a session | A gap of 30 minutes between event times | [write-path](decisions/write-path.md) |
| 56 | Deploy drill | A bash script that counts a deploy's events in ClickHouse | [deployment](decisions/deployment.md) |
| 57 | Rollback across a Postgres migration | `deploy.sh` goes on when Postgres is ahead of the image | [deployment](decisions/deployment.md) |
| 58 | Password hashing | argon2id at OWASP's minimum, at most 4 at once | [api](decisions/api.md) |
| 59 | A dashboard user's IP | Hashed (`client_key`), only in limiter keys | [privacy](decisions/privacy.md) |
| 60 | Email in development | `OutboxMailer`: one `.eml` file per email | [api](decisions/api.md) |
| 61 | Who sets an unverified account's password | The verify link carries its registration's password hash | [api](decisions/api.md) |
| 62 | Registrations of one email | At most 3 an hour; past that a silent `202` | [api](decisions/api.md) |
| 63 | Telling ingest that sites changed | A Redis counter, `sites:version`, read every second | [write-path](decisions/write-path.md) |
| 64 | Deleting a site | The row goes; its ClickHouse data stays until account deletion | [data-model](decisions/data-model.md) |
| 65 | How stats queries are limited | The read-only `mieru_reader` with per-query limits | [read-path](decisions/read-path.md) |
| 66 | Which ClickHouse errors are `503` | No answer, timeouts, memory and too many queries | [read-path](decisions/read-path.md) |
| 67 | Timeseries buckets | Python lists every bucket and fills the gaps with zeros | [read-path](decisions/read-path.md) |
| 68 | Which day a visit counts on | Visit metrics by `session_start`, the rest by event time | [read-path](decisions/read-path.md) |
| 69 | Breakdown metrics | Each property over the table that holds it | [read-path](decisions/read-path.md) |
| 70 | Stats cache | Redis, keyed by a hash of the query; 30 s, then 24 h | [read-path](decisions/read-path.md) |
| 71 | The reader's total | 16 queries and 768 MiB for all of the reader's queries | [read-path](decisions/read-path.md) |
| 72 | When the verify link verifies | Only on a "Confirm" click, never on load | [frontend](decisions/frontend.md) |
| 73 | Where the web app's files live | A host folder, `/opt/mieru/web`, filled by a one-off container | [deployment](decisions/deployment.md) |
| 74 | Which old assets are pruned | By age: over 30 days, except what `current` uses | [deployment](decisions/deployment.md) |
| 75 | The chart library | visx: an SVG area chart themed by the CSS tokens | [frontend](decisions/frontend.md) |
| 76 | The custom range's calendar | shadcn's Calendar in a popover, a lazy chunk | [frontend](decisions/frontend.md) |
| 77 | How backups leave the server | Encrypted on the server with rclone `crypt` into one R2 bucket, by two systemd timers; provider disk backups off | [deployment](decisions/deployment.md) |
| 78 | Restore drill | On the Mac, into empty volumes, with row counts checked against each backup's manifest | [deployment](decisions/deployment.md) |
| 79 | Server size | Hetzner CX23, 2 vCPU / 4 GB: limits from a measurement, 2 GB of swap, log caps, old images pruned at each deploy | [deployment](decisions/deployment.md) |
| 80 | Monitoring stack | Grafana Cloud's free tier, fed by one privileged Alloy container over OTLP, configured with Terraform | [deployment](decisions/deployment.md) |
| 81 | Where the stream's health is read | `/health/pipeline` on the api, beside `/health/ready`: 503 past 30 s or with Redis down, so a writer that is behind never fails a deploy | [deployment](decisions/deployment.md) |
| 82 | App telemetry | The apps' own spans and metrics, no instrumentation package and FastAPI's off, over OTLP/HTTP to Alloy (unset by default), one provider per process, no commit label on metrics | [deployment](decisions/deployment.md) |
| 83 | Where the secrets live | Infisical's EU free tier, one project per trust boundary, read by CI over OIDC; GitHub holds no secret | [deployment](decisions/deployment.md) |
| 84 | How the server's env reaches it | CI sends the store's `/server` folder on the deploy's stdin; `server-env.sh` writes `.env` or refuses it; amends 34 | [deployment](decisions/deployment.md) |
| 85 | What a deploy brings to its commit | Every service and the backup units, before the migrations: `postgres` and `redis` started when missing, never recreated, a warning on drift; `clickhouse`, `alloy` and `caddy` recreated when their definition changed, folder tree hashes in a label; changed units installed with `sudo` | [deployment](decisions/deployment.md) |
| 86 | How the Grafana Terraform is applied | `grafana.yml`: a plan on each pull request that changes `ops/grafana/`, the apply after the merge in the `grafana` environment behind the developer's approval, plan and apply in one job, the values from `mieru-grafana` by OIDC | [deployment](decisions/deployment.md) |
| 87 | Frontend monitoring | Grafana Cloud Frontend Observability through the Faro Web SDK, a lazy chunk loaded when the browser is idle after the first render, with nothing that identifies a user | [frontend](decisions/frontend.md) |
| 88 | How the web app's code is laid out | Feature-Sliced Design 2.1, pages first (`app`, `pages`, `features`, `entities`, `shared`), checked by Steiger in `pnpm lint` | [frontend](decisions/frontend.md) |
| 89 | How the web app is linted and formatted | oxlint, type-aware through oxlint-tsgolint, with the TanStack plugins as JS plugins, and oxfmt with Tailwind class sorting and semicolons; `pnpm lint` checks the formatting too | [frontend](decisions/frontend.md) |
