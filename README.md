# Mieru

Privacy-first web analytics for small sites: a 1 KB script, no cookies, one page of numbers.
"See your traffic, not your visitors."

Mieru is a Plausible-style analytics SaaS built end to end: a write-heavy ingest pipeline (FastAPI and Redis Streams), a columnar event store (ClickHouse), a React dashboard, and the operations to run it all on one server.

**Status:** close to the MVP ([roadmap](docs/roadmap.md)). The whole loop is built and deployed: the tracking script, ingest, the Redis stream, the writer, ClickHouse, accounts, sites, the stats API and the dashboard, with backups, monitoring and automated deploys. A security and privacy pass comes next.

## Run it locally

You need Docker, [uv](https://docs.astral.sh/uv/) and Git.

```bash
cp .env.example .env
docker compose up -d                    # Postgres, Redis, ClickHouse
ops/fetch-geoip.sh                      # the country database; without it every country is ZZ
cd apps/backend
uv sync
uv run alembic upgrade head             # the Postgres tables
uv run python -m mieru.tools.ch_migrate # the ClickHouse tables
uv run pytest                           # unit and integration tests
uv run uvicorn --factory mieru.api.app:create_app --reload --port 8000
```

In another terminal, `curl localhost:8000/health/ready` prints `{"postgres":"ok","redis":"ok","clickhouse":"ok"}`.

Sites are added in the dashboard. To create one from the command line instead, in `apps/backend`:

```bash
uv run python -m mieru.tools.create_site --org-name Me --domain example.com --timezone Europe/Kyiv
# site_id=1 organization_id=<uuid> domain=example.com
```

## Production stack, rehearsed locally

`compose.prod.yaml` is the stack the server runs: Caddy with TLS in front of two ingest replicas, the api, the writer, the worker, Postgres, Redis and ClickHouse, with Alloy sending its metrics and logs. On a Mac it runs on `localhost`, where Caddy signs its own certificates (ports 80 and 443 must be free):

```bash
ops/fetch-geoip.sh                      # the image carries the country database
docker build -f apps/backend/Dockerfile --build-arg GIT_SHA=$(git rev-parse HEAD) \
  -t ghcr.io/antonburduzha/mieru-app:local .   # builds the tracker too
# The web app's files, installed as deploy.sh does, into ./.rehearsal/web (gitignored)
docker build -f apps/web/Dockerfile -t mieru-web:local .
mkdir -p .rehearsal/web
# A new release id each time: an id that exists keeps its index.html (install.sh)
docker run --rm --network none --read-only --user "$(id -u):$(id -g)" \
  -v "$PWD/.rehearsal/web:/target" mieru-web:local "local-$(date +%s)"   # web: local-<n> is current; ...
prod() { docker compose -f compose.prod.yaml --env-file ops/rehearsal.env "$@"; }
prod up -d --wait postgres redis clickhouse
prod run --rm --no-deps api alembic upgrade head          # the worker needs the salts table
prod run --rm --no-deps api python -m mieru.tools.ch_migrate
# A site to send events for, made before ingest starts, so its startup loads it.
# A second rehearsal prints conflict instead: the site is still in the volume
prod run --rm --no-deps api python -m mieru.tools.create_site --org-name Me --domain example.com
prod up -d --wait                               # recreates caddy if its web mount is new
prod logs writer worker | grep startup_complete    # both started
curl -sk https://localhost/api/v1/version       # the commit the image was built from
curl -sk https://in.localhost/health/ready      # {"redis":"ok"}
curl -sk https://localhost/sites | grep -c '<div id="root">'   # 1: the app's index.html
curl -sk -D - -o /dev/null https://localhost/ | grep -i cache-control   # no-cache
curl -sk -D - -o /dev/null -H 'Accept-Encoding: gzip' https://in.localhost/js/p.js   # 200, content-encoding: gzip
# The body the tracker sends: 202, with no x-mieru-dropped header
curl -sk -i -X POST https://in.localhost/api/event -H 'Content-Type: text/plain' \
  -d '{"n":"pageview","d":"example.com","u":"https://example.com/","r":null,"p":{}}'
# Within a few seconds: 1 on a first rehearsal, one more on each later one
prod exec clickhouse sh -c 'clickhouse-client -u mieru --password "$CLICKHOUSE_PASSWORD" -q "SELECT count() FROM mieru.events"'
ops/drills/deploy-under-traffic.sh --local      # a rolling restart under traffic: PASS, nothing lost
prod down                                       # keeps the volumes; prod down -v deletes them
```

`prod up -d --wait` starts `alloy` too, which sends the stack's metrics and logs to a local Grafana when one runs: `docker compose --profile observability up -d lgtm`, then `http://localhost:3001` (admin/admin). Without it, Alloy only logs failed sends. What to look for is in [ops/docs/monitoring.md](ops/docs/monitoring.md), "Rehearse it on the Mac".

## Layout

| Path | What |
|---|---|
| `apps/backend` | Python 3.13 package `mieru` (FastAPI): ingest, api, writer and worker |
| `apps/web` | The React dashboard: Vite, TanStack Router and Query, shadcn/ui ([docs/frontend.md](docs/frontend.md)) |
| `apps/tracker` | The tracking script: plain JavaScript, at most 1 KB gzipped, tested in Chromium with Playwright |
| `ops/` | Server configuration and scripts, and the operator guides ([ops/README.md](ops/README.md)) |
| `docs/` | Product, architecture, conventions, roadmap and task specs |

## Docs

- [Product](docs/product.md): what Mieru does, for whom, and what is in the MVP
- [Architecture](docs/architecture/README.md): the system design and its trade-offs
- [Frontend](docs/frontend.md): the design of the React app
- [Conventions](docs/conventions.md): layout, names, code style, testing, security, with their [reference](docs/reference/layout.md)
- [Roadmap](docs/roadmap.md): what's being built now and next
- [Operations](ops/README.md): standing up the server, deploys, backups, monitoring, secrets
- [Feature checklist](docs/features.json)

## Data

Countries come from [IP Geolocation by DB-IP](https://db-ip.com), the free "IP to Country Lite" database, under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). The referrer spam list is Matomo's public-domain [`referrer-spam-list`](https://github.com/matomo-org/referrer-spam-list).

## How work is done

Each task gets a public spec in `docs/tasks/` with acceptance criteria and a proof of done, committed with the task. It is built by Claude Code agents: one writes the failing tests, builders implement slice by slice, one reviews the diff and another verifies the proof. The developer approves the spec, tests the result and merges. The full workflow is in [docs/workflow.md](docs/workflow.md).
