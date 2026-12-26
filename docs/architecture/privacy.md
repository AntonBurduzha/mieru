# Privacy and visitor identity

> Part of the [system design](README.md).

"Unique visitors" needs some notion of the same person, and the usual answer is a cookie. Mieru uses none, so it needs no consent banner. A daily salted hash still gives usable uniques, at the cost of overcounting them across days.

## The visitor id

```text
visitor_id = BLAKE2b( key = salt_of_the_day,
                      data = site_domain | ip_address | user_agent )  -> 64-bit integer
```

- In code (`mieru.ingest.visitor.visitor_id`): `blake2b(f"{domain}|{ip}|{user_agent}".encode(), key=salt, digest_size=8)`, read as a big-endian unsigned integer to fit ClickHouse's `UInt64`. `domain` is the site's stored, normalized domain, not the one the tracker sent, so `www.Example.com` and `example.com` give the same id.
- The **salt** is 16 random bytes, one per UTC day.
- The same person on the same site on the same day gets the same id, so page views group into visits and count as one visitor.
- The **domain** is in the hash, so one person on two customer sites gets two unrelated ids: no cross-site tracking.
- Once a salt is deleted, nobody, the operator included, can recompute or reverse its ids.

## Salt lifecycle

```mermaid
flowchart LR
    A["Day N<br/>day N+1 salt exists"] --> B["00:00 UTC<br/>ingest uses it"]
    B --> C["Day N+1<br/>day N salt kept for open sessions"]
    C --> D["Day N+2, 00:00<br/>day N salt deleted"]
```

Each salt row carries its date, and `ingest` picks the salt by the server clock's UTC date when the event arrives. Tomorrow's salt exists well before midnight, so the day change has no race.

**The worker** runs `services.salts.rotate_salts` at startup and every full UTC hour: it creates tomorrow's salt if missing and deletes every salt dated before yesterday. The 00:00 run on day N+2 deletes the day N salt, 48 hours after it came into use; a daily job would let salts live longer. A failed run logs `job_failed` and is retried the next hour, so an outage at midnight keeps the old salt an hour longer. Without Postgres at startup the worker exits and Docker restarts it.

**Ingest creates salts too**, so it works before the worker ever ran, and a stopped worker can't stop collection. At startup and on every 30-second cache refresh, `services.salts.ensure_salts` inserts today's and tomorrow's salt when missing (`INSERT ... ON CONFLICT (day) DO NOTHING`), then reads yesterday's, today's and tomorrow's into memory. Racing replicas keep the first salt written. If today's salt is still missing, the event is dropped as `no_salt`.

## Sessions across midnight

At 00:00 the visitor's id changes. So as not to split every open session, `ingest` also computes the id under yesterday's salt and sends both, as `vid` and `pvid`. The writer looks for a session under today's id, then yesterday's; one found under yesterday's moves to today's key and the old key is deleted ([write-path.md](write-path.md), "What `writer` does per batch"). The event keeps today's id in ClickHouse. Without yesterday's salt (a fresh install), `pvid` is empty and a session open at midnight is split.

```mermaid
stateDiagram-v2
    [*] --> Active: first event
    Active --> Active: next event within 30 min
    Active --> Ended: 30 min gap
    Ended --> [*]
```

The gap is measured on event time; the Redis record expires 2 hours after its last write.

## What is stored where

| Data | `ingest` memory | Redis | ClickHouse | Logs |
|---|---|---|---|---|
| IP address | For one request | Never | Never | Never |
| User agent string | For one request | About 1 s (in the stream) | Never (only browser, OS, device) | Never |
| Visitor id (daily hash) | Yes | About 1 s (in the stream), up to 2 h after the visit's last event (session key) | Yes | Never |
| Country | Yes | Yes | Yes | Never |

**A dashboard user's IP** feeds the login, registration and password reset limiters (`rl:login`, `rl:register`, `rl:reset`, `rl:reset-confirm`), so one client can't try a password on many emails, flood inboxes with links or guess reset links. `mieru.api.deps.client_key` reduces it to the first 16 hex characters of its SHA-256; only that goes into the keys, which expire within the hour. An unsalted IPv4 hash can be brute-forced, so this hides the IP rather than securing it: accepted for an hour-long key of a dashboard user, never for a visitor.

## Known limits, accepted

- The same person on two days is two visitors, so a 30-day "unique visitors" is really the sum of daily uniques. Plausible has the same limit.
- Two devices are two visitors.
- People behind one office network with identical browsers merge into one visitor.
- Anyone can post fake events for any domain, as with all script-based analytics. Rate limits and bot filters bound the damage.
- The only hop in front of `ingest` is Mieru's own Caddy, with no access log for the ingest domain. DNS is at Cloudflare in DNS-only mode, so Cloudflare never sees a request. The hosting provider sees network metadata.
