-- Each block inserted into events, summed per session into sessions
CREATE MATERIALIZED VIEW IF NOT EXISTS sessions_mv TO sessions AS
SELECT
    site_id,
    session_start,
    session_id,
    any(visitor_id) AS visitor_id,
    max(timestamp) AS last_seen,
    countIf(name = 'pageview') AS pageviews,
    count() AS events,
    argMinStateIf(pathname, timestamp, name = 'pageview') AS entry_page,
    argMaxStateIf(pathname, timestamp, name = 'pageview') AS exit_page,
    any(source) AS source,
    any(referrer) AS referrer,
    any(utm_source) AS utm_source,
    any(utm_medium) AS utm_medium,
    any(utm_campaign) AS utm_campaign,
    any(country) AS country,
    any(device) AS device,
    any(browser) AS browser,
    any(os) AS os
FROM events
-- 0 marks a row from a writer older than T14 (a deploy's old writer, a rollback): no session
WHERE session_id != 0
GROUP BY site_id, session_start, session_id
