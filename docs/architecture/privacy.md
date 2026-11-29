# Privacy and visitor identity

> Part of the [system design](README.md).

**The problem:** "unique visitors" needs some notion of the same person, and the usual answer is a cookie. Mieru uses none.

**The recipe** (Plausible's approach):

```text
visitor_id = BLAKE2b( key = salt_of_the_day,
                      data = site_domain | ip_address | user_agent )  -> 64-bit integer
```

- As built (`mieru.ingest.visitor.visitor_id`): `blake2b(f"{domain}|{ip}|{user_agent}".encode(), key=salt, digest_size=8)`, read as a big-endian unsigned integer, so it fits ClickHouse's `UInt64`. The `domain` is the site's stored, normalized domain, not the one the tracker sent, so `www.Example.com` and `example.com` give the same id.
- The **salt** is 16 random bytes, different for each UTC day.
- The same person on the same site on the same day gets the same id, so page views can be grouped into visits and counted as one visitor.
- The **domain** is in the hash, so the same person on two customer sites gets two unrelated ids. No cross-site tracking is possible.
- When a salt is deleted, nobody (including me) can recompute or reverse the ids made with it.

**Salt lifecycle**

```mermaid
flowchart LR
    A["Day N, by 23:00 UTC<br/>the salt for day N+1 exists"] --> B["00:00 UTC<br/>ingest uses the day N+1 salt"]
    B --> C["Day N+1<br/>day N salt is kept only to continue open sessions"]
    C --> D["Day N+2, 00:00 UTC<br/>the worker deletes the day N salt"]
```

Each salt row is stored with the date it belongs to, and `ingest` picks the salt by the UTC date of the server's clock when the event arrives. Tomorrow's salt exists well before midnight, so there is no race when the day changes.

The `worker` (`python -m mieru.worker`) runs `services.salts.rotate_salts` at startup and at every full UTC hour ([decision 43](decisions.md)). Each run creates tomorrow's salt if it's missing and deletes every salt dated before yesterday, so only yesterday's, today's and tomorrow's remain. The run at 00:00 on day N+2 therefore deletes the day N salt, 48 hours after it came into use. A failed run logs `job_failed` and is retried at the next hour, so a Postgres outage at midnight keeps the old salt up to an hour longer. Without Postgres at startup, the worker exits and Docker restarts it.

`ingest` also creates salts itself: at startup and on every 30-second cache refresh, `services.salts.ensure_salts` inserts today's and tomorrow's salt when they're missing, then reads yesterday's, today's and tomorrow's into memory. Events are then counted even while the worker is down ([decision 40](decisions.md)), and the worker's own insert is usually a no-op. The insert is `INSERT ... ON CONFLICT (day) DO NOTHING` followed by a read, so two replicas that race keep the first salt written and end up with the same one. If today's salt is still missing, the event is dropped as `no_salt`.

**Sessions across midnight.** At 00:00 the visitor's id changes. To avoid cutting every open session in two, `ingest` also computes the id under yesterday's salt and sends both, as `vid` and `pvid`. The writer looks for a live session under today's id, then yesterday's. A session found under yesterday's id moves to today's key, and the key with yesterday's id is deleted, so Redis holds one record per session ([write-path.md](write-path.md), step 4). The event keeps today's id in ClickHouse; only its session continues. When yesterday's salt is missing (a fresh install), `pvid` is empty, and a session open at midnight is split.

```mermaid
stateDiagram-v2
    [*] --> Active: first event creates a session
    Active --> Active: event within 30 min, timer resets
    Active --> Expired: 30 min with no events
    Expired --> [*]
```

**What is stored where**

| Data | `ingest` memory | Redis | ClickHouse | Logs |
|---|---|---|---|---|
| IP address | For one request | Never | Never | Never |
| User agent string | For one request | About 1 s (in the stream) | Never (only browser, OS, device) | Never |
| Visitor id (daily hash) | Yes | About 1 s (in the stream), up to 2 h after the visit's last event (session key) | Yes | Never |
| Country | Yes | Yes | Yes | Never |

**Known limits, accepted**

- The same person on two days counts as two visitors, so a 30-day "unique visitors" number is really "sum of daily uniques for returning visitors". Plausible has the same limit and documents it.
- Two devices are two visitors.
- People behind one office network with identical browsers merge into one visitor.
- Anyone can post fake events for any domain. This is true of all script-based analytics. Rate limits and bot filters bound the damage.
- The only hop in front of `ingest` is my own Caddy, with no access log for the ingest domain. DNS is at Cloudflare in DNS-only mode, so Cloudflare never sees a request. The hosting provider can see network metadata, as with any host.
