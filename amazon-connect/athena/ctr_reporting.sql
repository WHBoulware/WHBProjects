-- =====================================================================
-- Amazon Athena (Trino SQL): reporting on Amazon Connect CTRs in S3
--
-- Pipeline: Connect instance > Data streaming (Kinesis) > Kinesis Data Firehose (gzip) > S3
--           s3://example-connect-ctr/ctr/YYYY/MM/DD/...  >  Athena  >  QuickSight / Power BI / Tableau
--
-- NOTE: Written for Athena engine v3 but NOT executed against a live AWS account (no AWS
-- environment in this portfolio). The same logic runs and is reconciled locally in DuckDB:
-- see ../ctr_to_intervals.py and ../output/reconciliation.md.
-- =====================================================================

-- 1. External table over the raw CTR JSON, with partition projection (no MSCK REPAIR needed)
CREATE EXTERNAL TABLE IF NOT EXISTS connect_reporting.ctr (
    awsaccountid                        string,
    contactid                           string,
    initialcontactid                    string,
    channel                             string,
    initiationmethod                    string,
    initiationtimestamp                 string,
    disconnecttimestamp                 string,
    disconnectreason                    string,
    attributes                          map<string,string>,
    queue struct<
        arn: string,
        name: string,
        enqueuetimestamp: string,
        dequeuetimestamp: string,
        duration: int>,
    agent struct<
        arn: string,
        username: string,
        connectedtoagenttimestamp: string,
        agentinteractionduration: int,
        customerholdduration: int,
        numberofholds: int,
        aftercontactworkduration: int,
        routingprofile: struct<arn: string, name: string>,
        hierarchygroups: struct<level1: struct<groupname: string>, level2: struct<groupname: string>>>
)
PARTITIONED BY (dt string)
ROW FORMAT SERDE 'org.openx.data.jsonserde.JsonSerDe'
WITH SERDEPROPERTIES ('ignore.malformed.json' = 'true', 'case.insensitive' = 'true')
LOCATION 's3://example-connect-ctr/ctr/'
TBLPROPERTIES (
    'projection.enabled'          = 'true',
    'projection.dt.type'          = 'date',
    'projection.dt.format'        = 'yyyy/MM/dd',
    'projection.dt.range'         = '2025/01/01,NOW',
    'projection.dt.interval'      = '1',
    'projection.dt.interval.unit' = 'DAYS',
    'storage.location.template'   = 's3://example-connect-ctr/ctr/${dt}/'
);

-- 2. Flattened view: one row per queued contact, timestamps converted to center time.
--    Firehose writes a CTR again when it is updated, so keep only the latest version per ContactId.
CREATE OR REPLACE VIEW connect_reporting.v_queued_contacts AS
WITH ranked AS (
    SELECT c.*,
           ROW_NUMBER() OVER (PARTITION BY contactid ORDER BY disconnecttimestamp DESC) AS rn
    FROM connect_reporting.ctr c
    WHERE queue.name IS NOT NULL                         -- exclude IVR-only contacts
)
SELECT
    contactid,
    dt,
    channel,
    queue.name                                                                       AS queue,
    from_iso8601_timestamp(queue.enqueuetimestamp) AT TIME ZONE 'America/New_York'   AS enqueue_local,
    queue.duration                                                                   AS queue_sec,
    agent.username                                                                   AS agent_username,
    agent.connectedtoagenttimestamp IS NOT NULL                                      AS is_handled,
    agent.agentinteractionduration                                                   AS talk_sec,
    agent.customerholdduration                                                       AS hold_sec,
    agent.aftercontactworkduration                                                   AS acw_sec,
    disconnectreason,
    attributes['CustomerTier']                                                       AS customer_tier
FROM ranked
WHERE rn = 1;

-- 3. 30-minute interval report (the same layout a WFM system expects from the ACD)
SELECT
    date(enqueue_local)                                                               AS report_date,
    date_format(date_add('minute', -(minute(enqueue_local) % 30), date_trunc('minute', enqueue_local)), '%H:%i')
                                                                                      AS interval_start,
    queue,
    COUNT(*)                                                                          AS contacts_queued,
    COUNT_IF(is_handled)                                                              AS contacts_handled,
    COUNT_IF(NOT is_handled)                                                          AS contacts_abandoned,
    COUNT_IF(NOT is_handled AND queue_sec < 10)                                       AS short_abandons,
    COUNT_IF(is_handled AND queue_sec < 30)                                           AS answered_within_30s,
    ROUND(AVG(IF(is_handled, queue_sec)), 1)                                          AS avg_queue_answer_time,
    ROUND(AVG(talk_sec + hold_sec + acw_sec), 1)                                      AS avg_handle_time,
    ROUND(CAST(COUNT_IF(is_handled AND queue_sec < 30) AS double) / NULLIF(COUNT_IF(is_handled), 0), 4)
                                                                                      AS service_level_30s
FROM connect_reporting.v_queued_contacts
WHERE dt BETWEEN '2026/06/22' AND '2026/06/29'          -- partition pruning (+1 day for UTC spill-over)
  AND date(enqueue_local) BETWEEN DATE '2026-06-22' AND DATE '2026-06-28'
GROUP BY 1, 2, 3
ORDER BY 1, 2, 3;

-- 4. Agent daily scorecard from CTRs
SELECT
    date(enqueue_local)                                           AS report_date,
    agent_username,
    queue,
    COUNT(*)                                                      AS contacts_handled,
    ROUND(AVG(talk_sec + hold_sec + acw_sec), 1)                  AS aht_sec,
    ROUND(100.0 * COUNT_IF(hold_sec > 0) / COUNT(*), 1)           AS pct_with_hold,
    ROUND(AVG(acw_sec), 1)                                        AS avg_acw_sec,
    ROUND(100.0 * COUNT_IF(disconnectreason = 'AGENT_DISCONNECT') / COUNT(*), 1) AS pct_agent_disconnect
FROM connect_reporting.v_queued_contacts
WHERE is_handled AND dt BETWEEN '2026/06/22' AND '2026/06/29'
GROUP BY 1, 2, 3
ORDER BY 1, 3, 5 DESC;

-- 5. Abandon curve: how long callers wait before hanging up (for IVR/queue-message tuning)
SELECT queue,
       width_bucket(queue_sec, 0, 300, 10) * 30 - 30          AS wait_bucket_start_sec,
       COUNT(*)                                                AS abandons
FROM connect_reporting.v_queued_contacts
WHERE NOT is_handled AND dt BETWEEN '2026/06/22' AND '2026/06/29'
GROUP BY 1, 2
ORDER BY 1, 2;
