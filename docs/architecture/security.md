# Security

> Part of the [system design](README.md). What is protected and from whom. The rules that put the controls in place: [conventions.md](../conventions.md), "Security and privacy". Visitor privacy: [privacy.md](privacy.md).

Privacy is the product's main promise, so it gets tests like any other feature.

## Assets, actors and threats

| Asset | Why it matters |
|---|---|
| Visitor privacy (IP addresses, linking visits across days or sites) | The product promise; a leak breaks trust and the law |
| Customer accounts and their stats | Other people's business data |
| Session tokens, API keys, service keys, the server's SSH key | Each one hands over someone's powers |
| Ingest availability | Events missed during an outage are lost for good |
| The operator's bill | Abuse can make a cheap server expensive (disk, egress, emails) |

| Actor | Can | Wants |
|---|---|---|
| Anonymous internet user | Call ingest, auth endpoints, shared links | Spam stats, fake traffic, take over accounts |
| Registered user | Everything in their own org | Another org's data, more than their limits |
| Compromised dependency or CI | Run code at build or run time | Secrets, a foothold |
| AI agent with a bad instruction | Edit files, run commands | (by accident) leak `.env`, delete data, weaken tests |

| Threat | Example | Control |
|---|---|---|
| Spoofing | Fake events for someone's domain | Only registered sites count; per-site rate limit |
| Tampering | Editing another org's site | Org scope in every repository function |
| Information disclosure | Another org's stats; an IP in a log | Membership check, `site_id` from the server; no IP logging |
| Denial of service | Event flood; an expensive query; login brute force | Rate limits; backpressure drops; ClickHouse query limits; login limiter |
| Elevation of privilege | A member acting as owner; an agent running destructive commands | Roles checked in services; Claude Code deny rules and `protect.sh` |

## Traces

Some OpenTelemetry instrumentations record `client.address`, `url.path` or `url.query` by default, and FastAPI's built-in telemetry turns on once a tracer provider is installed. So the apps use no such package, turn FastAPI's off and make their own spans ([observability.md](observability.md), "The apps' telemetry"). An HTTP span holds only `http.request.method`, `http.route` (the template, never the raw path) and `http.response.status_code`. No span records an exception, whose message could hold a request's values.

`tests/integration/ingest/test_telemetry.py` sends an event with a distinctive IP, user agent, referrer and query string and finds none of them in any span. The privacy test (`tests/e2e/test_privacy.py`) searches every span of the ingest and api requests it makes, a login and `/api/v1/me` among them, for its probe IP and user agent.

## After the MVP

- **Account deletion:** `DELETE /api/v1/me` removes the user and their sole-member orgs and sites from Postgres, queues a ClickHouse delete for their events and sessions, and cancels any subscription. The UI says analytics data is gone within 24 hours.
- **API tokens and OAuth for MCP** ([api.md](api.md), "MCP"): new assets, each handing over its user's read access to stats. Tokens are read-only, shown once, stored as hashes and revocable at once; OAuth gets its own review of redirect URIs, PKCE and token lifetimes.
