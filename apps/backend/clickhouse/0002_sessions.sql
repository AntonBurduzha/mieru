-- One row per session, filled by sessions_mv. The design: docs/architecture/data-model.md, "ClickHouse (events)"
CREATE TABLE IF NOT EXISTS sessions
(
    site_id        UInt32,
    session_start  DateTime('UTC'),
    session_id     UInt64,
    visitor_id     SimpleAggregateFunction(any, UInt64),
    last_seen      SimpleAggregateFunction(max, DateTime('UTC')),
    pageviews      SimpleAggregateFunction(sum, UInt64),
    events         SimpleAggregateFunction(sum, UInt64),
    entry_page     AggregateFunction(argMin, String, DateTime('UTC')),
    exit_page      AggregateFunction(argMax, String, DateTime('UTC')),
    -- the first-touch attributes: the same on every event of a session
    source         SimpleAggregateFunction(any, LowCardinality(String)),
    referrer       SimpleAggregateFunction(any, String),
    utm_source     SimpleAggregateFunction(any, LowCardinality(String)),
    utm_medium     SimpleAggregateFunction(any, LowCardinality(String)),
    utm_campaign   SimpleAggregateFunction(any, LowCardinality(String)),
    country        SimpleAggregateFunction(any, LowCardinality(FixedString(2))),
    device         SimpleAggregateFunction(any, LowCardinality(String)),
    browser        SimpleAggregateFunction(any, LowCardinality(String)),
    os             SimpleAggregateFunction(any, LowCardinality(String))
)
ENGINE = AggregatingMergeTree
PARTITION BY toYYYYMM(session_start)
ORDER BY (site_id, session_start, session_id)
-- a retried insert into events reaches the view again; this window drops the repeat here
SETTINGS non_replicated_deduplication_window = 1000
