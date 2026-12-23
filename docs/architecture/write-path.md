# Write path: from page view to ClickHouse

> Part of the [system design](README.md).

`ingest` and the api are two services from one codebase, so collection stays up when the dashboard breaks. Work that needs the visitor's IP (visitor id, country) happens in `ingest`, which the IP never leaves. Slow work (user agent parsing, sessions) happens in `writer`, off the request path.

```mermaid
sequenceDiagram
    autonumber
    participant S as Tracking script
    participant I as ingest
    participant R as Redis
    participant W as writer
    participant C as ClickHouse

    S->>I: POST /api/event (text/plain JSON)
    I->>I: validate, look up site in memory, bot filter
    I->>I: visitor_id = hash(salt, domain, IP, user agent), country from IP
    Note over I: The IP is discarded here and never leaves this process
    I->>R: pipeline: INCR + EXPIRE the site's rate-limit counter
    I->>R: XADD the event to the stream (only if under the limit)
    I-->>S: 202 Accepted
    loop every 1 s or 5,000 events
        W->>R: read next batch (consumer group)
        W->>W: parse user agent, classify traffic source
        W->>R: read the batch's session records (one pipeline)
        W->>W: assign sessions
        W->>C: INSERT batch with dedup token
        C-->>W: ok
        W->>R: MULTI: store session records, acknowledge and delete entries
    end
    Note over C: A materialized view updates the sessions table on each insert
```

## What `ingest` does per request

In order. The cheap rejections come first.

1. **Parse and validate** the body: event name up to 120 characters, URL up to 2,000, at most 30 properties, body at most 8 KB (every limit: [conventions.md](../conventions.md), "Ingest, the public edge"). The route reads the raw bytes whatever the content type, stops once the body is over 8 KB, and validates them with `mieru.ingest.pipeline.IngestEvent.model_validate_json`. Not a FastAPI body parameter: that parses JSON only for `application/json`, which would cost a CORS preflight before every event. A malformed body gets `400 invalid_event`, and the error never echoes the input.
2. **Site lookup** in an in-process dictionary of every site, keyed by normalized domain (`mieru.ingest.site_cache`). An unknown domain is a dictionary miss, so a flood for fake domains never reaches Postgres, and collection goes on while Postgres is down. Memory grows with the number of sites.
3. **Site status**: `blocked` and `over_quota` sites are dropped. Nothing sets `over_quota` yet: usage limits come *(after MVP)*.
4. **Bot filter**, in memory (`mieru.ingest.bots`). An empty user agent, or one matching `BOT_PATTERN` (a case-insensitive token regex: `(?<!cu)bot`, so Cubot phones count, `crawl`, `spider`, `headless`, `curl/`, `python-requests` and the like), is dropped as `bot`. No user-agent library: rules take microseconds, and a new crawler needs a code change. A referrer whose host (without one leading `www.`) or any parent domain is on the spam list is dropped as `spam_referrer`. The list is Matomo's public-domain `spammers.txt` (about 2,400 domains), vendored as `mieru/ingest/referrer_spam.txt` at a pinned commit, shipped in the wheel, read once per process, and refreshed by hand ([ops/docs/sites.md](../../ops/docs/sites.md), "Refresh the referrer spam list"). An unknown site is reported before a bot, and a bot before `no_salt`.
5. **Visitor id**: a keyed hash over domain, IP and user agent under today's salt, plus the same hash under yesterday's ([privacy.md](privacy.md)). No salt for today drops the event as `no_salt`. The IP is the one Caddy saw on the TCP connection, passed in an `X-Real-IP` header Caddy sets itself; without it (a local run with no Caddy) it is the TCP peer. `X-Forwarded-For` and `Forwarded` are never read, and in production uvicorn runs with `--no-proxy-headers`.
6. **Country** (`mieru.ingest.geo.Geo.country`): a lookup in DB-IP's free "IP to Country Lite" file (CC BY 4.0, so the dashboard credits DB-IP; 8.5 MB), memory-mapped and read by `maxminddb`'s C extension in about 3 µs. Local, so no third party sees the IP; unlike MaxMind GeoLite2, it needs no licence key. An IPv4-mapped IPv6 address is looked up as IPv4. No record (private, loopback, a documentation range), a string that isn't an address, or a code that isn't two letters gives `ZZ`; the lookup never raises or logs. Only kept events pay for it, after the salt check. Country only: a city database is many times larger, in every ingest container.
7. **Discard the IP.**
8. **Two Redis calls, no script** (`mieru.ingest.delivery.Delivery.send`). First, in memory: a stream over the high-water mark drops the event as `backpressure`, and a non-empty fallback queue (Redis failed a moment ago) takes it (see "Buffering and backpressure"). Then a pipeline without `MULTI` runs `INCR rl:{site_id}:{minute}` (UTC minute) and `EXPIRE … 120 NX`. Over the site's `rate_limit_per_min`, the event is dropped as `rate_limited`; otherwise `XADD` appends it to the stream. No Lua script: nothing hand-written to test, version and load, for an extra round trip well under a millisecond. Not being atomic lets a few extra events in at the limit, and the fixed window allows up to twice the limit across a minute's edge.
9. **Answer `202`**, also for a dropped event, which gets an `X-Mieru-Dropped: <reason>` header. Every outcome is counted in memory (`mieru.ingest.counters`): kept and held events as accepted, drops by reason. The counts are logged as `events_counted` every 60 s and at shutdown, then reset, and the same place feeds the OpenTelemetry counters `mieru.ingest.accepted` and `mieru.ingest.dropped` (by reason) behind the dashboard and the drops alert ([observability.md](observability.md)). The log line stays for when the Alloy path to Grafana is down. A crash loses up to a minute of counts.

Nothing in this list waits on Postgres or ClickHouse. If both are down, ingest keeps accepting.

**The country file.** At startup ingest opens `GEOIP_DB_PATH` (default `data/dbip-country-lite.mmdb` from the working directory: `/app` in the image). `ops/fetch-geoip.sh` downloads it before each image build (which fails while db-ip.com is down) and for a local run. The image carries it, so a rollback brings its own file; the data is as fresh as the last build. `startup_complete` logs `geoip`, the file's build date. A missing file, or one that isn't a MaxMind DB, logs `geoip_unavailable`, and ingest serves anyway with every country `ZZ`. A file corrupt further in logs nothing and gives `ZZ` everywhere; CI's smoke step (a lookup of `8.8.8.8` in the image) keeps it out of a published image.

**The caches.** Steps 2 and 5 read two in-process caches: every site, and the salts of yesterday, today and tomorrow. Before serving, `ingest` loads both from Postgres (`mieru.ingest.refresh.refresh_once`), creating today's and tomorrow's salts when missing. Without Postgres, startup fails and Docker restarts the container (`compose.prod.yaml` starts ingest after a healthy Postgres): empty caches would answer every event `202` with `unknown_site`, a silent loss. So no new ingest container starts while Postgres is down.

A background task (`mieru.ingest.refresh.refresh_forever`) reloads both every 30 s. A failed reload logs `cache_refresh_failed` with the error type and keeps the old caches, so a Postgres outage stops collection only when the cached salts run out, past tomorrow (every event then drops as `no_salt`). Every second it also reads `sites:version`, a counter the api raises with `INCR` after each committed site change, and reloads the site cache when the value moves, logging `sites_reloaded` with the number of sites. A site change therefore counts within about a second, or within 30 s if the key can't be read, which logs `sites_version_unavailable` with the error type once per run of failed reads. A counter, not pub/sub, because a replica that restarts or loses Redis can't miss it.

## What `writer` does per batch

1. **Read** up to 5,000 entries from the stream as a member of a consumer group, which tracks the entries handed out and acknowledged.
2. **Parse the user agent** into browser, OS and device type (`mieru.writer.useragent.parse_user_agent`): ordered, case-sensitive token rules, first match wins, so Edge is checked before the Chrome and Safari tokens its string also holds. Browsers: Edge, Opera, Samsung Internet, Yandex Browser, Vivaldi, the Facebook and Instagram in-app browsers, Firefox, Chrome, Safari, else `Other`. OS: Windows, iOS, macOS, Android, ChromeOS, Linux, else `Other`. Device: `tablet` (an iPad, `Tablet`, a Kindle, or Android without `Mobi`), `mobile`, else `desktop`. No ua-parser: the dashboard shows family names only. The rules take microseconds, so no cache keeps raw user agents in memory. A new browser shows as `Other`, or as the engine it copies (Brave is Chrome), until a rule is added.
3. **Classify the source** (`mieru.writer.sources.classify_source`). The UTM tags are the first `utm_source`, `utm_medium` and `utm_campaign` in the URL's query, stripped, `""` when absent. The source is a non-empty `utm_source` as written; else the referrer's host without one `www.`, named from `KNOWN_SOURCES` (the host or any parent domain: `l.facebook.com` is Facebook) or as Google (`google.<tld>`, `google.co.<cc>`, `google.com.<cc>`), else the host itself (`news.example`). No referrer, one that isn't a URL, or the page's own host is `Direct`.
4. **Assign the session** (`mieru.writer.sessions.assign_sessions`, pure). Every `sess:{site_id}:{visitor_id}` key the batch may need, under today's id and yesterday's (`pvid`), is read in one pipeline. For each event in stream order, the candidate is the record under today's id, else yesterday's ([privacy.md](privacy.md), "Sessions across midnight"). The event joins it when `ts - last < 30 min` (event time), copying its id, start and first-touch attributes: source, referrer, UTM tags, country, device, browser and OS. Otherwise it starts a session. A new session's id is 63 bits of a BLAKE2b hash of its first entry's stream id (`mieru.writer.sessions.session_id`). The records are written only in step 6, each with a fresh 2-hour expiry, four times the gap. Testing event time, not key expiry, keeps sessions right while the writer lags or replays a backlog. A writer more than 90 minutes behind still splits the sessions open when it fell behind.
5. **Insert** the batch into ClickHouse in one statement. A materialized view folds it into `sessions` (`AggregatingMergeTree`): append-only and replayable, at the cost that reads group by session id ([data-model.md](data-model.md)).
6. **Acknowledge** the entries and delete them from the stream, in the `MULTI` that stores the session records. Adding the batch's per-organization counts to monthly usage counters comes *(after MVP)*.

The raw user agent sits in the stream for about a second and is not stored in ClickHouse.

**Running it.** `python -m mieru.writer` reads as consumer `writer-1` of group `writers` (`mieru.writer.consumer`):
- **The group.** At startup `ensure_group` runs `XGROUP CREATE events writers 0 MKSTREAM`, so entries written before the writer's first start are read too. If Redis can't be reached, the process exits 1 and Docker restarts it. A later `NOGROUP` reply (the stream was deleted) creates the group again.
- **A batch.** Each cycle first reads the consumer's own pending entries (id `0`), never topped up, so a retried batch is the same batch. With none pending, it reads new entries (`>`) until it holds `WRITER_BATCH_MAX` (5,000) or `WRITER_FLUSH_MS` (1,000) has passed since the first arrived. No blocking read waits over 1 s, under the Redis client's 2 s socket timeout, so a stop is seen within a second.
- **Rows.** The pure steps `mieru.writer.batch.build_batch` and `mieru.writer.enrich.to_row` turn entries into `EventRow`s: host and path from the URL, the timestamp from `ts`, steps 2 and 3, the country from `cc`, and no `ua` or `org_id`. Each row holds placeholders for the session (`session_id` `0`, `session_start` its own time) until step 4 replaces them; `Batch.events` keeps each row with its stream id and `pvid`. An entry that doesn't parse is acknowledged, deleted and logged as `entry_invalid` with its id and error type, so it can't block the stream. No dead-letter stream: it would keep the raw user agent in Redis.
- **Insert, then acknowledge.** One `INSERT` per batch (`mieru.writer.inserter.insert_rows`) carries the dedup token. Then one `MULTI` holds the session records (`HSET` and `EXPIRE … 7200` per session the batch wrote to, `DEL` for yesterday's keys whose sessions moved) and `XACK` and `XDEL` of every id. The cycle logs `batch_inserted` with `rows`, `invalid`, `new_sessions` and `ms`.
- **The crash test.** With `WRITER_TEST_CRASH_AFTER_INSERT=true` (refused when `ENV=prod`) the writer logs `crash_after_insert` right after its first insert and sends itself `SIGKILL`.
- **Failure.** A failed cycle acknowledges nothing, logs `batch_failed` with the error type and `retry_in_s`, and waits 1, 2, 4 ... up to 30 s before retrying.
- **Stop.** SIGTERM or SIGINT stops the collecting. The writer stores and acknowledges what it holds, closes its clients, logs `shutdown_complete` and exits 0. A stop during a backoff pause ends the pause, and the batch stays pending for the next start.

## Buffering and backpressure

The Redis stream is the shock absorber between spiky input and a database that wants steady batches. It survives deploys, all ingest containers share it, and it absorbs ClickHouse downtime. Kafka is too heavy to operate at 20 events a second; ClickHouse async inserts leave no place to enrich events and assign sessions.

- **Normal:** the stream holds under a second of events.
- **ClickHouse slow or down:** the writer retries its batch with backoff while entries pile up in Redis. The 200,000-entry limit is hours of buffer at the expected load, about three minutes at the peak test rate.
- **Stream over the limit:** a background task in `ingest` (`Delivery.run`) reads `XLEN events` once a second. While the last reading is over `STREAM_HIGH_WATER` (200,000), new events are dropped as `backpressure` without a Redis call: an explicit, counted drop instead of Redis running out of memory or trimming unprocessed entries, and a `202` rather than a `503`, because the script can't usefully retry. The mark can be overshot by up to a second of traffic. If Redis can't answer, the last reading stays.
- **Redis unreachable:** the first event whose Redis call fails logs `redis_unavailable` with the error type and goes into a bounded in-process FIFO queue (`INGEST_FALLBACK_QUEUE`, 10,000). While the queue holds anything, new events join its end without touching Redis, so no request waits out the 2 s socket timeout and the stream keeps post order. Held events skip the rate limit and count as accepted. A full queue drops the event as `redis_unavailable` and logs `fallback_full` once per outage. The same background task writes held events back, oldest first, 500 per `MULTI`, every second; a batch leaves the queue only after `EXEC` succeeds, and `fallback_drained` logs the count once it is empty. At shutdown a last drain gets 5 s. The background drain is shielded from the cancel and the last drain waits for it, so a stop can't write a batch twice. When the 5 s run out, both drains stop before Redis closes, and what is left is logged as `fallback_lost`.
  - **Cost:** a crash loses what is held (at most 10,000 events), and a reply lost after `EXEC` writes the batch twice, which the dedup token can't catch (the stream ids differ).

## Delivery guarantees

The pipeline is **at-least-once**, because losing data is worse than rare duplicates: an entry is deleted from the stream only after ClickHouse confirms the insert. The one failure that causes a repeat is "insert succeeded, acknowledgement did not" (the writer crashes in between).

On restart the writer re-reads its unacknowledged entries, the same batch, and sends it with `insert_deduplication_token` set to `<first stream id>:<last stream id>`. ClickHouse ignores a batch it already stored, within the table's window of the last 1,000 blocks. The same rows under two different tokens are stored twice, so two batches with identical rows both count.

**Sessions on a retry.** Records are read before the insert and written only in the `MULTI` that acknowledges the batch, and new session ids derive from stream ids. A retry therefore reads the same records, gets the same ids and builds the same rows, and Redis never holds a session id that ClickHouse doesn't. With random ids or records written before the insert, a crash after the insert would split a session between ClickHouse's ids and Redis's. The `sessions` table is protected by its own deduplication window: ClickHouse passes a retried block to the materialized view, and the target table's window drops it ([data-model.md](data-model.md)).

**The writer crash test** (`tests/integration/writer/test_main.py`) proves the whole path. A writer with the crash flag dies after inserting two visitors' batch; the restarted writer inserts it again under the same token. `events` and `sessions` hold each row once, page views aren't doubled, the records match ClickHouse's ids, and a later event joins its visitor's session. A SIGKILL in the middle of an insert loses nothing either: the batch stays pending, and the token makes the retry a no-op.
