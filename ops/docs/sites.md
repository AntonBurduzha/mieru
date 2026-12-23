# Sites and traffic

Users add their sites in the dashboard ("Add a site"), which shows the snippet and turns green once an event arrives. This guide is for doing it from the server, and for checking the traffic itself.

## Create a site from the server

In the running `api` container, on the server:

```bash
docker compose -f compose.prod.yaml exec api python -m mieru.tools.create_site \
  --org-name <name> --domain <domain> --timezone Europe/Kyiv
# site_id=1 organization_id=<uuid> domain=<domain>
```

- The domain is stored lowercase, without a leading `www.`. `--timezone` is an IANA name, `UTC` by default.
- For another site of the same organization, pass `--org-id <uuid>` instead of `--org-name`.
- For a user who signed up, pass their personal organization's id. In `psql`: `SELECT o.id, o.name FROM organizations o JOIN memberships m ON m.organization_id = o.id JOIN users u ON u.id = m.user_id WHERE u.email = '<email>'`.
- On an error it writes nothing and exits 1 with `conflict` (the domain is taken), `not_found` (no such organization) or `validation_failed` (an unknown timezone).

The sites that exist:

```bash
docker compose -f compose.prod.yaml exec postgres psql -U mieru -d mieru -c 'SELECT id, domain, timezone, status FROM sites'
```

**Sign-up in production doesn't work yet.** It answers `500` because there is no email sender (the dev outbox can't write inside the image), but the user row is saved first, so each attempt leaves an unverified account: `SELECT id, created_at, email_verified_at FROM users`.

## Install the script

In every page's `<head>`, with the domain exactly as the site has it:

```html
<script>window.mieru=window.mieru||function(){(mieru.q=mieru.q||[]).push(arguments)}</script>
<script defer data-domain="<domain>" src="https://in.<mieru domain>/js/p.js"></script>
```

- The first line is optional: it queues `mieru(...)` calls made before the script loads.
- A site with a Content-Security-Policy needs `https://in.<mieru domain>` in both `script-src` and `connect-src`.
- The script sends nothing from an automated browser or a `file:` page. To keep your own visits out, run `localStorage.mieru_ignore = 'true'` in the site's console.

## Check that events arrive

Open a page of the site in a normal browser window. DevTools, Network shows `p.js`, then `POST /api/event` with `202`. Within a few seconds the event is in ClickHouse:

```bash
docker compose -f compose.prod.yaml exec clickhouse sh -c \
  'clickhouse-client -u mieru --password "$CLICKHOUSE_PASSWORD" -q "SELECT timestamp, name, hostname, pathname FROM mieru.events WHERE site_id = <site_id> ORDER BY timestamp DESC LIMIT 5"'
```

Nothing arrives? See [troubleshooting.md, "Events"](troubleshooting.md#events).

**What ingest turned away.** Each ingest logs a count a minute while traffic comes in:

```bash
docker compose -f compose.prod.yaml logs --since 10m ingest-1 ingest-2 | grep -E 'events_counted|redis_unavailable|fallback_'
```

`events_counted` gives `accepted` and the drops by reason, per container: add the two up. `redis_unavailable` and the `fallback_*` lines trace a Redis outage, during which ingest holds events in memory.

## Refresh the referrer spam list

`apps/backend/src/mieru/ingest/referrer_spam.txt` is Matomo's public-domain [spam list](https://github.com/matomo-org/referrer-spam-list), pinned at the commit its first line names. Refresh it a few times a year in a normal pull request. On the Mac:

```bash
SHA=$(gh api repos/matomo-org/referrer-spam-list/commits/master --jq .sha)
{ echo "# matomo-org/referrer-spam-list spammers.txt at $SHA (public domain)"
  curl -fsSL "https://raw.githubusercontent.com/matomo-org/referrer-spam-list/$SHA/spammers.txt"
} > apps/backend/src/mieru/ingest/referrer_spam.txt
uv run --directory apps/backend pytest tests/unit/ingest/test_bots.py
```

Each ingest reads it at startup: its `startup_complete` line logs `spam_domains`.

## The country database

Ingest sets each event's country from DB-IP's free "IP to Country Lite" file. CI downloads the current month's file before every image build, so each deploy brings a fresh one, and a monthly Dependabot PR covers a month without merges. Nothing to do on the server.

Which file each ingest loaded:

```bash
docker compose -f compose.prod.yaml logs ingest-1 ingest-2 | grep -E 'startup_complete|geoip_unavailable'
```

`startup_complete` logs `geoip` as the file's build date. The data is under CC BY 4.0, so the dashboard's countries panel and the root README credit "IP Geolocation by DB-IP".
