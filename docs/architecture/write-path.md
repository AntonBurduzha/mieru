# Write path: from page view to ClickHouse

> Part of the [system design](README.md).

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
        W->>R: MULTI: store session records, acknowledge and delete entries; add to usage counters
    end
    Note over C: A materialized view updates the sessions table on each insert
```

## What `ingest` does per request

In order. The cheap rejections come first.

1. **Parse and validate** the body: event name up to 120 characters, URL up to 2,000, at most 30 properties, body at most 8 KB (every limit: [conventions.md](../conventions.md) section 7.2). The route reads the raw bytes whatever the content type, because the tracker sends `text/plain`, and stops reading once the body is over 8 KB. A Pydantic model (`mieru.ingest.pipeline.IngestEvent`) validates them. A malformed body gets `400 invalid_event`, and the error never echoes the input.
2. **Site lookup** in an in-process dictionary that holds every site, keyed by normalized domain (`mieru.ingest.site_cache`). An unknown domain is a dictionary miss, so a flood for a fake domain never reaches Postgres ([decision 38](decisions.md)).
3. **Site status**: `blocked` and `over_quota` sites are dropped here.
4. **Bot filter**, in memory (`mieru.ingest.bots`). An empty user agent, or one with a crawler, headless-browser or HTTP-library token (`BOT_PATTERN`: `bot` but not `cubot`, `crawl`, `spider`, `headless`, `curl/`, `python-requests` and the like) is dropped as `bot`. A referrer whose host, or any parent domain of it, is on the spam list is dropped as `spam_referrer`. The list is Matomo's public-domain `spammers.txt`, vendored as `referrer_spam.txt` at a pinned commit and read once per process ([decisions 47 and 48](decisions.md)). An unknown site is reported before a bot, and a bot before `no_salt`.
5. **Visitor id**: a keyed hash over domain, IP and user agent, under today's salt, plus the same hash under yesterday's salt ([privacy.md](privacy.md)). No salt for today drops the event as `no_salt`. The IP is the one Caddy saw on the TCP connection, passed to `ingest` in an `X-Real-IP` header that Caddy sets itself. Without that header (a local run with no Caddy) it is the TCP peer. `X-Forwarded-For` and `Forwarded` are never read, and in production uvicorn runs with `--no-proxy-headers` so it doesn't rewrite the peer from them.
6. **Country** (`mieru.ingest.geo.Geo.country`): a lookup in DB-IP's free "IP to Country Lite" file (8.5 MB), memory-mapped and read by `maxminddb`'s C extension in about 3 µs ([decision 51](decisions.md)). An IPv4-mapped IPv6 address is looked up as IPv4. An address with no record (private, loopback, a documentation range), a string that isn't an address, or a code that isn't two letters gives `ZZ`; the lookup never raises and never logs. Only kept events pay for it, after the salt check. Country only; city is a stretch goal because that database is many times larger and is loaded by every ingest container.
7. **Discard the IP.**
8. **Two Redis calls, no script** (`mieru.ingest.delivery.Delivery.send`). Before any call, two checks in memory: a stream over the high-water mark drops the event as `backpressure`, and a non-empty fallback queue means Redis failed a moment ago, so the event joins the queue (see "Buffering and backpressure"). Then a pipeline without `MULTI` increments the site's counter for the UTC minute and sets its expiry (`INCR rl:{site_id}:{minute}`, `EXPIRE … 120 NX`). If the count is over the site's `rate_limit_per_min`, the event is dropped as `rate_limited`. Otherwise `XADD` appends it to the stream. The extra round trip on the internal network costs well under a millisecond. The check and the append are not atomic, so a few extra events can get in right at the limit, which does not matter for a rate limit ([decision 23](decisions.md)). The window is fixed, so across a minute's edge a site can get up to twice its limit.
9. **Answer `202`.** If the event was dropped at any step, the answer is still `202`, with an `X-Mieru-Dropped: <reason>` header. Every outcome is counted in memory (`mieru.ingest.counters`): kept and held events as accepted, drops by reason. The counts are logged as `events_counted` every 60 s and at shutdown, then reset ([decision 50](decisions.md), [observability.md](observability.md)).

Nothing in this list waits on Postgres or ClickHouse. If both are down, ingest keeps accepting.

**The country file.** At startup ingest opens `GEOIP_DB_PATH` (default `data/dbip-country-lite.mmdb` from the working directory: `/app` in the image, which carries the file; `ops/fetch-geoip.sh` downloads it for a local run). `startup_complete` logs `geoip`, the file's build date. A missing file, or one that isn't a MaxMind DB, logs `geoip_unavailable`, and ingest serves anyway with every country `ZZ`: events never need the country. A file that opens but is corrupt further in logs nothing, and every lookup gives `ZZ`; CI's smoke step (a lookup of `8.8.8.8` in the image) keeps such a file out of a published image.

**The caches.** Steps 2 and 5 read two in-process caches: every site, and the salts of yesterday, today and tomorrow. Before it serves, `ingest` loads both from Postgres (`mieru.ingest.refresh.refresh_once`), creating today's and tomorrow's salts when they're missing. If Postgres can't be reached, startup fails and Docker restarts the container ([decision 39](decisions.md)). A background task then reloads both every 30 s. A failed reload logs `cache_refresh_failed` with the error type and keeps the old caches, so a Postgres outage doesn't stop collection until the cached salts run out: they reach only to tomorrow, so past that day every event is dropped as `no_salt`. On top of that, every second it reads `sites:version`, which the api raises after each committed site change, and reloads as soon as the value moves, logging `sites_reloaded` with the number of sites. A new, changed or deleted site therefore counts within about a second, and within 30 s if the key can't be read, which logs `sites_version_unavailable` with the error type once per run of failed reads ([decision 63](decisions.md)).

**Built so far** (T07, T12, T13): every step. `over_quota` is a status nothing sets yet: usage limits come after the MVP.

## What `writer` does per batch

1. **Read** up to 5,000 entries from the stream as a member of a consumer group. A consumer group is Redis's way of tracking which entries have been handed out and which have been acknowledged.
2. **Parse the user agent** into browser, OS and device type (`mieru.writer.useragent.parse_user_agent`): ordered, case-sensitive token rules, the first match winning, so Edge is checked before the Chrome and Safari tokens its string also holds ([decision 52](decisions.md)). Browsers: Edge, Opera, Samsung Internet, Yandex Browser, Vivaldi, the Facebook and Instagram in-app browsers, Firefox, Chrome, Safari, else `Other`. OS: Windows, iOS, macOS, Android, ChromeOS, Linux, else `Other`. Device: `tablet` (an iPad, `Tablet`, a Kindle, or Android without `Mobi`), `mobile`, else `desktop`. The rules take microseconds, so there is no cache, which would keep raw user agents in the writer's memory.
3. **Classify the source** (`mieru.writer.sources.classify_source`, [decision 53](decisions.md)). The UTM tags are the first `utm_source`, `utm_medium` and `utm_campaign` in the URL's query, stripped, `""` when absent. The source is a non-empty `utm_source` as written; else the referrer's host without one `www.`, named from `KNOWN_SOURCES` (the host or any parent domain: `l.facebook.com` is Facebook) or as Google (`google.<tld>`, `google.co.<cc>`, `google.com.<cc>`), else the host itself (`news.example`). No referrer, one that isn't a URL, or the page's own host is `Direct`.
4. **Assign the session** (`mieru.writer.sessions.assign_sessions`, pure). Every `sess:{site_id}:{visitor_id}` key the batch may need, today's id and yesterday's (`pvid`), is read in one pipeline. For each event in stream order, the candidate is the record under today's id, else the one under yesterday's ([privacy.md](privacy.md), "Sessions across midnight"). The event joins it when it comes less than 30 minutes after the session's last event (`ts - last < 30 min`, on event time), and copies its id, its start and its first-touch attributes: source, referrer, UTM tags, country, device, browser and OS. Otherwise it starts a session of its own. A new session's id is 63 bits of a BLAKE2b hash of the stream id of its first entry ([decision 54](decisions.md)). The records are written only in step 6, each with a fresh 2-hour expiry. That is four times the gap, so the expiry only cleans up while the writer is less than 90 minutes behind its stream ([decision 55](decisions.md)).
5. **Insert** the batch into ClickHouse in one statement.
6. **Acknowledge** the entries, delete them from the stream, and add the batch's per-organization counts to the monthly usage counters.

The raw user agent sits in the stream for about a second and is not stored in ClickHouse.

**Built so far** (T08, T13, T14): every step, without the usage counters. `python -m mieru.writer` reads as consumer `writer-1` of group `writers` (`mieru.writer.consumer`):
- **The group.** At startup `ensure_group` runs `XGROUP CREATE events writers 0 MKSTREAM`, so entries that ingest wrote before the writer's first start are read too. If Redis can't be reached, the process exits 1 and Docker restarts it. A `NOGROUP` reply later (the stream was deleted) creates the group again.
- **A batch.** Each cycle first reads the consumer's own pending entries (id `0`) and returns them as they are, never topped up, so a retried batch is the same batch. With none pending, it reads new entries (`>`) until it holds `WRITER_BATCH_MAX` (5,000) or `WRITER_FLUSH_MS` (1,000) has passed since the first one arrived. No blocking read waits longer than 1 s, which keeps it under the Redis client's 2 s socket timeout and lets a stop be seen within a second.
- **Rows.** The pure steps `mieru.writer.batch.build_batch` and `mieru.writer.enrich.to_row` turn entries into `EventRow`s: host and path from the URL, the timestamp from `ts`, steps 2 and 3 (T13), the country from `cc`, and no `ua` or `org_id`. Each row holds its own source and placeholders for the session (`session_id` `0`, `session_start` its own time) until step 4 replaces them: `Batch.events` keeps each row with its stream id and `pvid`. An entry that doesn't parse is acknowledged, deleted and logged as `entry_invalid` with its id and the error type, so it can't block the stream. It isn't moved to a dead-letter stream, which would keep its raw user agent in Redis.
- **Insert, then acknowledge.** One `INSERT` per batch (`mieru.writer.inserter.insert_rows`) carries the dedup token. Then one `MULTI` holds the session records (`HSET` and `EXPIRE … 7200` for each session the batch wrote to, `DEL` for yesterday's keys whose sessions moved), and `XACK` and `XDEL` of every id in the batch. The cycle logs `batch_inserted` with `rows`, `invalid`, `new_sessions` and `ms`.
- **The crash test.** With `WRITER_TEST_CRASH_AFTER_INSERT=true` (refused when `ENV=prod`) the writer logs `crash_after_insert` right after its first insert and sends itself `SIGKILL`, so nothing after the insert runs.
- **Failure.** A failed cycle acknowledges nothing, logs `batch_failed` with the error type and `retry_in_s`, and waits 1, 2, 4 ... up to 30 s before it tries again.
- **Stop.** SIGTERM or SIGINT stops the collecting. The writer stores and acknowledges what it holds, closes its clients, logs `shutdown_complete` and exits 0. A stop during a backoff pause ends the pause, and the batch stays pending for the next start.

## Buffering and backpressure

The stream is the shock absorber between a spiky input and a database that wants steady batches.

- **Normal:** the stream holds under a second of events.
- **ClickHouse slow or down:** the writer retries its batch with backoff. Entries pile up in Redis. At the expected load the 200,000-entry limit is hours of buffer; at the peak test rate it is about three minutes.
- **Stream over the limit:** a background task in `ingest` (`Delivery.run`) reads `XLEN events` once a second. While the last reading is over `STREAM_HIGH_WATER` (200,000), new events are dropped with reason `backpressure`, without a Redis call. This is deliberate: an explicit, counted drop at the door instead of Redis running out of memory or silently trimming unprocessed entries. The mark can be overshot by up to a second of traffic. If Redis can't answer, the last reading stays.
- **Redis unreachable:** the first event whose Redis call fails logs `redis_unavailable` with the error type and goes into a bounded in-process FIFO queue (`INGEST_FALLBACK_QUEUE`, 10,000). From then on, while the queue holds anything, new events join its end without touching Redis: no request waits out the 2 s socket timeout, and the stream keeps post order. Held events skip the rate limit, and they count as accepted. When the queue is full, an event is dropped as `redis_unavailable`, and `fallback_full` is logged once per outage. The same background task writes the held events back, oldest first, 500 per `MULTI`, every second. A batch leaves the queue only after `EXEC` succeeds, and `fallback_drained` logs the count once the queue is empty. At shutdown a last drain gets 5 s, and whatever is still held is logged as `fallback_lost` ([decision 49](decisions.md)). A stop doesn't cut a batch off: the background drain is shielded from the cancel, and the last drain waits for it within the same 5 s, so a stop can't write a batch twice. When the 5 s run out, both drains are stopped before Redis closes, and what is left is `fallback_lost`.
  - **What it costs.** A crash loses what is held (at most 10,000 events). A reply lost after `EXEC` makes the retry write the batch twice; the writer's dedup token doesn't catch that, because the stream ids differ. A held burst isn't rate-limited.

## Delivery guarantees

The pipeline is **at-least-once**: an entry is deleted from the stream only after ClickHouse confirms the insert. The one failure that causes a repeat is "insert succeeded, acknowledgement did not" (the writer crashes in between).

The fix (T08): the writer re-reads its unacknowledged entries on restart, which reproduces the same batch, and sends it with `insert_deduplication_token` set to `<first stream id>:<last stream id>`. ClickHouse then ignores a batch it has already stored, within the table's window of the last 1,000 blocks. The same rows under two different tokens are stored twice, so two different batches with identical rows both count. **Sessions on a retry** (T14, [decision 54](decisions.md)). The records are read before the insert and written only in the `MULTI` that acknowledges the batch. A retry therefore reads the same records its first try read, and its new sessions get the same ids, because each id is derived from a stream id. It builds the same rows, and the records Redis ends with match what ClickHouse stored. The `sessions` table gets the same protection from its own deduplication window: ClickHouse sends a retried block on to the materialized view, and only the target table's window drops it there ([data-model.md](data-model.md)).

**The writer crash test** (`tests/integration/writer/test_main.py`) proves the whole path. A writer with the crash flag inserts a batch of two visitors and dies by `SIGKILL` before the acknowledgement, with the entries pending and no session record. A restarted writer inserts the batch again under the same token and acknowledges it. `events` holds each event once, `sessions` each session once with its page views not doubled, the records hold the ids ClickHouse holds, and a later event joins its visitor's session.

A SIGKILL in the middle of an insert loses nothing either: the batch stays pending, and the token makes the retry a no-op.
