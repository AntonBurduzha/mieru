# Repository layout

> The repository file by file, behind [conventions.md](../conventions.md) "Repository layout".

```text
mieru/
├── CLAUDE.md                 # context for Claude Code (public)
├── CLAUDE.local.md           # the developer's private notes for Claude (gitignored)
├── README.md
├── compose.yaml              # local dev: postgres, redis, clickhouse; lgtm (Grafana for the rehearsal) with --profile observability
├── compose.prod.yaml         # the server: caddy, apps, databases, alloy
├── .env.example              # every backend setting, with a comment
├── .pre-commit-config.yaml   # ruff check, ruff format, mypy on commit
├── .dockerignore, .editorconfig, .git-blame-ignore-revs (the oxfmt reformat), .vscode/launch.json
├── .github/
│   ├── workflows/ci.yml      # lint, types, tests, backups, the monitoring config, the ops scripts; image push and deploy on main
│   ├── workflows/deploy.yml  # the key and the server's env from Infisical by OIDC, then ops/deploy.sh over SSH; by hand for a rollback
│   ├── workflows/grafana.yml # the Grafana Terraform from Infisical by OIDC: a plan on each PR that changes ops/grafana/, the apply on main after approval
│   ├── actions/images/       # a composite action: both images built and checked, for ci.yml's image and publish jobs
│   ├── dependabot.yml        # one pull request a month per ecosystem
│   └── pull_request_template.md
├── .claude/                  # shared Claude Code setup (public, except the private files conventions.md "Repository layout" lists)
│   ├── settings.json         # permissions and hooks
│   ├── hooks/                # format.sh, protect.sh, read-guard.py (+ read-guard.test.sh)
│   ├── agents/               # test-writer, builder, reviewer, verifier; qa, lab-writer (private)
│   └── skills/               # task (+ spec-template.md), verify, status, commit
├── docs/
│   ├── product.md            # problem, users, stories and acceptance criteria, scope
│   ├── architecture/         # system design: README.md maps one file per topic
│   ├── frontend.md           # design of the React app
│   ├── conventions.md        # the rules every task follows
│   ├── reference/            # layout.md (this file), backend-names.md, backend-tests.md
│   ├── roadmap.md            # the "Now" block and the task list
│   ├── workflow.md           # how to work on a task
│   ├── features.json         # one entry per feature, with the check that proves it
│   └── learn/                # private debug labs (gitignored)
├── scripts/
│   ├── check.sh              # the standard checks of each app, quiet: a line per passing step, the first errors of a failing one; logs in .check/ (gitignored)
│   ├── diff-check.sh         # what a branch changes: files and line counts (a git mv as one rename), the spec's scope, removed tests and assertions (shell tests' start and fail too), new skips
│   └── diff-check.test.sh    # diff-check.sh over throwaway git repos: moves, and the shell-test rules
├── ops/
│   ├── README.md             # the operator guides' map: what runs where, which guide for which job
│   ├── docs/                 # operator guides: new-server, deploy, backups, monitoring, secrets, sites, email (Resend), troubleshooting
│   ├── clickhouse/           # low-memory.xml, users.xml, backups.xml (the local disk `backups` at /backups)
│   ├── caddy/Caddyfile       # both sites, TLS, routing, headers, log filters
│   ├── alloy/                # config.alloy: host and container metrics and logs to Grafana Cloud over OTLP; rehearsal.token, a dummy for the Mac
│   ├── grafana/              # Terraform for the Grafana Cloud stack: alerting.tf (contact point, policy, rules), synthetic.tf (checks), frontend.tf (Frontend Observability), dashboards.tf (dashboards/server.json, pipeline.json); tf.sh runs the pinned image with the store's values
│   ├── rehearsal.env         # dummy values for running compose.prod.yaml on a Mac
│   ├── server.env.example    # names of the variables in the server's .env: the one list, server-env.sh reads it
│   ├── server-env.sh         # NAME=value lines on stdin (the store's /server) into the server's .env and token file; --names
│   ├── server-env.test.sh    # server-env.sh on temporary folders: the files written, every refusal, no value in the output
│   ├── secrets.sh            # the Infisical store from the Mac: <folder> -- <cmd>, check, generate, import-server, deploy-key
│   ├── secrets.test.sh       # secrets.sh with fake infisical, gh and ssh: folders, check, generate, import, deploy-key, no value in an argv
│   ├── bootstrap.sh          # fresh Ubuntu server, ready for deploys: Docker with log caps, swap, deploy user, backup timers
│   ├── deploy.sh             # one commit of main: pull, .env from CI's stdin, the rest of the stack and the backup units, migrate, rolling restart, prune old images
│   ├── deploy.test.sh        # deploy.sh over a temporary checkout with fake docker and sudo, forced and by hand; Linux only
│   ├── testlib.sh            # sourced by the shell tests: start, pass, fail, fail_run, the runner, redaction, the store's names
│   ├── fetch-geoip.sh        # the DB-IP country file into apps/backend/data/, before an image build or a local run
│   ├── backup/               # backups to R2, encrypted with rclone crypt
│   │   ├── backup.sh         # postgres|clickhouse: upload, manifest <stamp>.counts, retention
│   │   ├── lib.sh            # sourced: the compose command, rclone over the crypt remote, stamps
│   │   ├── restore.sh        # the latest (or named) backups into empty databases; refuses ones with tables
│   │   ├── restore-check.sh  # each table's rows against its manifest: PASS or FAIL
│   │   ├── backup.test.sh    # the scripts against the prod stack's databases, a local folder in R2's place
│   │   └── systemd/          # mieru-backup@.service and its two timers, installed by bootstrap.sh
│   └── drills/               # deploy-under-traffic.sh: a deploy under traffic, sent and stored counts compared
└── apps/
    ├── backend/              # one Python package, four entrypoints, one image (mieru-app)
    │   ├── pyproject.toml    # dependencies and ruff, mypy, pytest config
    │   ├── uv.lock, .python-version, README.md
    │   ├── Dockerfile        # a tracker stage (builds p.js), then the package
    │   ├── alembic.ini       # Alembic config; the URL comes from Settings
    │   ├── migrations/       # Alembic, Postgres only: env.py, script.py.mako, versions/0001_<slug>.py ... (0003 outbox_emails)
    │   ├── clickhouse/       # 0000_schema_migrations.sql, 0001_events.sql ... applied by mieru.tools.ch_migrate
    │   ├── data/             # dbip-country-lite.mmdb, from ops/fetch-geoip.sh, gitignored; the image copies it
    │   ├── src/mieru/
    │   │   ├── core/         # config, logging, telemetry, errors, clock, redis, clickhouse, health, security (+ common_passwords.txt), email, ratelimit, urls, lifecycle
    │   │   ├── db/           # SQLAlchemy engine and sessions
    │   │   ├── models/       # SQLAlchemy tables: the database shape (outbox_email: queued emails and their delivery record)
    │   │   ├── schemas/      # Pydantic models: the API shape
    │   │   ├── repositories/ # SQL only, always scoped by org or site (outbox_emails: insert, claim, settle)
    │   │   ├── services/     # business rules: sites, salts, auth, stats, emails (the outbox's claim-send-settle step)
    │   │   ├── api/          # dashboard API: app.py, deps.py, origin.py (the CSRF check), routes/
    │   │   ├── ingest/       # app, routes, pipeline, bots (+ referrer_spam.txt), visitor, geo, salts, site_cache, refresh, stream, delivery, counters, tracker; static/p.js (gitignored)
    │   │   ├── writer/       # __main__, consumer, batch, enrich, useragent, sources, sessions, inserter
    │   │   ├── stats/        # ClickHouse reads for the api: events (the install check), periods, metrics, filters, breakdowns, query_builder, queries, cache
    │   │   ├── worker/       # __main__, rotation (the hourly salt rotation), emails (the outbox delivery loop)
    │   │   ├── templates/email/ # Jinja2: layout.html and parts.html (inline styles from the web app's dark tokens), <kind>.html and <kind>.txt per email; shipped in the wheel
    │   │   └── tools/        # command-line tools: create_site, ch_migrate, seed, openapi (the api's schema, for the web app's types)
    │   └── tests/            # backend-tests.md
    │       ├── conftest.py   # the run's in-memory telemetry
    │       ├── factories.py  # make_organization, make_site, make_user, make_membership, make_outbox_email, make_event, page_view, make_entry, make_geoip_db: valid objects with overridable defaults; insert_events, count_events
    │       ├── unit/         # no I/O, milliseconds
    │       ├── integration/  # real Postgres, Redis and ClickHouse from compose
    │       └── e2e/          # the whole pipeline: payload -> ClickHouse -> the stats API
    ├── web/                  # the React dashboard; design in frontend.md
    │   ├── package.json      # pnpm, exact versions; scripts dev, build, build:dist, preview, typecheck, lint, format, test, test:e2e, size, lighthouse, api:types
    │   ├── pnpm-workspace.yaml   # written by pnpm: versions excused from its one-day minimumReleaseAge
    │   ├── pnpm-lock.yaml, index.html, tsconfig{,.app,.node}.json
    │   ├── vite.config.ts    # React, Tailwind, the router plugin, dev and preview proxy /api -> :8000, Vitest
    │   ├── .oxlintrc.jsonc, .oxfmtrc.json  # oxlint's rules and oxfmt's options
    │   ├── steiger.config.ts # the Feature-Sliced Design checks `lint` runs
    │   ├── knip.json         # unused files and exports: `pnpm dlx knip`
    │   ├── playwright.config.ts  # starts e2e/resend-stub.ts on :3101, the api, the worker (a dummy key, RESEND_BASE_URL at the stub) and `vite preview` on :3000
    │   ├── lighthouserc.mjs  # Lighthouse CI for `pnpm lighthouse`
    │   ├── scripts/          # see below
    │   ├── Dockerfile        # the mieru-web image: dist/ and the install script, on busybox
    │   ├── deploy/           # install.sh: install-web, which deploy.sh runs into /opt/mieru/web; install.test.sh <image>
    │   ├── components.json   # shadcn config
    │   ├── public/           # favicon.svg, theme-init.js
    │   ├── src/              # Feature-Sliced Design layers, top to bottom (frontend.md "Code layout")
    │   │   ├── app/
    │   │   │   ├── main.tsx, router.tsx, styles.css  # providers; createAppRouter, sessionExpired; Tailwind and the design tokens
    │   │   │   ├── routeTree.gen.ts  # generated by the router plugin; never edit
    │   │   │   ├── routes/   # file-based routes: __root.tsx, login.tsx, _app.tsx, _app/sites/$siteId/index.tsx ...
    │   │   │   ├── fonts/    # Geist and Geist Mono, variable Latin woff2, and their OFL.txt
    │   │   │   ├── icons/    # favicon-32.png, apple-touch-icon.png: the favicon's PNG fallbacks, linked from index.html
    │   │   │   └── layout/   # AppShell, AccountMenu, AuthLayout, Footer, Logo, SitesMenu, Toaster, ErrorState
    │   │   ├── pages/        # login, register, verify-email, forgot-password, reset-password, sites, new-site, settings, site (the dashboard and the install guide)
    │   │   ├── features/     # logout, resend-verification, theme
    │   │   ├── entities/     # session (meQuery), site (sitesQuery, siteQuery)
    │   │   ├── shared/       # ui/ (shadcn, owned by the repo; FormField, NotFound, ShellSlot), api/ (schema.d.ts, generated; client, errors, result), lib/ (format, cn, newPassword, queryClient, Faro ...)
    │   │   └── test/         # outside the layers: setup, MSW server and handlers, renderApp (render.tsx), renderDashboard (dashboard.ts), faro, media, text, time
    │   └── e2e/              # Playwright journeys (auth, password-reset, onboarding, dashboard, focus .spec.ts), lighthouse.setup.ts, stand.ts (a seeded user and site), resend-stub.ts (Resend's POST /emails in memory, the emails on GET /), outbox.ts (the verify and reset links from the stub)
    └── tracker/              # the tracking script, plain JavaScript
        ├── package.json      # pnpm; scripts build, test, dev; devDependencies terser and Playwright
        ├── src/p.js
        ├── build.mjs         # minify -> dist/p.js, print the gzipped size, fail over budget; copy to ingest/static/
        ├── playwright.config.js
        └── test/             # *.spec.js, helpers.js, server.mjs (fixture pages, POST /api/event), fixtures/
```

`apps/web/scripts/`:
- `size.mjs`: the gzipped budgets of frontend.md "Quality bar", from the build's manifest.
- `precompress.mjs` (+ test): the `.gz` copies of `dist/`.
- `lint-probe.sh`, `format-probe.sh`: the kept rules still fire and the classes still sort; run by hand after an oxlint or oxfmt bump.

**One backend package, four entrypoints.** `ingest`, `api`, `writer` and `worker` share models, config and helpers. One package and one image means one set of dependencies and one build. Each container starts a different module (conventions.md "Names").

**`src/` layout.** Tests import the installed package, not whatever is in the current folder. That removes a whole class of import bugs.
